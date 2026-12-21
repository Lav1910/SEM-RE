"""change 120: Keystone in the AI connection (MCP). Agents connected to AEO Snapshot can read and work on Keystone as the
person who connected them: Delivery (client health, flags, data sources), Campaigns (every client's SEO tasks in
ClickUp), Questionnaires and Blog Studio.

The same rules as the screens hold, because every tool calls the same functions the pages call:
- Only people who can open Keystone see these tools at all. Changes need a Delivery owner, as on the pages; Blog Studio
  uses its own roles (admin, AM).
- ClickUp changes follow Campaigns' write-back setting (off / test list / on), SEO tasks only, and are logged.
- Spending stays inside the caps: questionnaire research stops at the client's monthly cap, Blog Studio's AI at its
  text and image caps.
- Publishing a blog live needs confirm=true and an owner who didn't finalise it (two people).
- Left to people in the app on purpose: verifying facts, approving the writing rules, settings, and connecting accounts
  or passwords (WordPress, Google, ClickUp).
"""
import json
import re

from flask import g, url_for

from . import db
from .mcp import RO, TOOL_GATES, TOOLS, ToolError, _note, base_url

W = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True}
W_IDEM = dict(W, idempotentHint=True)


# ---------------------------------------------------------------- access
def _can_open():
    from .cc.core import can_open
    return can_open(getattr(g, "user", None))


def _need_open():
    if not _can_open():
        raise ToolError("Your account can't open Keystone. A Delivery owner can give you access on the People page.")


def _need_owner():
    _need_open()
    from .cc.core import can_edit
    if not can_edit(g.user):
        raise ToolError("Only Delivery owners can make changes in Keystone. You can still read everything.")


def _ct():
    """Blog Studio role: (role, client ids or None for all)."""
    from .content.core import client_ids_for, enabled, ensure, role_of
    if not enabled():
        raise ToolError("Blog Studio isn't switched on.")
    ensure()
    role, members = role_of(g.user)
    if not role:
        raise ToolError("Your account doesn't have a Blog Studio role. An admin can add you on its Team and roles page.")
    return role, client_ids_for(role, members)


def _ct_write():
    role, ids = _ct()
    if role not in ("admin", "am"):
        raise ToolError("Only Blog Studio admins and account managers can change blogs.")
    return role, ids


def _ct_gate():
    try:
        from .content.core import enabled, role_of
        return enabled() and bool(role_of(getattr(g, "user", None))[0])
    except Exception:  # noqa: BLE001
        return False


def _str(a, k, n=300):
    v = a.get(k)
    return str(v).strip()[:n] if v is not None else ""


def _int(a, k):
    try:
        return int(a.get(k))
    except (TypeError, ValueError):
        raise ToolError(f"{k} must be a number.") from None


def _ts(t):
    import datetime
    return datetime.datetime.utcfromtimestamp(t).strftime("%Y-%m-%d %H:%M UTC") if t else None


def _date(t):
    import datetime
    return datetime.datetime.utcfromtimestamp(t).strftime("%Y-%m-%d") if t else None


def _client(ref, ids=None):
    """A client by id, name or website. ids: the ones this person may see (None = all)."""
    ref = str(ref or "").strip()
    if not ref:
        raise ToolError("Say which client (its id, name or website).")
    rows = [dict(r) for r in db.q("SELECT * FROM cc_clients")]
    if ids is not None:
        rows = [r for r in rows if r["id"] in ids]
    if ref.isdigit():
        hit = [r for r in rows if r["id"] == int(ref)]
    else:
        low = ref.lower().replace("https://", "").replace("http://", "").replace("www.", "").strip("/")
        hit = [r for r in rows if (r["name"] or "").lower() == low or (r["domain"] or "").lower().replace("www.", "") == low]
        if not hit:
            hit = [r for r in rows if low in (r["name"] or "").lower() or low in (r["domain"] or "").lower()]
    if not hit:
        raise ToolError(f"No client matches “{ref}”. Call keystone_clients for the list.")
    if len(hit) > 1:
        raise ToolError("More than one client matches: " + "; ".join(f"{r['id']} {r['name']}" for r in hit[:8]) + ". Use the id.")
    from .cc import data
    return data.d(hit[0])


def _people():
    from .cc import data
    return data.people()


def _pname(P, pid):
    return (P.get(pid) or {}).get("name") if pid else None


def _web(endpoint, **kw):
    try:
        return base_url() + url_for(endpoint, **kw)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- Delivery
def t_clients(a):
    _need_open()
    from .cc import data, views
    P = _people()
    want = (_str(a, "status") or "active").lower()
    q = _str(a, "query").lower()
    out = []
    for ctx in data.contexts(light=True).values():
        r = views._row(ctx, P)
        c = r["c"]
        if want != "all" and c["status"] != want:
            continue
        if q and q not in ((c["name"] or "") + " " + (c["domain"] or "")).lower():
            continue
        out.append({"id": c["id"], "name": c["name"], "website": c["domain"], "package": c["package"], "status": c["status"],
                    "health": r["health"], "red_flags": r["reds"], "amber_flags": r["ambers"],
                    "top_flag": (r["top"] or {}).get("reason"), "account_manager": r["am"], "seo_owner": r["seo"],
                    "sources_not_working": r["src_off"], "last_live_blog": _date(r["last_blog"]),
                    "aeo_score": (r["aeo"] or {}).get("score") if isinstance(r["aeo"], dict) else None})
    out.sort(key=lambda x: (x["name"] or "").lower())
    _note(f"Listed Keystone clients ({len(out)})")
    return {"count": len(out), "clients": out}


