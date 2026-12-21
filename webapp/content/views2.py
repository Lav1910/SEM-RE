"""Content module, phase 2 pages (change 100): facts sheet, topic ideas, items with drafts and the facts check, and the
API for drafting outside the app. AI actions run only for pilot clients and stop at each client's monthly cap.
Image generation is off. Nothing here writes to ClickUp or to a client's website."""
import json

from flask import abort, flash, g, jsonify, redirect, render_template, request, url_for

from webapp import db
from webapp.app import app
from webapp.cc.core import month_of, today, track_from

from . import ai, board, drafting as D, facts as F, topics as T
from .core import KIND_ONE, client_settings, settings, enabled, ensure, log, now, role_of, client_ids_for
from .views import _load, _may_see, _me, _month_view, _my_person_id, ct_required

app.jinja_env.globals["ct_fact_categories"] = F.CATEGORIES
app.jinja_env.globals["ct_source_label"] = T.SOURCE_LABEL


def _client_or_404(cid):
    if not _may_see(cid):
        abort(404)
    c = db.q("SELECT * FROM cc_clients WHERE id=?", (cid,), one=True)
    if not c:
        abort(404)
    return dict(c)


def _pilot_or_back(cid):
    if not client_settings([cid])[cid]["pilot"]:
        flash("AI drafting is only switched on for pilot clients. Tick “Pilot client” in this client's settings first.", "bad")
        return False
    return True


def _back(cid, anchor=""):
    return redirect(url_for("ct_client", cid=cid) + anchor)


def _ai_error(e):
    flash(f"Nothing was changed: {e}", "bad")


# ---------------------------------------------------------------- facts
@app.route("/content/clients/<int:cid>/facts", methods=["POST"])
@ct_required("admin", "am")
def ct_fact_add(cid):
    _client_or_404(cid)
    cat, label, value = request.form.get("category"), (request.form.get("label") or "").strip(), (request.form.get("value") or "").strip()
    if not label or not value:
        flash("A fact needs a label and a value.", "bad")
        return _back(cid, "#facts")
    F.add(cid, cat, label, value, source=request.form.get("source") or f"Added by {_me()}", source_ref=request.form.get("source_ref") or None, by=_me())
    flash("Fact added as unverified.", "ok")
    return _back(cid, "#facts")


@app.route("/content/clients/<int:cid>/facts/questionnaire", methods=["POST"])
@ct_required("admin", "am")
def ct_facts_from_qn(cid):
    _client_or_404(cid)
    added, updated = F.from_questionnaires(cid, _me())
    flash(f"Brought in {added} new and {updated} changed answer{'s' if added + updated != 1 else ''} as unverified facts."
          if added or updated else "Nothing new: every confirmed answer is already in the facts sheet.", "ok")
    return _back(cid, "#facts")


@app.route("/content/facts/<int:fid>", methods=["POST"])
@ct_required("admin", "am")
def ct_fact_update(fid):
    f = db.q("SELECT * FROM ct_facts WHERE id=?", (fid,), one=True)
    if not f:
        abort(404)
    f = dict(f)
    c = _client_or_404(f["client_id"])
    act = request.form.get("action")
    if act in ("verify", "reject"):
        if not F.can_verify(f["category"], c, g.ct_role, _my_person_id()):
            flash("This fact needs the client's account manager to verify it." if F.am_only(f["category"]) else "You can't verify facts for this client.", "bad")
            return _back(c["id"], "#facts")
        F.set_status(f, "verified" if act == "verify" else "rejected", _me(), g.ct_role, note=(request.form.get("note") or None))
        flash("Verified." if act == "verify" else "Rejected: drafts won't use it.", "ok")
    elif act == "edit":
        v = (request.form.get("value") or "").strip()
        if v and v != f["value"]:
            F.edit(f, v, _me(), g.ct_role)
            flash("Saved. A changed fact goes back to unverified.", "ok")
    return _back(c["id"], "#facts")


# ---------------------------------------------------------------- topics
@app.route("/content/clients/<int:cid>/topics", methods=["POST"])
@ct_required("admin", "am")
def ct_topics_suggest(cid):
    c = _client_or_404(cid)
    kind = request.form.get("kind")
    if kind not in KIND_ONE or not _pilot_or_back(cid):
        return _back(cid, "#topics")
    try:
        summary, rows = T.suggest(c, kind, by=_me())
        flash(f"{len(rows)} {KIND_ONE[kind].lower()} ideas suggested. Cost ${summary['cost']:.4f}.", "ok")
    except (ai.CapReached, ai.NotConfigured, ai.ProviderError) as e:
        _ai_error(e)
    return _back(cid, "#topics")


