"""Change 106: client form themes. The reports below are what api/theme-extract.js read from three real client homepages
(18 Dec 2026), trimmed to the fields that matter. Reading a site is mocked; nothing here opens a browser."""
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

from webapp.cc import theme as T  # noqa: E402  (change 106: questionnaire form themes; tests/test_theme.py is the app look switch)

CONRAD = {"url": "https://conradandconrad.com/", "body": {"bg": "rgb(255, 255, 255)", "color": "rgb(51, 51, 51)", "font": "Urbanist"},
          "header": {"bg": "rgba(0, 0, 0, 0)"},
          "buttons": [{"bg": "rgb(176, 137, 79)", "area": 94608, "in_header": True, "radius": "0px", "transform": "uppercase", "font": "Urbanist"},
                      {"bg": "rgba(0, 0, 0, 0)", "area": 25568}, {"bg": "rgb(245, 243, 239)", "area": 12696}],
          "headings": [{"color": "rgb(255, 255, 255)", "font": "Urbanist", "weight": "500"}, {"color": "rgb(51, 51, 51)", "font": "Urbanist", "weight": "300"},
                       {"color": "rgb(21, 42, 52)", "font": "Urbanist", "weight": "600"}],
          "links": [{"color": "rgb(204, 51, 102)"}, {"color": "rgb(176, 137, 79)"}],
          "sections": [{"bg": "rgb(245, 243, 239)", "area": 5334594}, {"bg": "rgb(12, 34, 48)", "area": 5261234}, {"bg": "rgb(255, 255, 255)", "area": 1471973}]}
ANDERSON = {"url": "https://anderson-construction.info/", "body": {"bg": "rgb(240, 238, 233)", "color": "rgb(73, 67, 60)", "font": "Archivo"},
            "header": {"bg": "rgb(36, 32, 33)"},
            "buttons": [{"bg": "rgba(0, 0, 0, 0)", "area": 30669}, {"bg": "rgba(255, 255, 255, 0.1)", "area": 24247, "in_header": True},
                        {"bg": "rgb(236, 170, 74)", "area": 12461, "radius": "0px", "transform": "uppercase"}, {"bg": "rgb(236, 170, 74)", "area": 3200}],
            "headings": [{"color": "rgb(255, 253, 247)", "font": "Archivo", "weight": "500"}, {"color": "rgb(26, 26, 26)", "font": "Archivo", "weight": "600"}],
            "links": [{"color": "rgb(36, 32, 33)"}], "sections": [{"bg": "rgb(36, 32, 33)", "area": 9000000}, {"bg": "rgb(255, 253, 247)", "area": 4000000}]}
CROCKETT = {"url": "https://crockettconstructioncorp.com/", "body": {"bg": "rgb(255, 255, 255)", "color": "rgb(110, 110, 110)", "font": "Urbanist"},
            "header": {"bg": "rgba(230, 230, 230, 0.61)"},
            "buttons": [{"bg": "rgb(188, 47, 47)", "area": 49403, "radius": "0px"}, {"bg": "rgba(188, 47, 47, 0)", "area": 13075},
                        {"bg": "rgb(255, 255, 255)", "area": 12751}, {"bg": "rgba(97, 206, 112, 0)", "area": 8352}],
            "headings": [{"color": "rgb(94, 94, 94)", "font": "Urbanist", "weight": "500"}, {"color": "rgb(35, 35, 35)", "font": "Urbanist", "weight": "500"}],
            "links": [{"color": "rgb(0, 0, 0)"}, {"color": "rgb(84, 89, 95)"}, {"color": "rgb(188, 47, 47)"}], "sections": []}


def c(t, a, b):
    return T.contrast(T.parse(t[a]), T.parse(t[b]))


