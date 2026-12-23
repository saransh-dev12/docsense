"""Human review of uncertain documents: approve as extracted, or correct fields and re-check.

A correction is validated exactly like extraction output (typed fields, arithmetic, duplicates). A
corrected invoice is approved only if the checks now pass; otherwise it stays in the queue with the
remaining reasons, and the corrections are still saved.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from docsense.config import Settings
from docsense.extraction.invoice_model import InvoiceFields, LineItem
from docsense.extraction.invoice_pipeline import REQUIRED_FIELDS, invoice_keys
from docsense.models import ReviewItem
from docsense.services.ingest import find_duplicates


class ReviewError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


class InvoiceCorrection(BaseModel):
    """Only the fields present in the request are changed; an explicit null clears a field."""

    model_config = ConfigDict(extra="forbid")

    vendor_name: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    currency: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None


CORRECTABLE_FIELDS = tuple(InvoiceCorrection.model_fields)


def approve(session: Session, review_id: int) -> ReviewItem:
    item = _open_item(session, review_id)
    if item.document.invoice is not None:
        item.document.invoice.status = "approved"
    _resolve(item, {"action": "approve", "accepted_reasons": list(item.reasons)}, "approved")
    session.commit()
    return item


def correct(
    session: Session,
    settings: Settings,
    review_id: int,
    correction: InvoiceCorrection,
) -> tuple[ReviewItem, dict[str, Any]]:
    item = _open_item(session, review_id)
    invoice = item.document.invoice
    if invoice is None:
        raise ReviewError(409, "only invoice extractions can be corrected")

    current: dict[str, Any] = {name: getattr(invoice, name) for name in CORRECTABLE_FIELDS}
    values = dict(current)
    changes: dict[str, dict[str, Any]] = {}
    for name in correction.model_fields_set:
        new_value = getattr(correction, name)
        if new_value != current[name]:
            values[name] = new_value
            changes[name] = {"from": _jsonable(current[name]), "to": _jsonable(new_value)}
    if not changes:
        raise ReviewError(422, "the correction changes nothing")

    try:
        fields = InvoiceFields.model_validate(
            {**values, "lines": [_line(line) for line in invoice.lines]}
        )
    except ValidationError as exc:
        messages = "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()[:5]
        )
        raise ReviewError(422, f"invalid correction: {messages}") from None

    reasons = [f"missing_{name}" for name in REQUIRED_FIELDS if getattr(fields, name) in (None, "")]
    reasons.extend(fields.arithmetic_issues(settings.invoice_amount_tolerance))
    vendor_key, number_key = invoice_keys(fields.vendor_name, fields.invoice_number)
    duplicate_of, duplicate_reasons = find_duplicates(session, item.document_id, vendor_key, fields)
    reasons.extend(duplicate_reasons)
    # A doubt about a field stays until the reviewer changes that field (or approves outright).
    reasons.extend(
        reason
        for reason in item.reasons
        for prefix in ("conflict_", "ambiguous_", "low_confidence_")
        if reason.startswith(prefix) and reason.removeprefix(prefix) not in changes
    )
    if item.document.injection_flagged:
        reasons.append("possible_prompt_injection")
    remaining = sorted(set(reasons))

    provenance = dict(invoice.field_provenance or {})
    for name in changes:
        provenance[name] = {"source": "human", "confidence": 1.0}

    invoice.vendor_name = fields.vendor_name
    invoice.vendor_key = vendor_key
    invoice.invoice_number = fields.invoice_number
    invoice.invoice_number_key = number_key
    invoice.invoice_date = fields.invoice_date
    invoice.due_date = fields.due_date
    invoice.currency = fields.currency
    invoice.subtotal = fields.subtotal
    invoice.tax = fields.tax
    invoice.total = fields.total
    invoice.duplicate_of_id = duplicate_of
    invoice.field_provenance = provenance
    invoice.confidence = 1.0 if not remaining else invoice.confidence
    invoice.status = "pending_review" if remaining else "approved"

    if remaining:
        item.reasons = remaining
        session.commit()
        return item, {
            "changes": changes,
            "remaining_reasons": remaining,
            "status": "pending_review",
        }

    _resolve(item, {"action": "correct", "changes": changes}, "corrected")
    session.commit()
    return item, {"changes": changes, "remaining_reasons": [], "status": "approved"}


def _open_item(session: Session, review_id: int) -> ReviewItem:
    item = session.scalar(select(ReviewItem).where(ReviewItem.id == review_id))
    if item is None:
        raise ReviewError(404, "review item not found")
    if item.status != "open":
        raise ReviewError(409, f"review item is already {item.status}")
    return item


def _resolve(item: ReviewItem, resolution: dict[str, Any], status: str) -> None:
    item.status = status
    item.resolution = resolution
    item.resolved_at = datetime.now(UTC)


def _line(line: Any) -> LineItem:
    return LineItem(
        description=line.description,
        quantity=line.quantity,
        unit_price=line.unit_price,
        amount=line.amount,
    )


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    return value
