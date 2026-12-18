"""Change 100: an automated pass is labelled as covering the implemented checks only, not full rule compliance.

UI wording only (item page, rules page, flash messages, versions table; runbook). Nothing else may move:
- the content API's response shapes are compared with commit f452379 on every path below (pass, fail and error paths);
- gates and stored results are unchanged (a draft naming a city with no verified service area still passes).
Isolated: a temporary database, AI calls mocked, the real rules file read but never written.
"""
import os as _os, tempfile as _tf
_os.environ.setdefault("HBM_KV_DIR", _tf.mkdtemp(prefix="hbm-kv-test-"))
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

import markupsafe

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("HBM_DATA_DIR", tempfile.mkdtemp(prefix="hbm-test-"))

from webapp.content import ai, drafting as D  # noqa: E402

ADMIN = "scboss@homebuildermarketers.com"


def reply(payload):
    """A mocked OpenAI answer whose text is `payload` as JSON."""
    return {"output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(payload)}]}],
            "usage": {"input_tokens": 10, "output_tokens": 10}}


def keypaths(x, p="$", out=None):
    """{path: sorted type names}: every key path in a JSON value, list elements merged under '[]'."""
    out = {} if out is None else out
    if isinstance(x, dict):
        out.setdefault(p, set()).add("object")
        for k, v in x.items():
            keypaths(v, f"{p}.{k}", out)
    elif isinstance(x, list):
        out.setdefault(p, set()).add("array")
        for v in x:
            keypaths(v, p + "[]", out)
    else:
        out.setdefault(p, set()).add(type(x).__name__)
    return out


def api_shapes(app, db, core, F, mcp):
    """Call every content-API path once on a fresh client and return {case: {"status": int, "paths": {path: [types]}}}.
    Used by the tests below and, unchanged, to record BASELINE from commit f452379."""
    now = time.time
    email = f"apishape{int(now() * 1000)}@homebuildermarketers.com"
    uid = db.x("INSERT INTO users (email, name, password_hash, is_admin, role, created_at) VALUES (?,?,?,?,?,?)",
               (email, "api", "!", 1, "admin", now()))
    cid = db.x("INSERT INTO cc_clients (name, domain, status, go_live, created_at) VALUES (?,?,?,?,?)",
               ("Shape Co", "shape.example", "active", "2026-01-05", now()))
    db.x("INSERT INTO cc_deliverables (client_id, item, month, title, status, url, source, ext_id, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
         (cid, "blog", "baseline", "Guide", "published", "https://shape.example/guide", "sitemap", f"g{cid}", now()))
    fid = F.add(cid, "process", "Process", "3D design model", "test")
    pilot = lambda on: db.upsert("ct_client_settings", {"client_id": cid, "client_reviews": 1, "pilot": on, "updated_at": now()}, ["client_id"])  # noqa: E731
    pilot(1)
    slot = [0]

    def item(stage="idea"):
        slot[0] += 1
        return db.x("INSERT INTO ct_items (client_id, kind, month, slot, stage, title, keyword, created_at) VALUES (?, 'gbp_post', '2026-12', ?, ?, 'T', 'kw', ?)",
                    (cid, slot[0], stage, now()))
    from webapp.content import drafting, ai as ai_mod
    _, tok, _ = mcp.create_token(uid, "pat", "shape test")
    H = {"Authorization": f"Bearer {tok}"}
    good = {"text": "word " * 90, "button": "LEARN_MORE", "link_url": "https://shape.example/guide"}
    out = {}

    def rec(name, r):
        out[name] = {"status": r.status_code, "paths": {k: sorted(v) for k, v in keypaths(r.get_json(silent=True)).items()}}
    c = app.test_client()
    env = {"HBM_CONTENT": "1", "HBM_COMMAND_CENTER": "1", "COMMAND_CENTER_EMAILS": email}  # the token's account is a content admin
    with mock.patch.dict(os.environ, env), mock.patch.object(ai_mod.config, "key", return_value="k"):
        core.save_settings("rules", {"status": "approved", "sha": drafting.rules()[1], "approved_by": "test"})
        a = item()
        rec("owed_no_token", c.get("/content/api/owed"))
        rec("draft_no_token", c.post(f"/content/api/items/{a}/draft", json={"draft": good}))
        rec("owed", c.get("/content/api/owed", headers=H))
        rec("draft_bad_body_400", c.post(f"/content/api/items/{a}/draft", json={"draft": "nope"}, headers=H))
        rec("draft_unknown_item_404", c.post("/content/api/items/999999/draft", json={"draft": good}, headers=H))
        with mock.patch.object(ai_mod, "_post", return_value=reply({"claims": []})):
            rec("draft_pass", c.post(f"/content/api/items/{a}/draft", json={"draft": good, "model": "m"}, headers=H))
        fail_claims = {"claims": [{"text": "3D design model", "kind": "client", "fact_ids": [f"F{fid}"]},
                                  {"text": "best in town", "kind": "client", "fact_ids": []}]}
        with mock.patch.object(ai_mod, "_post", return_value=reply(fail_claims)):
            rec("draft_fail", c.post(f"/content/api/items/{item()}/draft",
                                     json={"draft": dict(good, text="Call (204) 555-0100. " + "word " * 90), "model": "m"}, headers=H))
        with mock.patch.object(ai_mod, "_post", side_effect=ai_mod.ProviderError("HTTP 500: down")):
            rec("draft_check_down_503", c.post(f"/content/api/items/{item()}/draft", json={"draft": good}, headers=H))
        rec("draft_past_drafting_409", c.post(f"/content/api/items/{item('approved')}/draft", json={"draft": good}, headers=H))
        pilot(0)
        rec("draft_not_pilot_409", c.post(f"/content/api/items/{item()}/draft", json={"draft": good}, headers=H))
        pilot(1)
        core.save_settings("rules", {"status": "draft", "sha": None})
        rec("draft_rules_not_approved_409", c.post(f"/content/api/items/{item()}/draft", json={"draft": good}, headers=H))
    return out


