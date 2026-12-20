"""Change 105: Questionnaires, phase 1 (research and draft). DataForSEO, the AI and the website are mocked."""
import os as _os, tempfile as _tf
_os.environ.setdefault("HBM_KV_DIR", _tf.mkdtemp(prefix="hbm-kv-test-"))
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

from webapp.cc import qn  # noqa: E402

OWNER, VIEWER = "qnboss@homebuildermarketers.com", "qnview@homebuildermarketers.com"
FACTS = {"name": "Deck Test Co", "domain": "decktest.example", "city": "Austin", "state": "Texas", "state_code": "TX", "country": "US",
         "areas": ["Round Rock"], "services": ["deck builder", "patio covers"], "source": "the client's website"}


def fake_dfs(url, payload, headers):
    body = payload[0]
    if "google_trends" in url:
        if body["location_name"].startswith("Texas"):
            fake_dfs.locations.append(body["location_name"])
            if fake_dfs.reject_state:
                return {"tasks": [{"status_code": 40501, "status_message": "Invalid Field: 'location_name'."}]}
        if body["item_types"] == ["google_trends_graph"]:
            pts = [{"date_from": f"2026-{m:02d}-01", "missing_data": False, "values": [m * 5, 10]} for m in range(1, 13)]
            item = {"type": "google_trends_graph", "keywords": body["keywords"], "data": pts}
        else:
            item = {"type": "google_trends_queries_list", "data": {"rising": [{"query": "composite deck cost", "value": 250}],
                                                                   "top": [{"query": "deck builders near me", "value": 100}]}}
        return {"cost": 0.011, "tasks": [{"status_code": 20000, "cost": 0.011, "result": [{"items": [item]}]}]}
    return {"cost": 0.002, "tasks": [{"status_code": 20000, "cost": 0.002, "result": [{"items": [
        {"type": "people_also_ask", "items": [{"title": "How much does a deck cost in Austin?"}]},
        {"type": "related_searches", "items": ["deck permit austin"]}]}]}]}


fake_dfs.locations, fake_dfs.reject_state = [], False

DRAFT = {"questions": [
    {"section": "projects", "text": "Which deck project from this year are you proudest of, and why?", "help": "Size, material, timeline.", "kind": "long", "feeds": "2 GBP posts", "signal": "S1"},
    {"section": "costs", "text": "What price range would you be happy to publish for a typical composite deck?", "kind": "short", "feeds": "Blog: composite deck cost", "signal": "S2"},
    {"section": "local", "text": "What do homeowners in Austin need to know about deck permits?", "kind": "long", "feeds": "Blog: deck permits in Austin", "signal": "S4"},
    {"section": "faq", "text": "What do homeowners in Austin need to know about deck permits before building?", "kind": "long", "signal": "S4"},  # repeat
    {"section": "stories", "text": "Send us the names and phone numbers of your happiest customers", "kind": "long"},  # personal data + steering
    {"section": "team", "text": "Please share your website login so we can update pages", "kind": "short"},  # login
    {"section": "local", "text": "What makes building a deck in [city] different?", "kind": "long"},  # placeholder
    {"section": "seasonal", "text": "Which month do you recommend booking a spring deck build?", "kind": "choice", "options": ["January", "February", "March"], "signal": "S1"},
    {"section": "nonsense", "text": "Do you offer a written warranty on decks?", "kind": "weird"},
]}


