"""Change 101: SEO tasks (an SEO-only ClickUp inside Delivery). ClickUp is mocked: nothing here reaches ClickUp."""
import os as _os, tempfile as _tf
_os.environ.setdefault("HBM_KV_DIR", _tf.mkdtemp(prefix="hbm-kv-test-"))
import hashlib
import hmac
import io
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("HBM_DATA_DIR", tempfile.mkdtemp(prefix="hbm-test-"))

from webapp.cc import seo  # noqa: E402
from webapp.cc.sources import clickup, clickup_write  # noqa: E402

OWNER, VIEWER = "seoboss@homebuildermarketers.com", "seoview@homebuildermarketers.com"


class Resp:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.body).encode()


class Recorder:
    """Stands in for urlopen: records every request and answers from `answers` (method, path prefix) -> body."""
    def __init__(self, answers=None):
        self.sent, self.answers = [], answers or {}

    def __call__(self, req, timeout):
        path = req.full_url.split("/api/v2", 1)[1].split("?")[0]
        body = json.loads(req.data.decode()) if req.data else None
        self.sent.append((req.get_method(), path, body))
        for (m, p), ans in self.answers.items():
            if m == req.get_method() and path.startswith(p):
                return Resp(ans(path, body) if callable(ans) else ans)
        return Resp({})


class Rules(unittest.TestCase):
    def test_list_names(self):
        yes = ["Crockett SEO New", "SEO", "Written Content", "SEO & Local", "GBP Posts", "Blog Writing", "Technical fixes", "Link building",
               "AEO", "SEO website fixes"]
        no = ["Website", "Ads", "GHL", "Creative", "Social Media", "Meta Ads", "Email", "Web Dev"]
        unknown = ["Onboarding & Execution", "Custom Home Calc", "Misc"]
        for n in yes:
            self.assertTrue(seo.list_auto(n), n)
        for n in no:
            self.assertFalse(seo.list_auto(n), n)
        for n in unknown:
            self.assertIsNone(seo.list_auto(n), n)
        self.assertTrue(seo.list_is_seo({"name": "Website", "seo": 1}))
        self.assertFalse(seo.list_is_seo({"name": "SEO", "seo": 0}))

    def test_task_rules(self):
        lists = {"L1": True, "L2": False}
        self.assertTrue(seo.task_is_seo({"task_id": "a", "list_id": "L1", "tags": "[]"}, lists, {}))
        self.assertFalse(seo.task_is_seo({"task_id": "b", "list_id": "L2", "tags": "[]"}, lists, {}))
        self.assertTrue(seo.task_is_seo({"task_id": "c", "list_id": "L2", "tags": '["SEO"]'}, lists, {}))  # tag always counts
        self.assertFalse(seo.task_is_seo({"task_id": "d", "list_id": "L1", "tags": "[]"}, lists, {"d": 0}))  # override wins

    def test_dates_are_noon_utc(self):
        self.assertEqual(seo.date_ms("2026-12-18"), 1797595200000)
        self.assertIsNone(seo.date_ms(""))


