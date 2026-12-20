/* change 101: SEO tasks page. Filters and view run in the page; refresh, the task drawer and every change talk to the
   server, which reads and writes ClickUp. Text from ClickUp is always set with textContent (never as HTML). */
(function () {
  var root = document.getElementById('seo-root');
  if (!root) return;
  var owner = root.dataset.owner === '1';
  var writable = (root.dataset.writable || '').split(',').filter(Boolean);
  var csrf = (document.getElementById('seo-csrf') || {}).value || '';
  var $ = function (s, el) { return (el || document).querySelector(s); };
  var $$ = function (s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); };
  function el(tag, attrs, kids) {
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { if (k === 'text') e.textContent = attrs[k]; else if (k === 'class') e.className = attrs[k]; else e.setAttribute(k, attrs[k]); });
    (kids || []).forEach(function (c) { if (c) e.appendChild(c); });
    return e;
  }
  function post(url, data) {
    var fd = new FormData(); fd.append('csrf', csrf);
    Object.keys(data || {}).forEach(function (k) { if (data[k] != null) fd.append(k, data[k]); });
    return fetch(url, { method: 'POST', body: fd, credentials: 'same-origin' }).then(function (r) {
      return r.json().catch(function () { return { ok: false, error: r.status === 200 ? 'You can only view here.' : 'Something went wrong (' + r.status + ').' }; });
    });
  }
  function fmt(ts) {
    if (!ts) return '—';
    var d = new Date(ts * 1000), now = new Date();
    return d.toLocaleDateString(undefined, d.getFullYear() === now.getFullYear() ? { month: 'short', day: 'numeric' } : { month: 'short', day: 'numeric', year: 'numeric' });
  }
  function isoDate(ts) { if (!ts) return ''; var d = new Date(ts * 1000); return d.toISOString().slice(0, 10); }

  // ---------------------------------------------------------------- view and filters
  var views = $('#seo-views');
  var view = 'list';
  try { view = localStorage.getItem('seo-view') || 'list'; } catch (e) {}
  function setView(v) {
    view = v; views.dataset.view = v;
    $$('[data-view]', $('.seo-bar')).forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.view === v ? 'true' : 'false'); });
    try { localStorage.setItem('seo-view', v); } catch (e) {}
  }
  $$('.seo-bar [data-view]').forEach(function (b) { b.addEventListener('click', function () { setView(b.dataset.view); }); });
  setView(view);
  function apply() {
    var q = ($('#seo-q').value || '').trim().toLowerCase(), who = $('#seo-who').value, type = $('#seo-type') ? $('#seo-type').value : '', due = $('#seo-due').value, closed = $('#seo-closed').checked;
    var now = Date.now() / 1000, week = now + 7 * 86400, shown = 0;
    $$('.seo-row, .seo-card').forEach(function (r) {
      var d = parseFloat(r.dataset.due || '0'), ok = true;
      if (!closed && r.dataset.closed === '1') ok = false;
      if (q && r.dataset.q.indexOf(q) < 0) ok = false;
      if (type && r.dataset.type !== type) ok = false;
      if (who === '-' && r.dataset.who) ok = false;
      if (who && who !== '-' && ('|' + r.dataset.who + '|').indexOf('|' + who + '|') < 0) ok = false;
      if (due === 'late' && !(d && d < now && r.dataset.closed !== '1')) ok = false;
      if (due === 'week' && !(d && d >= now && d <= week)) ok = false;
      if (due === 'none' && d) ok = false;
      r.hidden = !ok;
      if (ok && r.classList.contains('seo-row')) shown++;
    });
    $$('.seo-group, .seo-col').forEach(function (g) {
      var any = $$('.seo-row:not([hidden]), .seo-card:not([hidden])', g).length;
      if (g.classList.contains('seo-group')) g.hidden = !any;
      else g.hidden = !closed && g.dataset.closedgroup === '1';
      var n = $('.seo-n', g); if (n) n.textContent = any;
    });
    $('#seo-count').textContent = shown + ' task' + (shown === 1 ? '' : 's') + ' shown';
  }
  ['#seo-q', '#seo-type', '#seo-who', '#seo-due', '#seo-closed'].forEach(function (s) { var e = $(s); if (e) e.addEventListener(e.type === 'search' ? 'input' : 'change', apply); });
  apply();
  $$('.seo-caret').forEach(function (b) {
    b.addEventListener('click', function () { var s = b.closest('.seo-list'); s.classList.toggle('collapsed'); b.setAttribute('aria-expanded', s.classList.contains('collapsed') ? 'false' : 'true'); });
  });

  // ---------------------------------------------------------------- keeping in step with ClickUp
  var drawer = $('#seo-drawer'), scrim = $('#seo-scrim'), dbody = $('#seo-dbody');
  var sync = $('#seo-sync'), refreshBtn = $('#seo-refresh');
  function refresh(auto) {
    if (!sync || refreshBtn.disabled) return;
    sync.classList.add('busy'); sync.textContent = 'Reading ClickUp…'; refreshBtn.disabled = true;
    post(sync.dataset.url).then(function (j) {
      if (j.ok && j.busy) { sync.textContent = 'Someone else is reading ClickUp for this client: reload in a minute'; sync.classList.remove('busy'); return; }
      if (j.ok && auto && (!drawer.hidden || document.querySelector('.seo-newform') || ($('#seo-q').value || ''))) {
        // someone is working on the page: don't pull it out from under them
        sync.classList.remove('busy'); sync.textContent = 'Newer tasks from ClickUp: ';
        var a = el('button', { type: 'button', class: 'link-btn', text: 'show them' }); a.addEventListener('click', function () { location.reload(); });
        sync.appendChild(a); refreshBtn.disabled = false; return;
      }
      if (j.ok) { location.reload(); return; }
      sync.classList.remove('busy'); sync.textContent = j.error || 'Refresh failed'; refreshBtn.disabled = false;
    }).catch(function () { sync.classList.remove('busy'); sync.textContent = 'Refresh failed: check the connection'; refreshBtn.disabled = false; });
  }
  if (refreshBtn) refreshBtn.addEventListener('click', function () { refresh(false); });
  // read ClickUp again on open when the last read is over 2 minutes old, but never twice in 2 minutes for the same page
  var key = 'seo-auto-' + location.pathname, last = 0;
  try { last = +sessionStorage.getItem(key) || 0; } catch (e) {}
  if (sync && sync.dataset.stale === '1' && Date.now() - last > 120000) {
    try { sessionStorage.setItem(key, String(Date.now())); } catch (e) {}
    refresh(true);
  }

  // ---------------------------------------------------------------- new task
  $$('.seo-new').forEach(function (b) {
    b.addEventListener('click', function () {
      var body = b.closest('.seo-list').querySelector('.seo-lbody');
      if (body.querySelector('.seo-newform')) return;
      var f = document.getElementById('seo-newtask').content.firstElementChild.cloneNode(true);
      body.insertBefore(f, body.firstChild);
      f.querySelector('[name=name]').focus();
      f.querySelector('[data-cancel]').addEventListener('click', function () { f.remove(); });
      f.addEventListener('submit', function (ev) {
        ev.preventDefault();
        var btn = f.querySelector('button[type=submit]'); btn.disabled = true; btn.textContent = 'Creating…';
        post(root.dataset.createUrl.replace('LIST', b.dataset.list), { name: f.name.value, due: f.due.value }).then(function (j) {
          if (j.ok && j.busy) { sync.textContent = 'Someone else is reading ClickUp for this client: reload in a minute'; sync.classList.remove('busy'); return; }
      if (j.ok) { location.reload(); return; }
          f.querySelector('.seo-err').textContent = j.error; btn.disabled = false; btn.textContent = 'Create in ClickUp';
        });
      });
    });
  });

  // ---------------------------------------------------------------- task panel (change 104: laid out like ClickUp's task view)
  var changed = false, lastFocus = null, current = null, popover = null;
  var PRIORITY = [{ key: 'urgent', label: 'Urgent', color: '#E5484D' }, { key: 'high', label: 'High', color: '#F2A93B' },
                  { key: 'normal', label: 'Normal', color: '#4C8DF6' }, { key: 'low', label: 'Low', color: '#8D99A0' }];
  var PREFIX = /^Posted from Keystone by ([^:\n]+):\s*\n+/;
  var safeColor = function (c, d) { return /^#[0-9a-f]{3,8}$/i.test(c || '') ? c : d; };
  function inkOn(hex) {  // dark text on light colours (ClickUp has some very pale statuses and avatars), white otherwise
    var h = String(hex || '').replace('#', '');
    if (h.length === 3) h = h.replace(/./g, '$&$&');
    var n = parseInt(h.slice(0, 6), 16); if (isNaN(n)) return '#fff';
    var lin = function (v) { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    var L = 0.2126 * lin(n >> 16 & 255) + 0.7152 * lin(n >> 8 & 255) + 0.0722 * lin(n & 255);
    return L > 0.42 ? '#16302F' : '#fff';
  }
  function initials(name) { var w = String(name || '?').trim().split(/\s+/); return ((w[0] || '?')[0] + (w[1] ? w[1][0] : '')).toUpperCase(); }
  function avatar(name, color, ini, size) {
    var c = safeColor(color, '#0A686A');
    return el('span', { class: 'sd-av' + (size ? ' ' + size : ''), title: name || '', style: '--av:' + c + ';--avt:' + inkOn(c), text: ini || initials(name) });
  }
  function ago(ts) {
    if (!ts) return '';
    var s = Date.now() / 1000 - ts;
    if (s < 60) return 'just now';
    if (s < 3600) return Math.floor(s / 60) + ' min ago';
    if (s < 86400) return Math.floor(s / 3600) + ' h ago';
    if (s < 7 * 86400) return Math.floor(s / 86400) + ' d ago';
    return fmt(ts);
  }
  function icon(path) {  // small stroke icons for the property labels
    var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('aria-hidden', 'true'); svg.setAttribute('class', 'sd-ico');
    path.split('|').forEach(function (d) {
      var pa = document.createElementNS('http://www.w3.org/2000/svg', 'path'); pa.setAttribute('d', d); svg.appendChild(pa);
    });
    return svg;
  }
  var ICONS = {
    status: 'M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18|M8.5 12.5l2.3 2.3 4.7-5',
    people: 'M9 11a3.5 3.5 0 1 0 0-7a3.5 3.5 0 1 0 0 7|M2.5 20c.8-3.6 3.4-5.5 6.5-5.5s5.7 1.9 6.5 5.5|M16 4.3a3.5 3.5 0 0 1 0 6.4|M18 14.8c1.9.7 3.1 2.4 3.5 5.2',
    dates: 'M4 6.5h16v13.5H4z|M4 10.5h16|M8.5 3.5v5|M15.5 3.5v5',
    priority: 'M5.5 21V4|M5.5 4.5h11.5l-2.5 4 2.5 4H5.5',
    type: 'M4 4h7v7H4z|M13 4h7v7h-7z|M4 13h7v7H4z|M13 13h7v7h-7z',
    tags: 'M3.5 12.2V4h8.2l8.8 8.8-8.2 8.2z|M8 8.5h.01',
    link: 'M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1|M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1',
    out: 'M14 4h6v6|M20 4l-9 9|M18 14v6H4V6h6',
    up: 'M6 15l6-6 6 6', down: 'M6 9l6 6 6-6', more: 'M5 12h.01|M12 12h.01|M19 12h.01', close: 'M6 6l12 12|M18 6L6 18',
    check: 'M5 12.5l4.5 4.5L19 7.5', plus: 'M12 5v14|M5 12h14', send: 'M4 12l16-8-6 16-2.5-6.5z'
  };
  function iconBtn(name, label, onClick, cls) {
    var b = el('button', { type: 'button', class: 'sd-ib' + (cls ? ' ' + cls : ''), 'aria-label': label, title: label }, [icon(ICONS[name])]);
    if (onClick) b.addEventListener('click', onClick);
    return b;
  }

  // a small menu that opens under a control: [{label, value, color?, avatar?, checked?, hint?}], with optional search
  function menu(anchor, items, onPick, opts) {
    closeMenu();
    opts = opts || {};
    var box = el('div', { class: 'sd-menu', role: 'listbox' });
    var search = opts.search ? el('input', { type: 'search', class: 'sd-msearch', placeholder: opts.search, 'aria-label': opts.search }) : null;
    var list = el('div', { class: 'sd-mlist' });
    if (search) box.appendChild(search);
    if (opts.title) box.appendChild(el('div', { class: 'sd-mtitle', text: opts.title }));
    box.appendChild(list);
    function draw() {
      list.textContent = '';
      var q = search ? search.value.trim().toLowerCase() : '';
      var shown = items.filter(function (it) { return !q || it.label.toLowerCase().indexOf(q) >= 0; });
      shown.forEach(function (it) {
        var b = el('button', { type: 'button', class: 'sd-mitem' + (it.checked ? ' on' : ''), role: 'option', 'aria-selected': it.checked ? 'true' : 'false' });
        if (it.avatar) b.appendChild(it.avatar);
        else if (it.color) b.appendChild(el('span', { class: 'sd-dot', style: '--c:' + it.color }));
        b.appendChild(el('span', { class: 'sd-mlabel', text: it.label }));
        if (it.hint) b.appendChild(el('span', { class: 'sd-mhint', text: it.hint }));
        if (it.checked) b.appendChild(icon(ICONS.check));
        b.addEventListener('click', function () { closeMenu(); onPick(it); });
        list.appendChild(b);
      });
      if (!shown.length) list.appendChild(el('div', { class: 'sd-mempty', text: 'No matches' }));
    }
    draw();
    if (search) search.addEventListener('input', draw);
    box.addEventListener('keydown', function (e) {
      var all = $$('.sd-mitem', list), i = all.indexOf(document.activeElement);
      if (e.key === 'ArrowDown') { e.preventDefault(); (all[i + 1] || all[0] || {}).focus && (all[i + 1] || all[0]).focus(); }
      if (e.key === 'ArrowUp') { e.preventDefault(); if (i > 0) all[i - 1].focus(); else if (search) search.focus(); }
      if (e.key === 'Enter' && document.activeElement === search && all[0]) { e.preventDefault(); all[0].click(); }
    });
    drawer.appendChild(box);
    var a = anchor.getBoundingClientRect(), d = drawer.getBoundingClientRect();
    var top = a.bottom - d.top + drawer.scrollTop + 6, left = Math.min(a.left - d.left, d.width - 280);
    box.style.top = top + 'px'; box.style.left = Math.max(12, left) + 'px';
    if (a.bottom + box.offsetHeight + 12 > window.innerHeight) box.style.top = Math.max(8, a.top - d.top + drawer.scrollTop - box.offsetHeight - 6) + 'px';
    popover = { box: box, anchor: anchor };
    anchor.setAttribute('aria-expanded', 'true');
    (search || $('.sd-mitem', list) || box).focus();
  }
  function closeMenu() {
    if (!popover) return;
    popover.anchor.setAttribute('aria-expanded', 'false');
    popover.box.remove(); popover = null;
  }
  document.addEventListener('mousedown', function (e) { if (popover && !popover.box.contains(e.target) && !popover.anchor.contains(e.target)) closeMenu(); });

  // ClickUp descriptions are markdown: headings, lists, bold/italic, code and links, built as elements (never as HTML)
  function inline(parent, text) {
    var rx = /(\*\*([^*]+)\*\*|__([^_]+)__|\*([^*\s][^*]*)\*|_([^_\s][^_]*)_|`([^`]+)`|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<]+[^\s<.,;:!?)\]])|\[@?([^\]]+)\]\(#user_mention#\d+\)|\[([^\]]+)\]\([^)]*\))/g;
    var last = 0, m;
    while ((m = rx.exec(text))) {
      if (m.index > last) parent.appendChild(document.createTextNode(text.slice(last, m.index)));
      if (m[2] || m[3]) parent.appendChild(el('strong', { text: m[2] || m[3] }));
      else if (m[4] || m[5]) parent.appendChild(el('em', { text: m[4] || m[5] }));
      else if (m[6]) parent.appendChild(el('code', { text: m[6] }));
      else if (m[7]) parent.appendChild(el('a', { href: m[8], target: '_blank', rel: 'noopener noreferrer', text: m[7] }));
      else if (m[9]) parent.appendChild(el('a', { href: m[9], target: '_blank', rel: 'noopener noreferrer', text: m[9] }));
      else if (m[10]) parent.appendChild(el('span', { class: 'sd-mention', text: '@' + m[10] }));  // a ClickUp @mention
      else if (m[11]) parent.appendChild(document.createTextNode(m[11]));  // any other link kind: just its words
      last = rx.lastIndex;
    }
    if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)));
    return parent;
  }
  function markdown(src) {
    var out = el('div', { class: 'sd-md' }), lines = String(src || '').replace(/\r/g, '').split('\n'), list = null, para = [];
    function flush() { if (para.length) { out.appendChild(inline(el('p'), para.join(' '))); para = []; } }
    lines.forEach(function (ln) {
      var h = ln.match(/^(#{1,6})\s+(.*)$/), li = ln.match(/^\s*([-*+]|\d+[.)])\s+(\[( |x|X)\]\s+)?(.*)$/);
      if (h) { flush(); list = null; out.appendChild(inline(el(h[1].length <= 2 ? 'h4' : 'h5'), h[2])); return; }
      if (li) {
        flush();
        var tag = /\d/.test(li[1]) ? 'ol' : 'ul';
        if (!list || list.tagName.toLowerCase() !== tag) { list = el(tag); out.appendChild(list); }
        var item = el('li');
        if (li[2]) item.appendChild(el('span', { class: 'sd-box' + (li[3].trim() ? ' on' : ''), text: li[3].trim() ? '✓' : '' }));
        list.appendChild(inline(item, li[4]));
        return;
      }
      if (/^\s*(---|\*\*\*)\s*$/.test(ln)) { flush(); list = null; out.appendChild(el('hr')); return; }
      if (!ln.trim()) { flush(); list = null; return; }
      list = null; para.push(ln.trim());
    });
    flush();
    return out;
  }

  function close() {
    closeMenu();
    drawer.hidden = true; scrim.hidden = true; document.body.style.overflow = ''; current = null;
    if (changed) { location.reload(); return; }
    if (lastFocus) lastFocus.focus();
  }
  scrim.addEventListener('click', close);
  document.addEventListener('keydown', function (e) {
    if (drawer.hidden) return;
    if (e.key === 'Escape') { if (popover) { closeMenu(); popover = null; } else close(); return; }
    var typing = /^(INPUT|TEXTAREA|SELECT)$/.test((document.activeElement || {}).tagName || '');
    if (!typing && (e.key === 'ArrowDown' || e.key === 'j')) { e.preventDefault(); step(1); }
    if (!typing && (e.key === 'ArrowUp' || e.key === 'k')) { e.preventDefault(); step(-1); }
  });
  function visibleTasks() {  // the tasks in the order they're shown in the current view and filters
    var sel = views.dataset.view === 'board' ? '.seo-boardview .seo-card' : '.seo-listview .seo-row';
    return $$(sel).filter(function (r) { return !r.hidden && r.offsetParent !== null; });
  }
  function step(d) {
    if (!current) return;
    var all = visibleTasks(), i = all.findIndex(function (r) { return r.dataset.task === current; });
    var next = all[i + d];
    if (next) { next.scrollIntoView({ block: 'nearest' }); open(next.dataset.task, next); }
  }
  function open(taskId, from) {
    lastFocus = from; current = taskId; closeMenu();
    drawer.hidden = false; scrim.hidden = false; document.body.style.overflow = 'hidden';
    dbody.textContent = '';
    var sk = el('div', { class: 'sd-skel' });
    [60, 90, 40, 75, 55, 85].forEach(function (w) { sk.appendChild(el('div', { class: 'seo-skel', style: 'width:' + w + '%' })); });
    dbody.appendChild(sk);
    drawer.focus();
    fetch(root.dataset.taskUrl.replace('TASK', encodeURIComponent(taskId)), { credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (j) { if (current !== taskId) return; if (!j.ok) throw new Error(j.error || 'Could not load'); render(j); })
      .catch(function (e) {
        if (current !== taskId) return;
        dbody.textContent = '';
        var b = el('button', { class: 'btn btn-ghost btn-small', text: 'Close', type: 'button' }); b.addEventListener('click', close);
        dbody.appendChild(el('div', { class: 'sd-fail' }, [el('p', { class: 'seo-msg bad', text: 'Couldn\'t load the task from ClickUp: ' + e.message }), b]));
      });
  }
  $$('.seo-row, .seo-card').forEach(function (r) {
    r.addEventListener('click', function () { open(r.dataset.task, r); });
    r.addEventListener('keydown', function (e) { if (e.key === 'Enter') open(r.dataset.task, r); });
  });

  function render(j) {
    var t = j.task, canWrite = owner && writable.indexOf(String(t.list_id)) >= 0;
    var statuses = j.statuses || [];
    var cur = statuses.filter(function (s) { return (s.status || '').toLowerCase() === (t.status || '').toLowerCase(); })[0] || {};
    var scolor = safeColor(cur.color || t.status_color, '#87909E');
    closeMenu();
    dbody.textContent = '';

    var toast = el('div', { class: 'sd-toast', role: 'status', 'aria-live': 'polite' });
    var toastTimer = null;
    function say(text, ok) {
      toast.textContent = text; toast.className = 'sd-toast show ' + (ok ? 'ok' : 'bad');
      clearTimeout(toastTimer); if (ok) toastTimer = setTimeout(function () { toast.className = 'sd-toast'; }, 2200);
    }
    function change(what, value, okText) {
      say('Saving to ClickUp…', true);
      return post(root.dataset.writeUrl.replace('TASK', encodeURIComponent(t.task_id)), { what: what, value: value }).then(function (r) {
        if (!r.ok) { say(r.error || 'That didn\'t save.', false); return r; }
        changed = true;
        if (r.task) j.task = r.task;
        if (r.comments) j.comments = r.comments;
        if (typeof r.description === 'string') j.description = r.description;
        render(j);
        var nt = $('.sd-toast', dbody); if (nt) { nt.textContent = okText || 'Saved in ClickUp'; nt.className = 'sd-toast show ok'; setTimeout(function () { nt.className = 'sd-toast'; }, 2200); }
        return r;
      });
    }

    // top bar: where the task lives, moving between tasks, links, more, close
    var crumbs = el('div', { class: 'sd-crumbs' }, [el('span', { class: 'sd-dot sq', style: '--c:' + scolor }), el('span', { text: t.list_name || 'ClickUp' })]);
    if (t.parent_name) { crumbs.appendChild(el('span', { class: 'sd-sep', text: '›' })); crumbs.appendChild(el('span', { class: 'sd-crumb-parent', text: t.parent_name })); }
    var all = visibleTasks(), idx = all.findIndex(function (r) { return r.dataset.task === t.task_id; });
    var prev = iconBtn('up', 'Previous task (↑)', function () { step(-1); }), next = iconBtn('down', 'Next task (↓)', function () { step(1); });
    prev.disabled = idx <= 0; next.disabled = idx < 0 || idx >= all.length - 1;
    var acts = el('div', { class: 'sd-acts' }, [prev, next, el('span', { class: 'sd-vsep' })]);
    if (t.url) {
      acts.appendChild(iconBtn('link', 'Copy ClickUp link', function () {
        (navigator.clipboard ? navigator.clipboard.writeText(t.url) : Promise.reject()).then(function () { say('Link copied', true); }, function () { say(t.url, true); });
      }));
      var out = el('a', { class: 'sd-ib', href: t.url, target: '_blank', rel: 'noopener', 'aria-label': 'Open in ClickUp', title: 'Open in ClickUp' }, [icon(ICONS.out)]);
      acts.appendChild(out);
    }
    if (owner) {
      var more = iconBtn('more', 'More', null);
      more.setAttribute('aria-haspopup', 'listbox');
      more.addEventListener('click', function () {
        menu(more, [{ label: 'Hide here: this isn\'t SEO work', value: 'hide' }], function () {
          post(root.dataset.toggleUrl.replace('TASK', encodeURIComponent(t.task_id)), { seo: '0', ajax: '1' }).then(function (r) { if (r.ok) { changed = true; close(); } else say(r.error, false); });
        });
      });
      acts.appendChild(more);
    }
    acts.appendChild(iconBtn('close', 'Close (Esc)', close, 'sd-close'));
    dbody.appendChild(el('header', { class: 'sd-top' }, [crumbs, acts]));

    var main = el('section', { class: 'sd-main' });
    var side = el('aside', { class: 'sd-activity', 'aria-label': 'Activity' });
    dbody.appendChild(el('div', { class: 'sd-cols' }, [main, side]));

    main.appendChild(el('div', { class: 'sd-type' }, [el('span', { class: 'seo-kind k-' + (t.type || 'general'), text: t.type_label || 'SEO' }),
      el('span', { class: 'sd-updated', text: t.date_updated ? 'Updated ' + ago(t.date_updated) : '' })]));
    main.appendChild(el('h2', { id: 'seo-dt', class: 'sd-title', text: t.name }));
    if (!canWrite) main.appendChild(el('p', { class: 'sd-note', text: owner ? 'Write-back isn\'t switched on for this list, so this task is read-only here.' : 'You can view this task. Only Delivery owners can change it.' }));

    // properties, two columns like ClickUp
    var grid = el('div', { class: 'sd-props' });
    function prop(name, label, valueNode) {
      grid.appendChild(el('div', { class: 'sd-prop' }, [el('div', { class: 'sd-plabel' }, [icon(ICONS[name]), el('span', { text: label })]), el('div', { class: 'sd-pval' }, [valueNode])]));
    }
    // status: a coloured button, plus a tick that completes the task
    var sWrap = el('div', { class: 'sd-status' });
    var sBtn = el('button', { type: 'button', class: 'sd-spill', style: '--c:' + scolor + ';--ct:' + inkOn(scolor), 'aria-haspopup': 'listbox', 'aria-label': 'Status: ' + (t.status || 'none') }, [el('span', { text: (t.status || '—').toUpperCase() })]);
    if (canWrite && statuses.length) {
      sBtn.appendChild(icon('M9 6l6 6-6 6'));
      sBtn.addEventListener('click', function () {
        var groups = { open: 'Not started', custom: 'Active', done: 'Done', closed: 'Closed' };
        menu(sBtn, statuses.map(function (s) {
          return { label: (s.status || '').toUpperCase(), value: s.status, color: safeColor(s.color, '#87909E'), hint: groups[s.type] || '',
                   checked: (s.status || '').toLowerCase() === (t.status || '').toLowerCase() };
        }), function (it) { if (!it.checked) change('status', it.value, 'Status changed in ClickUp'); }, { search: 'Search statuses' });
      });
    } else sBtn.disabled = true;
    sWrap.appendChild(sBtn);
    var closedS = statuses.filter(function (s) { return s.type === 'closed'; })[0] || statuses.filter(function (s) { return s.type === 'done'; })[0];
    if (canWrite && closedS && t.status_type !== 'closed') {
      var done = el('button', { type: 'button', class: 'sd-done', title: 'Mark complete (' + closedS.status + ')', 'aria-label': 'Mark complete' }, [icon(ICONS.check)]);
      done.addEventListener('click', function () { change('status', closedS.status, 'Marked complete in ClickUp'); });
      sWrap.appendChild(done);
    }
    prop('status', 'Status', sWrap);

    // assignees: overlapping avatars; the picker adds and removes
    var who = el('div', { class: 'sd-people' });
    (t.people || []).forEach(function (p) {
      var chip = el('span', { class: 'sd-person' }, [avatar(p.name, p.color, p.initials), el('span', { class: 'sd-pname', text: p.name || '?' })]);
      if (canWrite && p.clickup_id) {
        var rm = el('button', { type: 'button', class: 'sd-rm', 'aria-label': 'Remove ' + p.name, title: 'Remove' }, [icon(ICONS.close)]);
        rm.addEventListener('click', function () { change('assignee_remove', p.clickup_id, (p.name || 'Assignee') + ' removed'); });
        chip.appendChild(rm);
      }
      who.appendChild(chip);
    });
    if (!(t.people || []).length) who.appendChild(el('span', { class: 'sd-empty', text: 'Empty' }));
    if (canWrite && (j.members || []).length) {
      var addP = el('button', { type: 'button', class: 'sd-add', 'aria-label': 'Add or remove assignees', title: 'Assignees', 'aria-haspopup': 'listbox' }, [icon(ICONS.plus)]);
      addP.addEventListener('click', function () {
        var have = (t.people || []).map(function (p) { return String(p.clickup_id); });
        var ms = j.members.slice().sort(function (a, b) {
          var ah = have.indexOf(String(a.id)) >= 0, bh = have.indexOf(String(b.id)) >= 0;
          return ah !== bh ? (ah ? -1 : 1) : a.name.localeCompare(b.name);
        });
        menu(addP, ms.map(function (m) {
          return { label: m.name, value: m.id, checked: have.indexOf(String(m.id)) >= 0, avatar: avatar(m.name, m.color, m.initials, 'sm') };
        }), function (it) { change(it.checked ? 'assignee_remove' : 'assignee_add', it.value, it.label + (it.checked ? ' removed' : ' assigned')); },
        { search: 'Search people', title: 'Assignees' });
      });
      who.appendChild(addP);
    }
    prop('people', 'Assignees', who);

    // dates: Start → Due, each opens the date picker; × clears
    var dates = el('div', { class: 'sd-dates' });
    function dateCtl(which, label) {
      var v = t[which], late = which === 'due' && v && v < Date.now() / 1000 && t.status_type !== 'closed';
      var wrap = el('span', { class: 'sd-date' + (v ? '' : ' is-empty') + (late ? ' late' : '') });
      var btn = el('button', { type: 'button', class: 'sd-dbtn', 'aria-label': label + ': ' + (v ? fmt(v) : 'none') }, [el('span', { text: v ? fmt(v) : label })]);
      wrap.appendChild(btn);
      if (canWrite) {
        var inp = el('input', { type: 'date', class: 'sd-dinput', value: isoDate(v), tabindex: '-1', 'aria-hidden': 'true' });
        inp.addEventListener('change', function () { if (inp.value) change(which, inp.value, label + ' changed in ClickUp'); });
        btn.addEventListener('click', function () { try { inp.showPicker(); } catch (e) { inp.focus(); inp.click(); } });
        wrap.appendChild(inp);
        if (v) {
          var clr = el('button', { type: 'button', class: 'sd-rm', 'aria-label': 'Clear ' + label.toLowerCase(), title: 'Clear' }, [icon(ICONS.close)]);
          clr.addEventListener('click', function () { change(which, '', label + ' cleared in ClickUp'); });
          wrap.appendChild(clr);
        }
      } else btn.disabled = true;
      return wrap;
    }
    dates.appendChild(dateCtl('start', 'Start date'));
    dates.appendChild(el('span', { class: 'sd-arrow', text: '→' }));
    dates.appendChild(dateCtl('due', 'Due date'));
    prop('dates', 'Dates', dates);

    // priority: ClickUp's four flags
    var pr = (t.priority || j.priority || '').toLowerCase(), pinfo = PRIORITY.filter(function (p) { return p.key === pr; })[0];
    var pBtn = el('button', { type: 'button', class: 'sd-prio' + (pinfo ? '' : ' is-empty'), style: '--c:' + (pinfo ? pinfo.color : '#8D99A0'), 'aria-haspopup': 'listbox' },
      pinfo ? [icon(ICONS.priority), el('span', { text: pinfo.label })] : [el('span', { text: 'Empty' })]);
    if (canWrite) {
      pBtn.addEventListener('click', function () {
        menu(pBtn, PRIORITY.map(function (p) { return { label: p.label, value: p.key, color: p.color, checked: p.key === pr }; })
          .concat(pinfo ? [{ label: 'Clear', value: '' }] : []), function (it) { if (!it.checked) change('priority', it.value, 'Priority changed in ClickUp'); });
      });
    } else pBtn.disabled = true;
    prop('priority', 'Priority', pBtn);
    prop('type', 'Type', el('span', { class: 'seo-kind k-' + (t.type || 'general'), text: t.type_label || 'General SEO' }));
    // tags: the space's own tags, in their ClickUp colours; add and remove (change 117). "seo" stays: it's how Keystone finds SEO tasks
    var tags = el('div', { class: 'sd-tags' }), tcol = j.tag_colors || {}, stags = j.space_tags || [];
    function tagColor(name) {
      var hit = stags.filter(function (x) { return x.name.toLowerCase() === String(name).toLowerCase(); })[0];
      return safeColor((tcol[name] || {}).bg || (hit || {}).bg, '#0A686A');
    }
    var haveTags = (t.tags || []).map(function (g) { return String(g).toLowerCase(); });
    (t.tags || []).forEach(function (g) {
      var chip = el('span', { class: 'sd-tag', style: '--c:' + tagColor(g) }, [el('span', { class: 'sd-tdot' }), el('span', { text: g })]);
      if (canWrite && String(g).toLowerCase() !== 'seo') {
        var rm = el('button', { type: 'button', class: 'sd-rm', 'aria-label': 'Remove tag ' + g, title: 'Remove tag' }, [icon(ICONS.close)]);
        rm.addEventListener('click', function () { change('tag_remove', g, 'Tag removed in ClickUp'); });
        chip.appendChild(rm);
      }
      tags.appendChild(chip);
    });
    if (!(t.tags || []).length) tags.appendChild(el('span', { class: 'sd-empty', text: 'Empty' }));
    if (canWrite) {
      var addT = el('button', { type: 'button', class: 'sd-add', 'aria-label': 'Add or remove tags', title: 'Tags', 'aria-haspopup': 'listbox' }, [icon(ICONS.plus)]);
      addT.addEventListener('click', function () {
        var items = stags.slice().sort(function (a, b) {
          var ah = haveTags.indexOf(a.name.toLowerCase()) >= 0, bh = haveTags.indexOf(b.name.toLowerCase()) >= 0;
          return ah !== bh ? (ah ? -1 : 1) : a.name.localeCompare(b.name);
        }).map(function (x) {
          return { label: x.name, value: x.name, color: safeColor(x.bg, '#0A686A'), checked: haveTags.indexOf(x.name.toLowerCase()) >= 0 };
        });
        menu(addT, items, function (it) {
          if (it.checked && it.value.toLowerCase() === 'seo') { say('Keystone finds SEO tasks by the seo tag, so it stays. Remove it in ClickUp if you mean to.', false); return; }
          change(it.checked ? 'tag_remove' : 'tag_add', it.value, it.checked ? 'Tag removed in ClickUp' : 'Tag added in ClickUp');
        }, { search: 'Search tags', title: stags.length ? 'Tags in this space' : 'No tags in this ClickUp space yet' });
      });
      tags.appendChild(addT);
    }
    prop('tags', 'Tags', tags);
    main.appendChild(grid);

    // description: shown as ClickUp formats it; owners can edit the markdown, saved straight to ClickUp (change 118)
    var dHead = el('div', { class: 'sd-dhead' }, [el('h3', { class: 'sd-h', text: 'Description' })]);
    var dBox = el('div', { class: 'sd-dbox' });
    function showDesc() {
      dBox.innerHTML = '';
      dBox.appendChild(j.description ? el('div', { class: 'sd-desc' }, [markdown(j.description)])
        : el('p', { class: 'sd-empty', text: canWrite ? 'No description yet. Add one with Edit.' : 'No description in ClickUp.' }));
    }
    showDesc();
    if (canWrite) {
      var editD = el('button', { type: 'button', class: 'sd-edit', 'aria-label': 'Edit description', title: 'Edit description' }, [icon(ICONS.edit || 'M4 20h4L19 9l-4-4L4 16z|M14 6l4 4'), el('span', { text: 'Edit' })]);
      editD.addEventListener('click', function () {
        editD.hidden = true;
        var area = el('textarea', { class: 'sd-dedit', rows: '8', 'aria-label': 'Description (markdown)', placeholder: 'Describe the task. Markdown works: **bold**, - lists, ## headings, links.' });
        area.value = j.description || '';
        var save = el('button', { type: 'button', class: 'btn btn-primary btn-small' }, [el('span', { text: 'Save to ClickUp' })]);
        var cancel = el('button', { type: 'button', class: 'btn btn-ghost btn-small' }, [el('span', { text: 'Cancel' })]);
        var foot = el('div', { class: 'sd-dfoot' }, [el('span', { class: 'sd-hint', text: 'Saved to ClickUp as the task\'s description · ⌘/Ctrl + Enter saves · Esc cancels' }), el('span', { class: 'sd-dacts' }, [cancel, save])]);
        dBox.innerHTML = ''; dBox.appendChild(area); dBox.appendChild(foot);
        function fit() { area.style.height = 'auto'; area.style.height = Math.min(Math.max(area.scrollHeight, 160), 520) + 'px'; }
        area.addEventListener('input', fit); fit(); area.focus();
        function stop() { editD.hidden = false; showDesc(); }
        function go() {
          if (area.value.trim() === (j.description || '').trim()) { stop(); return; }
          save.disabled = cancel.disabled = area.disabled = true;
          change('description', area.value, 'Description saved in ClickUp').then(function (r) { if (!r.ok) { save.disabled = cancel.disabled = area.disabled = false; } });
        }
        save.addEventListener('click', go);
        cancel.addEventListener('click', stop);
        area.addEventListener('keydown', function (e) {
          if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); go(); }
          else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); stop(); }
        });
      });
      dHead.appendChild(editD);
    }
    main.appendChild(dHead);
    main.appendChild(dBox);

    // activity: comments oldest first, the box at the bottom
    side.appendChild(el('div', { class: 'sd-ahead' }, [el('h3', { class: 'sd-h', text: 'Activity' }), el('span', { class: 'sd-count', text: (j.comments || []).length ? String(j.comments.length) : '' })]));
    var feed = el('ol', { class: 'sd-feed' });
    (j.comments || []).slice().reverse().forEach(function (c) {
      var text = c.text || '', via = text.match(PREFIX), name = via ? via[1] : c.who;
      if (via) text = text.slice(via[0].length);
      var head = el('div', { class: 'sd-chead' }, [el('b', { text: name })]);
      if (via) head.appendChild(el('span', { class: 'sd-via', text: 'via Keystone' }));
      head.appendChild(el('time', { text: ago(c.at), title: c.at ? new Date(c.at * 1000).toLocaleString() : '' }));
      feed.appendChild(el('li', { class: 'sd-comment' + (via ? ' is-ks' : '') }, [avatar(name, via ? '#0A686A' : c.color, via ? '' : c.initials), el('div', { class: 'sd-cbody' }, [head, el('div', { class: 'sd-ctext' }, [markdown(text)])])]));
    });
    if (!(j.comments || []).length) feed.appendChild(el('li', { class: 'sd-none', text: 'No comments yet.' }));
    side.appendChild(feed);
    if (canWrite) {
      var ta = el('textarea', { rows: '1', placeholder: 'Write a comment…', 'aria-label': 'Comment' });
      var send = el('button', { type: 'submit', class: 'btn btn-primary btn-small sd-send', disabled: 'disabled' }, [el('span', { text: 'Comment' })]);
      var form = el('form', { class: 'sd-compose' }, [ta, el('div', { class: 'sd-cfoot' }, [el('span', { class: 'sd-hint', text: 'Posts to ClickUp as you, via Keystone · ⌘/Ctrl + Enter' }), send])]);
      function grow() { ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight, 220) + 'px'; send.disabled = !ta.value.trim(); }
      ta.addEventListener('input', grow);
      ta.addEventListener('keydown', function (e) { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit')); } });
      form.addEventListener('submit', function (e) {
        e.preventDefault(); var v = ta.value.trim(); if (!v) return;
        send.disabled = true; ta.disabled = true;
        change('comment', v, 'Comment posted to ClickUp').then(function (r) { if (!r.ok) { ta.disabled = false; send.disabled = false; } });
      });
      side.appendChild(form);
    }
    dbody.appendChild(toast);
    feed.scrollTop = feed.scrollHeight;
  }
})();
