"""SEO tasks (change 101): an SEO-only ClickUp inside Delivery.

What counts as SEO, per client:
- a list whose name says SEO (or content, blog, GBP, local, technical, on-page, links, citations, AEO, keywords,
  reporting) counts; website, ads, GHL/CRM, social, creative, design, video and email lists don't. A list whose name
  says SEO always counts, even "SEO website fixes".
- an owner can switch any list on or off for a client, and any single task on or off. A task tagged "seo" in ClickUp
  always counts.

Write-back (status, start/due dates, assignees, priority, tags, comments, new tasks) goes to ClickUp through clickup_write, only when:
- the person is a Delivery owner (viewers can look and refresh), and
- the write-back switch allows it: "off", "test" (only the chosen test list), or "on" (any SEO task of a linked client).
Every attempt is logged with who, what and the result. ClickUp shows the change as the API token's owner, so a comment
always starts with "Posted from Keystone by <name>".

Keeping in step with ClickUp: a client's tasks are read again when the page is opened and they're over 2 minutes old
(plus a Refresh button). Live updates (a ClickUp webhook) can be switched on by an owner on the settings page; each
ClickUp change then updates the task here within seconds.
"""
import datetime
import urllib.parse
import hashlib
import hmac
import json
import re

from aeo import kv
from webapp import db

from . import data
from .core import now
from .sources import clickup, clickup_write

FRESH_SECONDS = 120
FRESH_LIVE_SECONDS = 30 * 60
SEO_YES = re.compile(r"\b(seo|content|blogs?|gbp|gmb|google business|business profile|local|technical|on[- ]?page|off[- ]?page|"
                     r"links?|backlinks?|link building|citations?|aeo|geo|ai visibility|keywords?|reports?|reporting|schema)\b", re.I)
SEO_ALWAYS = re.compile(r"\bseo\b", re.I)
SEO_NO = re.compile(r"\b(website|web ?dev|development|ads?|ppc|google ads|meta|facebook|ghl|gohighlevel|crm|social|creative|"
                    r"design|video|photos?|email|branding|print)\b", re.I)
TYPE_ORDER = {"open": 0, "custom": 1, "unstarted": 1, "active": 1, "done": 2, "closed": 3}
MODES = [("off", "Off: nothing is written to ClickUp"), ("test", "Test list only"), ("on", "On: SEO tasks of every linked client")]


class WriteRefused(Exception):
    pass


# ---------------------------------------------------------------- what counts as SEO
def list_auto(name):
    """True / False / None (can't tell) from a list's name."""
    n = name or ""
    if SEO_ALWAYS.search(n):
        return True
    if SEO_NO.search(n):
        return False
    if SEO_YES.search(n):
        return True
    return None


def list_is_seo(row):
    if row.get("seo") is not None:
        return bool(row["seo"])
    return bool(list_auto(row.get("name")))


def task_is_seo(t, list_seo, overrides):
    o = overrides.get(t["task_id"])
    if o is not None:
        return bool(o)
    tags = [x.lower() for x in _json(t.get("tags"), [])]
    return "seo" in tags or bool(list_seo.get(t.get("list_id")))


def _json(v, default):
    try:
        return json.loads(v) if v else default
    except (ValueError, TypeError):
        return default


# ---------------------------------------------------------------- settings
def settings():
    s = kv.get("cc_seo_settings", {}) or {}
    return {"write_mode": s.get("write_mode", "test"), "test_list": s.get("test_list"), "set_by": s.get("set_by"), "set_at": s.get("set_at")}


def save_settings(by, **vals):
    def upd(cur):
        cur = dict(cur or {})
        cur.update(vals)
        cur.update(set_by=by, set_at=now())
        return cur
    kv.update("cc_seo_settings", upd, {})


def team():
    return kv.get("cc_clickup_team", None)


def folder_url(folder_id):
    t = team()
    return f"https://app.clickup.com/{t}/v/f/{folder_id}" if t and folder_id else None


