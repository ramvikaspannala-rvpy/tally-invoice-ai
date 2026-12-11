"""End-to-end tests (stateless API) with a scripted stand-in for the Groq model. Run with the VS Code Run button."""
import base64
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import openpyxl  # noqa: E402
import pymupdf  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.extraction import loader  # noqa: E402
from app.llm import set_llm_override  # noqa: E402
from app.main import app  # noqa: E402
from tests.fakes import INV_JSON, PO_JSON, SAMPLES, ScriptedLLM  # noqa: E402

PO_BYTES = json.dumps(PO_JSON).encode()
INV_BYTES = json.dumps(INV_JSON).encode()


class Convo:
    """Plays the browser: keeps the conversation state and sends it back with every message."""

    def __init__(self, client):
        self.c, self.state = client, ""

    def say(self, message="", *files):
        r = self.c.post("/api/chat", data={"message": message, "state": self.state, "conversation_id": "t"},
                        files=[("files", (n, b)) for n, b in files]).json()
        self.state = json.dumps(r["state"])
        return r


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(app)
        self.llm = ScriptedLLM()
        set_llm_override(self.llm)
        loader._ocr_state["ok"] = False  # emulate a Windows laptop without Tesseract

    def tearDown(self):
        set_llm_override(None)
        loader._ocr_state.clear()

    # ---- extraction + privacy ----
    def test_text_files_are_extracted_and_masked_before_llm(self):
        po, inv = (SAMPLES / "PO-2026-0087.txt").read_bytes(), (SAMPLES / "INV-2026-0142.txt").read_bytes()
        r = Convo(self.c).say("", ("PO-2026-0087.txt", po), ("INV-2026-0142.txt", inv))
        self.assertIn("Read **PO PO-2026-0087**", r["reply"])
        self.assertIn("masked", r["reply"])
        sent = "\n".join(self.llm.seen)
        for secret in ("ABCDE1234F", "50100234567890", "HDFC0001234"):
            self.assertNotIn(secret, sent)
        self.assertIn("36XXXXXXXXXXXXX", sent)  # state code kept for GST logic
        self.assertIn("Partially matched", r["reply"])

    # ---- stateless memory ----
    def test_followups_work_without_reuploading_and_formats_follow_the_user(self):
        cv = Convo(self.c)
        cv.say("", ("PO.json", PO_BYTES), ("INV.json", INV_BYTES))
        self.assertIn("Main issues", cv.say("Give me a short summary")["reply"])
        self.assertIn("| Where | Field |", cv.say("Show the results in a table")["reply"])
        gst = cv.say("Explain only GST differences")
        self.assertIn("GST only", gst["reply"])
        self.assertNotIn("Unit price", gst["reply"])
        self.assertEqual(gst["attachments"], [])
        self.assertEqual(gst["board"]["focus"], ["gst"])

    def test_server_keeps_no_memory_between_requests(self):
        cv = Convo(self.c)
        cv.say("", ("PO.json", PO_BYTES), ("INV.json", INV_BYTES))
        fresh = self.c.post("/api/chat", data={"message": "List the documents"}).json()  # no state sent
        self.assertIn("No documents are loaded", fresh["reply"])
        self.assertEqual(fresh["documents"], [])

    def test_corrupt_or_oversized_state_is_recovered(self):
        r = self.c.post("/api/chat", data={"message": "help", "state": "{broken"}).json()
        self.assertIn("could not be read", r["reply"])
        big = json.dumps({"history": [{"role": "user", "content": "x" * 950_000}]})
        r = self.c.post("/api/chat", data={"message": "help", "state": big}).json()
        self.assertIn("too large", r["reply"])

    def test_state_is_small_and_contains_no_file_bytes(self):
        r = Convo(self.c).say("", ("PO.json", PO_BYTES), ("INV.json", INV_BYTES))
        self.assertLess(len(json.dumps(r["state"])), 20_000)

    # ---- board + pdf ----
    def test_board_contains_pairs_fields_and_totals(self):
        r = Convo(self.c).say("Reconcile", ("PO.json", PO_BYTES), ("INV.json", INV_BYTES))
        b = r["board"]
        self.assertEqual(b["verdict"], "Partially matched")
        self.assertEqual(len(b["pairs"]), 4)
        self.assertTrue(any(p["right"] is None for p in b["pairs"]))          # the case only on the invoice
        statuses = {f["status"] for p in b["pairs"] for f in p["fields"]}
        self.assertTrue({"match", "mismatch", "missing", "not_applicable", "manual_review"} <= statuses)
        self.assertEqual({t["field"] for t in b["totals"]}, {"subtotal", "total_tax", "total", "other_charges", "currency"})

    def test_pdf_only_when_explicitly_requested_and_returned_inline(self):
        cv = Convo(self.c)
        cv.say("", ("PO.json", PO_BYTES), ("INV.json", INV_BYTES))
        self.llm.intent_pdf = True  # even if the model wrongly asks for a PDF...
        self.assertEqual(cv.say("Give me a short summary")["attachments"], [])
        self.llm.intent_pdf = False
        out = cv.say("Generate a PDF report")
        self.assertEqual(len(out["attachments"]), 1)
        pdf = base64.b64decode(out["attachments"][0]["data_b64"])
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertEqual(pymupdf.open(stream=pdf, filetype="pdf").page_count, 2)

    # ---- questions ----
    def test_free_question_is_grounded_through_llm(self):
        cv = Convo(self.c)
        cv.say("", ("PO.json", PO_BYTES))
        out = cv.say("What is the supplier of the PO?")
        self.assertIn("34,307.00", out["reply"])
        facts = self.llm.seen[-1]
        self.assertIn("FACTS", facts)
        self.assertIn("Never calculate", facts)

    def test_question_without_llm_is_graceful(self):
        set_llm_override(None)
        from app import llm as llm_mod
        old = llm_mod.GROQ_API_KEY
        llm_mod.GROQ_API_KEY = ""
        llm_mod._cached = None
        try:
            cv = Convo(self.c)
            cv.say("", ("PO.json", PO_BYTES))
            self.assertIn("GROQ", cv.say("What is the supplier?")["reply"].upper())
            self.assertIn("matching invoice", cv.say("reconcile")["reply"])
        finally:
            llm_mod.GROQ_API_KEY = old

    def test_only_one_document_asks_for_the_other(self):
        r = Convo(self.c).say("Reconcile these", ("PO.json", PO_BYTES))
        self.assertIn("matching invoice", r["reply"])

    def test_compare_two_invoices(self):
        inv2 = json.loads(json.dumps(INV_JSON))
        inv2["number"] = "INV-2026-0199"
        inv2["lines"][0]["unit_price"] = "1300"
        r = Convo(self.c).say("Compare two invoices", ("a.json", INV_BYTES), ("b.json", json.dumps(inv2).encode()))
        self.assertIn("Comparison", r["reply"])
        self.assertIn("INV-2026-0199", r["reply"])

    def test_duplicate_upload_is_not_added_twice(self):
        cv = Convo(self.c)
        cv.say("", ("a.json", PO_BYTES))
        r2 = cv.say("", ("again.json", PO_BYTES))
        self.assertIn("already uploaded", r2["reply"])
        self.assertEqual(len(r2["documents"]), 1)

    def test_clear_and_list(self):
        cv = Convo(self.c)
        cv.say("", ("PO.json", PO_BYTES))
        listing = cv.say("List the documents")["reply"]
        self.assertIn("Documents in this conversation", listing)
        self.assertIn("PO-2026-0087", listing)
        self.assertEqual(cv.say("Clear everything")["documents"], [])

    # ---- unsupported / unreadable / errors ----
    def test_unsupported_oversized_empty_and_fake_files(self):
        cv = Convo(self.c)
        self.assertIn("not a supported file type", cv.say("", ("virus.exe", b"MZ..."))["reply"])
        self.assertIn("does not look like a real PDF", cv.say("", ("fake.pdf", b"this is not a pdf"))["reply"])
        self.assertIn("empty", cv.say("", ("empty.txt", b""))["reply"])
        big = cv.say("", ("big.txt", b"x" * (11 * 1024 * 1024)))
        self.assertIn("MB limit", big["reply"])

    def test_scanned_pdf_and_image_are_reported_honestly_without_ocr(self):
        doc = pymupdf.open()
        doc.new_page().draw_rect(pymupdf.Rect(50, 50, 200, 200), fill=(0.5, 0.5, 0.5))
        out = Convo(self.c).say("", ("scan.pdf", doc.tobytes()))
        self.assertIn("OCR engine", out["reply"])
        png = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20), False).tobytes("png")
        self.assertIn("needs OCR", Convo(self.c).say("", ("photo.png", png))["reply"])

    def test_encrypted_pdf(self):
        doc = pymupdf.open()
        doc.new_page().insert_text((72, 72), "Invoice secret")
        data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="pw")
        self.assertIn("password-protected", Convo(self.c).say("", ("locked.pdf", data))["reply"])

    def test_model_returns_garbage_is_handled(self):
        self.llm.mode = "garbage"
        r = Convo(self.c).say("", ("x.txt", (SAMPLES / "PO-2026-0087.txt").read_bytes()))
        self.assertIn("Could not use", r["reply"])
        self.assertEqual(r["documents"], [])

    def test_invalid_structured_json_file(self):
        self.assertIn("not a valid structured document", Convo(self.c).say("", ("bad.json", b"{not json"))["reply"])

    # ---- file readers ----
    def test_loader_reads_xlsx_csv_text_pdf(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Item", "Qty", "Rate"])
        ws.append(["Widget", 5, 10.5])
        buf = io.BytesIO()
        wb.save(buf)
        x = loader.extract_text("a.xlsx", buf.getvalue())
        self.assertEqual(x.method, "excel")
        self.assertIn("Widget | 5 | 10.5", x.text)
        self.assertIn("Widget | 5", loader.extract_text("a.csv", b"Item,Qty\nWidget,5\n").text)
        d = pymupdf.open()
        d.new_page().insert_text((72, 72), "TAX INVOICE No INV-1 Total 1,000.00 Widget 5 pcs", fontsize=11)
        p = loader.extract_text("a.pdf", d.tobytes())
        self.assertEqual(p.method, "pdf-text")
        self.assertIn("INV-1", p.text)

    def test_excel_through_the_full_chat(self):
        wb = openpyxl.Workbook()
        wb.active.append(["PO-2026-0087", "Widget", 5])
        buf = io.BytesIO()
        wb.save(buf)
        self.assertIn("Read **PO PO-2026-0087**", Convo(self.c).say("", ("po.xlsx", buf.getvalue()))["reply"])

    # ---- app surface ----
    def test_health_gate_and_static_site(self):
        h = self.c.get("/api/health").json()
        for key in ("ai_model_configured", "tracing", "max_file_mb", "environment", "serverless"):
            self.assertIn(key, h)
        self.assertEqual(self.c.get("/api/gate").json(), {"required": False})
        self.assertEqual(self.c.get("/").status_code, 200)
        self.assertEqual(self.c.get("/app.js").status_code, 200)
        self.assertEqual(self.c.get("/samples/INV-2026-0142.json").status_code, 200)

    def test_feedback_without_tracing_is_a_harmless_noop(self):
        r = self.c.post("/api/feedback", json={"run_id": "00000000-0000-0000-0000-000000000000", "score": 1})
        self.assertEqual(r.json(), {"recorded": False})
        self.assertEqual(self.c.post("/api/feedback", json={"run_id": "x", "score": 5}).status_code, 422)

    def test_langserve_endpoints(self):
        r = self.c.post("/langserve/reconcile/invoke", json={"input": {"left": INV_JSON, "right": PO_JSON}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["output"]["verdict"], "Partially matched")
        r = self.c.post("/langserve/intent/invoke", json={"input": {"message": "Explain only GST differences"}})
        self.assertEqual(r.json()["output"]["focus"], ["gst"])
        self.assertEqual(self.c.get("/langserve/reconcile/playground/").status_code, 200)


class ServerlessModeTests(unittest.TestCase):
    """Simulates Vercel: VERCEL=1, read-only app folder behaviour, no static mount, smaller upload limits."""

    def test_vercel_environment_settings(self):
        code = (
            "import json\n"
            "from fastapi.testclient import TestClient\n"
            "from app.main import app\n"
            "c = TestClient(app)\n"
            "h = c.get('/api/health').json()\n"
            "root = c.get('/')\n"
            "print('RESULT', json.dumps({'env': h['environment'], 'serverless': h['serverless'], 'max_mb': h['max_file_mb'],"
            " 'req_mb': h['max_request_mb'], 'root_status': root.status_code}))\n"
        )
        env = dict(os.environ, VERCEL="1", PYTHONPATH=str(ROOT))
        p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=ROOT, timeout=120)
        line = [l for l in p.stdout.splitlines() if l.startswith("RESULT ")]
        self.assertTrue(line, p.stdout[-500:] + p.stderr[-800:])
        res = json.loads(line[0][7:])
        self.assertEqual(res, {"env": "vercel", "serverless": True, "max_mb": 3, "req_mb": 4.0, "root_status": 404})
        # root_status 404: the FastAPI app does not serve '/' on Vercel because the CDN serves public/index.html


if __name__ == "__main__":
    unittest.main(verbosity=2)
