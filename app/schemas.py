"""Pydantic models. Money is always Decimal. None means 'not stated' (never guessed)."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

MONEY_FIELDS_LINE = (
    "quantity", "unit_price", "discount_percent", "discount_amount", "taxable_amount",
    "gst_rate", "cgst", "sgst", "igst", "utgst", "other_charges", "line_total",
)
MONEY_FIELDS_DOC = ("subtotal", "other_charges", "total_tax", "round_off", "total")


def to_decimal(value) -> Optional[Decimal]:
    """Safe conversion. Garbage becomes None (= missing), never a wrong number."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    text = str(value).strip()
    if not text or text.lower() in {"null", "none", "n/a", "na", "-", "—"}:
        return None
    negative = text.startswith("(") and text.endswith(")")
    text = re.sub(r"(?i)(rs\.?|inr|₹|%)", "", text).replace(",", "").replace("(", "").replace(")", "").strip()
    try:
        d = Decimal(text)
    except InvalidOperation:
        return None
    return -d if negative else d


class LineItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    line_no: Optional[int] = None
    description: Optional[str] = None
    hsn_sac: Optional[str] = None
    quantity: Optional[Decimal] = None
    unit_price: Optional[Decimal] = None
    discount_percent: Optional[Decimal] = None
    discount_amount: Optional[Decimal] = None
    taxable_amount: Optional[Decimal] = None
    gst_rate: Optional[Decimal] = None
    cgst: Optional[Decimal] = None
    sgst: Optional[Decimal] = None
    igst: Optional[Decimal] = None
    utgst: Optional[Decimal] = None
    other_charges: Optional[Decimal] = None
    line_total: Optional[Decimal] = None

    @field_validator(*MONEY_FIELDS_LINE, mode="before")
    @classmethod
    def _money(cls, v):
        return to_decimal(v)

    @field_validator("hsn_sac", "description", mode="before")
    @classmethod
    def _text(cls, v):
        if v is None:
            return None
        v = str(v).strip()
        return v or None

    @field_validator("line_no", mode="before")
    @classmethod
    def _int(cls, v):
        try:
            return int(v) if v is not None else None
        except (TypeError, ValueError):
            return None


class Document(BaseModel):
    model_config = ConfigDict(extra="ignore")

    doc_id: str = ""
    filename: str = ""
    doc_type: Literal["invoice", "purchase_order", "other"] = "other"
    number: Optional[str] = None
    date: Optional[str] = None
    supplier_name: Optional[str] = None
    supplier_gstin: Optional[str] = None
    buyer_name: Optional[str] = None
    buyer_gstin: Optional[str] = None
    place_of_supply: Optional[str] = None
    supply_type: Literal["intra_state", "inter_state", "unknown"] = "unknown"
    currency: Optional[str] = None
    lines: list[LineItem] = Field(default_factory=list)
    subtotal: Optional[Decimal] = None
    other_charges: Optional[Decimal] = None
    total_tax: Optional[Decimal] = None
    round_off: Optional[Decimal] = None
    total: Optional[Decimal] = None
    extraction_notes: list[str] = Field(default_factory=list)

    @field_validator(*MONEY_FIELDS_DOC, mode="before")
    @classmethod
    def _money(cls, v):
        return to_decimal(v)

    @field_validator("doc_type", mode="before")
    @classmethod
    def _doc_type(cls, v):
        v = str(v or "").lower().replace(" ", "_")
        if "purchase" in v or v in {"po"}:
            return "purchase_order"
        if "invoice" in v or "bill" in v:
            return "invoice"
        return "other"

    @field_validator("supply_type", mode="before")
    @classmethod
    def _supply(cls, v):
        v = str(v or "").lower()
        if v.startswith("intra"):
            return "intra_state"
        if v.startswith("inter"):
            return "inter_state"
        return "unknown"

    @field_validator("lines", mode="before")
    @classmethod
    def _lines(cls, v):
        return v or []

    @field_validator("extraction_notes", mode="before")
    @classmethod
    def _notes(cls, v):
        return v if isinstance(v, list) else []

    @field_validator("number", "date", "supplier_name", "supplier_gstin", "buyer_name",
                     "buyer_gstin", "place_of_supply", "currency", mode="before")
    @classmethod
    def _opt_text(cls, v):
        if v is None:
            return None
        v = str(v).strip()
        return v or None

    @property
    def label(self) -> str:
        kind = {"invoice": "Invoice", "purchase_order": "PO"}.get(self.doc_type, "Document")
        return f"{kind} {self.number}" if self.number else f"{kind} ({self.filename})"
