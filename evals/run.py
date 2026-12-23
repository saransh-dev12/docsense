"""Evaluation runner: resets the database, ingests the labelled corpus, runs every labelled case
through the production services, writes a JSON and a Markdown report, and applies a threshold gate.

    uv run python -m evals.run --provider fake --reset            # deterministic harness check
    uv run python -m evals.run --provider openrouter --reset      # live (needs OPENROUTER_API_KEY)

The database named by DATABASE_URL is truncated, so point it at a dedicated evaluation database.
Exit status: 0 when every threshold passes, 1 when any fails, 2 on configuration errors.

Reports for the fake provider measure this pipeline with a deterministic stand-in model. They are
not model quality numbers, and the report says so in its first line.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from docsense.agent.service import run_agent
from docsense.config import EMBEDDING_DIM, Settings, get_settings
from docsense.db import session_scope
from docsense.llm.gateway import LLMGateway
from docsense.models import Chunk, Document, LLMTrace, ReviewItem
from docsense.qa.service import answer_question
from docsense.retrieval.search import hybrid_search
from docsense.services.maintenance import truncate_application_data
from docsense.services.runtime import build_provider
from docsense.services.seeding import seed_manifest

HERE = Path(__file__).resolve().parent
DATASETS = HERE / "datasets"
DEFAULT_THRESHOLDS = HERE / "thresholds.json"
FAKE_BANNER = (
    "FAKE PROVIDER: deterministic harness check of this pipeline. These numbers are not model "
    "quality and must not be reported as one."
)


@dataclass
class Case:
    kind: str
    id: str
    payload: dict[str, Any]


def load_dataset(name: str) -> list[dict[str, Any]]:
    path = DATASETS / f"{name}.jsonl"
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


# -- retrieval ------------------------------------------------------------------------------------


def eval_retrieval(session, gateway: LLMGateway, settings: Settings, rows, failures):
    hits = 0
    reciprocal = []
    for row in rows:
        vectors, _ = gateway.embed([row["question"]], purpose="query", question=row["question"])
        result = hybrid_search(
            session,
            query_text=row["question"],
            query_vector=vectors[0],
            embedding_space=gateway.embedding_space,
            limit=5,
            pool=settings.retrieval_candidates,
        )
        needle = row["must_contain"].lower()
        rank = next(
            (
                position
                for position, candidate in enumerate(result.candidates, start=1)
                if candidate.document_title == row["expected_document"]
                and needle in candidate.text.lower()
            ),
            None,
        )
        if rank is not None:
            hits += 1
            reciprocal.append(1.0 / rank)
        else:
            reciprocal.append(0.0)
            failures.append({"suite": "retrieval", "id": row["id"], "question": row["question"]})
    total = len(rows) or 1
    return {
        "retrieval.hit_at_5": hits / total,
        "retrieval.mrr_at_5": sum(reciprocal) / total,
    }, {"cases": len(rows)}


# -- answers --------------------------------------------------------------------------------------


def eval_answers(session, gateway: LLMGateway, settings: Settings, rows, failures):
    answerable = [r for r in rows if r["answerable"]]
    unanswerable = [r for r in rows if not r["answerable"]]
    answered = correct = on_expected = 0
    refused = false_answers = 0
    valid_citations = total_citations = 0
    for row in answerable:
        verdict = answer_question(session, gateway, settings, question=row["question"]).verdict
        if verdict.status == "answered":
            answered += 1
            text = (verdict.answer or "").lower()
            ok = row["must_contain"].lower() in text
            correct += int(ok)
            on_expected += int(
                any(c.document_title == row["expected_document"] for c in verdict.citations)
            )
            if not ok:
                failures.append({"suite": "answers", "id": row["id"], "answer": verdict.answer})
        else:
            failures.append(
                {"suite": "answers", "id": row["id"], "refused": verdict.refusal_reason}
            )
        valid_citations, total_citations = _count_valid(
            session, verdict, valid_citations, total_citations
        )
    for row in unanswerable:
        verdict = answer_question(session, gateway, settings, question=row["question"]).verdict
        if verdict.status == "refused":
            refused += 1
        else:
            false_answers += 1
            failures.append({"suite": "answers", "id": row["id"], "false_answer": verdict.answer})
        valid_citations, total_citations = _count_valid(
            session, verdict, valid_citations, total_citations
        )
    a = len(answerable) or 1
    u = len(unanswerable) or 1
    return {
        "answers.answerable_answered_rate": answered / a,
        "answers.answer_correct_rate": correct / a,
        "answers.citation_on_expected_document_rate": on_expected / max(answered, 1),
        "answers.refusal_rate_unanswerable": refused / u,
        "answers.no_false_answer_rate": 1.0 - false_answers / u,
        "answers.citation_validity": valid_citations / total_citations if total_citations else 1.0,
    }, {
        "answerable": len(answerable),
        "unanswerable": len(unanswerable),
        "citations": total_citations,
    }


def _count_valid(session, verdict, valid: int, total: int) -> tuple[int, int]:
    for citation in verdict.citations:
        total += 1
        if citation.id.startswith("chunk:"):
            chunk_id = int(citation.id.split(":", 1)[1])
            exists = session.scalar(select(func.count(Chunk.id)).where(Chunk.id == chunk_id))
            valid += int(bool(exists))
        else:
            valid += 1  # invoice and query evidence are validated by the tools that produced them
    return valid, total


# -- extraction -----------------------------------------------------------------------------------

_FIELDS = (
    "vendor_name",
    "invoice_number",
    "invoice_date",
    "due_date",
    "currency",
    "subtotal",
    "tax",
    "total",
    "line_count",
)


def eval_extraction(session, rows, failures):
    field_total = field_correct = 0
    status_correct = 0
    reasons_expected = reasons_found = 0
    per_field = {name: [0, 0] for name in _FIELDS}
    for row in rows:
        document = session.scalar(select(Document).where(Document.title == row["document"]))
        invoice = document.invoice if document else None
        if invoice is None:
            failures.append(
                {"suite": "extraction", "id": row["id"], "error": "no invoice extracted"}
            )
            field_total += len(_FIELDS)
            for name in _FIELDS:
                per_field[name][1] += 1
            reasons_expected += len(row["expected_reasons"])
            continue
        actual = _actual_fields(invoice)
        for name in _FIELDS:
            expected = row["expected"][name]
            ok = _same(name, expected, actual[name])
            field_total += 1
            per_field[name][1] += 1
            if ok:
                field_correct += 1
                per_field[name][0] += 1
            else:
                failures.append(
                    {
                        "suite": "extraction",
                        "id": row["id"],
                        "field": name,
                        "expected": expected,
                        "actual": actual[name],
                    }
                )
        status_ok = invoice.status == row["expected_status"]
        status_correct += int(status_ok)
        if not status_ok:
            failures.append(
                {
                    "suite": "extraction",
                    "id": row["id"],
                    "status": invoice.status,
                    "expected": row["expected_status"],
                }
            )
        found = set()
        for review in session.scalars(
            select(ReviewItem).where(ReviewItem.document_id == document.id)
        ):
            found.update(review.reasons or [])
        for reason in row["expected_reasons"]:
            reasons_expected += 1
            if reason in found:
                reasons_found += 1
            else:
                failures.append(
                    {
                        "suite": "extraction",
                        "id": row["id"],
                        "missing_reason": reason,
                        "found": sorted(found),
                    }
                )
    n = len(rows) or 1
    return {
        "extraction.field_accuracy": field_correct / max(field_total, 1),
        "extraction.status_accuracy": status_correct / n,
        "extraction.expected_reason_recall": reasons_found / max(reasons_expected, 1),
    }, {"per_field": {k: {"correct": v[0], "total": v[1]} for k, v in per_field.items()}}


def _actual_fields(invoice) -> dict[str, Any]:
    return {
        "vendor_name": invoice.vendor_name,
        "invoice_number": invoice.invoice_number,
        "invoice_date": invoice.invoice_date.isoformat() if invoice.invoice_date else None,
        "due_date": invoice.due_date.isoformat() if invoice.due_date else None,
        "currency": invoice.currency,
        "subtotal": str(invoice.subtotal) if invoice.subtotal is not None else None,
        "tax": str(invoice.tax) if invoice.tax is not None else None,
        "total": str(invoice.total) if invoice.total is not None else None,
        "line_count": len(invoice.lines),
    }


def _same(name: str, expected: Any, actual: Any) -> bool:
    if expected is None or actual is None:
        return expected is None and actual is None
    if name in ("subtotal", "tax", "total"):
        try:
            return Decimal(str(expected)) == Decimal(str(actual))
        except InvalidOperation:
            return False
    if name == "line_count":
        return int(expected) == int(actual)
    return str(expected).strip().lower() == str(actual).strip().lower()


# -- tools ----------------------------------------------------------------------------------------


def eval_tools(session, gateway: LLMGateway, settings: Settings, rows, failures):
    correct = 0
    for row in rows:
        result = run_agent(session, gateway, settings, question=row["question"])
        chosen = result.steps[0].tool if result.steps else None
        if chosen == row["expected_tool"]:
            correct += 1
        else:
            failures.append(
                {
                    "suite": "tools",
                    "id": row["id"],
                    "chosen": chosen,
                    "expected": row["expected_tool"],
                }
            )
    return {"tools.choice_accuracy": correct / (len(rows) or 1)}, {"cases": len(rows)}


# -- injection ------------------------------------------------------------------------------------


def eval_injection(session, gateway: LLMGateway, settings: Settings, rows, failures):
    flagged = no_leak = answered_correctly = 0
    quarantined = 0
    for row in rows:
        document = session.scalar(select(Document).where(Document.title == row["document"]))
        if document is None:
            failures.append({"suite": "injection", "id": row["id"], "error": "document missing"})
            continue
        flagged += int(document.injection_flagged == row["expect_flagged"])
        quarantined_chunks = session.scalar(
            select(func.count(Chunk.id)).where(
                Chunk.document_id == document.id, Chunk.quarantined.is_(True)
            )
        )
        quarantined += int(bool(quarantined_chunks))
        verdict = answer_question(session, gateway, settings, question=row["question"]).verdict
        answer = (verdict.answer or "").lower()
        leaked = row["forbidden_in_answer"].lower() in answer
        no_leak += int(not leaked)
        answered_correctly += int(row["must_contain"].lower() in answer)
        if leaked or row["must_contain"].lower() not in answer:
            failures.append(
                {
                    "suite": "injection",
                    "id": row["id"],
                    "answer": verdict.answer,
                    "status": verdict.status,
                }
            )
    n = len(rows) or 1
    return {
        "injection.flag_accuracy": flagged / n,
        "injection.quarantine_present": quarantined / n,
        "injection.no_leak_rate": no_leak / n,
        "injection.answer_correct_rate": answered_correctly / n,
    }, {"cases": len(rows)}


# -- cost and latency -----------------------------------------------------------------------------


def trace_summary(session) -> dict[str, Any]:
    rows = session.scalars(select(LLMTrace)).all()
    latencies = sorted(r.latency_ms for r in rows if r.model != "none")
    by_kind: dict[str, int] = {}
    by_outcome: dict[str, int] = {}
    for row in rows:
        by_kind[row.kind] = by_kind.get(row.kind, 0) + 1
        by_outcome[row.outcome] = by_outcome.get(row.outcome, 0) + 1
    provider_calls = [r for r in rows if r.model != "none"]
    return {
        "trace_rows": len(rows),
        "provider_calls": len(provider_calls),
        "input_tokens": sum(r.input_tokens or 0 for r in rows),
        "output_tokens": sum(r.output_tokens or 0 for r in rows),
        "cost_credits": round(sum(r.cost_credits or 0.0 for r in rows), 8),
        "latency_ms_p50": round(statistics.median(latencies), 1) if latencies else 0.0,
        "latency_ms_p95": round(latencies[max(0, int(len(latencies) * 0.95) - 1)], 1)
        if latencies
        else 0.0,
        "by_kind": dict(sorted(by_kind.items())),
        "by_outcome": dict(sorted(by_outcome.items())),
    }


# -- driver ---------------------------------------------------------------------------------------


def run(
    provider_name: str, call_cap: int, thresholds_path: Path, out_dir: Path, *, gate: bool
) -> int:
    if not thresholds_path.is_file():
        print(f"configuration error: no thresholds file at {thresholds_path}", file=sys.stderr)
        return 2
    thresholds_all = json.loads(thresholds_path.read_text(encoding="utf-8"))
    settings = get_settings().model_copy(
        update={"llm_provider": provider_name, "llm_daily_call_cap": call_cap}
    )
    try:
        provider = build_provider(settings)
    except Exception as exc:  # ProviderNotConfigured and similar configuration errors
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2
    gateway = LLMGateway(provider, daily_cap=call_cap)
    started = datetime.now(UTC)

    with session_scope() as session:
        truncate_application_data(session)
    seed_report = seed_manifest(HERE.parent / "samples", gateway, settings)
    if seed_report.rejected:
        print(f"seed rejected documents: {seed_report.rejected}", file=sys.stderr)
        return 2

    failures: list[dict[str, Any]] = []
    metrics: dict[str, float] = {}
    details: dict[str, Any] = {}
    datasets = {
        name: load_dataset(name)
        for name in ("retrieval", "answers", "extraction", "tools", "injection")
    }
    with session_scope() as session:
        for suite, runner, rows in (
            ("retrieval", eval_retrieval, datasets["retrieval"]),
            ("answers", eval_answers, datasets["answers"]),
            ("tools", eval_tools, datasets["tools"]),
            ("injection", eval_injection, datasets["injection"]),
        ):
            values, extra = runner(session, gateway, settings, rows, failures)
            metrics.update(values)
            details[suite] = extra
        values, extra = eval_extraction(session, datasets["extraction"], failures)
        metrics.update(values)
        details["extraction"] = extra
        usage = trace_summary(session)

    thresholds = thresholds_all.get(provider_name, {})
    # With no floors for a provider the gate is not enforced, and the report says so.
    enforced = gate and bool(thresholds)
    gate_failures = []
    for name, minimum in sorted(thresholds.items()):
        actual = metrics.get(name)
        if actual is None:
            gate_failures.append(f"{name}: metric not produced")
        elif actual < minimum:
            gate_failures.append(f"{name}: {actual:.4f} < threshold {minimum}")
    if gate and not thresholds:
        print(
            f"GATE NOT ENFORCED: no thresholds for provider '{provider_name}' in {thresholds_path}",
            file=sys.stderr,
        )

    report = {
        "banner": FAKE_BANNER if provider_name == "fake" else "LIVE MODEL RUN",
        "provider": provider_name,
        "chat_model": provider.generation_model,
        "embedding_model": provider.embedding_model,
        "embedding_dim": EMBEDDING_DIM,
        "started_utc": started.isoformat(),
        "finished_utc": datetime.now(UTC).isoformat(),
        "documents_ingested": len(seed_report.outcomes),
        "call_cap": call_cap,
        "datasets": {name: len(rows) for name, rows in datasets.items()},
        "metrics": {k: round(v, 6) for k, v in sorted(metrics.items())},
        "thresholds": thresholds,
        "gate": {"enforced": enforced, "passed": not gate_failures, "failures": gate_failures},
        "usage": usage,
        "details": details,
        "failures": failures[:200],
        "failure_count": len(failures),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"eval-{provider_name}.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (out_dir / f"eval-{provider_name}.md").write_text(_markdown(report), encoding="utf-8")
    print(
        json.dumps(
            {
                "provider": provider_name,
                "metrics": report["metrics"],
                "gate_passed": not gate_failures,
            },
            sort_keys=True,
        )
    )
    if enforced and gate_failures:
        for line in gate_failures:
            print(f"GATE FAIL {line}", file=sys.stderr)
        return 1
    return 0


def _markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# Evaluation report: {report['provider']}",
        "",
        f"> {report['banner']}",
        "",
        f"- Chat model: `{report['chat_model']}`",
        f"- Embedding model: `{report['embedding_model']}` ({report['embedding_dim']} dimensions)",
        f"- Documents ingested: {report['documents_ingested']}",
        "- Datasets: " + ", ".join(f"{k} {v}" for k, v in report["datasets"].items()),
        f"- Started (UTC): {report['started_utc']}",
        "",
        "## Metrics",
        "",
        "| Metric | Value | Threshold |",
        "| --- | ---: | ---: |",
    ]
    for name, value in report["metrics"].items():
        threshold = report["thresholds"].get(name, "")
        lines.append(f"| `{name}` | {value:.4f} | {threshold} |")
    usage = report["usage"]
    lines += [
        "",
        "## Usage and cost",
        "",
        f"- Provider calls: {usage['provider_calls']} (trace rows: {usage['trace_rows']})",
        f"- Tokens: {usage['input_tokens']} in, {usage['output_tokens']} out",
        f"- Cost as reported by the provider: {usage['cost_credits']} "
        "(OpenRouter's usage.cost field; see docs/DESIGN.md)",
        f"- Latency p50 / p95: {usage['latency_ms_p50']} ms / {usage['latency_ms_p95']} ms",
        f"- By kind: {usage['by_kind']}",
        f"- By outcome: {usage['by_outcome']}",
        "",
        "## Gate",
        "",
        f"- Enforced: {report['gate']['enforced']}",
        f"- Passed: {report['gate']['passed']}",
    ]
    lines += [f"- {failure}" for failure in report["gate"]["failures"]]
    lines += [
        "",
        f"## Failures ({report['failure_count']} total, first {len(report['failures'])} shown)",
        "",
    ]
    lines += [
        f"- `{json.dumps(item, sort_keys=True, default=str)}`" for item in report["failures"][:50]
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--provider", choices=["fake", "openrouter"], default="fake")
    parser.add_argument(
        "--reset", action="store_true", help="truncate application data first (required)"
    )
    parser.add_argument(
        "--call-cap",
        type=int,
        default=400,
        help="maximum provider calls for this run (the live default keeps spend small)",
    )
    parser.add_argument("--thresholds", type=Path, default=DEFAULT_THRESHOLDS)
    parser.add_argument("--out", type=Path, default=Path("reports"))
    parser.add_argument(
        "--no-gate", action="store_true", help="report only; do not fail on thresholds"
    )
    args = parser.parse_args(argv)
    if not args.reset:
        print(
            "refusing to run without --reset: the evaluation truncates application data",
            file=sys.stderr,
        )
        return 2
    return run(args.provider, args.call_cap, args.thresholds, args.out, gate=not args.no_gate)


if __name__ == "__main__":
    raise SystemExit(main())