class Checks(unittest.TestCase):
    def test_automatic_checks(self):
        kept, dropped = qn.check(DRAFT["questions"], 30)
        why = {d[1] for d in dropped}
        self.assertEqual(len(kept), 5)
        self.assertIn("repeats another question", why)
        self.assertIn("asks for customers' personal details", why)
        self.assertIn("asks for private or financial details", why)
        self.assertIn("has a placeholder", why)
        w = next(q for q in kept if "warranty" in q["text"])
        self.assertEqual((w["section"], w["kind"]), ("faq", "long"))  # unknown section and kind are made safe
        self.assertEqual([q["section"] for q in kept], sorted([q["section"] for q in kept], key=[k for k, _ in qn.SECTIONS].index))

    def test_branded_and_off_topic_searches_stay_out_of_the_draft(self):
        w = qn.brand_words("Anderson Construction", "anderson-construction.info")
        self.assertEqual(w, {"anderson", "andersonconstruction"})
        self.assertTrue(qn.branded("anderson construction denver", w))
        self.assertFalse(qn.branded("construction company in colorado", w))
        self.assertTrue(qn.OFF_TOPIC.search("general contractor seo"))
        self.assertTrue(qn.OFF_TOPIC.search("home renovation lawsuit damages reversed"))
        self.assertFalse(qn.OFF_TOPIC.search("general contractor insurance near me"))

    def test_estimate(self):
        lo, hi = qn.estimate({"services": ["a", "b", "c", "d"]})
        self.assertAlmostEqual(lo, round(0.011 * 4 + 0.002 * 3 + 0.02, 2))
        self.assertEqual(qn.estimate({"services": []}), (0.0, 0.0))


class WithApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from webapp import app as appmod, db
        cls.app, cls.db = appmod.app, db
        appmod.app.config["TESTING"] = True
        db.init()
        for email in (OWNER, VIEWER):
            if not db.q("SELECT 1 FROM users WHERE email=?", (email,), one=True):
                db.x("INSERT INTO users (email, name, password_hash, is_admin, role, created_at) VALUES (?,?,?,?,?,?)",
                     (email, email.split("@")[0].title(), "!", 1, "admin", time.time()))
        cls.ids = {r["email"]: r["id"] for r in db.q("SELECT id, email FROM users WHERE email IN (?,?)", (OWNER, VIEWER))}
        db.x("UPDATE users SET cc_access=1 WHERE email=?", (VIEWER,))
        cls.cid = db.x("INSERT INTO cc_clients (name, domain, package, status, created_at) VALUES (?,?,?,?,?)",
                       ("Deck Test Co", "decktest.example", "Growth", "active", time.time()))
        db.x("INSERT INTO cc_metrics (client_id, source, metric, period, text, fetched_at) VALUES (?, 'gsc', 'overview', 'latest', ?, ?)",
             (cls.cid, json.dumps({"property": "sc-domain:decktest.example", "data_through": "2026-12-15",
                                   "top_queries": [{"query": "deck builder austin", "clicks": 4, "impressions": 120}]}), time.time()))
        db.upsert("cc_tasks", {"task_id": "qt1", "client_id": cls.cid, "list_name": "Deck SEO", "name": "Blog: best deck boards – Deck Test Co",
                               "tags": "[]", "date_created": time.time() - 86400, "fetched_at": time.time()}, ["task_id"])

    def env(self):
        return mock.patch.dict(os.environ, {"HBM_COMMAND_CENTER": "1", "COMMAND_CENTER_EMAILS": OWNER})

    def client(self, who):
        c = self.app.test_client()
        with c.session_transaction() as s:
            s["uid"], s["csrf"] = self.ids[who], "t"
        return c

    def new_form(self):
        self.db.x("DELETE FROM qn_forms WHERE client_id=?", (self.cid,))
        with self.env(), mock.patch.object(qn, "client_facts", return_value=dict(FACTS)):
            r = self.client(OWNER).post(f"/delivery/questionnaires/client/{self.cid}/new", data={"csrf": "t"})
        self.assertEqual(r.status_code, 302)
        return self.db.q("SELECT id FROM qn_forms WHERE client_id=? ORDER BY id DESC", (self.cid,), one=True)["id"]

    def run_job(self):
        from aeo import engines, llm
        with mock.patch.object(engines, "_post", side_effect=fake_dfs), mock.patch.object(engines, "is_configured", return_value=True), \
                mock.patch.object(llm, "available", return_value=True), mock.patch.object(llm, "json_answer", return_value=(DRAFT, 0.03)):
            while qn.work_one():
                pass


