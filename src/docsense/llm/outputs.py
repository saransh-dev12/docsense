"""Typed structured-output contracts. Every model answer is validated against one of these."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClassificationOutput(_Strict):
    doc_type: Literal["invoice", "menu", "policy", "sop", "other"]
    confidence: float = Field(ge=0.0, le=1.0)


class InvoiceFieldsOutput(_Strict):
    vendor_name: str = Field(max_length=200)
    vendor_confidence: float = Field(ge=0.0, le=1.0)
    invoice_number: str = Field(max_length=64)
    invoice_number_confidence: float = Field(ge=0.0, le=1.0)
    invoice_date: str = Field(max_length=10)
    invoice_date_confidence: float = Field(ge=0.0, le=1.0)
    total: str = Field(max_length=20)
    total_confidence: float = Field(ge=0.0, le=1.0)


class AnswerOutput(_Strict):
    answerable: bool
    answer: str = Field(max_length=1200)
    citation_ids: list[str] = Field(max_length=8)
