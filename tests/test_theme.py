"""Change 90: each person can switch the app to the dark glass look; client pages and everyone else stay light."""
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


class ThemeSwitch(unittest.TestCase):
    def client(self, email):
        from webapp import app as appmod
        app = appmod.app
        app.config["TESTING"] = True
        db.init()
        if not db.q("SELECT 1 FROM users WHERE email=?", (email,), one=True):
            db.x("INSERT INTO users (email, name, password_hash, is_admin, role, created_at) VALUES (?,?,?,?,?,?)",
                 (email, "T", "!", 0, "sales", time.time()))
        c = app.test_client()
        with c.session_transaction() as s:
            s["uid"] = db.q("SELECT id FROM users WHERE email=?", (email,), one=True)["id"]
            s["csrf"] = "t"
        return c

    def body_class(self, c, path="/todo"):
        html = c.get(path).get_data(as_text=True)
        return html.split("<body", 1)[1].split(">", 1)[0]

    def test_light_by_default_and_switch_is_personal(self):
        a, b = self.client("theme-a@homebuildermarketers.com"), self.client("theme-b@homebuildermarketers.com")
        self.assertNotIn("glass", self.body_class(a))
        r = a.post("/account/theme", data={"theme": "glass", "csrf": "t"})
        self.assertEqual(r.status_code, 302)
        self.assertIn("glass", self.body_class(a))
        self.assertNotIn("glass", self.body_class(b))  # a teammate still sees the light look
        a.post("/account/theme", data={"theme": "light", "csrf": "t"})
        self.assertNotIn("glass", self.body_class(a))

    def test_unknown_theme_is_refused(self):
        a = self.client("theme-c@homebuildermarketers.com")
        self.assertEqual(a.post("/account/theme", data={"theme": "neon", "csrf": "t"}).status_code, 400)

    def test_account_page_offers_the_choice(self):
        html = self.client("theme-d@homebuildermarketers.com").get("/account").get_data(as_text=True)
        self.assertIn("Appearance", html)
        self.assertIn('value="glass"', html)


if __name__ == "__main__":
    unittest.main()


class UnslopScope(unittest.TestCase):
    """Change 95: the unslop patch is scoped to internal pages; client pages keep app.css as it is."""
    def test_patch_only_targets_internal_pages(self):
        css = open(os.path.join(ROOT, "webapp", "static", "app-unslop.css")).read()
        rules = [l for l in css.splitlines() if "{" in l and not l.startswith("@")]
        self.assertTrue(rules)
        self.assertTrue(all("body.app" in l for l in rules))

    def test_internal_pages_carry_the_app_class(self):
        from webapp import app as appmod
        app = appmod.app
        app.config["TESTING"] = True
        db.init()
        email = "scope@homebuildermarketers.com"
        if not db.q("SELECT 1 FROM users WHERE email=?", (email,), one=True):
            db.x("INSERT INTO users (email, name, password_hash, is_admin, role, created_at) VALUES (?,?,?,?,?,?)",
                 (email, "S", "!", 0, "sales", time.time()))
        c = app.test_client()
        with c.session_transaction() as s:
            s["uid"] = db.q("SELECT id FROM users WHERE email=?", (email,), one=True)["id"]
        body = c.get("/todo").get_data(as_text=True).split("<body", 1)[1].split(">", 1)[0]
        self.assertIn("app", body.split('"')[1].split())