# Recorded from commit f452379 (Dec 18, 2026) by running api_shapes() above against that commit's code in a throwaway
# copy, on a temporary database with the AI mocked. Every path, status and type must stay exactly the same.
BASELINE = json.loads(r'''{
 "draft_bad_body_400": {
  "paths": {
   "$": [
    "object"
   ],
   "$.error": [
    "str"
   ]
  },
  "status": 400
 },
 "draft_check_down_503": {
  "paths": {
   "$": [
    "object"
   ],
   "$.error": [
    "str"
   ]
  },
  "status": 503
 },
 "draft_fail": {
  "paths": {
   "$": [
    "object"
   ],
   "$.facts_check": [
    "object"
   ],
   "$.facts_check.blocking": [
    "int"
   ],
   "$.facts_check.claims": [
    "array"
   ],
   "$.facts_check.claims[]": [
    "object"
   ],
   "$.facts_check.claims[].fact_ids": [
    "array"
   ],
   "$.facts_check.claims[].fact_ids[]": [
    "str"
   ],
   "$.facts_check.claims[].kind": [
    "str"
   ],
   "$.facts_check.claims[].note": [
    "str"
   ],
   "$.facts_check.claims[].severity": [
    "str"
   ],
   "$.facts_check.claims[].text": [
    "str"
   ],
   "$.facts_check.claims[].verdict": [
    "str"
   ],
   "$.facts_check.issues": [
    "array"
   ],
   "$.facts_check.issues[]": [
    "object"
   ],
   "$.facts_check.issues[].detail": [
    "str"
   ],
   "$.facts_check.issues[].severity": [
    "str"
   ],
   "$.facts_check.issues[].text": [
    "str"
   ],
   "$.facts_check.issues[].type": [
    "str"
   ],
   "$.facts_check.pass": [
    "bool"
   ],
   "$.review": [
    "str"
   ],
   "$.version": [
    "int"
   ]
  },
  "status": 200
 },
 "draft_no_token": {
  "paths": {
   "$": [
    "object"
   ],
   "$.error": [
    "str"
   ]
  },
  "status": 404
 },
 "draft_not_pilot_409": {
  "paths": {
   "$": [
    "object"
   ],
   "$.error": [
    "str"
   ]
  },
  "status": 409
 },
 "draft_pass": {
  "paths": {
   "$": [
    "object"
   ],
   "$.facts_check": [
    "object"
   ],
   "$.facts_check.blocking": [
    "int"
   ],
   "$.facts_check.claims": [
    "array"
   ],
   "$.facts_check.issues": [
    "array"
   ],
   "$.facts_check.pass": [
    "bool"
   ],
   "$.review": [
    "str"
   ],
   "$.version": [
    "int"
   ]
  },
  "status": 200
 },
 "draft_past_drafting_409": {
  "paths": {
   "$": [
    "object"
   ],
   "$.error": [
    "str"
   ]
  },
  "status": 409
 },
 "draft_rules_not_approved_409": {
  "paths": {
   "$": [
    "object"
   ],
   "$.error": [
    "str"
   ]
  },
  "status": 409
 },
 "draft_unknown_item_404": {
  "paths": {
   "$": [
    "object"
   ],
   "$.error": [
    "str"
   ]
  },
  "status": 404
 },
 "owed": {
  "paths": {
   "$": [
    "object"
   ],
   "$.items": [
    "array"
   ],
   "$.items[]": [
    "object"
   ],
   "$.items[].facts": [
    "array"
   ],
   "$.items[].facts[]": [
    "object"
   ],
   "$.items[].facts[].category": [
    "str"
   ],
   "$.items[].facts[].id": [
    "str"
   ],
   "$.items[].facts[].label": [
    "str"
   ],
   "$.items[].facts[].status": [
    "str"
   ],
   "$.items[].facts[].value": [
    "str"
   ],
   "$.items[].item": [
    "object"
   ],
   "$.items[].item.angle": [
    "NoneType"
   ],
   "$.items[].item.client": [
    "str"
   ],
   "$.items[].item.domain": [
    "str"
   ],
   "$.items[].item.due": [
    "NoneType"
   ],
   "$.items[].item.id": [
    "int"
   ],
   "$.items[].item.keyword": [
    "str"
   ],
   "$.items[].item.kind": [
    "str"
   ],
   "$.items[].item.month": [
    "str"
   ],
   "$.items[].item.reasons": [
    "array"
   ],
   "$.items[].item.stage": [
    "str"
   ],
   "$.items[].item.title": [
    "str"
   ],
   "$.items[].post_to": [
    "str"
   ],
   "$.items[].return_shape": [
    "str"
   ],
   "$.items[].site_urls": [
    "array"
   ],
   "$.items[].site_urls[]": [
    "str"
   ],
   "$.items[].writing_rules": [
    "object"
   ],
   "$.items[].writing_rules.approved": [
    "bool"
   ],
   "$.items[].writing_rules.text": [
    "str"
   ],
   "$.items[].writing_rules.version": [
    "str"
   ],
   "$.note": [
    "str"
   ]
  },
  "status": 200
 },
 "owed_no_token": {
  "paths": {
   "$": [
    "object"
   ],
   "$.error": [
    "str"
   ]
  },
  "status": 404
 }
}''')