def members(refresh=False):
    """ClickUp workspace members for the assignee picker (cached for a day)."""
    cached = kv.get("cc_clickup_members", None)
    if cached and not refresh and now() - cached.get("at", 0) < 86400:
        return cached["members"]
    try:
        m = clickup.members()
    except (clickup.ClickUpError, clickup.NotConnected):
        return (cached or {}).get("members") or []
    kv.update("cc_clickup_members", lambda _: {"at": now(), "members": m}, None)
    return m


# ---------------------------------------------------------------- reading what's stored
TASK_COLS = ("task_id, client_id, list_id, list_name, name, parent, status, status_type, status_color, assignees, due, start, "
             "priority, tags, url, date_updated, date_closed, orderindex")


def clients_overview():
    """Every active client with a ClickUp folder (or not), and its SEO task counts."""
    clients = [dict(r) for r in db.q("SELECT id, name, domain, package, am_id, clickup_folder, clickup_space FROM cc_clients WHERE status='active' ORDER BY LOWER(name)")]
    lists = {}
    for r in db.q("SELECT * FROM cc_lists"):
        lists.setdefault(r["client_id"], []).append(dict(r))
    overrides = {r["task_id"]: r["seo"] for r in db.q("SELECT task_id, seo FROM cc_task_seo")}
    tasks = {}
    for r in db.q(f"SELECT {TASK_COLS}, fetched_at FROM cc_tasks"):
        tasks.setdefault(r["client_id"], []).append(dict(r))
    done = {r["client_id"]: r["last_ok"] for r in db.q("SELECT client_id, last_ok FROM cc_sources WHERE source='clickup'")}
    t0 = now()
    week = t0 + 7 * 86400
    out = []
    for c in clients:
        ls = lists.get(c["id"], [])
        seo_lists = {l["list_id"]: True for l in ls if list_is_seo(l)}
        ts = [t for t in tasks.get(c["id"], []) if task_is_seo(t, seo_lists, overrides)]
        open_ = [t for t in ts if t["status_type"] != "closed"]
        c.update(lists_seo=len(seo_lists), lists_total=len(ls), open=len(open_),
                 overdue=sum(1 for t in open_ if t["due"] and t["due"] < t0),
                 week=sum(1 for t in open_ if t["due"] and t0 <= t["due"] <= week),
                 review=sum(1 for t in open_ if re.search(r"review|approval|waiting|blocked", t["status"] or "", re.I)),
                 synced=done.get(c["id"]) or (max((t["fetched_at"] or 0 for t in tasks.get(c["id"], [])), default=None) if tasks.get(c["id"]) else None))
        out.append(c)
    return out


