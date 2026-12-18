"""Drafting and the facts check (change 100, phase 2).

A draft is written (job "draft"), then edited against the approved writing rules and the facts sheet (job "edit"), then
checked (job "check" finds every claim; the code decides what backs it). Drafts written outside the app (Claude Code,
Codex) arrive through the API and go through the same check and versioning.

The check blocks approval when:
- a claim about the client is backed by no fact, or only by an unverified one (hard rules 1-4);
- a person is named who isn't a verified fact (hard rule 7);
- a number has no source (hard rule 5);
- a GBP post has contact details in its text (hard rule 8) or its link lacks the UTM tags;
- a banned phrase, an exclamation mark or an emoji is in the copy; FAQPage markup is suggested;
- a link points to a page that isn't known on the client's site.
"""
import datetime
import hashlib
import json
import os
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from webapp import db

from . import ai, facts as F, topics as T
from .core import log, now, settings

RULES_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "docs", "content-writing-rules.md")
BANNED = ["in today's fast-paced world", "ever-evolving landscape", "when it comes to", "look no further", "we've got you covered",
          "dream home come true", "elevate your space", "unlock the potential", "take it to the next level", "seamless", "nestled",
          "boasts", "delve", "embark", "navigate the complexities", "a testament to", "tapestry", "it's important to note",
          "it is important to note", "it's worth noting", "at the end of the day", "rest assured"]
UTM = {"utm_source": "google", "utm_medium": "organic", "utm_campaign": "gbp"}
PHONE_RX = re.compile(r"(?:\+?1[\s.-]?)?\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b")
EMAIL_RX = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
HANDLE_RX = re.compile(r"(?<![\w.])@[A-Za-z0-9_]{3,}")
URL_RX = re.compile(r"https?://|www\.", re.I)
EMOJI_RX = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")


# What an automated pass does and doesn't cover (change 100). Shown on the item page and the rules page, so "passed" is
# never read as "meets every rule". Describes the checks as built; it doesn't change any rule or gate. (Not added to the
# API responses: their shape stays as it was.)
CHECK_SCOPE = {
    "automated": [
        "Claims about the client, named people and numbers are matched to the facts sheet; a claim backed only by an "
        "unverified fact, or by nothing, blocks approval. The claim finder is an AI step and can miss a claim.",
        "This client's words to avoid, as set on the client page (not read from the facts sheet).",
        "The listed banned phrases, exclamation marks and emoji.",
        "Links point to known pages on the client's site; the incoming-link instruction names a known page, a sentence and an anchor.",
        "No FAQPage schema suggestion. Blogs: a meta description and an H1 are present; 2-4 links out (a warning only).",
        "GBP posts: no phone numbers, emails, social handles or web addresses in the text; the link carries the agreed UTM tags; length (a warning only).",
    ],
    "needs_reviewer": [
        "Rule 4: whether every place named (title, keyword, H1, body) is in the client's verified service area. Place names "
        "aren't checked unless the copy claims the client works there.",
        "Whether links out go to service, location or project pages (only 'a real page on the site' is checked).",
        "Whether the words-to-avoid setting matches the client's verified facts sheet.",
        "Keyword clashes with page headings (the clash check uses post titles, paths and Search Console's top pages).",
        "US or Canadian English, answer-first sections, FAQ count, title and call-to-action quality, and habits such as "
        "lists of three or 'not only X but also Y'.",
        "Any claim the claim finder missed: read the copy, not just the check.",
    ],
}
CHECK_SCOPE_NOTE = "An automated pass covers only the checks the app runs. It isn't a full rules review."


def rules():
    try:
        text = open(RULES_PATH, encoding="utf-8").read()
    except OSError:
        text = ""
    return text, hashlib.sha256(text.encode()).hexdigest()[:12]


def rules_approved():
    text, sha = rules()
    r = settings()["rules"]
    return bool(text) and r.get("status") == "approved" and r.get("sha") == sha, sha


