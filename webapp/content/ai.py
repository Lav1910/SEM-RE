"""AI provider adapter for the content module (change 100).

Every call goes through run(): it picks the provider set for the job, checks the client's monthly cap first, makes the
call, works out the cost and logs it in ct_ai_calls (also failures). Switching a job to another provider is a setting.
Providers: OpenAI (text, images), Perplexity (live research), Anthropic and xAI (ready, used once their keys are set).
No Gemini. Keys come only from the server environment (aeo.config.key) and never reach the browser.
"""
import base64
import json
import urllib.error
import urllib.request

from aeo import config
from webapp import db

from .core import now, settings

PROVIDERS = {
    "openai": {"label": "OpenAI", "key": "OPENAI_API_KEY", "does": ("text", "image")},
    "perplexity": {"label": "Perplexity", "key": "PERPLEXITY_API_KEY", "does": ("research",)},
    "anthropic": {"label": "Anthropic (Claude)", "key": "ANTHROPIC_API_KEY", "does": ("text",)},
    "xai": {"label": "xAI (Grok)", "key": "XAI_API_KEY", "does": ("text", "image", "research")},
}
JOBS = [("draft", "Drafting", "text"), ("edit", "Editing against facts and rules", "text"),
        ("check", "Facts check (finding claims)", "text"), ("topics", "Ranking topic ideas", "text"),
        ("research", "Live research for topics", "research"), ("image", "Image generation", "image"),
        ("alt_text", "Alt text", "text"), ("classify", "SEO task classification", "text")]
JOB_KIND = {j: k for j, _, k in JOBS}
CAP_KIND = {"text": "text", "research": "text", "image": "image"}  # research spend counts toward the text cap


class CapReached(Exception):
    pass


class NotConfigured(Exception):
    pass


class ProviderError(Exception):
    pass


def configured(provider):
    return bool(config.key(PROVIDERS[provider]["key"]))


def providers_for(kind):
    return [p for p, d in PROVIDERS.items() if kind in d["does"]]