class TaskTypes(unittest.TestCase):
    def test_real_task_names(self):
        cases = {
            "Writing & SEO Optimization": "content", "Blog #3 – Anderson Construction": "content", "New project pages (case studies) (2)": "content",
            "Upload & Technical Setup": "technical", "Onpage Optimization (Rankmath setup. Schema, Final Checking etc)": "technical",
            "Technical Website Audit (SE Ranking & GSC)": "technical",
            "GMB Post 4": "local", "Review replies + requests (ongoing)": "local", "NAP Automations & Local Citations": "local",
            "Link Building": "links", "Backlink Analysis": "links",
            "Planning & Strategy": "strategy", "Keyword research": "strategy", "Competitive Analysis": "strategy",
            "Monthly report (last month) (11)": "tracking", "Conversions Tracking (Calls and Forms) (One-time)": "tracking",
            "Install GA4": "tracking", "Set up lead tracking": "tracking",
            "Claim and set up ChatGPT business profile": "aeo", "Confirm Full Access": "access",
            "QA & Approval": "review", "Content Review (SEO Team)": "review", "Final Review": "review",
            "Monthly SEO deliverables – Anderson Construction": "general",
        }
        for name, want in cases.items():
            self.assertEqual(seo.task_type(name), want, name)

    def test_parent_list_and_tag_fallbacks(self):
        self.assertEqual(seo.task_type("Task 2", parent_name="Blog #4"), "content")
        self.assertEqual(seo.task_type("Task 2", list_name="Crockett Written Content"), "content")
        self.assertEqual(seo.task_type("Task 2", list_name="Anderson SEO New"), "general")
        self.assertEqual(seo.task_type("Blog #4", tags=["technical"]), "technical")  # a ClickUp tag wins
        self.assertEqual(seo.task_type("Something new"), "general")


class WriteClient(unittest.TestCase):
    def test_only_the_listed_writes_are_possible(self):
        self.assertTrue(clickup_write.allowed("PUT", "/task/86abc"))
        self.assertTrue(clickup_write.allowed("POST", "/task/86abc/comment"))
        self.assertTrue(clickup_write.allowed("POST", "/list/901/task"))
        for m, p in (("DELETE", "/task/86abc"), ("PUT", "/list/901"), ("POST", "/folder/1/list"), ("PUT", "/task/86abc/field/x"),
                     ("POST", "/space/1/tag"), ("GET", "/task/86abc")):
            self.assertFalse(clickup_write.allowed(m, p), (m, p))
        with mock.patch.object(clickup, "token", return_value="pk"), mock.patch.object(clickup, "_open") as op:
            with self.assertRaises(clickup_write.NotAllowed):
                clickup_write.send("DELETE", "/task/86abc")
            op.assert_not_called()

    def test_read_connector_still_only_reads(self):
        rec = Recorder({("GET", "/team"): {"teams": [{"id": "1", "members": [{"user": {"id": 5, "username": "Lav"}}]}]},
                        ("GET", "/list/"): {"statuses": [{"status": "to do", "type": "open", "orderindex": 0}]},
                        ("GET", "/task/"): {"id": "86abc", "comments": []}})
        with mock.patch.object(clickup, "token", return_value="pk"), mock.patch.object(clickup, "_open", rec), mock.patch.object(clickup, "MIN_GAP", 0):
            clickup.members(); clickup.list_statuses("901"); clickup.task("86abc"); clickup.comments("86abc")
        self.assertEqual({m for m, _, _ in rec.sent}, {"GET"})

    def test_a_dropped_connection_is_not_resent(self):
        calls = []

        def boom(req, timeout):
            calls.append(1)
            raise urllib.error.URLError("reset")
        with mock.patch.object(clickup, "token", return_value="pk"), mock.patch.object(clickup, "_open", boom), mock.patch.object(clickup, "MIN_GAP", 0):
            with self.assertRaises(clickup.ClickUpError):
                clickup_write.send("POST", "/task/86abc/comment", {"comment_text": "x"})
        self.assertEqual(len(calls), 1)


_FIXTURE = {}


class WithApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from webapp import app as appmod, db
        cls.app, cls.db = appmod.app, db
        appmod.app.config["TESTING"] = True
        if _FIXTURE:  # shared by every test class in this file
            cls.ids, cls.cid, cls.lav = _FIXTURE["ids"], _FIXTURE["cid"], _FIXTURE["lav"]
            return
        db.init()
        for email, adm in ((OWNER, 1), (VIEWER, 1)):
            if not db.q("SELECT 1 FROM users WHERE email=?", (email,), one=True):
                db.x("INSERT INTO users (email, name, password_hash, is_admin, role, created_at) VALUES (?,?,?,?,?,?)",
                     (email, email.split("@")[0].title(), "!", adm, "admin", time.time()))
        cls.ids = {r["email"]: r["id"] for r in db.q("SELECT id, email FROM users WHERE email IN (?,?)", (OWNER, VIEWER))}
        db.x("UPDATE users SET cc_access=1 WHERE email=?", (VIEWER,))
        now = time.time()
        cls.cid = db.x("INSERT INTO cc_clients (name, domain, package, status, clickup_folder, created_at) VALUES (?,?,?,?,?,?)",
                       ("Anderson Test", "anderson.example", "Growth", "active", "777", now))
        for lid, name in (("101", "Anderson SEO"), ("102", "Website"), ("103", "Sandbox")):
            db.x("INSERT INTO cc_lists (list_id, client_id, folder_id, name, fetched_at) VALUES (?,?,?,?,?)", (lid, cls.cid, "777", name, now))
        db.x("UPDATE cc_lists SET seo=1 WHERE list_id='103'")
        cls.lav = db.x("INSERT INTO cc_people (name, email, roles, clickup_id, active, created_at) VALUES (?,?,?,?,1,?)",
                       ("Lav", "lav@x", "seo", "5", now))
        for tid, lid, name, status in (("t1", "101", "Fix title tags", "to do"), ("t2", "102", "Rebuild homepage", "to do"),
                                       ("t3", "103", "Sandbox task", "to do")):
            db.upsert("cc_tasks", {"task_id": tid, "client_id": cls.cid, "list_id": lid, "list_name": name, "name": name, "status": status,
                                   "status_type": "open", "status_color": "#d3d3d3", "assignees": json.dumps([{"id": cls.lav, "name": "Lav"}]),
                                   "due": now + 86400, "tags": "[]", "url": f"https://app.clickup.com/t/{tid}", "fetched_at": now}, ["task_id"])
        _FIXTURE.update(ids=cls.ids, cid=cls.cid, lav=cls.lav)
        from aeo import kv
        kv.update("cc_clickup_members", lambda _: {"at": time.time(), "members": [{"id": "5", "name": "Lav", "initials": "L", "color": ""},
                                                                                  {"id": "9", "name": "Cisco", "initials": "C", "color": ""}]}, None)

    def setUp(self):
        seo.save_settings("test", write_mode="test", test_list="103")
        self.db.x("UPDATE cc_lists SET statuses=?, statuses_at=? WHERE list_id IN ('101','102','103')",
                  (json.dumps([{"status": "to do", "type": "open"}, {"status": "in progress", "type": "custom"}, {"status": "complete", "type": "closed"}]), time.time()))

    def env(self):
        return mock.patch.dict(os.environ, {"HBM_COMMAND_CENTER": "1", "COMMAND_CENTER_EMAILS": OWNER})

    def client(self, who):
        c = self.app.test_client()
        with c.session_transaction() as s:
            s["uid"], s["csrf"] = self.ids[who], "t"
        return c

    def task_answer(self, path, body):
        tid = path.split("/")[2]
        st = (body or {}).get("status") or "to do"
        row = self.db.q("SELECT name, list_id, list_name FROM cc_tasks WHERE task_id=?", (tid,), one=True)  # ClickUp keeps the task's list
        return {"id": tid, "name": row["name"], "status": {"status": st, "type": "custom" if st == "in progress" else "open", "color": "#4194f6"},
                "list": {"id": row["list_id"], "name": row["list_name"]}, "assignees": [{"id": 5, "username": "Lav"}], "due_date": "1797595200000",
                "url": f"https://app.clickup.com/t/{tid}", "tags": []}