def t_client(a):
    _need_open()
    from .cc import data, views
    from .cc.core import ITEM_LABEL, SOURCES, month_of, today
    c = _client(a.get("client"))
    ctx = data.context(c["id"])
    P = _people()
    r = views._row(ctx, P)
    flags = []
    for fl in r["flags"]:
        v = views.flag_view(fl)
        flags.append({"severity": fl["severity"], "code": fl["code"], "title": v.get("title"), "detail": v.get("detail"),
                      "owner": fl["owner"], "since": _date(fl["first_seen"])})
    labels = {k: lab for k, lab, _ in SOURCES}
    sources = [{"source": labels.get(k, k), "key": k, "state": (s or {}).get("state") or "not_connected",
                "detail": (s or {}).get("detail"), "last_ok": _ts((s or {}).get("last_ok"))}
               for k, s in ((k, ctx["sources"].get(k)) for k, _, _ in SOURCES)]
    month = month_of(today())
    owed = [{"item": ITEM_LABEL.get(item, item), "delivered": x.get("counted"), "owed": x.get("owed"), "state": x.get("state")}
            for item, x in (r["cells"] or {}).items()] if isinstance(r["cells"], dict) else r["cells"]
    metrics = {}
    for (src, m, period), row in ctx["metrics"].items():
        if period in ("latest", "30d", "last30") and row.get("value") is not None:
            metrics[f"{src}.{m}"] = row["value"]
    recent = sorted((x for x in ctx["deliverables"] if x.get("verified_at") or x.get("url")),
                    key=lambda x: x.get("published_at") or x.get("verified_at") or 0, reverse=True)[:12]
    _note(f"Read Keystone client · {c['name']}")
    return {"id": c["id"], "name": c["name"], "website": c["domain"], "package": c["package"], "status": c["status"],
            "health": r["health"], "account_manager": r["am"], "seo_owner": r["seo"], "go_live": c.get("go_live"),
            "month": month, "this_month": owed, "flags": flags, "sources": sources, "metrics": metrics,
            "setup_missing": r["setup"]["missing"],
            "recent_deliverables": [{"type": ITEM_LABEL.get(x["item"], x["item"]), "title": x.get("title"), "url": x.get("url"),
                                     "status": x.get("status"), "published": _date(x.get("published_at")),
                                     "verified": bool(x.get("verified_at"))} for x in recent],
            "page": _web("cc_client", cid=c["id"])}


def t_sync(a):
    _need_open()
    from .cc import sync
    from .cc.core import SYNC_SOURCES
    c = _client(a.get("client"))
    want = [s for s in (a.get("sources") or SYNC_SOURCES) if s in SYNC_SOURCES]
    if not want:
        raise ToolError("sources must be some of: " + ", ".join(SYNC_SOURCES))
    n = sum(1 for s in want if sync.enqueue(c["id"], s, "agent"))
    from .cc.qn_views import _kick
    _kick()
    _note(f"Queued a sync · {c['name']}")
    return {"client": c["name"], "queued": n, "sources": want,
            "note": "Reads run in the background, usually within a minute or two. Already-queued sources are skipped. Call keystone_client afterwards."}


# ---------------------------------------------------------------- Campaigns (ClickUp)
def _board(c):
    from .cc import seo
    b = seo.board(c["id"])
    S = seo.settings()
    writable = {l["list_id"] for l in b["lists"] if l["is_seo"] and (S["write_mode"] == "on" or (S["write_mode"] == "test" and l["list_id"] == S["test_list"]))}
    return b, S, writable


def _task_out(t):
    from .cc import seo
    pr = t.get("priority")
    try:
        pr = (json.loads(pr) or {}).get("priority") if isinstance(pr, str) and pr.startswith("{") else pr
    except ValueError:
        pass
    return {"task_id": t["task_id"], "name": t["name"], "list": t["list_name"], "list_id": t["list_id"], "parent": t.get("parent_name"),
            "status": t["status"], "type": seo.TYPE_LABELS.get(t["type"], t["type"]), "assignees": [p["name"] for p in t.get("people") or []],
            "start": _date(t["start"]), "due": _date(t["due"]), "overdue": t.get("late"), "priority": pr,
            "tags": t.get("tags_j") or [], "url": t.get("url")}


def t_tasks(a):
    _need_open()
    from .cc import seo
    c = _client(a.get("client"))
    b, S, writable = _board(c)
    tasks = b["tasks"]
    if not a.get("include_closed"):
        tasks = [t for t in tasks if t["status_type"] != "closed"]
    ty = _str(a, "type").lower()
    if ty:
        keys = {k for k, lab, _ in seo.TASK_TYPES if ty in (k, lab.lower())}
        tasks = [t for t in tasks if t["type"] in keys]
    st = _str(a, "status").lower()
    if st:
        tasks = [t for t in tasks if (t["status"] or "").lower() == st]
    who = _str(a, "assignee").lower()
    if who:
        tasks = [t for t in tasks if any(who in (p["name"] or "").lower() for p in t["people"])]
    q = _str(a, "search").lower()
    if q:
        tasks = [t for t in tasks if q in (t["name"] or "").lower() or q in (t.get("parent_name") or "").lower()]
    if a.get("overdue_only"):
        tasks = [t for t in tasks if t["late"]]
    tasks.sort(key=lambda t: (t["due"] or 9e12, (t["name"] or "").lower()))
    lim = max(1, min(int(a.get("limit") or 100), 300))
    _note(f"Listed SEO tasks · {c['name']}")
    return {"client": c["name"], "write_back": S["write_mode"], "can_change": _owner_ok(), "last_read": _ts(b["fetched_at"]),
            "count": len(tasks), "tasks": [_task_out(t) for t in tasks[:lim]],
            "lists": [{"list_id": l["list_id"], "name": l["name"], "seo": l["is_seo"], "writable": l["list_id"] in writable} for l in b["lists"]],
            "types": [{"type": x["label"], "open": x["open"]} for x in b["types"]],
            "statuses": [s.get("status") for s in b["statuses"]]}


def _owner_ok():
    from .cc.core import can_edit
    return bool(can_edit(g.user))


def _task_row(task_id):
    r = db.q("SELECT client_id, list_id FROM cc_tasks WHERE task_id=?", (str(task_id),), one=True)
    if not r:
        raise ToolError("That task isn't in Keystone. Call campaigns_tasks for the client first (or keystone_sync for a fresh read).")
    return r


def t_task(a):
    _need_open()
    from .cc import seo
    from .cc.seo_views import _task_view
    from .cc.sources import clickup
    tid = _str(a, "task_id", 40)
    row = _task_row(tid)
    try:
        t = clickup.task(tid)
        seo.store_task(row["client_id"], t)
        comments = clickup.comments(tid)
    except clickup.NotConnected:
        raise ToolError("ClickUp isn't connected on the server.") from None
    except clickup.ClickUpError as e:
        raise ToolError(f"ClickUp: {e}") from None
    v = _task_view(tid)
    _note(f"Read SEO task · {v['name']}")
    return {"task_id": tid, "name": v["name"], "list": v["list_name"], "parent": v["parent_name"], "status": v["status"],
            "type": v["type_label"], "start": _date(v["start"]), "due": _date(v["due"]),
            "priority": (t.get("priority") or {}).get("priority") if isinstance(t.get("priority"), dict) else None,
            "assignees": [p["name"] for p in v["people"]], "tags": v["tags"], "url": v["url"],
            "description": (t.get("markdown_description") or t.get("text_content") or t.get("description") or "")[:20000],
            "comments": [{"by": x.get("who"), "at": _ts(x.get("at")), "text": (x.get("text") or "")[:4000]} for x in comments],
            "statuses": [s.get("status") for s in seo.statuses_for(row["list_id"])] if row["list_id"] else [],
            "tags_available": [x["name"] for x in seo.space_tags(str((t.get("space") or {}).get("id") or ""))],
            "can_change": _owner_ok()}


