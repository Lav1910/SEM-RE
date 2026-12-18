"""Content module pages (change 100, phases 0 and 1). Every route checks the person's role on the server and answers
"not found" to anyone without one. Nothing here writes to ClickUp or to a client's website; the only outside calls are
the provider "Test" buttons on the AI settings page (one tiny request each, logged with its cost)."""
import functools
import hashlib
import json
import os

from flask import abort, flash, g, redirect, render_template, request, url_for

from webapp import db, markdown
from webapp.app import app
from webapp.cc import data as cc_data
from webapp.cc.core import gbp_live, month_label, month_of, today, track_from
from webapp.cc.views import LOGO_TYPES, _fmt_ago, _fmt_date, logos

from . import ai, board
from .core import (KIND_LABEL, KIND_ONE, KINDS, ROLE_LABEL, ROLES, STAGE_LABEL, STAGES, TIERS, client_ids_for, client_settings,
                   enabled, ensure, log, now, role_of, save_settings, settings, tier)

RULES_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "docs", "content-writing-rules.md")


def ct_required(*roles):
    def deco(f):
        @functools.wraps(f)
        def w(*a, **k):
            if not enabled():
                abort(404)
            ensure()
            role, members = role_of(getattr(g, "user", None))
            if not role or (roles and role not in roles):
                abort(404)
            g.ct_role, g.ct_members = role, members
            g.ct_clients = client_ids_for(role, members)
            return f(*a, **k)
        return w
    return deco


def _may_see(cid):
    return g.ct_clients is None or cid in g.ct_clients


def _me():
    return g.user["email"]


def _my_person_id():
    r = db.q("SELECT id FROM cc_people WHERE LOWER(email)=? AND active=1", (g.user["email"].lower(),), one=True)
    return r["id"] if r else None


def _can_open():
    if not enabled():
        return False
    try:
        ensure()
        return bool(role_of(getattr(g, "user", None))[0])
    except Exception:
        return False


app.jinja_env.globals["ct_can_open"] = _can_open


@app.context_processor
def _ct_ctx():
    if not request.path.startswith("/content"):
        return {}
    return {"STAGES": STAGES, "STAGE_LABEL": STAGE_LABEL, "KINDS": KINDS, "KIND_LABEL": KIND_LABEL, "KIND_ONE": KIND_ONE,
            "ROLE_LABEL": ROLE_LABEL, "month_label": month_label, "fmt_date": _fmt_date, "fmt_ago": _fmt_ago,
            "ct_tab": request.endpoint, "ct_role": getattr(g, "ct_role", None), "ct_nav": _nav}


def _nav():
    ids = getattr(g, "ct_clients", None)
    rows = [dict(r) for r in db.q("SELECT id, name FROM cc_clients WHERE status='active' ORDER BY LOWER(name)")]
    return [r for r in rows if ids is None or r["id"] in ids]


# ---------------------------------------------------------------- data for the screens
KIND_KEYS = tuple(k for k, _ in KINDS)
HISTORY_ROWS = 40  # newest first; "Show all" lists the rest


def _group(rows, key="client_id"):
    out = {}
    for r in rows:
        out.setdefault(r[key], []).append(dict(r))
    return out


def _load(client_ids, month, all_history=False):
    """Clients, scope, deliverables, deliverable tasks and module items: a handful of queries for any number of clients."""
    if not client_ids:
        return {}
    ph = ",".join("?" for _ in client_ids)
    ids = list(client_ids)
    kinds = list(KIND_KEYS)
    clients = {r["id"]: dict(r) for r in db.q(f"SELECT * FROM cc_clients WHERE id IN ({ph})", ids)}
    scope = _group(db.q(f"SELECT * FROM cc_scope WHERE client_id IN ({ph})", ids))
    dl_where = "" if all_history else " AND month=?"
    dl = _group(db.q(f"SELECT * FROM cc_deliverables WHERE client_id IN ({ph}) AND item IN (?,?){dl_where}",
                     ids + kinds + ([] if all_history else [month])))
    tasks = _group(db.q(f"SELECT task_id, client_id, item, due, parent, status, status_type, url, name FROM cc_tasks WHERE client_id IN ({ph}) AND item IN (?,?)",
                        ids + kinds))
    items = _group(db.q(f"SELECT * FROM ct_items WHERE client_id IN ({ph})", ids))
    srcs = _group(db.q(f"SELECT client_id, source, state, detail FROM cc_sources WHERE client_id IN ({ph}) AND source='gbp'", ids))
    return {cid: {"client": c, "scope": scope.get(cid, []), "deliverables": dl.get(cid, []), "tasks": tasks.get(cid, []),
                  "items": items.get(cid, []), "gbp": gbp_live({s["source"]: s for s in srcs.get(cid, [])})}
            for cid, c in clients.items()}


