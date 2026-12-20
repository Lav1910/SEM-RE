"""Blog Studio phases 3-5 (change 112): finalise a blog, pick its images, and publish it to the client's WordPress site.

- Finalise blog locks one checked version. It needs: the automated checks passing on that version, a title, meta
  description and URL slug, and a featured image chosen. Any later version has to be finalised again.
- Images: the client's own photos first, from a Google Drive folder shared as "anyone with the link" (needs a Google API
  key with the Drive API: HBM_GOOGLE_API_KEY), or an image address pasted by the team. AI images only through the
  content module's adapter, so they stay inside the client's monthly image cap and are logged with their cost; they're
  labelled as illustrations, never as the client's own work.
- WordPress: an owner adds the site, a WordPress user and an application password made for Keystone. The password is
  stored encrypted (AES-GCM, same as the GBP token) and never shown or logged. "Push as draft" creates a draft post;
  "Publish live" is a separate click by an owner who didn't finalise it (two people), then the live post is checked.
"""
import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from aeo import netsafe
from webapp import db

from .core import ensure as core_ensure, log, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS ct_media (
  id {pk}, client_id INTEGER NOT NULL, item_id INTEGER NOT NULL, source TEXT NOT NULL, ref TEXT, name TEXT, url TEXT,
  data {blob}, mime TEXT, alt TEXT, role TEXT, cost REAL, created_by TEXT, created_at {real} NOT NULL
);
CREATE INDEX IF NOT EXISTS ct_media_item ON ct_media(item_id);
CREATE TABLE IF NOT EXISTS ct_wp (
  client_id INTEGER PRIMARY KEY, site_url TEXT NOT NULL, username TEXT NOT NULL, secret TEXT NOT NULL,
  added_by TEXT, added_at {real}, checked_at {real}, check_note TEXT
)
"""
ITEM_COLUMNS = [("slug", "TEXT"), ("finalised_n", "INTEGER"), ("finalised_by", "TEXT"), ("finalised_at", "REAL"),
                ("wp_post_id", "INTEGER"), ("wp_link", "TEXT"), ("wp_status", "TEXT"), ("pushed_by", "TEXT"), ("pushed_at", "REAL"),
                ("published_by", "TEXT"), ("published_at", "REAL"), ("photos_url", "TEXT")]
UA = "Mozilla/5.0 (compatible; HBM-Keystone/1.0; +https://homebuildermarketers.com)"
_ready = False


def ensure():
    global _ready
    core_ensure()
    if not _ready:
        db.ensure_schema(SCHEMA)
        from .core import _add_column
        for col, typ in ITEM_COLUMNS:
            _add_column("ct_items", col, "DOUBLE PRECISION" if (typ == "REAL" and db.PG) else typ)
        _ready = True


class PublishError(Exception):
    pass


# ---------------------------------------------------------------- slugs and finalising
def slugify(text):
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:70].rstrip("-")


def latest_version(item_id):
    r = db.q("SELECT * FROM ct_versions WHERE item_id=? ORDER BY n DESC", (item_id,), one=True)
    return dict(r) if r else None


def featured(item_id):
    r = db.q("SELECT * FROM ct_media WHERE item_id=? AND role='featured' ORDER BY id DESC", (item_id,), one=True)
    return dict(r) if r else None


def finalise_blockers(item, version):
    """What still stops Finalise blog, as plain sentences. Empty = ready."""
    out = []
    if not version:
        return ["There's no draft yet."]
    body = json.loads(version["body"] or "{}")
    if version.get("text_status") != "pass":
        out.append("The automated checks haven't passed on the newest version (unsupported claims or rule problems).")
    if item["kind"] == "blog":
        if not (body.get("title") or "").strip():
            out.append("The blog needs a title.")
        if not (body.get("meta_description") or "").strip():
            out.append("The blog needs a meta description.")
        if not ((item.get("slug") or "").strip() or slugify(item.get("keyword") or item.get("title") or "")):
            out.append("The blog needs a URL slug.")
        if not featured(item["id"]):
            out.append("Choose a featured image.")
        elif not (featured(item["id"]).get("alt") or "").strip():
            out.append("The featured image needs alt text.")
    return out


def finalise(item, client, by):
    v = latest_version(item["id"])
    blockers = finalise_blockers(item, v)
    if blockers:
        raise PublishError(" ".join(blockers))
    if not (item.get("slug") or "").strip():  # the slug the page suggested (from the keyword) unless the team set one
        item["slug"] = slugify(item.get("keyword") or item.get("title") or "")
        db.x("UPDATE ct_items SET slug=? WHERE id=?", (item["slug"], item["id"]))
    db.x("UPDATE ct_versions SET locked=1 WHERE id=?", (v["id"],))
    db.x("UPDATE ct_items SET stage='approved', finalised_n=?, finalised_by=?, finalised_at=?, updated_at=? WHERE id=?",
         (v["n"], by, now(), now(), item["id"]))
    log("finalised", client_id=client["id"], item_id=item["id"], actor=by, detail={"version": v["n"]})
    return v["n"]


def is_final(item):
    v = latest_version(item["id"])
    return bool(v and item.get("finalised_n") == v["n"] and v.get("locked"))


# ---------------------------------------------------------------- images: the client's Drive photos first
DRIVE_ID_RX = re.compile(r"/folders/([A-Za-z0-9_-]{10,})|[?&]id=([A-Za-z0-9_-]{10,})")


def google_key():
    import os
    return (os.environ.get("HBM_GOOGLE_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()


def drive_folder_id(url):
    if not url or "drive.google.com" not in url:
        return None
    m = DRIVE_ID_RX.search(url)
    return (m.group(1) or m.group(2)) if m else None


def photos_url(item, client_id):
    """The item's own folder link if the team pasted one, else the newest one the client shared in a questionnaire."""
    if item.get("photos_url"):
        return item["photos_url"]
    r = db.q("SELECT photos_url FROM qn_forms WHERE client_id=? AND photos_url IS NOT NULL AND photos_url<>'' ORDER BY id DESC",
             (client_id,), one=True)
    return r["photos_url"] if r else None


