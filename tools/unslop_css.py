#!/usr/bin/env python3
"""Generate webapp/static/app-unslop.css from app.css (change 95).

unslop (by Damir Sokolovsky, @heydamir, CC BY 4.0) passes 1, 5 and 7 for the internal app: spacing on a 4px grid,
one type scale (12-32px), weights 400/500, radii 4/8/12/16, sentence case instead of uppercase tracked labels.

app.css is shared with the client-facing pages (shared links, reports), which must not change. So this tool never
edits app.css: it writes only the rules whose values change, with every selector scoped to `body.app` (the class
internal pages carry, client pages never do). Run it again after editing app.css:

    python3 tools/unslop_css.py
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "webapp", "static", "app.css")
OUT = os.path.join(ROOT, "webapp", "static", "app-unslop.css")

# brand lockups keep their own lettering (the AEO SNAPSHOT and Keystone wordmarks, logos)
BRAND = re.compile(r"wm|wordmark|ks-|logo|brand|mono-crop")
SCALE = [(12.5, 12), (13.5, 13), (15, 14), (16, 16), (19, 18), (25, 22), (30, 28), (999, 32)]
RADIUS = {3: 4, 5: 4, 6: 8, 7: 8, 9: 8, 10: 8, 11: 12, 13: 12, 14: 12, 15: 16, 18: 16, 20: 16, 22: 16, 24: 16, 28: 16}


def size_to(n):
    for top, to in SCALE:
        if n <= top:
            return to
    return n


def grid(n):
    return n if n <= 2 else (int(4 * round(n / 4.0 + 1e-9)) or 4)


def fix_decl(prop, val, brand):
    prop_l = prop.strip().lower()
    v = val
    if re.fullmatch(r"(padding|margin|gap|row-gap|column-gap)(-(top|bottom|left|right|block|inline)(-(start|end))?)?", prop_l):
        v = re.sub(r"(?<![\d.-])(\d+)px", lambda m: f"{grid(int(m.group(1)))}px", v)
    elif prop_l == "font-size" and not brand:
        v = re.sub(r"([0-9.]+)px", lambda m: f"{size_to(float(m.group(1)))}px", v)
    elif prop_l == "font" and not brand:
        v = re.sub(r"^(\s*)(600|700|800|900)\b", r"\g<1>500", v)
        v = re.sub(r"(?<![\d.])([0-9.]+)px", lambda m: f"{size_to(float(m.group(1)))}px", v, count=1)
    elif prop_l == "font-weight" and not brand:
        v = re.sub(r"\b(600|700|800|900)\b", "500", v)
    elif prop_l == "border-radius":
        def r(m):
            n = int(m.group(1))
            return "8px" if n >= 99 else f"{RADIUS.get(n, n)}px"
        v = re.sub(r"(\d+)px", r, v)
    elif prop_l == "text-transform" and not brand and "uppercase" in v:
        v = "none"
    elif prop_l == "letter-spacing" and not brand and re.search(r"(^|\s)-?\.\d+em", v):
        v = "0"
    return v


def split_decls(body):
    out, depth, cur = [], 0, ""
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == ";" and depth == 0:
            out.append(cur); cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur)
    return [d for d in out if ":" in d]


def scope(selectors):
    parts = []
    for sel in re.split(r",(?![^()]*\))", selectors):
        sel = sel.strip()
        if not sel:
            continue
        if sel.startswith(":root") or sel.startswith("@"):
            return None
        m = re.match(r"^(html[^\s]*\s+)?(body([.#:\[][^\s]*)?)?(.*)$", sel)
        html, body, rest = (m.group(1) or ""), (m.group(2) or ""), (m.group(4) or "")
        if body:
            parts.append(f"{html}body.app{body[4:]}{rest}")
        else:
            parts.append(f"{html}body.app {rest.strip()}")
    return ", ".join(parts)


def walk(css):
    """Yield (prelude, body, is_block) for top-level items; @media blocks are walked recursively by the caller."""
    i, n = 0, len(css)
    while i < n:
        j = css.find("{", i)
        if j < 0:
            break
        prelude = css[i:j].strip()
        depth, k = 1, j + 1
        while k < n and depth:
            if css[k] == "{":
                depth += 1
            elif css[k] == "}":
                depth -= 1
            k += 1
        yield prelude, css[j + 1:k - 1]
        i = k


def process(css):
    out = []
    for prelude, body in walk(css):
        prelude = re.sub(r"/\*.*?\*/", "", prelude, flags=re.S).strip()
        if not prelude:
            continue
        if prelude.startswith("@media") or prelude.startswith("@supports"):
            inner = process(body)
            if inner:
                out.append(prelude + " {\n" + "\n".join("  " + x for x in inner) + "\n}")
            continue
        if prelude.startswith("@"):
            continue  # keyframes, font-face
        brand = bool(BRAND.search(prelude))
        changed = []
        for d in split_decls(body):
            prop, val = d.split(":", 1)
            if prop.strip().startswith("--"):
                continue
            new = fix_decl(prop, val, brand)
            if new.strip() != val.strip():
                changed.append(f"{prop.strip()}:{new.strip()}")
        if changed:
            sel = scope(prelude)
            if sel:
                out.append(f"{sel} {{ {'; '.join(changed)}; }}")
    return out


def main():
    css = re.sub(r"/\*.*?\*/", "", open(SRC).read(), flags=re.S)
    rules = process(css)
    head = ("/* GENERATED by tools/unslop_css.py from app.css: do not edit by hand (change 95).\n"
            "   unslop passes 1, 5 and 7 for internal pages only (body.app): 4px spacing grid, one type scale, weights 400/500,\n"
            "   radii 4/8/12/16, sentence case. Client-facing pages never carry body.app and keep app.css as it is.\n"
            "   Method: unslop by Damir Sokolovsky (@heydamir), CC BY 4.0. */\n")
    open(OUT, "w").write(head + "\n".join(rules) + "\n")
    print(f"{len(rules)} rules written to {os.path.relpath(OUT, ROOT)}")


if __name__ == "__main__":
    main()
