"""Client content questionnaires (change 105). Phase 1: research what the client's market is searching for, then draft
20-30 questions for the client to answer, for the team to review. Nothing here contacts a client.

A form moves through: inputs (the AM checks the client's services and place) -> queued -> researching -> drafting ->
draft (ready to review) | failed. Phase 3 adds published / answered / closed.

Every research signal is stored with its source, place, period and the time it was read, so each question can say why
it's asked. Paid calls (DataForSEO, the AI draft) are estimated before running, capped per client per month, and the
real charge is recorded on the form and in the spend ledger.
"""
import datetime
import json
import logging
import re
import secrets
import time

from aeo import kv
from webapp import db

from .core import now, root_domain

log = logging.getLogger("hbm.cc.qn")

SECTIONS = [
    ("projects", "Recent projects and photos"),
    ("process", "How you work"),
    ("costs", "Costs and what drives them"),
    ("local", "Local knowledge"),
    ("seasonal", "Seasonal and trending topics"),
    ("faq", "Questions customers ask you"),
    ("team", "Team, credentials and warranties"),
    ("stories", "Stories and reviews"),
]
SECTION_LABELS = dict(SECTIONS)
# the line under each section's heading on the client's form: what their answers turn into
SECTION_BLURBS = {
    "projects": "Real work we can show: these become your project posts and case studies.",
    "process": "How a project runs with you, from first call to handover.",
    "costs": "Only ranges you're happy to publish. Homeowners search for this more than anything.",
    "local": "What you know about building here that out-of-town companies don't.",
    "seasonal": "What people in your area are searching for right now.",
    "faq": "The questions you answer on every call, answered once in public.",
    "team": "The people behind the work, and what you stand behind.",
    "stories": "Moments worth sharing, in your words.",
}
KINDS = {"short": "Short answer", "long": "Long answer", "choice": "Choice", "yesno": "Yes / no", "number": "Number", "date": "Date"}
STATUS_LABELS = {"inputs": "Checking details", "queued": "Waiting to research", "researching": "Researching", "drafting": "Drafting questions",
                 "draft": "Draft ready", "failed": "Failed", "published": "Sent", "opened": "Opened", "partly": "Partly answered",
                 "answered": "Answered", "closed": "Closed", "expired": "Link expired"}
LIVE = ("published", "answered")  # a client link that works (until it expires)
BUSY = ("queued", "researching", "drafting")

# what a run costs (USD), from DataForSEO's pricing page (checked 18 Dec 2026) and typical AI usage
PRICE_TRENDS = 0.011      # Google Trends Explore, live, per request
PRICE_SERP = 0.002        # Google organic results, live, per search (People also ask + related searches)
PRICE_DRAFT = (0.02, 0.10)
MAX_SERVICES = 5          # Google Trends compares at most 5 terms in one chart
RISING_FOR = 3            # rising searches: one request per service, for the first 3
PAA_FOR = 3               # People also ask: one search per service, for the first 3

DEFAULTS = {"cap_usd": 5.0, "questions": 25, "expiry_days": 60}


class Refused(Exception):
    """A rule stops this (spending cap, wrong state, missing details). The message is shown as it is."""


# ---------------------------------------------------------------- settings
def settings():
    s = dict(DEFAULTS)
    s.update(kv.get("cc_qn_settings", None) or {})
    return s


def save_settings(by, **kw):
    clean = {}
    if "cap_usd" in kw:
        clean["cap_usd"] = max(0.0, min(50.0, float(kw["cap_usd"])))
    if "questions" in kw:
        clean["questions"] = max(20, min(30, int(kw["questions"])))
    if "expiry_days" in kw:
        clean["expiry_days"] = max(7, min(180, int(kw["expiry_days"])))
    kv.update("cc_qn_settings", lambda cur: {**(cur or {}), **clean, "set_by": by, "set_at": now()}, None)


# ---------------------------------------------------------------- forms
def _one(sql, args, key):
    """One value from one row, or None."""
    r = db.q(sql, args, one=True)
    return r[key] if r else None


def _j(v, default):
    try:
        return json.loads(v) if v else default
    except (TypeError, ValueError):
        return default


def form(fid):
    r = db.q("SELECT * FROM qn_forms WHERE id=?", (fid,), one=True)
    if not r:
        return None
    f = dict(r)
    f["inputs_j"] = _j(f["inputs"], {})
    return f


def forms_for(cid):
    return [dict(r) for r in db.q("SELECT * FROM qn_forms WHERE client_id=? ORDER BY created_at DESC", (cid,))]


def month_spend(cid, at=None):
    """What this client's questionnaires have cost this calendar month (UTC)."""
    t = datetime.datetime.fromtimestamp(at or now(), datetime.timezone.utc)
    start = datetime.datetime(t.year, t.month, 1, tzinfo=datetime.timezone.utc).timestamp()
    r = db.q("SELECT SUM(cost) AS c FROM qn_forms WHERE client_id=? AND created_at>=?", (cid, start), one=True)
    return round(float((r and r["c"]) or 0), 4)


def estimate(inputs):
    """(low, high) USD for one research + draft run with these inputs."""
    n = len(inputs.get("services") or [])
    if not n:
        return (0.0, 0.0)
    fixed = PRICE_TRENDS * (1 + min(RISING_FOR, n)) + PRICE_SERP * min(PAA_FOR, n)
    return (round(fixed + PRICE_DRAFT[0], 2), round(fixed + PRICE_DRAFT[1], 2))