def _month_view(x, month):
    return board.client_month(x["client"], x["scope"], [d for d in x["deliverables"] if d["month"] == month], x["tasks"],
                              x["items"], month, today(), track_from(), x["gbp"])


def _needs_me(items, client, me_person):
    """Items waiting on this person's approval (AM review on their clients; admins also cover clients without an AM)."""
    if g.ct_role == "client":
        return [i for i in items if i["stage"] == "client_review"]
    mine = g.ct_role == "am" and client.get("am_id") == me_person or g.ct_role == "admin" and (not client.get("am_id") or client.get("am_id") == me_person)
    return [i for i in items if i["stage"] == "am_review"] if mine else []


# ---------------------------------------------------------------- pages
@app.route("/content")
@ct_required()
def ct_home():
    if g.ct_role == "developer":
        return redirect(url_for("ct_ready"))
    if g.ct_role == "client":
        return redirect(url_for("ct_portal"))
    month = month_of(today())
    ids = [r["id"] for r in db.q("SELECT id FROM cc_clients WHERE status='active'") if _may_see(r["id"])]
    P = cc_data.people()
    me = _my_person_id()
    rows = []
    for cid, x in _load(ids, month).items():
        mv = _month_view(x, month)
        c = x["client"]
        rows.append({"c": c, "mv": mv, "tier": tier(c.get("package")), "am": (P.get(c.get("am_id")) or {}).get("name"),
                     "needs": len(_needs_me(x["items"], c, me)),
                     "initials": "".join(w[0] for w in (c["name"] or "?").split()[:2]).upper()})
    f = {k: request.args.get(k, "") for k in ("am", "colour", "tier", "needs", "q")}
    counts = {k: sum(1 for r in rows if r["mv"]["colour"] == k) for k in ("red", "amber", "green", "grey")}
    shown = [r for r in rows
             if (not f["am"] or str(r["c"].get("am_id") or "none") == f["am"]) and (not f["colour"] or r["mv"]["colour"] == f["colour"])
             and (not f["tier"] or (r["tier"] or "none") == f["tier"]) and (not f["needs"] or r["needs"])
             and (not f["q"] or f["q"].lower() in (r["c"]["name"] + " " + (r["c"].get("domain") or "")).lower())]
    order = {"red": 0, "amber": 1, "grey": 2, "green": 3}
    shown.sort(key=lambda r: (order[r["mv"]["colour"]], r["c"]["name"].lower()))
    ams = sorted({(r["c"].get("am_id"), r["am"]) for r in rows if r["c"].get("am_id")}, key=lambda a: (a[1] or "").lower())
    return render_template("ct_clients.html", rows=shown, total=len(rows), counts=counts, f=f, ams=ams, tiers=TIERS,
                           month=month, L=logos(), me=me)


def _wp(cid):
    from . import publish as P
    P.ensure()
    return P.wp_conn(cid)


