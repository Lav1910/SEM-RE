"""SEO tasks pages (change 101). Everyone who can open Delivery can look and refresh; only Delivery owners can change
tasks (written back to ClickUp under the write-back switch), switch lists or tasks in or out of SEO, or change settings.
"""
import json
import logging

from flask import abort, flash, g, jsonify, redirect, render_template, request, url_for

from webapp import db
from webapp.app import PUBLIC_URL, app

from . import data, seo, sync
from .core import can_edit, enabled, now
from .sources import clickup
from .views import VIEWER_POSTS, _fmt_ago, cc_required, logos

log = logging.getLogger("hbm.cc.seo")
VIEWER_POSTS.update({"cc_seo_refresh"})  # refreshing only reads ClickUp again


def _fmt_ts(ts):
    """A ClickUp date (seconds) as 'Dec 18', with the year when it isn't this year; '—' when there's none."""
    if not ts:
        return "—"
    from .core import ts_date, today
    d = ts_date(ts)
    return f"{d:%b} {d.day}" + (f", {d.year}" if d.year != today().year else "")


app.jinja_env.globals["cc_fmt_ts"] = _fmt_ts
app.jinja_env.globals["type_labels"] = seo.TYPE_LABELS


def _owner():
    return can_edit(getattr(g, "user", None))


def _client(cid):
    c = db.q("SELECT * FROM cc_clients WHERE id=?", (cid,), one=True)
    if not c:
        abort(404)
    return data.d(c)


def _sweep(force=False, why="campaigns sweep"):
    """Queue background ClickUp reads for out-of-date clients and start a worker for them (change 103)."""
    try:
        n = seo.sweep(force=force, why=why)
    except Exception:  # noqa: BLE001  (a page must never fail because the sweep did)
        log.exception("Campaigns sweep failed")
        return 0
    if n:
        from webapp import jobs
        jobs.kick(PUBLIC_URL or request.host_url)
    return n


def _json_error(msg, code=400):
    return jsonify({"ok": False, "error": msg}), code


@app.route("/delivery/seo")
@cc_required
def cc_seo():
    if clickup.connected():
        _sweep()
    reading = seo.reading_now()
    rows = seo.clients_overview()
    P = data.people()
    for r in rows:
        r["am"] = (P.get(r["am_id"]) or {}).get("name")
        r["initials"] = "".join(w[0] for w in (r["name"] or "?").split()[:2]).upper()
    q = (request.args.get("q") or "").strip().lower()
    shown = [r for r in rows if not q or q in (r["name"] + " " + (r["domain"] or "")).lower()]
    return render_template("cc_seo.html", rows=shown, total=len(rows), q=q, L=logos(), S=seo.settings(), clickup_on=clickup.connected(),
                           fmt_ago=_fmt_ago, linked=sum(1 for r in rows if r["clickup_folder"]), reading=reading, live=bool(seo.webhook()))


@app.route("/delivery/seo/<int:cid>")
@cc_required
def cc_seo_client(cid):
    c = _client(cid)
    if clickup.connected():
        _sweep()
    b = seo.board(cid)
    S = seo.settings()
    test_list = S["test_list"]
    return render_template("cc_seo_client.html", c=c, b=b, L=logos(), S=S, owner=_owner(), cc_client_id=cid,
                           folder_url=seo.folder_url(c["clickup_folder"]), fmt_ago=_fmt_ago, clickup_on=clickup.connected(),
                           writable_lists={l["list_id"] for l in b["lists"] if l["is_seo"] and (S["write_mode"] == "on" or (S["write_mode"] == "test" and l["list_id"] == test_list))})