def client_facts(c):
    """Who the client is and where they work, from their latest AEO Snapshot audit, else their website (free).
    -> {name, domain, city, state, state_code, country, areas, services, source}"""
    from aeo import site
    dom = root_domain(c.get("domain"))
    out = {"name": c["name"], "domain": dom, "city": "", "state": "", "state_code": "", "country": "US", "areas": [], "services": [], "source": ""}
    if not dom:
        out["source"] = "No website on the client's record"
        return out
    from . import data
    au = data.aeo_latest(dom)
    profile = market = None
    if au:
        try:
            from webapp import store
            A = store.load_json(au["id"]) or {}
            profile, market = A.get("profile"), A.get("market")
            when = datetime.datetime.fromtimestamp(au["finished_at"], datetime.timezone.utc).strftime("%-d %b %Y") if au.get("finished_at") else ""
            out["source"] = f"AEO Snapshot audit{(' of ' + when) if when else ''}"
        except Exception:  # noqa: BLE001
            log.exception("could not read audit %s", au.get("id"))
    if not profile:
        try:
            profile = site.read_site(dom, use_browser=False)
            market = site.market_from(profile)
            out["source"] = "the client's website"
        except Exception as e:  # noqa: BLE001
            out["source"] = f"Couldn't read the website ({str(e)[:80]})"
            return out
    market = market or {}
    out.update(city=market.get("city") or profile.get("city") or "", state=market.get("state") or "",
               state_code=market.get("state_code") or "", country=market.get("country") or "US")
    out["areas"] = [a for a in (profile.get("areas_served") or []) if isinstance(a, str)][:12]
    out["services"] = [s for s in (profile.get("services") or []) if isinstance(s, str) and 2 < len(s) < 80][:MAX_SERVICES]
    return out


def start(c, by):
    """A new form for this client, with its facts filled in for the AM to check. -> form id"""
    busy = db.q("SELECT id FROM qn_forms WHERE client_id=? AND status IN ('inputs','queued','researching','drafting') ORDER BY id DESC",
                (c["id"],), one=True)
    if busy:
        return busy["id"]  # one open run per client: go back to it
    facts = client_facts(c)
    return db.x("INSERT INTO qn_forms (client_id, status, inputs, created_by, created_at, updated_at) VALUES (?, 'inputs', ?, ?, ?, ?)",
                (c["id"], json.dumps(facts), by, now(), now()))


TREND_BAD = re.compile(r'[<>|"\-+=~!:*()\[\]{}]')


def clean_service(s):
    s = TREND_BAD.sub(" ", re.sub(r",", " ", s or ""))
    return re.sub(r"\s+", " ", s).strip().lower()[:90]


def save_inputs(fid, by, city, state, services, areas=""):
    """The AM's checked details. The place must be a real state/province; 1-5 services."""
    from aeo import site
    f = form(fid)
    if not f or f["status"] not in ("inputs", "failed", "draft"):
        raise Refused("This questionnaire is already running.")
    inp = dict(f["inputs_j"])
    v = site._validated(city, state, "checked by " + by, inp.get("country"))
    if not (v["city"] and v["state"]):
        raise Refused("Enter a real city and state or province (for example Austin, Texas).")
    svcs = [clean_service(s) for s in (services if isinstance(services, list) else re.split(r"[\n;]+", services or ""))]
    svcs = [s for s in dict.fromkeys(svcs) if len(s) > 2][:MAX_SERVICES]
    if not svcs:
        raise Refused("Add at least one service the client actually offers.")
    inp.update(city=v["city"], state=v["state"], state_code=v["state_code"], country=v["country"], services=svcs,
               areas=[a.strip() for a in re.split(r"[\n;,]+", areas or "") if a.strip()][:12] if areas is not None else inp.get("areas", []),
               checked_by=by, checked_at=now())
    db.x("UPDATE qn_forms SET inputs=?, updated_at=? WHERE id=?", (json.dumps(inp), now(), fid))
    return inp


def queue(fid, by):
    """Start research and drafting in the background, if the client's monthly cap allows it."""
    f = form(fid)
    if not f or f["status"] not in ("inputs", "failed", "draft"):
        raise Refused("This questionnaire is already running.")
    inp = f["inputs_j"]
    if not inp.get("checked_at"):
        raise Refused("Check the client's details first.")
    lo, hi = estimate(inp)
    cap, spent = settings()["cap_usd"], month_spend(f["client_id"])
    if spent + hi > cap:
        raise Refused(f"This would go over the ${cap:.2f} monthly cap for this client (${spent:.2f} spent so far this month).")
    db.x("DELETE FROM qn_research WHERE form_id=?", (fid,))
    db.x("UPDATE qn_forms SET status='queued', estimate=?, error=NULL, attempts=0, lease_until=NULL, updated_at=? WHERE id=?", (hi, now(), fid))
    return hi


def discard(fid):
    f = form(fid)
    if not f or f["status"] in BUSY:
        raise Refused("A running questionnaire can't be removed. Wait for it to finish.")
    if f["status"] in LIVE:
        raise Refused("Close the client's link before removing this questionnaire.")
    for t in ("qn_answers", "qn_questions", "qn_research"):
        db.x(f"DELETE FROM {t} WHERE form_id=?", (fid,))
    db.x("DELETE FROM qn_forms WHERE id=?", (fid,))


# ---------------------------------------------------------------- the background job
def pending():
    return bool(db.q("SELECT 1 FROM qn_forms WHERE status IN ('queued','researching','drafting') LIMIT 1", one=True))


def work_one():
    """Called from jobs.work(): research and draft one queued form. Returns True if it did something."""
    row = db.claim("qn_forms", "status IN ('queued','researching','drafting')", (), "updated_at", lease_seconds=280,
                   extra_set=", attempts=attempts+1")
    if not row:
        return False
    f = form(row["id"])
    if f["attempts"] > 2:
        db.x("UPDATE qn_forms SET status='failed', error=?, lease_until=NULL, updated_at=? WHERE id=?",
             (f["error"] or "Stopped after 3 tries.", now(), f["id"]))
        return True
    try:
        run(f)
    except Exception as e:  # noqa: BLE001
        log.exception("questionnaire %s failed", f["id"])
        db.x("UPDATE qn_forms SET status='failed', error=?, lease_until=NULL, updated_at=? WHERE id=?", (str(e)[:400], now(), f["id"]))
    return True