@app.route("/content/topics/<int:tid>", methods=["POST"])
@ct_required("admin", "am")
def ct_topic_update(tid):
    t = db.q("SELECT * FROM ct_topics WHERE id=?", (tid,), one=True)
    if not t:
        abort(404)
    t = dict(t)
    c = _client_or_404(t["client_id"])
    act = request.form.get("action")
    if act == "dismiss":
        db.x("UPDATE ct_topics SET status='dismissed' WHERE id=?", (tid,))
        log("topic_dismissed", client_id=c["id"], actor=_me(), role=g.ct_role, detail={"topic_id": tid, "title": t["title"]})
        return _back(c["id"], "#topics")
    if act != "pick" or t["status"] != "suggested":
        return _back(c["id"], "#topics")
    reason = (request.form.get("override_reason") or "").strip()
    try:
        iid = pick_topic(t, c, _me(), g.ct_role, reason)
    except PickError as e:
        flash(str(e), "bad")
        return _back(c["id"], "#topics")
    flash("Topic picked. It's now an item at the Idea stage.", "ok")
    return redirect(url_for("ct_item", iid=iid))


class PickError(Exception):
    pass


def pick_topic(t, c, by, role, reason=""):
    """Use a suggested topic: it becomes this month's next open item for its kind (shared by the page and the AI
    connection, change 120). Raises PickError with the reason when it can't."""
    if t["status"] != "suggested":
        raise PickError("That topic has already been used or dismissed.")
    if t["clash"] == "block" and len(reason) < 10:
        raise PickError("This keyword nearly matches an existing page. Give a reason (at least a few words) to use it anyway.")
    month = month_of(today())
    x = _load([c["id"]], month)[c["id"]]
    k = _month_view(x, month)["kinds"][t["kind"]]
    if k["state"] != "owed":
        raise PickError(f"No {KIND_ONE[t['kind']].lower()}s are owed this month for {c['name']}.")
    used = {s["item"]["slot"] for s in k["slots"] if s["source"] == "module"}
    filled = sum(1 for s in k["slots"] if s["source"] in ("module", "outside"))
    if filled >= k["owed"]:
        raise PickError(f"Every {KIND_ONE[t['kind']].lower()} owed this month already has a topic or is live.")
    slot = next(i for i in range(1, k["owed"] + 1) if i not in used)
    iid = db.x("""INSERT INTO ct_items (client_id, kind, month, slot, due, stage, title, keyword, topic_id, created_by, created_at, updated_at)
                  VALUES (?,?,?,?,?, 'idea', ?,?,?,?,?,?)""",
               (c["id"], t["kind"], month, slot, D.due_for_slot(month, slot, k["owed"]), t["title"], t["keyword"], t["id"], by, now(), now()))
    db.x("UPDATE ct_topics SET status='picked', item_id=?, override_reason=?, override_by=?, override_at=? WHERE id=?",
         (iid, reason or None, by if reason else None, now() if reason else None, t["id"]))
    log("topic_picked", client_id=c["id"], item_id=iid, actor=by, role=role,
        detail={"topic_id": t["id"], "keyword": t["keyword"], "clash": t["clash"], "override_reason": reason or None})
    return iid


# ---------------------------------------------------------------- items
def _item_or_404(iid):
    it = db.q("SELECT * FROM ct_items WHERE id=?", (iid,), one=True)
    if not it:
        abort(404)
    it = dict(it)
    return it, _client_or_404(it["client_id"])


