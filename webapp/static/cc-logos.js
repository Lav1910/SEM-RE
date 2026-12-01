/* Command Center logo stages (change 73).
   Every client logo is shown the same way, while keeping its own identity:
   - empty margins are trimmed, so every logo has the same visual weight;
   - the stage behind it is tinted with the logo's own brand colour (a monochrome logo gets a neutral stage);
   - a logo drawn in white (made for dark headers) gets a dark stage, unless someone chose Light on the Setup tab;
   - a logo that comes with its own solid box is shown as a rounded badge;
   - small files are never stretched past their real resolution.
   Runs in the browser on our own copy of the image (same origin), so nothing is sent anywhere. */
(function () {
  var MAX_OUT = 900;

  function lum(r, g, b) { return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255; }
  function hsl(r, g, b) {
    r /= 255; g /= 255; b /= 255;
    var mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2, h = 0, s = 0;
    if (mx !== mn) {
      var d = mx - mn;
      s = l > 0.5 ? d / (2 - mx - mn) : d / (mx + mn);
      h = mx === r ? (g - b) / d + (g < b ? 6 : 0) : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
      h /= 6;
    }
    return [h, s, l];
  }
  // relative luminance (WCAG) and contrast ratio
  function relLum(r, g, b) {
    function c(v) { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }
    return 0.2126 * c(r) + 0.7152 * c(g) + 0.0722 * c(b);
  }
  function contrast(a, b) { return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05); }
  // share of the logo's edge (where artwork meets the stage) that reads clearly, contrast 2.5:1 or more, against a
  // stage of luminance L. ink holds [r, g, b] of edge pixels; fx optionally recolours them first (a CSS filter).
  function legible(ink, L, fx, min) {
    min = min || 2.5;
    if (!ink.length) return 1;
    var ok = 0;
    for (var i = 0; i < ink.length; i++) { var c = fx ? fx(ink[i]) : ink[i]; if (contrast(relLum(c[0], c[1], c[2]), L) >= min) ok++; }
    return ok / ink.length;
  }
  // what the "deepen" filter does to a colour: brightness(.55) contrast(1.3), as in cc.css .lg-deep
  function deepen(c) { return c.map(function (v) { v = v * 0.55; v = (v - 127.5) * 1.3 + 127.5; return Math.max(0, Math.min(255, v)); }); }
  function dist(a, b) { return Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]) + Math.abs(a[2] - b[2]); }

  /* ---- change 92: dark glass look. Every logo sits on the same black-teal glass stage, so the logo itself adapts ---- */
  function glassMode() { return document.body.classList.contains('glass'); }
  var GLASS_L = 0.011;  // luminance of the black-teal stage
  var TEAL_L = 0.105;   // change 97: luminance of the HBM teal stage behind All clients logos in the light look
  // the stage a logo sits on: dark glass everywhere in the Dark look; in the light look, the All clients tiles sit on
  // HBM teal. Returns its luminance, or null for the light, brand-tinted stages (unchanged).
  function stageLum(holder) {
    if (glassMode()) return GLASS_L;
    if (document.body.classList.contains('ks') && holder.classList.contains('tile-logo') && holder.closest('.cc-tiles')) return TEAL_L;
    return null;
  }
  function hslToRgb(h, s, l) {
    if (!s) { var v = Math.round(l * 255); return [v, v, v]; }
    function f(p, q, t) { if (t < 0) t += 1; if (t > 1) t -= 1; return t < 1 / 6 ? p + (q - p) * 6 * t : t < 1 / 2 ? q : t < 2 / 3 ? p + (q - p) * (2 / 3 - t) * 6 : p; }
    var q = l < 0.5 ? l * (1 + s) : l + s - l * s, p = 2 * l - q;
    return [Math.round(f(p, q, h + 1 / 3) * 255), Math.round(f(p, q, h) * 255), Math.round(f(p, q, h - 1 / 3) * 255)];
  }
  // a logo printed on a white rectangle: the white becomes transparent (soft edge), so the logo sits on the glass
  function knockWhite(a, bg) {
    for (var i = 0; i < a.length; i += 4) {
      var d = Math.abs(a[i] - bg[0]) + Math.abs(a[i + 1] - bg[1]) + Math.abs(a[i + 2] - bg[2]);
      if (d < 36) a[i + 3] = 0; else if (d < 96) a[i + 3] = Math.round(a[i + 3] * (d - 36) / 60);
    }
  }
  // repaint a logo so it reads on the dark stage, keeping each colour's hue:
  //   'lift' raises only the parts too dark to see (navy text -> light navy, black -> light grey/white, brown -> tan);
  //   'flip' swaps light and dark (a dark badge with light lettering becomes a light badge with dark lettering).
  function repaint(a, mode, wantGrey, wantColour, stageHue) {
    wantGrey = wantGrey || 0.62; wantColour = wantColour || 0.38;
    var cache = {};
    for (var i = 0; i < a.length; i += 4) {
      if (a[i + 3] < 8) continue;
      var key = ((a[i] >> 2) << 12) | ((a[i + 1] >> 2) << 6) | (a[i + 2] >> 2), c = cache[key];
      if (!c) {
        var t = hsl(a[i], a[i + 1], a[i + 2]);
        if (mode === 'flip') t[2] = 1 - t[2];
        c = hslToRgb(t[0], t[1], t[2]);
        var want = t[1] < 0.22 ? wantGrey : wantColour;
        // a colour close to the stage's own hue (a teal logo on the teal stage) needs to go almost white to stand out
        if (stageHue != null && t[1] >= 0.22 && Math.min(Math.abs(t[0] * 360 - stageHue), 360 - Math.abs(t[0] * 360 - stageHue)) < 30) want = Math.max(want, 0.72);  // greys and black become light grey/white; colours a clearly bright version
        if (relLum(c[0], c[1], c[2]) < want) {
          if (t[1] >= 0.22) t[1] = Math.min(1, t[1] * 1.1);
          for (var n = 0; relLum(c[0], c[1], c[2]) < want && n < 40; n++) { t[2] = Math.min(1, t[2] + 0.025); c = hslToRgb(t[0], t[1], t[2]); }
        }
        cache[key] = c;
      }
      a[i] = c[0]; a[i + 1] = c[1]; a[i + 2] = c[2];
    }
  }

  function analyse(img, onDark) {
    var nw = img.naturalWidth || 300, nh = img.naturalHeight || 150;
    var k = Math.min(1, 480 / Math.max(nw, nh));
    var w = Math.max(1, Math.round(nw * k)), h = Math.max(1, Math.round(nh * k));
    var cv = document.createElement('canvas'); cv.width = w; cv.height = h;
    var cx = cv.getContext('2d', { willReadFrequently: true });
    cx.drawImage(img, 0, 0, w, h);
    var px = cx.getImageData(0, 0, w, h).data;
    function at(x, y) { var i = (y * w + x) * 4; return [px[i], px[i + 1], px[i + 2], px[i + 3]]; }

    // what's behind the logo: transparent, white, or its own solid box
    var pts = [[0, 0], [w - 1, 0], [0, h - 1], [w - 1, h - 1], [w >> 1, 0], [w >> 1, h - 1], [0, h >> 1], [w - 1, h >> 1]].map(function (p) { return at(p[0], p[1]); });
    var clear = pts.filter(function (p) { return p[3] < 24; }).length >= 5;
    var bg = [0, 0, 0];
    if (!clear) { pts.forEach(function (p) { bg[0] += p[0] / 8; bg[1] += p[1] / 8; bg[2] += p[2] / 8; }); }
    var whiteBg = !clear && lum(bg[0], bg[1], bg[2]) > 0.93;
    var badge = !clear && !whiteBg && pts.every(function (p) { return dist(p, bg) < 60; });
    var knock = false;
    // dark glass: a logo printed on a white or a dark rectangle loses the rectangle, so it sits on the glass stage
    if (onDark && !clear && (whiteBg || (badge && lum(bg[0], bg[1], bg[2]) < 0.25))) { knockWhite(px, bg); clear = true; whiteBg = false; badge = false; knock = true; }

    var x0 = w, y0 = h, x1 = -1, y1 = -1, exposed = 0, n = 0, buckets = {};
    function alphaAt(xx, yy) { return (xx < 0 || yy < 0 || xx >= w || yy >= h) ? 0 : px[(yy * w + xx) * 4 + 3]; }
    for (var y = 0; y < h; y++) {
      for (var x = 0; x < w; x++) {
        var i = (y * w + x) * 4, a = px[i + 3];
        var on = (clear || badge) ? a > 24 : a > 24 && dist([px[i], px[i + 1], px[i + 2]], bg) > 42;
        if (!on) continue;
        if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
        if ((x + y) % 2) continue;  // sample half the pixels for colour
        var r = px[i], g = px[i + 1], b = px[i + 2];
        if (badge && dist([r, g, b], bg) < 42) continue;  // the box itself isn't the brand colour
        n += a / 255;
        // white that touches the empty background (white lettering) vanishes on a light stage;
        // white enclosed by colour (a white house inside a red roof) reads fine on any stage
        if (clear && lum(r, g, b) > 0.78 && (alphaAt(x - 2, y) < 24 || alphaAt(x + 2, y) < 24 || alphaAt(x, y - 2) < 24 || alphaAt(x, y + 2) < 24)) exposed += a / 255;
        var c = hsl(r, g, b);
        if (c[1] > 0.28 && c[2] > 0.16 && c[2] < 0.84) {
          var key = Math.round(c[0] * 18) % 18, bk = buckets[key] || (buckets[key] = { w: 0, r: 0, g: 0, b: 0 });
          var wt = c[1] * (a / 255); bk.w += wt; bk.r += r * wt; bk.g += g * wt; bk.b += b * wt;
        }
      }
    }
    if (x1 < 0) return null;
    // change 91: how strongly the artwork stands out, sampled for the light stage and for a dark one
    // only edge pixels count (artwork next to transparency): text inside a badge or a filled shape sits on the logo's
    // own colours, not on our stage, so it doesn't affect whether the logo stands out
    var ink = [], solid = 0, lightInside = 0, darkInside = 0;
    if (clear) {
      for (var yy = y0; yy <= y1; yy++) {
        for (var xx = x0; xx <= x1; xx++) {
          var j = (yy * w + xx) * 4;
          if (px[j + 3] < 160) continue;
          solid++;
          if (alphaAt(xx - 2, yy) < 24 || alphaAt(xx + 2, yy) < 24 || alphaAt(xx, yy - 2) < 24 || alphaAt(xx, yy + 2) < 24) ink.push([px[j], px[j + 1], px[j + 2]]);
          else { var li = relLum(px[j], px[j + 1], px[j + 2]); if (li > 0.45) lightInside++; else if (li < 0.06) darkInside++; }
        }
      }
    }
    var top = null;
    Object.keys(buckets).forEach(function (k2) { if (!top || buckets[k2].w > top.w) top = buckets[k2]; });
    var brand = top && top.w > 3 ? [Math.round(top.r / top.w), Math.round(top.g / top.w), Math.round(top.b / top.w)] : null;
    if (badge && !brand) brand = bg.map(Math.round);
    return { k: k, box: badge ? [0, 0, w - 1, h - 1] : [x0, y0, x1, y1], light: clear && n > 0 && exposed / n > 0.08, badge: badge, brand: brand, ink: ink, clear: clear, knock: knock, bg: bg, lightInside: solid ? lightInside / solid : 0, darkInside: solid ? darkInside / solid : 0, fill: solid / Math.max(1, (x1 - x0 + 1) * (y1 - y0 + 1)) };
  }

  function stage(img) {
    if (img.dataset.staged) return;
    img.dataset.staged = '1';
    var holder = img.closest('.tile-logo, .hero-logo');
    if (!holder) return;
    var info;
    var stageL = stageLum(holder);
    try { info = analyse(img, stageL !== null); } catch (e) { info = null; }  // an image we can't read is simply shown as it is
    if (!info) { holder.classList.add('lg-ready'); return; }
    var nw = img.naturalWidth || 300, nh = img.naturalHeight || 150;
    var isSvg = img.dataset.type === 'svg';  // vector: already sharp, and without a fixed size it can't be cropped reliably
    var sx = info.box[0] / info.k, sy = info.box[1] / info.k, sw = (info.box[2] - info.box[0] + 1) / info.k, sh = (info.box[3] - info.box[1] + 1) / info.k;
    sw = Math.min(sw, nw - sx); sh = Math.min(sh, nh - sy);
    var G = stageL !== null, plan = null;
    var boxed = info.fill > 0.55 && info.darkInside > 0.4 && info.lightInside > 0.02;  // the whole logo is a dark box/badge with light lettering: reads as it is
    // change 98: on a dark or teal stage, a logo that is a plain dark rectangle (not a shaped badge) loses the rectangle,
    // so the artwork sits on the stage like every other logo
    var boxColour = null;
    if (stageL !== null && boxed && info.fill > 0.9 && info.ink.length) {
      var acc = [0, 0, 0];
      info.ink.forEach(function (c) { acc[0] += c[0]; acc[1] += c[1]; acc[2] += c[2]; });
      boxColour = acc.map(function (v) { return v / info.ink.length; });
      if (lum(boxColour[0], boxColour[1], boxColour[2]) > 0.25) boxColour = null;  // only dark boxes
    }
    if (G && info.clear && !info.badge && !boxed && info.ink.length && legible(info.ink, stageL, null, stageL === TEAL_L ? 4 : 2.5) < 0.95) plan = 'lift';
    var o = Math.min(1, MAX_OUT / Math.max(sw, sh)), out = document.createElement('canvas');
    out.width = Math.max(1, Math.round(sw * o)); out.height = Math.max(1, Math.round(sh * o));
    if (!isSvg) {
      try {
        var octx = out.getContext('2d', { willReadFrequently: true });
        octx.drawImage(img, sx, sy, sw, sh, 0, 0, out.width, out.height);
        if (info.knock || plan || boxColour) {
          var id = octx.getImageData(0, 0, out.width, out.height);
          if (info.knock) knockWhite(id.data, info.bg);
          if (boxColour) knockWhite(id.data, boxColour);
          if (plan) { if (stageL === TEAL_L) repaint(id.data, plan, 0.8, 0.5, 181); else repaint(id.data, plan); }
          octx.putImageData(id, 0, 0);
        }
        img.src = out.toDataURL('image/png');
      } catch (e) { /* keep the original */ }
      // never stretch a small file past its real size (it would blur): at most 1.25 screen pixels per image pixel
      img.style.maxWidth = 'min(var(--lg-w, 76%), ' + Math.round(sw * 1.25 / Math.max(1, (window.devicePixelRatio || 1) / 1.6)) + 'px)';
    }
    var ratio = sw / sh;
    holder.style.setProperty('--lg-w', ratio > 3 ? '80%' : ratio > 1.6 ? '72%' : '58%');
    if (info.brand) {
      holder.style.setProperty('--brand', 'rgb(' + info.brand.join(',') + ')');
      if (holder.classList.contains('hero-logo') && !holder.classList.contains('setup-logo')) {
        document.documentElement.style.setProperty('--client-brand', 'rgb(' + info.brand.join(',') + ')');  // the blog covers use it
      }
      if (lum(info.brand[0], info.brand[1], info.brand[2]) < 0.3) holder.style.setProperty('--dark-mix', '14%');  // keep a dark brand mark visible
    }
    if (isSvg && !info.badge) {  // vector files often carry wide margins: zoom to the artwork instead of cropping
      var bw = (info.box[2] - info.box[0] + 1) / (nw * info.k), bh = (info.box[3] - info.box[1] + 1) / (nh * info.k);
      var z = Math.min(2.4, 0.9 / Math.max(bw, bh, 0.05));
      if (z > 1.08) {
        var cxp = ((info.box[0] + info.box[2]) / 2) / (nw * info.k), cyp = ((info.box[1] + info.box[3]) / 2) / (nh * info.k);
        img.style.transform = 'scale(' + z.toFixed(2) + ') translate(' + ((0.5 - cxp) * 100).toFixed(1) + '%,' + ((0.5 - cyp) * 100).toFixed(1) + '%)';
      }
    }
    if (G) {  // dark glass: one stage for every logo; a vector logo we can't repaint is shown white if it doesn't read
      if (isSvg && plan) holder.classList.add('lg-white');
      if (info.badge) holder.classList.add('lg-badge');
      if (plan) holder.dataset.repaint = plan;
      holder.classList.add('lg-ready');
      return;
    }
    var forced = holder.dataset.bg;  // Light / Dark chosen by a person on the Setup tab wins
    var dark = forced === 'dark' || (forced !== 'light' && info.light);
    // change 91: make faint logos visible, keeping as much of the original artwork as possible. A person's Light/Dark
    // choice and badges (logos in their own box) are left alone.
    //  1. a logo that reads well where it is stays as it is;
    //  2. on a light stage, a pale logo (light grey, pale teal) is deepened: same shapes and colours, darker;
    //  3. on a dark stage, a dark logo moves to the light stage if it reads well there;
    //  4. otherwise it's shown as a white version on the deep brand-coloured stage.
    if ((!forced || forced === 'auto') && info.clear && !info.badge && info.ink.length) {
      var b = info.brand || [10, 104, 106], mix = lum(b[0], b[1], b[2]) < 0.3 ? 0.14 : 0.38;
      var darkL = relLum(b[0] * mix + 18 * (1 - mix), b[1] * mix + 53 * (1 - mix), b[2] * mix + 54 * (1 - mix)), lightL = 0.9, GOOD = 0.8;
      if (legible(info.ink, dark ? darkL : lightL) < GOOD) {
        if (!dark && legible(info.ink, lightL, deepen) >= GOOD) holder.classList.add('lg-deep');
        else if (dark && legible(info.ink, lightL) >= GOOD) dark = false;
        else if (!dark && legible(info.ink, darkL) >= GOOD) dark = true;
        else { dark = true; holder.classList.add('lg-white'); }
      }
    }
    if (dark) holder.classList.add('lg-dark');
    if (info.badge) holder.classList.add('lg-badge');
    holder.classList.add('lg-ready');
  }

  // clients with no logo: a monogram in a colour of their own, the same every time
  var PALETTE = ['#0A686A', '#2E6FB5', '#7A4FC4', '#B5562E', '#2F8A5B', '#A6487E', '#6B7A1E', '#C2862B'];
  function monogram(el) {
    var name = el.getAttribute('data-name') || el.textContent, h = 0;
    for (var i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
    var holder = el.closest('.tile-logo, .hero-logo');
    if (holder) { holder.style.setProperty('--brand', PALETTE[h % PALETTE.length]); holder.classList.add('lg-ready', 'lg-mono'); }
  }

  // messages after an action: a close button; "done" messages fade away on their own, problems stay until closed
  function flashes() {
    document.querySelectorAll('.flash').forEach(function (f) {
      if (f.querySelector('.fl-x')) return;
      var x = document.createElement('button'); x.type = 'button'; x.className = 'fl-x'; x.setAttribute('aria-label', 'Dismiss'); x.textContent = '×';
      function go() { f.classList.add('leaving'); setTimeout(function () { f.remove(); }, 320); }
      x.addEventListener('click', go); f.appendChild(x);
      f.setAttribute('role', f.classList.contains('bad') ? 'alert' : 'status');
      if (f.classList.contains('good')) setTimeout(go, 7000);
    });
  }

  // view-only (change 78): fields read-only, change buttons gone; "Sync now" stays. The server refuses changes anyway.
  function viewOnly() {
    if (!document.querySelector('.cc[data-edit="0"]')) return;
    document.querySelectorAll('.cc form').forEach(function (f) {
      if (f.classList.contains('cc-allow') || (f.getAttribute('method') || '').toLowerCase() !== 'post') return;
      f.classList.add('ro');
      f.querySelectorAll('input, select, textarea').forEach(function (el) { if (el.type !== 'hidden') el.disabled = true; });
      f.querySelectorAll('button, input[type=submit]').forEach(function (b) { b.remove(); });
    });
    document.querySelectorAll('.cc-owner-only, details.dl-actions').forEach(function (e) { e.remove(); });
  }

  function run() {
    viewOnly();
    flashes();
    // blog cards: an image that won't load leaves the drawn cover showing
    document.querySelectorAll('.pc-visual img').forEach(function (im) {
      if (im.complete && !im.naturalWidth) im.remove(); else im.addEventListener('error', function () { im.remove(); }, { once: true });
    });
    document.querySelectorAll('.tile-logo img, .hero-logo img').forEach(function (img) {
      if (img.complete && img.naturalWidth) stage(img); else img.addEventListener('load', function () { stage(img); }, { once: true });
    });
    document.querySelectorAll('.tile-logo .tile-initials, .hero-logo .tile-initials').forEach(monogram);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run); else run();
})();