def _status(fid, status, **kw):
    sets = ", ".join(f"{k}=?" for k in kw)
    db.x(f"UPDATE qn_forms SET status=?{', ' + sets if sets else ''}, updated_at=? WHERE id=?", (status, *kw.values(), now(), fid))


def _add_cost(fid, usd):
    if not usd:
        return
    db.x("UPDATE qn_forms SET cost=cost+? WHERE id=?", (float(usd), fid))
    try:
        from aeo import budget
        budget.settle(0.0, float(usd))  # the shared spend ledger
    except Exception:  # noqa: BLE001
        pass


def _record(fid, source, label, params, data=None, cost=None, ok=True, error=None):
    db.x("INSERT INTO qn_research (form_id, source, label, params, data, cost, ok, error, at) VALUES (?,?,?,?,?,?,?,?,?)",
         (fid, source, label, json.dumps(params), json.dumps(data) if data is not None else None, cost, 1 if ok else 0,
          (error or "")[:400] or None, now()))
    _add_cost(fid, cost)


def run(f):
    fid, inp = f["id"], f["inputs_j"]
    if f["status"] in ("queued", "researching"):
        _status(fid, "researching", started_at=now())
        db.x("DELETE FROM qn_research WHERE form_id=?", (fid,))
        research(fid, f["client_id"], inp)
    _status(fid, "drafting")
    n = draft(fid, inp)
    _status(fid, "draft", drafted_at=now(), lease_until=None)
    return n


# ---------------------------------------------------------------- research
def research(fid, cid, inp):
    """Every signal is recorded, including the ones that failed (a missing source is not 'no interest')."""
    place = f"{inp['city']}, {inp['state']}"
    _record(fid, "keystone", "Client details", {"checked_by": inp.get("checked_by")},
            {k: inp.get(k) for k in ("name", "domain", "city", "state", "areas", "services", "source")})
    gsc_signal(fid, cid)
    covered(fid, cid)
    from aeo import engines
    if not engines.is_configured("google_ai_mode"):  # the DataForSEO login
        _record(fid, "trends", "Google Trends", {}, ok=False, error="DataForSEO isn't connected on the server")
        return
    trends_graph(fid, inp)
    for svc in inp["services"][:RISING_FOR]:
        trends_rising(fid, inp, svc)
    for svc in inp["services"][:PAA_FOR]:
        people_also_ask(fid, inp, f"{svc} {inp['city']}", place)


TRADE_WORDS = {"construction", "constructions", "builders", "builder", "building", "homes", "home", "custom", "design", "designs",
               "development", "developments", "renovation", "renovations", "remodeling", "pools", "pool", "spa", "fences", "fence",
               "group", "company", "contractors", "contracting", "services", "solutions", "landscaping", "brothers", "and", "the",
               "llc", "inc", "corp", "improvement", "outdoor", "living", "decks", "roofing", "essential", "coastal", "creations"}
OFF_TOPIC = re.compile(r"\b(seo|marketing|advertis\w*|jobs?|salar(y|ies)|hiring|careers?|lawsuits?|damages|court|stock|software|app|"
                       r"course|classes|degree|school|exam|test)\b", re.I)


def brand_words(name, domain):
    """The client's distinctive name words ('anderson'), not trade words ('construction')."""
    words = set(re.findall(r"[a-z]+", (name or "").lower())) | {re.sub(r"[^a-z]", "", (domain or "").split(".")[0].lower())}
    return {w for w in words if len(w) >= 4 and w not in TRADE_WORDS}


def branded(query, words):
    q = (query or "").lower()
    return any(w in q for w in words)


def gsc_signal(fid, cid):
    """The client's top Search Console queries, already stored by the daily sync (no extra call)."""
    r = db.q("SELECT text FROM cc_metrics WHERE client_id=? AND source='gsc' AND metric='overview' AND period='latest'", (cid,), one=True)
    s = _j(r and r["text"], None)
    if not s or not s.get("top_queries"):
        _record(fid, "gsc", "Search Console", {}, ok=False, error="No Search Console data stored for this client (see Delivery > Sources)")
        return
    c = db.q("SELECT name, domain FROM cc_clients WHERE id=?", (cid,), one=True)
    words = brand_words(c["name"], c["domain"]) if c else set()
    qs = [{"query": q["query"], "clicks": q.get("clicks"), "impressions": q.get("impressions"), "branded": branded(q["query"], words)}
          for q in s["top_queries"] if q.get("query")]
    _record(fid, "gsc", "Search Console: top searches", {"property": s.get("property"), "period": "last 30 days", "data_through": s.get("data_through")}, qs)


def covered(fid, cid):
    """Content already planned or done in ClickUp in the last 6 months: don't ask about these again."""
    from . import seo
    since = now() - 183 * 86400
    rows = db.q("SELECT name, parent, list_name, tags, date_created FROM cc_tasks WHERE client_id=? AND (date_created IS NULL OR date_created>?)",
                (cid, since))
    client = _one("SELECT name FROM cc_clients WHERE id=?", (cid,), "name") or ""
    tail = re.compile(r"\s*[–—-]\s*" + re.escape(client) + r"\s*$") if client else None
    out = []
    for r in rows:
        if r["name"] and seo.task_type(r["name"], None, r["list_name"], _j(r["tags"], [])) in ("content", "local"):
            out.append((tail.sub("", r["name"]) if tail else r["name"])[:140])
    out = list(dict.fromkeys(out))[:80]
    _record(fid, "clickup", "Content already in ClickUp (last 6 months)", {"since": datetime.date.fromtimestamp(since).isoformat()}, out)


def _trends_locations(inp):
    from aeo import engines
    country = engines.country_name({"country": inp.get("country") or "US"})
    return [f"{inp['state']},{country}", country] if inp.get("state") else [country]


