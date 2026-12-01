"""Change 91: errors appear under the field they're about and keep what was typed; disabled buttons say why."""
import os as _os, tempfile as _tf
_os.environ.setdefault("HBM_KV_DIR", _tf.mkdtemp(prefix="hbm-kv-test-"))
import os
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("HBM_DATA_DIR", tempfile.mkdtemp(prefix="hbm-test-"))

from webapp import db  # noqa: E402


class InlineErrors(unittest.TestCase):
    def setUp(self):
        from webapp import app as appmod
        self.app = appmod.app
        self.app.config["TESTING"] = True
        db.init()
        email = "ux@homebuildermarketers.com"
        if not db.q("SELECT 1 FROM users WHERE email=?", (email,), one=True):
            db.x("INSERT INTO users (email, name, password_hash, is_admin, role, created_at) VALUES (?,?,?,?,?,?)",
                 (email, "U", "!", 0, "sales", time.time()))
        self.c = self.app.test_client()
        with self.c.session_transaction() as s:
            s["uid"] = db.q("SELECT id FROM users WHERE email=?", (email,), one=True)["id"]
            s["csrf"] = "t"

    def test_todo_error_sits_under_the_box_and_keeps_the_text(self):
        r = self.c.post("/todo/add", data={"paste": "not a website", "csrf": "t"}, follow_redirects=True)
        html = r.get_data(as_text=True)
        self.assertIn('id="paste-err"', html)
        self.assertIn("not a website</textarea>", html)
        self.assertIn('aria-invalid="true"', html)
        self.assertNotIn('id="paste-err"', self.c.get("/todo").get_data(as_text=True))  # shown once

    def test_run_audit_error_sits_under_the_website_field(self):
        r = self.c.post("/audits", data={"url": "", "csrf": "t"}, follow_redirects=True)
        html = r.get_data(as_text=True)
        self.assertIn('id="url-err"', html)
        self.assertIn("Enter the business", html)

    def test_labels_are_visible(self):
        self.assertIn('for="paste">Websites to add', self.c.get("/todo").get_data(as_text=True))
        self.assertIn('for="hist_q">Search audits', self.c.get("/").get_data(as_text=True))

    def test_account_save_says_why_it_is_disabled(self):
        self.assertIn("Change your name to save.", self.c.get("/account").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
