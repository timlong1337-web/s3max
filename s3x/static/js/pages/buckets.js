(function () {
  const { $, $$, api, esc, toast, fmtBytes, fmtCount, fmtDate, statusBadge, watchJob, skeleton, emptyState } = S3X;
  let offset = 0, limit = 50, total = 0, sort = 'name', order = 'asc';
  let selected = new Set();
  let hiddenCols = new Set();
  try { hiddenCols = new Set(JSON.parse(localStorage.getItem('s3x-bucket-cols') || '[]')); } catch (e) { }

  function pubBadge(v) {
    if (v === 'Blocked') return '<span class="badge green">Blocked</span>';
    if (v === 'Public') return '<span class="badge red">PUBLIC</span>';
    if (v === 'Partial') return '<span class="badge yellow">Partial</span>';
    if (v === 'Unknown') return '<span class="badge outline">Unknown</span>';
    return '<span class="badge orange">Not blocked</span>';
  }
  function riskBadge(level, score) {
    const cls = { CRITICAL: 'red', HIGH: 'orange', MEDIUM: 'yellow', LOW: 'green' }[level] || 'outline';
    return `<span class="badge ${cls} risk-pill">${esc(level || '—')} ${score != null ? score : ''}</span>`;
  }
  function encBadge(v) {
    if (!v || v === 'None') return '<span class="badge orange">None</span>';
    if (v === 'Unknown') return '<span class="badge outline">Unknown</span>';
    if (String(v).includes('kms')) return `<span class="badge accent">${esc(v)}</span>`;
    return `<span class="badge green">${esc(v)}</span>`;
  }

  function applyCols() {
    $$('#bucket-table [data-col]').forEach(el => {
      el.style.display = hiddenCols.has(el.dataset.col) ? 'none' : '';
    });
  }

  async function load() {
    const q = new URLSearchParams({
      q: $('#f-q').value, region: $('#f-region').value, risk: $('#f-risk').value,
      sort, order, limit, offset
    });
    const res = await api('/api/buckets?' + q);
    total = res.total || 0;
    const rows = res.items || [];
    $('#bk-sub').textContent = `${total} bucket(s)` + (res.refreshed_at ? ` · refreshed ${S3X.fmtAgo(res.refreshed_at)}` : '');
    $('#bk-count').textContent = `${total} bucket(s)`;
    $('#pg-info').textContent = total ? `${offset + 1}–${Math.min(offset + limit, total)} of ${total}` : '0';

    // region filter options (first page only builds it once)
    const regionSel = $('#f-region');
    if (regionSel.options.length <= 1) {
      const regions = [...new Set(rows.map(r => r.region).filter(Boolean))].sort();
      regions.forEach(r => { const o = document.createElement('option'); o.textContent = r; regionSel.appendChild(o); });
    }

    if (!rows.length) {
      $('#bucket-rows').innerHTML = `<tr><td colspan="14">${emptyState('🪣', 'No buckets found',
        'Run <b>Refresh discovery</b> to enumerate buckets from AWS, or adjust filters.')}</td></tr>`;
      return;
    }
    $('#bucket-rows').innerHTML = rows.map(b => `
      <tr class="clickable" data-name="${esc(b.name)}">
        <td class="select-col"><input type="checkbox" class="row-sel" data-name="${esc(b.name)}" ${selected.has(b.name) ? 'checked' : ''}></td>
        <td><div class="cell-main">${esc(b.name)}</div>
            <div class="cell-sub">${Object.entries(b.tags || {}).slice(0, 3).map(([k, v]) => esc(k + '=' + v)).join(' · ')}</div></td>
        <td data-col="region" class="mono">${esc(b.region || '—')}</td>
        <td data-col="type">${b.bucket_type === 'directory' ? '<span class="badge purple">Express</span>' : '<span class="badge outline">General</span>'}</td>
        <td data-col="created" class="small">${fmtDate(b.created_at)}</td>
        <td data-col="objects" class="num">${b.object_count != null ? fmtCount(b.object_count) : '—'}</td>
        <td data-col="storage" class="num">${b.total_bytes != null ? fmtBytes(b.total_bytes) : '—'}</td>
        <td data-col="versioning">${statusBadge(b.versioning || 'Unknown')}</td>
        <td data-col="encryption">${encBadge(b.encryption_type)}</td>
        <td data-col="public">${pubBadge(b.public_access)}</td>
        <td data-col="lock">${b.object_lock === 'Enabled' ? '<span class="badge green">Enabled</span>' : '<span class="badge outline">Off</span>'}</td>
        <td data-col="repl">${b.replication ? '<span class="badge accent">Yes</span>' : '<span class="badge outline">No</span>'}</td>
        <td data-col="lc" class="num">${b.lifecycle_rules || 0}</td>
        <td data-col="risk">${riskBadge(b.risk_level, b.risk_score)}</td>
      </tr>`).join('');
    applyCols();

    $$('#bucket-rows tr.clickable').forEach(tr => {
      tr.addEventListener('click', e => {
        if (e.target.closest('input')) return;
        location.href = '/bucket/' + encodeURIComponent(tr.dataset.name);
      });
    });
    $$('.row-sel').forEach(cb => cb.addEventListener('change', () => {
      cb.checked ? selected.add(cb.dataset.name) : selected.delete(cb.dataset.name);
      updateSel();
    }));
  }

  function updateSel() {
    $('#sel-info').textContent = selected.size ? `${selected.size} selected` : '';
    $('#btn-bulk-inventory').classList.toggle('hidden', !selected.size);
  }

  // column visibility menu
  $('#col-toggle').onclick = () => {
    const cols = ['region', 'type', 'created', 'objects', 'storage', 'versioning', 'encryption', 'public', 'lock', 'repl', 'lc', 'risk'];
    S3X.modal({
      title: 'Visible columns',
      body: cols.map(c => `<label class="checkbox-row" style="margin-bottom:6px">
        <input type="checkbox" data-c="${c}" ${hiddenCols.has(c) ? '' : 'checked'}> ${c}</label>`).join(''),
      onOk: (root, close) => {
        hiddenCols = new Set($$('input[data-c]', root).filter(i => !i.checked).map(i => i.dataset.c));
        try { localStorage.setItem('s3x-bucket-cols', JSON.stringify([...hiddenCols])); } catch (e) { }
        applyCols(); close();
      }
    });
  };

  $$('#bucket-table th.sortable').forEach(th => th.addEventListener('click', () => {
    const key = th.dataset.sort;
    const map = { name: 'name', region: 'region', created_at: 'created', object_count: 'objects', total_bytes: 'size', risk_score: 'risk' };
    if (sort === map[key]) order = order === 'asc' ? 'desc' : 'asc'; else { sort = map[key]; order = 'asc'; }
    load();
  }));

  $('#f-q').addEventListener('input', () => { offset = 0; clearTimeout(window.__bq); window.__bq = setTimeout(load, 300); });
  $('#f-region').onchange = () => { offset = 0; load(); };
  $('#f-risk').onchange = () => { offset = 0; load(); };
  $('#pg-prev').onclick = () => { offset = Math.max(0, offset - limit); load(); };
  $('#pg-next').onclick = () => { if (offset + limit < total) { offset += limit; load(); } };
  $('#sel-all').onchange = e => {
    $$('.row-sel').forEach(cb => { cb.checked = e.target.checked; cb.checked ? selected.add(cb.dataset.name) : selected.delete(cb.dataset.name); });
    updateSel();
  };
  $('#btn-refresh').onclick = async () => {
    const res = await api('/api/buckets/refresh', { method: 'POST', body: {} });
    toast('Discovery started', 'Job ' + res.job_id, 'ok');
    watchJob(res.job_id, { onDone: load });
  };
  $('#btn-bulk-inventory').onclick = async () => {
    for (const name of selected) {
      await api('/api/inventory', { method: 'POST', body: { bucket: name } });
    }
    toast('Inventory started', `${selected.size} bucket(s) queued`, 'ok');
    selected.clear(); updateSel();
  };

  $('#bucket-rows').innerHTML = `<tr><td colspan="14">${skeleton(6)}</td></tr>`;
  window.addEventListener('s3x:refresh', load);
  load();
})();