@app.route("/content/clients/<int:cid>")
@ct_required("admin", "am")
def ct_client(cid):
    if not _may_see(cid):
        abort(404)
    month = month_of(today())
    x = _load([cid], month, all_history=True).get(cid)
    if not x:
        abort(404)
    c = x["client"]
    mv = _month_view(x, month)
    P = cc_data.people()
    cs = client_settings([cid])[cid]
    queue = sorted(x["items"], key=lambda i: (board.STAGE_INDEX.get(i["stage"], 0), i["month"], i["kind"], i["slot"]))
    events = [dict(r) for r in db.q("SELECT * FROM ct_events WHERE client_id=? ORDER BY at DESC LIMIT 20", (cid,))]
    from . import drafting as D, facts as F, topics as T
    me = _my_person_id()
    fl = F.for_client(cid, include_rejected=True)
    for f in fl:
        f["can_verify"] = F.can_verify(f["category"], c, g.ct_role, me)
        f["am_only"] = F.am_only(f["category"])
    tp = {k: T.for_client(cid, k) for k in KIND_KEYS}
    runs = {k: T.last_run(cid, k) for k in KIND_KEYS}
    left, cap_t = ai.headroom(cid, "text")
    left_i, cap_i = ai.headroom(cid, "image")
    hist = board.history(x["deliverables"], x["items"])
    dated = [h for h in hist if not h["baseline"]]
    show_all = request.args.get("history") == "all"
    return render_template("ct_client.html", c=c, mv=mv, history=dated if show_all else dated[:HISTORY_ROWS], history_n=len(dated),
                           baseline=[h for h in hist if h["baseline"]], show_all=show_all, queue=queue,
                           P=P, cs=cs, people=[p for p in P.values() if p.get("active")], am=(P.get(c.get("am_id")) or {}).get("name"),
                           tier=tier(c.get("package")), L=logos(), month=month, events=events, ct_client_id=cid,
                           spend={"text": cap_t - left, "text_cap": cap_t, "image": cap_i - left_i, "image_cap": cap_i},
                           tasks_n=len(x["tasks"]), gbp=x["gbp"], facts=fl, topics=tp, runs=runs, rules_ok=D.rules_approved()[0],
                           qn_pending=F.qn_pending(cid), wp=_wp(cid),
                           fact_counts={"verified": sum(1 for f in fl if f["status"] == "verified"),
                                        "unverified": sum(1 for f in fl if f["status"] == "unverified")})


@app.route("/content/clients/<int:cid>/settings", methods=["POST"])
@ct_required("admin")
def ct_client_settings(cid):
    if not db.q("SELECT 1 FROM cc_clients WHERE id=?", (cid,), one=True):
        abort(404)
    before = client_settings([cid])[cid]
    poster = request.form.get("poster") or None
    if poster and not db.q("SELECT 1 FROM cc_people WHERE id=?", (int(poster),), one=True):
        poster = None
    avoid = ", ".join(w.strip() for w in (request.form.get("avoid_words") or "").split(",") if w.strip())[:500] or None
    vals = {"client_reviews": 1 if request.form.get("client_reviews") == "1" else 0, "poster_person_id": int(poster) if poster else None,
            "pilot": 1 if request.form.get("pilot") == "1" else 0, "avoid_words": avoid}
    db.upsert("ct_client_settings", {"client_id": cid, **vals, "updated_by": _me(), "updated_at": now()}, ["client_id"])
    log("client_settings", client_id=cid, actor=_me(), role=g.ct_role,
        detail={"before": {k: before[k] for k in ("client_reviews", "poster_person_id", "pilot", "avoid_words")}, "after": vals})
    flash("Saved.", "ok")
    return redirect(url_for("ct_client", cid=cid) + "#settings")


@app.route("/content/clients/<int:cid>/logo")
@ct_required()
def ct_logo(cid):
    if not _may_see(cid):
        abort(404)
    r = db.q("SELECT content, mime FROM cc_logos WHERE client_id=?", (cid,), one=True)
    if not r or r["content"] is None or r["mime"] not in LOGO_TYPES:
        abort(404)
    resp = app.response_class(bytes(r["content"]), mimetype=r["mime"])
    resp.headers["Cache-Control"] = "private, max-age=86400"
    resp.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    return resp


@app.route("/content/ready")
@ct_required("admin", "developer")
def ct_ready():
    rows = [dict(r) for r in db.q("""SELECT i.*, c.name AS client FROM ct_items i JOIN cc_clients c ON c.id=i.client_id
                                     WHERE i.stage='ready' ORDER BY i.due""")]
    return render_template("ct_ready.html", rows=rows)


@app.route("/content/portal")
@ct_required("client")
def ct_portal():
    names = [r["name"] for r in db.q(f"SELECT name FROM cc_clients WHERE id IN ({','.join('?' for _ in g.ct_clients) or 'NULL'})",
                                     list(g.ct_clients))] if g.ct_clients else []
    return render_template("ct_portal.html", names=names)


