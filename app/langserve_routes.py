"""LangServe: the LangChain runnables exposed as REST endpoints (with interactive playgrounds)."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from app.chat.intent import parse_intent
from app.extraction.llm_extract import extract_document
from app.reconciliation.engine import reconcile
from app.schemas import Document

log = logging.getLogger("invoice_ai")


class ReconcileInput(BaseModel):
    left: Document
    right: Document


class ExtractInput(BaseModel):
    text: str
    filename: str = "document.txt"


class IntentInput(BaseModel):
    message: str


def _reconcile(inp: Any) -> dict:
    inp = ReconcileInput.model_validate(inp) if not isinstance(inp, ReconcileInput) else inp
    r = reconcile(inp.left, inp.right)
    return {"verdict": r.verdict.value, "counts": r.counts(),
            "differences": [{"where": lr.left_line or lr.right_line, "field": f.field, "left": f.left, "right": f.right,
                             "status": f.status.value, "note": f.note}
                            for lr in r.lines for f in lr.fields if f.status.value in ("mismatch", "missing", "manual_review")]}


def _extract(inp: Any) -> dict:
    inp = ExtractInput.model_validate(inp) if not isinstance(inp, ExtractInput) else inp
    doc, _ = extract_document(inp.text, inp.filename)
    return doc.model_dump(mode="json")


def _intent(inp: Any) -> dict:
    inp = IntentInput.model_validate(inp) if not isinstance(inp, IntentInput) else inp
    return parse_intent(inp.message, False, []).model_dump()


reconcile_chain = RunnableLambda(_reconcile, name="reconcile_engine").with_types(input_type=ReconcileInput, output_type=dict)
extract_chain = RunnableLambda(_extract, name="extract_document_chain").with_types(input_type=ExtractInput, output_type=dict)
intent_chain = RunnableLambda(_intent, name="understand_request_chain").with_types(input_type=IntentInput, output_type=dict)


def mount_langserve(app: FastAPI) -> bool:
    try:
        from langserve import add_routes

        add_routes(app, reconcile_chain, path="/langserve/reconcile")
        add_routes(app, extract_chain, path="/langserve/extract")
        add_routes(app, intent_chain, path="/langserve/intent")
        return True
    except Exception as e:  # LangServe is optional for the core app
        log.warning("LangServe routes were not mounted: %s: %s", type(e).__name__, e)
        return False
