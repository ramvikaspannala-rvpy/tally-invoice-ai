"""Turns an engine result into the plain JSON the 'loom board' in the browser draws."""
from __future__ import annotations

from typing import Optional

from app.reconciliation.engine import FIELD_LABELS, FOCUS_FIELDS, FieldResult, ReconciliationResult
from app.schemas import Document


def _field(f: FieldResult) -> dict:
    return {"field": f.field, "label": f.label, "left": f.left, "right": f.right, "status": f.status.value, "note": f.note}


def build_board(result: ReconciliationResult, left: Document, right: Document, focus: Optional[list[str]] = None,
                style: str = "default") -> dict:
    pairs = []
    for lr in result.lines:
        pairs.append({"left": lr.left_line, "right": lr.right_line, "verdict": lr.verdict.value, "note": lr.note,
                      "fields": [_field(f) for f in lr.fields]})
    issues = [{"doc": label, "where": i.where, "field": FIELD_LABELS.get(i.field, i.field), "stated": i.stated,
               "computed": i.computed, "note": i.note}
              for label, items in ((result.left_label, result.left_issues), (result.right_label, result.right_issues))
              for i in items]
    return {
        "left": {"id": left.doc_id, "label": result.left_label, "kind": left.doc_type},
        "right": {"id": right.doc_id, "label": result.right_label, "kind": right.doc_type},
        "verdict": result.verdict.value,
        "counts": result.counts(),
        "focus": focus or [],
        "focus_fields": sorted({f for k in (focus or []) for f in FOCUS_FIELDS.get(k, set())}),
        "style": style,
        "regimes": result.regimes,
        "pairs": pairs,
        "totals": [_field(f) for f in result.doc_fields],
        "issues": issues,
        "checks": {"left": result.left_checks, "right": result.right_checks},
    }
