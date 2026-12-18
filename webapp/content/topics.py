"""Topic engine (change 100, phase 2): ranked blog and GBP post ideas per client, each with its reasons and the sources
behind it, checked against the client's existing posts and pages so new pieces don't compete with them.

Sources (labels shown on every topic): Search Console (stored by Keystone from DataWise), AEO Snapshot gaps (when the
client has a finished audit), live research (Perplexity), the client's services and areas (facts sheet) and the season.
SE Ranking is switched off for now (decided 2026-12-18), and is labelled as such.

Keyword clash (decided 2026-12-18): "block" when the keyword nearly matches an existing page's title or path (it can only
be used with a written, logged reason); "flag" when it's close (it can be used, and the flag stays on the item).
"""
import datetime
import json
import re

from webapp import db
from webapp.cc.core import month_label, root_domain

from . import ai, facts as F
from .core import log, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS ct_topics (
  id {pk}, client_id INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, keyword TEXT NOT NULL, angle TEXT,
  reasons TEXT, sources TEXT, evidence TEXT, rank INTEGER, clash TEXT NOT NULL DEFAULT 'none', clash_with TEXT,
  override_reason TEXT, override_by TEXT, override_at {real}, status TEXT NOT NULL DEFAULT 'suggested', item_id INTEGER,
  run_id TEXT, provider TEXT, model TEXT, created_by TEXT, created_at {real} NOT NULL
);
CREATE INDEX IF NOT EXISTS ct_topics_client ON ct_topics(client_id, status)
"""

SOURCE_LABEL = {"search_trends": "Search trends and questions", "search_console": "Search Console", "aeo_snapshot": "AEO Snapshot gaps", "live_research": "Live research (Perplexity)",
                "services": "Client services and areas", "season": "Season", "se_ranking": "SE Ranking"}
STOP = set("a an the and or of to in on for with at by from is are be do does can how what when why where which who your you our "
           "much cost costs guide best vs near me my it its this that 2025 2026 2027 i".split())
SEASONS = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring", 6: "summer", 7: "summer", 8: "summer",
           9: "fall", 10: "fall", 11: "fall"}


# ---------------------------------------------------------------- keyword clash
def tokens(text):
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {w[:-1] if len(w) > 4 and w.endswith("s") else w for w in words if w not in STOP}


def page_tokens(p):
    path = re.sub(r"https?://[^/]+", "", p.get("url") or p.get("path") or "")
    return tokens((p.get("title") or "") + " " + path.replace("-", " ").replace("/", " "))


def clash(keyword, existing):
    """('block'|'flag'|'none', [matches]). existing: [{title, url}]."""
    kw = tokens(keyword)
    if not kw:
        return "none", []
    worst, hits = "none", []
    for p in existing:
        pt = page_tokens(p)
        if not pt:
            continue
        inter = kw & pt
        jac = len(inter) / len(kw | pt)
        if (len(kw) >= 2 and kw <= pt and len(pt) <= len(kw) + 2) or jac >= 0.8:
            level = "block"
        elif len(inter) >= 2 and (jac >= 0.5 or len(inter) / len(kw) >= 0.67):
            level = "flag"
        else:
            continue
        hits.append({"title": p.get("title"), "url": p.get("url"), "level": level, "overlap": round(jac, 2)})
        if level == "block" or worst == "none":
            worst = level if worst != "block" else worst
    hits.sort(key=lambda h: (h["level"] != "block", -h["overlap"]))
    return worst, hits[:5]


# ---------------------------------------------------------------- what we know about the client
def existing_pages(client_id, domain):
    """Posts and pages Keystone knows: blog/GBP deliverables (incl. what was on the site before tracking), Search Console top
    pages and this module's own items. GBP posts don't compete for keywords on the site, so blogs are matched against the site."""
    rows = []
    for r in db.q("SELECT title, url, item FROM cc_deliverables WHERE client_id=? AND item='blog' AND (url IS NOT NULL OR title IS NOT NULL)", (client_id,)):
        rows.append({"title": r["title"], "url": r["url"]})
    g = gsc(client_id)
    for p in (g or {}).get("top_pages") or []:
        rows.append({"title": None, "url": p.get("url")})
    for r in db.q("SELECT title, keyword, live_url FROM ct_items WHERE client_id=? AND kind='blog'", (client_id,)):
        rows.append({"title": r["keyword"] or r["title"], "url": r["live_url"]})
    seen, out = set(), []
    for r in rows:
        key = (r.get("url") or "") + "|" + (r.get("title") or "")
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def site_urls(client_id, domain):
    """Real URLs on the client's site that links may point to."""
    dom = root_domain(domain)
    urls = set()
    for r in db.q("SELECT url FROM cc_deliverables WHERE client_id=? AND url IS NOT NULL AND item='blog'", (client_id,)):
        urls.add(r["url"])
    for p in (gsc(client_id) or {}).get("top_pages") or []:
        if p.get("url"):
            urls.add(p["url"])
    if dom:
        urls.add(f"https://{dom}/")
    return sorted(u for u in urls if dom and root_domain(u) == dom)