def _member_id(name_or_id):
    from .cc import seo
    v = str(name_or_id or "").strip()
    ms = seo.members()
    if v.isdigit() and any(str(m["id"]) == v for m in ms):
        return v
    hit = [m for m in ms if (m["name"] or "").lower() == v.lower()] or [m for m in ms if v.lower() in (m["name"] or "").lower()]
    if len(hit) != 1:
        raise ToolError(f"“{v}” doesn't match exactly one ClickUp member." + (" Matches: " + ", ".join(m["name"] for m in hit[:6]) if hit else ""))
    return str(hit[0]["id"])


def _clickup_errors(fn):
    from .cc import seo
    from .cc.sources import clickup
    try:
        return fn()
    except seo.WriteRefused as e:
        raise ToolError(str(e)) from None
    except ValueError:
        raise ToolError("That date isn't valid. Use YYYY-MM-DD.") from None
    except clickup.NotConnected:
        raise ToolError("ClickUp isn't connected on the server.") from None
    except clickup.ClickUpError as e:
        raise ToolError(f"ClickUp: {e}") from None


def t_update_task(a):
    _need_owner()
    from .cc import seo
    tid = _str(a, "task_id", 40)
    _task_row(tid)
    by, done = g.user["email"], []
    steps = []
    if "status" in a:
        steps.append(("status", lambda: seo.set_status(tid, _str(a, "status", 80), by)))
    for k, which in (("start_date", "start"), ("due_date", "due")):
        if k in a:
            steps.append((k, lambda which=which, k=k: seo.set_date(tid, which, _str(a, k, 10), by)))
    if "priority" in a:
        steps.append(("priority", lambda: seo.set_priority(tid, _str(a, "priority", 20), by)))
    for who in a.get("add_assignees") or []:
        steps.append((f"assign {who}", lambda who=who: seo.set_assignee(tid, _member_id(who), True, by)))
    for who in a.get("remove_assignees") or []:
        steps.append((f"unassign {who}", lambda who=who: seo.set_assignee(tid, _member_id(who), False, by)))
    for tag in a.get("add_tags") or []:
        steps.append((f"tag {tag}", lambda tag=tag: seo.set_tag(tid, str(tag), True, by)))
    for tag in a.get("remove_tags") or []:
        steps.append((f"untag {tag}", lambda tag=tag: seo.set_tag(tid, str(tag), False, by)))
    if "description" in a:
        steps.append(("description", lambda: seo.set_description(tid, str(a.get("description") or ""), by)))
    if not steps:
        raise ToolError("Nothing to change: give at least one field.")
    for label, fn in steps:
        try:
            _clickup_errors(fn)
        except ToolError as e:
            raise ToolError(f"{e} Saved before this: {', '.join(done) or 'nothing'}.") from None
        done.append(label)
    from .cc.seo_views import _task_view
    _note(f"Changed SEO task in ClickUp · {', '.join(done)}")
    v = _task_view(tid)
    return {"changed": done, "task": {"name": v["name"], "status": v["status"], "start": _date(v["start"]), "due": _date(v["due"]),
                                      "assignees": [p["name"] for p in v["people"]], "tags": v["tags"], "url": v["url"]}}


def t_comment(a):
    _need_owner()
    from .cc import seo
    tid = _str(a, "task_id", 40)
    _task_row(tid)
    text = str(a.get("text") or "").strip()
    _clickup_errors(lambda: seo.comment(tid, text, g.user["email"], g.user["name"] or g.user["email"]))
    _note("Commented on an SEO task in ClickUp")
    return {"posted": True, "note": "Posted to ClickUp, starting \"Posted from Keystone by\" and your name."}


def t_create_task(a):
    _need_owner()
    from .cc import seo
    c = _client(a.get("client"))
    b, S, writable = _board(c)
    lref = _str(a, "list", 120)
    ls = [l for l in b["lists"] if l["list_id"] == lref] or [l for l in b["lists"] if lref.lower() in (l["name"] or "").lower()]
    if not lref:
        ls = [l for l in b["lists"] if l["list_id"] in writable]
    if len(ls) != 1:
        raise ToolError("Say which list (its id or name). Writable SEO lists: " + ", ".join(f"{l['list_id']} {l['name']}" for l in b["lists"] if l["list_id"] in writable))
    who = _member_id(a["assignee"]) if a.get("assignee") else None
    res = _clickup_errors(lambda: seo.create_task(ls[0]["list_id"], _str(a, "name", 300), g.user["email"], status=_str(a, "status", 80) or None,
                                                  due=_str(a, "due_date", 10) or None, assignee=who))
    _note(f"Created an SEO task in ClickUp · {c['name']}")
    return {"created": True, "task_id": (res or {}).get("task_id"), "list": ls[0]["name"]}


# ---------------------------------------------------------------- Questionnaires
def t_questionnaires(a):
    _need_open()
    from .cc import qn
    rows = db.q("SELECT * FROM qn_forms ORDER BY id DESC")
    cid = _client(a.get("client"))["id"] if a.get("client") else None
    names = {r["id"]: r["name"] for r in db.q("SELECT id, name FROM cc_clients")}
    out = []
    for f in rows:
        if cid and f["client_id"] != cid:
            continue
        f = qn.form(f["id"])
        n_q = db.q("SELECT COUNT(*) AS n FROM qn_questions WHERE form_id=? AND removed=0", (f["id"],), one=True)["n"]
        ans = qn.answers(f["id"])
        out.append({"form_id": f["id"], "client": names.get(f["client_id"]), "status": qn.STATUS_LABELS.get(qn.display_status(f, len(ans)), f["status"]),
                    "questions": n_q, "answered": sum(1 for x in ans.values() if (x.get("value") or "").strip()),
                    "services": (f.get("inputs_j") or {}).get("services"), "started": _date(f["created_at"])})
    _note("Listed questionnaires")
    return {"count": len(out), "questionnaires": out[:100]}


def _form(fid):
    from .cc import qn
    f = qn.form(fid)
    if not f:
        raise ToolError("No questionnaire with that form_id.")
    return f


