"""Turns verified engine results into readable answers. All numbers come from the engine."""
from __future__ import annotations

import json
from typing import Any, Optional

from app.exceptions import AppError
from app.llm import llm_available, run_text
from app.reconciliation.engine import (FIELD_LABELS, FOCUS_FIELDS, CORE_FIELDS, FieldResult, ReconciliationResult,
                                       Status, Verdict, aggregate)
from app.schemas import Document

STATUS_LABEL = {Status.MATCH: "Match", Status.MISMATCH: "Mismatch", Status.MISSING: "Missing",
                Status.NOT_APPLICABLE: "Not applicable", Status.MANUAL_REVIEW: "Manual review"}
FOCUS_NAMES = {"gst": "GST", "quantity": "quantity", "price": "unit price", "discount": "discount", "hsn": "HSN/SAC",
               "description": "description", "totals": "totals", "other_charges": "other charges", "taxable": "taxable amount"}


def _v(x: Optional[str]) -> str:
    return x if x not in (None, "") else "not stated"


def _focus_set(focus: list[str]) -> Optional[set[str]]:
    if not focus:
        return None
    s: set[str] = set()
    for f in focus:
        s |= FOCUS_FIELDS.get(f, set())
    return s


def _rows(result: ReconciliationResult, focus: list[str]) -> list[tuple[str, str, FieldResult]]:
    """(line tag, line name, field) for every field in scope."""
    want = _focus_set(focus)
    rows = []
    for f in result.doc_fields:
        if want is None or f.field in want:
            rows.append(("Document", "Document", f))
    for lr in result.lines:
        name = (lr.left_line or lr.right_line or "").split(": ", 1)[-1]
        tag = (lr.left_line or lr.right_line or "?").split(":")[0]
        for f in lr.fields:
            if want is None or f.field in want:
                rows.append((f"Line {tag}", name, f))
    return rows


def _verdict_for(result: ReconciliationResult, focus: list[str]) -> Verdict:
    if not focus:
        return result.verdict
    rows = _rows(result, focus)
    statuses = [f.status for _, _, f in rows]
    return aggregate(statuses, ratio_statuses=[f.status for _, _, f in rows if f.field in CORE_FIELDS] or None)


def _bad(rows):
    return [r for r in rows if r[2].status not in (Status.MATCH, Status.NOT_APPLICABLE)]


def _describe(f: FieldResult, a: str, b: str) -> str:
    if f.status == Status.MISMATCH:
        base = f"{f.label}: {_v(f.left)} vs {_v(f.right)}"
        return base + (f" ({f.note.split(' (')[0].rstrip('.')})" if f.note and "Difference" not in f.note else "")
    if f.status == Status.MISSING:
        return f.note.rstrip(".") or f"{f.label} not stated"
    if f.status == Status.MANUAL_REVIEW:
        return f"{f.label}: needs manual review ({_v(f.left)} vs {_v(f.right)})"
    return f.label


def _sentence(tag: str, f: FieldResult) -> str:
    loc = "" if tag == "Document" else f"{tag}, "
    if f.status == Status.MISMATCH:
        return f"{loc}**{f.label}** — {_v(f.left)} vs {_v(f.right)}. {f.note}"
    if f.status == Status.MISSING:
        return f"{loc}**{f.label}** — {f.note}"
    if f.status == Status.MANUAL_REVIEW:
        return f"{loc}**{f.label}** — {_v(f.left)} vs {_v(f.right)}. {f.note} A person should decide."
    if f.status == Status.NOT_APPLICABLE:
        return f"{loc}**{f.label}** — {f.note}"
    return f"{loc}**{f.label}** — matches ({_v(f.left)})."


def _issues_block(result: ReconciliationResult, detailed: bool) -> list[str]:
    out = []
    for label, issues, checks in ((result.left_label, result.left_issues, result.left_checks),
                                  (result.right_label, result.right_issues, result.right_checks)):
        if issues:
            out.append(f"\n**Arithmetic check on {label}** found {len(issues)} internal inconsistenc{'y' if len(issues) == 1 else 'ies'}:")
            for i in issues:
                comp = f" (recalculated: {i.computed})" if i.computed else ""
                out.append(f"- {i.where}, {FIELD_LABELS.get(i.field, i.field)}: stated {_v(i.stated)}{comp}. {i.note}")
        elif detailed:
            out.append(f"\n**Arithmetic check on {label}:** all {checks} verifiable calculations are correct.")
    return out