# change 119: DataForSEO sometimes answers with a temporary error or drops the connection; one more try after a short
# pause usually works. Failed tasks aren't billed. 402xx means the account balance has run out.
RETRY_PAUSE = 2.0
TEMP_CODES = {40101, 40202, 40209}


def _temporary(code):
    return isinstance(code, int) and (code >= 50000 or code in TEMP_CODES)


def _dfs_message(task):
    code = task.get("status_code")
    if str(code).startswith("402"):
        return "DataForSEO's account balance has run out. Top it up on the Admin page, then run the research again."
    return f"DataForSEO {code}: {task.get('status_message')}"


def _dfs(url, body):
    """-> (resp, task, error). A dropped connection or a temporary DataForSEO error is tried once more."""
    from aeo import engines
    for attempt in (0, 1):
        try:
            resp = engines._post(url, [body], engines._dfs_headers())
        except Exception as e:  # noqa: BLE001
            if attempt == 0:
                time.sleep(RETRY_PAUSE)
                continue
            return None, None, str(e)
        task = (resp.get("tasks") or [{}])[0]
        code = task.get("status_code")
        if code in (20000, None):
            return resp, task, None
        if attempt == 0 and _temporary(code):
            time.sleep(RETRY_PAUSE)
            continue
        return resp, task, _dfs_message(task)
    return None, None, "no answer"


def _trends(fid, inp, keywords, item_type, label):
    """One Google Trends request from the client's state (the country if DataForSEO doesn't know the state)."""
    from aeo import engines
    last = None
    for loc in _trends_locations(inp):
        body = {"keywords": keywords, "location_name": loc, "language_code": "en", "type": "web", "time_range": "past_12_months",
                "item_types": [item_type]}
        resp, task, err = _dfs("https://api.dataforseo.com/v3/keywords_data/google_trends/explore/live", body)
        if err:
            last = err
            if task is None or "location" in err.lower():
                continue
            break
        items = []
        for res in task.get("result") or []:
            items += res.get("items") or []
        return items, loc, task.get("cost") or resp.get("cost")
    _record(fid, "trends", label, {"keywords": keywords}, ok=False, error=last or "no answer")
    return None, None, None


def trends_graph(fid, inp):
    """Interest over the last 12 months for up to 5 services: which are rising, and which months peak."""
    kws = inp["services"][:MAX_SERVICES]
    items, loc, cost = _trends(fid, inp, kws, "google_trends_graph", "Google Trends: interest over 12 months")
    if items is None:
        return
    g = next((i for i in items if i.get("type") == "google_trends_graph"), None) or {}
    points = [p for p in g.get("data") or [] if not p.get("missing_data")]
    out = []
    for k, kw in enumerate(g.get("keywords") or kws):
        series = [(p.get("date_from"), (p.get("values") or [None] * (k + 1))[k]) for p in points]
        series = [(d, v) for d, v in series if isinstance(v, (int, float))]
        if not series:
            out.append({"keyword": kw, "note": "not enough searches to show a trend"})
            continue
        months = {}
        for d, v in series:
            months.setdefault((d or "")[:7], []).append(v)
        avg = {m: sum(v) / len(v) for m, v in months.items() if m}
        recent, earlier = series[-13:], series[:-13] or series[:1]
        mean = lambda xs: sum(v for _, v in xs) / max(1, len(xs))  # noqa: E731
        change = round((mean(recent) - mean(earlier)) / max(1.0, mean(earlier)) * 100)
        peaks = sorted(avg, key=lambda m: -avg[m])[:3]
        out.append({"keyword": kw, "change_vs_earlier_pct": change, "peak_months": [datetime.date.fromisoformat(m + "-01").strftime("%B") for m in peaks],
                    "latest": series[-1][1]})
    _record(fid, "trends", "Google Trends: interest over 12 months", {"keywords": kws, "location": loc, "period": "past 12 months"}, out, cost)


def trends_rising(fid, inp, svc):
    items, loc, cost = _trends(fid, inp, [svc], "google_trends_queries_list", f"Google Trends: searches related to \u201c{svc}\u201d")
    if items is None:
        return
    q = next((i for i in items if i.get("type") == "google_trends_queries_list"), None) or {}
    d = q.get("data") or {}
    pick = lambda xs: [{"query": x.get("query"), "value": x.get("value")} for x in (xs or [])[:12] if x.get("query")]  # noqa: E731
    _record(fid, "trends", f"Google Trends: searches related to \u201c{svc}\u201d", {"keyword": svc, "location": loc, "period": "past 12 months"},
            {"rising": pick(d.get("rising")), "top": pick(d.get("top"))}, cost)


def people_also_ask(fid, inp, query, place):
    """What Google shows for this search: People also ask questions and related searches."""
    from aeo import engines
    market = {"city": inp["city"], "state": inp["state"], "country": inp.get("country") or "US"}
    last = None
    for loc in engines._dfs_locations(market):
        resp, task, err = _dfs("https://api.dataforseo.com/v3/serp/google/organic/live/advanced",
                               {"keyword": query, "location_name": loc, "language_code": "en", "device": "desktop", "depth": 10})
        if err:
            last = err
            if task is None or "location" in err.lower():
                continue
            break
        paa, related = [], []
        for res in task.get("result") or []:
            for it in res.get("items") or []:
                if it.get("type") == "people_also_ask":
                    paa += [x.get("title") for x in it.get("items") or [] if x.get("title")]
                elif it.get("type") == "related_searches":
                    related += [x for x in it.get("items") or [] if isinstance(x, str)]
        _record(fid, "paa", f"Google: \u201c{query}\u201d", {"query": query, "location": loc},
                {"people_also_ask": paa[:12], "related_searches": related[:12]}, task.get("cost") or resp.get("cost"))
        return
    _record(fid, "paa", f"Google: \u201c{query}\u201d", {"query": query}, ok=False, error=last or "no answer")


