"""Change 100: content module, phases 0 and 1 (board rules, roles, AI adapter with caps and logging, pages)."""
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

from webapp.content import ai, board  # noqa: E402

D = datetime.date
TODAY = D(2026, 12, 18)
SCOPE = [{"item": "blog", "qty": 2, "start_month": "2026-01", "end_month": None, "set_at": 1.0},
         {"item": "gbp_post", "qty": 4, "start_month": "2026-01", "end_month": None, "set_at": 1.0}]
CLIENT = {"id": 1, "name": "Test Homes", "go_live": "2026-01-10"}


def dl(i, item="blog", verified=True, month="2026-12", source="wordpress"):
    return {"id": i, "item": item, "month": month, "title": f"Post {i}", "url": f"https://t.example/{i}", "verified_at": 1.0 if verified else None,
            "status": "published", "source": source, "not_ours": 0, "merged_into": None, "published_at": 100.0 + i, "verified_how": "live check"}


class Board(unittest.TestCase):
    def test_due_dates_spread_through_the_month(self):
        self.assertEqual(board.spread_due("2026-12", 2), [D(2026, 12, 16), D(2026, 12, 31)])
        self.assertEqual(board.spread_due("2026-12", 4), [D(2026, 12, 8), D(2026, 12, 16), D(2026, 12, 24), D(2026, 12, 31)])

    def test_slots_owed_late_and_found_live(self):
        mv = board.client_month(CLIENT, SCOPE, [dl(1)], [], [], "2026-12", TODAY, "2026-11")
        b = mv["kinds"]["blog"]
        self.assertEqual((b["owed"], b["checked"], b["live"], len(b["remaining"]), b["late"]), (2, 1, 1, 1, 0))
        self.assertEqual(b["slots"][0]["source"], "outside")
        g = mv["kinds"]["gbp_post"]
        self.assertEqual((g["owed"], g["checked"], g["late"]), (4, 0, 2))  # due the 8th and 16th: late on the 18th
        self.assertEqual((mv["colour"], mv["behind"]), ("red", 2))

    def test_green_only_when_everything_owed_is_checked(self):
        ds = [dl(1), dl(2)] + [dl(10 + k, "gbp_post", source="gbp") for k in range(4)]
        self.assertEqual(board.client_month(CLIENT, SCOPE, ds, [], [], "2026-12", TODAY, "2026-11", gbp_connected=True)["colour"], "green")
        # a GBP post only "reported" (not verified) never counts
        ds[-1] = dl(13, "gbp_post", verified=False, source="clickup")
        self.assertEqual(board.client_month(CLIENT, SCOPE, ds, [], [], "2026-12", TODAY, "2026-11")["colour"], "amber")
        # with the profile connected only Google's own view counts
        ds = [dl(1), dl(2)] + [dl(10 + k, "gbp_post", source="clickup") for k in range(4)]
        self.assertNotEqual(board.client_month(CLIENT, SCOPE, ds, [], [], "2026-12", TODAY, "2026-11", gbp_connected=True)["colour"], "green")

    def test_amber_when_work_left_but_nothing_late(self):
        mv = board.client_month(CLIENT, SCOPE, [], [], [], "2026-12", D(2026, 12, 3), "2026-11")
        self.assertEqual(mv["colour"], "amber")

    def test_module_item_counts_only_once_checked(self):
        items = [{"id": 5, "kind": "blog", "month": "2026-12", "slot": 1, "stage": "approved", "title": "Deck permits", "keyword": "deck permit",
                  "live_url": None, "due": "2026-12-30", "deliverable_id": None}]
        b = board.kind_month(CLIENT, SCOPE, [], [], items, "blog", "2026-12", TODAY, "2026-11")
        self.assertEqual((b["approved"], b["checked"]), (1, 0))
        self.assertEqual(b["slots"][0]["due"], D(2026, 12, 30))

    def test_clickup_tasks_are_listed_not_matched_to_slots(self):
        tasks = [{"item": "blog", "due": datetime.datetime(2026, 12, 12, 12).timestamp(), "url": "u", "name": "Blog 1"},
                 {"item": "blog", "due": datetime.datetime(2027, 1, 12, 12).timestamp(), "url": "u", "name": "Next month"}]
        b = board.kind_month(CLIENT, SCOPE, [], tasks, [], "blog", "2026-12", TODAY, "2026-11")
        self.assertEqual([t["name"] for t in b["tasks"]], ["Blog 1"])
        self.assertEqual((b["slots"][0]["due"], b["slots"][0]["due_how"]), (D(2026, 12, 16), "target, spread through the month"))
        self.assertTrue(b["slots"][0]["late"])

    def test_scope_missing_and_pre_launch_are_never_green(self):
        mv = board.client_month(CLIENT, [], [], [], [], "2026-12", TODAY, "2026-11")
        self.assertEqual((mv["colour"], mv["kinds"]["blog"]["state"]), ("grey", "scope_missing"))
        mv = board.client_month({**CLIENT, "go_live": "2026-12-01"}, SCOPE, [], [], [], "2026-12", TODAY, "2026-11")
        self.assertEqual((mv["colour"], mv["kinds"]["blog"]["state"]), ("grey", "pre_launch"))

    def test_history_newest_first_with_reported_marked(self):
        h = board.history([dl(1, month="baseline"), dl(2, verified=False), dl(3, item="report")], [])
        self.assertEqual([r["title"] for r in h], ["Post 2", "Post 1"])
        self.assertFalse(h[0]["verified"])
        self.assertEqual(h[0]["state"], "reported")
        self.assertTrue(h[1]["baseline"])
        self.assertEqual(h[1]["state"], "live")
        base = dl(4, month="baseline", verified=False, source="sitemap")
        self.assertEqual(board.history([base], [])[0]["state"], "on_site")  # already on the site, never "reported"


class WithApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from webapp import app as appmod, db
        from webapp.content import core
        cls.app, cls.db = appmod.app, db
        appmod.app.config["TESTING"] = True
        db.init()
        core.ensure()
        for email in ("ctboss@homebuildermarketers.com", "ctam@homebuildermarketers.com", "ctdev@homebuildermarketers.com",
                      "ctclient@homebuildermarketers.com", "ctnobody@homebuildermarketers.com"):
            if not db.q("SELECT 1 FROM users WHERE email=?", (email,), one=True):
                db.x("INSERT INTO users (email, name, password_hash, is_admin, role, created_at) VALUES (?,?,?,?,?,?)",
                     (email, email.split("@")[0], "!", 1 if "boss" in email else 0, "admin" if "boss" in email else "sales", time.time()))
        cls.ids = {r["email"].split("@")[0]: r["id"] for r in db.q("SELECT id, email FROM users WHERE email LIKE 'ct%'")}
        cls.am = db.x("INSERT INTO cc_people (name, email, roles, active, created_at) VALUES ('Amy AM','ctam@homebuildermarketers.com','am',1,?)", (time.time(),))
        cls.cisco = db.x("INSERT INTO cc_people (name, roles, active, created_at) VALUES ('Cisco','dev',1,?)", (time.time(),))
        now = time.time()
        cls.mine = db.x("INSERT INTO cc_clients (name, domain, package, status, am_id, go_live, created_at) VALUES (?,?,?,?,?,?,?)",
                        ("Mine Builders", "mine.example", "Growth", "active", cls.am, "2026-01-05", now))
        cls.other = db.x("INSERT INTO cc_clients (name, domain, package, status, go_live, created_at) VALUES (?,?,?,?,?,?)",
                         ("Other Remodeling", "other.example", "Organic Max", "active", "2026-01-05", now))
        for cid in (cls.mine, cls.other):
            for item, qty in (("blog", 2), ("gbp_post", 4)):
                db.x("INSERT INTO cc_scope (client_id, item, qty, start_month, set_by, set_at) VALUES (?,?,?,?,?,?)", (cid, item, qty, "2026-01", "t", now))
        db.x("""INSERT INTO cc_deliverables (client_id, item, month, title, status, url, published_at, verified_at, verified_how, source, ext_id, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", (cls.mine, "blog", datetime.date.today().strftime("%Y-%m"), "Kitchen remodel costs", "published",
                                                      "https://mine.example/kitchen", now, now, "live check", "wordpress", "k1", now))
        db.x("INSERT INTO ct_members (user_id, role, person_id, added_by, added_at) VALUES (?,?,?,?,?)", (cls.ids["ctam"], "am", cls.am, "t", now))
        db.x("INSERT INTO ct_members (user_id, role, added_by, added_at) VALUES (?,?,?,?)", (cls.ids["ctdev"], "developer", "t", now))
        db.x("INSERT INTO ct_members (user_id, role, client_id, added_by, added_at) VALUES (?,?,?,?,?)", (cls.ids["ctclient"], "client", cls.mine, "t", now))

    def client(self, who=None):
        c = self.app.test_client()
        if who:
            with c.session_transaction() as s:
                s["uid"], s["csrf"] = self.ids[who], "t"
        return c

    def env(self, on=True):
        return mock.patch.dict(os.environ, {"HBM_CONTENT": "1" if on else "", "HBM_COMMAND_CENTER": "1",
                                            "COMMAND_CENTER_EMAILS": "ctboss@homebuildermarketers.com"})


class Access(WithApp):
    def test_off_means_not_found_for_everyone(self):
        with self.env(on=False):
            self.assertEqual(self.client("ctboss").get("/content").status_code, 404)
            self.assertNotIn(b'aria-label="Content delivery"', self.client("ctboss").get("/").data)

    def test_roles(self):
        with self.env():
            boss = self.client("ctboss")
            page = boss.get("/content").get_data(as_text=True)
            self.assertIn("Mine Builders", page)
            self.assertIn("Other Remodeling", page)
            self.assertIn(b'aria-label="Content delivery"', boss.get("/").data)
            am = self.client("ctam")
            page = am.get("/content").get_data(as_text=True)
            self.assertIn("Mine Builders", page)
            self.assertNotIn("Other Remodeling", page)  # an AM sees only their own clients
            self.assertEqual(am.get(f"/content/clients/{self.other}").status_code, 404)
            self.assertEqual(am.get(f"/content/clients/{self.mine}").status_code, 200)
            self.assertEqual(am.get("/content/settings").status_code, 404)
            self.assertEqual(am.get("/content/team").status_code, 404)
            self.assertIn("/content/ready", self.client("ctdev").get("/content").headers["Location"])
            self.assertEqual(self.client("ctdev").get(f"/content/clients/{self.mine}").status_code, 404)
            cl = self.client("ctclient")
            self.assertIn("/content/portal", cl.get("/content").headers["Location"])
            self.assertEqual(cl.get(f"/content/clients/{self.mine}").status_code, 404)  # the internal page is never shown to clients
            self.assertEqual(cl.get("/content/settings").status_code, 404)
            self.assertEqual(self.client("ctnobody").get("/content").status_code, 404)
            self.assertEqual(self.client().get("/content").status_code, 404)

    def test_client_page_shows_scope_progress_and_history(self):
        with self.env():
            page = self.client("ctboss").get(f"/content/clients/{self.mine}").get_data(as_text=True)
            self.assertIn("1</b> of 2 posted and checked", page)
            self.assertIn("Kitchen remodel costs", page)
            self.assertIn("Found live by Keystone", page)
            self.assertIn("Posted by Cisco", page)  # the default poster

    def test_client_settings_are_admin_only_and_logged(self):
        with self.env():
            self.client("ctam").post(f"/content/clients/{self.mine}/settings", data={"csrf": "t", "pilot": "1"})
            self.assertFalse(self.db.q("SELECT 1 FROM ct_client_settings WHERE client_id=?", (self.mine,), one=True))
            self.client("ctboss").post(f"/content/clients/{self.mine}/settings", data={"csrf": "t", "pilot": "1", "client_reviews": ""})
            r = self.db.q("SELECT * FROM ct_client_settings WHERE client_id=?", (self.mine,), one=True)
            self.assertEqual((r["pilot"], r["client_reviews"]), (1, 0))
            self.assertTrue(self.db.q("SELECT 1 FROM ct_events WHERE client_id=? AND action='client_settings'", (self.mine,), one=True))

    def test_team_page_grants_one_role(self):
        with self.env():
            self.client("ctboss").post("/content/team", data={"csrf": "t", "action": "add", "email": "ctnobody@homebuildermarketers.com",
                                                             "role": "client", "client_id": str(self.other)})
            rows = self.db.q("SELECT role, client_id FROM ct_members WHERE user_id=?", (self.ids["ctnobody"],))
            self.assertEqual([(r["role"], r["client_id"]) for r in rows], [("client", self.other)])
            self.db.x("DELETE FROM ct_members WHERE user_id=?", (self.ids["ctnobody"],))

    def test_rules_page_and_approval(self):
        with self.env():
            self.assertIn("Never invent warranties", self.client("ctam").get("/content/rules").get_data(as_text=True))
            from webapp.content import drafting
            from webapp.content.core import save_settings, settings
            save_settings("rules", {"status": "draft", "sha": None})
            shown = drafting.rules()[1]  # the version the page shows (approval now has to name it)
            self.client("ctam").post("/content/rules", data={"csrf": "t", "action": "approve", "version": shown})
            self.assertNotEqual(settings()["rules"]["status"], "approved")
            self.client("ctboss").post("/content/rules", data={"csrf": "t", "action": "approve", "version": shown})
            self.assertEqual(settings()["rules"]["approved_by"], "ctboss@homebuildermarketers.com")


class AI(WithApp):
    def resp(self, body):
        return mock.patch.object(ai, "_post", return_value=body)

    def test_text_call_is_logged_with_cost(self):
        with self.env(), mock.patch.object(ai.config, "key", return_value="sk-test"), \
                self.resp({"model": "gpt-x", "output": [{"type": "message", "content": [{"type": "output_text", "text": "ready"}]}],
                           "usage": {"input_tokens": 1000, "output_tokens": 1000}}):
            r = ai.run("draft", "hi", client_id=self.other, by="t@x")
        self.assertEqual(r["text"], "ready")
        self.assertAlmostEqual(r["cost"], (1000 * 2.5 + 1000 * 10) / 1e6)
        row = self.db.q("SELECT * FROM ct_ai_calls WHERE client_id=? ORDER BY id DESC", (self.other,), one=True)
        self.assertEqual((row["provider"], row["job"], row["ok"]), ("openai", "draft", 1))

    def test_cap_blocks_before_calling(self):
        self.db.x("INSERT INTO ct_ai_calls (client_id, job, kind, provider, cost, ok, at) VALUES (?,?,?,?,?,?,?)",
                  (self.mine, "draft", "text", "openai", 25.0, 1, time.time()))
        with self.env(), mock.patch.object(ai.config, "key", return_value="sk-test"), mock.patch.object(ai, "_post") as post:
            with self.assertRaises(ai.CapReached):
                ai.run("draft", "a deck post", client_id=self.mine)
            post.assert_not_called()

    def test_research_counts_toward_the_text_cap_and_uses_perplexity(self):
        with self.env(), mock.patch.object(ai.config, "key", return_value="pplx"), \
                self.resp({"output": [{"type": "message", "content": [{"type": "output_text", "text": "x"}]}],
                           "usage": {"cost": {"total_cost": 0.012}}}) as post:
            r = ai.run("research", "what do people ask about decks", client_id=self.other)
        self.assertEqual(r["provider"], "perplexity")
        self.assertIn("perplexity.ai", post.call_args[0][0])
        self.assertAlmostEqual(r["cost"], 0.012)
        self.assertGreaterEqual(ai.spend(self.other, "text"), 0.012)

    def test_missing_key_and_failures(self):
        with self.env(), mock.patch.object(ai.config, "key", return_value=None):
            with self.assertRaises(ai.NotConfigured):
                ai.run("draft", "x", provider="anthropic")
        with self.env(), mock.patch.object(ai.config, "key", return_value="k"), mock.patch.object(ai, "_post", side_effect=ai.ProviderError("HTTP 500: boom")):
            with self.assertRaises(ai.ProviderError):
                ai.run("edit", "x", client_id=self.other)
        row = self.db.q("SELECT ok, error FROM ct_ai_calls ORDER BY id DESC", one=True)
        self.assertEqual(row["ok"], 0)
        self.assertIn("boom", row["error"])

    def test_no_gemini_and_no_clickup_writes(self):
        self.assertNotIn("gemini", ai.PROVIDERS)
        src = "".join(open(os.path.join(ROOT, "webapp", "content", f), encoding="utf-8").read() for f in os.listdir(os.path.join(ROOT, "webapp", "content")) if f.endswith(".py"))
        self.assertNotIn("generativelanguage", src)
        self.assertNotIn("api.clickup.com", src)  # phases 0-1 never call ClickUp (writes come in phase 3, sandbox list only)
        self.assertNotIn("sources import clickup", src)


class Staging(unittest.TestCase):
    def test_env_file_never_overrides_the_environment(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("content_serve", os.path.join(ROOT, "content_serve.py"))
        cs = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cs)
        p = os.path.join(tempfile.mkdtemp(), ".env")
        open(p, "w").write("CT_TEST_A=from_file\nCT_TEST_B='quoted'\n# CT_TEST_C=no\n")
        with mock.patch.dict(os.environ, {"CT_TEST_A": "from_shell"}):
            names = cs.load_env(p)
            self.assertEqual((os.environ["CT_TEST_A"], os.environ["CT_TEST_B"]), ("from_shell", "quoted"))
            self.assertEqual(names, ["CT_TEST_B"])
            os.environ.pop("CT_TEST_B")


if __name__ == "__main__":
    unittest.main()