@app.route("/delivery/seo/<int:cid>/refresh", methods=["POST"])
@cc_required
def cc_seo_refresh(cid):
    c = _client(cid)
    if not c["clickup_folder"]:
        return _json_error("This client has no ClickUp folder linked. Link it on the client's Delivery page.")
    from aeo import kv
    key = f"cc_seo_reading:{cid}"
    started = {}

    def claim(cur):  # one read of a client's folder at a time (two tabs, or two people, opening the same client)
        if cur and now() - float(cur) < 300:
            return None
        started["at"] = now()
        return started["at"]
    kv.update(key, claim, None)
    if not started:
        return jsonify({"ok": True, "busy": True, "note": "Already reading this client's ClickUp folder"})
    calls = [0]
    try:
        note = sync.sync_clickup(c, calls)
    except clickup.NotConnected:
        return _json_error("ClickUp isn't connected on the server (CLICKUP_API_TOKEN).", 503)
    except clickup.ClickUpError as e:
        data.set_source(cid, "clickup", "error", str(e)[:300])
        return _json_error(f"ClickUp: {e}", 502)
    finally:
        kv.update(key, lambda _: 0, None)
    try:
        data.recompute(cid)
    except Exception:  # noqa: BLE001
        log.exception("recompute after SEO refresh failed for client %s", cid)
    return jsonify({"ok": True, "note": note, "calls": calls[0], "at": now()})


@app.route("/delivery/seo/task/<task_id>")
@cc_required
def cc_seo_task(task_id):
    """A task's details for the drawer, read live from ClickUp: description, comments and its list's statuses."""
    row = db.q("SELECT client_id, list_id FROM cc_tasks WHERE task_id=?", (task_id,), one=True)
    if not row:
        abort(404)
    out = {"ok": True, "owner": _owner()}
    try:
        t = clickup.task(task_id)
        out["description"] = (t.get("markdown_description") or t.get("text_content") or t.get("description") or "")[:20000]
        out["priority"] = (t.get("priority") or {}).get("priority") if isinstance(t.get("priority"), dict) else None
        seo.store_task(row["client_id"], t)  # opening a task also brings it up to date here
        out["tag_colors"] = {str(g.get("name") or ""): {"fg": g.get("tag_fg") or "", "bg": g.get("tag_bg") or ""} for g in t.get("tags") or []}
        out["space_tags"] = seo.space_tags(str((t.get("space") or {}).get("id") or ""))
        out["comments"] = clickup.comments(task_id)
        out["statuses"] = seo.statuses_for(row["list_id"]) if row["list_id"] else []
    except clickup.NotConnected:
        return _json_error("ClickUp isn't connected on the server.", 503)
    except clickup.ClickUpError as e:
        return _json_error(f"ClickUp: {e}", 502)
    out["members"] = [{"id": m["id"], "name": m["name"], "initials": m["initials"], "color": m["color"]} for m in seo.members()]
    out["task"] = _task_view(task_id)
    return jsonify(out)


def _task_view(task_id):
    t = db.q(f"SELECT {seo.TASK_COLS} FROM cc_tasks WHERE task_id=?", (task_id,), one=True)
    if not t:
        return None
    t = dict(t)
    people = {r["id"]: dict(r) for r in db.q("SELECT id, name, clickup_id FROM cc_people")}
    look = {str(m["id"]): m for m in seo.members()}
    t["people"] = []
    for p in seo._json(t["assignees"], []):
        cu = (people.get(p.get("id")) or {}).get("clickup_id")
        m = look.get(str(cu or "")) or {}
        t["people"].append({"name": p.get("name") or m.get("name"), "clickup_id": cu, "initials": m.get("initials") or "", "color": m.get("color") or ""})
    t["tags"] = seo._json(t["tags"], [])
    par = db.q("SELECT name FROM cc_tasks WHERE task_id=?", (t["parent"],), one=True) if t["parent"] else None
    t["parent_name"] = par["name"] if par else None
    t["type"] = seo.task_type(t["name"], t["parent_name"], t["list_name"], t["tags"])
    t["type_label"] = seo.TYPE_LABELS[t["type"]]
    return {k: t[k] for k in ("task_id", "name", "list_name", "list_id", "status", "status_type", "status_color", "due", "start",
                              "priority", "url", "people", "tags", "parent_name", "type", "type_label", "date_updated")}