def research_rows(fid):
    out = []
    for r in db.q("SELECT * FROM qn_research WHERE form_id=? ORDER BY id", (fid,)):
        r = dict(r)
        r["params_j"], r["data_j"] = _j(r["params"], {}), _j(r["data"], None)
        out.append(r)
    return out


# ---------------------------------------------------------------- drafting
def signals(fid):
    """The research as short numbered lines for the AI, and the same as {id: label} for the screens."""
    lines, labels = [], {}
    n = 0
    for r in research_rows(fid):
        if not r["ok"] or r["source"] == "keystone":
            continue
        d = r["data_j"]
        bits = []
        if r["source"] == "gsc":  # searches for the client's own name say nothing about topics
            bits = [f"{q['query']} ({q.get('impressions') or 0} impressions)" for q in d[:15] if not q.get("branded")]
        elif r["source"] == "clickup":
            bits = d[:40]
        elif r["source"] == "trends" and isinstance(d, list):
            bits = [f"{x['keyword']}: {x.get('note') or str(x.get('change_vs_earlier_pct')) + '% vs earlier in the year, peaks in ' + ', '.join(x.get('peak_months') or [])}" for x in d]
        elif r["source"] == "trends":
            bits = [f"rising: {x['query']} (+{x['value']}%)" for x in d.get("rising") or [] if not OFF_TOPIC.search(x["query"] or "")] + \
                   [f"top: {x['query']}" for x in (d.get("top") or [])[:6] if not OFF_TOPIC.search(x["query"] or "")]
        elif r["source"] == "paa":
            bits = [f"asked: {x}" for x in d.get("people_also_ask") or []] + [f"related: {x}" for x in d.get("related_searches") or []]
        if not bits:
            continue
        n += 1
        sid = f"S{n}"
        labels[sid] = r["label"]
        lines.append(f"{sid} [{r['label']}{' · ' + r['params_j'].get('location') if r['params_j'].get('location') else ''}]\n  - " + "\n  - ".join(map(str, bits)))
    return lines, labels


def prompt(inp, sig_lines, count):
    secs = "\n".join(f"- {k}: {lab}" for k, lab in SECTIONS)
    return f"""You write questionnaires that a marketing agency (Home Builder Marketers) sends to one of its clients, a home
building / remodeling / outdoor-living business, so the agency can publish Google Business Profile posts and blogs built
on the client's own first-hand knowledge.

CLIENT
- Business: {inp.get('name')} ({inp.get('domain')})
- Main place: {inp['city']}, {inp['state']}
- Areas served (from their site): {', '.join(inp.get('areas') or []) or 'not listed'}
- Services (checked by the agency): {', '.join(inp['services'])}

RESEARCH SIGNALS (what people in this market search for; refer to them by id)
{chr(10).join(sig_lines) or '(no research signals were available)'}

Write exactly {count} questions for the client, spread across ALL of these sections (2 to 5 each):
{secs}

Rules:
- Ask for things only the client knows: real projects, timelines, materials they use, price ranges they're comfortable
  publishing, permits and HOA experience in their area, what customers ask, seasonal advice, their team and warranties.
- Use the research: questions in "seasonal" and "faq" should come from rising or asked searches. Don't ask about topics
  in the "Content already in ClickUp" signal.
- Only name places from the client's main place or areas served. Never invent towns, facts, numbers or credentials.
- Plain, friendly English a busy builder can answer on a phone. One thing per question. No jargon like SEO or keywords.
- Never ask for passwords, logins, payment or bank details, tax numbers, or customers' names, phone numbers, emails or
  addresses. Ask about projects in a way that doesn't identify the homeowner.
- Reviews: ask neutrally (e.g. how they ask every customer for feedback, a story they're proud of). Never ask them to
  pick happy customers, offer incentives, or get 5-star reviews.
- kind is one of: short, long, choice, yesno, number, date. Give "options" (2-6) only for choice.
- help: one short line that makes it easier to answer (an example of a good answer), or "".
- feeds: what the answer lets the agency publish, e.g. "2 GBP posts", "Blog: Deck permits in {inp['city']}", "Service page FAQ".
- signal: the id of the research signal behind the question (e.g. "S3"), or "core" for an essential question.

Return only JSON: {{"questions": [{{"section": "...", "text": "...", "help": "...", "kind": "...", "options": [], "feeds": "...", "signal": "..."}}]}}"""


BLOCK = [
    (re.compile(r"\b(passwords?|passcodes?|log ?ins?|sign[- ]?ins?|credentials?|credit cards?|card numbers?|bank|routing|account numbers?|ssn|social security|tax id|\bein\b)\b", re.I), "asks for private or financial details"),
    (re.compile(r"\b(customer|client|homeowner|buyer)s?'?\s*(full )?(names?|phone|e-?mail|address|contact)", re.I), "asks for customers' personal details"),
    (re.compile(r"\b(names?|phone numbers?|e-?mails?|e-?mail addresses|home addresses|contact (details|info))\b.{0,40}\b(customers?|clients?|homeowners?|buyers?)\b", re.I), "asks for customers' personal details"),
    (re.compile(r"(5|five)[- ]star|happ(y|iest) (customers|clients)|satisfied (customers|clients)|best (customers|clients)|positive reviews?|incentive|discount for (a )?review|gift card", re.I), "steers reviews"),
    (re.compile(r"\{|\}|\[(city|town|area|location|name)\]|\byour city\b|\bcity name\b|lorem|\bxyz\b", re.I), "has a placeholder"),
]


def _words(t):
    return {w for w in re.findall(r"[a-z0-9]+", (t or "").lower()) if len(w) > 2}


