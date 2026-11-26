import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app
from services.auth_service import register_and_create_session
from services.db_service import get_connection
from services.quotelytics_db_service import get_connection as get_ql_connection


class TestSecurityHardening(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_01_security_headers_on_public_and_https_requests(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(resp.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin")
        self.assertIn("frame-ancestors 'none'", resp.headers.get("Content-Security-Policy", ""))
        self.assertIn("geolocation=()", resp.headers.get("Permissions-Policy", ""))

        https_resp = self.client.get("/", headers={"X-Forwarded-Proto": "https"})
        self.assertIn("max-age=31536000", https_resp.headers.get("Strict-Transport-Security", ""))

    def test_02_csrf_middleware_enforces_cookie_mutations_when_enabled(self):
        import uuid
        email = f"csrf_{uuid.uuid4().hex[:8]}@example.ca"
        _, token = register_and_create_session(
            name="CSRF Tester",
            email=email,
            company="Test Co",
            origin_zip="M5V 2T6",
            password="TestPass12345!",
        )

        with patch.dict(os.environ, {"ENABLE_FAILSAFE_CSRF": "true"}):
            # Cookie-authenticated POST without X-CSRF-Token must be rejected (403)
            bad = self.client.post(
                "/api/notifications/read-all",
                cookies={"quotelytics_session": token, "quotelytics_csrf": "tok_abc123"},
            )
            self.assertEqual(bad.status_code, 403)
            self.assertIn("CSRF", bad.json().get("detail", ""))

            # Matching quotelytics_csrf cookie + X-CSRF-Token header succeeds
            good = self.client.post(
                "/api/notifications/read-all",
                cookies={"quotelytics_session": token, "quotelytics_csrf": "tok_abc123"},
                headers={"X-CSRF-Token": "tok_abc123"},
            )
            self.assertEqual(good.status_code, 200)

    def test_03_xss_escaping_and_csrf_fetch_wrapper_in_frontend(self):
        js_text = Path("static/js/global-chrome.js").read_text(encoding="utf-8")
        self.assertIn("window.escapeHtml = escapeHtml;", js_text)
        self.assertIn("X-CSRF-Token", js_text)
        self.assertIn("quotelytics_csrf", js_text)

        acc_text = Path("templates/console/account.html").read_text(encoding="utf-8")
        self.assertIn("_esc(ownerName)", acc_text)
        self.assertIn("_esc(m.invited_email)", acc_text)
        self.assertNotIn("onclick=\"revokeTeamMember('${m.id}')\"", acc_text)

    def test_04_sqlite_connections_use_wal_busy_timeout_and_foreign_keys(self):
        for getter in (get_connection, get_ql_connection):
            conn = getter()
            try:
                fk = conn.execute("PRAGMA foreign_keys").fetchone()[0]
                bt = conn.execute("PRAGMA busy_timeout").fetchone()[0]
                self.assertEqual(fk, 1)
                self.assertGreaterEqual(bt, 30000)
            finally:
                conn.close()

    def test_05_clean_prod_db_initializer_script(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_db = Path(tmpdir) / "prod_clean.db"
            env = dict(os.environ)
            env["QUOTELYTICS_ADMIN_EMAIL"] = "prod.owner@quotelytics.ca"
            env["QUOTELYTICS_ADMIN_PASSWORD"] = "SuperSecureProdPass2026!"
            proc = subprocess.run(
                [sys.executable, "scripts/init_clean_prod_db.py", "--output", str(out_db)],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertTrue(out_db.exists())

            conn = sqlite3.connect(str(out_db))
            try:
                rows = conn.execute("SELECT email, role FROM users").fetchall()
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0], ("prod.owner@quotelytics.ca", "ADMIN"))
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
