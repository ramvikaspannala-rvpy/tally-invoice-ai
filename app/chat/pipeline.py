"""One chat turn = a LangChain runnable sequence. Every stage becomes a named step in LangSmith:

    chat_turn
      ├─ 1_ingest_documents      read files -> mask -> Groq extraction (child runs: extract_document)
      ├─ 2_understand_request    Groq intent (child run: understand_request) with a rules fallback
      ├─ 3_run_action            reconcile_engine_decimal (tool run, NO AI) or grounded Q&A
      └─ 4_compose_reply         final answer assembled from verified results

Raw uploaded bytes and the browser-held state are kept in a private Turn object (a ContextVar),
so they never appear in the traced inputs/outputs. Only summaries do.
"""
from __future__ import annotations

import base64
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Optional

from langchain_core.runnables import RunnableLambda
from langsmith import traceable

from app.audit import log_event
from app.chat.board import build_board
from app.chat.intent import Intent, parse_intent
from app.chat.responder import (HELP_TEXT, answer_question, render_documents, render_reconciliation)
from app.chat.service import Upload, ingest_uploads, pick_pair
from app.chat.session import Session
from app.reconciliation.engine import ReconciliationResult, reconcile
from app.reports.pdf_report import build_report_pdf
from app.schemas import Document
from app.tracing import chat_run_config, flush_traces, new_run_id, tracing_enabled


@dataclass
class Turn:
    session: Session
    message: str
    uploads: list[Upload]
    llm: Any = None
    new_docs: list[Document] = field(default_factory=list)
    parts: list[str] = field(default_factory=list)
    attachments: list[dict] = field(default_factory=list)
    intent: Optional[Intent] = None
    verdict: Optional[str] = None
    board: Optional[dict] = None


_TURN: ContextVar[Turn] = ContextVar("invoice_ai_turn")


# ---------- the deterministic engine, shown in LangSmith as a TOOL run ----------
def _engine_inputs(inputs: dict) -> dict:
    out = {}
    for side in ("left", "right"):
        d: Document = inputs[side]
        out[side] = {"label": d.label, "line_items": len(d.lines)}
    return out


def _engine_outputs(outputs: dict) -> dict:
    r = outputs if isinstance(outputs, ReconciliationResult) else outputs.get("output")
    bad = [{"where": lr.left_line or lr.right_line, "field": f.field, "left": f.left, "right": f.right,
            "status": f.status.value}
           for lr in r.lines for f in lr.fields if f.status.value in ("mismatch", "missing", "manual_review")]
    return {"verdict": r.verdict.value, "counts": r.counts(), "calculation": "python Decimal, no AI",
            "differences": bad[:40]}


@traceable(run_type="tool", name="reconcile_engine_decimal", tags=["deterministic", "decimal"],
           process_inputs=_engine_inputs, process_outputs=_engine_outputs)
def reconcile_traced(left: Document, right: Document) -> ReconciliationResult:
    return reconcile(left, right)


# ---------- stages ----------
def _ingest(inp: dict) -> dict:
    t = _TURN.get()
    notes, added = ingest_uploads(t.session, t.uploads, llm=t.llm)
    t.new_docs = added
    t.parts += notes
    return {"message": t.message, "documents_added": [d.label for d in added],
            "problems": [n for n in notes if n.startswith("Could not")]}


def _understand(prev: dict) -> dict:
    t = _TURN.get()
    names = [f"{d.doc_id}: {d.label}" for d in t.session.docs.values()]
    t.intent = parse_intent(t.message, bool(t.new_docs), names, llm=t.llm)
    if t.session.title == "New conversation":
        t.session.title = (t.message[:40] or (t.new_docs[0].label if t.new_docs else "New conversation"))
    return t.intent.model_dump()


