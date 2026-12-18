"""Client form themes (change 106): the colours and fonts of a client's own website, made into a readable form theme.

How it reads a site: api/theme.js (a serverless Chromium on Vercel) opens the homepage, allowed to load only that site,
its stylesheets/fonts/images and Google Fonts, and runs api/_theme-extract.js, which reports how the page is actually
drawn (buttons, header, headings, links, large backgrounds, fonts). Reading the site's code instead isn't reliable:
page builders ship default palettes, review widgets add Google's colours, frameworks add alert colours.

pick() turns that report into a theme, ignoring known noise colours, mapping fonts to Google Fonts, and fixing contrast
so text is always readable (WCAG AA). The AM can adjust every value afterwards; edits are kept until they read again.
"""
import colorsys
import json
import os
import re
import urllib.request

from webapp import db

from .core import now, root_domain

FIELDS = ("primary", "on_primary", "deep", "on_deep", "ink", "muted", "bg", "surface", "line", "link", "font_head", "font_body")
DEFAULT = {"primary": "#0A686A", "deep": "#16302F", "ink": "#16302F", "bg": "#FFFFFF", "font_head": "Poppins", "font_body": "Poppins",
           "head_weight": 600, "radius": 8, "btn_upper": False}

# colours that come with tools, not with the brand (within a small distance). Bootstrap's alert colours aren't here: they
# don't show on the parts read (buttons, links, headings, large areas), and real brands use those shades (Anderson's amber).
NOISE = ["#6EC1E4", "#54595F", "#7A7A7A", "#61CE70",                          # Elementor's defaults
         "#CC3366",                                                         # Hello Elementor theme link colour
         "#4285F4", "#EA4335", "#FBBC05", "#34A853",                        # Google (review badges)
         "#1877F2", "#3B5998", "#25D366", "#E1306C", "#0A66C2", "#FF0000", "#1DA1F2", "#000000"]  # social icons, black

GOOGLE_FONTS = {f.lower(): f for f in """Urbanist Archivo Poppins Montserrat Inter Roboto Lato Raleway Jost Nunito Rubik Mulish Karla Figtree Sora
Manrope Outfit Barlow Oswald Merriweather Lora Rubik Heebo Hind Assistant Kanit Cabin Ubuntu Quicksand Anton Teko Rajdhani Saira Questrial
Spectral Bitter Arvo Domine Alegreya Tinos Arimo Syne Epilogue Onest Lexend Prata Cinzel Marcellus Philosopher Ysabeau Inconsolata""".split()}
GOOGLE_FONTS.update({f.lower(): f for f in [
    "Open Sans", "Source Sans 3", "Source Sans Pro", "Playfair Display", "Nunito Sans", "Work Sans", "DM Sans", "DM Serif Display",
    "Plus Jakarta Sans", "Cormorant Garamond", "Cormorant", "EB Garamond", "Libre Baskerville", "Libre Franklin", "Josefin Sans",
    "Space Grotesk", "PT Sans", "PT Serif", "Noto Sans", "Noto Serif", "Bebas Neue", "Fira Sans", "IBM Plex Sans", "IBM Plex Serif",
    "Crimson Text", "Bodoni Moda", "Abril Fatface", "Archivo Narrow", "Archivo Black", "Red Hat Display", "Albert Sans", "Be Vietnam Pro",
    "Public Sans", "Titillium Web", "Exo 2", "Zilla Slab", "Roboto Slab", "Roboto Condensed", "Roboto Flex", "Varela Round", "Maven Pro",
    "Encode Sans", "Big Shoulders Display", "League Spartan", "Instrument Sans", "Golos Text", "Gothic A1", "Yeseva One",
    "Old Standard TT", "Barlow Condensed", "Barlow Semi Condensed", "Oswald", "Merriweather Sans", "Raleway Dots", "Cormorant Infant",
    "Montserrat Alternates", "Hanken Grotesk", "Schibsted Grotesk", "Bricolage Grotesque", "Instrument Serif", "Fraunces", "Literata",
    "Newsreader", "Source Serif 4", "Lusitana", "Marcellus SC", "Cinzel Decorative", "Josefin Slab", "Libre Caslon Text"]})