class Flow(WithApp):
    def test_research_and_draft(self):
        fid = self.new_form()
        with self.env(), mock.patch("webapp.jobs.kick"):
            r = self.client(OWNER).post(f"/delivery/questionnaires/form/{fid}/run",
                                        data={"csrf": "t", "go": "run", "city": "austin", "state": "TX", "services": "Deck Builder\npatio covers\n\n"})
        self.assertEqual(r.status_code, 302)
        f = qn.form(fid)
        self.assertEqual(f["status"], "queued")
        self.assertEqual((f["inputs_j"]["city"], f["inputs_j"]["state"]), ("Austin", "Texas"))
        self.assertEqual(f["inputs_j"]["services"], ["deck builder", "patio covers"])
        fake_dfs.locations.clear()
        self.run_job()
        f = qn.form(fid)
        self.assertEqual(f["status"], "draft", f["error"])
        rows = {(r["source"], r["label"]): r for r in qn.research_rows(fid)}
        g = next(r for (s, lab), r in rows.items() if lab.endswith("12 months"))
        self.assertEqual(g["params_j"]["location"], "Texas,United States")
        self.assertEqual(g["data_j"][0]["keyword"], "deck builder")
        self.assertIn("December", g["data_j"][0]["peak_months"])
        rising = [r for (s, lab), r in rows.items() if "related to" in lab]
        self.assertEqual(len(rising), 2)
        self.assertEqual(rising[0]["data_j"]["rising"][0]["query"], "composite deck cost")
        paa = [r for (s, _), r in rows.items() if s == "paa"]
        self.assertEqual(paa[0]["data_j"]["people_also_ask"], ["How much does a deck cost in Austin?"])
        self.assertTrue(any(s == "gsc" and r["ok"] for (s, _), r in rows.items()))
        cu = next(r for (s, _), r in rows.items() if s == "clickup")
        self.assertEqual(cu["data_j"], ["Blog: best deck boards"])
        self.assertEqual(len(qn.questions(fid)), 5)
        self.assertAlmostEqual(f["cost"], 0.011 * 3 + 0.002 * 2 + 0.03, places=4)
        with self.env():
            page = self.client(VIEWER).get(f"/delivery/questionnaires/form/{fid}?tab=questions").get_data(as_text=True)
            self.assertIn("proudest", page)
            self.assertIn("Feeds: 2 GBP posts", page)
            self.assertNotIn("share your website login", page)  # a blocked question isn't in the questions
            self.assertNotIn("happiest customers", page)
            page = self.client(VIEWER).get(f"/delivery/questionnaires/form/{fid}?tab=research").get_data(as_text=True)
            self.assertIn("composite deck cost", page)
            self.assertIn("removed by the automatic checks", page)

    def test_state_falls_back_to_the_country(self):
        fid = self.new_form()
        qn.save_inputs(fid, OWNER, "Austin", "Texas", ["deck builder"])
        qn.queue(fid, OWNER)
        fake_dfs.reject_state = True
        try:
            self.run_job()
        finally:
            fake_dfs.reject_state = False
        g = next(r for r in qn.research_rows(fid) if r["label"].endswith("12 months"))
        self.assertEqual(g["params_j"]["location"], "United States")

    def test_cap_and_checks_before_running(self):
        fid = self.new_form()
        with self.assertRaises(qn.Refused):
            qn.queue(fid, OWNER)  # details not checked yet
        with self.assertRaises(qn.Refused):
            qn.save_inputs(fid, OWNER, "Austin", "Narnia", ["deck builder"])
        with self.assertRaises(qn.Refused):
            qn.save_inputs(fid, OWNER, "Austin", "Texas", "")
        qn.save_inputs(fid, OWNER, "Austin", "Texas", ["deck builder"])
        qn.save_settings("t", cap_usd=0.05)
        try:
            with self.assertRaises(qn.Refused) as e:
                qn.queue(fid, OWNER)
            self.assertIn("cap", str(e.exception))
        finally:
            qn.save_settings("t", cap_usd=5)

    def test_viewers_look_owners_act(self):
        fid = self.new_form()
        with self.env():
            for path in ("/delivery/questionnaires", f"/delivery/questionnaires/client/{self.cid}", f"/delivery/questionnaires/form/{fid}",
                         "/delivery/questionnaires/settings"):
                self.assertEqual(self.client(VIEWER).get(path).status_code, 200, path)
            page = self.client(VIEWER).get("/delivery/questionnaires").get_data(as_text=True)
            self.assertIn('aria-label="Questionnaires"', page)  # the rail item
            self.client(VIEWER).post(f"/delivery/questionnaires/form/{fid}/run", data={"csrf": "t", "go": "run", "city": "Austin", "state": "Texas", "services": "deck builder"})
            self.assertEqual(qn.form(fid)["status"], "inputs")
            self.client(VIEWER).post(f"/delivery/questionnaires/form/{fid}/discard", data={"csrf": "t"})
            self.assertIsNotNone(qn.form(fid))

    def test_editing_a_draft(self):
        fid = self.new_form()
        qn.save_inputs(fid, OWNER, "Austin", "Texas", ["deck builder"])
        qn.queue(fid, OWNER)
        self.run_job()
        q = qn.questions(fid)[0]
        with self.env():
            c = self.client(OWNER)
            c.post(f"/delivery/questionnaires/form/{fid}/question", data={"csrf": "t", "act": "save", "qid": q["id"], "text": "Which project are you proudest of this year?",
                                                                          "kind": "choice", "options": "Deck\nPatio", "section": "projects"})
            e = next(x for x in qn.questions(fid) if x["id"] == q["id"])
            self.assertEqual((e["text"], e["kind"], e["options_j"], e["edited"]), ("Which project are you proudest of this year?", "choice", ["Deck", "Patio"], 1))
            c.post(f"/delivery/questionnaires/form/{fid}/question", data={"csrf": "t", "act": "remove", "qid": q["id"]})
            self.assertNotIn(q["id"], [x["id"] for x in qn.questions(fid)])
            c.post(f"/delivery/questionnaires/form/{fid}/question", data={"csrf": "t", "act": "restore", "qid": q["id"]})
            c.post(f"/delivery/questionnaires/form/{fid}/question", data={"csrf": "t", "act": "add", "section": "team", "text": "Who on your team answers the phone?", "kind": "short"})
            self.assertTrue(any(x["text"] == "Who on your team answers the phone?" for x in qn.questions(fid)))
        # running again keeps the team's edits and replaces the rest
        qn.save_inputs(fid, OWNER, "Austin", "Texas", ["deck builder"])
        qn.queue(fid, OWNER)
        self.run_job()
        texts = [x["text"] for x in qn.questions(fid)]
        self.assertIn("Which project are you proudest of this year?", texts)
        self.assertIn("Who on your team answers the phone?", texts)