def t_questionnaire(a):
    _need_open()
    from .cc import qn
    from .cc.qn_views import _client_link
    f = _form(_int(a, "form_id"))
    c = _client(f["client_id"])
    ans = qn.answers(f["id"])
    qs = qn.questions(f["id"], include_removed=True)
    research = [{"source": r["label"], "ok": bool(r["ok"]), "error": r.get("error")} for r in qn.research_rows(f["id"])]
    _note(f"Read questionnaire · {c['name']}")
    return {"form_id": f["id"], "client": c["name"], "status": qn.STATUS_LABELS.get(qn.display_status(f, len(ans)), f["status"]),
            "error": f.get("error"), "inputs": f.get("inputs_j"), "cost_usd": f.get("cost"), "research": research,
            "questions": [{"question_id": q["id"], "section": qn.SECTION_LABELS.get(q["section"], q["section"]), "text": q["text"],
                           "help": q.get("help"), "kind": q["kind"], "options": qn._j(q.get("options"), []), "feeds": q.get("feeds"),
                           "removed": bool(q.get("removed")),
                           "answer": (ans.get(q["id"]) or {}).get("value"), "confirmed": bool((ans.get(q["id"]) or {}).get("checked_at"))}
                          for q in qs],
            "link": _client_link(f) if f["status"] in qn.LIVE + ("closed",) else None,
            "link_state": qn.link_state(f) if f.get("token") else None, "photos_folder": f.get("photos_url"),
            "page": _web("cc_qn_form", fid=f["id"])}


def t_questionnaire_start(a):
    _need_owner()
    from .cc import qn
    from .cc.qn_views import _kick
    c = _client(a.get("client"))
    services = a.get("services") or []
    if isinstance(services, str):
        services = [services]
    try:
        fid = qn.start(c, g.user["email"])
        qn.save_inputs(fid, g.user["email"], _str(a, "city", 80), _str(a, "state", 80), [str(s) for s in services],
                       "\n".join(str(x) for x in (a.get("areas") or [])) if a.get("areas") is not None else None)
        hi = None
        if a.get("run", True):
            hi = qn.queue(fid, g.user["email"])
            _kick()
    except qn.Refused as e:
        raise ToolError(str(e)) from None
    _note(f"Started a questionnaire · {c['name']}")
    return {"form_id": fid, "client": c["name"], "running": hi is not None, "spend_up_to_usd": hi,
            "note": "Research and drafting take a minute or two. Call questionnaire with this form_id until its status is Draft ready."}


def t_questionnaire_edit(a):
    _need_owner()
    from .cc import qn
    f = _form(_int(a, "form_id"))
    act = _str(a, "action", 20)
    by = g.user["email"]
    qid = a.get("question_id")
    if act != "add":
        qid = _int(a, "question_id")
        if not db.q("SELECT 1 FROM qn_questions WHERE id=? AND form_id=?", (qid, f["id"]), one=True):
            raise ToolError("That question isn't in this questionnaire.")
    sec = _str(a, "section", 40) or None
    if sec and sec not in qn.SECTION_LABELS:
        sec = next((k for k, lab in qn.SECTIONS if lab.lower() == sec.lower()), None)
    opts = "\n".join(str(x) for x in a.get("options") or [])
    try:
        if act == "edit":
            q = next(x for x in qn.questions(f["id"], include_removed=True) if x["id"] == qid)
            qn.edit_question(qid, by, _str(a, "text", 400) or q["text"], a.get("help", q.get("help") or ""), _str(a, "kind", 20) or q["kind"],
                             opts or "\n".join(qn._j(q.get("options"), [])), sec or q["section"])
        elif act == "add":
            qid = qn.add_question(f["id"], by, sec or "faq", _str(a, "text", 400), _str(a, "help", 300), _str(a, "kind", 20) or "long", opts)
        elif act in ("remove", "restore"):
            qn.set_removed(qid, act == "remove")
        elif act in ("move_up", "move_down"):
            qn.move(qid, -1 if act == "move_up" else 1)
        else:
            raise ToolError("action must be edit, add, remove, restore, move_up or move_down.")
    except qn.Refused as e:
        raise ToolError(str(e)) from None
    _note(f"Edited a questionnaire question ({act})")
    return {"done": act, "question_id": qid}


def t_questionnaire_link(a):
    _need_owner()
    from .cc import data, qn
    from .cc.qn_views import _client_link
    f = _form(_int(a, "form_id"))
    act = _str(a, "action", 20)
    try:
        if act == "publish":
            qn.publish(f["id"], g.user["email"])
        elif act == "close":
            qn.close(f["id"], g.user["email"])
        elif act == "new_link":
            qn.new_link(f["id"], g.user["email"])
        elif act != "get":
            raise ToolError("action must be get, publish, close or new_link.")
    except qn.Refused as e:
        raise ToolError(str(e)) from None
    if act != "get":
        data.log_change(f["client_id"], "qn_forms", f["id"], "link", f["status"], act, g.user["email"])
    f = qn.form(f["id"])
    c = _client(f["client_id"])
    link = _client_link(f) if f.get("token") else None
    n_q = db.q("SELECT COUNT(*) AS n FROM qn_questions WHERE form_id=? AND removed=0", (f["id"],), one=True)["n"]
    _note(f"Questionnaire link · {act} · {c['name']}")
    return {"status": f["status"], "link": link, "link_state": qn.link_state(f) if f.get("token") else None,
            "message_to_send": qn.share_message(c, n_q, link) if link else None,
            "note": "Nothing is sent to the client by Keystone: copy the link or message and send it yourself."}


def t_confirm_answers(a):
    _need_owner()
    from .cc import data, qn
    f = _form(_int(a, "form_id"))
    ids = a.get("question_ids") or list(qn.answers(f["id"]))
    n = qn.confirm(f["id"], ids, g.user["email"])
    data.log_change(f["client_id"], "qn_answers", f["id"], "confirmed", None, str(n), g.user["email"])
    added = updated = 0
    try:
        from .content import core as ct_core, facts as ct_facts
        if ct_core.enabled():
            added, updated = ct_facts.from_questionnaires(f["client_id"], g.user["email"])
    except Exception:  # noqa: BLE001
        pass
    _note("Confirmed questionnaire answers")
    return {"confirmed": n, "facts_added": added, "facts_updated": updated,
            "note": "Confirmed answers go into Blog Studio's facts sheet as unverified facts; a person verifies them there."}


# ---------------------------------------------------------------- Blog Studio
def _ct_client(ref, ids):
    return _client(ref, ids)


