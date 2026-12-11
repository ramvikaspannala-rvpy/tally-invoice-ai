"""Engine tests. Run this file with the VS Code Run button."""
import copy
import sys
import unittest
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.reconciliation.engine import Status, Verdict, doc_regime, reconcile, validate_document  # noqa: E402
from app.schemas import Document  # noqa: E402


def make_doc(kind="invoice", number="X1", supplier="36ABCDE1234F1Z5", pos="36", lines=None, **over):
    lines = lines if lines is not None else [line()]
    sub = sum((D(str(l["taxable_amount"])) for l in lines), D(0))
    tax = sum((D(str(l.get("cgst") or 0)) + D(str(l.get("sgst") or 0)) + D(str(l.get("igst") or 0)) + D(str(l.get("utgst") or 0)) for l in lines), D(0))
    d = {"doc_type": kind, "number": number, "supplier_gstin": supplier, "place_of_supply": pos, "currency": "INR",
         "lines": lines, "subtotal": str(sub), "total_tax": str(tax), "total": str(sub + tax), "other_charges": None}
    d.update(over)
    return Document.model_validate(d)


def line(desc="Widget", hsn="8471", qty="10", price="100", rate="18", taxable="1000", cgst="90", sgst="90",
         igst=None, utgst=None, total="1180", **kw):
    d = dict(line_no=1, description=desc, hsn_sac=hsn, quantity=qty, unit_price=price, gst_rate=rate,
             taxable_amount=taxable, cgst=cgst, sgst=sgst, igst=igst, utgst=utgst, line_total=total)
    d.update(kw)
    return d


def fields(res, name):
    return [f for lr in res.lines for f in lr.fields if f.field == name]


