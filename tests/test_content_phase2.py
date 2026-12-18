"""Change 100, phase 2: colours with leeway, facts verification rules, keyword clash, UTM links, the facts check,
drafting gates (approved rules, pilot, images off) and the outside-the-app API."""
import os as _os, tempfile as _tf
_os.environ.setdefault("HBM_KV_DIR", _tf.mkdtemp(prefix="hbm-kv-test-"))
import datetime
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

from webapp.content import ai, board, drafting as D, facts as F, topics as T  # noqa: E402

D8 = datetime.date
CLIENT = {"id": 1, "name": "Test Homes", "go_live": "2026-01-10"}
SCOPE = [{"item": "blog", "qty": 4, "start_month": "2026-01", "end_month": None, "set_at": 1.0},
         {"item": "gbp_post", "qty": 0, "start_month": "2026-01", "end_month": None, "set_at": 1.0}]


class Colours(unittest.TestCase):
    def mv(self, today):
        return board.client_month(CLIENT, SCOPE, [], [], [], "2026-12", today, "2026-11")

    def test_one_item_behind_is_amber_until_a_week_late(self):
        # 4 blogs: targets Dec 8, 16, 24, 31
        self.assertEqual(self.mv(D8(2026, 12, 3))["colour"], "amber")
        m = self.mv(D8(2026, 12, 10))
        self.assertEqual((m["colour"], m["behind"]), ("amber", 1))
        self.assertEqual(self.mv(D8(2026, 12, 15))["colour"], "red")   # one item 7 days late
        m = self.mv(D8(2026, 12, 17))
        self.assertEqual((m["colour"], m["behind"]), ("red", 2))
        self.assertIn("2 items behind", m["reason"])

    def test_month_over_short_is_red(self):
        self.assertEqual(board.client_month(CLIENT, SCOPE, [], [], [], "2026-11", D8(2026, 12, 1), "2026-11")["colour"], "red")


class ImportOrder(unittest.TestCase):
    def test_each_entry_point_imports_on_its_own(self):
        import subprocess
        d = tempfile.mkdtemp()
        env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "POSTGRES_URL")}
        env.update(HBM_DATA_DIR=d, HBM_KV_DIR=os.path.join(d, "kv"))
        for mod in ("webapp.app", "webapp.content.views", "webapp.content.views2", "webapp.content.drafting", "webapp.content.topics"):
            r = subprocess.run([sys.executable, "-c", f"import {mod}; import webapp.app as a; "
                                "assert 'ct_item' in a.app.view_functions and 'ct_rules' in a.app.view_functions"],
                               cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, f"import {mod} first: {r.stderr[-400:]}")


class Postgres(unittest.TestCase):
    def test_inserts_into_content_tables_return_their_id(self):
        from webapp import db
        for t in ("ct_items", "ct_topics", "ct_facts", "ct_versions", "ct_events", "ct_ai_calls", "ct_members"):
            self.assertTrue(db._has_serial(f"INSERT INTO {t} (a) VALUES (?)"), t)
        self.assertFalse(db._has_serial("INSERT INTO ct_client_settings (client_id) VALUES (?)"))


class Clash(unittest.TestCase):
    def test_block_flag_none(self):
        pages = [{"title": "How Much Does Landscaping Cost in Winnipeg? 2026 Pricing Guide", "url": "https://x.example/blog/landscaping-cost-winnipeg"},
                 {"title": None, "url": "https://x.example/snow-removal"}]
        self.assertEqual(T.clash("landscaping cost winnipeg", pages)[0], "block")
        self.assertEqual(T.clash("snow removal winnipeg", pages)[0], "flag")  # close to the service page
        self.assertEqual(T.clash("retaining wall permit winnipeg", pages)[0], "none")