def gsc(client_id):
    r = db.q("SELECT text, fetched_at FROM cc_metrics WHERE client_id=? AND source='gsc' AND metric='overview'", (client_id,), one=True)
    try:
        return json.loads(r["text"]) if r and r["text"] else None
    except ValueError:
        return None


def aeo_gaps(domain):
    """Prompts where the client wasn't named, from the latest finished AEO Snapshot audit. None = no audit."""
    from webapp.cc.data import aeo_latest
    a = aeo_latest(domain)
    if not a:
        return None
    r = db.q("SELECT content FROM audit_files WHERE audit_id=? AND name='audit.json'", (a["id"],), one=True)
    if not r:
        return None
    try:
        data = json.loads(bytes(r["content"]).decode())
    except (ValueError, TypeError):
        return None
    # a gap = a question where no completed answer named the client (failed answers aren't counted as "not named")
    cells = ((data.get("analysis") or {}).get("cells")) or []
    gaps = []
    for q in data.get("questions") or []:
        ok = [c for c in cells if c.get("question_id") == q.get("id") and c.get("status") == "ok"]
        if ok and not any(c.get("mentioned") for c in ok):
            gaps.append(q.get("prompt"))
    return {"audit_id": a["id"], "finished_at": a["finished_at"], "gaps": [g for g in gaps if g][:25]}


def search_research(client_id):
    """Change 111 (phase 2): the newest questionnaire research for this client: Google Trends, People also ask and
    related searches from the client's city, already paid for. Returns (lines, form id) or ([], None)."""
    from webapp.cc import qn
    r = db.q("""SELECT f.id FROM qn_forms f WHERE f.client_id=? AND EXISTS (SELECT 1 FROM qn_research r WHERE r.form_id=f.id AND r.ok=1
                AND r.source IN ('trends','paa')) ORDER BY f.id DESC""", (client_id,), one=True)
    if not r:
        return [], None
    lines, _ = qn.signals(r["id"])
    return [ln for ln in lines if "Search Console" not in ln and "ClickUp" not in ln], r["id"]


def planned(client_id):
    """Blog tasks already in ClickUp for this client (names), so the same topic isn't suggested twice."""
    return [dict(r) for r in db.q("SELECT name, status, url FROM cc_tasks WHERE client_id=? AND item='blog' AND name IS NOT NULL", (client_id,))]


def planned_clash(keyword, tasks):
    kt = tokens(keyword)
    if not kt:
        return []
    return [t for t in tasks if len(kt & tokens(t["name"])) >= max(2, round(len(kt) * 0.6))]


