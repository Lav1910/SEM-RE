"""Change 100 fix: approving the writing rules approves exactly the version the page showed.
A page opened before the rules file changed can't approve the newer text, and an approved version isn't approved twice.
Runs on its own temporary database and its own copy of the rules file (never the real docs/ file)."""
import os as _os, tempfile as _tf
_os.environ.setdefault("HBM_KV_DIR", _tf.mkdtemp(prefix="hbm-kv-test-"))
import hashlib
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("HBM_DATA_DIR", tempfile.mkdtemp(prefix="hbm-test-"))


def version(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


class Approval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from webapp import app as appmod, db
        from webapp.content import core
        cls.app, cls.db = appmod.app, db
        appmod.app.config["TESTING"] = True
        db.init()
        core.ensure()
        email = "apboss@homebuildermarketers.com"
        if not db.q("SELECT 1 FROM users WHERE email=?", (email,), one=True):
            db.x("INSERT INTO users (email, name, password_hash, is_admin, role, created_at) VALUES (?,?,?,?,?,?)", (email, "apboss", "!", 1, "admin", time.time()))
        cls.uid = db.q("SELECT id FROM users WHERE email=?", (email,), one=True)["id"]

    def setUp(self):
        from webapp.content import core, views, drafting
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "rules.md")
        self.write("# Rules\n\nVersion one.\n")
        self.patches = [mock.patch.object(views, "RULES_PATH", self.path), mock.patch.object(drafting, "RULES_PATH", self.path),
                        mock.patch.dict(os.environ, {"HBM_CONTENT": "1", "HBM_COMMAND_CENTER": "1", "COMMAND_CENTER_EMAILS": "apboss@homebuildermarketers.com"})]
        for p in self.patches:
            p.start()
        core.save_settings("rules", {"status": "draft", "sha": None, "approved_by": None, "approved_at": None})
        self.db.x("DELETE FROM ct_events WHERE action IN ('rules_approved', 'rules_approval_refused')")

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def write(self, text):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text)
        self.text = text

    def client(self):
        c = self.app.test_client()
        with c.session_transaction() as s:
            s["uid"], s["csrf"] = self.uid, "t"
        return c

    def approve(self, c, shown):
        return c.post("/content/rules", data={"csrf": "t", "action": "approve", "version": shown})

    def events(self):
        return [(r["action"], r["detail"]) for r in self.db.q("SELECT action, detail FROM ct_events WHERE action LIKE 'rules_appro%' ORDER BY id")]

    def stored(self):
        from webapp.content.core import settings
        return settings()["rules"]

    def test_the_page_sends_the_version_it_shows(self):
        page = self.client().get("/content/rules").get_data(as_text=True)
        self.assertIn(f'name="version" value="{version(self.text)}"', page)
        self.assertIn(f"Approve version {version(self.text)}", page)

    def test_matching_version_is_approved_and_logged(self):
        v = version(self.text)
        self.approve(self.client(), v)
        self.assertEqual((self.stored()["status"], self.stored()["sha"]), ("approved", v))
        self.assertEqual(len(self.events()), 1)
        self.assertEqual(self.events()[0][0], "rules_approved")
        self.assertIn(f'"shown": "{v}"', self.events()[0][1])

    def test_stale_page_cannot_approve_newer_text(self):
        c = self.client()
        shown = version(self.text)          # the page was opened on version one...
        self.write("# Rules\n\nVersion two, changed after the page opened.\n")
        self.approve(c, shown)              # ...and Approve was clicked after the file changed
        self.assertEqual(self.stored()["status"], "draft")
        self.assertIsNone(self.stored()["sha"])
        (action, detail), = self.events()
        self.assertEqual(action, "rules_approval_refused")
        self.assertIn('"reason": "stale"', detail)
        self.assertIn(shown, detail)
        self.assertIn(version(self.text), detail)
        self.approve(c, "")                 # an old form with no version at all is refused too
        self.assertEqual(self.stored()["status"], "draft")

    def test_duplicate_approval_changes_nothing(self):
        c = self.client()
        v = version(self.text)
        self.approve(c, v)
        first = dict(self.stored())
        time.sleep(0.01)
        self.approve(c, v)
        self.assertEqual(self.stored(), first)  # same approver and time as the first approval
        self.assertEqual([a for a, _ in self.events()], ["rules_approved", "rules_approval_refused"])
        self.assertIn('"reason": "already_approved"', self.events()[1][1])
        page = c.get("/content/rules").get_data(as_text=True)
        self.assertIn("Approval history", page)
        self.assertIn("Refused: already approved", page)
        self.assertNotIn('name="version"', page)  # no Approve button once this version is approved

    def test_changed_rules_need_a_new_approval_of_the_new_version(self):
        c = self.client()
        self.approve(c, version(self.text))
        self.write("# Rules\n\nVersion three.\n")
        from webapp.content import drafting
        self.assertFalse(drafting.rules_approved()[0])  # drafting stops until the new version is approved
        self.approve(c, version(self.text))
        self.assertEqual(self.stored()["sha"], version(self.text))
        self.assertTrue(drafting.rules_approved()[0])


if __name__ == "__main__":
    unittest.main()