def _get_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with netsafe.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(5_000_000).decode("utf-8", "replace"))


def drive_photos(folder_url):
    """[{id, name, mime, thumb, width, height}] for the images in a public Drive folder. Raises PublishError."""
    fid = drive_folder_id(folder_url)
    if not fid:
        raise PublishError("This isn't a Google Drive folder link. Pick photos from it by hand and paste their addresses.")
    key = google_key()
    if not key:
        raise PublishError("Reading Drive folders needs a Google API key with the Drive API (HBM_GOOGLE_API_KEY in Vercel).")
    q = urllib.parse.quote(f"'{fid}' in parents and mimeType contains 'image/' and trashed=false")
    url = (f"https://www.googleapis.com/drive/v3/files?q={q}&pageSize=200&key={urllib.parse.quote(key)}"
           "&fields=files(id,name,mimeType,thumbnailLink,imageMediaMetadata(width,height))")
    try:
        d = _get_json(url)
    except urllib.error.HTTPError as e:
        raise PublishError("Google Drive refused the folder (it may not be shared as 'anyone with the link')." if e.code in (403, 404)
                           else f"Google Drive answered {e.code}.") from None
    except Exception as e:  # noqa: BLE001
        raise PublishError(f"Couldn't reach Google Drive ({type(e).__name__}).") from None
    out = []
    for f in d.get("files") or []:
        m = f.get("imageMediaMetadata") or {}
        out.append({"id": f["id"], "name": f.get("name") or "", "mime": f.get("mimeType"), "thumb": f.get("thumbnailLink"),
                    "width": m.get("width"), "height": m.get("height")})
    out.sort(key=lambda x: -((x["width"] or 0) * (x["height"] or 0)))  # biggest first: blog images need size
    return out