def check(questions, count):
    """The automatic checks. -> (kept, dropped [(question, reason)])"""
    kept, dropped = [], []
    for q in questions:
        text = re.sub(r"\s+", " ", str(q.get("text") or "")).strip()
        if len(text) < 8:
            dropped.append((q, "empty"))
            continue
        why = next((reason for rx, reason in BLOCK if rx.search(text) or rx.search(str(q.get("help") or ""))), None)
        if why:
            dropped.append((q, why))
            continue
        w = _words(text)
        if any(len(w & _words(k["text"])) / max(1, len(w | _words(k["text"]))) >= 0.75 for k in kept):
            dropped.append((q, "repeats another question"))
            continue
        kind = q.get("kind") if q.get("kind") in KINDS else "long"
        opts = [str(o)[:80] for o in (q.get("options") or []) if str(o).strip()][:6] if kind == "choice" else []
        if kind == "choice" and len(opts) < 2:
            kind, opts = "long", []
        kept.append({"section": q.get("section") if q.get("section") in SECTION_LABELS else "faq", "text": text[:400],
                     "help": re.sub(r"\s+", " ", str(q.get("help") or "")).strip()[:300], "kind": kind, "options": opts,
                     "feeds": str(q.get("feeds") or "")[:120], "signal": str(q.get("signal") or "core")[:12]})
    order = {k: i for i, (k, _) in enumerate(SECTIONS)}
    kept.sort(key=lambda q: order[q["section"]])
    return kept[:count], dropped


