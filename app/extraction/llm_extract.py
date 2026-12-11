"""Text -> structured Document using Groq. The model COPIES values; it never calculates."""
from __future__ import annotations

import re
from typing import Any

from pydantic import ValidationError

from app.audit import log_event
from app.exceptions import ExtractionError
from app.extraction.masking import mask_sensitive
from app.llm import run_json
from app.schemas import Document

SCHEMA_HINT = """{
  "doc_type": "invoice | purchase_order | other",
  "number": "document number as printed or null",
  "date": "as printed or null",
  "supplier_name": null, "supplier_gstin": null, "buyer_name": null, "buyer_gstin": null,
  "place_of_supply": "state code or name as printed, or null",
  "supply_type": "intra_state | inter_state | unknown",
  "currency": "INR etc. or null",
  "lines": [
    {"line_no": 1, "description": null, "hsn_sac": null, "quantity": null, "unit_price": null,
     "discount_percent": null, "discount_amount": null, "taxable_amount": null, "gst_rate": null,
     "cgst": null, "sgst": null, "igst": null, "utgst": null, "other_charges": null, "line_total": null}
  ],
  "subtotal": null, "other_charges": null, "total_tax": null, "round_off": null, "total": null,
  "extraction_notes": ["anything unclear, unreadable or ambiguous"]
}"""

SYSTEM = f"""You extract data from business documents (invoices, purchase orders) into JSON.
Rules you must never break:
1. Copy values exactly as printed. NEVER calculate, estimate, round or fill in a value that is not printed. Use null when a value is absent.
2. A printed value of 0 is 0, not null. Quantity 0 must stay 0.
3. Numbers are plain numbers without currency symbols or commas (rates like 18% become 18).
4. Tags like [PAN] or XXXXXXXXXXXXX are privacy masks; leave them as they are. The first two digits of a GSTIN are the state code.
5. doc_type is "purchase_order" for a purchase order, "invoice" for an invoice or tax invoice.
6. If a tax column (CGST, SGST, IGST, UTGST) is not printed at all, use null for it. If it is printed as 0 or "-", use 0.
7. Put doubts in extraction_notes.
Return ONLY one JSON object in this shape:
{SCHEMA_HINT}"""


def infer_doc_type(text: str, filename: str) -> str:
    blob = f"{filename}\n{text[:1500]}".lower()
    if re.search(r"purchase\s*order|\bp\.?o\.?\b", blob):
        return "purchase_order"
    if "invoice" in blob or "bill" in blob:
        return "invoice"
    return "other"


def extract_document(text: str, filename: str, llm: Any = None) -> tuple[Document, dict[str, int]]:
    masked, mask_counts = mask_sensitive(text)
    data = run_json(SYSTEM, f"Filename: {filename}\n\nDOCUMENT TEXT:\n{masked}", llm=llm,
                    purpose="extract_document", metadata={"filename": filename, "masked": mask_counts})
    try:
        doc = Document.model_validate(data)
    except ValidationError as e:
        raise ExtractionError(f"The model's output for '{filename}' did not match the expected structure.") from e
    doc.filename = filename
    if doc.doc_type == "other":
        doc.doc_type = infer_doc_type(text, filename)
    if not doc.lines and doc.total is None:
        raise ExtractionError(f"No line items or totals could be found in '{filename}'. Is it an invoice or purchase order?")
    log_event("extraction", filename=filename, doc_type=doc.doc_type, lines=len(doc.lines), masked=mask_counts)
    return doc, mask_counts
