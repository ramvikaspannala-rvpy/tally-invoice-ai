"""Generates the demo documents (JSON + TXT). Run once; outputs are already included."""
import json
import sys
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent / "public" / "samples"
SUPPLIER = ("Sri Venkata Traders", "36ABCDE1234F1Z5")
BUYER = ("Nova Retail Pvt Ltd", "36PQRST6789K1Z2")


def build(doc_type, number, date, lines_spec, freight=D("500.00")):
    lines, sub, tax = [], D(0), D(0)
    for i, (desc, hsn, qty, price, disc_pct, rate) in enumerate(lines_spec, 1):
        qty, price, rate = D(qty), D(price), D(rate)
        gross = qty * price
        disc = (gross * D(disc_pct) / 100) if disc_pct is not None else None
        taxable = gross - (disc or 0)
        half = taxable * rate / 200
        line = {"line_no": i, "description": desc, "hsn_sac": hsn, "quantity": str(qty), "unit_price": str(price),
                "discount_percent": None if disc_pct is None else str(disc_pct),
                "discount_amount": None if disc is None else str(disc), "taxable_amount": str(taxable),
                "gst_rate": str(rate), "cgst": str(half), "sgst": str(half), "igst": "0", "utgst": None,
                "other_charges": None, "line_total": str(taxable + half * 2)}
        lines.append(line)
        sub += taxable
        tax += half * 2
    return {"doc_type": doc_type, "number": number, "date": date, "supplier_name": SUPPLIER[0],
            "supplier_gstin": SUPPLIER[1], "buyer_name": BUYER[0], "buyer_gstin": BUYER[1],
            "place_of_supply": "36-Telangana", "supply_type": "intra_state", "currency": "INR", "lines": lines,
            "subtotal": str(sub), "other_charges": str(freight), "total_tax": str(tax),
            "round_off": None, "total": str(sub + freight + tax)}


def to_text(d):
    title = "PURCHASE ORDER" if d["doc_type"] == "purchase_order" else "TAX INVOICE"
    out = [title, f"{'PO' if d['doc_type'] == 'purchase_order' else 'Invoice'} No: {d['number']}   Date: {d['date']}",
           f"Supplier: {d['supplier_name']}  GSTIN: {d['supplier_gstin']}  PAN: ABCDE1234F",
           f"Buyer: {d['buyer_name']}  GSTIN: {d['buyer_gstin']}", f"Place of supply: {d['place_of_supply']}",
           "Bank: HDFC Bank  A/c No: 50100234567890  IFSC: HDFC0001234", "",
           "No | Description | HSN | Qty | Rate | Disc% | Taxable | GST% | CGST | SGST | Total"]
    for l in d["lines"]:
        out.append(" | ".join(str(x if x is not None else "-") for x in (
            l["line_no"], l["description"], l["hsn_sac"], l["quantity"], l["unit_price"], l["discount_percent"],
            l["taxable_amount"], l["gst_rate"], l["cgst"], l["sgst"], l["line_total"])))
    out += ["", f"Subtotal: {d['subtotal']}", f"Freight: {d['other_charges']}", f"Total GST: {d['total_tax']}",
            f"Grand Total: {d['total']}"]
    return "\n".join(out)


po = build("purchase_order", "PO-2026-0087", "02-11-2026", [
    ("Laptop Stand Aluminium", "8302", 10, 1200, 5, 18),
    ("Wireless Mouse", "8471", 25, 450, None, 18),
    ("USB-C Cable 1m", "8544", 50, 120, None, 18),
])
inv = build("invoice", "INV-2026-0142", "20-11-2026", [
    ("Laptop Stand Aluminium", "8302", 10, 1250, 5, 18),          # price differs
    ("Wireless Optical Mouse", "8471", 20, 450, None, 18),        # description + quantity differ
    ("USB-C Cable 1m", None, 50, 120, None, 12),                  # HSN missing, GST rate differs
    ("Carrying Case", "4202", 5, 300, None, 18),                  # not on the PO
])
for name, d in (("PO-2026-0087", po), ("INV-2026-0142", inv)):
    (HERE / f"{name}.json").write_text(json.dumps(d, indent=2), encoding="utf-8")
    (HERE / f"{name}.txt").write_text(to_text(d), encoding="utf-8")
print("samples written", file=sys.stderr)
