/* S3X core frontend runtime — vanilla JS, no dependencies. */
(function () {
  'use strict';

  /* ------------------------------------------------------------ helpers */
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g,
      c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function fmtBytes(n) {
    n = Number(n || 0);
    if (!isFinite(n)) return '-';
    const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
    let i = 0;
    while (Math.abs(n) >= 1024 && i < units.length - 1) { n /= 1024; i++; }
    return (i === 0 ? n : n.toFixed(n >= 100 ? 0 : 1)) + ' ' + units[i];
  }

  function fmtCount(n) {
    n = Number(n || 0);
    if (n >= 1e9) return (n / 1e9).toFixed(1) + 'B';
    if (n >= 1e6) return (n / 1e6).toFixed(1) + 'M';
    if (n >= 1e3) return (n / 1e3).toFixed(1) + 'K';
    return String(Math.round(n));
  }

  function fmtDate(iso) {
    if (!iso) return '—';
    try {
      const d = new Date(iso.includes('T') || iso.includes(' ') ? iso.replace(' ', 'T') + (iso.endsWith('Z') ? '' : 'Z') : iso);
      if (isNaN(d)) return iso;
      return d.toLocaleString(undefined, { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    } catch (e) { return iso; }
  }

  function fmtAgo(iso) {
    if (!iso) return '—';
    const d = new Date(iso.replace(' ', 'T') + (iso.endsWith('Z') ? '' : 'Z'));
    if (isNaN(d)) return iso;
    const s = (Date.now() - d.getTime()) / 1000;
    if (s < 60) return 'just now';
    if (s < 3600) return Math.floor(s / 60) + 'm ago';
    if (s < 86400) return Math.floor(s / 3600) + 'h ago';
    return Math.floor(s / 86400) + 'd ago';
  }

  async function api(path, opts = {}) {
    const init = { headers: {} };
    if (opts.method) init.method = opts.method;
    if (opts.body !== undefined) {
      if (opts.body instanceof FormData) init.body = opts.body;
      else { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.body); }
    }
    const resp = await fetch(path, init);
    let data = null;
    const ct = resp.headers.get('content-type') || '';
    if (ct.includes('json')) data = await resp.json();
    else data = { ok: resp.ok, text: await resp.text() };
    if (!resp.ok && data && !data.error) data.error = { message: `HTTP ${resp.status}` };
    data.__status = resp.status;
    return data;
  }

  function errMsg(res) {
    if (!res) return 'Unknown error';
    const e = res.error || {};
    if (e.permission_required) return 'Permission required: ' + (e.operation || e.code || 'AWS call denied');
    if (e.unsupported) return 'Unsupported by this bucket/service';
    return e.message || e.code || 'Request failed';
  }

  /* ---------------------------------------------------------------- toast */
  function toast(title, msg, kind) {
    const box = $('#toasts');
    const t = document.createElement('div');
    t.className = 'toast ' + (kind || '');
    t.innerHTML = `<div class="t">${esc(title)}</div><div>${esc(msg || '')}</div>`;
    box.appendChild(t);
    setTimeout(() => { t.style.opacity = '0'; t.style.transition = 'opacity .4s'; setTimeout(() => t.remove(), 400); }, 5200);
    addActivity(title + (msg ? ' — ' + msg : ''), kind);
  }

  /* ------------------------------------------------------------ activity */
  function addActivity(text, kind) {
    const list = $('#notif-list');
    if (!list) return;
    const empty = list.querySelector('.empty-min');
    if (empty) empty.remove();
    const item = document.createElement('div');
    item.className = 'notif-item';
    item.innerHTML = `<div>${esc(text)}</div><div class="when">${new Date().toLocaleTimeString()}</div>`;
    list.prepend(item);
    while (list.children.length > 30) list.lastChild.remove();
    const badge = $('#notif-badge');
    if (badge && $('#notif-panel').classList.contains('hidden')) {
      badge.textContent = String(Number(badge.textContent || 0) + 1);
      badge.classList.remove('hidden');
    }
  }

  /* ---------------------------------------------------------------- modal */
  function modal(opts) {
    const root = $('#modal-root');
    root.innerHTML = `
      <div class="modal ${opts.wide ? 'wide' : ''}">
        <div class="modal-head"><h3 class="modal-title">${esc(opts.title || '')}</h3>
          <button class="modal-close">✕</button></div>
        <div class="modal-body">${opts.body || ''}</div>
        <div class="modal-foot">${opts.foot !== undefined ? opts.foot :
          '<button class="btn" data-act="cancel">Cancel</button><button class="btn primary" data-act="ok">OK</button>'}</div>
      </div>`;
    root.classList.remove('hidden');
    const close = () => { root.classList.add('hidden'); root.innerHTML = ''; };
    root.querySelector('.modal-close').onclick = close;
    root.onclick = e => { if (e.target === root) close(); };
    if (opts.onOpen) opts.onOpen(root, close);
    const okBtn = root.querySelector('[data-act="ok"]');
    const cancelBtn = root.querySelector('[data-act="cancel"]');
    if (cancelBtn) cancelBtn.onclick = close;
    if (okBtn && opts.onOk) okBtn.onclick = () => opts.onOk(root, close);
    return { close, root };
  }

  function confirmModal(opts) {
    return new Promise(resolve => {
      modal({
        title: opts.title || 'Confirm',
        body: `${opts.danger ? '<div class="danger-box">' : '<div class="warn-box">'}${opts.warning || 'This action requires confirmation.'}</div>
               ${opts.body || ''}
               ${opts.typeToConfirm ? `<div class="field"><label>Type <b>${esc(opts.typeToConfirm)}</b> to confirm</label>
                 <input class="input" id="confirm-typed"></div>` : ''}`,
        foot: `<button class="btn" data-act="cancel">Cancel</button>
               <button class="btn ${opts.danger ? 'danger' : 'primary'}" data-act="ok">${esc(opts.okLabel || 'Confirm')}</button>`,
        onOk: (root, close) => {
          if (opts.typeToConfirm) {
            const typed = root.querySelector('#confirm-typed').value;
            if (typed !== opts.typeToConfirm) { toast('Not confirmed', 'Typed value does not match', 'warn'); return; }
          }
          close(); resolve(true);
        },
        onOpen: (root) => {
          root.querySelector('[data-act="cancel"]').onclick = () => { root.classList.add('hidden'); root.innerHTML = ''; resolve(false); };
        }
      });
    });
  }

  /* --------------------------------------------------------------- drawer */
  function drawer(opts) {
    const root = $('#drawer-root');
    root.innerHTML = `
      <div class="drawer">
        <div class="drawer-head"><h3 class="modal-title">${esc(opts.title || '')}</h3>
          <button class="modal-close">✕</button></div>
        <div class="drawer-body">${opts.body || ''}</div>
      </div>`;
    root.classList.remove('hidden');
    const close = () => { root.classList.add('hidden'); root.innerHTML = ''; };
    root.querySelector('.modal-close').onclick = close;
    root.onclick = e => { if (e.target === root) close(); };
    if (opts.onOpen) opts.onOpen(root, close);
    return { close, root };
  }

  /* ------------------------------------------------------------ skeletons */
  function skeleton(rows) {
    let html = '<div class="skeleton-rows">';
    for (let i = 0; i < (rows || 5); i++) html += '<div class="skeleton"></div>';
    return html + '</div>';
  }

  function emptyState(icon, headline, sub) {
    return `<div class="empty-state"><div class="icon">${icon || '∅'}</div>
      <div class="headline">${esc(headline || 'Nothing here yet')}</div>
      <div>${sub || ''}</div></div>`;
  }

  function errorState(res, retryFn) {
    const e = (res && res.error) || {};
    let hint = '';
    if (e.permission_required) hint = '<div class="perm-required">⚠ Permission Required — grant the missing IAM action to the S3X principal.</div>';
    else if (e.unsupported) hint = '<div class="unsupported">Unsupported by this bucket/service</div>';
    return `<div class="error-state"><div class="headline">Request failed</div>
      <div class="muted">${esc(errMsg(res))}</div>${hint}
      ${retryFn ? `<div style="margin-top:12px"><button class="btn" onclick="${retryFn}">Retry</button></div>` : ''}</div>`;
  }

  /* -------------------------------------------------------------- tables */
  function sortableTable(tableEl, getData, renderRows) {
    let sort = null, order = 'asc';
    $$('th.sortable', tableEl).forEach(th => {
      th.addEventListener('click', () => {
        const key = th.dataset.sort;
        if (sort === key) order = order === 'asc' ? 'desc' : 'asc';
        else { sort = key; order = 'asc'; }
        $$('th.sortable .arrow', tableEl).forEach(a => a.remove());
        const arrow = document.createElement('span');
        arrow.className = 'arrow';
        arrow.textContent = order === 'asc' ? '▲' : '▼';
        th.appendChild(arrow);
        const data = getData().slice().sort((a, b) => {
          let av = a[key], bv = b[key];
          if (av == null) av = ''; if (bv == null) bv = '';
          if (typeof av === 'number' && typeof bv === 'number') return order === 'asc' ? av - bv : bv - av;
          return order === 'asc' ? String(av).localeCompare(String(bv)) : String(bv).localeCompare(String(av));
        });
        renderRows(data);
      });
    });
  }

  /* -------------------------------------------------------- job tracking */
  function watchJob(jobId, { onUpdate, onDone, silent } = {}) {
    let stopped = false;
    const es = new EventSource(`/api/job/${jobId}/stream`);
    es.onmessage = e => {
      try {
        const data = JSON.parse(e.data);
        if (onUpdate) onUpdate(data.job, data.events || []);
      } catch (err) { /* ignore */ }
    };
    es.addEventListener('done', async () => {
      es.close(); stopped = true;
      const job = await api(`/api/job/${jobId}`);
      if (!silent) {
        const kind = job.status === 'completed' ? 'ok' : job.status === 'failed' ? 'err' : 'warn';
        toast(`Job ${job.status}`, job.title || jobId, kind);
      }
      if (onDone) onDone(job);
    });
    es.onerror = () => {
      if (stopped) return;
      es.close();
      // graceful fallback to polling
      const iv = setInterval(async () => {
        const job = await api(`/api/job/${jobId}`);
        if (onUpdate) onUpdate(job, []);
        if (['completed', 'failed', 'cancelled', 'paused'].includes(job.status)) {
          clearInterval(iv);
          if (onDone) onDone(job);
        }
      }, 2000);
    };
    return () => { stopped = true; es.close(); };
  }

  function jobProgressHtml(job) {
    const pct = Math.round((job.progress || 0) * 100);
    return `<div class="progress"><div class="bar ${job.status === 'failed' ? 'red' : job.status === 'completed' ? 'green' : 'striped'}" style="width:${pct}%"></div></div>
      <div class="small muted" style="margin-top:4px">${esc(job.progress_text || job.status)} · ${pct}%</div>`;
  }

  /* ---------------------------------------------------------- badge maps */
  function sevBadge(s) { return `<span class="badge sev-${esc(s)}">${esc(s)}</span>`; }
  function statusBadge(s) {
    const map = { completed: 'green', running: 'accent', queued: 'blue', failed: 'red', cancelled: 'outline', paused: 'yellow', Enabled: 'green', Disabled: 'outline', Suspended: 'yellow' };
    return `<span class="badge ${map[s] || 'outline'}">${esc(s)}</span>`;
  }
  function boolBadge(v, yes, no) {
    return v ? `<span class="badge green">${esc(yes || 'Yes')}</span>` : `<span class="badge outline">${esc(no || 'No')}</span>`;
  }

  /* ------------------------------------------------------------- topbar */
  async function loadAccount() {
    const res = await api('/api/account');
    const conn = $('#conn-indicator'), text = $('#conn-text');
    $('#ctx-profile').textContent = res.profile || '(default)';
    $('#ctx-account').textContent = res.account_id || '—';
    $('#ctx-region').textContent = res.region || '—';
    if (res.connected) { conn.className = 'conn-dot ok'; text.textContent = 'Connected'; }
    else {
      conn.className = 'conn-dot err';
      text.textContent = res.error && res.error.category === 'credentials' ? 'No credentials' : 'Not connected';
    }
    return res;
  }

  function initProfileSwitcher() {
    $('#profile-select').addEventListener('click', async () => {
      const res = await api('/api/profiles');
      const options = res.profiles.map(p =>
        `<option value="${esc(p.name)}" ${p.active ? 'selected' : ''}>${esc(p.name)}</option>`).join('');
      modal({
        title: 'Switch AWS profile',
        body: `<div class="field"><label>Profile</label>
                 <select class="input" id="profile-pick">${options}</select>
                 <div class="hint">Profiles come from your AWS config/credentials files and the boto3 provider chain. Secrets are never shown or stored.</div></div>`,
        onOk: async (root, close) => {
          const profile = root.querySelector('#profile-pick').value;
          const out = await api('/api/profile', { method: 'POST', body: { profile } });
          close();
          toast('Profile switched', out.profile + (out.account_id ? ' · ' + out.account_id : ''), out.connected ? 'ok' : 'warn');
          setTimeout(() => location.reload(), 600);
        }
      });
    });
    $('#region-select').addEventListener('click', async () => {
      const res = await api('/api/regions');
      const regions = (res.data || ['us-east-1']);
      const cur = $('#ctx-region').textContent;
      modal({
        title: 'Switch region',
        body: `<div class="field"><label>Region</label><select class="input" id="region-pick">
          ${regions.map(r => `<option ${r === cur ? 'selected' : ''}>${esc(r)}</option>`).join('')}</select></div>`,
        onOk: async (root, close) => {
          const region = root.querySelector('#region-pick').value;
          await api('/api/profile', { method: 'POST', body: { region } });
          close();
          toast('Region switched', region, 'ok');
          setTimeout(() => location.reload(), 500);
        }
      });
    });
  }

  /* -------------------------------------------------------- global search */
  function initGlobalSearch() {
    const input = $('#global-search-input');
    const results = $('#global-search-results');
    let timer = null;
    input.addEventListener('input', () => {
      clearTimeout(timer);
      const q = input.value.trim();
      if (q.length < 2) { results.classList.add('hidden'); return; }
      timer = setTimeout(async () => {
        const res = await api('/api/search?q=' + encodeURIComponent(q));
        if (!res.results || !res.results.length) {
          results.innerHTML = '<div class="empty-min">No matches</div>';
        } else {
          results.innerHTML = res.results.map(r =>
            `<a class="search-item" href="${esc(r.url)}"><span class="search-kind">${esc(r.type)}</span>
             <span class="t">${esc(r.title)}</span><div class="s">${esc(r.subtitle || '')}</div></a>`).join('');
        }
        results.classList.remove('hidden');
      }, 250);
    });
    document.addEventListener('click', e => {
      if (!e.target.closest('.global-search')) results.classList.add('hidden');
    });
  }

  /* ------------------------------------------------------ command palette */
  const PALETTE_CMDS = [
    { label: 'Go to Dashboard', url: '/dashboard', k: 'g d' },
    { label: 'Go to Buckets', url: '/buckets', k: 'g b' },
    { label: 'Go to Objects', url: '/objects', k: 'g o' },
    { label: 'Go to Inventory', url: '/inventory' },
    { label: 'Go to Security Center', url: '/security', k: 'g s' },
    { label: 'Go to Policy Analyzer', url: '/policies' },
    { label: 'Go to Encryption Center', url: '/encryption' },
    { label: 'Go to Lifecycle', url: '/lifecycle' },
    { label: 'Go to Replication', url: '/replication' },
    { label: 'Go to Recovery Center', url: '/recovery' },
    { label: 'Go to Migration Center', url: '/migrations' },
    { label: 'Go to Transfers', url: '/transfers', k: 'g t' },
    { label: 'Go to Batch Operations', url: '/batch' },
    { label: 'Go to Job Center', url: '/jobs', k: 'g j' },
    { label: 'Go to Performance Lab', url: '/performance' },
    { label: 'Go to Cost Analysis', url: '/cost' },
    { label: 'Go to Reports', url: '/reports' },
    { label: 'Go to Settings', url: '/settings' },
    { label: 'Action: Refresh bucket discovery', action: async () => { const r = await api('/api/buckets/refresh', { method: 'POST', body: {} }); toast('Discovery started', 'Job ' + r.job_id, 'ok'); } },
    { label: 'Action: Run security scan', action: async () => { const r = await api('/api/security/scan', { method: 'POST', body: {} }); toast('Security scan started', 'Job ' + r.job_id, 'ok'); } },
    { label: 'Action: Toggle theme', action: () => toggleTheme() },
  ];

  function initPalette() {
    const overlay = $('#palette'), input = $('#palette-input'), list = $('#palette-list');
    let sel = 0, filtered = PALETTE_CMDS;
    function render() {
      list.innerHTML = filtered.map((c, i) =>
        `<div class="palette-item ${i === sel ? 'sel' : ''}" data-i="${i}">${esc(c.label)}${c.k ? `<span class="k">${c.k}</span>` : ''}</div>`).join('')
        || '<div class="empty-min">No commands</div>';
      $$('.palette-item', list).forEach(el => el.onclick = () => run(filtered[+el.dataset.i]));
    }
    function open() { overlay.classList.remove('hidden'); input.value = ''; filtered = PALETTE_CMDS; sel = 0; render(); input.focus(); }
    function close() { overlay.classList.add('hidden'); }
    function run(cmd) {
      close();
      if (!cmd) return;
      if (cmd.url) location.href = cmd.url;
      else if (cmd.action) cmd.action();
    }
    document.addEventListener('keydown', e => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); open(); }
      if (e.key === 'Escape') close();
    });
    input.addEventListener('input', () => {
      const q = input.value.toLowerCase();
      filtered = PALETTE_CMDS.filter(c => c.label.toLowerCase().includes(q));
      sel = 0; render();
    });
    input.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown') { sel = Math.min(sel + 1, filtered.length - 1); render(); }
      else if (e.key === 'ArrowUp') { sel = Math.max(sel - 1, 0); render(); }
      else if (e.key === 'Enter') run(filtered[sel]);
    });
    overlay.onclick = e => { if (e.target === overlay) close(); };
  }

  /* ---------------------------------------------------------------- theme */
  function toggleTheme() {
    const html = document.documentElement;
    const next = html.dataset.theme === 'dark' ? 'light' : 'dark';
    html.dataset.theme = next;
    try { localStorage.setItem('s3x-theme', next); } catch (e) { }
  }

  function initChrome() {
    try {
      const saved = localStorage.getItem('s3x-theme');
      if (saved) document.documentElement.dataset.theme = saved;
    } catch (e) { }
    $('#theme-toggle').onclick = toggleTheme;
    $('#sidebar-toggle').onclick = () => $('#sidebar').classList.toggle('collapsed');
    $('#refresh-btn').onclick = () => {
      $('#refresh-btn').classList.add('spin');
      window.dispatchEvent(new CustomEvent('s3x:refresh'));
      setTimeout(() => $('#refresh-btn').classList.remove('spin'), 900);
    };
    $('#notif-btn').onclick = () => {
      const p = $('#notif-panel');
      p.classList.toggle('hidden');
      if (!p.classList.contains('hidden')) { $('#notif-badge').classList.add('hidden'); $('#notif-badge').textContent = '0'; }
    };
    $('#notif-clear').onclick = () => { $('#notif-list').innerHTML = '<div class="empty-min">No recent activity</div>'; };
    document.addEventListener('click', e => {
      if (!e.target.closest('#notif-panel') && !e.target.closest('#notif-btn')) $('#notif-panel').classList.add('hidden');
    });
  }

  /* ------------------------------------------------------- bucket picker */
  async function bucketOptions(selectedName) {
    const res = await api('/api/buckets?limit=500');
    return (res.items || []).map(b =>
      `<option value="${esc(b.name)}" ${b.name === selectedName ? 'selected' : ''}>${esc(b.name)}</option>`).join('');
  }

  /* export */
  window.S3X = {
    $, $$, esc, api, errMsg, toast, modal, confirmModal, drawer,
    skeleton, emptyState, errorState, sortableTable,
    fmtBytes, fmtCount, fmtDate, fmtAgo,
    sevBadge, statusBadge, boolBadge,
    watchJob, jobProgressHtml, bucketOptions, addActivity, loadAccount,
  };

  /* boot */
  document.addEventListener('DOMContentLoaded', () => {
    initChrome();
    initProfileSwitcher();
    initGlobalSearch();
    initPalette();
    loadAccount();
  });
})();