# ---------------------------------------------------------------- task types (change 103)
# First match wins, so the specific kinds come before the broad ones ("Review replies" is GBP work, not a review step;
# "Upload & Technical Setup" is technical even under a blog). Read from the task's name, then its parent's, then its list's.
TASK_TYPES = [
    ("general", "General SEO", r"monthly seo deliverables|seo work bundle|^seo\s*#?\d*$|game plan"),
    ("aeo", "AI search", r"\baeo\b|\bgeo\b|ai (search|overview|mode|visibility)|chatgpt|perplexity|\bllm|answer engine"),
    ("local", "Local & GBP", r"\bgmb\b|\bgbp\b|google business|business profile|review (replies|requests|responses?)|\breviews\b|google review|"
                             r"\bnap\b|citation|local pack|maps? (rank|pack)|bing places|apple (business|maps)"),
    ("links", "Links", r"link ?building|backlink|outreach|guest post|\bpr\b|digital pr|press release|directory|directories|haro|mentions?\b"),
    ("technical", "Technical", r"technical|\baudit\b|schema|index|sitemap|speed|core web vitals|redirect|robots|crawl|on-?page|"
                               r"rank ?math|\bmeta\b|title tags?|canonical|broken|404|\bfix(es)?\b|upload|implementation|implement|"
                               r"\bssl\b|https|mobile|alt text|internal link"),
    ("tracking", "Tracking & reporting", r"report|tracking|\btrack\b|\bga4?\b|ga#|gtag|\bgtm\b|tag manager|search console|\bgsc\b|analytics|"
                                          r"bing webmaster|conversion|calls and forms|\bleads?\b|se ranking|rank(ing)? track|\butm\b|\bkpi|"
                                          r"dashboard|clarity|call ?rail|document findings"),
    ("strategy", "Keywords & strategy", r"keyword|competit|cosmo|strategy|planning|\bplan\b|research|gap analysis|topic|"
                                       r"content order|roadmap|serp"),
    ("access", "Access & setup", r"\baccess\b|onboarding|confirm full access|general information|client portal|add client to|"
                                 r"set ?up account|login"),
    ("review", "Review & QA", r"\bqa\b|approval|approve|final review|content review|\breview\b|check\b|posted\??$|content score"),
    ("content", "Content", r"blog|content|\bpages?\b|article|writ(e|ing|ten)|case stud|project page|\bfaq|copy|ebook|"
                           r"home ?page|about us|contact us|services?\b|service area|gallery|portfolio|careers|our process|"
                           r"refresh|thumbnail|landing|location|city|photos?|video"),
]
_TYPE_RX = [(k, re.compile(rx, re.I)) for k, _, rx in TASK_TYPES]
TYPE_LABELS = {k: lab for k, lab, _ in TASK_TYPES}


def _type_of(text):
    for k, rx in _TYPE_RX:
        if text and rx.search(text):
            return k
    return None


def task_type(name, parent_name=None, list_name=None, tags=()):
    """The kind of SEO work a task is (a key of TYPE_LABELS). Tags win (a ClickUp tag named like a type), then the
    task's own name, then its parent task's, then its list's ("Written Content" lists are content); otherwise general."""
    for g in tags or ():
        k = _type_of(str(g))
        if k:
            return k
    return _type_of(name) or _type_of(parent_name) or _type_of(_strip_client(list_name)) or "general"


def _strip_client(list_name):
    """'Anderson SEO New' -> 'SEO New': a client's name in the list name shouldn't decide the type."""
    return re.sub(r"^\S+\s+", "", list_name or "")