def render_reconciliation(result: ReconciliationResult, style: str = "default", focus: Optional[list[str]] = None,
                          title: str = "Reconciliation") -> str:
    focus = focus or []
    a, b = result.left_label, result.right_label
    rows = _rows(result, focus)
    verdict = _verdict_for(result, focus)
    scope = f" — {', '.join(FOCUS_NAMES[f] for f in focus)} only" if focus else ""
    head = f"**{title}: {a} vs {b}{scope}**\n**Result: {verdict.value}**"
    counts = {s: sum(1 for _, _, f in rows if f.status == s) for s in Status}
    count_line = (f"{counts[Status.MATCH]} fields match, {counts[Status.MISMATCH]} differ, {counts[Status.MISSING]} missing, "
                  f"{counts[Status.MANUAL_REVIEW]} need manual review, {counts[Status.NOT_APPLICABLE]} not applicable.")
    bad = _bad(rows)
    unmatched = [lr for lr in result.lines if lr.left_line is None or lr.right_line is None]
    if style == "short":
        out = [head, count_line]
        if not focus and unmatched:
            out.append(f"{len(unmatched)} line item(s) exist in only one document.")
        top = sorted(bad, key=lambda r: (r[2].status != Status.MISMATCH, r[0] != "Document"))[:4]
        if top:
            out.append("\nMain issues:")
            out += [f"- {t if t == 'Document' else t}: {_describe(f, a, b)}" for t, _, f in top]
            if len(bad) > len(top):
                out.append(f"- …and {len(bad) - len(top)} more. Ask me to explain every mismatch or show a table.")
        elif not bad:
            out.append("Nothing needs attention in this scope.")
        return "\n".join(out)

    if style == "table":
        out = [head, ""]
        if not focus:
            out += ["| Line | Item | Result |", "|---|---|---|"]
            for lr in result.lines:
                tag = (lr.left_line or lr.right_line or "?").split(":")[0]
                nm = (lr.left_line or lr.right_line or "").split(": ", 1)[-1]
                out.append(f"| {tag} | {nm} | {lr.verdict.value} |")
            out.append("")
        if bad:
            out += [f"| Where | Field | {a} | {b} | Status | Note |", "|---|---|---|---|---|---|"]
            for t, nm, f in bad:
                note = f.note.replace("|", "/")
                out.append(f"| {t} | {f.label} | {_v(f.left)} | {_v(f.right)} | {STATUS_LABEL[f.status]} | {note} |")
        else:
            out.append("No differences in this scope.")
        out += _issues_block(result, False) if not focus else []
        return "\n".join(out)

    if style == "detailed":
        out = [head, count_line, ""]
        if not bad:
            out.append("Everything in this scope matches or is genuinely not applicable.")
        else:
            out.append("**Every difference explained:**")
            for t, nm, f in bad:
                out.append(f"- {_sentence(t, f)}")
        if not focus:
            for lr in unmatched:
                out.append(f"- **{(lr.left_line or lr.right_line)}** — {lr.note}")
            out.append(f"\n**Tax type:** " + "; ".join(f"{k}: {_regime_text(v)}" for k, v in result.regimes.items()) + ".")
        na = [(t, f) for t, _, f in rows if f.status == Status.NOT_APPLICABLE and f.field in ("cgst", "sgst", "igst", "utgst")]
        if na:
            seen = sorted({f.label for _, f in na})
            out.append(f"Not applicable (not missing): {', '.join(seen)} — they do not apply to this type of supply.")
        out += _issues_block(result, True)
        return "\n".join(out)

    # default
    out = [head, count_line, ""]
    if focus:
        if bad:
            out += [f"- {_sentence(t, f)}" for t, _, f in bad]
        else:
            out.append("No differences in this scope.")
    else:
        out.append("**Line by line**")
        for lr in result.lines:
            name = lr.left_line or lr.right_line
            if lr.left_line is None or lr.right_line is None:
                out.append(f"- **{name}** — {lr.verdict.value}. {lr.note}")
                continue
            bad_f = [f for f in lr.fields if f.status not in (Status.MATCH, Status.NOT_APPLICABLE)]
            core_first = sorted(bad_f, key=lambda f: f.field not in CORE_FIELDS)
            if not bad_f:
                out.append(f"- **{name}** — {lr.verdict.value}")
            else:
                shown = "; ".join(_describe(f, a, b) for f in core_first[:3])
                more = f"; +{len(core_first) - 3} related" if len(core_first) > 3 else ""
                out.append(f"- **{name}** — {lr.verdict.value}: {shown}{more}")
        doc_bad = [f for f in result.doc_fields if f.status not in (Status.MATCH, Status.NOT_APPLICABLE)]
        out.append("\n**Document totals**")
        if doc_bad:
            out += [f"- {_sentence('Document', f)}" for f in doc_bad]
        else:
            out.append("- Subtotal, tax and total all agree.")
    out += _issues_block(result, False)
    out.append("\n_You can ask for a short summary, a table, an explanation of every mismatch, only GST differences, or a PDF report._")
    return "\n".join(out)


