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

  // ---------------------------------------------------------------- task drawer
  var changed = false, lastFocus = null;
  function close() {
    drawer.hidden = true; scrim.hidden = true; document.body.style.overflow = '';
    if (changed) { location.reload(); return; }
    if (lastFocus) lastFocus.focus();
  }
  scrim.addEventListener('click', close);
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !drawer.hidden) close(); });
  function open(taskId, from) {
    lastFocus = from; changed = false;
    drawer.hidden = false; scrim.hidden = false; document.body.style.overflow = 'hidden';
    dbody.textContent = '';
    for (var i = 0; i < 6; i++) dbody.appendChild(el('div', { class: 'seo-skel', style: 'width:' + (40 + i * 9) + '%' }));
    drawer.focus();
    fetch(root.dataset.taskUrl.replace('TASK', encodeURIComponent(taskId)), { credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (j) { if (!j.ok) throw new Error(j.error || 'Could not load'); render(j); })
      .catch(function (e) { dbody.textContent = ''; dbody.appendChild(el('p', { class: 'seo-msg bad', text: 'Couldn\'t load the task from ClickUp: ' + e.message })); dbody.appendChild(el('button', { class: 'btn btn-ghost btn-small', text: 'Close', type: 'button' })).addEventListener('click', close); });
  }
  $$('.seo-row, .seo-card').forEach(function (r) {
    r.addEventListener('click', function () { open(r.dataset.task, r); });
    r.addEventListener('keydown', function (e) { if (e.key === 'Enter') open(r.dataset.task, r); });
  });

  function render(j) {
    var t = j.task, canWrite = owner && writable.indexOf(String(t.list_id)) >= 0;
    dbody.textContent = '';
    var msg = el('p', { class: 'seo-msg', role: 'status' });
    function say(text, ok) { msg.textContent = text; msg.className = 'seo-msg ' + (ok ? 'ok' : 'bad'); }
    function change(what, value) {
      say('Saving to ClickUp…', true);
      return post(root.dataset.writeUrl.replace('TASK', encodeURIComponent(t.task_id)), { what: what, value: value }).then(function (r) {
        if (!r.ok) { say(r.error, false); return r; }
        changed = true; say('Saved in ClickUp.', true);
        if (r.task) { j.task = r.task; t = r.task; }
        if (r.comments) j.comments = r.comments;
        render(j); return r;
      });
    }
    var x = el('button', { class: 'seo-x', type: 'button', 'aria-label': 'Close', text: '×' }); x.addEventListener('click', close);
    var head = el('div', { class: 'seo-dtop' }, [el('div', {}, [el('span', { class: 'seo-cl', text: t.list_name || '' }), el('h2', { id: 'seo-dt', text: t.name })]), x]);
    dbody.appendChild(head);
    var links = el('p', { class: 'small' });
    if (t.url) links.appendChild(el('a', { href: t.url, target: '_blank', rel: 'noopener', text: 'Open in ClickUp' }));
    dbody.appendChild(links);
    if (!canWrite) dbody.appendChild(el('p', { class: 'small muted', text: owner ? 'Write-back isn\'t switched on for this list, so this task is read-only here.' : 'You can view this task. Only Delivery owners can change it.' }));
    dbody.appendChild(msg);

    var dl = el('dl', { class: 'seo-fields' });
    function row(label, node) { dl.appendChild(el('dt', { text: label })); var dd = el('dd'); dd.appendChild(node); dl.appendChild(dd); return dd; }
    // status
    if (canWrite && j.statuses && j.statuses.length) {
      var sel = el('select', { 'aria-label': 'Status' });
      j.statuses.forEach(function (s) { var o = el('option', { value: s.status, text: s.status }); if ((s.status || '').toLowerCase() === (t.status || '').toLowerCase()) o.selected = true; sel.appendChild(o); });
      sel.addEventListener('change', function () { change('status', sel.value); });
      row('Status', sel);
    } else row('Status', el('span', { class: 'seo-pill', style: '--c:' + (/^#[0-9a-f]{3,8}$/i.test(t.status_color || '') ? t.status_color : '#87909e'), text: t.status || '—' }));
    // assignees
    var people = el('span');
    (t.people || []).forEach(function (p) {
      var chip = el('span', { class: 'seo-chip' }, [el('span', { text: p.name || '?' })]);
      if (canWrite && p.clickup_id) { var rm = el('button', { type: 'button', 'aria-label': 'Remove ' + p.name, text: '×' }); rm.addEventListener('click', function () { change('assignee_remove', p.clickup_id); }); chip.appendChild(rm); }
      people.appendChild(chip);
    });
    if (!(t.people || []).length) people.appendChild(el('span', { class: 'muted', text: 'Nobody' }));
    var pdd = row('Assignees', people);
    if (canWrite && j.members && j.members.length) {
      var add = el('select', { 'aria-label': 'Add an assignee' }); add.appendChild(el('option', { value: '', text: '+ Add' }));
      var have = (t.people || []).map(function (p) { return String(p.clickup_id); });
      j.members.filter(function (m) { return have.indexOf(String(m.id)) < 0; }).forEach(function (m) { add.appendChild(el('option', { value: m.id, text: m.name })); });
      add.addEventListener('change', function () { if (add.value) change('assignee_add', add.value); });
      pdd.appendChild(add);
    }
    // dates
    ['start', 'due'].forEach(function (w) {
      if (canWrite) {
        var inp = el('input', { type: 'date', value: isoDate(t[w]), 'aria-label': w === 'due' ? 'Due date' : 'Start date' });
        inp.addEventListener('change', function () { change(w, inp.value); });
        row(w === 'due' ? 'Due date' : 'Start date', inp);
      } else row(w === 'due' ? 'Due date' : 'Start date', el('span', { text: fmt(t[w]) }));
    });
    row('Priority', el('span', { text: j.priority || t.priority || 'None' }));
    if ((t.tags || []).length) row('Tags', el('span', { text: t.tags.join(', ') }));
    dbody.appendChild(dl);

    if (j.description) { dbody.appendChild(el('h3', { text: 'Description' })); dbody.appendChild(el('div', { class: 'seo-desc', text: j.description })); }

    dbody.appendChild(el('h3', { text: 'Comments' }));
    if (canWrite) {
      var form = el('form', { class: 'seo-cform' }, [el('textarea', { name: 'c', placeholder: 'Write a comment. It\'s posted in ClickUp as "Posted from Keystone by" you.', 'aria-label': 'Comment' })]);
      var send = el('button', { class: 'btn btn-primary btn-small', type: 'submit', text: 'Post to ClickUp' }); form.appendChild(send);
      form.addEventListener('submit', function (e) {
        e.preventDefault(); var v = form.c.value.trim(); if (!v) return;
        send.disabled = true; change('comment', v).then(function (r) { send.disabled = false; });
      });
      dbody.appendChild(form);
    }
    var ul = el('ul', { class: 'seo-comments' });
    (j.comments || []).forEach(function (c) {
      ul.appendChild(el('li', {}, [el('span', { class: 'who', text: c.who }), el('span', { class: 'when', text: c.at ? new Date(c.at * 1000).toLocaleString() : '' }), el('p', { text: c.text })]));
    });
    if (!(j.comments || []).length) ul.appendChild(el('li', { class: 'muted', text: 'No comments yet.' }));
    dbody.appendChild(ul);

    if (owner) {
      var leave = el('button', { class: 'link-btn', type: 'button', text: 'This isn\'t SEO work: hide it here' });
      leave.addEventListener('click', function () {
        post(root.dataset.toggleUrl.replace('TASK', encodeURIComponent(t.task_id)), { seo: '0', ajax: '1' }).then(function (r) { if (r.ok) { changed = true; close(); } else say(r.error, false); });
      });
      dbody.appendChild(el('p', { class: 'small' }, [leave]));
    }
  }
})();