@app.route("/content/items/<int:iid>")
@ct_required("admin", "am")
def ct_item(iid):
    it, c = _item_or_404(iid)
    versions = [dict(r) for r in db.q("SELECT * FROM ct_versions WHERE item_id=? ORDER BY n DESC", (iid,))]
    for v in versions:
        v["body_j"] = json.loads(v["body"] or "{}")
        v["meta_j"] = json.loads(v["meta"] or "{}")
        v["report"] = json.loads(v["facts"] or "{}")
        v["cost"] = sum((v["meta_j"].get(k) or {}).get("cost") or 0 for k in ("draft", "edit", "check"))
    topic = None
    if it.get("topic_id"):
        r = db.q("SELECT * FROM ct_topics WHERE id=?", (it["topic_id"],), one=True)
        if r:
            topic = dict(r)
            for k in ("reasons", "sources", "evidence", "clash_with"):
                topic[k] = json.loads(topic[k]) if topic.get(k) else []
    cur = versions[0] if versions else None
    rendered = None
    if cur:
        claims = (cur["report"] or {}).get("claims") or []
        rendered = {"body": render_body(cur["body_j"].get("body_markdown") or cur["body_j"].get("text") or "", claims)}
    approved, sha = D.rules_approved()
    events = [dict(r) for r in db.q("SELECT * FROM ct_events WHERE item_id=? ORDER BY at DESC LIMIT 30", (iid,))]
    calls = [dict(r) for r in db.q("SELECT * FROM ct_ai_calls WHERE item_id=? ORDER BY at", (iid,))]
    facts = {f"F{f['id']}": f for f in F.for_client(c["id"], include_rejected=True)}
    from . import publish as P
    pub = P.item_context(it, c)
    it = dict(db.q("SELECT * FROM ct_items WHERE id=?", (iid,), one=True))  # with the publishing columns
    photos, photos_err = [], None
    if pub["photos_url"] and request.args.get("photos"):
        try:
            photos = P.drive_photos(pub["photos_url"])[:60]
        except P.PublishError as e:
            photos_err = str(e)
    return render_template("ct_item.html", pub=pub, photos=photos, photos_err=photos_err, it=it, c=c, versions=versions, cur=cur, topic=topic, rendered=rendered, scope=D.CHECK_SCOPE,
                           scope_note=D.CHECK_SCOPE_NOTE,
                           rules_ok=approved, events=events, facts=facts, ct_client_id=c["id"], calls=calls,
                           calls_total=sum(x["cost"] or 0 for x in calls),
                           pilot=client_settings([c["id"]])[c["id"]]["pilot"], images_on=bool(settings()["images"].get("enabled")))


def render_body(text, claims):
    """The copy as the reader will see it (the app's safe markdown: escaped first, then headings, lists, tables and links),
    with each checked claim highlighted."""
    from webapp import markdown
    return D.highlight(text, claims, html=str(markdown.render(text or "", levels=True)))


@app.route("/content/items/<int:iid>/draft", methods=["POST"])
@ct_required("admin", "am")
def ct_item_draft(iid):
    it, c = _item_or_404(iid)
    ok, _ = D.rules_approved()
    if not ok:
        flash("Approve the writing rules first: drafts are written and checked against the approved version.", "bad")
        return redirect(url_for("ct_item", iid=iid))
    if not _pilot_or_back(c["id"]):
        return redirect(url_for("ct_item", iid=iid))
    if it["stage"] not in ("idea", "draft", "facts"):
        flash("This item is past drafting.", "bad")
        return redirect(url_for("ct_item", iid=iid))
    note = (request.form.get("note") or "").strip() or None
    try:
        v = D.draft(it, c, by=_me(), note=note)
        rep = json.loads(v["facts"])
        meta = json.loads(v["meta"])
        cost = sum((meta.get(k) or {}).get("cost") or 0 for k in ("draft", "edit", "check"))
        flash(f"Version {v['n']} saved. Automated checks: {'passed (not a full rules review)' if rep['pass'] else str(rep['blocking']) + ' problem(s) block approval'}. Cost ${cost:.4f}.",
              "ok" if rep["pass"] else "bad")
    except (ai.CapReached, ai.NotConfigured, ai.ProviderError) as e:
        _ai_error(e)
    return redirect(url_for("ct_item", iid=iid))


@app.route("/content/items/<int:iid>/recheck", methods=["POST"])
@ct_required("admin", "am")
def ct_item_recheck(iid):
    it, c = _item_or_404(iid)
    v = db.q("SELECT * FROM ct_versions WHERE item_id=? ORDER BY n DESC", (iid,), one=True)
    if not v:
        return redirect(url_for("ct_item", iid=iid))
    try:
        rep = D.recheck(it, c, dict(v), by=_me())
        flash(f"Checked again: {'automated checks passed (not a full rules review)' if rep['pass'] else str(rep['blocking']) + ' problem(s) still block approval'}. Cost ${rep.get('cost') or 0:.4f}.",
              "ok" if rep["pass"] else "bad")
    except (ai.CapReached, ai.NotConfigured, ai.ProviderError) as e:
        _ai_error(e)
    return redirect(url_for("ct_item", iid=iid))