if __name__ == "__main__":
    unittest.main()


class DataForSEORetry(unittest.TestCase):
    """Change 119: a temporary DataForSEO error is tried once more; an empty balance says so plainly."""

    def test_retry_once_then_succeed(self):
        from unittest import mock
        from aeo import engines
        from webapp.cc import qn
        answers = [{"tasks": [{"status_code": 40101, "status_message": "temporary"}]}, {"tasks": [{"status_code": 20000, "result": []}]}]
        with mock.patch.object(engines, "_post", side_effect=answers) as post, mock.patch.object(engines, "_dfs_headers", return_value={}), \
                mock.patch.object(qn, "RETRY_PAUSE", 0):
            resp, task, err = qn._dfs("u", {})
        self.assertIsNone(err)
        self.assertEqual(post.call_count, 2)

    def test_no_retry_for_a_real_error_and_a_clear_balance_message(self):
        from unittest import mock
        from aeo import engines
        from webapp.cc import qn
        with mock.patch.object(engines, "_post", return_value={"tasks": [{"status_code": 40210, "status_message": "Insufficient funds"}]}) as post, \
                mock.patch.object(engines, "_dfs_headers", return_value={}), mock.patch.object(qn, "RETRY_PAUSE", 0):
            _, _, err = qn._dfs("u", {})
        self.assertEqual(post.call_count, 1)
        self.assertIn("balance has run out", err)
        with mock.patch.object(engines, "_post", side_effect=OSError("reset")) as post, mock.patch.object(engines, "_dfs_headers", return_value={}), \
                mock.patch.object(qn, "RETRY_PAUSE", 0):
            resp, task, err = qn._dfs("u", {})
        self.assertEqual((post.call_count, task), (2, None))