@app.route("/delivery/seo/task/<task_id>/write", methods=["POST"])
@cc_required
def cc_seo_task_write(task_id):
    if not _owner():
        return _json_error("Only Delivery owners can change tasks.", 403)
    f = request.form
    what = f.get("what")
    try:
        if what == "status":
            seo.set_status(task_id, f.get("value"), g.user["email"])
        elif what in ("due", "start"):
            seo.set_date(task_id, what, f.get("value") or "", g.user["email"])
        elif what in ("assignee_add", "assignee_remove"):
            seo.set_assignee(task_id, f.get("value"), what == "assignee_add", g.user["email"])
        elif what == "priority":
            seo.set_priority(task_id, f.get("value"), g.user["email"])
        elif what == "description":
            seo.set_description(task_id, f.get("value"), g.user["email"])
        elif what in ("tag_add", "tag_remove"):
            seo.set_tag(task_id, f.get("value"), what == "tag_add", g.user["email"])
        elif what == "comment":
            seo.comment(task_id, f.get("value"), g.user["email"], g.user["name"] or g.user["email"])
        else:
            return _json_error("Unknown change.")
    except seo.WriteRefused as e:
        return _json_error(str(e), 409)
    except ValueError:
        return _json_error("That date isn't valid.")
    except clickup.NotConnected:
        return _json_error("ClickUp isn't connected on the server.", 503)
    except clickup.ClickUpError as e:
        return _json_error(f"Nothing changed in Keystone. {e}", 502)
    out = {"ok": True, "task": _task_view(task_id)}
    if what == "description":  # read back what ClickUp now holds, so the panel shows its version
        try:
            live = clickup.task(task_id)
            out["description"] = (live.get("markdown_description") or live.get("text_content") or live.get("description") or "")[:20000]
        except clickup.ClickUpError:
            out["description"] = (f.get("value") or "").strip()
    if what == "comment":
        try:
            out["comments"] = clickup.comments(task_id)
        except clickup.ClickUpError:
            out["comments"] = None
    return jsonify(out)


@app.route("/delivery/seo/list/<list_id>/task", methods=["POST"])
@cc_required
def cc_seo_create(list_id):
    if not _owner():
        return _json_error("Only Delivery owners can create tasks.", 403)
    f = request.form
    try:
        row = seo.create_task(list_id, f.get("name"), g.user["email"], status=f.get("status") or None, due=f.get("due") or None,
                              assignee=f.get("assignee") or None)
    except seo.WriteRefused as e:
        return _json_error(str(e), 409)
    except ValueError:
        return _json_error("That date isn't valid.")
    except clickup.NotConnected:
        return _json_error("ClickUp isn't connected on the server.", 503)
    except clickup.ClickUpError as e:
        return _json_error(f"Nothing was created. {e}", 502)
    return jsonify({"ok": True, "task": _task_view(row["task_id"]) if row else None})


@app.route("/delivery/seo/list/<list_id>/seo", methods=["POST"])
@cc_required
def cc_seo_list_toggle(list_id):
    row = db.q("SELECT client_id FROM cc_lists WHERE list_id=?", (list_id,), one=True)
    if not row:
        abort(404)
    v = request.form.get("seo")
    seo.set_list_seo(list_id, None if v == "auto" else v == "1", g.user["email"])
    data.log_change(row["client_id"], "cc_lists", list_id, "seo", None, v, g.user["email"])
    return redirect(url_for("cc_seo_client", cid=row["client_id"]) + "#lists")


