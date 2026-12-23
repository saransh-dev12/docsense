"""Deterministic offline backend.

This backend exists so that the whole pipeline (ingestion, retrieval, citation checking, refusal,
tool routing, review routing, tracing) can run in unit tests and in CI without a model key. It is
a reference implementation of simple rules, not a language model:

* embeddings are feature-hashed bag-of-words (unigrams and bigrams, lightly stemmed);
* generation is extractive: it quotes the evidence sentence with the most question-term overlap;
* classification and invoice vendor extraction use keyword and line heuristics;
* tool choice is keyword routing.

Numbers measured against this backend describe the harness, not any model. `make eval` reports
them under the label "fake", and the README says so.
"""

from __future__ import annotations

import hashlib
import html
import json
import math
import re
from itertools import pairwise
from typing import Any, Literal

from docsense.config import EMBEDDING_DIM
from docsense.llm.types import (
    FunctionResponsePart,
    LLMInvalidOutput,
    Message,
    TextPart,
    ToolCall,
    ToolSpec,
    ToolTurn,
    Usage,
)

_DOCUMENT_RE = re.compile(r"<document [^>]*>\n(.*?)\n</document>", re.DOTALL)
_QUESTION_RE = re.compile(r"<question>\n(.*?)\n</question>", re.DOTALL)
_EVIDENCE_RE = re.compile(r'<evidence id="([^"]*)">\n(.*?)\n</evidence>', re.DOTALL)
_VENDORS_BLOCK_RE = re.compile(r"<known_vendors>\n(.*?)\n</known_vendors>", re.DOTALL)
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_YEAR_MONTH_RE = re.compile(r"\b(20\d{2})-(\d{2})\b")

_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "how",
        "if",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "our",
        "the",
        "to",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "you",
        "your",
        "we",
        "i",
        "this",
        "that",
        "there",
        "these",
        "those",
        "was",
        "were",
        "has",
        "have",
        "had",
        "not",
        "no",
        "yes",
        "than",
        "then",
        "so",
        "such",
        "into",
        "about",
        "per",
        "each",
        "any",
        "all",
    ]
)

_CLASS_KEYWORDS: dict[str, tuple[str, ...]] = {
    "invoice": ("invoice", "bill to", "amount due", "subtotal", "due date", "invoice number"),
    "menu": ("menu", "appetizer", "starter", "main course", "dessert", "allergen", "served with"),
    "policy": ("policy", "employees shall", "effective date", "approval", "must not"),
    "sop": ("standard operating procedure", "sop", "step 1", "procedure", "checklist"),
}


class FakeProvider:
    name = "fake"
    generation_model = "fake-extractive-v1"
    embedding_model = "fake-feature-hashing-768"

    # -- generation -------------------------------------------------------------------------------

    def generate_json(
        self,
        *,
        task: str,
        system: str,
        user: str,
        schema: dict[str, Any],
    ) -> tuple[str, Usage]:
        if task == "classify":
            output: dict[str, Any] = _classify(user)
        elif task == "extract_invoice":
            output = _extract_invoice(user)
        elif task in {"qa", "agent_answer"}:
            output = _answer(user)
        else:
            raise LLMInvalidOutput(f"fake backend has no behaviour for task {task!r}")
        text = json.dumps(output, sort_keys=True)
        return text, Usage(input_tokens=_word_count(user), output_tokens=_word_count(text))

    def tool_turn(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
    ) -> ToolTurn:
        names = {tool.name for tool in tools}
        last = messages[-1]
        if any(isinstance(part, FunctionResponsePart) for part in last.parts):
            # Tool results are back; the agent moves on to the answer step.
            return ToolTurn(calls=[], text="Tool results received.", usage=Usage(1, 4))

        first_turn = "\n".join(
            part.text for part in messages[0].parts if isinstance(part, TextPart)
        )
        question_match = _QUESTION_RE.search(first_turn)
        question = html.unescape(question_match.group(1)) if question_match else ""
        calls: list[ToolCall] = []
        if _is_aggregate_question(question) and "query_invoices" in names:
            args: dict[str, Any] = {}
            vendor = _known_vendor_in(first_turn, question)
            if vendor:
                args["vendor_contains"] = vendor
            match = _YEAR_MONTH_RE.search(question)
            if match:
                args["invoice_date_from"] = f"{match.group(1)}-{match.group(2)}-01"
            calls.append(ToolCall(name="query_invoices", args=args))
        elif "search_documents" in names:
            calls.append(ToolCall(name="search_documents", args={"query": question, "limit": 5}))
        return ToolTurn(calls=calls, text="", usage=Usage(_word_count(first_turn), 8))

    # -- embeddings -------------------------------------------------------------------------------

    def embed(
        self,
        texts: list[str],
        *,
        purpose: Literal["document", "query"],
    ) -> tuple[list[list[float]], Usage]:
        vectors = [_hash_embed(text) for text in texts]
        return vectors, Usage(input_tokens=sum(_word_count(t) for t in texts), output_tokens=None)