def draft(fid, inp):
    from aeo import llm
    provider = "chatgpt" if llm.available("chatgpt") else "gemini"
    if not llm.available(provider):
        raise RuntimeError("No AI provider is connected on the server (OPENAI_API_KEY or GEMINI_API_KEY)")
    lines, labels = signals(fid)
    count = settings()["questions"]
    ans, cost = llm.json_answer(prompt(inp, lines, count), provider=provider, timeout=150)
    _add_cost(fid, cost)
    raw = ans.get("questions") if isinstance(ans, dict) else ans
    kept, dropped = check(raw or [], count)
    _record(fid, "draft", "AI draft", {"provider": provider, "asked_for": count, "returned": len(raw or []), "kept": len(kept)},
            {"dropped": [{"text": str(q.get("text"))[:200], "why": why} for q, why in dropped], "signals": labels})
    if not kept:
        raise RuntimeError("The AI draft had no usable questions")
    db.x("DELETE FROM qn_questions WHERE form_id=? AND edited=0", (fid,))
    base = _one("SELECT MAX(pos) AS p FROM qn_questions WHERE form_id=?", (fid,), "p") or 0
    for i, q in enumerate(kept, 1):
        db.x("""INSERT INTO qn_questions (form_id, section, pos, text, help, kind, options, feeds, signal, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
             (fid, q["section"], base + i, q["text"], q["help"], q["kind"], json.dumps(q["options"]), q["feeds"], q["signal"], now()))
    return len(kept)


# ---------------------------------------------------------------- editing the draft
def questions(fid, include_removed=False):
    rows = [dict(r) for r in db.q("SELECT * FROM qn_questions WHERE form_id=? ORDER BY pos, id", (fid,))]
    out = []
    order = {k: i for i, (k, _) in enumerate(SECTIONS)}
    for r in rows:
        if r["removed"] and not include_removed:
            continue
        r["options_j"] = _j(r["options"], [])
        out.append(r)
    out.sort(key=lambda r: (order.get(r["section"], 99), r["pos"], r["id"]))
    return out


def _editable(fid):
    f = form(fid)
    if not f or f["status"] != "draft":
        raise Refused("Questions can only be changed while the questionnaire is a draft.")
    return f


def edit_question(qid, by, text, help="", kind="long", options="", section=None):
    r = db.q("SELECT form_id, section FROM qn_questions WHERE id=?", (qid,), one=True)
    if not r:
        raise Refused("That question no longer exists.")
    _editable(r["form_id"])
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) < 8:
        raise Refused("Write the question (at least a few words).")
    kind = kind if kind in KINDS else "long"
    opts = [o.strip()[:80] for o in re.split(r"[\n;]+", options or "") if o.strip()][:6] if kind == "choice" else []
    if kind == "choice" and len(opts) < 2:
        raise Refused("A choice question needs at least two options (one per line).")
    db.x("UPDATE qn_questions SET text=?, help=?, kind=?, options=?, section=?, edited=1, updated_at=? WHERE id=?",
         (text[:400], (help or "").strip()[:300], kind, json.dumps(opts), section if section in SECTION_LABELS else r["section"], now(), qid))


def add_question(fid, by, section, text, help="", kind="long", options=""):
    _editable(fid)
    pos = (_one("SELECT MAX(pos) AS p FROM qn_questions WHERE form_id=?", (fid,), "p") or 0) + 1
    qid = db.x("INSERT INTO qn_questions (form_id, section, pos, text, kind, signal, edited, updated_at) VALUES (?,?,?,?,?,?,1,?)",
               (fid, section if section in SECTION_LABELS else "faq", pos, "New question", "long", "added", now()))
    edit_question(qid, by, text, help, kind, options, section)
    return qid


def set_removed(qid, removed):
    r = db.q("SELECT form_id FROM qn_questions WHERE id=?", (qid,), one=True)
    if not r:
        raise Refused("That question no longer exists.")
    _editable(r["form_id"])
    db.x("UPDATE qn_questions SET removed=?, updated_at=? WHERE id=?", (1 if removed else 0, now(), qid))


def move(qid, step):
    """Swap with the neighbour in the same section."""
    r = db.q("SELECT form_id, section FROM qn_questions WHERE id=?", (qid,), one=True)
    if not r:
        raise Refused("That question no longer exists.")
    _editable(r["form_id"])
    sib = [q for q in questions(r["form_id"]) if q["section"] == r["section"]]
    i = next((k for k, q in enumerate(sib) if q["id"] == qid), None)
    j = (i or 0) + step
    if i is None or not 0 <= j < len(sib):
        return
    a, b = sib[i], sib[j]
    db.x("UPDATE qn_questions SET pos=? WHERE id=?", (b["pos"], a["id"]))
    db.x("UPDATE qn_questions SET pos=? WHERE id=?", (a["pos"] if a["pos"] != b["pos"] else a["pos"] + step, b["id"]))


def new_token():
    return secrets.token_urlsafe(24)


def overview():
    """Every active client with its latest questionnaire, for the list screen."""
    latest = {}
    for r in db.q("SELECT * FROM qn_forms ORDER BY created_at DESC"):
        latest.setdefault(r["client_id"], dict(r))
    counts = {r["form_id"]: r["n"] for r in db.q("SELECT form_id, COUNT(*) AS n FROM qn_questions WHERE removed=0 GROUP BY form_id")}
    answered = {r["form_id"]: r["n"] for r in db.q("SELECT form_id, COUNT(*) AS n FROM qn_answers GROUP BY form_id")}
    out = []
    for c in db.q("SELECT id, name, domain, package, am_id FROM cc_clients WHERE status='active' ORDER BY LOWER(name)"):
        c = dict(c)
        f = latest.get(c["id"])
        c["form"] = f
        c["questions"] = counts.get(f["id"], 0) if f else 0
        c["answered"] = answered.get(f["id"], 0) if f else 0
        c["shown_status"] = display_status(f, c["answered"]) if f else None
        out.append(c)
    return out


# ---------------------------------------------------------------- the client's private link (change 108)
MAX_ANSWER = 6000        # characters in one answer
MAX_SAVES = 600          # saves per form in 10 minutes (typing autosaves; this only stops abuse)
NOTIFY_GAP = 30 * 60     # the AM hears about a send at most every 30 minutes
URL_RX = re.compile(r"^https?://[^\s<>\"']{4,490}$", re.I)


def publish(fid, by):
    """Freeze the questions and the client's theme and make the private link."""
    from . import theme
    f = form(fid)
    if not f or f["status"] != "draft":
        raise Refused("Only a draft can be published.")
    if not questions(fid):
        raise Refused("Add at least one question first.")
    days = settings()["expiry_days"]
    db.x("""UPDATE qn_forms SET status='published', token=?, theme=?, published_by=?, published_at=?, expires_at=?, closed_at=NULL,
            updated_at=? WHERE id=?""",
         (new_token(), json.dumps(theme.theme_for(f["client_id"])), by, now(), now() + days * 86400, now(), fid))


def new_link(fid, by):
    """A fresh link (the old one stops working): for a link sent to the wrong person, or to reopen a closed one."""
    f = form(fid)
    if not f or not f["token"]:
        raise Refused("This questionnaire hasn't been published.")
    status = "answered" if f["submitted_at"] else "published"
    db.x("UPDATE qn_forms SET token=?, status=?, expires_at=?, closed_at=NULL, updated_at=? WHERE id=?",
         (new_token(), status, now() + settings()["expiry_days"] * 86400, now(), fid))


def close(fid, by):
    f = form(fid)
    if not f or f["status"] not in LIVE:
        raise Refused("This link isn't open.")
    db.x("UPDATE qn_forms SET status='closed', closed_at=?, updated_at=? WHERE id=?", (now(), now(), fid))


def by_token(token):
    if not token or len(token) < 20 or len(token) > 64:
        return None
    r = db.q("SELECT id FROM qn_forms WHERE token=?", (token,), one=True)
    return form(r["id"]) if r else None


def link_state(f):
    """'ok', 'closed' or 'expired' for a published form."""
    if f["status"] == "closed":
        return "closed"
    if f["status"] not in LIVE:
        return "closed"
    if f["expires_at"] and f["expires_at"] < now():
        return "expired"
    return "ok"


def answers(fid):
    return {r["question_id"]: dict(r) for r in db.q("SELECT * FROM qn_answers WHERE form_id=?", (fid,))}


def display_status(f, answered=0):
    """What the lists show: Sent / Opened / Partly answered / Answered / Closed / Link expired, else the build status."""
    if f["status"] == "closed":
        return "closed"
    if f["status"] in LIVE:
        if f["expires_at"] and f["expires_at"] < now() and not f["submitted_at"]:
            return "expired"
        if f["submitted_at"]:
            return "answered"
        if answered:
            return "partly"
        return "opened" if f["opened_at"] else "published"
    return f["status"]


def mark_open(f):
    db.x("UPDATE qn_forms SET opened_at=COALESCE(opened_at, ?), last_seen_at=?, visits=visits+1 WHERE id=?", (now(), now(), f["id"]))


def _throttle(f):
    t = now()
    if not f["saves_at"] or t - f["saves_at"] > 600:
        db.x("UPDATE qn_forms SET saves_at=?, saves_n=1 WHERE id=?", (t, f["id"]))
        return
    if (f["saves_n"] or 0) >= MAX_SAVES:
        raise Refused("Too many saves in a short time. Wait a few minutes and try again.")
    db.x("UPDATE qn_forms SET saves_n=saves_n+1 WHERE id=?", (f["id"],))


def clean_answer(q, value):
    """The client's answer in the shape its question expects. Raises Refused if it doesn't fit."""
    v = (value or "").replace("\r\n", "\n").strip()
    if not v:
        return ""
    if len(v) > MAX_ANSWER:
        raise Refused(f"That answer is too long (over {MAX_ANSWER} characters).")
    kind = q["kind"]
    if kind == "choice" and v not in (q.get("options_j") or _j(q.get("options"), [])):
        raise Refused("Pick one of the options.")
    if kind == "yesno" and v not in ("Yes", "No"):
        raise Refused("Pick yes or no.")
    if kind == "number" and not re.fullmatch(r"-?\d{1,12}([.,]\d{1,4})?", v.replace(",", "")):
        raise Refused("Enter a number.")
    if kind == "date":
        try:
            datetime.date.fromisoformat(v)
        except ValueError:
            raise Refused("Enter a date.")
    if kind == "short":
        v = re.sub(r"\s+", " ", v)[:600]
    return v


def save_answer(f, qid, value):
    """One answer from the client's link (autosave). An answer the team had confirmed goes back to unconfirmed if it changes."""
    if link_state(f) != "ok":
        raise Refused("This link has closed.")
    q = next((x for x in questions(f["id"]) if x["id"] == qid), None)
    if not q:
        raise Refused("That question isn't on this form.")
    _throttle(f)
    v = clean_answer(q, value)
    old = db.q("SELECT value FROM qn_answers WHERE question_id=?", (qid,), one=True)
    if not v:
        db.x("DELETE FROM qn_answers WHERE question_id=?", (qid,))
    elif old and old["value"] == v:
        pass
    elif old:
        db.x("UPDATE qn_answers SET value=?, saved_at=?, checked_by=NULL, checked_at=NULL WHERE question_id=?", (v, now(), qid))
    else:
        db.x("INSERT INTO qn_answers (question_id, form_id, value, saved_at) VALUES (?,?,?,?)", (qid, f["id"], v, now()))
    db.x("UPDATE qn_forms SET last_seen_at=? WHERE id=?", (now(), f["id"]))
    return v


def save_photos(f, url):
    if link_state(f) != "ok":
        raise Refused("This link has closed.")
    _throttle(f)
    u = (url or "").strip()
    if u and not URL_RX.match(u):
        raise Refused("Paste the full link, starting with https://")
    db.x("UPDATE qn_forms SET photos_url=?, last_seen_at=? WHERE id=?", (u or None, now(), f["id"]))
    return u


def submit(f):
    """The client pressed Send. They can keep editing until the link closes; each send tells the AM (at most every 30 min)."""
    if link_state(f) != "ok":
        raise Refused("This link has closed.")
    db.x("UPDATE qn_forms SET status='answered', submitted_at=?, last_seen_at=?, updated_at=? WHERE id=?", (now(), now(), now(), f["id"]))
    f = form(f["id"])
    if not f["notified_at"] or now() - f["notified_at"] > NOTIFY_GAP:
        if notify(f):
            db.x("UPDATE qn_forms SET notified_at=? WHERE id=?", (now(), f["id"]))
    return f


def recipients(f):
    """The client's AM and whoever published the form."""
    out = []
    c = db.q("SELECT am_id FROM cc_clients WHERE id=?", (f["client_id"],), one=True)
    if c and c["am_id"]:
        p = db.q("SELECT email FROM cc_people WHERE id=? AND active=1", (c["am_id"],), one=True)
        if p and p["email"]:
            out.append(p["email"])
    if f.get("published_by"):
        out.append(f["published_by"])
    return [e for e in dict.fromkeys(x.strip().lower() for x in out) if "@" in e]


def notify(f):
    """Email the AM that answers arrived. Never includes the answers themselves (they stay in Keystone)."""
    import os
    from html import escape
    from webapp import mailer
    to = recipients(f)
    if not to:
        return False
    c = db.q("SELECT name FROM cc_clients WHERE id=?", (f["client_id"],), one=True)
    n = db.q("SELECT COUNT(*) AS n FROM qn_answers WHERE form_id=?", (f["id"],), one=True)["n"]
    total = len(questions(f["id"]))
    base = os.environ.get("PUBLIC_URL", "").rstrip("/")
    link = f"{base}/delivery/questionnaires/form/{f['id']}?tab=answers"
    subject = f"{c['name']} answered their content questionnaire ({n} of {total})"
    text = f"{c['name']} sent their questionnaire answers: {n} of {total} questions answered.\n\nRead and confirm them in Keystone: {link}"
    ok = False
    for addr in to:
        try:
            mailer.send(addr, subject, text, f"<p>{escape(text.splitlines()[0])}</p><p><a href=\"{escape(link)}\">Read and confirm them in Keystone</a></p>")
            ok = True
        except Exception:  # noqa: BLE001  (email trouble must never lose the client's answers)
            log.exception("questionnaire %s: couldn't email %s", f["id"], addr)
    return ok


def confirm(fid, qids, by):
    """The team has checked these answers against what they know: they can now be used as facts."""
    ids = [int(q) for q in qids if str(q).isdigit()]
    for qid in ids:
        db.x("UPDATE qn_answers SET checked_by=?, checked_at=? WHERE question_id=? AND form_id=? AND checked_at IS NULL", (by, now(), qid, fid))
    return len(ids)


def unconfirm(fid, qid):
    db.x("UPDATE qn_answers SET checked_by=NULL, checked_at=NULL WHERE question_id=? AND form_id=?", (qid, fid))


def answers_text(f, c):
    """All answers as plain text, for writers (Copy all answers)."""
    a = answers(f["id"])
    lines = [f"{c['name']} · content questionnaire answers", ""]
    for key, label in SECTIONS:
        sec = [q for q in questions(f["id"]) if q["section"] == key]
        if not sec:
            continue
        lines.append(label.upper())
        for q in sec:
            lines.append(f"Q: {q['text']}")
            lines.append(f"A: {(a.get(q['id']) or {}).get('value') or '(not answered)'}")
            lines.append("")
    if f.get("photos_url"):
        lines.append(f"Photos: {f['photos_url']}")
    return "\n".join(lines).strip()


def share_message(c, n_questions, link):
    """The note the AM sends with the link (editable before copying)."""
    mins = max(5, round(n_questions * 1.1))
    return (f"Hi {c['name']} team,\n\nWe're planning your next Google posts and blog articles, and the best ones come from things "
            f"only you know. Could you answer a few questions for us? It takes about {mins} minutes, saves as you go, and you can "
            f"skip anything.\n\n{link}\n\nIf you have project photos, there's a spot to share a folder link at the end. Thank you!")


def latest_shareable(cid):
    """The client's newest questionnaire that is ready to send or already sent (not removed, not still being built)."""
    r = db.q("""SELECT id FROM qn_forms WHERE client_id=? AND status IN ('draft','published','answered','closed')
                ORDER BY COALESCE(published_at, drafted_at, created_at) DESC""", (cid,), one=True)
    return form(r["id"]) if r else None
