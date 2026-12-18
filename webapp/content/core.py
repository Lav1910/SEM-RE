"""Content delivery module (change 100): blogs and Google Business Profile posts, from topic to checked live.

Shown in Keystone as Blog Studio (change 111). On wherever the Delivery Command Center is on; HBM_CONTENT=0 turns it off.
Roles: admin (the Delivery owners, COMMAND_CENTER_EMAILS), and AM / developer / client granted on the Team page.
Nothing here writes to ClickUp or to a client's website.
"""
import os
import re
import time

from aeo import kv
from webapp import db

STAGES = [("idea", "Idea"), ("draft", "Draft"), ("facts", "Facts check"), ("am_review", "AM review"),
          ("client_review", "Client review"), ("approved", "Approved"), ("ready", "Ready to post"), ("live", "Live"),
          ("checked", "Checked")]
STAGE_LABEL = dict(STAGES)
STAGE_INDEX = {k: i for i, (k, _) in enumerate(STAGES)}
KINDS = [("blog", "Blogs"), ("gbp_post", "GBP posts")]
KIND_LABEL = dict(KINDS)
KIND_ONE = {"blog": "Blog", "gbp_post": "GBP post"}
ROLES = [("am", "Account manager"), ("developer", "Developer"), ("client", "Client")]
ROLE_LABEL = {"admin": "Admin", **dict(ROLES)}
TIERS = ["Organic", "Growth", "Scale", "Internal"]
DEFAULT_POSTER = "cisco"  # Cisco posts by default (answer 5, 2026-12-18); changeable per client

SCHEMA = """
CREATE TABLE IF NOT EXISTS ct_members (
  id {pk}, user_id INTEGER NOT NULL, role TEXT NOT NULL, client_id INTEGER, person_id INTEGER,
  added_by TEXT, added_at {real} NOT NULL, UNIQUE (user_id, role, client_id)
);
CREATE TABLE IF NOT EXISTS ct_client_settings (
  client_id INTEGER PRIMARY KEY, client_reviews INTEGER NOT NULL DEFAULT 1, poster_person_id INTEGER,
  pilot INTEGER NOT NULL DEFAULT 0, updated_by TEXT, updated_at {real}
);
CREATE TABLE IF NOT EXISTS ct_items (
  id {pk}, client_id INTEGER NOT NULL, kind TEXT NOT NULL, month TEXT NOT NULL, slot INTEGER NOT NULL,
  due TEXT, stage TEXT NOT NULL DEFAULT 'idea', title TEXT, keyword TEXT, topic_id INTEGER, deliverable_id INTEGER,
  clickup_task_id TEXT, poster_person_id INTEGER, live_url TEXT, live_at {real}, checked_at {real}, check_note TEXT,
  created_by TEXT, created_at {real} NOT NULL, updated_at {real}, UNIQUE (client_id, kind, month, slot)
);
CREATE INDEX IF NOT EXISTS ct_items_client ON ct_items(client_id, month);
CREATE TABLE IF NOT EXISTS ct_versions (
  id {pk}, item_id INTEGER NOT NULL, n INTEGER NOT NULL, body TEXT, meta TEXT, source TEXT NOT NULL DEFAULT 'app',
  provider TEXT, model TEXT, facts TEXT, text_status TEXT, locked INTEGER NOT NULL DEFAULT 0,
  created_by TEXT, created_at {real} NOT NULL, UNIQUE (item_id, n)
);
CREATE TABLE IF NOT EXISTS ct_events (
  id {pk}, client_id INTEGER, item_id INTEGER, actor TEXT, role TEXT, action TEXT NOT NULL, detail TEXT, at {real} NOT NULL
);
CREATE INDEX IF NOT EXISTS ct_events_item ON ct_events(item_id);
CREATE TABLE IF NOT EXISTS ct_ai_calls (
  id {pk}, client_id INTEGER, item_id INTEGER, job TEXT NOT NULL, kind TEXT NOT NULL, provider TEXT NOT NULL, model TEXT,
  tokens_in INTEGER, tokens_out INTEGER, images INTEGER, cost REAL, cost_how TEXT, ok INTEGER NOT NULL, error TEXT,
  by_email TEXT, at {real} NOT NULL
);
CREATE INDEX IF NOT EXISTS ct_ai_client ON ct_ai_calls(client_id, at)
"""

_ready = False


def enabled():
    """Blog Studio is on wherever the Delivery Command Center is on; HBM_CONTENT=0 switches it off (change 111)."""
    v = os.environ.get("HBM_CONTENT", "").strip()
    if v:
        return v == "1"
    return os.environ.get("HBM_COMMAND_CENTER", "").strip() == "1"


def ensure():
    """The module's tables, created the first time the module is used (only when it's switched on)."""
    global _ready
    if not _ready:
        from . import facts, topics
        db.ensure_schema(SCHEMA)
        db.ensure_schema(facts.SCHEMA)
        db.ensure_schema(topics.SCHEMA)
        _add_column("ct_client_settings", "avoid_words", "TEXT")
        _ready = True