class Picking(unittest.TestCase):
    def readable(self, t):
        self.assertGreaterEqual(c(t, "on_primary", "primary"), 4.5)
        self.assertGreaterEqual(c(t, "on_deep", "deep"), 4.5)
        self.assertGreaterEqual(c(t, "ink", "bg"), 7.0)
        self.assertGreaterEqual(c(t, "link", "bg"), 4.5)
        self.assertGreaterEqual(c(t, "muted", "bg"), 4.5)

    def test_conrad_gold_navy_cream(self):
        t = T.pick(CONRAD)
        self.assertEqual((t["primary"], t["deep"], t["bg"], t["font_head"]), ("#B0894F", "#0C2230", "#F5F3EF", "Urbanist"))
        self.assertEqual(t["on_primary"], "#161C20")  # white on that gold is 3:1, so the text goes dark
        self.readable(t)

    def test_anderson_amber_not_mistaken_for_a_framework_colour(self):
        t = T.pick(ANDERSON)
        self.assertEqual((t["primary"], t["deep"], t["font_body"]), ("#ECAA4A", "#242021", "Archivo"))
        self.assertTrue(t["btn_upper"])
        self.readable(t)

    def test_crockett_red_and_builder_defaults_ignored(self):
        t = T.pick(CROCKETT)
        self.assertEqual(t["primary"], "#BC2F2F")
        self.assertEqual(t["deep"], "#232323")  # no dark area on the site: its darkest heading
        self.assertEqual(t["ink"], "#232323")
        self.readable(t)

    def test_noise_and_fallbacks(self):
        r = {"buttons": [{"bg": "#6EC1E4", "area": 99999}, {"bg": "#4285F4", "area": 99999}], "links": [{"color": "#CC3366"}],
             "headings": [{"color": "#111111"}], "body": {"font": "Proxima Nova"}}
        t = T.pick(r)
        self.assertEqual(t["primary"], "#111111")  # Elementor, Google and Hello-theme colours are tools, not the brand
        self.assertEqual(t["font_body"], "Montserrat")
        self.assertTrue(any("Proxima Nova" in n for n in t["notes"]))
        self.assertEqual(T.pick({})["primary"], "#0A686A")  # nothing at all: Keystone's default

    def test_team_edits_stay_readable(self):
        t = T.finish({**T.DEFAULT, "primary": "#FFE14D", "deep": "#F0F0F0", "ink": "#999999", "bg": "#FFFFFF"})
        self.readable(t)
        self.assertEqual(t["on_primary"], "#161C20")
        self.assertEqual(T.fonts_url({"font_head": "Playfair Display", "font_body": "Lato"}),
                         "https://fonts.googleapis.com/css2?family=Playfair+Display:wght@400;500;600;700&family=Lato:wght@400;500;600;700&display=swap")


class Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from webapp import app as appmod, db
        cls.app, cls.db = appmod.app, db
        appmod.app.config["TESTING"] = True
        db.init()
        for email in ("thboss@homebuildermarketers.com", "thview@homebuildermarketers.com"):
            if not db.q("SELECT 1 FROM users WHERE email=?", (email,), one=True):
                db.x("INSERT INTO users (email, name, password_hash, is_admin, role, created_at) VALUES (?,?,?,?,?,?)",
                     (email, email.split("@")[0].title(), "!", 1, "admin", time.time()))
        cls.ids = {r["email"]: r["id"] for r in db.q("SELECT id, email FROM users WHERE email LIKE 'th%@homebuildermarketers.com'")}
        db.x("UPDATE users SET cc_access=1 WHERE email='thview@homebuildermarketers.com'")
        cls.cid = db.x("INSERT INTO cc_clients (name, domain, package, status, created_at) VALUES (?,?,?,?,?)",
                       ("Gold Test Co", "conradandconrad.com", "Growth", "active", time.time()))

    def env(self):
        return mock.patch.dict(os.environ, {"HBM_COMMAND_CENTER": "1", "COMMAND_CENTER_EMAILS": "thboss@homebuildermarketers.com"})

    def client(self, who):
        cl = self.app.test_client()
        with cl.session_transaction() as s:
            s["uid"], s["csrf"] = self.ids[who], "t"
        return cl

    def test_read_adjust_and_preview(self):
        with self.env(), mock.patch.object(T, "read_site", return_value=CONRAD):
            self.client("thview@homebuildermarketers.com").post(f"/delivery/questionnaires/client/{self.cid}/theme", data={"csrf": "t", "act": "read"})
            self.assertIsNone(T.get(self.cid))  # viewers can't
            self.client("thboss@homebuildermarketers.com").post(f"/delivery/questionnaires/client/{self.cid}/theme", data={"csrf": "t", "act": "read"})
        self.assertEqual(T.theme_for(self.cid)["primary"], "#B0894F")
        with self.env():
            self.client("thboss@homebuildermarketers.com").post(f"/delivery/questionnaires/client/{self.cid}/theme", data={
                "csrf": "t", "act": "save", "primary": "#1F6F8B", "deep": "#0C2230", "ink": "#222222", "bg": "#FFFFFF",
                "font_head": "Playfair Display", "font_body": "Lato", "radius": "6"})
            t = T.theme_for(self.cid)
            self.assertEqual((t["primary"], t["font_head"], t["radius"], t["edited"]), ("#1F6F8B", "Playfair Display", 6, True))
            page = self.client("thview@homebuildermarketers.com").get(f"/delivery/questionnaires/client/{self.cid}/preview").get_data(as_text=True)
            self.assertIn("--q-primary:#1F6F8B", page.replace(" ", ""))
            self.assertIn("Playfair+Display", page)
            self.assertIn('name="robots" content="noindex', page)
            page = self.client("thview@homebuildermarketers.com").get(f"/delivery/questionnaires/client/{self.cid}").get_data(as_text=True)
            self.assertIn("Form theme", page)

    def test_reading_needs_live(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VERCEL", None)
            os.environ.pop("THEME_SERVICE_URL", None)
            with mock.patch("aeo.netsafe.check", return_value=True):
                with self.assertRaises(T.Unavailable):
                    T.read_site("conradandconrad.com")


if __name__ == "__main__":
    unittest.main()
