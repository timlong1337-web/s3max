(function () {
  const { $, $$, api, esc, toast, fmtBytes, fmtCount, fmtDate, skeleton, emptyState, statusBadge, watchJob, confirmModal } = S3X;
  let currentRun = S3X_PAGE.run || null;
  let offset = 0, limit = 100, total = 0;

  async function loadRuns() {
    const res = await api('/api/inventory/runs');
    const items = res.items || [];
    $('#runs-table').innerHTML = items.length ? `<div class="table-wrap"><table class="tbl"><thead><tr>
      <th>Run</th><th>Bucket</th><th>Prefix</th><th>Versions</th><th>Status</th><th>Objects</th><th>Bytes</th>
      <th>Delete markers</th><th>Started</th><th></th></tr></thead><tbody>` +
      items.map(r => `<tr class="${r.id === currentRun ? 'active' : ''}">
        <td class="mono small">${esc(r.id)}</td><td class="cell-main">${esc(r.bucket)}</td>
        <td class="mono small">${esc(r.prefix || '—')}</td>
        <td>${r.include_versions ? '<span class="badge blue">Yes</span>' : '—'}</td>
        <td>${statusBadge(r.status)}</td>
        <td class="num">${fmtCount(r.object_count)}</td><td class="num">${fmtBytes(r.total_bytes)}</td>
        <td class="num">${fmtCount(r.delete_markers)}</td>
        <td class="small">${fmtDate(r.started_at)}</td>
        <td style="white-space:nowrap"><button class="btn sm" data-open="${esc(r.id)}">Open</button>
        <button class="btn sm ghost" data-report="${esc(r.id)}">Report</button>
        <button class="btn sm danger" data-del="${esc(r.id)}">✕</button></td></tr>`).join('') +
      '</tbody></table></div>' :
      emptyState('☰', 'No inventory runs', 'Start a scan — objects stream into SQLite with bounded memory, supporting millions of keys.');
    $$('#runs-table [data-open]').forEach(b => b.onclick = () => openRun(b.dataset.open));
    $$('#runs-table [data-del]').forEach(b => b.onclick = async () => {
      const ok = await confirmModal({ title: 'Delete inventory run', danger: true,
        warning: 'Delete this local inventory data? (S3 objects are not affected.)', okLabel: 'Delete' });
      if (!ok) return;
      await api('/api/inventory/' + b.dataset.del, { method: 'DELETE' });
      if (currentRun === b.dataset.del) { currentRun = null; $('#run-detail').classList.add('hidden'); }
      loadRuns();
    });
    $$('#runs-table [data-report]').forEach(b => b.onclick = async () => {
      const r = await api('/api/reports/generate', { method: 'POST', body: { kind: 'inventory', run_id: b.dataset.report, format: 'html' } });
      if (r.ok) window.open(`/api/report/${r.report_id}/download`, '_blank');
      else toast('Failed', S3X.errMsg(r), 'err');
    });
  }

  function openRun(id) {
    currentRun = id;
    offset = 0;
    $('#run-detail').classList.remove('hidden');
    $('#inv-export').href = `/api/inventory/${id}/export?format=csv`;
    history.replaceState(null, '', '/inventory?run=' + id);
    loadObjects();
    loadAnalytics();
    loadClasses();
    loadCost();
  }

  async function loadObjects() {
    if (!currentRun) return;
    $('#inv-objects').innerHTML = skeleton(6);
    const q = new URLSearchParams({ limit, offset, sort: $('#isort').value, order: $('#iorder').value });
    if ($('#iq').value) q.set('q', $('#iq').value);
    if ($('#iclass').value) q.set('storage_class', $('#iclass').value);
    if ($('#imin').value) q.set('min_size', $('#imin').value);
    if ($('#imax').value) q.set('max_size', $('#imax').value);
    const res = await api(`/api/inventory/${currentRun}/objects?` + q);
    total = res.total || 0;
    const items = res.items || [];
    $('#inv-objects').innerHTML = `<div class="table-wrap"><table class="tbl"><thead><tr>
      <th>Key</th><th>Size</th><th>Class</th><th>Modified</th><th>Latest</th><th>Marker</th><th></th></tr></thead><tbody>` +
      items.map(o => `<tr>
        <td class="mono small">${esc(o.key)}</td><td class="num">${fmtBytes(o.size)}</td>
        <td><span class="badge outline">${esc(o.storage_class || 'STANDARD')}</span></td>
        <td class="small">${fmtDate(o.last_modified)}</td>
        <td>${o.is_latest ? '✓' : ''}</td><td>${o.is_delete_marker ? '<span class="badge red">DM</span>' : ''}</td>
        <td><a class="btn sm ghost" href="/object?bucket=${encodeURIComponent(o.bucket)}&key=${encodeURIComponent(o.key)}">→</a></td>
      </tr>`).join('') + `</tbody></table>
      <div class="table-footer"><span>${total.toLocaleString()} matching object(s)</span>
      <div class="pager">
        <button class="btn sm" id="ipg-prev">‹</button>
        <span>${offset + 1}–${Math.min(offset + limit, total)}</span>
        <button class="btn sm" id="ipg-next">›</button></div></div></div>`;
    $('#ipg-prev').onclick = () => { offset = Math.max(0, offset - limit); loadObjects(); };
    $('#ipg-next').onclick = () => { if (offset + limit < total) { offset += limit; loadObjects(); } };
  }

  async function loadAnalytics() {
    const p = $('#ipanel-analytics');
    p.innerHTML = skeleton(5);
    const res = await api(`/api/inventory/${currentRun}/analytics`);
    p.innerHTML = `
      <div class="grid cols-2">
        <div class="card"><h3 class="card-title">Storage by class</h3><div class="chart-box" id="an-class"></div></div>
        <div class="card"><h3 class="card-title">Object age distribution</h3><div class="chart-box" id="an-age"></div></div>
      </div>
      <div class="grid cols-2" style="margin-top:14px">
        <div class="card"><h3 class="card-title">Top prefixes by size</h3><div class="chart-box" id="an-prefix"></div></div>
        <div class="card"><h3 class="card-title">Largest objects</h3><div id="an-largest"></div></div>
      </div>
      <div class="grid cols-3" style="margin-top:14px" id="an-vstats"></div>`;
    Charts.donut($('#an-class'), (res.by_class || []).map(r => ({
      label: r.storage_class || 'STANDARD', value: r.bytes, fmt: fmtBytes(r.bytes) })));
    const ageOrder = ['0-30d', '30-90d', '90-365d', '1-3y', '3y+'];
    const age = (res.age || []).slice().sort((a, b) => ageOrder.indexOf(a.bucket_age) - ageOrder.indexOf(b.bucket_age));
    Charts.bars($('#an-age'), age.map(r => ({ label: r.bucket_age, value: r.bytes, fmt: fmtBytes(r.bytes) })), { mono: true });
    Charts.hbars($('#an-prefix'), (res.top_prefixes || []).map(r => ({
      label: r.pfx, value: r.bytes, fmt: fmtBytes(r.bytes) })), { mono: true });
    $('#an-largest').innerHTML = (res.largest || []).slice(0, 12).map(r =>
      `<div style="display:flex;justify-content:space-between;gap:8px;padding:5px 0;border-bottom:1px solid var(--border)">
       <span class="mono small" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(r.key)}</span>
       <b style="white-space:nowrap">${fmtBytes(r.size)}</b></div>`).join('') || '<div class="empty-min">No data</div>';
    const v = res.versions || {};
    $('#an-vstats').innerHTML = `
      <div class="card stat"><div class="stat-label">Total rows</div><div class="stat-value sm">${fmtCount(v.total || 0)}</div></div>
      <div class="card stat"><div class="stat-label">Delete markers</div><div class="stat-value sm">${fmtCount(v.markers || 0)}</div></div>
      <div class="card stat"><div class="stat-label">Noncurrent version storage</div><div class="stat-value sm">${fmtBytes(v.old_bytes || 0)}</div>
        <div class="stat-sub">${fmtCount(v.old_count || 0)} old versions</div></div>`;
  }

  async function loadClasses() {
    const p = $('#ipanel-classes');
    p.innerHTML = skeleton(4);
    const res = await api(`/api/inventory/${currentRun}/classification`);
    p.innerHTML = `<div class="card"><h3 class="card-title">Content families (by extension)</h3>
      <div class="chart-box" id="cls-chart"></div>
      ${res.truncated ? '<div class="small muted">Sampled first ' + res.sampled.toLocaleString() + ' objects.</div>' : ''}</div>`;
    Charts.hbars($('#cls-chart'), (res.families || []).slice(0, 12).map(f => ({
      label: f.family, value: f.bytes, fmt: `${fmtBytes(f.bytes)} · ${fmtCount(f.objects)} obj` })));
  }

  async function loadCost() {
    const p = $('#ipanel-cost');
    p.innerHTML = skeleton(4);
    const res = await api(`/api/cost/inventory/${currentRun}`);
    const cur = res.current || {};
    p.innerHTML = `
      <div class="info-box">All values are <b>estimates</b> from the configurable pricing model (as of ${esc(res.pricing_as_of || '?')}).</div>
      <div class="grid cols-2">
        <div class="card stat"><div class="stat-label">Current est. monthly storage</div>
          <div class="stat-value">$${Number(cur.monthly_total || 0).toLocaleString()}</div></div>
        <div class="card stat"><div class="stat-label">Potential monthly saving</div>
          <div class="stat-value" style="color:var(--green)">$${Number(res.potential_monthly_saving || 0).toLocaleString()}</div></div>
      </div>
      <div class="card" style="margin-top:14px"><h3 class="card-title">Savings opportunities</h3>` +
      ((res.savings || []).map(s => `<div style="padding:9px 0;border-bottom:1px solid var(--border)">
        <b>${esc(s.action)}</b>
        <div class="small muted" style="margin-top:3px">${fmtCount(s.objects)} objects · ${fmtBytes(s.bytes)} ·
          saves ~$${s.monthly_saving}/mo · one-time transition cost ~$${s.one_time_transition_cost}</div></div>`).join('') ||
        '<div class="empty-min">No obvious savings detected</div>') + '</div>';
  }

  $('#btn-new-scan').onclick = async () => {
    const opts = await S3X.bucketOptions('');
    S3X.modal({
      title: 'New inventory scan',
      body: `<div class="field"><label>Bucket</label><select class="input" id="ns-bucket">${opts}</select></div>
        <div class="field"><label>Prefix (optional)</label><input class="input" id="ns-prefix"></div>
        <label class="checkbox-row"><input type="checkbox" id="ns-versions"> Include versions & delete markers</label>`,
      onOk: async (root, close) => {
        const res = await api('/api/inventory', { method: 'POST', body: {
          bucket: root.querySelector('#ns-bucket').value,
          prefix: root.querySelector('#ns-prefix').value,
          include_versions: root.querySelector('#ns-versions').checked } });
        close();
        if (res.job_id) {
          toast('Inventory scan started', 'Job ' + res.job_id, 'ok');
          watchJob(res.job_id, { onDone: () => { loadRuns(); } });
        } else toast('Failed', S3X.errMsg(res), 'err');
      }
    });
  };

  $$('#inv-tabs .tab').forEach(t => t.onclick = () => {
    $$('#inv-tabs .tab').forEach(x => x.classList.toggle('active', x === t));
    $$('#run-detail .tab-panel').forEach(p => p.classList.toggle('active', p.id === 'ipanel-' + t.dataset.tab));
  });
  ['#iq', '#iclass', '#imin', '#imax', '#isort', '#iorder'].forEach(sel => {
    $(sel).addEventListener('change', () => { offset = 0; loadObjects(); });
  });
  $('#iq').addEventListener('input', () => { clearTimeout(window.__iq); window.__iq = setTimeout(() => { offset = 0; loadObjects(); }, 300); });

  window.addEventListener('s3x:refresh', () => { loadRuns(); if (currentRun) loadObjects(); });
  loadRuns().then(() => { if (currentRun) openRun(currentRun); });
})();