def _add_column(table, col, typ):
    """Columns added after a table first shipped (the module's own; Keystone's LATER_COLUMNS runs before these tables exist)."""
    if db.PG:
        db.x(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {typ}")
        return
    with db.connect() as c:
        if col not in {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")


def now():
    return time.time()


def tier(package):
    p = (package or "").lower()
    for t in TIERS:
        if t.lower() in p:
            return t
    return None


def log(action, client_id=None, item_id=None, actor=None, role=None, detail=None):
    """Audit log: every change, with who and when."""
    import json
    db.x("INSERT INTO ct_events (client_id, item_id, actor, role, action, detail, at) VALUES (?,?,?,?,?,?,?)",
         (client_id, item_id, actor, role, action, json.dumps(detail) if detail is not None else None, now()))


# ---------------------------------------------------------------- roles
def role_of(user):
    """('admin'|'am'|'developer'|'client'|None, membership rows). Admins are the Delivery owners."""
    if not enabled() or not user:
        return None, []
    from webapp.cc.core import can_edit
    if can_edit(user):
        return "admin", []
    ensure()
    rows = [dict(r) for r in db.q("SELECT * FROM ct_members WHERE user_id=?", (user["id"],))]
    for want in ("am", "developer", "client"):  # one person, one role; the strongest wins
        mine = [r for r in rows if r["role"] == want]
        if mine:
            return want, mine
    return None, []


def client_ids_for(role, members):
    """None = every client; otherwise the client ids this person may see."""
    if role in ("admin", "developer"):
        return None
    if role == "am":
        people = [m["person_id"] for m in members if m["person_id"]]
        if not people:
            return set()
        return {r["id"] for r in db.q(f"SELECT id FROM cc_clients WHERE am_id IN ({','.join('?' for _ in people)})", people)}
    if role == "client":
        return {m["client_id"] for m in members if m["client_id"]}
    return set()


# ---------------------------------------------------------------- settings
DEFAULT_SETTINGS = {
    # which provider does which job (change providers here; nothing else changes)
    "jobs": {"draft": "openai", "edit": "openai", "check": "openai", "topics": "openai", "research": "perplexity",
             "image": "openai", "alt_text": "openai", "classify": "openai"},
    # image generation starts off; an owner switches it on in AI models and costs (change 114). Off = the adapter refuses
    "images": {"enabled": False},
    "models": {"openai_text": os.environ.get("HBM_CT_OPENAI_TEXT_MODEL", os.environ.get("HBM_OPENAI_MODEL", "gpt-6-sol")),
               "openai_image": os.environ.get("HBM_CT_OPENAI_IMAGE_MODEL", "gpt-image-2"),
               "anthropic_text": os.environ.get("HBM_CT_ANTHROPIC_MODEL", "claude-opus-5-5"),
               "xai_text": os.environ.get("HBM_CT_XAI_MODEL", "grok-4"),
               "xai_image": os.environ.get("HBM_CT_XAI_IMAGE_MODEL", "grok-2-image"),
               "perplexity_effort": os.environ.get("HBM_PERPLEXITY_EFFORT", "low")},
    # monthly caps per client in US dollars (answer 8, 2026-12-18)
    "caps": {"text": 25.0, "image": 15.0},
    # US dollars per million tokens, used only when a provider doesn't return the cost itself. Estimates: edit them
    # when a provider changes prices. Perplexity returns its own cost.
    "prices": {"openai_text_in": 2.5, "openai_text_out": 10.0, "openai_image_in": 5.0, "openai_image_out": 40.0,
               "openai_image_each": 0.07, "anthropic_text_in": 5.0, "anthropic_text_out": 25.0, "xai_text_in": 3.0,
               "xai_text_out": 15.0, "xai_image_each": 0.07},
    "rules": {"status": "draft", "approved_by": None, "approved_at": None, "sha": None},
}


def settings():
    s = kv.get("ct_settings", {}) or {}
    out = {}
    for k, v in DEFAULT_SETTINGS.items():
        out[k] = {**v, **(s.get(k) or {})} if isinstance(v, dict) else s.get(k, v)
    return out


def save_settings(part, values):
    def upd(cur):
        cur = dict(cur or {})
        cur[part] = {**(cur.get(part) or {}), **values}
        return cur
    kv.update("ct_settings", upd, {})


def client_settings(client_ids=None):
    """{client_id: {client_reviews, poster_person_id, pilot}} with defaults for clients never set."""
    ensure()
    rows = {r["client_id"]: dict(r) for r in db.q("SELECT * FROM ct_client_settings")}
    poster = default_poster_id()
    ids = client_ids if client_ids is not None else [r["id"] for r in db.q("SELECT id FROM cc_clients")]
    out = {}
    for cid in ids:
        r = rows.get(cid) or {}
        out[cid] = {"client_reviews": bool(r.get("client_reviews", 1)), "poster_person_id": r.get("poster_person_id") or poster,
                    "poster_is_default": not r.get("poster_person_id"), "pilot": bool(r.get("pilot", 0)),
                    "avoid_words": avoid_list(r.get("avoid_words"))}
    return out


def default_poster_id():
    for r in db.q("SELECT id, name FROM cc_people WHERE active=1"):
        if re.match(DEFAULT_POSTER, (r["name"] or "").strip(), re.I):
            return r["id"]
    return None


def avoid_list(text):
    """The client's own words to avoid: a comma-separated setting. Any of them in a draft blocks approval."""
    return [w.strip() for w in (text or "").split(",") if w.strip()]
