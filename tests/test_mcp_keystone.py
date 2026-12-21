"""Change 120: Keystone in the AI connection: who sees the tools, reads, and changes under the app's own rules."""
import os
import time
import unittest
from unittest import mock

from tests.test_mcp import Base

OWNER = "mcboss@homebuildermarketers.com"


class Keystone(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        db = cls.db
        if not db.q("SELECT 1 FROM users WHERE email='mcview@homebuildermarketers.com'", one=True):
            db.x("INSERT INTO users (email, name, password_hash, is_admin, role, created_at) VALUES (?,?,?,?,?,?)",
                 ("mcview@homebuildermarketers.com", "mcview", "!", 1, "admin", time.time()))
        db.x("UPDATE users SET cc_access=1 WHERE email='mcview@homebuildermarketers.com'")
        cls.ids["mcview"] = db.q("SELECT id FROM users WHERE email='mcview@homebuildermarketers.com'", one=True)["id"]
        have = db.q("SELECT id FROM cc_clients WHERE domain='agenttest.example'", one=True)
        cls.cid = have["id"] if have else db.x("INSERT INTO cc_clients (name, domain, package, status, created_at) VALUES (?,?,?,?,?)",
                                               ("Agent Test Builders", "agenttest.example", "Growth", "active", time.time()))
        db.x("DELETE FROM cc_tasks WHERE task_id='agt1'")
        db.x("""INSERT INTO cc_tasks (task_id, client_id, list_id, list_name, name, status, status_type, assignees, tags, fetched_at)
                VALUES ('agt1', ?, 'L1', 'Agent SEO', 'Blogs (2) - Agent Test', 'to do', 'open', '[]', '["seo"]', ?)""", (cls.cid, time.time()))

    def env(self):
        return mock.patch.dict(os.environ, {"HBM_COMMAND_CENTER": "1", "COMMAND_CENTER_EMAILS": OWNER})

    def names(self, tok):
        return {t["name"] for t in self.rpc(tok, "tools/list").get_json()["result"]["tools"]}

    def test_only_people_with_keystone_access_see_its_tools(self):
        with self.env():
            self.assertIn("campaigns_update_task", self.names(self.pat("mcboss")))
            self.assertIn("keystone_client", self.names(self.pat("mcview")))
            rep = self.pat("mcrep")
            self.assertNotIn("keystone_clients", self.names(rep))
            self.assertIn("list_audits", self.names(rep))
            res, _ = self.call(rep, "keystone_clients")
            self.assertTrue(res["isError"])

    def test_reads_clients_and_tasks(self):
        with self.env():
            tok = self.pat("mcview")
            res, data = self.call(tok, "keystone_clients", query="agent test")
            self.assertFalse(res["isError"], res)
            self.assertEqual(data["clients"][0]["name"], "Agent Test Builders")
            res, data = self.call(tok, "keystone_client", client="agenttest.example")
            self.assertFalse(res["isError"], res)
            self.assertEqual(data["id"], self.cid)
            self.assertTrue(any(s["key"] == "gsc" for s in data["sources"]))
            res, data = self.call(tok, "campaigns_tasks", client=str(self.cid))
            self.assertFalse(res["isError"], res)
            self.assertEqual(data["tasks"][0]["task_id"], "agt1")

    def test_changes_need_an_owner_and_go_through_the_write_rules(self):
        from webapp.cc import seo
        with self.env():
            res, _ = self.call(self.pat("mcview"), "campaigns_update_task", task_id="agt1", status="in progress")
            self.assertTrue(res["isError"])
            self.assertIn("Delivery owners", res["content"][0]["text"])
            boss = self.pat("mcboss")
            with mock.patch.object(seo, "set_status") as st, mock.patch.object(seo, "set_priority") as pr:
                res, data = self.call(boss, "campaigns_update_task", task_id="agt1", status="in progress", priority="high")
            self.assertFalse(res["isError"], res)
            st.assert_called_once_with("agt1", "in progress", OWNER)
            pr.assert_called_once()
            self.assertEqual(data["changed"], ["status", "priority"])
            with mock.patch.object(seo, "set_status", side_effect=seo.WriteRefused("Write-back to ClickUp is switched off.")):
                res, _ = self.call(boss, "campaigns_update_task", task_id="agt1", status="done")
            self.assertTrue(res["isError"])
            self.assertIn("switched off", res["content"][0]["text"])
            log = self.db.q("SELECT tool, ok FROM agent_log ORDER BY t DESC LIMIT 1", one=True)
            self.assertEqual((log["tool"], log["ok"]), ("campaigns_update_task", 0))

    def test_questionnaire_start_without_running(self):
        with self.env():
            boss = self.pat("mcboss")
            with mock.patch("aeo.site._validated", return_value={"city": "Austin", "state": "Texas", "state_code": "TX", "country": "US"}):
                res, data = self.call(boss, "questionnaire_start", client=str(self.cid), city="Austin", state="Texas",
                                      services=["custom homes"], run=False)
            self.assertFalse(res["isError"], res)
            res, data = self.call(boss, "questionnaire", form_id=data["form_id"])
            self.assertFalse(res["isError"], res)
            self.assertEqual(data["inputs"]["services"], ["custom homes"])

    def test_publishing_live_needs_confirm_and_an_admin(self):
        with self.env(), mock.patch.dict(os.environ, {"HBM_CONTENT": "1"}):
            res, _ = self.call(self.pat("mcboss"), "blog_publish_live", item_id=1, confirm=False)
            self.assertTrue(res["isError"])
            self.assertIn("confirm=true", res["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()


class EveryReadTool(Keystone):
    test_only_people_with_keystone_access_see_its_tools = test_reads_clients_and_tasks = None
    test_changes_need_an_owner_and_go_through_the_write_rules = test_questionnaire_start_without_running = None
    test_publishing_live_needs_confirm_and_an_admin = None

    def test_every_read_tool_answers(self):
        from webapp.cc import qn_views
        with self.env(), mock.patch.dict(os.environ, {"HBM_CONTENT": "1"}), mock.patch.object(qn_views, "_kick"):
            boss = self.pat("mcboss")
            for tool, args in (("keystone_sync", {"client": str(self.cid), "sources": ["wordpress"]}), ("questionnaires", {}),
                               ("blog_clients", {}), ("blog_client", {"client": str(self.cid)})):
                res, data = self.call(boss, tool, **args)
                self.assertFalse(res["isError"], (tool, res["content"][0]["text"]))
            res, _ = self.call(boss, "blog_item", item_id=999999)
            self.assertIn("No blog item", res["content"][0]["text"])