def add_media(item, client_id, source, by, *, ref=None, name=None, url=None, data=None, mime=None, alt="", role="inline", cost=None):
    if role == "featured":
        db.x("UPDATE ct_media SET role='inline' WHERE item_id=? AND role='featured'", (item["id"],))
    mid = db.x("""INSERT INTO ct_media (client_id, item_id, source, ref, name, url, data, mime, alt, role, cost, created_by, created_at)
                  VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (client_id, item["id"], source, ref, (name or "")[:200], url, data, mime, (alt or "")[:250], role, cost, by, now()))
    log("image_added", client_id=client_id, item_id=item["id"], actor=by, detail={"media": mid, "source": source, "role": role,
                                                                                   "cost": cost})
    return mid


def media_for(item_id):
    return [dict(r) for r in db.q("SELECT id, client_id, item_id, source, ref, name, url, mime, alt, role, cost, created_by, created_at "
                                  "FROM ct_media WHERE item_id=? ORDER BY role='featured' DESC, id", (item_id,))]


def ai_image(item, client, by, prompt):
    """One AI illustration through the adapter (image cap, cost logged). Raises the adapter's errors."""
    from . import ai
    res = ai.run("image", "Photorealistic illustration for a home-builder blog, no text, no logos, no people's faces: " + prompt,
                 client_id=client["id"], item_id=item["id"], by=by)
    imgs = res.get("images") or []
    if not imgs:
        raise PublishError("The image model didn't return an image.")
    return add_media(item, client["id"], "ai", by, name="AI illustration", data=imgs[0], mime=res.get("mime") or "image/png",
                     alt="Illustration: " + prompt[:200], cost=res.get("cost"))


def media_bytes(m):
    """(bytes, mime) for upload: stored AI images, Drive files (with the API key) or a pasted public address."""
    if m["source"] == "ai":
        r = db.q("SELECT data, mime FROM ct_media WHERE id=?", (m["id"],), one=True)
        return bytes(r["data"]), r["mime"] or "image/png"
    url = m["url"]
    if m["source"] == "drive":
        url = f"https://www.googleapis.com/drive/v3/files/{m['ref']}?alt=media&key={urllib.parse.quote(google_key())}"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with netsafe.urlopen(req, timeout=40) as r:
        mime = (r.headers.get("Content-Type") or "image/jpeg").split(";")[0]
        if not mime.startswith("image/"):
            raise PublishError(f"{m.get('name') or 'An image'} isn't an image file.")
        return r.read(15_000_000), mime


# ---------------------------------------------------------------- WordPress
def wp_conn(client_id):
    r = db.q("SELECT * FROM ct_wp WHERE client_id=?", (client_id,), one=True)
    return dict(r) if r else None


def _wp_request(conn, method, path, body=None, raw=None, headers=None, timeout=60):
    from webapp.cc.secretbox import open_
    pw = open_(conn["secret"])
    if not pw:
        raise PublishError("The saved WordPress password can't be read any more. Add the connection again.")
    url = conn["site_url"].rstrip("/") + "/wp-json/wp/v2" + path
    h = {"User-Agent": UA, "Accept": "application/json",
         "Authorization": "Basic " + base64.b64encode(f"{conn['username']}:{pw}".encode()).decode()}
    data = raw
    if body is not None:
        data, h["Content-Type"] = json.dumps(body).encode(), "application/json"
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with netsafe.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(5_000_000).decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read(20000).decode("utf-8", "replace")).get("message") or ""
        except Exception:  # noqa: BLE001
            msg = ""
        raise PublishError(f"WordPress answered {e.code}{': ' + re.sub('<[^>]+>', '', msg)[:200] if msg else ''}.") from None
    except netsafe.BlockedURL:
        raise PublishError("That site address isn't allowed (it must be a public https site).") from None
    except Exception as e:  # noqa: BLE001
        raise PublishError(f"Couldn't reach the WordPress site ({type(e).__name__}).") from None


def wp_connect(client_id, site_url, username, app_password, by):
    """Check the details with WordPress first; save them (password encrypted) only if they work."""
    from webapp.cc.secretbox import seal
    site = (site_url or "").strip().rstrip("/")
    if not site.startswith("https://"):
        raise PublishError("Use the site's https:// address.")
    if not username.strip() or not app_password.strip():
        raise PublishError("Add the WordPress user name and the application password.")
    conn = {"site_url": site, "username": username.strip(), "secret": seal(app_password.strip().replace(" ", ""))}
    me = _wp_request(conn, "GET", "/users/me?context=edit")
    caps = me.get("capabilities") or {}
    if not (caps.get("publish_posts") or caps.get("edit_posts")):
        raise PublishError("That WordPress user can't write posts.")
    db.upsert("ct_wp", {"client_id": client_id, "site_url": site, "username": conn["username"], "secret": conn["secret"],
                        "added_by": by, "added_at": now(), "checked_at": now(), "check_note": f"Signed in as {me.get('name') or conn['username']}"},
              ["client_id"])
    log("wp_connected", client_id=client_id, actor=by, detail={"site": site, "user": conn["username"]})  # never the password
    return me.get("name") or conn["username"]


def wp_disconnect(client_id, by):
    db.x("DELETE FROM ct_wp WHERE client_id=?", (client_id,))
    log("wp_removed", client_id=client_id, actor=by)


def _plain_links(html):
    """Blog posts go on the client's own site: links there are ordinary links, not nofollow ones that open new tabs
    (the app's markdown adds those for links shown inside Keystone). Change 119."""
    return html.replace(' target="_blank" rel="noopener nofollow"', '')


def cta_html(body):
    """The call to action as HTML: its markdown link becomes a real link (change 119)."""
    from webapp import markdown
    return _plain_links(str(markdown.render(body.get("cta") or ""))) if (body.get("cta") or "").strip() else ""


