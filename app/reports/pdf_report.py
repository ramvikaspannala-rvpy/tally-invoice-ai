"""PDF report built with PyMuPDF (already in the stack). Only created when the user asks for it."""
from __future__ import annotations

import io
from datetime import datetime
from html import escape
from typing import Optional

import pymupdf as fitz  # PyMuPDF

from app.chat.responder import STATUS_LABEL, _bad, _regime_text, _rows, _v
from app.reconciliation.engine import ReconciliationResult, Status

CSS = """
body { font-family: sans-serif; font-size: 9pt; color: #14213d; }
h1 { font-size: 18pt; color: #14213d; margin-bottom: 2pt; }
h2 { font-size: 12pt; color: #1b4d3e; margin-top: 12pt; margin-bottom: 3pt; }
p.sub { color: #5b6770; margin-top: 0; }
table { border-collapse: collapse; width: 100%; }
th { background-color: #1b4d3e; color: #ffffff; text-align: left; padding: 3pt; font-size: 8pt; }
td { border-bottom: 0.5pt solid #c9d3c6; padding: 3pt; font-size: 8pt; vertical-align: top; }
.verdict { font-size: 13pt; font-weight: bold; }
.m { color: #1f7a52; } .x { color: #b3392f; } .w { color: #9a6a12; } .r { color: #5b4bb0; } .n { color: #6b7a80; }
"""
CLS = {Status.MATCH: "m", Status.MISMATCH: "x", Status.MISSING: "w", Status.MANUAL_REVIEW: "r", Status.NOT_APPLICABLE: "n"}


def _table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def build_report_html(result: ReconciliationResult, focus: Optional[list[str]] = None) -> str:
    a, b = escape(result.left_label), escape(result.right_label)
    rows = _rows(result, focus or [])
    counts = {s: sum(1 for _, _, f in rows if f.status == s) for s in Status}
    parts = [
        "<h1>Reconciliation Report</h1>",
        f"<p class='sub'>{a} &nbsp;vs&nbsp; {b} &nbsp;|&nbsp; Generated {datetime.now().strftime('%d %b %Y, %H:%M')}</p>",
        f"<p class='verdict'>Result: {escape(result.verdict.value)}</p>",
        _table(["Match", "Mismatch", "Missing", "Manual review", "Not applicable"],
               [[str(counts[s]) for s in (Status.MATCH, Status.MISMATCH, Status.MISSING, Status.MANUAL_REVIEW, Status.NOT_APPLICABLE)]]),
        "<h2>Tax treatment</h2><p>" + "; ".join(f"{escape(k)}: {escape(_regime_text(v))}" for k, v in result.regimes.items()) + ".</p>",
        "<h2>Line items</h2>",
        _table(["Line", a, b, "Result"],
               [[escape(lr.left_line.split(':')[0] if lr.left_line else '-'), escape(lr.left_line or "only in other document"),
                 escape(lr.right_line or "only in other document"), escape(lr.verdict.value)] for lr in result.lines]),
        "<h2>Differences and items needing attention</h2>",
    ]
    bad = _bad(rows)
    if bad:
        parts.append(_table(["Where", "Field", a, b, "Status", "Note"],
                            [[escape(t), escape(f.label), escape(_v(f.left)), escape(_v(f.right)),
                              f"<span class='{CLS[f.status]}'>{STATUS_LABEL[f.status]}</span>", escape(f.note)] for t, _, f in bad]))
    else:
        parts.append("<p>No differences in this scope.</p>")
    parts.append("<h2>Arithmetic checks</h2>")
    for label, issues, checks in ((result.left_label, result.left_issues, result.left_checks),
                                  (result.right_label, result.right_issues, result.right_checks)):
        if issues:
            parts.append(f"<p><b>{escape(label)}</b>: {len(issues)} inconsistenc{'y' if len(issues) == 1 else 'ies'} found.</p>")
            parts.append(_table(["Where", "Field", "Stated", "Recalculated", "Note"],
                                [[escape(i.where), escape(i.field), escape(_v(i.stated)), escape(_v(i.computed)), escape(i.note)] for i in issues]))
        else:
            parts.append(f"<p><b>{escape(label)}</b>: all {checks} verifiable calculations are correct.</p>")
    parts.append("<p class='sub'>All amounts were calculated with exact decimal arithmetic. Values a document does not state are shown as 'not stated' and were never estimated.</p>")
    return "".join(parts)


def build_report_pdf(result: ReconciliationResult, focus: Optional[list[str]] = None) -> bytes:
    story = fitz.Story(html=build_report_html(result, focus), user_css=CSS)
    buf = io.BytesIO()
    writer = fitz.DocumentWriter(buf)
    mediabox = fitz.paper_rect("a4")
    where = mediabox + (36, 36, -36, -36)
    more = 1
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()
    return buf.getvalue()
