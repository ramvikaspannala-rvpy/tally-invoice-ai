"""Proves LangSmith tracing works, using a fake local LangSmith server. Run with the VS Code Run button."""
import email
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class FakeLangSmith:
    def __init__(self):
        self.captured = []  # (time, method, path, content_type, body)
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _go(self):
                n = int(self.headers.get("content-length") or 0)
                body = self.rfile.read(n) if n else b""
                outer.captured.append((time.time(), self.command, self.path, self.headers.get("content-type"), body))
                out = b"{}"
                if self.command == "GET" and self.path.startswith("/sessions"):  # project lookup
                    out = json.dumps([{"id": "11111111-2222-3333-4444-555555555555", "name": "probe",
                                       "tenant_id": "11111111-2222-3333-4444-555555555556",
                                       "start_time": "2026-11-29T00:00:00+00:00", "reference_dataset_id": None}]).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            do_GET = do_POST = do_PATCH = do_PUT = _go

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def runs(self):
        """Return ({run_id: run_dict}, all_text, first_run_post_time) from the multipart ingestion calls."""
        runs, text, first = {}, "", None
        for t, method, path, ct, body in self.captured:
            if "multipart" not in (ct or "") or "runs" not in path:
                continue
            first = first or t
            msg = email.message_from_bytes(b"Content-Type: " + ct.encode() + b"\r\n\r\n" + body)
            for part in msg.walk():
                name = part.get_param("name", header="content-disposition") or ""
                payload = part.get_payload(decode=True)
                if not payload:
                    continue
                text += payload.decode("utf-8", "replace") + "\n"
                if name.startswith("post.") and name.count(".") == 1:
                    try:
                        d = json.loads(payload)
                        runs[d["id"]] = d
                    except (ValueError, KeyError):
                        pass
        return runs, text, first


class TracingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ls = FakeLangSmith()
        env = dict(os.environ, LANGSMITH_TRACING="true", LANGSMITH_API_KEY="test-key", LANGSMITH_PROJECT="probe",
                   LANGSMITH_ENDPOINT=f"http://127.0.0.1:{cls.ls.port}", PYTHONPATH=str(ROOT))
        env.pop("APP_PASSWORD", None)
        p = subprocess.run([sys.executable, str(ROOT / "tests" / "_tracing_probe.py")], env=env, capture_output=True,
                           text=True, cwd=ROOT, timeout=120)
        line = [l for l in p.stdout.splitlines() if l.startswith("PROBE ")]
        if not line:
            raise AssertionError("probe failed:\n" + p.stdout[-800:] + p.stderr[-1500:])
        cls.probe = json.loads(line[0][6:])
        cls.runs, cls.text, cls.first_post = cls.ls.runs()
        cls.by_name = {}
        for r in cls.runs.values():
            cls.by_name.setdefault(r["name"], []).append(r)

    def test_root_run_id_matches_what_the_api_returned(self):
        root = self.by_name["chat_turn"][0]
        self.assertEqual(root["id"], self.probe["run_id"])
        self.assertIsNone(root.get("parent_run_id"))
        self.assertTrue(self.probe["traced"])

    def test_pipeline_stages_are_children_of_the_chat_turn(self):
        root_id = self.probe["run_id"]
        for stage in ("1_ingest_documents", "2_understand_request", "3_run_action", "4_compose_reply"):
            self.assertIn(stage, self.by_name, f"{stage} missing from trace")
            self.assertEqual(self.by_name[stage][0]["parent_run_id"], root_id)

    def test_decimal_engine_is_a_tool_run_under_run_action(self):
        eng = self.by_name["reconcile_engine_decimal"][0]
        self.assertEqual(eng["run_type"], "tool")
        self.assertEqual(eng["parent_run_id"], self.by_name["3_run_action"][0]["id"])

    def test_groq_calls_are_traced_with_clear_names(self):
        self.assertGreaterEqual(len(self.by_name.get("extract_document", [])), 2)  # one per uploaded file
        self.assertIn("understand_request", self.by_name)
        self.assertTrue(any(r["run_type"] == "llm" for r in self.runs.values()), "no LLM run recorded")

    def test_conversation_thread_and_tags_are_attached(self):
        self.assertIn("conv-xyz", self.text)       # thread_id metadata groups turns into one LangSmith thread
        self.assertIn("invoice-ai", self.text)     # tag

    def test_sensitive_values_never_reach_langsmith(self):
        for secret in ("ABCDE1234F", "50100234567890", "HDFC0001234"):
            self.assertNotIn(secret, self.text)
        self.assertIn("36XXXXXXXXXXXXX", self.text)  # the masked prompt IS visible, proving masking before the model
        self.assertNotIn("data_b64", self.text)

    def test_traces_were_flushed_before_the_response_returned(self):
        self.assertIsNotNone(self.first_post)
        self.assertLessEqual(self.first_post, self.probe["returned_at"])  # required for serverless (Vercel)

    def test_thumbs_up_becomes_langsmith_feedback(self):
        self.assertTrue(self.probe["feedback_recorded"])
        fb = [b for _, m, p, _, b in self.ls.captured if m == "POST" and p.rstrip("/").endswith("/feedback")]
        self.assertTrue(fb, "no feedback request reached LangSmith")
        body = json.loads(fb[0])
        self.assertEqual(body["key"], "user_helpful")
        self.assertEqual(body["run_id"], self.probe["run_id"])
        self.assertEqual(body["score"], 1)
        self.assertEqual(body["session_id"], "11111111-2222-3333-4444-555555555555")  # project id, not deprecated usage
        self.assertEqual(body["trace_id"], self.probe["run_id"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