class Writes(WithApp):
    def run_with(self, fn, answers=None):
        rec = Recorder(answers or {("PUT", "/task/"): self.task_answer, ("POST", "/task/"): {}, ("POST", "/list/"): {"id": "t9", "name": "New one",
                                   "status": {"status": "to do", "type": "open"}, "list": {"id": "103", "name": "Sandbox"}}})
        with mock.patch.object(clickup, "token", return_value="pk"), mock.patch.object(clickup, "_open", rec), mock.patch.object(clickup, "MIN_GAP", 0):
            out = fn()
        return out, rec.sent

    def test_switch_off_writes_nothing(self):
        seo.save_settings("test", write_mode="off")
        _, sent = self.run_with(lambda: self.assertRaises(seo.WriteRefused, seo.set_status, "t3", "in progress", "a@b"))
        self.assertEqual(sent, [])

    def test_test_mode_only_reaches_the_test_list(self):
        _, sent = self.run_with(lambda: self.assertRaises(seo.WriteRefused, seo.set_status, "t1", "in progress", "a@b"))
        self.assertEqual(sent, [])
        row, sent = self.run_with(lambda: seo.set_status("t3", "In Progress", "a@b"))
        self.assertEqual(sent, [("PUT", "/task/t3", {"status": "in progress"})])
        self.assertEqual(self.db.q("SELECT status FROM cc_tasks WHERE task_id='t3'", one=True)["status"], "in progress")
        log = self.db.q("SELECT * FROM cc_clickup_writes WHERE task_id='t3' ORDER BY id DESC", one=True)
        self.assertEqual((log["action"], log["ok"], log["by_email"]), ("status", 1, "a@b"))

    def test_on_mode_reaches_seo_tasks_but_never_non_seo_ones(self):
        seo.save_settings("test", write_mode="on")
        self.run_with(lambda: seo.set_status("t1", "complete", "a@b"))
        _, sent = self.run_with(lambda: self.assertRaises(seo.WriteRefused, seo.set_status, "t2", "complete", "a@b"))
        self.assertEqual(sent, [])  # the website task isn't SEO

    def test_unknown_status_and_person_are_refused_before_sending(self):
        _, sent = self.run_with(lambda: self.assertRaises(seo.WriteRefused, seo.set_status, "t3", "shipped", "a@b"))
        self.assertEqual(sent, [])
        _, sent = self.run_with(lambda: self.assertRaises(seo.WriteRefused, seo.set_assignee, "t3", "999", True, "a@b"))
        self.assertEqual(sent, [])

    def test_dates_assignees_comments_and_new_tasks(self):
        _, sent = self.run_with(lambda: seo.set_date("t3", "due", "2026-12-18", "a@b"))
        self.assertEqual(sent, [("PUT", "/task/t3", {"due_date": 1797595200000, "due_date_time": False})])
        _, sent = self.run_with(lambda: seo.set_date("t3", "start", "", "a@b"))
        self.assertEqual(sent, [("PUT", "/task/t3", {"start_date": None, "start_date_time": False})])
        _, sent = self.run_with(lambda: seo.set_assignee("t3", "9", True, "a@b"))
        self.assertEqual(sent, [("PUT", "/task/t3", {"assignees": {"add": [9], "rem": []}})])
        _, sent = self.run_with(lambda: seo.comment("t3", "Looks good", "a@b", "Skydive"))
        self.assertEqual(sent[0][:2], ("POST", "/task/t3/comment"))
        self.assertTrue(sent[0][2]["comment_text"].startswith("Posted from Keystone by Skydive:"))
        self.assertIs(sent[0][2]["notify_all"], False)
        _, sent = self.run_with(lambda: seo.create_task("103", "New one", "a@b", due="2026-12-20", assignee="5"))
        self.assertEqual(sent[0][:2], ("POST", "/list/103/task"))
        self.assertEqual(sent[0][2]["assignees"], [5])
        self.assertTrue(self.db.q("SELECT 1 FROM cc_tasks WHERE task_id='t9'", one=True))

    def test_priority(self):
        _, sent = self.run_with(lambda: seo.set_priority("t3", "High", "a@b"))
        self.assertEqual(sent, [("PUT", "/task/t3", {"priority": 2})])
        _, sent = self.run_with(lambda: seo.set_priority("t3", "", "a@b"))
        self.assertEqual(sent, [("PUT", "/task/t3", {"priority": None})])
        _, sent = self.run_with(lambda: self.assertRaises(seo.WriteRefused, seo.set_priority, "t3", "asap", "a@b"))
        self.assertEqual(sent, [])

    def test_description_is_written_as_markdown_and_can_be_cleared(self):
        _, sent = self.run_with(lambda: seo.set_description("t3", "## Plan\r\n- two posts", "a@b"))
        self.assertEqual(sent, [("PUT", "/task/t3", {"markdown_content": "## Plan\n- two posts", "description": "## Plan\n- two posts"})])
        _, sent = self.run_with(lambda: seo.set_description("t3", "   ", "a@b"))
        self.assertEqual(sent, [("PUT", "/task/t3", {"description": " "})])
        _, sent = self.run_with(lambda: self.assertRaises(seo.WriteRefused, seo.set_description, "t3", "x" * 20001, "a@b"))
        self.assertEqual(sent, [])
        seo.save_settings("test", write_mode="off")
        _, sent = self.run_with(lambda: self.assertRaises(seo.WriteRefused, seo.set_description, "t3", "new", "a@b"))
        self.assertEqual(sent, [])

    def test_tags_add_and_remove_but_seo_stays(self):
        """Change 117: one of the space's tags goes on or comes off; the seo tag can't be removed here."""
        live = {"id": "t3", "name": "x", "status": {"status": "to do", "type": "open"}, "list": {"id": "103", "name": "Sandbox"},
                "space": {"id": "77"}, "tags": [{"name": "seo"}, {"name": "gbp"}]}
        space = [{"name": "gbp", "fg": "", "bg": "#04A9F4"}, {"name": "Urgent Fix", "fg": "", "bg": "#E50000"}, {"name": "seo", "fg": "", "bg": ""}]
        with mock.patch.object(clickup, "task", return_value=live), mock.patch.object(seo, "space_tags", return_value=space):
            _, sent = self.run_with(lambda: seo.set_tag("t3", "urgent fix", True, "a@b"))
            self.assertEqual([x[:2] for x in sent], [("POST", "/task/t3/tag/Urgent%20Fix")])
            _, sent = self.run_with(lambda: seo.set_tag("t3", "gbp", False, "a@b"))
            self.assertEqual([x[:2] for x in sent], [("DELETE", "/task/t3/tag/gbp")])
            _, sent = self.run_with(lambda: self.assertRaises(seo.WriteRefused, seo.set_tag, "t3", "seo", False, "a@b"))
            self.assertEqual(sent, [])
            _, sent = self.run_with(lambda: self.assertRaises(seo.WriteRefused, seo.set_tag, "t3", "made up", True, "a@b"))
            self.assertEqual(sent, [])
        self.assertTrue(clickup_write.allowed("DELETE", "/task/t3/tag/gbp"))
        self.assertFalse(clickup_write.allowed("DELETE", "/task/t3"))
        log = self.db.q("SELECT action, ok FROM cc_clickup_writes WHERE task_id='t3' AND action LIKE 'tag_%' ORDER BY id", )
        self.assertEqual([(r["action"], r["ok"]) for r in log], [("tag_add", 1), ("tag_remove", 1)])

    def test_a_failed_write_is_logged_and_changes_nothing_here(self):
        def refuse(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(b'{"err": "Status not found"}'))
        before = self.db.q("SELECT status FROM cc_tasks WHERE task_id='t3'", one=True)["status"]
        with mock.patch.object(clickup, "token", return_value="pk"), mock.patch.object(clickup, "_open", refuse), mock.patch.object(clickup, "MIN_GAP", 0):
            with self.assertRaises(clickup.ClickUpError):
                seo.set_status("t3", "complete", "a@b")
        self.assertEqual(self.db.q("SELECT status FROM cc_tasks WHERE task_id='t3'", one=True)["status"], before)
        log = self.db.q("SELECT ok, error FROM cc_clickup_writes WHERE task_id='t3' ORDER BY id DESC", one=True)
        self.assertEqual(log["ok"], 0)
        self.assertIn("Status not found", log["error"])