class Facts(unittest.TestCase):
    def test_who_may_verify(self):
        with_am, no_am = {"am_id": 7}, {"am_id": None}
        self.assertFalse(F.can_verify("warranty", with_am, "admin", 1))   # business fact: the AM's call
        self.assertTrue(F.can_verify("warranty", with_am, "am", 7))
        self.assertFalse(F.can_verify("warranty", with_am, "am", 8))      # another AM
        self.assertTrue(F.can_verify("warranty", no_am, "admin", 1))      # no AM named: the admin
        self.assertTrue(F.can_verify("process", with_am, "admin", 1))
        self.assertTrue(F.can_verify("process", with_am, "am", 7))
        self.assertFalse(F.can_verify("process", with_am, "developer", 7))
        self.assertEqual(F.AM_ONLY, {"area", "business", "credential", "warranty", "pricing"})


class Links(unittest.TestCase):
    def test_gbp_utm_scheme(self):
        u = D.utm_link("https://nordicbuilders.co/whole-home-renovations/", "2026-12", "Whole-home renovation timeline")
        self.assertEqual(u, "https://nordicbuilders.co/whole-home-renovations/?utm_source=google&utm_medium=organic&utm_campaign=gbp"
                            "&utm_content=post-2026-12-whole-home-renovation-timeline")

    def test_gbp_rule_issues(self):
        item = {"kind": "gbp_post", "month": "2026-12", "keyword": "x"}
        urls = ["https://t.example/decks/"]
        body = D.normalise(item, {"text": "Call us at (204) 555-0100 or email a@b.co today. " + "word " * 80, "link_url": "https://t.example/decks/"})
        types = {i["type"] for i in D.rule_issues(item, body, urls)}
        self.assertIn("contact_details", types)
        self.assertNotIn("utm", types)
        body = D.normalise(item, {"text": "Nestled in town, decks that last. " + "word " * 80, "link_url": "https://elsewhere.example/"})
        types = {i["type"] for i in D.rule_issues(item, body, urls)}
        self.assertEqual(types >= {"banned_phrase", "link"}, True)

    def test_model_added_tags_are_replaced_by_ours(self):
        item = {"kind": "gbp_post", "month": "2026-12", "keyword": "snow storage"}
        body = D.normalise(item, {"text": "word " * 90, "link_url": "https://t.example/blog/snow/?utm_source=x&utm_content=mine&ref=1"})
        self.assertEqual(body["link_url"], "https://t.example/blog/snow/?ref=1")
        self.assertIn("utm_content=post-2026-12-snow-storage", body["link_with_utm"])
        self.assertNotIn("utm_source=x", body["link_with_utm"])
        self.assertEqual([i for i in D.rule_issues(item, body, ["https://t.example/blog/snow/?ref=1"]) if i["type"] == "link"], [])

    def test_client_words_to_avoid_block(self):
        item = {"kind": "gbp_post", "month": "2026-12", "keyword": "x"}
        urls = ["https://t.example/decks/"]
        avoid = ["landscaper", "affordable", "budget friendly", "cheap"]
        for text, hit in (("Winnipeg landscapers often say", "landscapers"), ("a Budget-Friendly patio", "Budget-Friendly"),
                          ("not cheap", "cheap"), ("Our landscaping design-build work", None), ("cheapest", None)):
            body = D.normalise(item, {"text": text + " " + "word " * 80, "link_url": urls[0]})
            found = [i["text"] for i in D.rule_issues(item, body, urls, avoid) if i["type"] == "client_avoid"]
            self.assertEqual(found, [hit] if hit else [], text)

    def test_blog_rule_issues(self):
        item = {"kind": "blog", "month": "2026-12"}
        urls = ["https://t.example/", "https://t.example/decks/", "https://t.example/fences/"]
        good = {"title": "T", "meta_description": "M", "h1": "H", "body_markdown": "## Q\nAnswer.", "schema": "BlogPosting",
                "internal_links": [{"anchor": "decks", "url": "https://t.example/decks/"}, {"anchor": "fences", "url": "https://t.example/fences"}],
                "incoming_link": {"from_url": "https://t.example/decks/", "sentence": "See our guide.", "anchor": "guide"}}
        self.assertEqual([i for i in D.rule_issues(item, good, urls) if i["severity"] == "block"], [])
        bad = dict(good, schema="BlogPosting + FAQPage", incoming_link={"from_url": "https://made-up.example/"})
        types = {i["type"] for i in D.rule_issues(item, bad, urls) if i["severity"] == "block"}
        self.assertEqual(types, {"schema", "incoming_link"})


class WithApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from webapp import app as appmod, db
        from webapp.content import core
        cls.app, cls.db = appmod.app, db
        appmod.app.config["TESTING"] = True
        db.init()
        core.ensure()
        for email in ("p2boss@homebuildermarketers.com", "p2am@homebuildermarketers.com"):
            if not db.q("SELECT 1 FROM users WHERE email=?", (email,), one=True):
                db.x("INSERT INTO users (email, name, password_hash, is_admin, role, created_at) VALUES (?,?,?,?,?,?)",
                     (email, email.split("@")[0], "!", 1 if "boss" in email else 0, "admin" if "boss" in email else "sales", time.time()))
        cls.ids = {r["email"].split("@")[0]: r["id"] for r in db.q("SELECT id, email FROM users WHERE email LIKE 'p2%'")}
        now = time.time()
        have = db.q("SELECT id FROM cc_people WHERE email='p2am@homebuildermarketers.com' ORDER BY id", one=True)  # other test files reuse this set-up
        cls.am = have["id"] if have else db.x("INSERT INTO cc_people (name, email, roles, active, created_at) VALUES ('P2 AM','p2am@homebuildermarketers.com','am',1,?)", (now,))
        cls.cid = db.x("INSERT INTO cc_clients (name, domain, package, status, am_id, go_live, created_at) VALUES (?,?,?,?,?,?,?)",
                       ("Fact Builders", "fact.example", "Growth", "active", cls.am, "2026-01-05", now))
        db.x("INSERT INTO cc_scope (client_id, item, qty, start_month, set_by, set_at) VALUES (?,?,?,?,?,?)", (cls.cid, "blog", 2, "2026-01", "t", now))
        db.x("INSERT INTO cc_deliverables (client_id, item, month, title, status, url, source, ext_id, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
             (cls.cid, "blog", "baseline", "Deck Cost Guide", "published", "https://fact.example/deck-cost-guide", "sitemap", "b1", now))
        db.x("INSERT INTO ct_members (user_id, role, person_id, added_by, added_at) VALUES (?,?,?,?,?)", (cls.ids["p2am"], "am", cls.am, "t", now))
        cls.warranty = F.add(cls.cid, "warranty", "Warranty", "5-year workmanship warranty", "test")
        cls.process = F.add(cls.cid, "process", "Process", "3D design model before building", "test")
        from webapp.content.core import save_settings
        save_settings("rules", {"status": "draft", "sha": None})

    def client(self, who):
        c = self.app.test_client()
        with c.session_transaction() as s:
            s["uid"], s["csrf"] = self.ids[who], "t"
        return c

    def env(self):
        return mock.patch.dict(os.environ, {"HBM_CONTENT": "1", "HBM_COMMAND_CENTER": "1", "COMMAND_CENTER_EMAILS": "p2boss@homebuildermarketers.com"})


