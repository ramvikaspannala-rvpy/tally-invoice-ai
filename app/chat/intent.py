"""Understand what the user wants. LLM first (structured JSON), keyword rules as a safe fallback."""
from __future__ import annotations

import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from app.exceptions import AppError
from app.llm import llm_available, run_json

Focus = Literal["gst", "quantity", "price", "discount", "hsn", "description", "totals", "other_charges", "taxable"]


class Intent(BaseModel):
    action: Literal["reconcile", "compare", "question", "list_documents", "clear_session", "help"] = "question"
    style: Literal["default", "short", "detailed", "table"] = "default"
    focus: list[Focus] = Field(default_factory=list)
    pdf: bool = False
    documents: list[str] = Field(default_factory=list)
    source: str = "rules"


_FOCUS_RULES: list[tuple[str, str]] = [
    (r"\b(gst|cgst|sgst|igst|utgst|tax(es)?)\b", "gst"),
    (r"\b(quantity|quantities|qty)\b", "quantity"),
    (r"\b(unit price|prices?|rates?\b(?!\s*of\s*gst))", "price"),
    (r"\bdiscounts?\b", "discount"),
    (r"\b(hsn|sac)\b", "hsn"),
    (r"\b(descriptions?|products?|items? names?)\b", "description"),
    (r"\b(totals?|grand total|subtotal)\b", "totals"),
    (r"\b(other charges|freight|shipping|packing)\b", "other_charges"),
    (r"\btaxable\b", "taxable"),
]


def rule_intent(message: str, has_new_docs: bool = False) -> Intent:
    m = (message or "").lower().strip()
    it = Intent(source="rules")
    if re.search(r"\bpdf\b", m):
        it.pdf = True
    if re.search(r"\btables?\b|tabular", m):
        it.style = "table"
    elif re.search(r"\b(short|brief|briefly|summary|summari[sz]e|tl;?dr|quick)\b", m):
        it.style = "short"
    elif re.search(r"\b(explain|every|each|detail(ed)?|in depth|why|full)\b", m):
        it.style = "detailed"
    for pattern, name in _FOCUS_RULES:
        if re.search(pattern, m) and name not in it.focus:
            it.focus.append(name)  # type: ignore[arg-type]
    if re.search(r"\b(clear|reset|start over|new session|forget (everything|all))\b", m) and not re.search(r"\b(clear|reset)\b.*\b(mismatch|difference)", m):
        it.action = "clear_session"
    elif re.search(r"\b(help|what can you do|how do (i|you)|supported (formats|files)|which files)\b", m):
        it.action = "help"
    elif re.search(r"\b(list|show)\b.*\b(documents?|files?|uploads?|uploaded)\b|^(what|which)\s+(documents?|files?)\b|\b(documents?|files?)\b.*\b(uploaded|loaded)\b", m) and not re.search(r"mismatch|differ", m):
        it.action = "list_documents"
    elif re.search(r"\bcompare\b.*\b(two|2|both)?\s*(invoices?|pos|purchase orders?|documents?)\b", m) and not re.search(r"\bpo\b|purchase order", m.replace("purchase orders", "")):
        it.action = "compare"
    elif re.search(r"\b(reconcile|reconciliation|match(es|ed)?|mismatch(es)?|verify|check|differences?|differ|discrepanc|compare|validate|report|explain|table|summary|summari[sz]e|short|gst|pdf)\b", m):
        it.action = "reconcile"
    elif not m and has_new_docs:
        it.action = "reconcile"
    else:
        it.action = "question"
    if not m and has_new_docs:
        it.action = "reconcile"
    for ref in re.findall(r"\b(INV[-\w/]*\d[-\w/]*|PO[-\w/]*\d[-\w/]*|D\d+)\b", message or "", flags=re.I):
        it.documents.append(ref)
    return it


def parse_intent(message: str, has_new_docs: bool, doc_names: list[str], llm: Any = None) -> Intent:
    rules = rule_intent(message, has_new_docs)
    if not message.strip() or not (llm or llm_available()):
        return rules
    system = (
        "You classify a user's request to an invoice/purchase-order reconciliation assistant. Return ONLY JSON:\n"
        '{"action": "reconcile|compare|question|list_documents|clear_session|help",\n'
        ' "style": "default|short|detailed|table",\n'
        ' "focus": [subset of "gst","quantity","price","discount","hsn","description","totals","other_charges","taxable"],\n'
        ' "documents": [document ids/numbers/filenames the user names, else empty]}\n'
        "reconcile = check an invoice against a purchase order (or explain/summarise/tabulate those results). "
        "compare = compare two documents of the same type (e.g. two invoices). "
        "question = any other question about the uploaded documents. "
        "style: short for brief/summary, table for tables, detailed for 'explain every'/'in detail', otherwise default. "
        "focus is empty unless the user limits the answer to certain fields."
    )
    human = f"Documents in this session: {doc_names or 'none'}\nNew files uploaded this turn: {has_new_docs}\nUser message: {message}"
    try:
        data = run_json(system, human, llm=llm, attempts=1, purpose="understand_request")
        it = Intent.model_validate({**{k: v for k, v in data.items() if k in Intent.model_fields}, "pdf": False})
        it.source = "llm"
    except (AppError, ValidationError, ValueError):
        return rules
    it.pdf = rules.pdf  # PDF only when the user literally asks for a PDF
    if not it.documents:
        it.documents = rules.documents
    if rules.action in ("clear_session", "help", "list_documents"):
        it.action = rules.action  # unambiguous commands never depend on the model
    return it