class Pages(WithApp):
    def test_clients_and_client_pages(self):
        with self.env():
            page = self.client(OWNER).get("/delivery/seo").get_data(as_text=True)
            self.assertIn("Anderson Test", page)
            self.assertIn("SEO tasks", page)
            page = self.client(VIEWER).get(f"/delivery/seo/{self.cid}").get_data(as_text=True)
        self.assertIn("Fix title tags", page)          # SEO list
        self.assertNotIn("Rebuild homepage", page)     # website list hidden
        self.assertIn("Which lists count as SEO", page)

    def test_viewers_look_owners_change(self):
        rec = Recorder({("PUT", "/task/"): self.task_answer})
        with self.env(), mock.patch.object(clickup, "token", return_value="pk"), mock.patch.object(clickup, "_open", rec), mock.patch.object(clickup, "MIN_GAP", 0):
            r = self.client(VIEWER).post("/delivery/seo/task/t3/write", data={"csrf": "t", "what": "status", "value": "in progress"})
            self.assertNotEqual(r.status_code, 200)
            self.assertEqual(rec.sent, [])
            r = self.client(OWNER).post("/delivery/seo/task/t3/write", data={"csrf": "t", "what": "status", "value": "in progress"})
            j = r.get_json()
        self.assertTrue(j["ok"], j)
        self.assertEqual(j["task"]["status"], "in progress")
        self.assertEqual((j["task"]["type"], j["task"]["type_label"]), ("general", "General SEO"))  # "Sandbox task"
        self.assertEqual(j["task"]["people"][0]["initials"], "L")
        self.assertEqual(rec.sent[0][0], "PUT")

    def test_settings_owner_only(self):
        with self.env():
            self.client(VIEWER).post("/delivery/seo/settings", data={"csrf": "t", "action": "write", "write_mode": "on"})
            self.assertEqual(seo.settings()["write_mode"], "test")
            self.client(OWNER).post("/delivery/seo/settings", data={"csrf": "t", "action": "write", "write_mode": "off", "test_list": "103"})
            self.assertEqual(seo.settings()["write_mode"], "off")
            page = self.client(OWNER).get("/delivery/seo/settings").get_data(as_text=True)
        self.assertIn("Write-back to ClickUp", page)

    def test_one_folder_read_at_a_time(self):
        from aeo import kv
        from webapp.cc import sync
        kv.update(f"cc_seo_reading:{self.cid}", lambda _: time.time(), None)
        with self.env(), mock.patch.object(sync, "sync_clickup") as run:
            j = self.client(VIEWER).post(f"/delivery/seo/{self.cid}/refresh", data={"csrf": "t"}).get_json()
            self.assertTrue(j.get("busy"), j)
            run.assert_not_called()
            kv.update(f"cc_seo_reading:{self.cid}", lambda _: 0, None)
            run.return_value = "3 tasks read"
            j = self.client(VIEWER).post(f"/delivery/seo/{self.cid}/refresh", data={"csrf": "t"}).get_json()
        self.assertEqual(j.get("note"), "3 tasks read")
        self.assertEqual(kv.get(f"cc_seo_reading:{self.cid}"), 0)  # released afterwards

    def test_type_filter_on_client_page(self):
        with self.env():
            page = self.client(VIEWER).get(f"/delivery/seo/{self.cid}").get_data(as_text=True)
        self.assertIn('id="seo-type"', page)
        self.assertIn('data-type="technical"', page)  # "Fix title tags"
        self.assertIn("Technical · ", page)

    def test_sweep_reads_out_of_date_clients_in_the_background(self):
        from aeo import kv
        from webapp import jobs
        self.db.x("DELETE FROM cc_sync")
        kv.update("cc_seo_sweep_at", lambda _: 0, None)
        self.db.x("DELETE FROM cc_sources WHERE client_id=? AND source='clickup'", (self.cid,))
        self.db.x("INSERT INTO cc_sources (client_id, source, state, last_try) VALUES (?, 'clickup', 'ok', ?)", (self.cid, time.time() - 7200))
        with self.env(), mock.patch.object(jobs, "kick") as kick:
            self.client(VIEWER).get("/delivery/seo")
            self.assertTrue(self.db.q("SELECT 1 FROM cc_sync WHERE client_id=? AND source='clickup' AND status='queued'", (self.cid,), one=True))
            kick.assert_called()
            self.db.x("DELETE FROM cc_sync")
            self.client(VIEWER).get("/delivery/seo")  # within 5 minutes: no second sweep
            self.assertFalse(self.db.q("SELECT 1 FROM cc_sync", one=True))
            self.client(VIEWER).post("/delivery/seo/settings", data={"csrf": "t", "action": "read_all"})  # viewers can't
            self.assertFalse(self.db.q("SELECT 1 FROM cc_sync", one=True))
            self.client(OWNER).post("/delivery/seo/settings", data={"csrf": "t", "action": "read_all"})
            self.assertTrue(self.db.q("SELECT 1 FROM cc_sync WHERE client_id=? AND why='read every client'", (self.cid,), one=True))
        self.db.x("DELETE FROM cc_sync")

    def test_live_updates_widen_the_fresh_window(self):
        with mock.patch.object(seo, "webhook", return_value=None):
            self.assertEqual(seo.fresh_seconds(), seo.FRESH_SECONDS)
        with mock.patch.object(seo, "webhook", return_value={"id": "w"}):
            self.assertEqual(seo.fresh_seconds(), seo.FRESH_LIVE_SECONDS)

    def test_list_toggle(self):
        with self.env():
            self.client(OWNER).post("/delivery/seo/list/102/seo", data={"csrf": "t", "seo": "1"})
            self.assertEqual(self.db.q("SELECT seo FROM cc_lists WHERE list_id='102'", one=True)["seo"], 1)
            self.client(OWNER).post("/delivery/seo/list/102/seo", data={"csrf": "t", "seo": "auto"})
            self.assertIsNone(self.db.q("SELECT seo FROM cc_lists WHERE list_id='102'", one=True)["seo"])


