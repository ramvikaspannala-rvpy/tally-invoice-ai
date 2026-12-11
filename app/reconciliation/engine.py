"""Deterministic reconciliation engine. Decimal only. No AI is used anywhere in this file.

Statuses per field: match / mismatch / missing / not_applicable / manual_review.
"missing" = a value that should exist is not stated.
"not_applicable" = the field genuinely does not apply (e.g. IGST on an intra-state sale).
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from difflib import SequenceMatcher
from enum import Enum
from typing import Optional

from app.config import AMOUNT_TOLERANCE
from app.schemas import Document, LineItem

TOL = AMOUNT_TOLERANCE
ZERO = Decimal("0")
UT_CODES = {"04", "26", "31", "35", "38"}  # UTs without their own legislature: UTGST applies


class Status(str, Enum):
    MATCH = "match"
    MISMATCH = "mismatch"
    MISSING = "missing"
    NOT_APPLICABLE = "not_applicable"
    MANUAL_REVIEW = "manual_review"


class Verdict(str, Enum):
    FULLY_MATCHED = "Fully matched"
    PARTIALLY_MATCHED = "Partially matched"
    MISMATCHED = "Mismatched"
    MISSING_INFORMATION = "Missing information"
    MANUAL_REVIEW_REQUIRED = "Manual review required"


FIELD_LABELS = {
    "description": "Description", "hsn_sac": "HSN/SAC", "quantity": "Quantity", "unit_price": "Unit price",
    "discount": "Discount", "taxable_amount": "Taxable amount", "gst_rate": "GST rate", "cgst": "CGST",
    "sgst": "SGST", "igst": "IGST", "utgst": "UTGST", "other_charges": "Other charges",
    "line_total": "Line total", "subtotal": "Subtotal", "total_tax": "Total tax", "total": "Document total",
    "currency": "Currency",
}

FOCUS_FIELDS = {
    "gst": {"gst_rate", "cgst", "sgst", "igst", "utgst", "total_tax"},
    "quantity": {"quantity"},
    "price": {"unit_price"},
    "discount": {"discount"},
    "hsn": {"hsn_sac"},
    "description": {"description"},
    "totals": {"subtotal", "total_tax", "total", "other_charges", "line_total"},
    "other_charges": {"other_charges"},
    "taxable": {"taxable_amount", "subtotal"},
}


# ---------- formatting helpers ----------
def money(d: Optional[Decimal]) -> Optional[str]:
    return None if d is None else f"{d.quantize(Decimal('0.01'), ROUND_HALF_UP):,.2f}"


def plain(d: Optional[Decimal]) -> Optional[str]:
    if d is None:
        return None
    return format(d.normalize(), "f") if d != 0 else "0"


def pct(d: Optional[Decimal]) -> Optional[str]:
    return None if d is None else f"{plain(d)}%"


# ---------- result containers ----------
@dataclass
class FieldResult:
    field: str
    scope: str  # "line" or "document"
    line: Optional[str]
    left: Optional[str]
    right: Optional[str]
    status: Status
    note: str = ""

    @property
    def label(self) -> str:
        return FIELD_LABELS.get(self.field, self.field)


@dataclass
class LineResult:
    left_line: Optional[str]
    right_line: Optional[str]
    confidence: Decimal
    fields: list[FieldResult]
    verdict: Verdict
    note: str = ""


@dataclass
class Issue:
    where: str
    field: str
    stated: Optional[str]
    computed: Optional[str]
    note: str


@dataclass
class ReconciliationResult:
    left_label: str
    right_label: str
    left_id: str
    right_id: str
    lines: list[LineResult]
    doc_fields: list[FieldResult]
    verdict: Verdict
    left_issues: list[Issue]
    right_issues: list[Issue]
    left_checks: int
    right_checks: int
    regimes: dict[str, str]

    def all_fields(self) -> list[FieldResult]:
        out = list(self.doc_fields)
        for lr in self.lines:
            out.extend(lr.fields)
        return out

    def counts(self) -> dict[str, int]:
        c = Counter(f.status.value for f in self.all_fields())
        return {s.value: c.get(s.value, 0) for s in Status}


# ---------- tax regime ----------
def _state(s: Optional[str]) -> Optional[str]:
    m = re.match(r"\s*(\d{2})", s or "")
    return m.group(1) if m else None


def _nonzero(v: Optional[Decimal]) -> bool:
    return v is not None and v != 0


def doc_regime(doc: Document) -> Optional[str]:
    """'intra' (CGST+SGST), 'intra_ut' (CGST+UTGST), 'inter' (IGST) or None if undeterminable."""
    sup = _state(doc.supplier_gstin)
    pos = _state(doc.place_of_supply) or _state(doc.buyer_gstin)
    if sup and pos:
        if sup != pos:
            return "inter"
        return "intra_ut" if sup in UT_CODES else "intra"
    items = doc.lines
    if any(_nonzero(l.igst) for l in items):
        return "inter"
    if any(_nonzero(l.utgst) for l in items):
        return "intra_ut"
    if any(_nonzero(l.cgst) or _nonzero(l.sgst) for l in items):
        return "intra"
    if doc.supply_type == "inter_state":
        return "inter"
    if doc.supply_type == "intra_state":
        return "intra"
    return None


_APPLICABLE = {"intra": {"cgst", "sgst"}, "intra_ut": {"cgst", "utgst"}, "inter": {"igst"}}


def component_applicable(name: str, regime: Optional[str], rate: Optional[Decimal]) -> Optional[bool]:
    """True / False / None (cannot tell)."""
    if rate is not None and rate == 0:
        return False  # nil-rated or exempt: no tax component applies
    if regime is None:
        return None
    return name in _APPLICABLE[regime]


# ---------- small helpers ----------
def _norm(s: Optional[str]) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())).strip()


def desc_similarity(a: Optional[str], b: Optional[str]) -> Decimal:
    if not a or not b:
        return ZERO
    return Decimal(str(round(SequenceMatcher(None, _norm(a), _norm(b)).ratio(), 4)))


def effective_discount(l: LineItem) -> Optional[Decimal]:
    if l.discount_amount is not None:
        return l.discount_amount
    if l.discount_percent is not None:
        if l.discount_percent == 0:
            return ZERO
        if l.quantity is not None and l.unit_price is not None:
            return l.quantity * l.unit_price * l.discount_percent / Decimal(100)
    return None


def _has_discount_info(l: LineItem) -> bool:
    return l.discount_amount is not None or l.discount_percent is not None


def _disc_text(l: LineItem) -> Optional[str]:
    parts = []
    if l.discount_amount is not None:
        parts.append(money(l.discount_amount))
    if l.discount_percent is not None:
        parts.append(pct(l.discount_percent))
    return " / ".join(p for p in parts if p) or None


CORE_FIELDS = {"description", "hsn_sac", "quantity", "unit_price", "gst_rate", "discount"}


def aggregate(statuses: list[Status], unmatched: int = 0, extra_manual: bool = False,
              ratio_statuses: Optional[list[Status]] = None) -> Verdict:
    """Any mismatch -> partial/mismatched; else missing; else manual review; else fully matched.

    The partial-vs-mismatched split uses `ratio_statuses` (core fields) so that one wrong unit
    price does not count six times through the amounts that are derived from it.
    """
    c = Counter(statuses)
    if c[Status.MISMATCH] + unmatched:
        rc = Counter(ratio_statuses if ratio_statuses is not None else statuses)
        r_mism, r_match = rc[Status.MISMATCH] + unmatched, rc[Status.MATCH]
        if r_mism == 0 or Decimal(r_match) / Decimal(r_match + r_mism) >= Decimal("0.5"):
            return Verdict.PARTIALLY_MATCHED
        return Verdict.MISMATCHED
    if c[Status.MISSING]:
        return Verdict.MISSING_INFORMATION
    if c[Status.MANUAL_REVIEW] or extra_manual:
        return Verdict.MANUAL_REVIEW_REQUIRED
    if c[Status.MATCH] == 0:
        return Verdict.MISSING_INFORMATION
    return Verdict.FULLY_MATCHED


# ---------- internal validation of ONE document (verified calculations) ----------
def validate_document(doc: Document) -> tuple[list[Issue], int]:
    issues: list[Issue] = []
    checks = 0
    regime = doc_regime(doc)

    def add(where, fld, stated, computed, note):
        issues.append(Issue(where, fld, money(stated) if isinstance(stated, Decimal) else stated,
                            money(computed) if isinstance(computed, Decimal) else computed, note))

    line_taxables: list[Optional[Decimal]] = []
    line_taxes: list[Optional[Decimal]] = []
    for idx, l in enumerate(doc.lines, 1):
        where = f"Line {l.line_no or idx}"
        gross = l.quantity * l.unit_price if l.quantity is not None and l.unit_price is not None else None
        disc = effective_discount(l)
        expected_taxable = None
        if gross is not None and (disc is not None or not _has_discount_info(l)):
            expected_taxable = gross - (disc or ZERO)
        if l.taxable_amount is not None and expected_taxable is not None:
            checks += 1
            if abs(l.taxable_amount - expected_taxable) > TOL:
                add(where, "taxable_amount", l.taxable_amount, expected_taxable,
                    "Taxable amount does not equal quantity x unit price - discount.")
        taxable = l.taxable_amount if l.taxable_amount is not None else expected_taxable
        comps = [getattr(l, c) for c in ("cgst", "sgst", "igst", "utgst")]
        stated_tax = sum((c for c in comps if c is not None), ZERO) if any(c is not None for c in comps) else None
        if taxable is not None and l.gst_rate is not None and stated_tax is not None:
            checks += 1
            expected_tax = taxable * l.gst_rate / Decimal(100)
            if abs(stated_tax - expected_tax) > TOL * 2:
                add(where, "gst", stated_tax, expected_tax, f"Tax charged does not equal {plain(l.gst_rate)}% of the taxable amount.")
        if regime:
            for comp in ("cgst", "sgst", "igst", "utgst"):
                v = getattr(l, comp)
                if _nonzero(v) and component_applicable(comp, regime, None) is False:
                    checks += 1
                    add(where, comp, v, None, f"{comp.upper()} is charged but does not apply to this type of supply.")
        if l.line_total is not None and taxable is not None and stated_tax is not None:
            checks += 1
            expected_total = taxable + stated_tax + (l.other_charges or ZERO)
            if abs(l.line_total - expected_total) > TOL * 2:
                add(where, "line_total", l.line_total, expected_total, "Line total does not equal taxable amount + tax (+ other charges).")
        line_taxables.append(l.taxable_amount)
        line_taxes.append(stated_tax)

    if doc.subtotal is not None and doc.lines and all(t is not None for t in line_taxables):
        checks += 1
        s = sum(line_taxables, ZERO)
        if abs(doc.subtotal - s) > TOL * len(doc.lines):
            add("Document", "subtotal", doc.subtotal, s, "Subtotal does not equal the sum of line taxable amounts.")
    if doc.total_tax is not None and doc.lines and all(t is not None for t in line_taxes):
        checks += 1
        s = sum(line_taxes, ZERO)
        if abs(doc.total_tax - s) > TOL * len(doc.lines):
            add("Document", "total_tax", doc.total_tax, s, "Total tax does not equal the sum of line taxes.")
    if doc.subtotal is not None and doc.total_tax is not None and doc.total is not None:
        checks += 1
        expected = doc.subtotal + (doc.other_charges or ZERO) + doc.total_tax + (doc.round_off or ZERO)
        if abs(doc.total - expected) > TOL:
            add("Document", "total", doc.total, expected, "Document total does not equal subtotal + other charges + tax (+ round off).")
    return issues, checks


# ---------- the reconciler ----------
class Reconciler:
    def __init__(self, left: Document, right: Document):
        self.L, self.R = left, right
        self.ln = left.label
        self.rn = right.label
        self.lreg = doc_regime(left)
        self.rreg = doc_regime(right)

    # --- generic comparers: each returns (status, note) ---
    def _amount(self, a: Optional[Decimal], b: Optional[Decimal], tol: Decimal = TOL) -> tuple[Status, str]:
        if a is None and b is None:
            return Status.MISSING, "Not stated in either document."
        if a is None:
            return Status.MISSING, f"Not stated in {self.ln}."
        if b is None:
            return Status.MISSING, f"Not stated in {self.rn}."
        if abs(a - b) <= tol:
            return Status.MATCH, ""
        diff = a - b
        return Status.MISMATCH, f"Difference of {money(abs(diff))} ({self.ln} is {'higher' if diff > 0 else 'lower'})."

    def _optional_amount(self, a: Optional[Decimal], b: Optional[Decimal]) -> tuple[Status, str]:
        """For fields that may legitimately be absent on both sides (other charges)."""
        if a is None and b is None:
            return Status.NOT_APPLICABLE, "Not present in either document."
        if a is None and b == 0:
            return Status.MATCH, f"Not stated in {self.ln}; {self.rn} shows 0."
        if b is None and a == 0:
            return Status.MATCH, f"Not stated in {self.rn}; {self.ln} shows 0."
        return self._amount(a, b)

    def _f(self, name, scope, line, left, right, status_note) -> FieldResult:
        status, note = status_note
        return FieldResult(name, scope, line, left, right, status, note)

    # --- line level ---
    def _compare_lines(self, l: LineItem, r: LineItem, tag: str) -> list[FieldResult]:
        out: list[FieldResult] = []
        add = lambda n, lv, rv, sn: out.append(self._f(n, "line", tag, lv, rv, sn))

        # description
        if not l.description or not r.description:
            add("description", l.description, r.description, (Status.MISSING, "Description not stated on one side."))
        else:
            sim = desc_similarity(l.description, r.description)
            if sim >= Decimal("0.92"):
                sn = (Status.MATCH, "")
            elif sim >= Decimal("0.6"):
                sn = (Status.MANUAL_REVIEW, f"Descriptions are similar but not identical ({int(sim * 100)}% alike).")
            else:
                sn = (Status.MISMATCH, "Descriptions are different.")
            add("description", l.description, r.description, sn)

        # HSN / SAC
        lh, rh = (l.hsn_sac or "").replace(" ", ""), (r.hsn_sac or "").replace(" ", "")
        if not lh or not rh:
            side = self.ln if not lh and rh else self.rn if lh and not rh else "both documents"
            add("hsn_sac", l.hsn_sac, r.hsn_sac, (Status.MISSING, f"HSN/SAC not stated in {side}."))
        elif lh == rh:
            add("hsn_sac", l.hsn_sac, r.hsn_sac, (Status.MATCH, ""))
        elif lh.startswith(rh) or rh.startswith(lh):
            add("hsn_sac", l.hsn_sac, r.hsn_sac, (Status.MANUAL_REVIEW, "Codes differ only in length (different detail level)."))
        else:
            add("hsn_sac", l.hsn_sac, r.hsn_sac, (Status.MISMATCH, "Different HSN/SAC codes."))

        add("quantity", plain(l.quantity), plain(r.quantity), self._amount(l.quantity, r.quantity, Decimal("0")))
        add("unit_price", money(l.unit_price), money(r.unit_price), self._amount(l.unit_price, r.unit_price))

        # discount
        lhas, rhas = _has_discount_info(l), _has_discount_info(r)
        ld, rd = effective_discount(l), effective_discount(r)
        if not lhas and not rhas:
            sn = (Status.NOT_APPLICABLE, "No discount in either document.")
        elif not lhas:
            sn = (Status.MATCH, f"No discount stated in {self.ln}; {self.rn} shows 0.") if rd == 0 else (Status.MISSING, f"Discount not stated in {self.ln}.")
        elif not rhas:
            sn = (Status.MATCH, f"No discount stated in {self.rn}; {self.ln} shows 0.") if ld == 0 else (Status.MISSING, f"Discount not stated in {self.rn}.")
        elif ld is None or rd is None:
            same_pct = l.discount_percent is not None and l.discount_percent == r.discount_percent
            sn = (Status.MATCH, "") if same_pct else (Status.MANUAL_REVIEW, "Discount amount cannot be verified (quantity or price missing).")
        else:
            sn = self._amount(ld, rd)
        add("discount", _disc_text(l), _disc_text(r), sn)

        add("taxable_amount", money(l.taxable_amount), money(r.taxable_amount), self._amount(l.taxable_amount, r.taxable_amount))
        add("gst_rate", pct(l.gst_rate), pct(r.gst_rate), self._amount(l.gst_rate, r.gst_rate, Decimal("0")))

        for comp in ("cgst", "sgst", "igst", "utgst"):
            add(comp, money(getattr(l, comp)), money(getattr(r, comp)), self._component(comp, l, r))

        add("other_charges", money(l.other_charges), money(r.other_charges), self._optional_amount(l.other_charges, r.other_charges))
        add("line_total", money(l.line_total), money(r.line_total), self._amount(l.line_total, r.line_total))
        return out

    def _component(self, name: str, l: LineItem, r: LineItem) -> tuple[Status, str]:
        la = component_applicable(name, self.lreg, l.gst_rate)
        ra = component_applicable(name, self.rreg, r.gst_rate)
        lv, rv = getattr(l, name), getattr(r, name)
        up = name.upper()
        if la is False and ra is False:
            stray = [n for n, v in ((self.ln, lv), (self.rn, rv)) if _nonzero(v)]
            if stray:
                return Status.MISMATCH, f"{up} is shown in {', '.join(stray)} although it does not apply."
            return Status.NOT_APPLICABLE, f"{up} does not apply to this supply (genuinely not applicable)."
        if la is False or ra is False:
            only = self.rn if la is False else self.ln
            other = self.ln if la is False else self.rn
            return Status.MISMATCH, f"{up} applies in {only} but not in {other} (different tax treatment)."
        if lv is None or rv is None:
            who = f"{self.ln} and {self.rn}" if lv is None and rv is None else (self.ln if lv is None else self.rn)
            hint = "" if la is not None or ra is not None else " Tax type could not be determined."
            return Status.MISSING, f"{up} is applicable but not stated in {who}.{hint}"
        return self._amount(lv, rv)

    # --- pairing ---
    def _pair(self) -> tuple[list[tuple[int, int, Decimal]], list[int], list[int]]:
        cands = []
        for i, l in enumerate(self.L.lines):
            for j, r in enumerate(self.R.lines):
                score = desc_similarity(l.description, r.description)
                if l.hsn_sac and r.hsn_sac and l.hsn_sac.replace(" ", "") == r.hsn_sac.replace(" ", ""):
                    score += Decimal("0.3")
                if l.line_no is not None and l.line_no == r.line_no:
                    score += Decimal("0.1")
                if score >= Decimal("0.4"):
                    cands.append((score, i, j))
        cands.sort(key=lambda t: (-t[0], t[1], t[2]))
        used_l, used_r, pairs = set(), set(), []
        for score, i, j in cands:
            if i in used_l or j in used_r:
                continue
            used_l.add(i)
            used_r.add(j)
            pairs.append((i, j, min(score, Decimal("1"))))
        pairs.sort(key=lambda t: t[0])
        return pairs, [i for i in range(len(self.L.lines)) if i not in used_l], [j for j in range(len(self.R.lines)) if j not in used_r]

    def _tag(self, doc: Document, idx: int) -> str:
        l = doc.lines[idx]
        return f"{l.line_no or idx + 1}"

    # --- document level ---
    def _doc_fields(self) -> list[FieldResult]:
        L, R = self.L, self.R
        out = []
        for name in ("subtotal", "total_tax", "total"):
            a, b = getattr(L, name), getattr(R, name)
            out.append(self._f(name, "document", None, money(a), money(b), self._amount(a, b)))
        out.append(self._f("other_charges", "document", None, money(L.other_charges), money(R.other_charges),
                           self._optional_amount(L.other_charges, R.other_charges)))
        if not L.currency and not R.currency:
            sn = (Status.NOT_APPLICABLE, "Currency not stated in either document.")
        elif not L.currency or not R.currency:
            sn = (Status.MISSING, f"Currency not stated in {self.ln if not L.currency else self.rn}.")
        elif L.currency.upper() == R.currency.upper():
            sn = (Status.MATCH, "")
        else:
            sn = (Status.MISMATCH, "Different currencies.")
        out.append(self._f("currency", "document", None, L.currency, R.currency, sn))
        return out

    def run(self) -> ReconciliationResult:
        pairs, left_only, right_only = self._pair()
        line_results: list[LineResult] = []
        for i, j, score in pairs:
            tag = f"{self._tag(self.L, i)}"
            fields = self._compare_lines(self.L.lines[i], self.R.lines[j], tag)
            verdict = aggregate([f.status for f in fields],
                                ratio_statuses=[f.status for f in fields if f.field in CORE_FIELDS])
            li, rj = self.L.lines[i], self.R.lines[j]
            line_results.append(LineResult(
                f"{tag}: {li.description or 'no description'}", f"{self._tag(self.R, j)}: {rj.description or 'no description'}",
                score, fields, verdict))
        for i in left_only:
            l = self.L.lines[i]
            line_results.append(LineResult(f"{self._tag(self.L, i)}: {l.description or 'no description'}", None, ZERO, [],
                                           Verdict.MISMATCHED, f"This line is only in {self.ln}; there is no matching line in {self.rn}."))
        for j in right_only:
            r = self.R.lines[j]
            line_results.append(LineResult(None, f"{self._tag(self.R, j)}: {r.description or 'no description'}", ZERO, [],
                                           Verdict.MISMATCHED, f"This line is only in {self.rn}; there is no matching line in {self.ln}."))

        doc_fields = self._doc_fields()
        li, lc = validate_document(self.L)
        ri, rc = validate_document(self.R)
        statuses = [f.status for lr in line_results for f in lr.fields] + [f.status for f in doc_fields]
        unmatched = len(left_only) + len(right_only)
        ratio = [f.status for lr in line_results for f in lr.fields if f.field in CORE_FIELDS] + [f.status for f in doc_fields]
        verdict = aggregate(statuses, unmatched=unmatched, extra_manual=bool(li or ri), ratio_statuses=ratio)
        return ReconciliationResult(
            self.ln, self.rn, self.L.doc_id, self.R.doc_id, line_results, doc_fields, verdict, li, ri, lc, rc,
            {self.ln: self.lreg or "unknown", self.rn: self.rreg or "unknown"})


def reconcile(left: Document, right: Document) -> ReconciliationResult:
    return Reconciler(left, right).run()