# -- task behaviours ------------------------------------------------------------------------------


def _document_text(prompt: str) -> str:
    match = _DOCUMENT_RE.search(prompt)
    return html.unescape(match.group(1)) if match else ""


def _classify(prompt: str) -> dict[str, Any]:
    lowered = _document_text(prompt).lower()
    scores = {
        doc_type: sum(lowered.count(keyword) for keyword in keywords)
        for doc_type, keywords in _CLASS_KEYWORDS.items()
    }
    best_type, best_score = max(scores.items(), key=lambda item: item[1])
    if best_score == 0:
        return {"doc_type": "other", "confidence": 0.3}
    return {"doc_type": best_type, "confidence": round(min(0.95, 0.5 + 0.1 * best_score), 2)}


_NOT_A_VENDOR = re.compile(r"(?i)synthetic|invoice|bill|page|date|total|tax|number")


def _extract_invoice(prompt: str) -> dict[str, Any]:
    vendor = ""
    for raw_line in _document_text(prompt).splitlines():
        line = raw_line.strip()
        if len(line) > 3 and re.search(r"[A-Za-z]{3}", line) and not _NOT_A_VENDOR.search(line):
            vendor = line[:200]
            break
    # The fake only attempts the vendor name; the other fields are left to the rules.
    return {
        "vendor_name": vendor,
        "vendor_confidence": 0.9 if vendor else 0.0,
        "invoice_number": "",
        "invoice_number_confidence": 0.0,
        "invoice_date": "",
        "invoice_date_confidence": 0.0,
        "total": "",
        "total_confidence": 0.0,
    }


def _answer(prompt: str) -> dict[str, Any]:
    question_match = _QUESTION_RE.search(prompt)
    question = html.unescape(question_match.group(1)) if question_match else ""
    query_terms = _content_terms(question)
    best_id, best_score, best_sentence = "", 0.0, ""
    for evidence_id, raw_text in _EVIDENCE_RE.findall(prompt):
        text = html.unescape(raw_text)
        for sentence in _sentences(text):
            terms = _content_terms(sentence)
            if not terms or not query_terms:
                continue
            score = len(query_terms & terms) / len(query_terms)
            if score > best_score:
                best_id, best_score, best_sentence = evidence_id, score, sentence
    answerable = best_score >= 0.5 and bool(best_id)
    if not answerable:
        return {"answerable": False, "answer": "", "citation_ids": []}
    return {"answerable": True, "answer": best_sentence[:1200], "citation_ids": [best_id]}


# -- helpers --------------------------------------------------------------------------------------


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [part.strip() for part in parts if part.strip()]


def _content_terms(text: str) -> set[str]:
    return {_stem(token) for token in _TOKEN_RE.findall(text.lower()) if token not in _STOPWORDS}


def _stem(token: str) -> str:
    return token[:-1] if len(token) > 3 and token.endswith("s") else token


def _hash_embed(text: str) -> list[float]:
    tokens = [_stem(t) for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS]
    features: list[tuple[str, float]] = [(token, 1.0) for token in tokens]
    features += [(f"{a} {b}", 0.5) for a, b in pairwise(tokens)]
    vector = [0.0] * EMBEDDING_DIM
    for feature, weight in features:
        digest = hashlib.sha256(feature.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % EMBEDDING_DIM
        sign = 1.0 if digest[4] & 1 else -1.0
        vector[index] += sign * weight
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        vector[0] = 1.0  # keep the vector non-zero so cosine distance is defined
        return vector
    return [value / norm for value in vector]


def _is_aggregate_question(question: str) -> bool:
    lowered = question.lower()
    keywords = (
        "how much",
        "total",
        "spent",
        "spend",
        "how many",
        "count",
        "sum",
        "invoices from",
        "invoices for",
        "amount",
    )
    return any(keyword in lowered for keyword in keywords)


def _known_vendor_in(first_turn: str, question: str) -> str | None:
    block = _VENDORS_BLOCK_RE.search(first_turn)
    if not block:
        return None
    try:
        vendors = json.loads(html.unescape(block.group(1)))
    except json.JSONDecodeError:
        return None
    lowered = question.lower()
    for vendor in sorted(vendors, key=len, reverse=True):
        if vendor and vendor.lower() in lowered:
            return str(vendor)
    return None


def _word_count(text: str) -> int:
    return len(text.split())