# ---------------------------------------------------------------- drafting outside the app (bearer token API)
def _api_user():
    from webapp import mcp
    h = request.headers.get("Authorization", "")
    raw = h[7:].strip() if h[:7].lower() == "bearer " else ""
    u, _ = mcp.token_user(raw)
    if not u or not enabled():
        return None, None, None
    ensure()
    role, members = role_of(u)
    if role not in ("admin", "am"):
        return None, None, None
    return u, role, client_ids_for(role, members)


def _api_deny():
    return jsonify({"error": "Not found, or this token can't use the content API (needs an admin or AM in the content module)."}), 404


def _item_brief(it, c):
    facts, urls, topic = D._context(it, c)
    rules_text, sha = D.rules()
    return {"item": {"id": it["id"], "client": c["name"], "domain": c.get("domain"), "kind": it["kind"], "month": it["month"],
                     "due": it.get("due"), "stage": it["stage"], "title": it.get("title"), "keyword": it.get("keyword"),
                     "angle": (topic or {}).get("angle"), "reasons": json.loads((topic or {}).get("reasons") or "[]") if topic else []},
            "facts": [{"id": f"F{f['id']}", "category": f["category"], "label": f["label"], "value": f["value"], "status": f["status"]} for f in facts],
            "site_urls": urls, "writing_rules": {"version": sha, "approved": D.rules_approved()[0], "text": rules_text},
            "return_shape": D.SHAPES[it["kind"]],
            "post_to": url_for("ct_api_draft", iid=it["id"], _external=True)}


@app.route("/content/api/owed")
def ct_api_owed():
    u, role, ids = _api_user()
    if not u:
        return _api_deny()
    rows = db.q("SELECT * FROM ct_items WHERE stage IN ('idea','draft','facts') ORDER BY due")
    out = []
    for it in rows:
        it = dict(it)
        if ids is not None and it["client_id"] not in ids:
            continue
        if not client_settings([it["client_id"]])[it["client_id"]]["pilot"]:
            continue
        c = dict(db.q("SELECT * FROM cc_clients WHERE id=?", (it["client_id"],), one=True))
        out.append(_item_brief(it, c))
    return jsonify({"items": out, "note": "Write the draft in the return_shape, then POST {\"draft\": {...}, \"model\": \"what wrote it\"} to post_to."})


@app.route("/content/api/items/<int:iid>/draft", methods=["POST"])
def ct_api_draft(iid):
    u, role, ids = _api_user()
    if not u:
        return _api_deny()
    it = db.q("SELECT * FROM ct_items WHERE id=?", (iid,), one=True)
    if not it or (ids is not None and it["client_id"] not in ids):
        return _api_deny()
    it = dict(it)
    c = dict(db.q("SELECT * FROM cc_clients WHERE id=?", (it["client_id"],), one=True))
    if not D.rules_approved()[0]:
        return jsonify({"error": "The writing rules aren't approved yet."}), 409
    if not client_settings([c["id"]])[c["id"]]["pilot"]:
        return jsonify({"error": "This client isn't a pilot client."}), 409
    if it["stage"] not in ("idea", "draft", "facts"):
        return jsonify({"error": "This item is past drafting."}), 409
    payload = request.get_json(silent=True) or {}
    body = payload.get("draft")
    if not isinstance(body, dict):
        return jsonify({"error": "Send JSON: {\"draft\": {...in return_shape...}, \"model\": \"...\"}"}), 400
    meta = {"source": "outside", "model": str(payload.get("model") or "not given")[:80], "by_token_user": u["email"]}
    try:
        v = D.save_version(it, c, body, meta, u["email"], source="outside")
    except (ai.CapReached, ai.NotConfigured, ai.ProviderError) as e:
        return jsonify({"error": f"Saved nothing: the facts check couldn't run ({e})"}), 503
    rep = json.loads(v["facts"])
    return jsonify({"version": v["n"], "facts_check": {"pass": rep["pass"], "blocking": rep["blocking"], "issues": rep["issues"],
                                                        "claims": rep["claims"]},
                    "review": url_for("ct_item", iid=iid, _external=True)})


from . import views3  # noqa: E402,F401  (change 112: finalise, images, WordPress)