@app.route("/delivery/seo/task/<task_id>/seo", methods=["POST"])
@cc_required
def cc_seo_task_toggle(task_id):
    row = db.q("SELECT client_id FROM cc_tasks WHERE task_id=?", (task_id,), one=True)
    if not row:
        abort(404)
    v = request.form.get("seo")
    seo.set_task_seo(task_id, None if v == "auto" else v == "1", g.user["email"])
    data.log_change(row["client_id"], "cc_tasks", task_id, "seo", None, v, g.user["email"])
    if request.form.get("ajax"):
        return jsonify({"ok": True})
    return redirect(url_for("cc_seo_client", cid=row["client_id"]))


@app.route("/delivery/seo/settings", methods=["GET", "POST"])
@cc_required
def cc_seo_settings():
    if request.method == "POST":
        act = request.form.get("action")
        try:
            if act == "write":
                mode = request.form.get("write_mode")
                if mode in dict(seo.MODES):
                    tl = request.form.get("test_list") or None
                    if tl and not db.q("SELECT 1 FROM cc_lists WHERE list_id=?", (tl,), one=True):
                        tl = None
                    seo.save_settings(g.user["email"], write_mode=mode, test_list=tl)
                    data.log_change(None, "settings", "seo_write", "write_mode", None, f"{mode} {tl or ''}".strip(), g.user["email"])
                    flash("Saved.", "ok")
            elif act == "webhook_on":
                base = (PUBLIC_URL or request.host_url).rstrip("/")
                if "127.0.0.1" in base or "localhost" in base:
                    flash("Live updates need the live Keystone address: ClickUp can't reach this computer.", "bad")
                else:
                    seo.webhook_connect(base + url_for("cc_clickup_webhook"), g.user["email"])
                    flash("Live updates are on: ClickUp now tells Keystone about task changes within seconds.", "ok")
            elif act == "webhook_off":
                seo.webhook_disconnect(g.user["email"])
                flash("Live updates are off.", "ok")
            elif act == "read_all":
                n = _sweep(force=True, why="read every client")
                flash(f"Reading {n} clients' ClickUp folders in the background. The clients page shows each one as it finishes.", "ok")
            elif act == "members":
                n = len(seo.members(refresh=True))
                flash(f"{n} ClickUp workspace members read.", "ok")
        except seo.WriteRefused as e:
            flash(str(e), "bad")
        except (clickup.ClickUpError, clickup.NotConnected) as e:
            flash(f"ClickUp: {e}", "bad")
        return redirect(url_for("cc_seo_settings"))
    lists = [dict(r) for r in db.q("""SELECT l.list_id, l.name, c.name AS client FROM cc_lists l JOIN cc_clients c ON c.id=l.client_id
                                      ORDER BY LOWER(c.name), LOWER(l.name)""")]
    writes = [dict(r) for r in db.q("""SELECT w.*, c.name AS client FROM cc_clickup_writes w LEFT JOIN cc_clients c ON c.id=w.client_id
                                       ORDER BY w.at DESC LIMIT 40""")]
    for w in writes:
        w["detail_j"] = seo._json(w["detail"], {})
    return render_template("cc_seo_settings.html", S=seo.settings(), modes=seo.MODES, lists=lists, writes=writes, owner=_owner(),
                           wh=seo.webhook(), fmt_ago=_fmt_ago, public=PUBLIC_URL)


@app.route("/delivery/clickup/webhook", methods=["POST"])
def cc_clickup_webhook():
    """ClickUp's live updates. Signed with the secret ClickUp gave when the webhook was created; anything else is refused."""
    if not enabled():
        abort(404)
    raw = request.get_data(cache=True) or b""
    if not seo.webhook_valid(raw, request.headers.get("X-Signature", "")):
        return jsonify({"ok": False}), 401
    try:
        payload = json.loads(raw.decode("utf-8") or "{}")
    except ValueError:
        return jsonify({"ok": False}), 400
    try:
        done = seo.webhook_event(payload)
    except (clickup.ClickUpError, clickup.NotConnected) as e:
        log.warning("ClickUp webhook: %s", e)
        return jsonify({"ok": False}), 502  # ClickUp retries later
    return jsonify({"ok": True, "result": done})