def utm_link(url, month, keyword):
    """The GBP post link with the agreed tags: utm_content=post-YYYY-MM-short-topic."""
    if not url:
        return None
    slug = "-".join(re.findall(r"[a-z0-9]+", keyword.lower()))[:40].strip("-") or "post"
    u = urlparse(url)
    q = dict(parse_qsl(u.query))
    q.update(UTM)
    q["utm_content"] = f"post-{month}-{slug}"
    return urlunparse(u._replace(query=urlencode(q)))


# ---------------------------------------------------------------- prompts
SHAPES = {
    "blog": """{"title": "...", "meta_description": "...", "h1": "...", "body_markdown": "## H2 ...\\n\\nanswer first...",
 "faq": [{"q": "...", "a": "..."}], "internal_links": [{"anchor": "...", "url": "one of the SITE URLS", "where": "which section"}],
 "incoming_link": {"from_url": "one of the SITE URLS", "sentence": "the sentence to add or change on that page", "anchor": "..."},
 "schema": "BlogPosting", "cta": "...", "facts_used": ["F12", "F15"]}""",
    "gbp_post": """{"text": "80-200 words, no contact details", "button": "LEARN_MORE or BOOK or CALL", "link_url": "one of the SITE URLS",
 "facts_used": ["F12"]}""",
}


def _context(item, client):
    facts = F.for_client(client["id"])
    urls = T.site_urls(client["id"], client.get("domain"))
    topic = None
    if item.get("topic_id"):
        r = db.q("SELECT * FROM ct_topics WHERE id=?", (item["topic_id"],), one=True)
        topic = dict(r) if r else None
    return facts, urls, topic


def _brief(item, client, facts, urls, topic, note):
    rules_text, _ = rules()
    kind = item["kind"]
    return f"""CLIENT: {client['name']} ({client.get('domain') or 'no website'})
PIECE: {'Blog post' if kind == 'blog' else 'Google Business Profile post'} for {item['month']}, due {item.get('due') or 'this month'}
TOPIC: {item.get('title') or (topic or {}).get('title')}
MAIN KEYWORD: {item.get('keyword') or (topic or {}).get('keyword')}
ANGLE: {(topic or {}).get('angle') or '-'}
WHY THIS TOPIC: {(topic or {}).get('reasons') or '-'}
{('REVISION NOTE FROM THE REVIEWER (apply it): ' + note) if note else ''}

FACTS SHEET. Only VERIFIED facts may back a claim about the client. You may use an UNVERIFIED fact only if you list its id in
facts_used, so the reviewer sees it must be verified first. Never state anything about the client that isn't here.
{F.for_prompt(facts)}

WORDS THIS CLIENT NEVER WANTS USED (any of them blocks approval): {', '.join(_avoid(client)) or 'none set'}

SITE URLS (the only pages you may link to):
{chr(10).join(urls) or '(none known)'}

WRITING RULES (follow every one; hard rules are absolute):
{rules_text}

Return JSON only, in this shape:
{SHAPES[kind]}"""


def _avoid(client):
    from .core import client_settings
    return client_settings([client["id"]])[client["id"]]["avoid_words"]


def draft(item, client, by=None, note=None):
    """Write, then edit, then check. Returns the new version row."""
    facts, urls, topic = _context(item, client)
    brief = _brief(item, client, facts, urls, topic, note)
    d = ai.run("draft", brief, client_id=client["id"], item_id=item["id"], by=by,
               system="You are a careful local-SEO writer for home builders and trades. You never invent facts.")
    first = ai.parse_json(d["text"])
    if not isinstance(first, dict):
        raise ai.ProviderError("The draft didn't come back in the expected format; nothing was saved. Try again.")
    e = ai.run("edit", brief + "\n\nDRAFT TO EDIT (fix every rule or fact problem, keep what is good, same JSON shape):\n" + json.dumps(first),
               client_id=client["id"], item_id=item["id"], by=by,
               system="You are HBM's editor. You enforce the writing rules and the facts sheet strictly. Return JSON only.")
    body = ai.parse_json(e["text"])
    if not isinstance(body, dict):
        body = first  # the edit failed to parse: keep the draft, the check still runs on it
    meta = {"source": "app", "draft": {"provider": d["provider"], "model": d.get("model"), "cost": d.get("cost")},
            "edit": {"provider": e["provider"], "model": e.get("model"), "cost": e.get("cost")}, "note": note}
    return save_version(item, client, body, meta, by, source="app")


