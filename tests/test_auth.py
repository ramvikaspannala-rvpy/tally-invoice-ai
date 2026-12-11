"""Tests the optional access gate used for public deployments."""
import base64
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.main as main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


def basic(pw: str) -> dict:
    return {"Authorization": "Basic " + base64.b64encode(f"user:{pw}".encode()).decode()}


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(main.app)
        self.old = main.APP_PASSWORD

    def tearDown(self):
        main.APP_PASSWORD = self.old

    def test_open_when_no_password_set(self):
        main.APP_PASSWORD = ""
        self.assertEqual(self.c.get("/api/health").status_code, 200)

    def test_api_locked_when_password_set_but_site_and_gate_stay_reachable(self):
        main.APP_PASSWORD = "demo-pass"
        self.assertEqual(self.c.get("/").status_code, 200)               # static page (the CDN serves it on Vercel)
        self.assertEqual(self.c.get("/api/gate").json(), {"required": True})
        self.assertEqual(self.c.get("/api/health").status_code, 401)
        self.assertEqual(self.c.post("/api/chat", data={"message": "hi"}).status_code, 401)
        self.assertEqual(self.c.post("/api/feedback", json={"run_id": "x", "score": 1}).status_code, 401)

    def test_x_access_code_header_and_basic_auth_both_work(self):
        main.APP_PASSWORD = "demo-pass"
        self.assertEqual(self.c.get("/api/health", headers={"X-Access-Code": "wrong"}).status_code, 401)
        self.assertEqual(self.c.get("/api/health", headers={"X-Access-Code": "demo-pass"}).status_code, 200)
        self.assertEqual(self.c.get("/api/health", headers=basic("wrong")).status_code, 401)
        self.assertEqual(self.c.get("/api/health", headers=basic("demo-pass")).status_code, 200)
        self.assertEqual(self.c.post("/api/chat", data={"message": "help"}, headers={"X-Access-Code": "demo-pass"}).status_code, 200)

    def test_healthz_stays_open_for_the_platform(self):
        main.APP_PASSWORD = "demo-pass"
        self.assertEqual(self.c.get("/healthz").status_code, 200)

    def test_langserve_is_protected_too(self):
        main.APP_PASSWORD = "demo-pass"
        self.assertEqual(self.c.post("/langserve/reconcile/invoke", json={"input": {}}).status_code, 401)


if __name__ == "__main__":
    unittest.main(verbosity=2)
