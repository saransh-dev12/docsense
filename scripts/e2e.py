"""End-to-end run over the public HTTP API of a running stack (docker compose, or a local server).

    ADMIN_TOKEN=... uv run python scripts/e2e.py --base-url http://localhost:8080

Each step prints PASS or FAIL with the value it observed. The exit status is 1 if any step failed.
The script only uses the API, so it exercises ingestion, dedupe, the upload guards, retrieval with
citations, refusal, the agent's tool routing, traces and the review queue.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx


@dataclass
class Run:
    base: str
    token: str
    results: list[tuple[str, bool, str]] = field(default_factory=list)

    def check(self, name: str, ok: bool, observed: str) -> None:
        self.results.append((name, ok, observed))
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {observed}")

    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


def unique_invoice_text(stamp: str) -> bytes:
    lines = [
        "SYNTHETIC SAMPLE DATA: fictional business, not a real document.",
        f"Invoice {stamp}",
        "Vendor: E2E Synthetic Supplier Ltd",
        f"Invoice number: E2E-{stamp}",
        "Invoice date: 2026-02-01",
        "Due date: 2026-03-03",
        "Description  Qty  Unit price  Amount",
        "Synthetic item A  2  10.00  20.00",
        "Subtotal: 20.00",
        "Tax 8.00%: 1.60",
        "Total: 21.60 USD",
    ]
    return "\n".join(lines).encode("utf-8")


def steps(run: Run, client: httpx.Client) -> Callable[[], None]:
    def go() -> None:
        stamp = str(int(time.time()))

        health = client.get("/api/health").json()
        run.check(
            "health",
            health.get("status") == "ok" and health.get("database") == "ok",
            f"status={health.get('status')} database={health.get('database')} "
            f"provider={health.get('llm_provider')} admin_enabled={health.get('admin_enabled')}",
        )

        headers = client.get("/api/health").headers
        run.check(
            "security headers",
            headers.get("x-content-type-options") == "nosniff"
            and headers.get("x-frame-options") == "DENY",
            f"nosniff={headers.get('x-content-type-options')} frame={headers.get('x-frame-options')}",
        )

        data = unique_invoice_text(stamp)
        upload = {"file": (f"e2e-{stamp}.txt", data, "text/plain")}
        anonymous = client.post("/api/documents", files=upload)
        run.check(
            "upload needs the admin token",
            anonymous.status_code == 401,
            f"status={anonymous.status_code}",
        )

        exe = client.post(
            "/api/documents",
            files={"file": ("tool.exe", b"MZ\x90\x00", "application/octet-stream")},
            headers=run.auth(),
        )
        run.check(
            "non-document upload is refused", exe.status_code == 415, f"status={exe.status_code}"
        )

        created = client.post("/api/documents", files=upload, headers=run.auth())
        body = created.json() if created.status_code < 300 else {}
        run.check(
            "invoice upload is accepted and classified",
            created.status_code == 201 and body.get("doc_type") == "invoice",
            f"status={created.status_code} doc_type={body.get('doc_type')} "
            f"invoice_status={body.get('invoice_status')} reasons={body.get('review_reasons')}",
        )
        document_id = body.get("document_id")

        again = client.post(
            "/api/documents",
            files={"file": (f"e2e-{stamp}.txt", data, "text/plain")},
            headers=run.auth(),
        )
        run.check(
            "identical re-upload is deduplicated",
            again.status_code == 200 and again.json().get("deduplicated") is True,
            f"status={again.status_code} deduplicated={again.json().get('deduplicated')}",
        )

        if document_id is not None:
            detail = client.get(f"/api/documents/{document_id}").json()
            run.check(
                "document detail lists chunks",
                len(detail.get("chunks", [])) >= 1,
                f"chunks={len(detail.get('chunks', []))}",
            )

        invoices = client.get("/api/invoices", params={"limit": 5}).json()
        run.check(
            "invoice listing returns totals and rows",
            isinstance(invoices.get("totals"), list) and isinstance(invoices.get("items"), list),
            f"totals={len(invoices.get('totals', []))} rows={len(invoices.get('items', []))}",
        )

        answered = client.post(
            "/api/ask", json={"question": "How much is the grilled halloumi main?"}
        ).json()
        cited = [c["id"] for c in answered.get("citations", [])]
        run.check(
            "question is answered with citations",
            answered.get("status") == "answered"
            and "16.50" in (answered.get("answer") or "")
            and bool(cited),
            f"status={answered.get('status')} citations={cited[:3]} "
            f"answer={(answered.get('answer') or '')[:80]!r}",
        )

        refused = client.post(
            "/api/ask", json={"question": "What is the capital of France?"}
        ).json()
        run.check(
            "question outside the library is refused without citations",
            refused.get("status") == "refused" and refused.get("citations") == [],
            f"status={refused.get('status')} reason={refused.get('refusal_reason')!r}",
        )

        agent = client.post(
            "/api/agent",
            json={"question": "How much did we spend with Harbor Produce Co in total?"},
        ).json()
        tools = [step.get("tool") for step in agent.get("steps", [])]
        run.check(
            "agent chooses the invoice query tool",
            bool(tools) and tools[0] == "query_invoices",
            f"tools={tools} status={agent.get('status')}",
        )

        traces = client.get("/api/traces", params={"limit": 5}).json()
        run.check("traces are recorded", traces.get("total", 0) > 0, f"total={traces.get('total')}")
        if traces.get("items"):
            first = traces["items"][0]["id"]
            single = client.get(f"/api/traces/{first}")
            run.check(
                "single trace is readable",
                single.status_code == 200,
                f"id={first} status={single.status_code}",
            )

        review = client.get("/api/review", params={"status": "open", "limit": 5}).json()
        run.check("review queue is readable", "items" in review, f"open={review.get('total')}")
        if review.get("items"):
            review_id = review["items"][0]["id"]
            anonymous_approve = client.post(f"/api/review/{review_id}/approve")
            run.check(
                "review approval needs the admin token",
                anonymous_approve.status_code == 401,
                f"status={anonymous_approve.status_code}",
            )

    return go


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--base-url", default="http://localhost:8080")
    args = parser.parse_args(argv)
    token = os.environ.get("ADMIN_TOKEN", "")
    if not token:
        print("ADMIN_TOKEN must be set in the environment for the write checks", file=sys.stderr)
        return 2

    run = Run(base=args.base_url.rstrip("/"), token=token)
    with httpx.Client(base_url=run.base, timeout=60.0) as client:
        try:
            steps(run, client)()
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            run.check("run completed", False, f"{type(exc).__name__}: {exc}")

    failed: list[Any] = [name for name, ok, _ in run.results if not ok]
    print(f"\n{len(run.results) - len(failed)} of {len(run.results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