def _regime_text(code: str) -> str:
    return {"intra": "intra-state (CGST + SGST)", "intra_ut": "union territory (CGST + UTGST)",
            "inter": "inter-state (IGST)", "unknown": "could not be determined"}.get(code, code)


def render_documents(docs: list[Document]) -> str:
    if not docs:
        return "No documents are loaded in this conversation yet. Attach an invoice and a purchase order with the paperclip."
    lines = ["**Documents in this conversation**"]
    for d in docs:
        total = f", total {d.total:,.2f}" if d.total is not None else ""
        lines.append(f"- **{d.doc_id}** · {d.label} · {len(d.lines)} line item(s){total} · _{d.filename}_")
    return "\n".join(lines)


def render_upload_summary(d: Document, notes: list[str], masked: dict[str, int]) -> str:
    total = f", total {d.total:,.2f}" if d.total is not None else ""
    s = f"Read **{d.label}** ({d.filename}): {len(d.lines)} line item(s){total}."
    if masked:
        s += f" Sensitive details were masked before AI processing ({', '.join(f'{k}×{v}' for k, v in masked.items())})."
    extra = list(notes) + list(d.extraction_notes)
    if extra:
        s += "\n" + "\n".join(f"  - Note: {n}" for n in extra[:5])
    return s


HELP_TEXT = """I reconcile invoices against purchase orders and answer follow-up questions about them.

**How to use me**
1. Attach documents with the paperclip (or drag them in): an invoice and a purchase order.
2. Ask in plain language, for example: *"Reconcile these"*, *"Give me a short summary"*, *"Show the results in a table"*, *"Explain only GST differences"*, *"Compare the two invoices"*, *"Generate a PDF report"*.
3. Keep asking follow-ups. You do not need to upload the documents again in this conversation.

**Supported files:** text-based PDF, Excel (.xlsx), CSV, TXT, and structured JSON, up to 10 MB each. Scanned PDFs and images need an OCR engine; if it is not installed here, I will tell you rather than guess.

All amounts are calculated by verified Python code. I never invent values that a document does not state."""


def answer_question(question: str, docs: list[Document], result: Optional[ReconciliationResult],
                    history: list[dict], llm: Any = None) -> str:
    if not docs:
        return "I do not have any documents yet. Attach an invoice and a purchase order and I can answer questions about them."
    if not (llm or llm_available()):
        return ("I can reconcile and explain without the AI model, but free-form questions need it. "
                "Add your Groq key to the .env file to enable them.\n\n" + render_documents(docs))
    facts = {"documents": [json.loads(d.model_dump_json(exclude={"extraction_notes"})) for d in docs]}
    if result is not None:
        facts["last_reconciliation"] = {
            "between": [result.left_label, result.right_label], "verdict": result.verdict.value,
            "differences": [{"where": t, "field": f.label, "left": f.left, "right": f.right, "status": f.status.value, "note": f.note}
                            for t, _, f in _bad(_rows(result, []))],
            "arithmetic_issues": [i.__dict__ for i in result.left_issues + result.right_issues]}
    system = ("You are a careful financial-document assistant. Answer ONLY from the FACTS JSON. "
              "Never calculate new numbers, never guess, never invent missing values. If the answer is not in the facts, say it is not available "
              "in the uploaded documents. Quote numbers exactly as given. Keep answers short and clear. Use markdown tables only if asked.")
    recent = "\n".join(f"{m['role']}: {m['content'][:400]}" for m in history[-6:])
    human = f"FACTS:\n{json.dumps(facts, default=str)[:24000]}\n\nRecent conversation:\n{recent}\n\nQuestion: {question}"
    try:
        return run_text(system, human, llm=llm, purpose="grounded_answer")
    except AppError as e:
        return f"I could not reach the AI model ({e}). I can still reconcile and explain the documents directly."