class EngineTests(unittest.TestCase):
    def test_identical_documents_fully_match(self):
        r = reconcile(make_doc(), make_doc(kind="purchase_order"))
        self.assertEqual(r.verdict, Verdict.FULLY_MATCHED)
        self.assertEqual(r.counts()["mismatch"], 0)

    def test_intra_state_igst_is_not_applicable_not_missing(self):
        r = reconcile(make_doc(), make_doc())
        self.assertEqual(fields(r, "igst")[0].status, Status.NOT_APPLICABLE)
        self.assertEqual(fields(r, "utgst")[0].status, Status.NOT_APPLICABLE)

    def test_inter_state_uses_igst_and_cgst_sgst_not_applicable(self):
        mk = lambda: make_doc(pos="29", lines=[line(cgst=None, sgst=None, igst="180")])
        r = reconcile(mk(), mk())
        self.assertEqual(doc_regime(mk()), "inter")
        self.assertEqual(fields(r, "igst")[0].status, Status.MATCH)
        self.assertEqual(fields(r, "cgst")[0].status, Status.NOT_APPLICABLE)
        self.assertEqual(r.verdict, Verdict.FULLY_MATCHED)

    def test_union_territory_uses_utgst(self):
        mk = lambda: make_doc(supplier="04ABCDE1234F1Z5", pos="04", lines=[line(sgst=None, utgst="90")])
        self.assertEqual(doc_regime(mk()), "intra_ut")
        r = reconcile(mk(), mk())
        self.assertEqual(fields(r, "utgst")[0].status, Status.MATCH)
        self.assertEqual(fields(r, "sgst")[0].status, Status.NOT_APPLICABLE)

    def test_missing_applicable_tax_is_missing_not_na(self):
        a = make_doc(lines=[line(cgst=None, total="1090")], total_tax="90")
        r = reconcile(a, make_doc())
        self.assertEqual(fields(r, "cgst")[0].status, Status.MISSING)
        self.assertIn("not stated", fields(r, "cgst")[0].note)

    def test_zero_rate_makes_all_components_not_applicable(self):
        z = lambda: make_doc(lines=[line(rate="0", cgst="0", sgst="0", total="1000")], total_tax="0")
        r = reconcile(z(), z())
        for c in ("cgst", "sgst", "igst", "utgst"):
            self.assertEqual(fields(r, c)[0].status, Status.NOT_APPLICABLE)

    def test_zero_quantity_is_a_real_value(self):
        z = lambda: make_doc(lines=[line(qty="0", taxable="0", cgst="0", sgst="0", total="0")])
        r = reconcile(z(), make_doc(lines=[line(qty="0", taxable="0", cgst="0", sgst="0", total="0")]))
        self.assertEqual(fields(r, "quantity")[0].status, Status.MATCH)
        r2 = reconcile(z(), make_doc())
        self.assertEqual(fields(r2, "quantity")[0].status, Status.MISMATCH)

    def test_missing_quantity_is_missing_not_zero(self):
        a = make_doc(lines=[line(qty=None)])
        r = reconcile(a, make_doc())
        self.assertEqual(fields(r, "quantity")[0].status, Status.MISSING)

    def test_rounding_within_one_paisa_matches(self):
        a = make_doc(lines=[line(taxable="1000.005")])
        r = reconcile(a, make_doc())
        self.assertEqual(fields(r, "taxable_amount")[0].status, Status.MATCH)

    def test_price_mismatch_detected_with_exact_difference(self):
        a = make_doc(lines=[line(price="105", taxable="1050", cgst="94.50", sgst="94.50", total="1239")])
        r = reconcile(a, make_doc())
        f = fields(r, "unit_price")[0]
        self.assertEqual(f.status, Status.MISMATCH)
        self.assertIn("5.00", f.note)
        self.assertEqual(r.verdict, Verdict.PARTIALLY_MATCHED)

    def test_discount_percent_vs_amount_equivalent(self):
        p = make_doc(lines=[line(discount_percent="10", taxable="900", cgst="81", sgst="81", total="1062")])
        i = make_doc(lines=[line(discount_amount="100", taxable="900", cgst="81", sgst="81", total="1062")])
        r = reconcile(i, p)
        self.assertEqual(fields(r, "discount")[0].status, Status.MATCH)

    def test_no_discount_anywhere_is_not_applicable(self):
        r = reconcile(make_doc(), make_doc())
        self.assertEqual(fields(r, "discount")[0].status, Status.NOT_APPLICABLE)

    def test_similar_description_needs_manual_review(self):
        a = make_doc(lines=[line(desc="Wireless Optical Mouse")])
        b = make_doc(lines=[line(desc="Wireless Mouse")])
        r = reconcile(a, b)
        self.assertEqual(fields(r, "description")[0].status, Status.MANUAL_REVIEW)
        self.assertEqual(r.verdict, Verdict.MANUAL_REVIEW_REQUIRED)

    def test_hsn_missing_and_hsn_length_difference(self):
        r = reconcile(make_doc(lines=[line(hsn=None)]), make_doc())
        self.assertEqual(fields(r, "hsn_sac")[0].status, Status.MISSING)
        r = reconcile(make_doc(lines=[line(hsn="8471")]), make_doc(lines=[line(hsn="847130")]))
        self.assertEqual(fields(r, "hsn_sac")[0].status, Status.MANUAL_REVIEW)

    def test_regime_difference_is_a_mismatch(self):
        inter = make_doc(pos="29", lines=[line(cgst=None, sgst=None, igst="180")])
        r = reconcile(inter, make_doc())
        self.assertEqual(fields(r, "igst")[0].status, Status.MISMATCH)
        self.assertEqual(fields(r, "cgst")[0].status, Status.MISMATCH)

    def test_unmatched_lines_both_sides(self):
        a = make_doc(lines=[line(), line(desc="Extra Gadget Pro", hsn="9999", line_no=2)])
        r = reconcile(a, make_doc())
        self.assertEqual(sum(1 for lr in r.lines if lr.right_line is None), 1)
        self.assertIn(r.verdict, (Verdict.PARTIALLY_MATCHED, Verdict.MISMATCHED))

    def test_document_level_totals_compared(self):
        a = make_doc(total="9999")
        r = reconcile(a, make_doc())
        self.assertEqual([f for f in r.doc_fields if f.field == "total"][0].status, Status.MISMATCH)

    def test_other_charges_absent_both_sides_not_applicable(self):
        r = reconcile(make_doc(), make_doc())
        self.assertEqual([f for f in r.doc_fields if f.field == "other_charges"][0].status, Status.NOT_APPLICABLE)

    def test_internal_inconsistency_forces_manual_review(self):
        # Both documents agree with each other but are internally wrong (tax too low).
        bad = lambda: make_doc(lines=[line(cgst="50", sgst="50", total="1100")])
        issues, _ = validate_document(bad())
        self.assertTrue(issues)
        r = reconcile(bad(), bad())
        self.assertEqual(r.verdict, Verdict.MANUAL_REVIEW_REQUIRED)

    def test_validate_clean_document_has_no_issues(self):
        issues, checks = validate_document(make_doc())
        self.assertEqual(issues, [])
        self.assertGreater(checks, 0)

    def test_igst_charged_on_intra_supply_is_flagged(self):
        d = make_doc(lines=[line(igst="180", cgst="90", sgst="90", total="1360")])
        issues, _ = validate_document(d)
        self.assertTrue(any(i.field == "igst" for i in issues))

    def test_decimal_precision_no_float_error(self):
        a = make_doc(lines=[line(qty="3", price="0.1", taxable="0.3", cgst="0.027", sgst="0.027", total="0.354")])
        issues, _ = validate_document(a)
        self.assertEqual(issues, [])

    def test_missing_everything_is_missing_information(self):
        e = lambda: Document.model_validate({"doc_type": "invoice", "number": "E", "lines": [{"description": "Thing"}]})
        r = reconcile(e(), e())
        self.assertEqual(r.verdict, Verdict.MISSING_INFORMATION)

    def test_sample_documents(self):
        base = Path(__file__).resolve().parent.parent / "public" / "samples"
        po = Document.model_validate_json((base / "PO-2026-0087.json").read_text())
        inv = Document.model_validate_json((base / "INV-2026-0142.json").read_text())
        self.assertEqual(validate_document(po)[0], [])
        self.assertEqual(validate_document(inv)[0], [])
        r = reconcile(inv, po)
        self.assertEqual(r.verdict, Verdict.PARTIALLY_MATCHED)
        self.assertEqual(fields(r, "quantity")[1].status, Status.MISMATCH)
        self.assertEqual(fields(r, "hsn_sac")[2].status, Status.MISSING)
        self.assertEqual(fields(r, "gst_rate")[2].status, Status.MISMATCH)


if __name__ == "__main__":
    unittest.main(verbosity=2)