# ---------------------------------------------------------------- team (roles)
@app.route("/content/team", methods=["GET", "POST"])
@ct_required("admin")
def ct_team():
    if request.method == "POST":
        act = request.form.get("action")
        if act == "add":
            email = (request.form.get("email") or "").strip().lower()
            role = request.form.get("role")
            u = db.q("SELECT id, email FROM users WHERE LOWER(email)=? AND active=1", (email,), one=True)
            if role not in dict(ROLES) or not u:
                flash("That person needs a Keystone account first (they sign in once), and a role.", "bad")
                return redirect(url_for("ct_team"))
            cid = int(request.form.get("client_id") or 0) or None
            pid = int(request.form.get("person_id") or 0) or None
            if role == "client" and not cid:
                flash("A client login needs its client.", "bad")
                return redirect(url_for("ct_team"))
            if role == "am" and not pid:
                flash("Pick which account manager this is, so they see their own clients.", "bad")
                return redirect(url_for("ct_team"))
            db.x("DELETE FROM ct_members WHERE user_id=?", (u["id"],))  # one role per person
            db.x("INSERT INTO ct_members (user_id, role, client_id, person_id, added_by, added_at) VALUES (?,?,?,?,?,?)",
                 (u["id"], role, cid if role == "client" else None, pid if role == "am" else None, _me(), now()))
            log("role_set", actor=_me(), role="admin", detail={"email": u["email"], "role": role, "client_id": cid, "person_id": pid})
            flash(f"{u['email']} is now {ROLE_LABEL[role].lower()}.", "ok")
        elif act == "remove":
            r = db.q("SELECT m.id, u.email, m.role FROM ct_members m JOIN users u ON u.id=m.user_id WHERE m.id=?",
                     (int(request.form.get("id") or 0),), one=True)
            if r:
                db.x("DELETE FROM ct_members WHERE id=?", (r["id"],))
                log("role_removed", actor=_me(), role="admin", detail={"email": r["email"], "role": r["role"]})
                flash(f"Removed {r['email']}.", "ok")
        return redirect(url_for("ct_team"))
    members = [dict(r) for r in db.q("""SELECT m.*, u.email, u.name, c.name AS client, p.name AS person FROM ct_members m
                                        JOIN users u ON u.id=m.user_id LEFT JOIN cc_clients c ON c.id=m.client_id
                                        LEFT JOIN cc_people p ON p.id=m.person_id ORDER BY m.role, u.email""")]
    from webapp.cc.core import access_emails
    return render_template("ct_team.html", members=members, admins=sorted(access_emails()), roles=ROLES,
                           clients=[dict(r) for r in db.q("SELECT id, name FROM cc_clients WHERE status='active' ORDER BY LOWER(name)")],
                           people=[dict(r) for r in db.q("SELECT id, name FROM cc_people WHERE active=1 ORDER BY LOWER(name)")])


# ---------------------------------------------------------------- AI providers, jobs, caps and spend
@app.route("/content/settings", methods=["GET", "POST"])
@ct_required("admin")
def ct_settings():
    S = settings()
    if request.method == "POST":
        act = request.form.get("action")
        if act == "jobs":
            vals = {}
            for job, _, kind in ai.JOBS:
                p = request.form.get(f"job-{job}")
                if p in ai.providers_for(kind):
                    vals[job] = p
            save_settings("jobs", vals)
            log("ai_jobs", actor=_me(), role="admin", detail=vals)
        elif act == "caps":
            try:
                vals = {k: max(0.0, round(float(request.form.get(k) or S["caps"][k]), 2)) for k in ("text", "image")}
            except ValueError:
                flash("Caps must be numbers.", "bad")
                return redirect(url_for("ct_settings"))
            save_settings("caps", vals)
            log("ai_caps", actor=_me(), role="admin", detail=vals)
        elif act == "images":  # change 114: owners switch AI images on or off (the monthly image cap still applies)
            on = request.form.get("on") == "1"
            save_settings("images", {"enabled": on})
            log("ai_images", actor=_me(), role="admin", detail={"enabled": on})
            flash("AI images are on. Each client's monthly image cap still applies." if on else "AI images are off.", "ok")
        elif act == "models":
            vals = {k: (request.form.get(k) or "").strip()[:80] for k in S["models"] if (request.form.get(k) or "").strip()}
            save_settings("models", vals)
            log("ai_models", actor=_me(), role="admin", detail=vals)
        elif act == "prices":
            try:
                vals = {k: float(request.form.get(k)) for k in S["prices"] if request.form.get(k) not in (None, "")}
            except ValueError:
                flash("Prices must be numbers.", "bad")
                return redirect(url_for("ct_settings"))
            save_settings("prices", vals)
            log("ai_prices", actor=_me(), role="admin", detail=vals)
        elif act == "test":
            p = request.form.get("provider")
            if p in ai.PROVIDERS:
                kind = "research" if p == "perplexity" else "text"
                job = "research" if kind == "research" else "edit"
                try:
                    r = ai.run(job, "Reply with the single word: ready", by=_me(), provider=p)
                    flash(f"{ai.PROVIDERS[p]['label']} answered ({r.get('model')}). Cost ${r['cost']:.4f} ({r['cost_how']}).", "ok")
                except (ai.NotConfigured, ai.ProviderError, ai.CapReached) as e:
                    flash(f"{ai.PROVIDERS[p]['label']}: {e}", "bad")
        flash("Saved.", "ok") if act in ("jobs", "caps", "models", "prices") else None
        return redirect(url_for("ct_settings"))
    spend = ai.spend_table()
    names = {r["id"]: r["name"] for r in db.q("SELECT id, name FROM cc_clients")}
    recent = [dict(r) for r in db.q("SELECT * FROM ct_ai_calls ORDER BY at DESC LIMIT 25")]
    return render_template("ct_settings.html", S=settings(), providers=ai.PROVIDERS, configured={p: ai.configured(p) for p in ai.PROVIDERS},
                           jobs=ai.JOBS, providers_for=ai.providers_for, spend=spend, names=names, recent=recent)