class Flow(WithApp):
    def test_admin_cannot_verify_an_am_fact_but_the_am_can(self):
        with self.env():
            self.client("p2boss").post(f"/content/facts/{self.warranty}", data={"csrf": "t", "action": "verify"})
            self.assertEqual(self.db.q("SELECT status FROM ct_facts WHERE id=?", (self.warranty,), one=True)["status"], "unverified")
            self.client("p2boss").post(f"/content/facts/{self.process}", data={"csrf": "t", "action": "verify"})
            self.assertEqual(self.db.q("SELECT status FROM ct_facts WHERE id=?", (self.process,), one=True)["status"], "verified")
            self.client("p2am").post(f"/content/facts/{self.warranty}", data={"csrf": "t", "action": "verify"})
            r = self.db.q("SELECT status, verified_by FROM ct_facts WHERE id=?", (self.warranty,), one=True)
            self.assertEqual((r["status"], r["verified_by"]), ("verified", "p2am@homebuildermarketers.com"))
            self.assertTrue(self.db.q("SELECT 1 FROM ct_events WHERE action='fact_verified' AND actor='p2am@homebuildermarketers.com'", one=True))

    def test_images_are_off(self):
        with self.env(), mock.patch.object(ai.config, "key", return_value="k"), mock.patch.object(ai, "_post") as post:
            with self.assertRaises(ai.NotConfigured):
                ai.run("image", "a deck", client_id=self.cid)
            post.assert_not_called()

    def test_picking_a_blocked_topic_needs_a_logged_reason_then_drafting_needs_approved_rules(self):
        from webapp.content.core import save_settings
        save_settings("rules", {"status": "draft", "sha": None})
        tid = self.db.x("""INSERT INTO ct_topics (client_id, kind, title, keyword, reasons, sources, clash, clash_with, status, created_at)
                           VALUES (?,?,?,?,?,?,?,?, 'suggested', ?)""",
                        (self.cid, "blog", "Deck costs", "deck cost guide", "[]", '["services"]', "block", "[]", time.time()))
        self.db.upsert("ct_client_settings", {"client_id": self.cid, "client_reviews": 1, "pilot": 1, "updated_at": time.time()}, ["client_id"])
        with self.env():
            boss = self.client("p2boss")
            boss.post(f"/content/topics/{tid}", data={"csrf": "t", "action": "pick"})
            self.assertFalse(self.db.q("SELECT 1 FROM ct_items WHERE topic_id=?", (tid,), one=True))
            boss.post(f"/content/topics/{tid}", data={"csrf": "t", "action": "pick", "override_reason": "Updating the old guide for 2027 prices"})
            it = self.db.q("SELECT * FROM ct_items WHERE topic_id=?", (tid,), one=True)
            self.assertEqual((it["stage"], it["keyword"]), ("idea", "deck cost guide"))
            ev = self.db.q("SELECT detail FROM ct_events WHERE action='topic_picked' AND item_id=?", (it["id"],), one=True)
            self.assertIn("2027 prices", ev["detail"])
            with mock.patch.object(D, "draft") as dr:
                boss.post(f"/content/items/{it['id']}/draft", data={"csrf": "t"})
                dr.assert_not_called()  # rules not approved yet
            self.assertEqual(self.client("p2boss").get(f"/content/items/{it['id']}").status_code, 200)

    def test_check_verdicts_and_outside_api(self):
        from webapp import mcp
        from webapp.content.core import save_settings
        text, sha = D.rules()
        save_settings("rules", {"status": "approved", "sha": sha, "approved_by": "p2boss@homebuildermarketers.com"})
        self.db.upsert("ct_client_settings", {"client_id": self.cid, "client_reviews": 1, "pilot": 1, "updated_at": time.time()}, ["client_id"])
        iid = self.db.x("""INSERT INTO ct_items (client_id, kind, month, slot, stage, title, keyword, created_at)
                           VALUES (?,?,?,?, 'idea', ?,?,?)""", (self.cid, "gbp_post", "2026-12", 1, "Design first", "3d deck design", time.time()))
        unverified = F.add(self.cid, "credential", "Licence", "Licensed in Manitoba", "test")
        _, tok, _ = mcp.create_token(self.ids["p2am"], "pat", "test")
        claims = {"claims": [{"text": "3D design model", "kind": "client", "fact_ids": [f"F{self.process}"]},
                             {"text": "licensed", "kind": "client", "fact_ids": [f"F{unverified}"]},
                             {"text": "best in town", "kind": "client", "fact_ids": []}]}
        body = {"text": "We build a 3D design model before any work starts, and we are licensed. " + "word " * 70,
                "button": "LEARN_MORE", "link_url": "https://fact.example/deck-cost-guide"}
        with self.env(), mock.patch.object(ai.config, "key", return_value="k"), \
                mock.patch.object(ai, "_post", return_value={"output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(claims)}]}],
                                                              "usage": {"input_tokens": 10, "output_tokens": 10}}):
            c = self.app.test_client()
            self.assertEqual(c.get("/content/api/owed").status_code, 404)  # no token
            owed = c.get("/content/api/owed", headers={"Authorization": f"Bearer {tok}"}).get_json()
            mine = [x for x in owed["items"] if x["item"]["id"] == iid]
            self.assertEqual(len(mine), 1)
            self.assertTrue(any(f["status"] == "unverified" for f in mine[0]["facts"]))
            r = c.post(f"/content/api/items/{iid}/draft", json={"draft": body, "model": "claude-code"}, headers={"Authorization": f"Bearer {tok}"})
            j = r.get_json()
        self.assertEqual(r.status_code, 200, j)
        verdicts = {cl["text"]: cl["verdict"] for cl in j["facts_check"]["claims"]}
        self.assertEqual(verdicts, {"3D design model": "supported", "licensed": "needs_verification", "best in town": "unsupported"})
        self.assertFalse(j["facts_check"]["pass"])
        v = self.db.q("SELECT * FROM ct_versions WHERE item_id=?", (iid,), one=True)
        self.assertEqual((v["source"], v["text_status"]), ("outside", "fail"))
        self.assertIn("utm_content=post-2026-12-3d-deck-design", json.loads(v["body"])["link_with_utm"])
        self.assertEqual(self.db.q("SELECT stage FROM ct_items WHERE id=?", (iid,), one=True)["stage"], "facts")


