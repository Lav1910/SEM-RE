// change 106: Vercel Node function that opens a client's homepage in a serverless Chromium and reports how it is drawn
// (see _theme-extract.js; the underscore keeps Vercel from making it a function of its own). Called only by the Python app (Authorization: Bearer <CRON_SECRET or SECRET_KEY>).
// Safety: the page may load only its own site (the domain and its subdomains), stylesheets/fonts/images from anywhere,
// and Google Fonts. Third-party scripts, trackers, chat widgets, XHR to other sites and off-site navigations are blocked.
// Python checks the address resolves to a public IP before calling. Nothing is clicked, typed or submitted.
const crypto = require("crypto");
// Chromium's system libraries (libnss3 and others) are unpacked only when it knows it's on Lambda's Node 22 image; Vercel
// doesn't always say so, and then the browser fails to start ("Failed to launch the browser process!"). Set before loading.
process.env.AWS_LAMBDA_JS_RUNTIME = process.env.AWS_LAMBDA_JS_RUNTIME || "nodejs22.x";
const chromium = require("@sparticuz/chromium");
const puppeteer = require("puppeteer-core");
const extractTheme = require("./_theme-extract");

function siteOf(host) {
  return String(host || "").toLowerCase().replace(/^www\./, "");
}

module.exports = async (req, res) => {
  const secret = process.env.CRON_SECRET || process.env.SECRET_KEY || "";
  const want = Buffer.from(`Bearer ${secret}`), got = Buffer.from(String(req.headers.authorization || ""));
  if (!secret || want.length !== got.length || !crypto.timingSafeEqual(want, got)) { res.statusCode = 404; return res.end(); }
  if (req.method !== "POST") { res.statusCode = 405; return res.end(); }
  const send = (code, obj) => { res.statusCode = code; res.setHeader("Content-Type", "application/json"); res.end(JSON.stringify(obj)); };
  let body = "";
  for await (const c of req) { body += c; if (body.length > 4096) return send(413, { ok: false, error: "too large" }); }
  let target;
  try { target = new URL(JSON.parse(body).url); } catch (e) { return send(400, { ok: false, error: "bad url" }); }
  if (target.protocol !== "https:" || target.port || !/^[a-z0-9.-]+\.[a-z]{2,}$/i.test(target.hostname)) return send(400, { ok: false, error: "bad url" });
  const site = siteOf(target.hostname);
  const own = (h) => { h = siteOf(h); return h === site || h.endsWith("." + site); };

  let browser;
  try {
    browser = await puppeteer.launch({ args: chromium.args, executablePath: await chromium.executablePath(), headless: true });
    const page = await browser.newPage();
    await page.setViewport({ width: 1366, height: 900 });
    await page.setUserAgent("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 HBM-Keystone-theme");
    await page.setRequestInterception(true);
    const route = (r) => {
      if (r.isInterceptResolutionHandled && r.isInterceptResolutionHandled()) return;
      let u;
      try { u = new URL(r.url()); } catch (e) { return r.abort(); }
      if (u.protocol === "data:" || u.protocol === "blob:") return r.continue();
      if (u.protocol !== "https:" && !(u.protocol === "http:" && own(u.hostname))) return r.abort();
      const type = r.resourceType();
      if (r.isNavigationRequest() && r.frame() === page.mainFrame()) return own(u.hostname) ? r.continue() : r.abort();
      if (own(u.hostname)) return ["media", "websocket", "eventsource", "manifest"].includes(type) ? r.abort() : r.continue();
      if (u.hostname === "fonts.googleapis.com" || u.hostname === "fonts.gstatic.com") return r.continue();
      if (["stylesheet", "font", "image"].includes(type)) return r.continue();
      return r.abort();  // third-party scripts, trackers, frames, XHR
    };
    page.on("request", (r) => { try { route(r); } catch (e) { r.abort().catch(() => {}); } });
    // the page's own content first, then a few seconds for styles and fonts (waiting for a fully quiet network can hang)
    await page.goto(target.href, { waitUntil: "domcontentloaded", timeout: 25000 });
    await page.waitForNetworkIdle({ idleTime: 700, timeout: 9000 }).catch(() => {});
    await new Promise((r) => setTimeout(r, 800));
    if (!own(new URL(page.url()).hostname)) return send(422, { ok: false, error: "the site sent the browser to another website" });
    const report = await page.evaluate(extractTheme);
    send(200, { ok: true, report });
  } catch (e) {
    const full = String((e && e.message) || e);
    console.error("theme read failed for", target.hostname, full.slice(0, 1500));  // Chromium's reason is on the later lines
    const why = full.replace(/\s+/g, " ").slice(0, 300);
    send(502, { ok: false, error: why });
  } finally {
    if (browser) await browser.close();
  }
};
