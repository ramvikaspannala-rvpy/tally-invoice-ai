"""LIVE check of your Groq key and model. Run this first (VS Code Run button).

It sends ONE small, masked sample invoice to Groq and checks that the model returns
valid structured data. It uses a few hundred tokens.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import GROQ_API_KEY, GROQ_MODEL  # noqa: E402
from app.extraction.llm_extract import extract_document  # noqa: E402
from app.reconciliation.engine import validate_document  # noqa: E402


def main() -> int:
    if not GROQ_API_KEY:
        print("FAIL: GROQ_API_KEY is empty. Copy .env.example to .env and paste your key.")
        return 1
    print(f"Model: {GROQ_MODEL}")
    text = (Path(__file__).resolve().parent.parent / "public" / "samples" / "INV-2026-0142.txt").read_text(encoding="utf-8")
    try:
        doc, masked = extract_document(text, "INV-2026-0142.txt")
    except Exception as e:  # noqa: BLE001
        print(f"FAIL: {type(e).__name__}: {e}")
        return 1
    print(f"Masked before sending: {masked}")
    print(f"Extracted: {doc.label}, {len(doc.lines)} lines, total {doc.total}")
    issues, checks = validate_document(doc)
    expected_lines, expected_total = 4, "33622.50"
    ok = len(doc.lines) == expected_lines and doc.total is not None and f"{doc.total:.2f}" == expected_total
    print(f"Arithmetic checks run: {checks}, issues: {len(issues)}")
    print("PASS: the model extracted the sample correctly." if ok else
          "WARN: extraction ran but values differ from the sample. Read the lines below.")
    for l in doc.lines:
        print("  ", l.line_no, l.description, l.hsn_sac, l.quantity, l.unit_price, l.gst_rate, l.line_total)
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