def board(cid):
    """One client's SEO work, shaped for the list and board views."""
    ls = [dict(r) for r in db.q("SELECT * FROM cc_lists WHERE client_id=? ORDER BY LOWER(name)", (cid,))]
    for l in ls:
        l["auto"] = list_auto(l["name"])
        l["is_seo"] = list_is_seo(l)
        l["statuses_j"] = _json(l.get("statuses"), [])
    seo_ids = {l["list_id"]: True for l in ls if l["is_seo"]}
    overrides = {r["task_id"]: r["seo"] for r in db.q("SELECT task_id, seo FROM cc_task_seo WHERE task_id IN (SELECT task_id FROM cc_tasks WHERE client_id=?)", (cid,))}
    people = {r["id"]: dict(r) for r in db.q("SELECT id, name, clickup_id FROM cc_people")}
    rows = [dict(r) for r in db.q(f"SELECT {TASK_COLS}, fetched_at FROM cc_tasks WHERE client_id=?", (cid,))]
    t0 = now()
    tasks, hidden = [], 0
    names = {r["task_id"]: r["name"] for r in rows}
    for t in rows:
        t["is_seo"] = task_is_seo(t, seo_ids, overrides)
        t["override"] = overrides.get(t["task_id"])
        if not t["is_seo"]:
            hidden += 1
            continue
        t["tags_j"] = _json(t["tags"], [])
        t["people"] = [{"id": p.get("id"), "name": p.get("name") or (people.get(p.get("id")) or {}).get("name") or "",
                        "clickup_id": (people.get(p.get("id")) or {}).get("clickup_id")} for p in _json(t["assignees"], [])]
        t["late"] = bool(t["due"] and t["due"] < t0 and t["status_type"] != "closed")
        t["parent_name"] = names.get(t["parent"]) if t["parent"] else None
        t["type"] = task_type(t["name"], t["parent_name"], t["list_name"], t["tags_j"])
        tasks.append(t)
    # when the last full read of the folder finished (tasks carry the time it started, and a big folder can take minutes)
    src = db.q("SELECT last_ok FROM cc_sources WHERE client_id=? AND source='clickup'", (cid,), one=True)
    fetched = (src and src["last_ok"]) or (max((t["fetched_at"] or 0 for t in rows), default=None) if rows else None)
    # statuses in ClickUp's order: the list's own (once read), otherwise the ones its tasks use
    for l in ls:
        if not l["statuses_j"]:
            seen = {}
            for t in tasks:
                if t["list_id"] == l["list_id"] and t["status"] and t["status"] not in seen:
                    seen[t["status"]] = {"status": t["status"], "type": t["status_type"], "color": t["status_color"]}
            l["statuses_j"] = sorted(seen.values(), key=lambda s: (TYPE_ORDER.get(s["type"] or "", 1), s["status"] or ""))
    order = {}
    for l in ls:
        for i, s in enumerate(l["statuses_j"]):
            key = (s.get("status") or "").lower()
            order.setdefault(key, (TYPE_ORDER.get(s.get("type") or "", 1), i, s))
    statuses = [v[2] for v in sorted(order.values(), key=lambda v: (v[0], v[1]))]
    counts = {}
    for t in tasks:
        if t["status_type"] != "closed":
            counts[t["type"]] = counts.get(t["type"], 0) + 1
    types = [{"key": k, "label": lab, "open": counts.get(k, 0)} for k, lab, _ in TASK_TYPES
             if any(t["type"] == k for t in tasks)]
    return {"lists": ls, "tasks": tasks, "statuses": statuses, "hidden": hidden, "fetched_at": fetched, "types": types,
            "stale": not fetched or t0 - fetched > fresh_seconds()}


def fresh_seconds():
    """How old a client's tasks may be before opening it reads ClickUp again. With live updates on, ClickUp tells us
    about changes as they happen and the background sweep catches anything missed, so a much longer window."""
    return FRESH_LIVE_SECONDS if webhook() else FRESH_SECONDS


# ---------------------------------------------------------------- keeping every client in step (change 103)
SWEEP_EVERY = 300          # look for out-of-date clients at most every 5 minutes
SWEEP_AGE_LIVE = 3 * 3600  # with live updates on, re-read a client's whole folder every 3 hours as a safety net
SWEEP_AGE = 30 * 60        # without them, every 30 minutes


def sweep(force=False, why="campaigns sweep"):
    """Queue a background ClickUp read for every linked client whose last read is too old (or all of them when
    force). Returns how many were queued. Cheap when nothing is due: one settings read."""
    from . import sync
    if not force:
        due = []
        kv.update("cc_seo_sweep_at", lambda last: (due.append(1), now())[1] if now() - float(last or 0) > SWEEP_EVERY else None, 0)
        if not due:
            return 0
    age = 0 if force else (SWEEP_AGE_LIVE if webhook() else SWEEP_AGE)
    last = {r["client_id"]: (r["last_try"] or 0) for r in db.q("SELECT client_id, last_try FROM cc_sources WHERE source='clickup'")}
    n = 0
    for c in db.q("SELECT id FROM cc_clients WHERE status='active' AND clickup_folder IS NOT NULL AND clickup_folder!=''"):
        if force or now() - last.get(c["id"], 0) > age:
            n += sync.enqueue(c["id"], "clickup", why)
    return n


def reading_now():
    """Clients whose ClickUp read is queued or running (for the progress line on the clients page)."""
    return {r["client_id"]: r["status"] for r in db.q("SELECT client_id, status FROM cc_sync WHERE source='clickup' AND status IN ('queued','running')")}


