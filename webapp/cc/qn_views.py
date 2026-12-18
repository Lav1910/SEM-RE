"""Questionnaires screens (change 105). Everyone who can open Delivery can look; only Delivery owners can run research
(it costs money), edit questions, remove a questionnaire or change settings."""
import logging

from flask import abort, flash, g, jsonify, redirect, render_template, request, url_for

from webapp import db
from webapp.app import PUBLIC_URL, app

from . import data, qn, theme as qtheme
from .core import can_edit, now
from .views import _fmt_ago, cc_required, logos

log = logging.getLogger("hbm.cc.qn")


def _owner():
    return can_edit(getattr(g, "user", None))


def _client(cid):
    c = db.q("SELECT * FROM cc_clients WHERE id=?", (cid,), one=True)
    if not c:
        abort(404)
    return data.d(c)


def _form(fid):
    f = qn.form(fid)
    if not f:
        abort(404)
    return f


def _owner_only():
    if not _owner():
        flash("Only Delivery owners can do that.", "bad")
        return True
    return False


def _kick():
    from webapp import jobs
    try:
        jobs.kick(PUBLIC_URL or request.host_url)
    except Exception:  # noqa: BLE001
        log.exception("could not start the worker")


@app.route("/delivery/questionnaires")
@cc_required
def cc_qn():
    rows = qn.overview()
    P = data.people()
    for r in rows:
        r["am"] = (P.get(r["am_id"]) or {}).get("name")
        r["initials"] = "".join(w[0] for w in (r["name"] or "?").split()[:2]).upper()
    q = (request.args.get("q") or "").strip().lower()
    shown = [r for r in rows if not q or q in (r["name"] + " " + (r["domain"] or "")).lower()]
    return render_template("cc_qn.html", rows=shown, total=len(rows), q=q, L=logos(), owner=_owner(), fmt_ago=_fmt_ago,
                           STATUS=qn.STATUS_LABELS, S=qn.settings())


@app.route("/delivery/questionnaires/client/<int:cid>")
@cc_required
def cc_qn_client(cid):
    c = _client(cid)
    forms = qn.forms_for(cid)
    counts = {r["form_id"]: r["n"] for r in db.q("SELECT form_id, COUNT(*) AS n FROM qn_questions WHERE removed=0 GROUP BY form_id")}
    th = qtheme.get(cid)
    return render_template("cc_qn_client.html", c=c, forms=forms, counts=counts, L=logos(), owner=_owner(), fmt_ago=_fmt_ago,
                           STATUS=qn.STATUS_LABELS, spent=qn.month_spend(cid), S=qn.settings(), cc_client_id=cid,
                           th=th, t=qtheme.theme_for(cid), fonts=sorted(set(qtheme.GOOGLE_FONTS.values())), can_read=bool(qtheme.service_url()))


@app.route("/delivery/questionnaires/client/<int:cid>/theme", methods=["POST"])
@cc_required
def cc_qn_theme(cid):
    """Read the client's website for its look, or save the team's adjustments."""
    c = _client(cid)
    back = redirect(url_for("cc_qn_client", cid=cid) + "#theme")
    if _owner_only():
        return back
    act = request.form.get("act")
    try:
        if act == "read":
            th = qtheme.refresh(c, g.user["email"])
            flash(f"Read {th.get('read_from') or c['domain']}: buttons {th['primary']}, top band {th['deep']}, {th['font_head']}.", "ok")
        elif act == "save":
            qtheme.save_edit(cid, g.user["email"], request.form)
            flash("Theme saved.", "ok")
        data.log_change(cid, "qn_themes", cid, act, None, None, g.user["email"])
    except qtheme.Unavailable as e:
        flash(str(e), "bad")
    except Exception as e:  # noqa: BLE001  (a site that won't load, a blocked address)
        log.warning("theme for client %s: %s", cid, e)
        flash(f"Couldn't read the website: {str(e)[:160]}", "bad")
    return back


@app.route("/delivery/questionnaires/client/<int:cid>/preview")
@cc_required
def cc_qn_preview(cid):
    """The client's form in their theme, for the team (framed on the client's Questionnaires page)."""
    c = _client(cid)
    g.frame_self = True
    t = qtheme.theme_for(cid)
    latest = db.q("SELECT id FROM qn_forms WHERE client_id=? AND status='draft' ORDER BY created_at DESC", (cid,), one=True)
    qs = qn.questions(latest["id"]) if latest else []
    sample = not qs
    if sample:
        qs = [{"id": i, "section": sec, "text": txt, "help": hlp, "kind": kind, "options_j": opts} for i, (sec, txt, hlp, kind, opts) in enumerate([
            ("projects", "Which recent project are you proudest of, and why?", "Size, materials, how long it took. No homeowner names needed.", "long", []),
            ("process", "What happens at your first meeting with a new client?", "", "long", []),
            ("costs", "Which choice has the biggest effect on a project's budget?", "", "choice", ["Size", "Finishes", "Site conditions", "Design changes"]),
            ("local", "Which permit step takes longer than homeowners expect?", "", "short", []),
            ("faq", "Do you offer a written warranty?", "", "yesno", []),
        ], 1)]
    lg = logos().get(cid)
    logo_url = url_for("cc_logo", cid=cid, v=lg["v"]) if lg and lg.get("has") else None
    from .core import today
    d = today()
    return render_template("qn_public.html", c=c, t=t, qs=qs, sections=qn.SECTIONS, blurbs=qn.SECTION_BLURBS, preview=True, sample=sample,
                           fonts_url=qtheme.fonts_url(t), logo_url=logo_url, today=f"{d.day} {d:%B %Y}")