def t_blog_clients(a):
    role, ids = _ct()
    from .cc.core import month_of, today
    from .content.core import client_settings
    from .content.views import _load, _month_view
    month = month_of(today())
    cids = [r["id"] for r in db.q("SELECT id FROM cc_clients WHERE status='active'") if ids is None or r["id"] in ids]
    cs = client_settings(cids)
    out = []
    for cid, x in _load(cids, month).items():
        mv = _month_view(x, month)
        kinds = {k: {"state": v["state"], "owed": v.get("owed"), "approved": v.get("approved"), "live": v.get("checked")} for k, v in mv["kinds"].items()}
        out.append({"id": cid, "name": x["client"]["name"], "status": mv["colour"], "behind": mv.get("behind"), "why": mv.get("reason"),
                    "pilot": cs[cid]["pilot"], "blogs": kinds.get("blog"), "gbp_posts": kinds.get("gbp_post")})
    out.sort(key=lambda r: r["name"].lower())
    _note("Listed Blog Studio clients")
    return {"month": month, "your_role": role, "clients": out}


def t_blog_client(a):
    role, ids = _ct()
    from .content import ai, facts as F, publish as P, topics as T
    from .content.core import STAGE_LABEL, client_settings
    c = _ct_client(a.get("client"), ids)
    cs = client_settings([c["id"]])[c["id"]]
    items = [dict(r) for r in db.q("SELECT * FROM ct_items WHERE client_id=? ORDER BY month DESC, kind, slot", (c["id"],))]
    left_t, cap_t = ai.headroom(c["id"], "text")
    left_i, cap_i = ai.headroom(c["id"], "image")
    P.ensure()
    _note(f"Read Blog Studio client · {c['name']}")
    return {"client": c["name"], "client_id": c["id"], "pilot": cs["pilot"], "words_to_avoid": cs["avoid_words"],
            "wordpress_connected": bool(P.wp_conn(c["id"])),
            "ai_spend_this_month": {"text_usd": round(cap_t - left_t, 4), "text_cap_usd": cap_t, "images_usd": round(cap_i - left_i, 4), "image_cap_usd": cap_i},
            "items": [{"item_id": i["id"], "kind": i["kind"], "month": i["month"], "slot": i["slot"], "title": i["title"], "keyword": i["keyword"],
                       "stage": STAGE_LABEL.get(i["stage"], i["stage"]), "due": i.get("due"), "live_url": i.get("live_url")} for i in items[:60]],
            "topics": [{"topic_id": t["id"], "kind": t["kind"], "title": t["title"], "keyword": t["keyword"], "angle": t["angle"],
                        "reasons": t["reasons"], "sources": t["sources"], "clash": t["clash"], "status": t["status"]}
                       for t in T.for_client(c["id"])[:40]],
            "facts": [{"fact_id": f"F{f['id']}", "category": f["category"], "label": f["label"], "value": f["value"], "status": f["status"]}
                      for f in F.for_client(c["id"])],
            "page": _web("ct_client", cid=c["id"])}


def _ai_errors(fn):
    from .content import ai, publish as P
    try:
        return fn()
    except (ai.CapReached, ai.NotConfigured, ai.ProviderError, P.PublishError) as e:
        raise ToolError(str(e)) from None


def _pilot(cid):
    from .content.core import client_settings
    if not client_settings([cid])[cid]["pilot"]:
        raise ToolError("AI topics and drafting are only switched on for pilot clients. An admin ticks Pilot client on the client's Blog Studio page.")


def t_blog_suggest(a):
    role, ids = _ct_write()
    from .content import topics as T
    c = _ct_client(a.get("client"), ids)
    _pilot(c["id"])
    kind = _str(a, "kind") or "blog"
    if kind not in ("blog", "gbp_post"):
        raise ToolError("kind must be blog or gbp_post.")
    summary, rows = _ai_errors(lambda: T.suggest(c, kind, by=g.user["email"]))
    _note(f"Suggested {kind} topics · {c['name']}")
    out = [t for t in T.for_client(c["id"], kind) if t["id"] in rows]
    return {"cost_usd": round(summary["cost"], 4), "sources": {k: v[0] for k, v in summary["sources"].items()},
            "topics": [{"topic_id": t["id"], "title": t["title"], "keyword": t["keyword"], "angle": t["angle"], "reasons": t["reasons"],
                        "clash": t["clash"], "overlaps": t["clash_with"]} for t in out]}


def t_blog_use_topic(a):
    role, ids = _ct_write()
    from .content.views2 import PickError, pick_topic
    t = db.q("SELECT * FROM ct_topics WHERE id=?", (_int(a, "topic_id"),), one=True)
    if not t:
        raise ToolError("No topic with that id.")
    t = dict(t)
    c = _ct_client(t["client_id"], ids)
    if a.get("dismiss"):
        db.x("UPDATE ct_topics SET status='dismissed' WHERE id=?", (t["id"],))
        _note("Dismissed a blog topic")
        return {"dismissed": True}
    try:
        iid = pick_topic(t, c, g.user["email"], role, _str(a, "override_reason", 300))
    except PickError as e:
        raise ToolError(str(e)) from None
    _note(f"Used a blog topic · {c['name']}")
    return {"item_id": iid, "note": "It's now this month's item at the Idea stage. Call blog_write_draft next."}


def _item(iid, ids):
    from .content import publish as P
    P.ensure()
    it = db.q("SELECT * FROM ct_items WHERE id=?", (iid,), one=True)
    if not it:
        raise ToolError("No blog item with that id.")
    it = dict(it)
    return it, _ct_client(it["client_id"], ids)


def t_blog_item(a):
    role, ids = _ct()
    from .content import publish as P
    from .content.core import STAGE_LABEL
    it, c = _item(_int(a, "item_id"), ids)
    ctx = P.item_context(it, c)
    v = P.latest_version(it["id"])
    rep = json.loads(v["facts"] or "{}") if v else {}
    _note(f"Read blog item · {c['name']}")
    return {"item_id": it["id"], "client": c["name"], "kind": it["kind"], "stage": STAGE_LABEL.get(it["stage"], it["stage"]),
            "title": it["title"], "keyword": it["keyword"], "slug": it.get("slug") or ctx["slug_suggestion"],
            "version": v["n"] if v else None, "draft": json.loads(v["body"] or "{}") if v else None,
            "automated_checks": {"passed": (v or {}).get("text_status") == "pass", "blocking": rep.get("blocking"),
                                 "claims": rep.get("claims"), "issues": rep.get("issues")} if v else None,
            "finalised": ctx["final"], "finalise_blockers": ctx["blockers"],
            "images": [{"media_id": m["id"], "source": m["source"], "role": m["role"], "alt": m["alt"], "cost_usd": m.get("cost")} for m in ctx["media"]],
            "wordpress": {"connected": bool(ctx["wp"]), "post_id": it.get("wp_post_id"), "status": it.get("wp_status"), "link": it.get("wp_link")},
            "preview": _web("ct_item_preview", iid=it["id"]), "page": _web("ct_item", iid=it["id"])}