def statuses_for(list_id, refresh=False):
    """The list's statuses from ClickUp, cached on the list for a day."""
    r = db.q("SELECT statuses, statuses_at FROM cc_lists WHERE list_id=?", (str(list_id),), one=True)
    if r and r["statuses"] and not refresh and now() - (r["statuses_at"] or 0) < 86400:
        return _json(r["statuses"], [])
    st = clickup.list_statuses(list_id)
    db.x("UPDATE cc_lists SET statuses=?, statuses_at=? WHERE list_id=?", (json.dumps(st), now(), str(list_id)))
    return st


# ---------------------------------------------------------------- keeping a task here in step with ClickUp
def store_task(cid, t):
    """Write one ClickUp task (as ClickUp returned it) into cc_tasks."""
    from .sync import task_extras
    st = t.get("status") or {}
    people = [{"id": data.person_for_clickup(a), "name": a.get("username") or a.get("email") or ""} for a in t.get("assignees") or []]
    li = t.get("list") or {}
    row = {"task_id": str(t["id"]), "client_id": cid, "list_name": li.get("name"), "name": (t.get("name") or "")[:300],
           "parent": t.get("parent"), "status": st.get("status"), "status_type": st.get("type"), "assignees": json.dumps(people),
           "due": clickup.ms(t.get("due_date")), "url": t.get("url"),
           "date_created": clickup.ms(t.get("date_created")), "date_updated": clickup.ms(t.get("date_updated")),
           "date_closed": clickup.ms(t.get("date_closed") or t.get("date_done")), "fetched_at": now(),
           **task_extras(dict(t, _list_id=li.get("id")))}
    prev = db.q("SELECT item, recurring, live_url, last_comment_at FROM cc_tasks WHERE task_id=?", (row["task_id"],), one=True)
    row.update({"item": prev["item"] if prev else clickup.classify(t.get("name"), li.get("name")),
                "recurring": prev["recurring"] if prev else clickup.recurring_of(t),
                "live_url": prev["live_url"] if prev else None, "last_comment_at": prev["last_comment_at"] if prev else None})
    db.upsert("cc_tasks", row, ["task_id"])
    return row


# ---------------------------------------------------------------- write-back
def _log(cid, task_id, list_id, action, detail, by, ok, error=None):
    db.x("""INSERT INTO cc_clickup_writes (client_id, task_id, list_id, action, detail, by_email, ok, error, at)
            VALUES (?,?,?,?,?,?,?,?,?)""", (cid, task_id, list_id, action, json.dumps(detail), by, 1 if ok else 0, error, now()))


def guard(list_id, task=None):
    """Raise WriteRefused unless the switch allows writing to this list, and the task (if any) is an SEO task here."""
    s = settings()
    if s["write_mode"] == "off":
        raise WriteRefused("Write-back to ClickUp is switched off.")
    if s["write_mode"] == "test" and str(list_id) != str(s["test_list"] or ""):
        raise WriteRefused("Write-back is set to the test list only, and this isn't it.")
    row = db.q("SELECT * FROM cc_lists WHERE list_id=?", (str(list_id),), one=True)
    if not row:
        raise WriteRefused("This list isn't in a linked client's ClickUp folder.")
    if task is not None:
        seo_lists = {str(list_id): list_is_seo(dict(row))}
        ov = {r["task_id"]: r["seo"] for r in db.q("SELECT task_id, seo FROM cc_task_seo WHERE task_id=?", (task["task_id"],))}
        if not task_is_seo(task, seo_lists, ov) and not (s["write_mode"] == "test" and str(list_id) == str(s["test_list"])):
            raise WriteRefused("Only SEO tasks can be changed from Keystone.")
    return dict(row)


def _task(task_id):
    t = db.q(f"SELECT {TASK_COLS} FROM cc_tasks WHERE task_id=?", (str(task_id),), one=True)
    if not t:
        raise WriteRefused("That task isn't in Keystone yet. Refresh the client first.")
    return dict(t)


