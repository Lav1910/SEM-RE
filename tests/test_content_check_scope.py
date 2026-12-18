"""Change 100: an automated pass is labelled as covering the implemented checks only, not full rule compliance.
Wording only: the gates (what passes, what blocks, which stage an item moves to) are unchanged. Isolated: its own
temporary database, AI calls mocked, the real rules file read but never written."""
import os as _os, tempfile as _tf
_os.environ.setdefault("HBM_KV_DIR", _tf.mkdtemp(prefix="hbm-kv-test-"))
import markupsafe
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("HBM_DATA_DIR", tempfile.mkdtemp(prefix="hbm-test-"))

from webapp.content import ai, drafting as D, facts as F  # noqa: E402

NO_CLAIMS = {"output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps({"claims": []})}]}],
             "usage": {"input_tokens": 10, "output_tokens": 10}}


class Scope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from webapp import app as appmod, db
        from webapp.content import core
        cls.app, cls.db = appmod.app, db
        appmod.app.config["TESTING"] = True
        db.init()
        core.ensure()
        email = "scboss@homebuildermarketers.com"
        if not db.q("SELECT 1 FROM users WHERE email=?", (email,), one=True):
            db.x("INSERT INTO users (email, name, password_hash, is_admin, role, created_at) VALUES (?,?,?,?,?,?)", (email, "scboss", "!", 1, "admin", time.time()))
        cls.uid = db.q("SELECT id FROM users WHERE email=?", (email,), one=True)["id"]
        now = time.time()
        cls.cid = db.x("INSERT INTO cc_clients (name, domain, package, status, go_live, created_at) VALUES (?,?,?,?,?,?)",
                       ("Scope Builders", "scope.example", "Growth", "active", "2026-01-05", now))
        db.x("INSERT INTO cc_deliverables (client_id, item, month, title, status, url, source, ext_id, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
             (cls.cid, "blog", "baseline", "Deck guide", "published", "https://scope.example/deck-guide", "sitemap", "s1", now))
        db.upsert("ct_client_settings", {"client_id": cls.cid, "client_reviews": 1, "pilot": 1, "updated_at": now}, ["client_id"])
        cls.iid = db.x("INSERT INTO ct_items (client_id, kind, month, slot, stage, title, keyword, created_at) VALUES (?,?,?,?, 'idea', ?,?,?)",
                       (cls.cid, "gbp_post", "2026-12", 1, "Winter tip", "winnipeg deck tip", now))
        _, cls.sha = D.rules()
        from webapp.content.core import save_settings
        save_settings("rules", {"status": "approved", "sha": cls.sha, "approved_by": "test"})

    def env(self):
        return mock.patch.dict(os.environ, {"HBM_CONTENT": "1", "HBM_COMMAND_CENTER": "1", "COMMAND_CENTER_EMAILS": "scboss@homebuildermarketers.com"})

    def client(self):
        c = self.app.test_client()
        with c.session_transaction() as s:
            s["uid"], s["csrf"] = self.uid, "t"
        return c

    def save_passing_version(self):
        it = dict(self.db.q("SELECT * FROM ct_items WHERE id=?", (self.iid,), one=True))
        c = dict(self.db.q("SELECT * FROM cc_clients WHERE id=?", (self.cid,), one=True))
        body = {"text": "Plan where the snow goes in Winnipeg before the next storm. " + "Keep paths and gates clear. " * 12,
                "button": "LEARN_MORE", "link_url": "https://scope.example/deck-guide"}
        with mock.patch.object(ai.config, "key", return_value="k"), mock.patch.object(ai, "_post", return_value=NO_CLAIMS):
            return D.save_version(it, c, body, {"source": "test"}, "test", source="outside")

    def test_scope_lists_rule_4_and_link_types_as_needing_a_reviewer(self):
        text = " ".join(D.CHECK_SCOPE["needs_reviewer"])
        self.assertIn("Rule 4", text)
        self.assertIn("service, location or project pages", text)
        self.assertIn("words-to-avoid setting", text)
        self.assertTrue(D.CHECK_SCOPE["automated"])

    def test_gates_unchanged_a_place_name_alone_still_passes(self):
        # wording-only change: this copy names a city with no verified service area, exactly as before it still passes
        v = self.save_passing_version()
        self.assertEqual(v["text_status"], "pass")
        rep = json.loads(v["facts"])
        self.assertEqual((rep["pass"], rep["blocking"]), (True, 0))
        self.assertEqual(self.db.q("SELECT stage FROM ct_items WHERE id=?", (self.iid,), one=True)["stage"], "facts")

    def test_item_page_labels_a_pass_as_automated_only(self):
        self.save_passing_version()
        with self.env():
            page = self.client().get(f"/content/items/{self.iid}").get_data(as_text=True)
        self.assertIn("Automated checks passed", page)
        self.assertIn(str(markupsafe.escape(D.CHECK_SCOPE_NOTE)), page)
        self.assertIn("Needs a reviewer", page)
        self.assertIn("Rule 4", page)
        self.assertNotIn("nothing blocks approval", page)

    def test_rules_page_shows_the_scope_without_changing_the_rules(self):
        with self.env():
            page = self.client().get("/content/rules").get_data(as_text=True)
        self.assertIn("What the app checks automatically", page)
        self.assertIn(str(markupsafe.escape(D.CHECK_SCOPE_NOTE)), page)
        self.assertEqual(D.rules()[1], self.sha)

    def test_api_returns_the_scope_with_the_result(self):
        from webapp import mcp
        _, tok, _ = mcp.create_token(self.uid, "pat", "scope test")
        body = {"text": "A short winter tip about paths. " + "Keep gates clear. " * 20, "button": "LEARN_MORE",
                "link_url": "https://scope.example/deck-guide"}
        with self.env(), mock.patch.object(ai.config, "key", return_value="k"), mock.patch.object(ai, "_post", return_value=NO_CLAIMS):
            c = self.app.test_client()
            owed = c.get("/content/api/owed", headers={"Authorization": f"Bearer {tok}"}).get_json()
            j = c.post(f"/content/api/items/{self.iid}/draft", json={"draft": body, "model": "test"},
                       headers={"Authorization": f"Bearer {tok}"}).get_json()
        mine = [x for x in owed["items"] if x["item"]["id"] == self.iid]
        self.assertEqual(mine[0]["check_scope"]["note"], D.CHECK_SCOPE_NOTE)
        self.assertEqual(j["facts_check"]["note"], D.CHECK_SCOPE_NOTE)
        self.assertEqual(j["facts_check"]["scope"]["needs_reviewer"], D.CHECK_SCOPE["needs_reviewer"])
        self.assertTrue(j["facts_check"]["pass"])


if __name__ == "__main__":
    unittest.main()