class Webhook(WithApp):
    def test_signature_required_and_events_update_the_task(self):
        from aeo import kv
        from webapp.cc.secretbox import seal
        with self.app.app_context():
            kv.update("cc_clickup_webhook", lambda _: {"id": "wh1", "secret": seal("s3cret"), "endpoint": "x", "by": "t", "at": 0}, None)
        body = json.dumps({"event": "taskStatusUpdated", "task_id": "t1", "webhook_id": "wh1"}).encode()
        sig = hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
        rec = Recorder({("GET", "/task/"): {"id": "t1", "name": "Fix title tags", "status": {"status": "complete", "type": "closed", "color": "#6bc950"},
                                            "list": {"id": "101", "name": "Anderson SEO"}, "folder": {"id": "777"}, "assignees": [], "tags": []}})
        with self.env(), mock.patch.object(clickup, "token", return_value="pk"), mock.patch.object(clickup, "_open", rec), mock.patch.object(clickup, "MIN_GAP", 0):
            c = self.app.test_client()
            self.assertEqual(c.post("/delivery/clickup/webhook", data=body, headers={"X-Signature": "nope", "Content-Type": "application/json"}).status_code, 401)
            self.assertEqual(rec.sent, [])
            r = c.post("/delivery/clickup/webhook", data=body, headers={"X-Signature": sig, "Content-Type": "application/json"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(self.db.q("SELECT status FROM cc_tasks WHERE task_id='t1'", one=True)["status"], "complete")
        with self.app.app_context():
            kv.update("cc_clickup_webhook", lambda _: None, None)


if __name__ == "__main__":
    unittest.main()