def _put(t, body, action, detail, by):
    lst = guard(t["list_id"], t)
    try:
        res = clickup_write.send("PUT", f"/task/{t['task_id']}", body)
    except (clickup.ClickUpError, clickup.NotConnected) as e:
        _log(t["client_id"], t["task_id"], t["list_id"], action, detail, by, False, str(e))
        raise
    _log(t["client_id"], t["task_id"], t["list_id"], action, detail, by, True)
    if isinstance(res, dict) and res.get("id"):
        res.setdefault("list", {"id": lst["list_id"], "name": lst["name"]})
        return store_task(t["client_id"], res)
    return None


def date_ms(s):
    """'YYYY-MM-DD' -> milliseconds at 12:00 UTC (the same calendar day across North America and HBM's offices); '' -> None."""
    if not s:
        return None
    d = datetime.date.fromisoformat(s)
    return int(datetime.datetime(d.year, d.month, d.day, 12, tzinfo=datetime.timezone.utc).timestamp() * 1000)


def set_status(task_id, status, by):
    t = _task(task_id)
    allowed = {(s.get("status") or "").lower(): s.get("status") for s in statuses_for(t["list_id"])}
    if (status or "").lower() not in allowed:
        raise WriteRefused("That status isn't one of this list's statuses.")
    return _put(t, {"status": allowed[status.lower()]}, "status", {"from": t["status"], "to": allowed[status.lower()]}, by)


def set_date(task_id, which, value, by):
    if which not in ("due", "start"):
        raise WriteRefused("Unknown date.")
    t = _task(task_id)
    ms_ = date_ms(value)
    key = "due_date" if which == "due" else "start_date"
    return _put(t, {key: ms_, f"{key}_time": False}, which + "_date", {"from": t[which], "to": value or None}, by)


def set_assignee(task_id, clickup_user_id, add, by):
    t = _task(task_id)
    ids = {m["id"] for m in members()}
    uid = str(clickup_user_id or "")
    if uid not in ids:
        raise WriteRefused("That person isn't in the ClickUp workspace.")
    body = {"assignees": {"add": [int(uid)], "rem": []} if add else {"add": [], "rem": [int(uid)]}}
    return _put(t, body, "assignee_add" if add else "assignee_remove", {"clickup_user": uid}, by)


PRIORITIES = {"urgent": 1, "high": 2, "normal": 3, "low": 4}


def set_priority(task_id, value, by):
    """ClickUp's four priorities, or none ('' clears it)."""
    t = _task(task_id)
    v = (value or "").strip().lower()
    if v and v not in PRIORITIES:
        raise WriteRefused("That isn't a ClickUp priority.")
    return _put(t, {"priority": PRIORITIES.get(v)}, "priority", {"from": t["priority"], "to": v or None}, by)


MAX_DESCRIPTION = 20000


def set_description(task_id, text, by):
    """The task's description, as markdown (change 118). ClickUp keeps the formatting from markdown_content; empty clears it."""
    t = _task(task_id)
    text = (text or "").replace("\r\n", "\n").strip()
    if len(text) > MAX_DESCRIPTION:
        raise WriteRefused(f"Descriptions can be up to {MAX_DESCRIPTION:,} characters.")
    body = {"markdown_content": text, "description": text} if text else {"description": " "}
    return _put(t, body, "description", {"chars": len(text)}, by)


def space_tags(space_id, refresh=False):
    """The space's tags for the tag picker, [{name, fg, bg}], cached for a day (change 117)."""
    if not space_id:
        return []
    key = f"cc_clickup_tags:{space_id}"
    cached = kv.get(key, None)
    if cached and not refresh and now() - cached.get("at", 0) < 86400:
        return cached["tags"]
    try:
        raw = clickup.get(f"/space/{space_id}/tag").get("tags") or []
    except (clickup.ClickUpError, clickup.NotConnected):
        return (cached or {}).get("tags") or []
    tags = sorted(({"name": str(x.get("name") or ""), "fg": x.get("tag_fg") or "", "bg": x.get("tag_bg") or ""} for x in raw if x.get("name")),
                  key=lambda x: x["name"].lower())
    kv.update(key, lambda _: {"at": now(), "tags": tags}, None)
    return tags


