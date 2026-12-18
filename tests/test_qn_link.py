"""Change 108: Questionnaires phase 3, the client's private link. Email is mocked; nothing leaves the machine."""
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

OWNER, VIEWER = "lkboss@homebuildermarketers.com", "lkview@homebuildermarketers.com"


class Link(unittest.TestCase):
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
        am = db.x("INSERT INTO cc_people (name, email, roles, active, created_at) VALUES (?,?,?,1,?)", ("Nick AM", "nick.am@homebuildermarketers.com", "am", time.time()))
        cls.cid = db.x("INSERT INTO cc_clients (name, domain, package, status, am_id, created_at) VALUES (?,?,?,?,?,?)",
                       ("Link Test Homes", "linktest.example", "Growth", "active", am, time.time()))

    def setUp(self):
        self.db.x("DELETE FROM qn_forms WHERE client_id=?", (self.cid,))
        self.fid = self.db.x("INSERT INTO qn_forms (client_id, status, inputs, created_by, created_at, updated_at) VALUES (?, 'draft', ?, ?, ?, ?)",
                             (self.cid, json.dumps({"city": "Austin", "state": "Texas", "services": ["decks"]}), OWNER, time.time(), time.time()))
        self.q = {}
        for i, (sec, text, kind, opts) in enumerate([("projects", "Which project are you proudest of?", "long", []),
                                                     ("costs", "Which drives cost most?", "choice", ["Size", "Finishes"]),
                                                     ("team", "How many people are on your crew?", "number", []),
                                                     ("faq", "Do you offer a warranty?", "yesno", [])], 1):
            self.q[kind] = self.db.x("INSERT INTO qn_questions (form_id, section, pos, text, kind, options, signal) VALUES (?,?,?,?,?,?, 'core')",
                                     (self.fid, sec, i, text, kind, json.dumps(opts)))

    def env(self):
        return mock.patch.dict(os.environ, {"HBM_COMMAND_CENTER": "1", "COMMAND_CENTER_EMAILS": OWNER, "PUBLIC_URL": "https://keystone.example"})

    def team(self, who=OWNER):
        c = self.app.test_client()
        with c.session_transaction() as s:
            s["uid"], s["csrf"] = self.ids[who], "t"
        return c

    def client_browser(self):
        c = self.app.test_client()
        with c.session_transaction() as s:
            s["csrf"] = "c"
        return c

    def publish(self):
        with self.env():
            self.team(VIEWER).post(f"/delivery/questionnaires/form/{self.fid}/link", data={"csrf": "t", "act": "publish"})
            self.assertIsNone(qn.form(self.fid)["token"])  # viewers can't
            self.team().post(f"/delivery/questionnaires/form/{self.fid}/link", data={"csrf": "t", "act": "publish"})
        f = qn.form(self.fid)
        self.assertEqual(f["status"], "published")
        self.assertGreaterEqual(len(f["token"]), 30)
        self.assertTrue(json.loads(f["theme"])["primary"])  # the theme is frozen into the form
        return f["token"]

    def test_the_whole_journey(self):
        token = self.publish()
        with self.env():
            # questions are locked once published
            with self.assertRaises(qn.Refused):
                qn.edit_question(self.q["long"], OWNER, "Something else entirely?")
            # the team's own visit is read-only and not counted
            page = self.team().get(f"/q/{token}").get_data(as_text=True)
            self.assertIn("Practice mode", page)
            self.assertNotIn(" readonly", page)  # the team can try every field; the server still refuses their saves
            self.assertIsNone(qn.form(self.fid)["opened_at"])
            r = self.team().post(f"/q/{token}/save", data={"csrf": "t", "qid": self.q["long"], "value": "x"})
            self.assertEqual(r.status_code, 403)
            # the client opens it
            cb = self.client_browser()
            r = cb.get(f"/q/{token}")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.headers.get("Cache-Control"), "no-store")
            self.assertIn("noindex", r.headers.get("X-Robots-Tag", ""))
            self.assertIn("Which project are you proudest of?", r.get_data(as_text=True))
            self.assertIsNotNone(qn.form(self.fid)["opened_at"])
            # answers: good ones save, bad ones are refused, and the form's token is required
            self.assertEqual(cb.post(f"/q/{token}/save", data={"qid": self.q["long"], "value": "x"}).status_code, 400)  # no csrf
            ok = lambda qid, v: cb.post(f"/q/{token}/save", data={"csrf": "c", "qid": qid, "value": v})  # noqa: E731
            self.assertTrue(ok(self.q["long"], "The Smith deck, built in 3 weeks.").get_json()["ok"])
            self.assertTrue(ok(self.q["choice"], "Finishes").get_json()["ok"])
            self.assertEqual(ok(self.q["choice"], "Price").status_code, 400)
            self.assertEqual(ok(self.q["number"], "lots").status_code, 400)
            self.assertTrue(ok(self.q["number"], "12").get_json()["ok"])
            self.assertEqual(ok(self.q["yesno"], "Maybe").status_code, 400)
            other = self.db.x("INSERT INTO qn_questions (form_id, section, pos, text, kind) VALUES (?, 'faq', 9, 'Other form', 'long')", (self.fid + 999,))
            self.assertEqual(ok(other, "sneaky").status_code, 400)
            r = cb.post(f"/q/{token}/save", data={"csrf": "c", "what": "photos", "value": "javascript:alert(1)"})
            self.assertEqual(r.status_code, 400)
            r = cb.post(f"/q/{token}/save", data={"csrf": "c", "what": "photos", "value": "https://drive.google.com/drive/folders/abc123"})
            self.assertTrue(r.get_json()["ok"])
            self.assertEqual(len(qn.answers(self.fid)), 3)
            # reopening shows what they wrote
            self.assertIn("The Smith deck, built in 3 weeks.", cb.get(f"/q/{token}").get_data(as_text=True))
            # sending tells the AM and the publisher, without the answers themselves
            with mock.patch("webapp.mailer.send") as send:
                self.assertTrue(cb.post(f"/q/{token}/send", data={"csrf": "c"}).get_json()["ok"])
            sent_to = sorted(call.args[0] for call in send.call_args_list)
            self.assertEqual(sent_to, sorted(["nick.am@homebuildermarketers.com", OWNER]))
            body = send.call_args_list[0].args[2]
            self.assertIn("3 of 4", body)
            self.assertNotIn("Smith deck", body)
            f = qn.form(self.fid)
            self.assertEqual(qn.display_status(f, 3), "answered")
            # the team reads, copies and confirms
            page = self.team(VIEWER).get(f"/delivery/questionnaires/form/{self.fid}?tab=answers").get_data(as_text=True)
            self.assertIn("The Smith deck, built in 3 weeks.", page)
            self.assertIn("drive.google.com/drive/folders/abc123", page)
            self.team().post(f"/delivery/questionnaires/form/{self.fid}/confirm", data={"csrf": "t"})
            self.assertTrue(all(a["checked_at"] for a in qn.answers(self.fid).values()))
            # a changed answer goes back to unconfirmed
            ok(self.q["long"], "The Jones deck instead.")
            self.assertIsNone(qn.answers(self.fid)[self.q["long"]]["checked_at"])
            # close: the client sees a closed page and can't save
            self.team().post(f"/q/{token}/send", data={"csrf": "t"})
            self.team().post(f"/delivery/questionnaires/form/{self.fid}/link", data={"csrf": "t", "act": "close"})
            r = cb.get(f"/q/{token}")
            self.assertEqual(r.status_code, 410)
            self.assertIn("questionnaire is closed", r.get_data(as_text=True))
            self.assertEqual(ok(self.q["long"], "after close").status_code, 400)
            # a new link reopens it; the old one is gone
            self.team().post(f"/delivery/questionnaires/form/{self.fid}/link", data={"csrf": "t", "act": "new"})
            new = qn.form(self.fid)["token"]
            self.assertNotEqual(new, token)
            self.assertEqual(cb.get(f"/q/{token}").status_code, 404)
            self.assertEqual(cb.get(f"/q/{new}").status_code, 200)
            with self.assertRaises(qn.Refused):
                qn.discard(self.fid)  # an open link has to be closed before removing

    def test_expiry_limits_and_lists(self):
        token = self.publish()
        self.db.x("UPDATE qn_forms SET expires_at=? WHERE id=?", (time.time() - 60, self.fid))
        with self.env():
            r = self.client_browser().get(f"/q/{token}")
            self.assertEqual(r.status_code, 410)
            self.assertIn("expired", r.get_data(as_text=True))
        self.db.x("UPDATE qn_forms SET expires_at=?, saves_at=?, saves_n=? WHERE id=?", (time.time() + 3600, time.time(), qn.MAX_SAVES, self.fid))
        with self.assertRaises(qn.Refused):
            qn.save_answer(qn.form(self.fid), self.q["long"], "one too many")
        with self.assertRaises(qn.Refused):
            qn.clean_answer({"kind": "long"}, "x" * (qn.MAX_ANSWER + 1))
        self.assertIsNone(qn.by_token("short"))
        self.db.x("UPDATE qn_forms SET saves_n=0 WHERE id=?", (self.fid,))
        with self.env():
            page = self.team(VIEWER).get("/delivery/questionnaires").get_data(as_text=True)
        self.assertIn("Sent", page)
        self.assertIn("0 of 4", page)

    def test_share_with_client_on_the_client_page(self):
        page_url = f"/delivery/questionnaires/client/{self.cid}"
        with self.env():
            page = self.team(VIEWER).get(page_url).get_data(as_text=True)
            self.assertIn("Share with client", page)
            self.assertNotIn(">Publish and share<", page)  # viewers can't publish
            page = self.team().get(page_url).get_data(as_text=True)
            self.assertIn("4 questions are ready to share", page)
            r = self.team().post(f"/delivery/questionnaires/form/{self.fid}/link", data={"csrf": "t", "act": "publish", "back": "client"})
            self.assertIn(f"{page_url}?share=1#theme", r.headers["Location"])
            page = self.team(VIEWER).get(page_url + "?share=1").get_data(as_text=True)
        token = qn.form(self.fid)["token"]
        self.assertIn(f"/q/{token}", page)  # the full address comes from PUBLIC_URL, read when the app starts
        self.assertIn("Copy link", page)
        self.assertIn("Copy message", page)
        self.assertIn("about 5 minutes", page)

    def test_logo_only_through_a_real_link(self):
        token = self.publish()
        self.db.upsert("cc_logos", {"client_id": self.cid, "content": b"\x89PNG fake", "mime": "image/png", "fetched_at": time.time()}, ["client_id"])
        with self.env():
            cb = self.client_browser()
            r = cb.get(f"/q/{token}/logo")
            self.assertEqual((r.status_code, r.mimetype), (200, "image/png"))
            self.assertEqual(cb.get("/q/" + "x" * 32 + "/logo").status_code, 404)


if __name__ == "__main__":
    unittest.main()