def sources_status(client, g, aeo, research, trends=None):
    out = {"search_trends": ("used", f"{len(trends)} research blocks from the client's questionnaire") if trends
           else ("none", "no questionnaire research yet (run it in Questionnaires)"),
           "search_console": ("used", f"data through {g.get('data_through')}") if g and g.get("top_queries") else ("none", "no Search Console data stored"),
           "aeo_snapshot": ("used", f"{len(aeo['gaps'])} prompts where the client isn't named") if aeo and aeo["gaps"]
           else ("none", "no finished AEO Snapshot audit for this domain" if not aeo else "no gaps found in the latest audit"),
           "live_research": ("used", f"{len(research.get('sources') or [])} sources") if research and research.get("text") else ("none", "not run"),
           "services": ("used", "facts sheet (verified and unverified)"),
           "season": ("used", SEASONS[datetime.date.today().month]),
           "se_ranking": ("off", "switched off for now")}
    return out


# ---------------------------------------------------------------- suggest
def _market(client, facts):
    areas = [f["value"] for f in facts if f["category"] == "area"]
    if areas:
        return areas[0]
    r = db.q("SELECT address FROM cc_gbp_locations WHERE website LIKE ?", (f"%{root_domain(client.get('domain')) or '~'}%",), one=True)
    return r["address"] if r and r["address"] else "the client's market (not on file)"