def t_blog_write(a):
    role, ids = _ct_write()
    from .content import drafting as D
    it, c = _item(_int(a, "item_id"), ids)
    if not D.rules_approved()[0]:
        raise ToolError("The writing rules aren't approved yet. A person approves them on Blog Studio's Writing rules page.")
    _pilot(c["id"])
    if it["stage"] not in ("idea", "draft", "facts"):
        raise ToolError("This item is past drafting.")
    v = _ai_errors(lambda: D.draft(it, c, by=g.user["email"], note=_str(a, "note", 600) or None))
    rep, meta = json.loads(v["facts"]), json.loads(v["meta"])
    _note(f"Wrote a blog draft · {c['name']}")
    return {"version": v["n"], "checks_passed": rep["pass"], "blocking": rep["blocking"],
            "cost_usd": round(sum((meta.get(k) or {}).get("cost") or 0 for k in ("draft", "edit", "check")), 4),
            "note": "Read it with blog_item. Unsupported claims need facts verified by a person, then blog_recheck."}


def t_blog_edit(a):
    role, ids = _ct_write()
    from .content import drafting as D, publish as P
    it, c = _item(_int(a, "item_id"), ids)
    changed = []
    if a.get("slug") is not None:
        db.x("UPDATE ct_items SET slug=?, updated_at=? WHERE id=?", (P.slugify(_str(a, "slug", 120)) or None, P.now(), it["id"]))
        changed.append("slug")
    fields = {k: str(a[k]).strip() for k in ("title", "meta_description", "body_markdown", "cta") if a.get(k) is not None}
    nv = None
    if fields:
        v = P.latest_version(it["id"])
        if not v:
            raise ToolError("There's no draft to edit yet. Call blog_write_draft first.")
        body = {**json.loads(v["body"] or "{}"), **fields}
        nv = _ai_errors(lambda: D.save_version(it, c, body, {"note": "Edited through the AI connection", "model": "edited by " + g.user["email"]},
                                               g.user["email"], "edit"))
        changed += list(fields)
    if not changed:
        raise ToolError("Nothing to change: give slug, title, meta_description, body_markdown or cta.")
    _note(f"Edited a blog · {c['name']}")
    return {"changed": changed, "version": nv["n"] if nv else None, "checks_passed": (nv["text_status"] == "pass") if nv else None,
            "note": "A changed version needs finalising again."}


def t_blog_recheck(a):
    role, ids = _ct_write()
    from .content import drafting as D, publish as P
    it, c = _item(_int(a, "item_id"), ids)
    v = P.latest_version(it["id"])
    if not v:
        raise ToolError("There's no draft yet.")
    rep = _ai_errors(lambda: D.recheck(it, c, v, by=g.user["email"]))
    _note("Rechecked a blog's claims")
    return {"checks_passed": rep["pass"], "blocking": rep["blocking"], "cost_usd": rep.get("cost")}


def t_blog_image(a):
    role, ids = _ct_write()
    from .content import publish as P
    it, c = _item(_int(a, "item_id"), ids)
    role_ = "featured" if a.get("featured", True) else "inline"
    alt = _str(a, "alt", 250)
    if a.get("ai_prompt"):
        mid = _ai_errors(lambda: P.ai_image(it, c, g.user["email"], _str(a, "ai_prompt", 600)))
        if role_ == "featured":
            db.x("UPDATE ct_media SET role='inline' WHERE item_id=? AND role='featured' AND id<>?", (it["id"], mid))
            db.x("UPDATE ct_media SET role='featured' WHERE id=?", (mid,))
        if alt:
            db.x("UPDATE ct_media SET alt=? WHERE id=?", (alt, mid))
    elif a.get("image_url"):
        url = _str(a, "image_url", 1000)
        if not url.startswith("https://"):
            raise ToolError("image_url must be an https:// address.")
        mid = P.add_media(it, c["id"], "url", g.user["email"], url=url, name=url.rsplit("/", 1)[-1][:120], alt=alt, role=role_)
    else:
        raise ToolError("Give image_url (the client's photo) or ai_prompt (an AI illustration within the monthly image cap).")
    if it.get("finalised_n"):
        db.x("UPDATE ct_items SET finalised_n=NULL, finalised_by=NULL, finalised_at=NULL, stage='facts', updated_at=? WHERE id=?", (P.now(), it["id"]))
        db.x("UPDATE ct_versions SET locked=0 WHERE item_id=?", (it["id"],))
    _note(f"Added an image · {c['name']}")
    return {"media_id": mid, "role": role_, "note": "AI illustrations are labelled as illustrations. Images changed, so finalise again."}


def t_blog_finalise(a):
    role, ids = _ct_write()
    from .content import publish as P
    it, c = _item(_int(a, "item_id"), ids)
    n = _ai_errors(lambda: P.finalise(it, c, g.user["email"]))
    _note(f"Finalised a blog · {c['name']}")
    return {"finalised_version": n, "preview": _web("ct_item_preview", iid=it["id"])}


def t_blog_push(a):
    role, ids = _ct_write()
    from .content import publish as P
    it, c = _item(_int(a, "item_id"), ids)
    res = _ai_errors(lambda: P.push_draft(it, c, g.user["email"]))
    _note(f"Sent a blog to WordPress as a draft · {c['name']}")
    return {"wordpress_post_id": res.get("id"), "draft_link": res.get("link"),
            "note": "It's a draft in WordPress. A person should check it there; publishing live is a separate step."}


def t_blog_publish(a):
    role, ids = _ct()
    if role != "admin":
        raise ToolError("Only Blog Studio admins (Delivery owners) can publish live.")
    if a.get("confirm") is not True:
        raise ToolError("Publishing live needs confirm=true, after a person has checked the WordPress draft.")
    from .content import publish as P
    it, c = _item(_int(a, "item_id"), ids)
    link, ok, note = _ai_errors(lambda: P.publish_live(it, c, g.user["email"]))
    _note(f"Published a blog live · {c['name']}")
    return {"live_url": link, "live_check_passed": ok, "live_check": note}


