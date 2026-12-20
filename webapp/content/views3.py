"""Blog Studio pages for phases 3-5 (change 112): edit, finalise, images and WordPress publishing. Every route checks the
person's role on the server. Publishing live needs an owner (admin) who didn't finalise the blog, and a ticked confirmation."""
import json

from flask import Response, abort, flash, g, redirect, request, url_for

from webapp import db
from webapp.app import app

from . import ai, drafting as D, publish as P
from .views import _me, ct_required
from .views2 import _back, _client_or_404, _item_or_404


def _to_item(iid, anchor=""):
    return redirect(url_for("ct_item", iid=iid) + anchor)


def _item(iid):
    P.ensure()
    return _item_or_404(iid)


@app.route("/content/items/<int:iid>/edit", methods=["POST"])
@ct_required("admin", "am")
def ct_item_edit(iid):
    """Save the team's own edits as a new version (it's checked again, and needs finalising again)."""
    it, c = _item(iid)
    slug = P.slugify(request.form.get("slug") or "")
    if slug != (it.get("slug") or ""):
        db.x("UPDATE ct_items SET slug=?, updated_at=? WHERE id=?", (slug or None, P.now(), iid))
    v = P.latest_version(iid)
    if not v or request.form.get("only") == "slug":
        flash("URL slug saved.", "ok")
        return _to_item(iid, "#finalise")
    body = json.loads(v["body"] or "{}")
    new = dict(body)
    for k in ("title", "meta_description", "body_markdown"):
        if k in request.form:
            new[k] = request.form.get(k, "").strip()
    if new == body:
        flash("Nothing changed in the text.", "ok")
        return _to_item(iid, "#finalise")
    try:
        nv = D.save_version(it, c, new, {"note": "Edited by hand", "model": "edited by " + _me()}, _me(), "edit")
        flash(f"Version {nv['n']} saved and checked: {'automated checks passed' if nv['text_status'] == 'pass' else 'some problems block finalising'}.",
              "ok" if nv["text_status"] == "pass" else "bad")
    except (ai.CapReached, ai.NotConfigured, ai.ProviderError) as e:
        flash(f"Not saved: the claims check couldn't run ({e}).", "bad")
    return _to_item(iid, "#finalise")


@app.route("/content/items/<int:iid>/finalise", methods=["POST"])
@ct_required("admin", "am")
def ct_item_finalise(iid):
    it, c = _item(iid)
    try:
        n = P.finalise(it, c, _me())
        flash(f"Version {n} finalised. Push it to WordPress as a draft next.", "ok")
    except P.PublishError as e:
        flash(f"Not finalised yet: {e}", "bad")
    return _to_item(iid, "#finalise")


# ---------------------------------------------------------------- images
@app.route("/content/items/<int:iid>/photos", methods=["POST"])
@ct_required("admin", "am")
def ct_item_photos(iid):
    it, c = _item(iid)
    url = (request.form.get("photos_url") or "").strip()
    if url and not url.startswith("https://"):
        flash("Paste the folder's https:// link.", "bad")
        return _to_item(iid, "#images")
    db.x("UPDATE ct_items SET photos_url=?, updated_at=? WHERE id=?", (url or None, P.now(), iid))
    return redirect(url_for("ct_item", iid=iid, photos=1) + "#images")


@app.route("/content/items/<int:iid>/media", methods=["POST"])
@ct_required("admin", "am")
def ct_item_media_add(iid):
    it, c = _item(iid)
    role = "featured" if request.form.get("role") == "featured" else "inline"
    alt = (request.form.get("alt") or "").strip()
    if request.form.get("source") == "drive":
        fid = (request.form.get("ref") or "").strip()
        if not fid.replace("-", "").replace("_", "").isalnum():
            abort(400)
        P.add_media(it, c["id"], "drive", _me(), ref=fid, name=request.form.get("name"), alt=alt, role=role)
    else:
        url = (request.form.get("url") or "").strip()
        if not url.startswith("https://"):
            flash("Paste the image's https:// address.", "bad")
            return _to_item(iid, "#images")
        P.add_media(it, c["id"], "url", _me(), url=url, name=url.rsplit("/", 1)[-1][:120], alt=alt, role=role)
    _unfinalise_note(it)
    flash("Image added." + ("" if alt else " Add its alt text before finalising."), "ok")
    return _to_item(iid, "#images")


@app.route("/content/items/<int:iid>/ai-image", methods=["POST"])
@ct_required("admin", "am")
def ct_item_ai_image(iid):
    it, c = _item(iid)
    prompt = (request.form.get("prompt") or "").strip()
    if not prompt:
        flash("Describe the picture first.", "bad")
        return _to_item(iid, "#images")
    try:
        P.ai_image(it, c, _me(), prompt[:600])
        flash("AI illustration added. Its alt text says it's an illustration; edit it if needed.", "ok")
    except (ai.CapReached, ai.NotConfigured, ai.ProviderError, P.PublishError) as e:
        flash(f"No image was made: {e}", "bad")
    return _to_item(iid, "#images")