# popular non-Google fonts -> the closest Google font
SIMILAR = {"helvetica": "Inter", "helvetica neue": "Inter", "arial": "Inter", "proxima nova": "Montserrat", "gotham": "Montserrat",
           "avenir": "Nunito Sans", "avenir next": "Nunito Sans", "futura": "Jost", "futura pt": "Jost", "brandon grotesque": "Josefin Sans",
           "gilroy": "Plus Jakarta Sans", "circular": "DM Sans", "graphik": "Inter", "sofia pro": "Outfit", "museo sans": "Nunito Sans",
           "georgia": "Lora", "times new roman": "Tinos", "times": "Tinos", "garamond": "EB Garamond", "baskerville": "Libre Baskerville",
           "segoe ui": "Inter", "system-ui": "Inter", "-apple-system": "Inter", "sans-serif": "Inter", "serif": "Lora",
           "trajan pro": "Cinzel", "didot": "Bodoni Moda", "neue haas grotesk": "Inter", "aktiv grotesk": "Inter", "acumin pro": "Inter"}
SKIP_FONTS = ("fontawesome", "font awesome", "eicons", "dashicons", "icomoon", "material icons", "elementor")


class Unavailable(Exception):
    """Reading a site needs the browser function (live Keystone)."""


# ---------------------------------------------------------------- colour maths
def parse(c):
    """CSS colour (rgb(), rgba(), #hex) -> (r, g, b, a) or None."""
    c = (c or "").strip().lower()
    m = re.match(r"rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,\s/]+([\d.]+%?))?\s*\)", c)
    if m:
        a = m.group(4)
        a = (float(a[:-1]) / 100 if a.endswith("%") else float(a)) if a else 1.0
        return (int(float(m.group(1))), int(float(m.group(2))), int(float(m.group(3))), a)
    m = re.match(r"#([0-9a-f]{3}|[0-9a-f]{6})$", c)
    if m:
        h = m.group(1)
        h = "".join(ch * 2 for ch in h) if len(h) == 3 else h
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0)
    return None


def hexc(rgb):
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(round(v)))) for v in rgb[:3])


def lum(rgb):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = rgb[:3]
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a, b):
    la, lb = lum(a), lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def chroma(rgb):
    return max(rgb[:3]) - min(rgb[:3])


def neutral(rgb):
    return chroma(rgb) < 28


def dist(a, b):
    return sum((x - y) ** 2 for x, y in zip(a[:3], b[:3])) ** 0.5


def is_noise(rgb):
    return any(dist(rgb, parse(n)) < 14 for n in NOISE)


def mix(a, b, t):
    """a moved toward b by t (0..1)."""
    return tuple(x + (y - x) * t for x, y in zip(a[:3], b[:3]))


def shade(rgb, factor):
    """Darken (factor < 0) or lighten (> 0) keeping the hue."""
    h, l, s = colorsys.rgb_to_hls(*(v / 255 for v in rgb[:3]))
    l = max(0.0, min(1.0, l + factor))
    return tuple(v * 255 for v in colorsys.hls_to_rgb(h, l, s))


WHITE, INK = (255, 255, 255), (22, 28, 32)


def readable_on(bg, want=4.5):
    """(text colour, bg) where the text reaches `want` contrast: white or near-black, darkening/lightening bg if needed."""
    for _ in range(40):
        w, k = contrast(WHITE, bg), contrast(INK, bg)
        if max(w, k) >= want:
            return (WHITE if w >= k else INK), bg
        bg = shade(bg, -0.03 if w >= k else 0.03)
    return WHITE, bg


