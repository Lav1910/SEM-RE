// change 106: runs inside a client's homepage (in api/theme.js) and reports how the page is actually drawn: the colours
// of its buttons, header, headings, links and large backgrounds, its fonts, and its logo. Python (webapp/cc/theme.py)
// turns this into a form theme. Read-only: it changes nothing on the page and returns plain data.
module.exports = function extractTheme() {
  const vis = (el) => {
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 4 && r.height > 4 && s.visibility !== "hidden" && s.display !== "none" && Number(s.opacity) > 0.1;
  };
  const first = (f) => String(f || "").split(",")[0].trim().replace(/^["']|["']$/g, "");
  const out = { url: location.href, title: document.title.slice(0, 120), buttons: [], headings: [], links: [], sections: [], fonts_loaded: [] };
  const meta = document.querySelector('meta[name="theme-color"]');
  out.theme_color = meta ? meta.content : null;
  const b = getComputedStyle(document.body), h = getComputedStyle(document.documentElement);
  out.body = { bg: b.backgroundColor, html_bg: h.backgroundColor, color: b.color, font: first(b.fontFamily), size: b.fontSize };

  const header = [...document.querySelectorAll('header, [role="banner"], .site-header, #header, .elementor-location-header, #masthead')].find(vis);
  if (header) {
    const s = getComputedStyle(header);
    let bg = s.backgroundColor;
    if (/rgba\(.*,\s*0\)$|transparent/.test(bg)) {  // the colour is often on an inner bar
      const inner = [...header.querySelectorAll("div, nav, section")].slice(0, 40).find((e) => vis(e) && !/rgba\(.*,\s*0\)$|transparent/.test(getComputedStyle(e).backgroundColor));
      if (inner) bg = getComputedStyle(inner).backgroundColor;
    }
    out.header = { bg, color: s.color, height: Math.round(header.getBoundingClientRect().height) };
  }

  // third-party things drawn on the page (cookie banners, chat bubbles, review badges, accessibility tools): not the brand
  const NOISE = '[class*="cookie"], [id*="cookie"], [class*="consent"], [id*="chat"], [class*="chat-"], [class*="livechat"], [class*="intercom"], ' +
                '[class*="trustindex"], [class*="ti-widget"], [class*="review-widget"], [class*="elfsight"], [class*="grecaptcha"], [class*="userway"], [id*="userway"], [class*="accessib"]';
  const btnSel = 'a[class*="btn"], a[class*="button"], a[class*="cta"], button, .wp-block-button__link, .elementor-button, input[type="submit"], a[role="button"]';
  for (const el of document.querySelectorAll(btnSel)) {
    if (out.buttons.length >= 40) break;
    if (!vis(el) || el.closest(NOISE)) continue;
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    out.buttons.push({ bg: s.backgroundColor, color: s.color, border: s.borderTopColor, border_w: s.borderTopWidth, text: (el.innerText || el.value || "").trim().slice(0, 40),
                       top: Math.round(r.top + scrollY), area: Math.round(r.width * r.height), font: first(s.fontFamily), radius: s.borderTopLeftRadius,
                       transform: s.textTransform, weight: s.fontWeight, in_header: !!(header && header.contains(el)) });
  }
  for (const el of document.querySelectorAll("h1, h2, h3")) {
    if (out.headings.length >= 14) break;
    if (!vis(el)) continue;
    const s = getComputedStyle(el);
    out.headings.push({ tag: el.tagName, color: s.color, font: first(s.fontFamily), weight: s.fontWeight, transform: s.textTransform, size: s.fontSize });
  }
  for (const el of document.querySelectorAll("main a, article a, .entry-content a, p a, footer a")) {
    if (out.links.length >= 25) break;
    if (!vis(el) || el.matches(btnSel)) continue;
    out.links.push({ color: getComputedStyle(el).color, in_footer: !!el.closest("footer") });
  }
  const areas = {};
  let n = 0;
  for (const el of document.querySelectorAll("section, footer, header, main > div, .elementor-section, .wp-block-cover, .wp-block-group")) {
    if (++n > 400) break;
    const s = getComputedStyle(el), c = s.backgroundColor;
    if (!c || /rgba\(.*,\s*0\)$|transparent/.test(c) || !vis(el)) continue;
    const r = el.getBoundingClientRect(), a = r.width * Math.min(r.height, 1600);
    if (a < 20000) continue;
    areas[c] = (areas[c] || 0) + a;
  }
  out.sections = Object.entries(areas).sort((x, y) => y[1] - x[1]).slice(0, 10).map(([c, a]) => ({ bg: c, area: Math.round(a) }));
  const logo = [...document.querySelectorAll('header img, .custom-logo, [class*="logo"] img, img[alt*="logo" i], header svg')].find(vis);
  if (logo) out.logo = { src: logo.currentSrc || logo.src || null, tag: logo.tagName };
  out.fonts_loaded = [...document.querySelectorAll('link[href*="fonts.googleapis.com"]')].map((l) => l.href).slice(0, 6);
  return out;
};