@app.route("/content/media/<int:mid>", methods=["POST"])
@ct_required("admin", "am")
def ct_media_update(mid):
    P.ensure()
    m = db.q("SELECT id, item_id, client_id, source, role FROM ct_media WHERE id=?", (mid,), one=True)
    if not m:
        abort(404)
    it, c = _item(m["item_id"])
    act = request.form.get("action")
    if act == "featured":
        db.x("UPDATE ct_media SET role='inline' WHERE item_id=? AND role='featured'", (it["id"],))
        db.x("UPDATE ct_media SET role='featured' WHERE id=?", (mid,))
    elif act == "alt":
        db.x("UPDATE ct_media SET alt=? WHERE id=?", ((request.form.get("alt") or "").strip()[:250], mid))
    elif act == "remove":
        db.x("DELETE FROM ct_media WHERE id=?", (mid,))
    P.log("image_" + (act or "changed"), client_id=c["id"], item_id=it["id"], actor=_me(), detail={"media": mid})
    _unfinalise_note(it)
    return _to_item(it["id"], "#images")


def _unfinalise_note(it):
    if it.get("finalised_n"):
        db.x("UPDATE ct_items SET finalised_n=NULL, finalised_by=NULL, finalised_at=NULL, stage='facts', updated_at=? WHERE id=?",
             (P.now(), it["id"]))
        db.x("UPDATE ct_versions SET locked=0 WHERE item_id=?", (it["id"],))
        flash("The images changed, so the blog needs finalising again.", "bad")


@app.route("/content/media/<int:mid>/img")
@ct_required("admin", "am")
def ct_media_img(mid):
    P.ensure()
    m = db.q("SELECT id, item_id, client_id, source, ref, url, mime FROM ct_media WHERE id=?", (mid,), one=True)
    if not m:
        abort(404)
    _client_or_404(m["client_id"])
    if m["source"] == "ai":
        r = db.q("SELECT data, mime FROM ct_media WHERE id=?", (mid,), one=True)
        return Response(bytes(r["data"]), mimetype=r["mime"] or "image/png", headers={"Cache-Control": "private, max-age=3600"})
    if m["source"] == "drive":
        return redirect(f"https://drive.google.com/thumbnail?id={m['ref']}&sz=w800")
    return redirect(m["url"])


# ---------------------------------------------------------------- WordPress
@app.route("/content/clients/<int:cid>/wordpress", methods=["POST"])
@ct_required("admin")
def ct_wordpress(cid):
    P.ensure()
    _client_or_404(cid)
    if request.form.get("action") == "remove":
        P.wp_disconnect(cid, _me())
        flash("WordPress connection removed.", "ok")
        return _back(cid, "#wordpress")
    try:
        who = P.wp_connect(cid, request.form.get("site_url", ""), request.form.get("username", ""), request.form.get("app_password", ""), _me())
        flash(f"Connected: WordPress signed us in as {who}. The password is stored encrypted and won't be shown again.", "ok")
    except P.PublishError as e:
        flash(f"Not connected: {e}", "bad")
    return _back(cid, "#wordpress")


@app.route("/content/items/<int:iid>/push", methods=["POST"])
@ct_required("admin", "am")
def ct_item_push(iid):
    it, c = _item(iid)
    try:
        res = P.push_draft(it, c, _me())
        flash(f"Sent to WordPress as a draft (post {res['id']}). Check it there, then an owner can publish it.", "ok")
    except (P.PublishError, OSError) as e:
        flash(f"Not sent: {e}", "bad")
    return _to_item(iid, "#publish")


@app.route("/content/items/<int:iid>/publish", methods=["POST"])
@ct_required("admin")
def ct_item_publish(iid):
    it, c = _item(iid)
    if request.form.get("confirm") != "yes":
        flash("Tick the box to confirm publishing it live.", "bad")
        return _to_item(iid, "#publish")
    try:
        link, ok, note = P.publish_live(it, c, _me())
        flash(f"Published: {link}. Live check: {'passed' if ok else 'needs a look'} ({note}).", "ok" if ok else "bad")
    except P.PublishError as e:
        flash(f"Not published: {e}", "bad")
    return _to_item(iid, "#publish")


# ---------------------------------------------------------------- change 116: preview as it will look on the client's site
@app.route("/content/items/<int:iid>/preview")
@ct_required("admin", "am")
def ct_item_preview(iid):
    from flask import render_template
    from webapp.cc import theme as qtheme
    from webapp.cc.views import logos
    it, c = _item(iid)
    v = P.latest_version(iid)
    if not v:
        abort(404)
    body = json.loads(v["body"] or "{}")
    media = P.media_for(iid)
    feat = next((m for m in media if m["role"] == "featured"), None)
    inline = [m for m in media if m["role"] != "featured"]
    html = P.post_html(body, faq=False, cta=False)
    if inline:  # inline images go after the second section, as the WordPress post would place them
        parts = html.split("<h2", 3)
        if len(parts) > 2:
            html = parts[0] + "<h2" + parts[1] + "".join(
                f'<figure class="bp-fig"><img src="{url_for("ct_media_img", mid=m["id"])}" alt="{P._esc(m["alt"])}"></figure>' for m in inline) + "<h2" + "<h2".join(parts[2:])
    t = qtheme.theme_for(c["id"])
    lg = logos().get(c["id"])
    return render_template("ct_preview.html", it=it, c=c, v=v, b=body, html=html, feat=feat, t=t, fonts_url=qtheme.fonts_url(t),
                           logo=url_for("ct_logo", cid=c["id"], v=lg["v"]) if lg and lg.get("has") else None, final=P.is_final(it),
                           cta=P.cta_html(body))