KEEP_TAGS = {"seo"}  # Keystone finds SEO tasks by this tag; taking it off would hide the task here


def set_tag(task_id, name, add, by):
    """Add or remove one of the space's existing tags. ClickUp answers with nothing, so the task is read back after."""
    t = _task(task_id)
    guard(t["list_id"], t)
    live = clickup.task(t["task_id"])
    space = str((live.get("space") or {}).get("id") or "")
    name = (name or "").strip()
    have = {str(g.get("name") or "").lower() for g in live.get("tags") or []}
    if add:
        known = {x["name"].lower(): x["name"] for x in space_tags(space)}
        if name.lower() not in known:
            known = {x["name"].lower(): x["name"] for x in space_tags(space, refresh=True)}
        if name.lower() not in known:
            raise WriteRefused("That tag isn't in this ClickUp space. Create it in ClickUp first.")
        name = known[name.lower()]
        if name.lower() in have:
            return store_task(t["client_id"], live)
    else:
        if name.lower() in KEEP_TAGS:
            raise WriteRefused("Keystone uses the seo tag to find SEO tasks, so it can't be removed here. Remove it in ClickUp if you mean to.")
        if name.lower() not in have:
            return store_task(t["client_id"], live)
    action = "tag_add" if add else "tag_remove"
    path = f"/task/{t['task_id']}/tag/{urllib.parse.quote(name, safe='')}"
    try:
        clickup_write.send("POST" if add else "DELETE", path)
    except (clickup.ClickUpError, clickup.NotConnected) as e:
        _log(t["client_id"], t["task_id"], t["list_id"], action, {"tag": name}, by, False, str(e))
        raise
    _log(t["client_id"], t["task_id"], t["list_id"], action, {"tag": name}, by, True)
    res = clickup.task(t["task_id"])
    res.setdefault("list", {"id": t["list_id"], "name": t.get("list_name")})
    return store_task(t["client_id"], res)


def comment(task_id, text, by, by_name):
    t = _task(task_id)
    text = (text or "").strip()
    if not text:
        raise WriteRefused("The comment is empty.")
    guard(t["list_id"], t)
    body = {"comment_text": f"Posted from Keystone by {by_name}:\n\n{text[:8000]}", "notify_all": False}
    try:
        clickup_write.send("POST", f"/task/{t['task_id']}/comment", body)
    except (clickup.ClickUpError, clickup.NotConnected) as e:
        _log(t["client_id"], t["task_id"], t["list_id"], "comment", {"chars": len(text)}, by, False, str(e))
        raise
    _log(t["client_id"], t["task_id"], t["list_id"], "comment", {"chars": len(text)}, by, True)
    db.x("UPDATE cc_tasks SET last_comment_at=? WHERE task_id=?", (now(), t["task_id"]))


def create_task(list_id, name, by, status=None, due=None, assignee=None):
    lst = guard(list_id)
    if not list_is_seo(lst) and str(list_id) != str(settings()["test_list"] or ""):
        raise WriteRefused("New tasks can only go into SEO lists.")
    name = (name or "").strip()
    if not name:
        raise WriteRefused("A task needs a name.")
    body = {"name": name[:300]}
    if status:
        allowed = {(s.get("status") or "").lower(): s.get("status") for s in statuses_for(list_id)}
        if status.lower() not in allowed:
            raise WriteRefused("That status isn't one of this list's statuses.")
        body["status"] = allowed[status.lower()]
    if due:
        body.update(due_date=date_ms(due), due_date_time=False)
    if assignee:
        if str(assignee) not in {m["id"] for m in members()}:
            raise WriteRefused("That person isn't in the ClickUp workspace.")
        body["assignees"] = [int(assignee)]
    try:
        res = clickup_write.send("POST", f"/list/{lst['list_id']}/task", body)
    except (clickup.ClickUpError, clickup.NotConnected) as e:
        _log(lst["client_id"], None, lst["list_id"], "create", {"name": name}, by, False, str(e))
        raise
    _log(lst["client_id"], (res or {}).get("id"), lst["list_id"], "create", {"name": name}, by, True)
    if isinstance(res, dict) and res.get("id"):
        res.setdefault("list", {"id": lst["list_id"], "name": lst["name"]})
        return store_task(lst["client_id"], res)
    return None


