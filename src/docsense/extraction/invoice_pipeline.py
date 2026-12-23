"""Combine rule and model extraction into one decision: approved, or pending human review.

Policy
* Deterministic rule values win over model values. A disagreement is a conflict and goes to review.
* A field only the model can supply (vendor name) is accepted with the model's confidence, capped.
* Every required field needs a value. The invoice's confidence is the minimum over required fields.
* Any validation failure, arithmetic mismatch, duplicate, ambiguity, conflict, low confidence or
  injection flag sends the document to review. Nothing is approved by default.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import ValidationError

from docsense.extraction.invoice_model import MAX_AMOUNT, InvoiceFields, LineItem
from docsense.extraction.invoice_rules import RuleExtraction, parse_date
from docsense.llm.outputs import InvoiceFieldsOutput

REQUIRED_FIELDS: tuple[str, ...] = (
    "vendor_name",
    "invoice_number",
    "invoice_date",
    "total",
    "currency",
)
RULE_CONFIDENCE = 0.97
LLM_CONFIDENCE_CAP = 0.9
LLM_MIN_CONFIDENCE = 0.5


@dataclass(frozen=True)
class InvoiceDecision:
    fields: InvoiceFields
    provenance: dict[str, dict[str, object]]
    confidence: float
    reasons: list[str]
    status: Literal["approved", "pending_review"]


@dataclass
class _Builder:
    values: dict[str, object] = field(default_factory=dict)
    provenance: dict[str, dict[str, object]] = field(default_factory=dict)
    confidence: dict[str, float] = field(default_factory=dict)
    reasons: set[str] = field(default_factory=set)

    def take(
        self,
        name: str,
        *,
        rule_value: object,
        llm_value: object,
        llm_confidence: float,
    ) -> None:
        if rule_value is not None:
            self.values[name] = rule_value
            self.provenance[name] = {"source": "rule", "confidence": RULE_CONFIDENCE}
            self.confidence[name] = RULE_CONFIDENCE
            if (
                llm_value is not None
                and llm_confidence >= LLM_MIN_CONFIDENCE
                and llm_value != rule_value
            ):
                self.reasons.add(f"conflict_{name}")
            return
        if f"ambiguous_{name}" in self.reasons:
            # The rules refused to choose; a model guess must not fill the field.
            self.confidence[name] = 0.0
            return
        if llm_value is not None:
            confidence = min(llm_confidence, LLM_CONFIDENCE_CAP)
            self.values[name] = llm_value
            self.provenance[name] = {"source": "llm", "confidence": round(confidence, 3)}
            self.confidence[name] = confidence
            if llm_confidence < LLM_MIN_CONFIDENCE:
                self.reasons.add(f"low_confidence_{name}")
            return
        self.confidence[name] = 0.0
        if name in REQUIRED_FIELDS:
            self.reasons.add(f"missing_{name}")


def decide_invoice(
    *,
    rules: RuleExtraction,
    llm: InvoiceFieldsOutput | None,
    llm_failed: bool,
    doc_flagged: bool,
    tolerance: Decimal,
    auto_approve_threshold: float,
    extra_reasons: list[str] | None = None,
) -> InvoiceDecision:
    builder = _Builder()
    builder.reasons.update(rules.issues)
    if llm_failed:
        builder.reasons.add("llm_unavailable")

    llm_number = _text_or_none(llm.invoice_number if llm else None)
    llm_vendor = _text_or_none(llm.vendor_name if llm else None)
    llm_date = _parse_llm_date(llm.invoice_date if llm else None, builder)
    llm_total = _parse_llm_total(llm.total if llm else None, builder)

    builder.take(
        "vendor_name",
        rule_value=None,
        llm_value=llm_vendor,
        llm_confidence=llm.vendor_confidence if llm else 0.0,
    )
    builder.take(
        "invoice_number",
        rule_value=rules.invoice_number,
        llm_value=llm_number,
        llm_confidence=llm.invoice_number_confidence if llm else 0.0,
    )
    builder.take(
        "invoice_date",
        rule_value=rules.invoice_date,
        llm_value=llm_date,
        llm_confidence=llm.invoice_date_confidence if llm else 0.0,
    )
    builder.take(
        "total",
        rule_value=rules.total,
        llm_value=llm_total,
        llm_confidence=llm.total_confidence if llm else 0.0,
    )
    builder.take("currency", rule_value=rules.currency, llm_value=None, llm_confidence=0.0)
    builder.take("due_date", rule_value=rules.due_date, llm_value=None, llm_confidence=0.0)
    builder.take("subtotal", rule_value=rules.subtotal, llm_value=None, llm_confidence=0.0)
    builder.take("tax", rule_value=rules.tax, llm_value=None, llm_confidence=0.0)

    lines = [
        LineItem(
            description=line.description,
            quantity=line.quantity,
            unit_price=line.unit_price,
            amount=line.amount,
        )
        for line in rules.lines
    ]
    if lines:
        builder.values["lines"] = lines
        builder.provenance["lines"] = {"source": "rule", "confidence": RULE_CONFIDENCE}

    fields = _validated(builder)
    builder.reasons.update(fields.arithmetic_issues(tolerance))
    if doc_flagged:
        builder.reasons.add("possible_prompt_injection")
    builder.reasons.update(extra_reasons or [])

    confidence = min((builder.confidence.get(name, 0.0) for name in REQUIRED_FIELDS), default=0.0)
    confidence = round(confidence, 3)
    if confidence < auto_approve_threshold and not builder.reasons:
        # Generic fallback: only when no specific reason explains the low confidence.
        builder.reasons.add("low_confidence")
    reasons = sorted(builder.reasons)
    status: Literal["approved", "pending_review"] = (
        "approved" if not reasons and confidence >= auto_approve_threshold else "pending_review"
    )
    return InvoiceDecision(
        fields=fields,
        provenance=builder.provenance,
        confidence=confidence,
        reasons=reasons,
        status=status,
    )


def invoice_keys(
    vendor_name: str | None, invoice_number: str | None
) -> tuple[str | None, str | None]:
    vendor_key = "".join(ch for ch in (vendor_name or "").lower() if ch.isalnum()) or None
    number_key = "".join(ch for ch in (invoice_number or "").upper() if ch.isalnum()) or None
    return vendor_key, number_key


# -- helpers --------------------------------------------------------------------------------------


def _text_or_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _parse_llm_date(value: str | None, builder: _Builder) -> date | None:
    text = _text_or_none(value)
    if text is None:
        return None
    parsed = _iso_date(text) or parse_date(text)
    if parsed is None:
        builder.reasons.add("llm_unparseable_invoice_date")
    return parsed


def _iso_date(text: str) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _parse_llm_total(value: str | None, builder: _Builder) -> Decimal | None:
    text = _text_or_none(value)
    if text is None:
        return None
    try:
        amount = Decimal(text.replace(",", "").replace("$", "").replace("€", "").replace("£", ""))
        if not amount.is_finite() or abs(amount) >= MAX_AMOUNT:
            raise InvalidOperation
        return amount.quantize(Decimal("0.01"))
    except InvalidOperation:
        builder.reasons.add("llm_unparseable_total")
        return None


def _validated(builder: _Builder) -> InvoiceFields:
    """Validate field by field: a failing field is dropped and flagged, never guessed."""
    values = dict(builder.values)
    for _ in range(len(values) + 1):
        try:
            return InvoiceFields.model_validate(values)
        except ValidationError as exc:
            failing = {str(err["loc"][0]) for err in exc.errors() if err["loc"]}
            if not failing or not failing & values.keys():
                break
            for name in failing & values.keys():
                values.pop(name)
                builder.reasons.add(f"invalid_{name}")
                builder.confidence[name] = 0.0
    return InvoiceFields()