def suggest(client, kind, by=None, n=6):
    """Run research and ranking for one client and kind. Returns (run summary, [topic rows]). Raises ai errors."""
    facts = F.for_client(client["id"])
    g = gsc(client["id"])
    aeo = aeo_gaps(client.get("domain"))
    market = _market(client, facts)
    services = "; ".join(f["value"] for f in facts if f["category"] == "service")[:600] or "not on file"
    today = datetime.date.today()
    season = SEASONS[today.month]
    research = ai.run("research", (
        f"Homeowners in or near {market} researching {services}. It is {season} ({today:%B %Y}). "
        f"What are they asking right now before hiring a contractor for this kind of work: costs, permits, timing, materials, "
        f"local conditions? List the 10 most useful specific questions with one line each on why they matter now. Cite sources."),
        client_id=client["id"], by=by)
    existing = existing_pages(client["id"], client.get("domain"))
    trends, _ = search_research(client["id"])
    tasks = planned(client["id"]) if kind == "blog" else []
    st = sources_status(client, g, aeo, research, trends)
    queries = [f"{q['query']} | {q['impressions']} impressions | avg position {q['position']}" for q in (g or {}).get("top_queries") or []]
    pages = [p.get("path") or p.get("url") for p in (g or {}).get("top_pages") or []]
    titles = [p["title"] for p in existing if p.get("title")][:600]  # every title the client has, so ideas don't repeat them
    what = ("blog posts (one main keyword each, for the client's website)" if kind == "blog"
            else "Google Business Profile posts (short, one idea each: a seasonal tip, a service, a project type)")
    prompt = f"""You suggest {n} {what} for {client['name']} ({client.get('domain') or 'no website on file'}), a home-services business.
Market: {market}. Month: {today:%B %Y} ({season}).

Use ONLY the sources below. For each idea, say which sources support it, using these labels exactly:
search_console, search_trends, aeo_snapshot, live_research, services, season. Never invent search volumes, rankings or statistics; quote the
numbers given here when you use them. Skip branded queries (the client's own name). Don't repeat an existing post.

CLIENT FACTS (UNVERIFIED facts may guide topics but must not be stated as claims):
{F.for_prompt(facts)}

SEARCH CONSOLE, last 30 days, top queries (query | impressions | average position):
{chr(10).join(queries) or '(none stored)'}
Top pages: {', '.join(pages) or '(none)'}

AEO SNAPSHOT prompts where the client is not named: {json.dumps(aeo['gaps']) if aeo and aeo['gaps'] else '(no audit)'}

SEARCH TRENDS AND QUESTIONS (Google Trends, People also ask, related searches in the client's city):
{chr(10).join(trends) or '(none)'}

ALREADY PLANNED IN CLICKUP (don't suggest these again):
{chr(10).join('- ' + t['name'] for t in tasks[:80]) or '(none)'}

LIVE RESEARCH (Perplexity, today):
{(research.get('text') or '')[:5000]}

EXISTING POST TITLES (avoid overlap):
{chr(10).join('- ' + t for t in titles) or '(none)'}

Return JSON only: {{"topics": [{{"title": "...", "keyword": "one main keyword", "angle": "what the piece adds for this client",
"reasons": ["specific reason with the numbers or research point it rests on", "..."], "sources": ["search_console", "..."],
"evidence": {{"search_console": "query and numbers used, if any", "search_trends": "the trend or question used, if any", "live_research": "the point used, if any"}}}}]}}
Rank best first: real demand in the client's market, a weak current ranking the piece could help, fit with the client's
main services, and timeliness for the season."""
    res = ai.run("topics", prompt, client_id=client["id"], by=by)
    data = ai.parse_json(res["text"]) or {}
    run_id = f"{client['id']}-{kind}-{int(now())}"
    allowed = {k for k, (state, _) in st.items() if state == "used"}
    rows = []
    for rank, t in enumerate((data.get("topics") or [])[:n], 1):
        if not isinstance(t, dict) or not t.get("title") or not t.get("keyword"):
            continue
        level, hits = clash(t["keyword"], existing) if kind == "blog" else gbp_clash(client["id"], t["keyword"])
        dup = planned_clash(t["keyword"], tasks)
        if dup and level != "block":
            level = "flag"
            hits = list(hits) + [{"title": "Planned in ClickUp: " + d["name"], "url": d.get("url"), "level": "flag", "overlap": 1.0} for d in dup[:2]]
        srcs = [s for s in (t.get("sources") or []) if s in allowed] or ["services"]
        tid = db.x("""INSERT INTO ct_topics (client_id, kind, title, keyword, angle, reasons, sources, evidence, rank, clash, clash_with,
                      status, run_id, provider, model, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?, 'suggested', ?,?,?,?,?)""",
                   (client["id"], kind, t["title"][:200], t["keyword"][:120], (t.get("angle") or "")[:500],
                    json.dumps([str(x)[:300] for x in (t.get("reasons") or [])][:5]), json.dumps(srcs),
                    json.dumps(t.get("evidence") or {})[:2000], rank, level, json.dumps(hits), run_id, res["provider"], res.get("model"), by, now()))
        rows.append(tid)
    cost = (research.get("cost") or 0) + (res.get("cost") or 0)
    summary = {"run_id": run_id, "sources": st, "research_sources": research.get("sources") or [], "cost": cost, "count": len(rows)}
    from aeo import kv
    kv.update(f"ct_topic_run:{client['id']}:{kind}", lambda _: summary, None)
    log("topics_suggested", client_id=client["id"], actor=by, detail={"kind": kind, "count": len(rows), "cost": round(cost, 4),
                                                                         "sources": {k: v[0] for k, v in st.items()}})
    return summary, rows


def gbp_clash(client_id, keyword):
    """GBP posts don't compete with site pages; they only shouldn't repeat a recent post."""
    recent = [{"title": r["title"], "url": r["url"]} for r in db.q(
        "SELECT title, url FROM cc_deliverables WHERE client_id=? AND item='gbp_post' ORDER BY published_at DESC LIMIT 40", (client_id,))]
    level, hits = clash(keyword, recent)
    return ("flag" if level != "none" else "none"), hits


def last_run(client_id, kind):
    from aeo import kv
    return kv.get(f"ct_topic_run:{client_id}:{kind}", None)


def for_client(client_id, kind=None):
    rows = [dict(r) for r in db.q("SELECT * FROM ct_topics WHERE client_id=? AND status IN ('suggested','picked') ORDER BY status DESC, run_id DESC, rank",
                                  (client_id,))]
    for r in rows:
        for k in ("reasons", "sources", "evidence", "clash_with"):
            try:
                r[k] = json.loads(r[k]) if r[k] else ([] if k != "evidence" else {})
            except ValueError:
                r[k] = []
    return [r for r in rows if kind is None or r["kind"] == kind]


def month_name(month):
    return month_label(month, True)