def set_list_seo(list_id, value, by):
    """value: True / False / None (back to automatic)."""
    db.x("UPDATE cc_lists SET seo=?, seo_by=?, seo_at=? WHERE list_id=?", (None if value is None else int(value), by, now(), str(list_id)))


def set_task_seo(task_id, value, by):
    if value is None:
        db.x("DELETE FROM cc_task_seo WHERE task_id=?", (str(task_id),))
    else:
        db.upsert("cc_task_seo", {"task_id": str(task_id), "seo": int(value), "by_email": by, "at": now()}, ["task_id"])


# ---------------------------------------------------------------- live updates (ClickUp webhook)
EVENTS = ["taskCreated", "taskUpdated", "taskDeleted", "taskStatusUpdated", "taskAssigneeUpdated", "taskDueDateUpdated",
          "taskMoved", "taskCommentPosted"]


def webhook():
    return kv.get("cc_clickup_webhook", None)


def webhook_connect(endpoint, by):
    t = team()
    if not t:
        raise WriteRefused("Sync a client first, so Keystone knows the ClickUp workspace.")
    res = clickup_write.send("POST", f"/team/{t}/webhook", {"endpoint": endpoint, "events": EVENTS})
    wh = (res or {}).get("webhook") or res or {}
    if not wh.get("id") or not wh.get("secret"):
        raise clickup.ClickUpError("ClickUp didn't return the webhook's id and secret.")
    from .secretbox import seal
    kv.update("cc_clickup_webhook", lambda _: {"id": wh["id"], "secret": seal(wh["secret"]), "endpoint": endpoint, "by": by, "at": now()}, None)
    _log(None, None, None, "webhook_connect", {"endpoint": endpoint}, by, True)


def webhook_disconnect(by):
    wh = webhook()
    if not wh:
        return
    try:
        clickup_write.send("DELETE", f"/webhook/{wh['id']}")
    finally:
        kv.update("cc_clickup_webhook", lambda _: None, None)
        _log(None, None, None, "webhook_disconnect", {"id": wh["id"]}, by, True)


def webhook_valid(raw, signature):
    wh = webhook()
    if not wh or not signature:
        return False
    from .secretbox import open_
    secret = open_(wh["secret"])
    if not secret:
        return False
    want = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, signature.strip())


def webhook_event(payload):
    """Bring one task here in step with ClickUp after a webhook event. Returns what was done (for the response)."""
    tid = str(payload.get("task_id") or "")
    if not clickup.ID_RX.match(tid):
        return "ignored"
    if payload.get("event") == "taskDeleted":
        db.x("DELETE FROM cc_tasks WHERE task_id=?", (tid,))
        return "deleted"
    t = clickup.task(tid)
    li = t.get("list") or {}
    folder = str((t.get("folder") or {}).get("id") or "")
    row = db.q("SELECT client_id FROM cc_lists WHERE list_id=?", (str(li.get("id") or ""),), one=True)
    cid = row["client_id"] if row else None
    if cid is None and folder:
        c = db.q("SELECT id FROM cc_clients WHERE clickup_folder=?", (folder,), one=True)
        cid = c["id"] if c else None
    if cid is None:
        return "not a linked client"
    if li.get("id") and not row:
        db.x("INSERT INTO cc_lists (list_id, client_id, folder_id, name, fetched_at) VALUES (?,?,?,?,?)",
             (str(li["id"]), cid, folder, li.get("name"), now()))
    store_task(cid, t)
    return "updated"