# ---------------------------------------------------------------- writing rules (draft for Lav's approval)
@app.route("/content/rules", methods=["GET", "POST"])
@ct_required("admin", "am")
def ct_rules():
    try:
        text = open(RULES_PATH, encoding="utf-8").read()
    except OSError:
        text = ""
    sha = hashlib.sha256(text.encode()).hexdigest()[:12]
    S = settings()["rules"]
    if request.method == "POST":
        if g.ct_role != "admin":
            abort(404)
        if request.form.get("action") == "approve" and text:
            # change 100 fix: an approval is for the exact version the page showed. A page opened before the file changed
            # can't approve the newer text, and an already approved version isn't approved twice.
            shown = (request.form.get("version") or "").strip()[:64]
            if shown != sha:
                log("rules_approval_refused", actor=_me(), role="admin", detail={"reason": "stale", "shown": shown or None, "current": sha})
                flash(f"Nothing was approved: this page showed version {shown or '(none)'}, but the rules are now version {sha}. "
                      "Read the current version below, then approve it if it's right.", "bad")
            elif S.get("status") == "approved" and S.get("sha") == sha:
                log("rules_approval_refused", actor=_me(), role="admin", detail={"reason": "already_approved", "shown": shown, "current": sha})
                flash(f"Version {sha} is already approved, so nothing changed.", "ok")
            else:
                save_settings("rules", {"status": "approved", "approved_by": _me(), "approved_at": now(), "sha": sha})
                log("rules_approved", actor=_me(), role="admin", detail={"sha": sha, "shown": shown})
                flash(f"Writing rules version {sha} approved. Every draft is now edited against this version.", "ok")
        return redirect(url_for("ct_rules"))
    current = S.get("status") == "approved" and S.get("sha") == sha
    history = [dict(r) for r in db.q("SELECT actor, action, detail, at FROM ct_events WHERE action IN ('rules_approved', 'rules_approval_refused') ORDER BY at DESC LIMIT 20")]
    from webapp.cc.core import TZ
    import datetime as _dt
    for h in history:
        h["when"] = _dt.datetime.fromtimestamp(h["at"], TZ).strftime("%b %-d, %Y %H:%M %Z")
        try:
            h["d"] = json.loads(h["detail"] or "{}")
        except ValueError:
            h["d"] = {}
    from .drafting import CHECK_SCOPE, CHECK_SCOPE_NOTE
    return render_template("ct_rules.html", html=markdown.render(text) if text else "", S=S, current=current, sha=sha, history=history,
                           scope=CHECK_SCOPE, scope_note=CHECK_SCOPE_NOTE)


# Phase 2 pages (facts, topics, items, drafting API). Imported here, after everything above exists, so the module loads in
# any order: through webapp.app, or on its own (scripts and tests).
from . import views2  # noqa: E402,F401