def t_blog_add_fact(a):
    role, ids = _ct_write()
    from .content import facts as F
    c = _ct_client(a.get("client"), ids)
    label, value = _str(a, "label", 120), _str(a, "value", 2000)
    if not label or not value:
        raise ToolError("A fact needs a label and a value.")
    fid = F.add(c["id"], _str(a, "category", 30) or "other", label, value, source=_str(a, "source", 200) or f"Added by {g.user['email']} via an AI connection",
                source_ref=_str(a, "source_url", 500) or None, by=g.user["email"])
    _note(f"Added a fact · {c['name']}")
    return {"fact_id": f"F{fid}", "status": "unverified", "note": "A person verifies facts on the client's Blog Studio page; only verified facts back claims."}


def t_blog_import_answers(a):
    role, ids = _ct_write()
    from .content import facts as F
    c = _ct_client(a.get("client"), ids)
    added, updated = F.from_questionnaires(c["id"], g.user["email"])
    _note(f"Brought questionnaire answers into facts · {c['name']}")
    return {"added": added, "updated": updated, "status": "unverified"}


# ---------------------------------------------------------------- registration
CLIENT = {"type": "string", "description": "The client: its Keystone id, name or website (keystone_clients lists them)."}
TASK = {"type": "string", "description": "The ClickUp task id (from campaigns_tasks)."}
FORM = {"type": "integer", "description": "The questionnaire's form_id (from questionnaires)."}
ITEM = {"type": "integer", "description": "The Blog Studio item_id (from blog_client)."}
STR_LIST = {"type": "array", "items": {"type": "string"}}