def _act(intent_dict: dict) -> dict:
    t = _TURN.get()
    s, intent = t.session, t.intent
    assert intent is not None
    out: dict = {"action": intent.action}
    if t.uploads and not t.new_docs and not t.message:
        return out  # only failures, already reported
    if intent.action == "clear_session":
        s.clear_documents()
        t.parts.append("Done. I removed all documents and results from this conversation.")
    elif intent.action == "help":
        t.parts.append(HELP_TEXT)
    elif intent.action == "list_documents":
        t.parts.append(render_documents(list(s.docs.values())))
    elif intent.action in ("reconcile", "compare"):
        pair, err = pick_pair(s, intent, t.new_docs)
        if err or not pair:
            t.parts.append(err or "I could not find two documents to compare.")
        else:
            left, right = pair
            result = reconcile_traced(left, right)
            s.last_pair = (left.doc_id, right.doc_id)
            t.verdict = result.verdict.value
            title = "Comparison" if left.doc_type == right.doc_type else "Reconciliation"
            t.parts.append(render_reconciliation(result, intent.style, intent.focus, title))
            t.board = build_board(result, left, right, intent.focus, intent.style)
            out.update(verdict=t.verdict, reconciled=[left.label, right.label])
            log_event("reconciliation", left=left.doc_id, right=right.doc_id, verdict=t.verdict)
            if intent.pdf:
                pdf = build_report_pdf(result, intent.focus)
                name = f"reconciliation_{left.number or left.doc_id}_vs_{right.number or right.doc_id}.pdf"
                t.attachments.append({"name": name, "mime": "application/pdf",
                                      "data_b64": base64.b64encode(pdf).decode("ascii")})
                t.parts.append("Your PDF report is ready to download below.")
    else:
        if t.message:
            t.parts.append(answer_question(t.message, list(s.docs.values()), s.last_result(), s.history, llm=t.llm))
        elif not t.new_docs:
            t.parts.append(HELP_TEXT)
    if t.new_docs and not t.message and intent.action != "reconcile" and not t.verdict:
        t.parts.append("What would you like me to do with them? For example: *Reconcile these*.")
    return out


def _compose(prev: dict) -> dict:
    t = _TURN.get()
    reply = "\n\n".join(p for p in t.parts if p)
    if t.session.restore_note:
        reply = f"_{t.session.restore_note}_\n\n{reply}"
    if t.message or t.uploads:
        t.session.remember("user", t.message or "(attached files)")
    t.session.remember("assistant", reply)
    return {"reply": reply, "verdict": t.verdict, "title": t.session.title,
            "documents": [d.label for d in t.session.docs.values()]}


chat_chain = (
    RunnableLambda(_ingest, name="1_ingest_documents")
    | RunnableLambda(_understand, name="2_understand_request")
    | RunnableLambda(_act, name="3_run_action")
    | RunnableLambda(_compose, name="4_compose_reply")
)


def run_chat_turn(session: Session, message: str, uploads: list[Upload], conversation_id: str = "",
                  llm: Any = None) -> dict:
    """Run one turn and return the API response (reply, board, attachments, updated state, trace id)."""
    message = (message or "").strip()
    session.turn += 1
    turn = Turn(session=session, message=message, uploads=uploads, llm=llm)
    token = _TURN.set(turn)
    run_id = new_run_id()
    try:
        summary_in = {"message": message, "files": [{"name": u.filename, "bytes": len(u.data)} for u in uploads],
                      "documents_in_conversation": len(session.docs)}
        out = chat_chain.invoke(summary_in, config=chat_run_config(run_id, conversation_id, session.turn, len(uploads)))
    finally:
        _TURN.reset(token)
        flush_traces()
    log_event("chat_turn", conversation=conversation_id or "anonymous", turn=session.turn,
              action=turn.intent.action if turn.intent else None, files=len(uploads), traced=tracing_enabled())
    return {"reply": out["reply"], "verdict": turn.verdict, "title": session.title, "board": turn.board,
            "attachments": turn.attachments, "documents": session.doc_summaries(), "state": session.to_state(),
            "run_id": run_id if tracing_enabled() else None, "traced": tracing_enabled()}