def post_html(body, faq=True, cta=True):
    from webapp import markdown
    html = _plain_links(str(markdown.render(body.get("body_markdown") or "", levels=True)))
    faq = (body.get("faq") or []) if faq else []
    if faq:
        html += "\n<h2>Frequently asked questions</h2>\n" + "\n".join(
            f"<h3>{_esc(f.get('q'))}</h3>\n<p>{_esc(f.get('a'))}</p>" for f in faq if isinstance(f, dict) and f.get("q"))
    if cta and cta_html(body):
        html += "\n" + cta_html(body)
    return html


def _esc(s):
    import html as h
    return h.escape(str(s or ""))


def push_draft(item, client, by):
    """Upload the images, then create (or update) the post as a WordPress draft. Only a finalised version is sent."""
    if not is_final(item):
        raise PublishError("Finalise the blog first.")
    conn = wp_conn(client["id"])
    if not conn:
        raise PublishError("This client has no WordPress connection yet.")
    v = latest_version(item["id"])
    body = json.loads(v["body"] or "{}")
    media_ids = {}
    for m in media_for(item["id"]):
        data, mime = media_bytes(m)
        ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}.get(mime, "jpg")
        name = f"{slugify(item.get('slug') or body.get('title'))}-{m['id']}.{ext}"
        up = _wp_request(conn, "POST", "/media", raw=data, headers={"Content-Type": mime, "Content-Disposition": f'attachment; filename="{name}"'})
        if up.get("id"):
            _wp_request(conn, "POST", f"/media/{up['id']}", body={"alt_text": m.get("alt") or "",
                                                                  "caption": "Illustration" if m["source"] == "ai" else ""})
            media_ids[m["id"]] = up["id"]
    feat = featured(item["id"])
    post = {"title": body.get("title") or item.get("title"), "content": post_html(body), "excerpt": body.get("meta_description") or "",
            "slug": item.get("slug"), "status": "draft"}
    if feat and media_ids.get(feat["id"]):
        post["featured_media"] = media_ids[feat["id"]]
    res = _wp_request(conn, "POST", f"/posts/{item['wp_post_id']}" if item.get("wp_post_id") else "/posts", body=post)
    if not res.get("id"):
        raise PublishError("WordPress didn't return the new post.")
    db.x("UPDATE ct_items SET wp_post_id=?, wp_link=?, wp_status='draft', pushed_by=?, pushed_at=?, stage='ready', updated_at=? WHERE id=?",
         (res["id"], res.get("link"), by, now(), now(), item["id"]))
    log("wp_draft", client_id=client["id"], item_id=item["id"], actor=by,
        detail={"post": res["id"], "version": v["n"], "images": len(media_ids)})
    return res


def publish_live(item, client, by):
    """A separate, confirmed click by an owner who didn't finalise it. Then the live post is checked."""
    if not item.get("wp_post_id"):
        raise PublishError("Push it to WordPress as a draft first.")
    if (item.get("finalised_by") or "").lower() == (by or "").lower():
        raise PublishError("Someone other than the person who finalised it has to publish it.")
    if not is_final(item):
        raise PublishError("There's a newer version than the one finalised. Finalise and push it again first.")
    conn = wp_conn(client["id"])
    if not conn:
        raise PublishError("This client has no WordPress connection.")
    res = _wp_request(conn, "POST", f"/posts/{item['wp_post_id']}", body={"status": "publish"})
    link = res.get("link") or item.get("wp_link")
    from webapp.cc.sources import wordpress as wpsrc
    try:
        chk = wpsrc.check_live(link)
        ok, note = bool(chk.get("ok")), chk.get("note") or ""
    except Exception as e:  # noqa: BLE001
        ok, note = False, f"live check failed ({type(e).__name__})"
    db.x("""UPDATE ct_items SET wp_status='publish', wp_link=?, live_url=?, live_at=?, published_by=?, published_at=?, stage=?,
            checked_at=?, check_note=?, updated_at=? WHERE id=?""",
         (link, link, now(), by, now(), "checked" if ok else "live", now() if ok else None, str(note)[:300], now(), item["id"]))
    log("published", client_id=client["id"], item_id=item["id"], actor=by, detail={"post": item["wp_post_id"], "url": link,
                                                                                    "live_check": bool(ok), "note": str(note)[:200]})
    return link, ok, note


def item_context(item, client):
    """Everything the item page's Finalise, Images and Publish cards need."""
    ensure()
    v = latest_version(item["id"])
    return {"blockers": finalise_blockers(item, v), "final": is_final(item), "media": media_for(item["id"]),
            "photos_url": photos_url(item, client["id"]), "drive_ok": bool(google_key()), "wp": wp_conn(client["id"]),
            "slug_suggestion": slugify(item.get("keyword") or item.get("title") or ""),
            "body": json.loads(v["body"] or "{}") if v else {}}