def ensure(fg, bg, want):
    """fg darkened (on a light bg) or lightened (on a dark bg) until it reaches `want` against bg."""
    step = -0.03 if lum(bg) > 0.4 else 0.03
    for _ in range(40):
        if contrast(fg, bg) >= want:
            return fg
        fg = shade(fg, step)
    return INK if lum(bg) > 0.4 else WHITE


# ---------------------------------------------------------------- picking a theme
def _solid(c, min_alpha=0.8):
    p = parse(c)
    return p if p and p[3] >= min_alpha else None


def font_for(name):
    """A Google Font for this family name -> (font, how) where how is 'same' or 'similar'."""
    n = (name or "").strip().strip("'\"")
    low = n.lower()
    if not n or low.startswith("var(") or any(s in low for s in SKIP_FONTS):
        return None, None
    if low in GOOGLE_FONTS:
        return GOOGLE_FONTS[low], "same"
    if low in SIMILAR:
        return SIMILAR[low], "similar"
    return None, None


def pick(raw):
    """The extractor's report -> a theme dict (and notes on what was decided)."""
    notes = []
    raw = raw or {}
    # primary: the brand's button colour (big, solid, not a tool's colour), else its link or heading colour
    score = {}
    for b in raw.get("buttons") or []:
        c = _solid(b.get("bg"))
        if c and not neutral(c) and not is_noise(c):
            k = hexc(c)
            score[k] = score.get(k, 0) + (b.get("area") or 1000) * (1.5 if b.get("in_header") else 1)
    src = "buttons"
    if not score:
        for li in raw.get("links") or []:
            c = _solid(li.get("color"))
            if c and not neutral(c) and not is_noise(c):
                score[hexc(c)] = score.get(hexc(c), 0) + 1
        src = "links"
    if not score:
        for h in raw.get("headings") or []:
            c = _solid(h.get("color"))
            if c and not neutral(c) and not is_noise(c):
                score[hexc(c)] = score.get(hexc(c), 0) + 1
        src = "headings"
    if not score and raw.get("theme_color") and _solid(raw["theme_color"]) and not neutral(_solid(raw["theme_color"])):
        score[hexc(_solid(raw["theme_color"]))] = 1
        src = "theme colour"
    primary = parse(max(score, key=score.get)) if score else None
    if primary:
        notes.append(f"Button colour from the site's {src}")
    # deep: a dark brand colour from the header or big sections (navy, charcoal), for the form's top band
    darks = {}
    hdr = _solid((raw.get("header") or {}).get("bg"))
    if hdr and lum(hdr) < 0.09:
        darks[hexc(hdr)] = darks.get(hexc(hdr), 0) + 3_000_000
    for s in raw.get("sections") or []:
        c = _solid(s.get("bg"))
        if c and lum(c) < 0.09 and not is_noise(c):
            darks[hexc(c)] = darks.get(hexc(c), 0) + (s.get("area") or 0)
    for h in raw.get("headings") or []:
        c = _solid(h.get("color"))
        if c and lum(c) < 0.05 and not neutral(c):
            darks[hexc(c)] = darks.get(hexc(c), 0) + 200_000
    deep = parse(max(darks, key=darks.get)) if darks else None
    # ink: the darkest heading colour, else the body text, else the deep colour
    darkest = sorted((c for c in (_solid(h.get("color")) for h in raw.get("headings") or []) if c and lum(c) < 0.2), key=lum)
    ink = darkest[0] if darkest else None
    body = raw.get("body") or {}
    if not ink:
        c = _solid(body.get("color"))
        ink = c if c and lum(c) < 0.25 else (deep or parse(DEFAULT["ink"]))
    if not deep:  # no dark area on the site: its darkest text (charcoal), else a dark shade of the brand colour
        deep = ink if lum(ink) < 0.05 else (shade(primary, -0.25) if primary else parse(DEFAULT["deep"]))
    if not primary:
        seen_dark = bool(darks) or bool(darkest)
        primary = deep if seen_dark and lum(deep) < 0.3 else parse(DEFAULT["primary"])
        notes.append("No brand colour found on the buttons or links; using the site's dark colour")
    # background: the biggest light area (cream, off-white), else the body, else white
    bg = None
    for s in raw.get("sections") or []:
        c = _solid(s.get("bg"))
        if c and lum(c) > 0.82:
            bg = c
            break
    if not bg:
        c = _solid(body.get("bg")) or _solid(body.get("html_bg"))
        bg = c if c and lum(c) > 0.82 else WHITE
    surface = WHITE if hexc(bg) != "#FFFFFF" else mix(WHITE, primary, 0.035)
    # readability
    on_primary, primary_btn = readable_on(primary, 4.5)
    if hexc(primary_btn) != hexc(primary):
        notes.append(f"Button colour darkened slightly so its text is readable ({hexc(primary)} to {hexc(primary_btn)})")
    on_deep, deep = readable_on(deep, 4.5)
    ink = ensure(ink, bg, 7.0)
    link = ensure(primary_btn, bg, 4.5)
    muted = ensure(mix(ink, bg, 0.35), bg, 4.5)
    line = mix(bg, ink, 0.14)
    # fonts
    head_font = next((f for f, _ in (font_for(h.get("font")) for h in raw.get("headings") or []) if f), None)
    body_font, how = font_for(body.get("font"))
    if not body_font:
        body_font = next((f for f, _ in (font_for(b.get("font")) for b in raw.get("buttons") or []) if f), None)
    if how == "similar":
        notes.append(f"{body.get('font')} isn't a Google Font; using {body_font}, which looks close")
    body_font = body_font or head_font or DEFAULT["font_body"]
    head_font = head_font or body_font
    weights = [int(h.get("weight") or 600) for h in raw.get("headings") or [] if str(h.get("weight") or "").isdigit()]
    head_weight = max(500, min(800, round(sum(weights[:4]) / len(weights[:4]) / 100) * 100)) if weights else 600
    radii = [float(re.sub(r"[^\d.]", "", b.get("radius") or "0") or 0) for b in raw.get("buttons") or [] if _solid(b.get("bg"))]
    radius = int(min(24, sorted(radii)[len(radii) // 2])) if radii else 8
    mine = [b for b in raw.get("buttons") or [] if _solid(b.get("bg")) and hexc(_solid(b.get("bg"))) == hexc(primary)]
    upper = bool(mine) and sum(b.get("area") or 0 for b in mine if b.get("transform") == "uppercase") > sum(b.get("area") or 0 for b in mine) / 2
    return {"primary": hexc(primary_btn), "on_primary": hexc(on_primary), "deep": hexc(deep), "on_deep": hexc(on_deep), "ink": hexc(ink),
            "muted": hexc(muted), "bg": hexc(bg), "surface": hexc(surface), "line": hexc(line), "link": hexc(link),
            "font_head": head_font, "font_body": body_font, "head_weight": head_weight, "radius": radius, "btn_upper": bool(upper),
            "notes": notes}


def finish(t):
    """Recompute the derived, readable colours after the AM changed the main ones."""
    primary, deep, ink, bg = (parse(t.get(k)) or parse(DEFAULT[k]) for k in ("primary", "deep", "ink", "bg"))
    on_primary, primary = readable_on(primary, 4.5)
    on_deep, deep = readable_on(deep, 4.5)
    ink = ensure(ink, bg, 7.0)
    out = dict(t)
    out.update(primary=hexc(primary), on_primary=hexc(on_primary), deep=hexc(deep), on_deep=hexc(on_deep), ink=hexc(ink),
               muted=hexc(ensure(mix(ink, bg, 0.35), bg, 4.5)), line=hexc(mix(bg, ink, 0.14)), link=hexc(ensure(primary, bg, 4.5)),
               surface=hexc(WHITE if hexc(bg) != "#FFFFFF" else mix(WHITE, primary, 0.035)), bg=hexc(bg))
    return out


def fonts_url(t):
    fams = list(dict.fromkeys([t.get("font_head") or DEFAULT["font_head"], t.get("font_body") or DEFAULT["font_body"]]))
    q = "&".join("family=" + f.replace(" ", "+") + ":wght@400;500;600;700" for f in fams if f.lower() in GOOGLE_FONTS)
    return f"https://fonts.googleapis.com/css2?{q}&display=swap" if q else None


# ---------------------------------------------------------------- reading a site
def service_url():
    svc = os.environ.get("THEME_SERVICE_URL")
    if svc:
        return svc
    if os.environ.get("VERCEL"):
        base = os.environ.get("PUBLIC_URL") or (("https://" + os.environ["VERCEL_PROJECT_PRODUCTION_URL"])
                                               if os.environ.get("VERCEL_PROJECT_PRODUCTION_URL") else "")
        return (base.rstrip("/") + "/api/theme") if base else None
    return None


def read_site(domain, timeout=75):
    """The extractor's report for the client's homepage. Raises Unavailable or RuntimeError."""
    from aeo import netsafe
    dom = root_domain(domain)
    if not dom:
        raise RuntimeError("The client has no website on their record.")
    url = f"https://{dom}/"
    netsafe.check(url)  # a public address only
    svc = service_url()
    if not svc:
        raise Unavailable("Reading a website's look runs on live Keystone (its browser isn't on this computer).")
    secret = os.environ.get("CRON_SECRET") or os.environ.get("SECRET_KEY") or ""
    req = urllib.request.Request(svc, data=json.dumps({"url": url}).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + secret})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"The site couldn't be read ({e.code}: {e.read().decode('utf-8', 'replace')[:160]})")
    if not data.get("ok"):
        raise RuntimeError(data.get("error") or "The site couldn't be read")
    return data["report"]


# ---------------------------------------------------------------- storage
def get(cid):
    r = db.q("SELECT * FROM qn_themes WHERE client_id=?", (cid,), one=True)
    if not r:
        return None
    t = dict(r)
    t["theme_j"] = json.loads(t["theme"]) if t["theme"] else None
    return t


def theme_for(cid):
    """The theme to draw with: the stored one, else Keystone's default (HBM teal on white, Poppins)."""
    t = get(cid)
    return (t and t["theme_j"]) or finish(dict(DEFAULT))


def refresh(c, by):
    """Read the client's site now and store the picked theme (the AM's edits are replaced)."""
    raw = read_site(c.get("domain"))
    th = pick(raw)
    th["read_from"] = raw.get("url")
    db.upsert("qn_themes", {"client_id": c["id"], "theme": json.dumps(th), "raw": json.dumps(raw)[:200000], "read_at": now(), "read_by": by,
                            "edited_by": None, "edited_at": None}, ["client_id"])
    return th


def save_edit(cid, by, values):
    cur = theme_for(cid)
    t = dict(cur)
    for k in ("primary", "deep", "ink", "bg"):
        if values.get(k) and parse(values[k]):
            t[k] = hexc(parse(values[k]))
    for k in ("font_head", "font_body"):
        f = (values.get(k) or "").strip()
        if f and f.lower() in GOOGLE_FONTS:
            t[k] = GOOGLE_FONTS[f.lower()]
    if values.get("radius") not in (None, ""):
        t["radius"] = max(0, min(24, int(float(values["radius"]))))
    t["btn_upper"] = bool(values.get("btn_upper"))
    t = finish(t)
    t["notes"] = (cur.get("notes") or []) + ([] if cur.get("edited") else ["Adjusted by the team"])
    t["edited"] = True
    existing = get(cid)
    db.upsert("qn_themes", {"client_id": cid, "theme": json.dumps(t), "raw": existing["raw"] if existing else None,
                            "read_at": existing["read_at"] if existing else None, "read_by": existing["read_by"] if existing else None,
                            "edited_by": by, "edited_at": now()}, ["client_id"])
    return t