def month_bounds(ts=None):
    import datetime
    d = datetime.datetime.fromtimestamp(ts or now())
    start = datetime.datetime(d.year, d.month, 1)
    end = datetime.datetime(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return start.timestamp(), end.timestamp()


def spend(client_id, cap_kind=None, ts=None):
    """This month's spend for a client, all kinds or one cap kind ('text' covers research)."""
    a, b = month_bounds(ts)
    kinds = [k for k, c in CAP_KIND.items() if cap_kind is None or c == cap_kind]
    r = db.q(f"SELECT COALESCE(SUM(cost),0) AS s FROM ct_ai_calls WHERE client_id=? AND at>=? AND at<? AND kind IN ({','.join('?' for _ in kinds)})",
             [client_id, a, b] + kinds, one=True)
    return float(r["s"] or 0)


def headroom(client_id, kind):
    cap_kind = CAP_KIND[kind]
    cap = float(settings()["caps"][cap_kind])
    return cap - spend(client_id, cap_kind), cap


# ---------------------------------------------------------------- HTTP
def _post(url, body, headers, timeout=180):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise ProviderError(f"HTTP {e.code}: {e.read().decode(errors='replace')[:300]}")
    except urllib.error.URLError as e:
        raise ProviderError(f"Network error: {e.reason}")


def _tok_cost(prices, prefix, tin, tout):
    return (tin or 0) * prices[f"{prefix}_in"] / 1e6 + (tout or 0) * prices[f"{prefix}_out"] / 1e6


# ---------------------------------------------------------------- providers
def _openai_text(prompt, system, S):
    body = {"model": S["models"]["openai_text"], "input": prompt}
    if system:
        body["instructions"] = system
    d = _post("https://api.openai.com/v1/responses", body, {"Authorization": "Bearer " + config.key("OPENAI_API_KEY")})
    out = "".join(c.get("text", "") for it in d.get("output", []) if it.get("type") == "message"
                  for c in it.get("content", []) if c.get("type") == "output_text")
    u = d.get("usage") or {}
    tin, tout = u.get("input_tokens", 0), u.get("output_tokens", 0)
    return {"text": out, "model": d.get("model") or body["model"], "tokens_in": tin, "tokens_out": tout,
            "cost": _tok_cost(S["prices"], "openai_text", tin, tout), "cost_how": "estimate from tokens"}


def _openai_image(prompt, S, n=1, size="1536x1024"):
    # change 115: compressed JPEG (about a tenth the size of the default PNG) so pages and WordPress uploads stay quick
    body = {"model": S["models"]["openai_image"], "prompt": prompt, "n": n, "size": size, "output_format": "jpeg", "output_compression": 82}
    hdr = {"Authorization": "Bearer " + config.key("OPENAI_API_KEY")}
    try:
        d = _post("https://api.openai.com/v1/images/generations", body, hdr)
    except ProviderError as e:
        if "output_" not in str(e):
            raise
        body.pop("output_format"), body.pop("output_compression")  # a model without those options: plain PNG
        d = _post("https://api.openai.com/v1/images/generations", body, hdr)
    body["mime"] = "image/jpeg" if "output_format" in body else "image/png"
    imgs = [base64.b64decode(x["b64_json"]) for x in d.get("data", []) if x.get("b64_json")]
    u = d.get("usage") or {}
    if u:
        cost, how = (u.get("input_tokens", 0) * S["prices"]["openai_image_in"] + u.get("output_tokens", 0) * S["prices"]["openai_image_out"]) / 1e6, "estimate from tokens"
    else:
        cost, how = len(imgs) * S["prices"]["openai_image_each"], "estimate per image"
    return {"images": imgs, "mime": body["mime"], "model": body["model"], "tokens_in": u.get("input_tokens"), "tokens_out": u.get("output_tokens"),
            "cost": cost, "cost_how": how}


def _perplexity(prompt, S):
    body = {"effort": S["models"]["perplexity_effort"], "input": prompt, "tools": [{"type": "web_search"}]}
    d = _post("https://api.perplexity.ai/v1/agent", body, {"Authorization": "Bearer " + config.key("PERPLEXITY_API_KEY")})
    text, sources = [], []
    for it in d.get("output", []):
        if it.get("type") == "search_results":
            sources += [{"url": r.get("url"), "title": r.get("title")} for r in it.get("results", [])]
        elif it.get("type") == "message":
            text += [c.get("text", "") for c in it.get("content", []) if c.get("type") == "output_text"]
    u = d.get("usage") or {}
    cost = (u.get("cost") or {}).get("total_cost")
    return {"text": "\n".join(text), "sources": sources, "model": "perplexity-agent", "tokens_in": u.get("input_tokens"),
            "tokens_out": u.get("output_tokens"), "cost": float(cost or 0), "cost_how": "reported by Perplexity" if cost is not None else "not reported"}


def _anthropic_text(prompt, system, S):
    body = {"model": S["models"]["anthropic_text"], "max_tokens": 8000, "messages": [{"role": "user", "content": prompt}]}
    if system:
        body["system"] = system
    d = _post("https://api.anthropic.com/v1/messages", body,
              {"x-api-key": config.key("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01"})
    out = "".join(c.get("text", "") for c in d.get("content", []) if c.get("type") == "text")
    u = d.get("usage") or {}
    tin, tout = u.get("input_tokens", 0), u.get("output_tokens", 0)
    return {"text": out, "model": d.get("model") or body["model"], "tokens_in": tin, "tokens_out": tout,
            "cost": _tok_cost(S["prices"], "anthropic_text", tin, tout), "cost_how": "estimate from tokens"}


def _xai_text(prompt, system, S):
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    body = {"model": S["models"]["xai_text"], "messages": msgs}
    d = _post("https://api.x.ai/v1/chat/completions", body, {"Authorization": "Bearer " + config.key("XAI_API_KEY")})
    out = "".join((ch.get("message") or {}).get("content") or "" for ch in d.get("choices", []))
    u = d.get("usage") or {}
    tin, tout = u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
    return {"text": out, "model": d.get("model") or body["model"], "tokens_in": tin, "tokens_out": tout,
            "cost": _tok_cost(S["prices"], "xai_text", tin, tout), "cost_how": "estimate from tokens"}


def _xai_image(prompt, S, n=1, size=None):
    body = {"model": S["models"]["xai_image"], "prompt": prompt, "n": n, "response_format": "b64_json"}
    d = _post("https://api.x.ai/v1/images/generations", body, {"Authorization": "Bearer " + config.key("XAI_API_KEY")})
    imgs = [base64.b64decode(x["b64_json"]) for x in d.get("data", []) if x.get("b64_json")]
    return {"images": imgs, "model": body["model"], "cost": len(imgs) * S["prices"]["xai_image_each"], "cost_how": "estimate per image"}


def _call(provider, kind, prompt, system, S, **kw):
    if kind == "image":
        return {"openai": _openai_image, "xai": _xai_image}[provider](prompt, S, **kw)
    if kind == "research":
        if provider == "perplexity":
            return _perplexity(prompt, S)
        return _xai_text(prompt, system, S)
    return {"openai": _openai_text, "anthropic": _anthropic_text, "xai": _xai_text}[provider](prompt, system, S)


# ---------------------------------------------------------------- the one entry point
def run(job, prompt, client_id=None, item_id=None, by=None, system=None, provider=None, **kw):
    """Run one AI job. Returns the provider's result plus provider/cost; raises CapReached, NotConfigured or ProviderError.
    Every attempt is logged, including failures (cost 0 unless the provider reported one)."""
    S = settings()
    kind = JOB_KIND[job]
    if kind == "image" and not S["images"].get("enabled"):
        raise NotConfigured("AI images are switched off (an owner can switch them on in AI models and costs)")
    provider = provider or S["jobs"].get(job)
    if provider not in PROVIDERS or kind not in PROVIDERS[provider]["does"]:
        raise NotConfigured(f"{provider} can't do {kind}")
    if not configured(provider):
        raise NotConfigured(f"{PROVIDERS[provider]['label']} has no API key on the server ({PROVIDERS[provider]['key']})")
    if client_id is not None:
        left, cap = headroom(client_id, kind)
        if left <= 0:
            raise CapReached(f"This client's {CAP_KIND[kind]} cap of ${cap:,.2f} for the month is used up")
    try:
        res = _call(provider, kind, prompt, system, S, **kw)
    except ProviderError as e:
        _log(client_id, item_id, job, kind, provider, None, {}, 0, str(e)[:500], by)
        raise
    res["provider"] = provider
    _log(client_id, item_id, job, kind, provider, res.get("model"), res, 1, None, by)
    return res


def _log(client_id, item_id, job, kind, provider, model, res, ok, error, by):
    db.x("""INSERT INTO ct_ai_calls (client_id, item_id, job, kind, provider, model, tokens_in, tokens_out, images, cost, cost_how,
            ok, error, by_email, at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
         (client_id, item_id, job, kind, provider, model, res.get("tokens_in"), res.get("tokens_out"),
          len(res["images"]) if res.get("images") else None, float(res.get("cost") or 0), res.get("cost_how"), ok, error, by, now()))


def spend_table(ts=None):
    """{client_id: {"text": $, "image": $}} for this month (the settings page)."""
    a, b = month_bounds(ts)
    out = {}
    for r in db.q("SELECT client_id, kind, SUM(cost) AS s, COUNT(*) AS n FROM ct_ai_calls WHERE at>=? AND at<? GROUP BY client_id, kind", (a, b)):
        row = out.setdefault(r["client_id"], {"text": 0.0, "image": 0.0, "calls": 0})
        row[CAP_KIND.get(r["kind"], "text")] += float(r["s"] or 0)
        row["calls"] += int(r["n"] or 0)
    return out


def parse_json(text):
    """The first JSON object in a model's answer (models sometimes wrap it in a code fence). None if there isn't one."""
    import re as _re
    if not text:
        return None
    t = _re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=_re.M).strip()
    try:
        return json.loads(t)
    except ValueError:
        pass
    a, b = t.find("{"), t.rfind("}")
    if a >= 0 and b > a:
        try:
            return json.loads(t[a:b + 1])
        except ValueError:
            return None
    return None