@app.route("/delivery/questionnaires/client/<int:cid>/new", methods=["POST"])
@cc_required
def cc_qn_new(cid):
    if _owner_only():
        return redirect(url_for("cc_qn_client", cid=cid))
    c = _client(cid)
    fid = qn.start(c, g.user["email"])
    return redirect(url_for("cc_qn_form", fid=fid))


@app.route("/delivery/questionnaires/form/<int:fid>")
@cc_required
def cc_qn_form(fid):
    f = _form(fid)
    c = _client(f["client_id"])
    tab = request.args.get("tab") or ("questions" if f["status"] == "draft" else "research")
    research = qn.research_rows(fid)
    qs = qn.questions(fid, include_removed=True)
    _, labels = qn.signals(fid) if research else ([], {})
    draft_note = next((r for r in research if r["source"] == "draft"), None)
    return render_template("cc_qn_form.html", f=f, c=c, tab=tab, research=research, qs=qs, labels=labels, draft=draft_note,
                           inp=f["inputs_j"], live=[q for q in qs if not q["removed"]],
                           SECTIONS=qn.SECTIONS, KINDS=qn.KINDS, STATUS=qn.STATUS_LABELS, owner=_owner(), fmt_ago=_fmt_ago,
                           L=logos(), estimate=qn.estimate(f["inputs_j"]), spent=qn.month_spend(f["client_id"]), S=qn.settings(),
                           busy=f["status"] in qn.BUSY, cc_client_id=c["id"])


@app.route("/delivery/questionnaires/form/<int:fid>/status")
@cc_required
def cc_qn_status(fid):
    f = _form(fid)
    return jsonify({"status": f["status"], "label": qn.STATUS_LABELS.get(f["status"], f["status"]), "error": f["error"],
                    "signals": db.q("SELECT COUNT(*) AS n FROM qn_research WHERE form_id=?", (fid,), one=True)["n"]})


@app.route("/delivery/questionnaires/form/<int:fid>/run", methods=["POST"])
@cc_required
def cc_qn_run(fid):
    if _owner_only():
        return redirect(url_for("cc_qn_form", fid=fid))
    fm = request.form
    try:
        qn.save_inputs(fid, g.user["email"], fm.get("city"), fm.get("state"), fm.get("services"), fm.get("areas"))
        if fm.get("go") == "run":
            hi = qn.queue(fid, g.user["email"])
            _kick()
            flash(f"Researching now (up to ${hi:.2f}). This page updates when the questions are ready.", "ok")
        else:
            flash("Details saved.", "ok")
    except qn.Refused as e:
        flash(str(e), "bad")
    return redirect(url_for("cc_qn_form", fid=fid))


@app.route("/delivery/questionnaires/form/<int:fid>/question", methods=["POST"])
@cc_required
def cc_qn_question(fid):
    if _owner_only():
        return redirect(url_for("cc_qn_form", fid=fid, tab="questions"))
    fm = request.form
    act, qid = fm.get("act"), fm.get("qid", type=int)
    anchor = ""
    try:
        if qid and not db.q("SELECT 1 FROM qn_questions WHERE id=? AND form_id=?", (qid, fid), one=True):
            abort(404)
        if act == "save":
            qn.edit_question(qid, g.user["email"], fm.get("text"), fm.get("help"), fm.get("kind"), fm.get("options"), fm.get("section"))
            anchor = f"#q{qid}"
        elif act in ("remove", "restore"):
            qn.set_removed(qid, act == "remove")
            anchor = f"#q{qid}"
        elif act in ("up", "down"):
            qn.move(qid, -1 if act == "up" else 1)
            anchor = f"#q{qid}"
        elif act == "add":
            new = qn.add_question(fid, g.user["email"], fm.get("section"), fm.get("text"), fm.get("help"), fm.get("kind"), fm.get("options"))
            anchor = f"#q{new}"
    except qn.Refused as e:
        flash(str(e), "bad")
    return redirect(url_for("cc_qn_form", fid=fid, tab="questions") + anchor)


@app.route("/delivery/questionnaires/form/<int:fid>/discard", methods=["POST"])
@cc_required
def cc_qn_discard(fid):
    f = _form(fid)
    if _owner_only():
        return redirect(url_for("cc_qn_form", fid=fid))
    try:
        qn.discard(fid)
        data.log_change(f["client_id"], "qn_forms", fid, "removed", f["status"], None, g.user["email"])
        flash("Questionnaire removed.", "ok")
    except qn.Refused as e:
        flash(str(e), "bad")
        return redirect(url_for("cc_qn_form", fid=fid))
    return redirect(url_for("cc_qn_client", cid=f["client_id"]))


@app.route("/delivery/questionnaires/settings", methods=["GET", "POST"])
@cc_required
def cc_qn_settings():
    if request.method == "POST":
        if not _owner_only():
            try:
                qn.save_settings(g.user["email"], cap_usd=request.form.get("cap_usd", type=float) or 0,
                                 questions=request.form.get("questions", type=int) or 25,
                                 expiry_days=request.form.get("expiry_days", type=int) or 60)
                flash("Saved.", "ok")
            except (TypeError, ValueError):
                flash("Check the numbers.", "bad")
        return redirect(url_for("cc_qn_settings"))
    month = db.q("SELECT COUNT(*) AS n, SUM(cost) AS c FROM qn_forms WHERE created_at>?", (now() - 31 * 86400,), one=True)
    return render_template("cc_qn_settings.html", S=qn.settings(), owner=_owner(), fmt_ago=_fmt_ago, month=month)
