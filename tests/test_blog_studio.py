"""Blog Studio phases 2-5 (change 112): topic evidence, finalising, images and WordPress publishing."""
import unittest

from webapp.content import topics as T


class Planned(unittest.TestCase):
    def test_a_topic_already_planned_in_clickup_is_flagged(self):
        tasks = [{"name": "Blog: Deck permits in Denver explained", "url": "u"}, {"name": "Blog: kitchen remodel costs", "url": "v"}]
        self.assertEqual(len(T.planned_clash("deck permits denver", tasks)), 1)
        self.assertEqual(T.planned_clash("basement waterproofing", tasks), [])


if __name__ == "__main__":
    unittest.main()


import json as _json
import time as _time
from unittest import mock as _mock

from tests.test_content_phase2 import WithApp


class Publishing(WithApp):
    def _item(self, status="pass"):
        from webapp.content import publish as P
        P.ensure()
        db = self.db
        iid = db.x("INSERT INTO ct_items (client_id, kind, month, slot, stage, title, keyword, created_at) VALUES (?,?,?,?,?,?,?,?)",
                   (self.cid, "blog", "2026-12", int(_time.time() * 1000) % 100000, "facts", "Deck permits", "deck permits", _time.time()))
        body = {"title": "Deck permits", "meta_description": "What a deck permit needs.", "body_markdown": "## Answer\n\nText."}
        db.x("INSERT INTO ct_versions (item_id, n, body, meta, source, facts, text_status, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
             (iid, 1, _json.dumps(body), "{}", "app", "{}", status, "t", _time.time()))
        return iid

    def test_finalise_needs_checks_slug_and_a_featured_image_with_alt(self):
        iid = self._item()
        with self.env():
            boss = self.client("p2boss")
            boss.post(f"/content/items/{iid}/finalise", data={"csrf": "t"})
            self.assertIsNone(self.db.q("SELECT finalised_n FROM ct_items WHERE id=?", (iid,), one=True)["finalised_n"])
            boss.post(f"/content/items/{iid}/media", data={"csrf": "t", "source": "url", "url": "https://fact.example/deck.jpg", "role": "featured", "alt": "A deck"})
            boss.post(f"/content/items/{iid}/finalise", data={"csrf": "t"})
            r = self.db.q("SELECT slug, finalised_n, finalised_by, stage FROM ct_items WHERE id=?", (iid,), one=True)
            self.assertEqual((r["slug"], r["finalised_n"], r["stage"]), ("deck-permits", 1, "approved"))
            page = boss.get(f"/content/items/{iid}").get_data(as_text=True)
            self.assertIn("Finalised", page)
            pv = boss.get(f"/content/items/{iid}/preview").get_data(as_text=True)
            self.assertIn("Deck permits", pv)
            self.assertIn("Not published", pv)
            self.assertIn(f"/content/media/", pv)
            self.assertIn("Publish to the website", page)

    def test_failing_checks_block_finalising(self):
        iid = self._item(status="fail")
        with self.env():
            self.client("p2boss").post(f"/content/items/{iid}/edit", data={"csrf": "t", "slug": "x", "only": "slug"})
            self.client("p2boss").post(f"/content/items/{iid}/media", data={"csrf": "t", "source": "url", "url": "https://fact.example/a.jpg", "role": "featured", "alt": "a"})
            self.client("p2boss").post(f"/content/items/{iid}/finalise", data={"csrf": "t"})
            self.assertIsNone(self.db.q("SELECT finalised_n FROM ct_items WHERE id=?", (iid,), one=True)["finalised_n"])

    def test_wordpress_password_is_encrypted_and_publishing_needs_a_second_owner(self):
        from webapp.content import publish as P
        calls = []

        def fake(conn, method, path, body=None, raw=None, headers=None, timeout=60):
            calls.append((method, path, body))
            if path.startswith("/users/me"):
                return {"name": "Keystone", "capabilities": {"publish_posts": True}}
            if path.startswith("/posts"):
                return {"id": 77, "link": "https://fact.example/deck-permits/"}
            return {}
        iid = self._item()
        with self.env(), _mock.patch.object(P, "_wp_request", side_effect=fake), \
                _mock.patch("webapp.cc.sources.wordpress.check_live", return_value={"ok": True, "note": "200, indexable"}):
            boss = self.client("p2boss")
            boss.post(f"/content/clients/{self.cid}/wordpress", data={"csrf": "t", "site_url": "https://fact.example", "username": "kw", "app_password": "abcd efgh ijkl"})
            row = self.db.q("SELECT secret FROM ct_wp WHERE client_id=?", (self.cid,), one=True)
            self.assertNotIn("abcd", row["secret"])
            self.assertFalse(self.db.q("SELECT 1 FROM ct_events WHERE detail LIKE '%abcd%'", one=True))
            self.assertEqual(self.client("p2am").post(f"/content/clients/{self.cid}/wordpress", data={"csrf": "t", "action": "remove"}).status_code, 404)
            boss.post(f"/content/items/{iid}/edit", data={"csrf": "t", "slug": "deck-permits", "only": "slug"})
            boss.post(f"/content/items/{iid}/media", data={"csrf": "t", "source": "url", "url": "https://fact.example/d.jpg", "role": "featured", "alt": "A deck"})
            boss.post(f"/content/items/{iid}/finalise", data={"csrf": "t"})
            with _mock.patch.object(P, "media_bytes", return_value=(b"img", "image/jpeg")):
                boss.post(f"/content/items/{iid}/push", data={"csrf": "t"})
            r = self.db.q("SELECT wp_post_id, wp_status FROM ct_items WHERE id=?", (iid,), one=True)
            self.assertEqual((r["wp_post_id"], r["wp_status"]), (77, "draft"))
            self.assertTrue(any(p == "/posts" and b["status"] == "draft" for _, p, b in calls))
            boss.post(f"/content/items/{iid}/publish", data={"csrf": "t", "confirm": "yes"})  # same person who finalised
            self.assertEqual(self.db.q("SELECT wp_status FROM ct_items WHERE id=?", (iid,), one=True)["wp_status"], "draft")
            self.assertEqual(self.client("p2am").post(f"/content/items/{iid}/publish", data={"csrf": "t", "confirm": "yes"}).status_code, 404)


class CallToAction(unittest.TestCase):
    def test_markdown_link_becomes_a_link_and_goes_to_wordpress(self):
        from webapp.content import publish as P
        body = {"body_markdown": "## A\n\nText.", "cta": "Use the [contact page](https://example.com/contact/) to ask.", "faq": []}
        self.assertIn('href="https://example.com/contact/"', P.cta_html(body))
        self.assertNotIn("](", P.cta_html(body))
        self.assertIn("contact page</a>", P.post_html(body))
        self.assertNotIn("contact page", P.post_html(body, cta=False))
        self.assertNotIn("nofollow", P.post_html({"body_markdown": "See [our services](https://example.com/services/).", "cta": "x"}))