K_TOOLS = [
    # Delivery
    ("keystone_clients", "Keystone: list clients", t_clients, RO,
     "Every Keystone client with its delivery health (red/amber/green), open flags, account manager, SEO owner, the data sources "
     "that aren't working, last live blog and AEO score.",
     {"query": {"type": "string", "description": "Filter by name or website."},
      "status": {"type": "string", "enum": ["active", "paused", "churned", "all"], "description": "Default active."}}, [], "open"),
    ("keystone_client", "Keystone: client details", t_client, RO,
     "One client in full: health, every open flag with its owner, this month's owed vs delivered work, each data source's state "
     "(ClickUp, WordPress, Search Console, Business Profile, Analytics, Bing), latest metrics, setup gaps and recent deliverables.",
     {"client": CLIENT}, ["client"], "open"),
    ("keystone_sync", "Keystone: read a client's sources again", t_sync, W_IDEM,
     "Queue a fresh read of a client's data sources (all, or some). Read-only towards the sources; runs in the background.",
     {"client": CLIENT, "sources": dict(STR_LIST, description="Some of clickup, wordpress, gsc, gbp, ga4, bing. Default all.")}, ["client"], "open"),
    # Campaigns
    ("campaigns_tasks", "Campaigns: a client's SEO tasks", t_tasks, RO,
     "A client's SEO tasks from ClickUp (website, ads and other projects left out): status, type, assignees, start, due, overdue, "
     "priority, tags, plus the lists (and which accept changes) and statuses. Open tasks unless include_closed.",
     {"client": CLIENT, "type": {"type": "string", "description": "Task type, e.g. Content, Technical, Local & GBP, Links."},
      "status": {"type": "string"}, "assignee": {"type": "string"}, "search": {"type": "string"},
      "overdue_only": {"type": "boolean"}, "include_closed": {"type": "boolean"},
      "limit": {"type": "integer", "minimum": 1, "maximum": 300}}, ["client"], "open"),
    ("campaigns_task", "Campaigns: task details", t_task, RO,
     "One SEO task read live from ClickUp: description, comments, the list's statuses and the space's tags.",
     {"task_id": TASK}, ["task_id"], "open"),
    ("campaigns_update_task", "Campaigns: change a task in ClickUp", t_update_task, W,
     "Change an SEO task; written to ClickUp straight away and logged. Any of: status, start_date, due_date (YYYY-MM-DD, empty to "
     "clear), priority (urgent/high/normal/low, empty to clear), add/remove assignees (names), add/remove tags (the space's own; "
     "the seo tag stays), description (markdown, empty to clear). Delivery owners only, and only while Campaigns write-back allows it.",
     {"task_id": TASK, "status": {"type": "string"}, "start_date": {"type": "string"}, "due_date": {"type": "string"},
      "priority": {"type": "string"}, "add_assignees": STR_LIST, "remove_assignees": STR_LIST, "add_tags": STR_LIST,
      "remove_tags": STR_LIST, "description": {"type": "string"}}, ["task_id"], "open"),
    ("campaigns_comment", "Campaigns: comment on a task", t_comment, W,
     "Post a comment on an SEO task in ClickUp, starting \"Posted from Keystone by\" and your name. Delivery owners only.",
     {"task_id": TASK, "text": {"type": "string"}}, ["task_id", "text"], "open"),
    ("campaigns_create_task", "Campaigns: create a task", t_create_task, W,
     "Create a task in one of a client's SEO lists in ClickUp. Delivery owners only.",
     {"client": CLIENT, "name": {"type": "string"}, "list": {"type": "string", "description": "List id or name (campaigns_tasks shows writable lists)."},
      "status": {"type": "string"}, "due_date": {"type": "string"}, "assignee": {"type": "string"}}, ["client", "name"], "open"),
    # Questionnaires
    ("questionnaires", "Questionnaires: list", t_questionnaires, RO,
     "Content questionnaires (all, or one client's): status (Draft ready, Sent, Opened, Partly answered, Answered, Closed), "
     "questions answered and services researched.",
     {"client": CLIENT}, [], "open"),
    ("questionnaire", "Questionnaires: details", t_questionnaire, RO,
     "One questionnaire: the research behind it, every question (with what it feeds), the client's answers and which are "
     "confirmed, the private link and its state, and the photos folder.",
     {"form_id": FORM}, ["form_id"], "open"),
    ("questionnaire_start", "Questionnaires: start one", t_questionnaire_start, W,
     "Start a client questionnaire: Keystone researches Google Trends, People also ask and Search Console for the client's area "
     "and drafts 20-30 questions (a minute or two). Spends a few cents, never past the client's monthly cap. Delivery owners only.",
     {"client": CLIENT, "city": {"type": "string"}, "state": {"type": "string", "description": "State or province."},
      "services": dict(STR_LIST, description="1-5 services the client actually offers."), "areas": STR_LIST,
      "run": {"type": "boolean", "description": "Start the research now (default true)."}}, ["client", "city", "state", "services"], "open"),
    ("questionnaire_edit", "Questionnaires: edit questions", t_questionnaire_edit, W,
     "Edit a draft questionnaire's questions: edit, add, remove, restore, move_up or move_down. Delivery owners only.",
     {"form_id": FORM, "action": {"type": "string", "enum": ["edit", "add", "remove", "restore", "move_up", "move_down"]},
      "question_id": {"type": "integer"}, "text": {"type": "string"}, "help": {"type": "string"},
      "kind": {"type": "string", "enum": ["long", "short", "choice", "yesno", "number", "date"]}, "options": STR_LIST,
      "section": {"type": "string"}}, ["form_id", "action"], "open"),
    ("questionnaire_link", "Questionnaires: the client link", t_questionnaire_link, W,
     "get the private link and the message to send; publish a draft (makes the link, 60 days, no login); close it; or new_link "
     "(the old one stops working). Keystone never sends anything to the client. Changes: Delivery owners only.",
     {"form_id": FORM, "action": {"type": "string", "enum": ["get", "publish", "close", "new_link"]}}, ["form_id", "action"], "open"),
    ("questionnaire_confirm_answers", "Questionnaires: confirm answers", t_confirm_answers, W,
     "Mark the client's answers as checked by the team (all, or some). Confirmed answers go into Blog Studio's facts sheet as "
     "unverified facts. Delivery owners only.",
     {"form_id": FORM, "question_ids": {"type": "array", "items": {"type": "integer"}}}, ["form_id"], "open"),
    # Blog Studio
    ("blog_clients", "Blog Studio: clients this month", t_blog_clients, RO,
     "Every client's blogs and GBP posts this month: owed, approved, live and checked, who's behind, and which are pilot clients.",
     {}, [], "blog"),
    ("blog_client", "Blog Studio: one client", t_blog_client, RO,
     "A client's blog queue, topic ideas (with evidence and clashes), facts sheet, words to avoid, WordPress connection and AI spend against the caps.",
     {"client": CLIENT}, ["client"], "blog"),
    ("blog_suggest_topics", "Blog Studio: research topic ideas", t_blog_suggest, W,
     "Research new topic ideas (live research, Search Console, questionnaire trends, AEO gaps, existing posts; about a minute, a few "
     "cents within the client's text cap). Pilot clients only.",
     {"client": CLIENT, "kind": {"type": "string", "enum": ["blog", "gbp_post"]}}, ["client"], "blog"),
    ("blog_use_topic", "Blog Studio: use or dismiss a topic", t_blog_use_topic, W,
     "Use a suggested topic (it becomes this month's next item) or dismiss it. A topic that clashes with an existing page needs override_reason.",
     {"topic_id": {"type": "integer"}, "override_reason": {"type": "string"}, "dismiss": {"type": "boolean"}}, ["topic_id"], "blog"),
    ("blog_item", "Blog Studio: a blog in full", t_blog_item, RO,
     "A blog item: the latest draft (title, meta, body, FAQs, call to action, links), the automated claims check, what still blocks "
     "finalising, images, WordPress status and the website-style preview link.",
     {"item_id": ITEM}, ["item_id"], "blog"),
    ("blog_write_draft", "Blog Studio: write a draft", t_blog_write, W,
     "Write (or rewrite) the draft from the facts sheet and the approved writing rules, then run the claims check (1-2 minutes, "
     "a few cents within the text cap). Pilot clients only.",
     {"item_id": ITEM, "note": {"type": "string", "description": "What to change in this version."}}, ["item_id"], "blog"),
    ("blog_edit", "Blog Studio: edit a blog", t_blog_edit, W,
     "Edit the slug, title, meta description, body (markdown) or call to action. Text changes make a new, re-checked version.",
     {"item_id": ITEM, "slug": {"type": "string"}, "title": {"type": "string"}, "meta_description": {"type": "string"},
      "body_markdown": {"type": "string"}, "cta": {"type": "string"}}, ["item_id"], "blog"),
    ("blog_recheck", "Blog Studio: check claims again", t_blog_recheck, W,
     "Run the claims check again on the latest version (after facts were verified).", {"item_id": ITEM}, ["item_id"], "blog"),
    ("blog_add_image", "Blog Studio: add an image", t_blog_image, W,
     "Add the client's own photo (image_url) or an AI illustration (ai_prompt, within the $15 monthly image cap and only while AI "
     "images are switched on). Featured by default; give alt text.",
     {"item_id": ITEM, "image_url": {"type": "string"}, "ai_prompt": {"type": "string"}, "alt": {"type": "string"},
      "featured": {"type": "boolean"}}, ["item_id"], "blog"),
    ("blog_finalise", "Blog Studio: finalise", t_blog_finalise, W,
     "Lock the latest version once the checks pass and title, meta, slug and a featured image with alt text are set.",
     {"item_id": ITEM}, ["item_id"], "blog"),
    ("blog_push_to_wordpress", "Blog Studio: send to WordPress as a draft", t_blog_push, W,
     "Upload the images and create (or update) the post as a WordPress draft. Needs the client's WordPress connection.",
     {"item_id": ITEM}, ["item_id"], "blog"),
    ("blog_publish_live", "Blog Studio: publish live", t_blog_publish, dict(W, destructiveHint=True),
     "Publish the WordPress draft live, then check the live post. Needs confirm=true, a Blog Studio admin, and someone other "
     "than the person who finalised it. Only after a person has checked the draft.",
     {"item_id": ITEM, "confirm": {"type": "boolean"}}, ["item_id", "confirm"], "blog"),
    ("blog_add_fact", "Blog Studio: add a fact", t_blog_add_fact, W,
     "Add a fact to a client's facts sheet (unverified until a person verifies it). Categories: service, area, business, credential, "
     "warranty, pricing, process, proof, people, local, faq, contact, voice, other.",
     {"client": CLIENT, "category": {"type": "string"}, "label": {"type": "string"}, "value": {"type": "string"},
      "source": {"type": "string"}, "source_url": {"type": "string"}}, ["client", "label", "value"], "blog"),
    ("blog_import_questionnaire_answers", "Blog Studio: bring in questionnaire answers", t_blog_import_answers, W,
     "Bring the client's confirmed questionnaire answers into the facts sheet (unverified).", {"client": CLIENT}, ["client"], "blog"),
]

GATES = {"open": _can_open, "blog": _ct_gate}
for name, title, fn, ann, desc, props, req, gate in K_TOOLS:
    TOOLS.append((name, title, fn, ann, desc, props, req))
    TOOL_GATES[name] = GATES[gate]