# The status each case must reach, written out independently of BASELINE: a fixture recorded from a broken harness
# (for example every call refused with 404) fails here instead of passing vacuously.
EXPECTED_STATUS = {"owed_no_token": 404, "draft_no_token": 404, "owed": 200, "draft_bad_body_400": 400,
                   "draft_unknown_item_404": 404, "draft_pass": 200, "draft_fail": 200, "draft_check_down_503": 503,
                   "draft_past_drafting_409": 409, "draft_not_pilot_409": 409, "draft_rules_not_approved_409": 409}
# Paths that only exist when the real endpoint ran (not an error page or a refusal).
MUST_HAVE = {"owed": ["$.items[].item.id", "$.items[].facts[].status", "$.items[].writing_rules.version", "$.items[].post_to"],
             "draft_pass": ["$.version", "$.facts_check.pass", "$.facts_check.claims", "$.review"],
             "draft_fail": ["$.facts_check.issues[].type", "$.facts_check.claims[].verdict", "$.facts_check.blocking"]}


class ApiShapesUnchanged(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from webapp import app as appmod, db, mcp
        from webapp.content import core, facts as F
        appmod.app.config["TESTING"] = True
        db.init()
        core.ensure()
        cls.got = api_shapes(appmod.app, db, core, F, mcp)

    def test_same_cases(self):
        self.assertEqual(sorted(self.got), sorted(BASELINE))
        self.assertEqual(sorted(EXPECTED_STATUS), sorted(BASELINE))

    def test_baseline_itself_reached_the_real_endpoints(self):
        for case, status in EXPECTED_STATUS.items():
            self.assertEqual(BASELINE[case]["status"], status, case)
        for case, paths in MUST_HAVE.items():
            for path in paths:
                self.assertIn(path, BASELINE[case]["paths"], f"{case}: {path}")

    def test_each_case_reaches_its_expected_status_now(self):
        for case, status in EXPECTED_STATUS.items():
            with self.subTest(case=case):
                self.assertEqual(self.got[case]["status"], status)
        for case, paths in MUST_HAVE.items():
            for path in paths:
                self.assertIn(path, self.got[case]["paths"], f"{case}: {path}")

    def test_each_path_status_and_shape_matches_f452379(self):
        for case, want in BASELINE.items():
            with self.subTest(case=case):
                self.assertEqual(self.got[case]["status"], want["status"])
                self.assertEqual(self.got[case]["paths"], want["paths"])

    def test_removed_scope_fields_stay_out(self):
        # the fields 663ed52 added and the follow-up removed; "$.note" on /owed is older (it's in f452379) and stays
        removed = ("$.items[].check_scope", "$.facts_check.note", "$.facts_check.scope")
        for case, got in self.got.items():
            self.assertFalse([p for p in got["paths"] if p.startswith(removed)], case)
        self.assertIn("$.note", BASELINE["owed"]["paths"])


class Display(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from webapp import app as appmod, db
        from webapp.content import core
        cls.app, cls.db, cls.core = appmod.app, db, core
        appmod.app.config["TESTING"] = True
        db.init()
        core.ensure()
        if not db.q("SELECT 1 FROM users WHERE email=?", (ADMIN,), one=True):
            db.x("INSERT INTO users (email, name, password_hash, is_admin, role, created_at) VALUES (?,?,?,?,?,?)", (ADMIN, "scboss", "!", 1, "admin", time.time()))
        cls.uid = db.q("SELECT id FROM users WHERE email=?", (ADMIN,), one=True)["id"]
        now = time.time()
        cls.cid = db.x("INSERT INTO cc_clients (name, domain, package, status, go_live, created_at) VALUES (?,?,?,?,?,?)",
                       ("Scope Builders", "scope.example", "Growth", "active", "2026-01-05", now))
        db.x("INSERT INTO cc_deliverables (client_id, item, month, title, status, url, source, ext_id, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
             (cls.cid, "blog", "baseline", "Deck guide", "published", "https://scope.example/deck-guide", "sitemap", "s1", now))
        db.upsert("ct_client_settings", {"client_id": cls.cid, "client_reviews": 1, "pilot": 1, "updated_at": now}, ["client_id"])
        cls.sha = D.rules()[1]

    def setUp(self):
        self.core.save_settings("rules", {"status": "approved", "sha": self.sha, "approved_by": "test"})
        self.iid = self.db.x("INSERT INTO ct_items (client_id, kind, month, slot, stage, title, keyword, created_at) VALUES (?,?,?,?, 'idea', ?,?,?)",
                             (self.cid, "gbp_post", "2026-12", int(time.time() * 1000) % 100000, "Winter tip", "winnipeg deck tip", time.time()))

    def env(self):
        return mock.patch.dict(os.environ, {"HBM_CONTENT": "1", "HBM_COMMAND_CENTER": "1", "COMMAND_CENTER_EMAILS": ADMIN})

    def client(self):
        c = self.app.test_client()
        with c.session_transaction() as s:
            s["uid"], s["csrf"] = self.uid, "t"
        return c

    def save(self, text, claims):
        it = dict(self.db.q("SELECT * FROM ct_items WHERE id=?", (self.iid,), one=True))
        c = dict(self.db.q("SELECT * FROM cc_clients WHERE id=?", (self.cid,), one=True))
        body = {"text": text, "button": "LEARN_MORE", "link_url": "https://scope.example/deck-guide"}
        with mock.patch.object(ai.config, "key", return_value="k"), mock.patch.object(ai, "_post", return_value=reply({"claims": claims})):
            return D.save_version(it, c, body, {"source": "test"}, "test", source="outside")

    def page(self):
        with self.env():
            return self.client().get(f"/content/items/{self.iid}").get_data(as_text=True)

    def test_scope_lists_rule_4_and_link_types_as_needing_a_reviewer(self):
        text = " ".join(D.CHECK_SCOPE["needs_reviewer"])
        for s in ("Rule 4", "service, location or project pages", "words-to-avoid setting"):
            self.assertIn(s, text)
        self.assertTrue(D.CHECK_SCOPE["automated"])

    def test_gate_unchanged_a_place_name_alone_still_passes(self):
        v = self.save("Plan where the snow goes in Winnipeg before the next storm. " + "Keep paths and gates clear. " * 12, [])
        rep = json.loads(v["facts"])
        self.assertEqual((v["text_status"], rep["pass"], rep["blocking"]), ("pass", True, 0))
        self.assertEqual(self.db.q("SELECT stage FROM ct_items WHERE id=?", (self.iid,), one=True)["stage"], "facts")

    def test_pass_display(self):
        self.save("A short winter tip about paths. " + "Keep gates clear. " * 20, [])
        page = self.page()
        self.assertIn("Automated checks passed", page)
        self.assertIn(str(markupsafe.escape(D.CHECK_SCOPE_NOTE)), page)
        self.assertIn("Needs a reviewer", page)
        self.assertNotIn("nothing blocks approval", page)

    def test_fail_display_and_versions_table(self):
        self.save("A short winter tip about paths. " + "Keep gates clear. " * 20, [])
        v = self.save("Call (204) 555-0100 today. " + "Keep gates clear. " * 20, [{"text": "best in town", "kind": "client", "fact_ids": []}])
        self.assertEqual(v["text_status"], "fail")
        page = self.page()
        blocking = json.loads(v["facts"])["blocking"]
        self.assertIn(f"{blocking} problems block approval", page)
        self.assertNotIn("Automated checks passed</p>", page)           # the newest version failed
        self.assertIn("Blocked by automated checks", page)               # versions table, newest
        self.assertIn("Automated checks passed</td>", page)              # versions table, the earlier passing version
        self.assertIn("Needs a reviewer", page)                          # the scope list shows on a fail too

    def test_flash_after_draft_and_recheck(self):
        draft = {"text": "A short winter tip about paths. " + "Keep gates clear. " * 20, "button": "LEARN_MORE",
                 "link_url": "https://scope.example/deck-guide", "claims": []}
        with self.env(), mock.patch.object(ai.config, "key", return_value="k"), mock.patch.object(ai, "_post", return_value=reply(draft)):
            c = self.client()
            page = c.post(f"/content/items/{self.iid}/draft", data={"csrf": "t"}, follow_redirects=True).get_data(as_text=True)
            self.assertIn("Automated checks: passed (not a full rules review)", page)
            page = c.post(f"/content/items/{self.iid}/recheck", data={"csrf": "t"}, follow_redirects=True).get_data(as_text=True)
            self.assertIn("Checked again: automated checks passed (not a full rules review)", page)
        with self.env(), mock.patch.object(ai.config, "key", return_value="k"), \
                mock.patch.object(ai, "_post", return_value=reply({"claims": [{"text": "best in town", "kind": "client", "fact_ids": []}]})):
            page = self.client().post(f"/content/items/{self.iid}/recheck", data={"csrf": "t"}, follow_redirects=True).get_data(as_text=True)
            self.assertIn("problem(s) still block approval", page)

    def test_rules_page_shows_the_scope_and_the_rules_are_unchanged(self):
        with self.env():
            page = self.client().get("/content/rules").get_data(as_text=True)
        self.assertIn("What the app checks automatically", page)
        self.assertIn(str(markupsafe.escape(D.CHECK_SCOPE_NOTE)), page)
        self.assertEqual(D.rules()[1], "2fff5f97fdd0")


if __name__ == "__main__":
    unittest.main()