def save_version(item, client, body, meta, by, source):
    body = normalise(item, body)
    report = check(item, client, body, by)
    meta["check"] = {"provider": report.get("provider"), "model": report.get("model"), "cost": report.get("cost")}
    n = (db.q("SELECT MAX(n) AS n FROM ct_versions WHERE item_id=?", (item["id"],), one=True)["n"] or 0) + 1
    _, sha = rules()
    meta["rules_sha"] = sha
    vid = db.x("""INSERT INTO ct_versions (item_id, n, body, meta, source, provider, model, facts, text_status, created_by, created_at)
                  VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
               (item["id"], n, json.dumps(body), json.dumps(meta), source, (meta.get("draft") or {}).get("provider") or source,
                (meta.get("draft") or {}).get("model") or meta.get("model"), json.dumps(report), "pass" if report["pass"] else "fail", by, now()))
    title = body.get("title") or item.get("title")
    db.x("UPDATE ct_items SET stage='facts', title=COALESCE(?, title), updated_at=? WHERE id=?", (title, now(), item["id"]))
    log("draft_saved", client_id=client["id"], item_id=item["id"], actor=by,
        detail={"version": n, "source": source, "check": "pass" if report["pass"] else "fail", "blocking": report["blocking"],
                "cost": round(sum((meta.get(k) or {}).get("cost") or 0 for k in ("draft", "edit", "check")), 4)})
    return db.q("SELECT * FROM ct_versions WHERE id=?", (vid,), one=True)


def normalise(item, body):
    body = dict(body or {})
    if item["kind"] == "gbp_post":
        if body.get("link_url"):  # the model sometimes adds its own tags: keep the bare page, the agreed tags go on below
            u = urlparse(body["link_url"])
            body["link_url"] = urlunparse(u._replace(query=urlencode([(k, v) for k, v in parse_qsl(u.query) if not k.startswith("utm_")]), fragment=""))
        body["link_with_utm"] = utm_link(body.get("link_url"), item["month"], item.get("keyword") or item.get("title") or "post")
        if (body.get("button") or "").upper() not in ("LEARN_MORE", "BOOK", "CALL"):
            body["button"] = "LEARN_MORE"
    else:
        sch = str(body.get("schema") or "")
        body["schema"] = sch
    return body


# ---------------------------------------------------------------- the check
def _copy(item, body):
    if item["kind"] == "gbp_post":
        return body.get("text") or ""
    faq = "\n".join(f"{x.get('q', '')}\n{x.get('a', '')}" for x in body.get("faq") or [] if isinstance(x, dict))
    return "\n".join([body.get("title") or "", body.get("meta_description") or "", body.get("h1") or "", body.get("body_markdown") or "",
                      faq, body.get("cta") or ""])


def avoid_rx(word):
    """Whole-word, case-insensitive; a plain word also catches its plural (landscaper -> landscapers) and hyphenated forms."""
    w = re.escape(word.strip().lower()).replace(r"\ ", r"[\s-]+")
    return re.compile(rf"(?<![\w-]){w}(?:s|es)?(?![\w-])", re.I)


def rule_issues(item, body, urls, avoid=()):
    out = []
    text = _copy(item, body)
    low = text.lower()
    for p in BANNED:
        if p in low:
            out.append({"type": "banned_phrase", "severity": "block", "text": p, "detail": "Banned generic phrasing"})
    for w in avoid:
        m = avoid_rx(w).search(text)
        if m:
            out.append({"type": "client_avoid", "severity": "block", "text": m.group(0), "detail": "One of this client's words to avoid"})
    body_only = body.get("text") if item["kind"] == "gbp_post" else (body.get("body_markdown") or "")
    if "!" in body_only:
        out.append({"type": "style", "severity": "block", "text": "!", "detail": "Exclamation mark in the copy"})
    if EMOJI_RX.search(text):
        out.append({"type": "style", "severity": "block", "text": EMOJI_RX.search(text).group(0), "detail": "Emoji in the copy"})
    known = {u.rstrip("/").lower() for u in urls}

    def is_known(u):
        if not u:
            return False
        p = urlparse(u)
        bare = urlunparse(p._replace(query=urlencode([(k, v) for k, v in parse_qsl(p.query) if not k.startswith("utm_")]), fragment=""))
        return bare.rstrip("/").lower() in known
    if item["kind"] == "gbp_post":
        t = body.get("text") or ""
        for rx, what in ((PHONE_RX, "phone number"), (EMAIL_RX, "email address"), (HANDLE_RX, "social handle"), (URL_RX, "web address")):
            m = rx.search(t)
            if m:
                out.append({"type": "contact_details", "severity": "block", "text": m.group(0), "detail": f"A {what} in the post text (hard rule 8)"})
        n = len(re.findall(r"\w+", t))
        if n < 60 or n > 230:
            out.append({"type": "length", "severity": "warn", "text": f"{n} words", "detail": "GBP posts should be about 80-200 words"})
        if not body.get("link_url"):
            out.append({"type": "link", "severity": "block", "text": "", "detail": "No link for the post's button"})
        elif not is_known(body["link_url"]):
            out.append({"type": "link", "severity": "block", "text": body["link_url"], "detail": "Not a known page on the client's site"})
        lw = body.get("link_with_utm") or ""
        if not all(f"{k}={v}" in lw for k, v in UTM.items()) or "utm_content=post-" not in lw:
            out.append({"type": "utm", "severity": "block", "text": lw, "detail": "The link is missing the agreed UTM tags"})
    else:
        if "faqpage" in (body.get("schema") or "").lower().replace(" ", ""):
            out.append({"type": "schema", "severity": "block", "text": body.get("schema"), "detail": "FAQPage markup isn't suggested any more"})
        links = [x for x in body.get("internal_links") or [] if isinstance(x, dict)]
        if not 2 <= len(links) <= 4:
            out.append({"type": "links", "severity": "warn", "text": f"{len(links)} links", "detail": "Aim for 2-4 links to the client's own pages"})
        for x in links:
            if not is_known(x.get("url")):
                out.append({"type": "link", "severity": "block", "text": x.get("url") or "", "detail": "Link isn't a known page on the client's site"})
        inc = body.get("incoming_link") or {}
        if not isinstance(inc, dict) or not is_known(inc.get("from_url")) or not inc.get("sentence") or not inc.get("anchor"):
            out.append({"type": "incoming_link", "severity": "block", "text": (inc or {}).get("from_url") if isinstance(inc, dict) else "",
                        "detail": "The incoming-link instruction needs a real page, a sentence and an anchor"})
        if not body.get("meta_description") or not body.get("h1"):
            out.append({"type": "structure", "severity": "block", "text": "", "detail": "Missing meta description or H1"})
    return out


def check(item, client, body, by=None):
    facts = F.for_client(client["id"])
    byid = {f"F{f['id']}": f for f in facts}
    urls = T.site_urls(client["id"], client.get("domain"))
    from .core import client_settings
    issues = rule_issues(item, body, urls, client_settings([client["id"]])[client["id"]]["avoid_words"])
    prompt = f"""List every claim in this copy that a fact-checker must check, and match each to the facts sheet.
Kinds: "client" (anything about the business: services, areas, experience, credentials, warranties, prices, process, people,
results), "person" (any named person), "number" (any figure, cost, size, time or statistic not about the client), "general"
(a checkable factual statement about permits, codes, regulations, materials or climate). For each, give the fact ids that
support it (only if the fact really says it), and for a number or general claim say whether the copy names its source.
Do NOT list: advice or suggestions to the reader ("ask each contractor..."), questions, opinions, plain how-to steps, or links
and anchors pointing to the client's own pages (those are checked separately).

FACTS SHEET:
{F.for_prompt(facts)}

COPY:
{_copy(item, body)}

Return JSON only: {{"claims": [{{"text": "exact words from the copy", "kind": "client|person|number|general", "fact_ids": ["F3"],
"source_named": true, "note": "short"}}]}}"""
    res = ai.run("check", prompt, client_id=client["id"], item_id=item["id"], by=by,
                 system="You are a strict fact-checker. You only list claims that are really in the copy.")
    data = ai.parse_json(res["text"]) or {}
    claims = []
    for c in data.get("claims") or []:
        if not isinstance(c, dict) or not c.get("text"):
            continue
        ids = [i for i in (c.get("fact_ids") or []) if i in byid]
        kind = c.get("kind") if c.get("kind") in ("client", "person", "number", "general") else "client"
        if kind in ("client", "person"):
            if not ids:
                verdict, sev = "unsupported", "block"
            elif all(byid[i]["status"] == "verified" for i in ids):
                verdict, sev = "supported", "ok"
            else:
                verdict, sev = "needs_verification", "block"
        elif kind == "number":
            verdict, sev = ("supported", "ok") if ids and all(byid[i]["status"] == "verified" for i in ids) else (
                ("sourced", "ok") if c.get("source_named") else ("needs_source", "block"))
        else:
            verdict, sev = ("sourced", "ok") if c.get("source_named") or ids else ("check", "warn")
        claims.append({"text": str(c["text"])[:400], "kind": kind, "fact_ids": ids, "verdict": verdict, "severity": sev,
                       "note": str(c.get("note") or "")[:200]})
    blocking = sum(1 for x in issues if x["severity"] == "block") + sum(1 for c in claims if c["severity"] == "block")
    if not data:
        issues.append({"type": "check", "severity": "block", "text": "", "detail": "The claims check didn't come back in the expected format: run it again"})
        blocking += 1
    return {"pass": blocking == 0, "blocking": blocking, "issues": issues, "claims": claims, "checked_at": now(),
            "provider": res["provider"], "model": res.get("model"), "cost": res.get("cost")}


def recheck(item, client, version, by=None):
    """Run the check again on the same text (after facts were verified). Saves the result on the version."""
    body = json.loads(version["body"])
    report = check(item, client, body, by)
    meta = json.loads(version["meta"] or "{}")
    meta.setdefault("rechecks", []).append({"at": now(), "cost": report.get("cost"), "by": by})
    db.x("UPDATE ct_versions SET facts=?, text_status=?, meta=? WHERE id=?",
         (json.dumps(report), "pass" if report["pass"] else "fail", json.dumps(meta), version["id"]))
    log("facts_rechecked", client_id=client["id"], item_id=item["id"], actor=by, detail={"version": version["n"], "pass": report["pass"]})
    return report


def highlight(text, claims, html=None):
    """Safe HTML of the copy (escaped first, or `html` already rendered from escaped markdown) with each claim wrapped in
    <mark class="v-<verdict>">. A claim that spans a link or a table cell may stay unmarked; it's still listed beside."""
    from markupsafe import escape
    out = html if html is not None else str(escape(text or ""))
    for c in sorted(claims, key=lambda c: -len(c["text"])):
        t = str(escape(c["text"]))
        if t and t in out:
            out = out.replace(t, f'<mark class="v-{c["verdict"]}" title="{escape(c["verdict"].replace("_", " "))}{(": " + escape(c["note"])) if c["note"] else ""}">{t}</mark>', 1)
    return out


def due_for_slot(month, slot, owed):
    from .board import spread_due
    dates = spread_due(month, max(owed or 0, slot))
    return dates[slot - 1].isoformat()


def today_month():
    return datetime.date.today().strftime("%Y-%m")