if __name__ == "__main__":
    unittest.main()


class QuestionnaireFacts(WithApp):
    """Change 111: confirmed questionnaire answers come into the facts sheet, unverified, once each."""

    def test_confirmed_answers_become_unverified_facts_once(self):
        db, now = self.db, time.time()
        fid = db.x("INSERT INTO qn_forms (client_id, status, created_at) VALUES (?, 'answered', ?)", (self.cid, now))
        q1 = db.x("INSERT INTO qn_questions (form_id, section, pos, text) VALUES (?,?,?,?)", (fid, "team", 1, "What warranty do you give on decks?"))
        q2 = db.x("INSERT INTO qn_questions (form_id, section, pos, text) VALUES (?,?,?,?)", (fid, "local", 2, "Which permit step takes longest?"))
        q3 = db.x("INSERT INTO qn_questions (form_id, section, pos, text) VALUES (?,?,?,?)", (fid, "faq", 3, "Not confirmed yet"))
        for q, v, checked in ((q1, "Ten years on workmanship", 1), (q2, "Structural review, about 3 weeks", 1), (q3, "Draft answer", 0)):
            db.x("INSERT INTO qn_answers (question_id, form_id, value, saved_at, checked_by, checked_at) VALUES (?,?,?,?,?,?)",
                 (q, fid, v, now, "p2boss@homebuildermarketers.com" if checked else None, now if checked else None))
        with self.env():
            boss = self.client("p2boss")
            self.assertIn("2 confirmed questionnaire answers", boss.get(f"/content/clients/{self.cid}").get_data(as_text=True))
            boss.post(f"/content/clients/{self.cid}/facts/questionnaire", data={"csrf": "t"})
            boss.post(f"/content/clients/{self.cid}/facts/questionnaire", data={"csrf": "t"})  # again: no duplicates
            rows = {r["source_ref"]: dict(r) for r in db.q("SELECT * FROM ct_facts WHERE client_id=? AND source_ref LIKE 'qn:%'", (self.cid,))}
            self.assertEqual(set(rows), {f"qn:{q1}", f"qn:{q2}"})
            self.assertEqual((rows[f"qn:{q1}"]["category"], rows[f"qn:{q1}"]["status"]), ("warranty", "unverified"))
            self.assertEqual(rows[f"qn:{q2}"]["category"], "local")
            self.assertNotIn("confirmed questionnaire answer", boss.get(f"/content/clients/{self.cid}").get_data(as_text=True))
            db.x("UPDATE qn_answers SET value=? WHERE question_id=?", ("Twelve years on workmanship", q1))  # changed, then reconfirmed
            boss.post(f"/content/clients/{self.cid}/facts/questionnaire", data={"csrf": "t"})
            self.assertEqual(db.q("SELECT value FROM ct_facts WHERE source_ref=?", (f"qn:{q1}",), one=True)["value"], "Twelve years on workmanship")
            self.assertEqual(db.q("SELECT COUNT(*) AS n FROM ct_facts WHERE source_ref LIKE 'qn:%'", one=True)["n"], 2)
