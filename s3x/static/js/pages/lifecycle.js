(function () {
  const { $, api, esc, toast, fmtBytes, fmtCount, skeleton, errorState, emptyState } = S3X;

  async function load() {
    const res = await api('/api/lifecycle/overview');
    $('#lc-with').textContent = res.with_rules ?? 0;
    $('#lc-without').textContent = res.without_rules ?? 0;
    const unmanaged = (res.buckets || []).filter(b => !b.rules).reduce((a, b) => a + (b.bytes || 0), 0);
    $('#lc-bytes').textContent = fmtBytes(unmanaged);
    $('#lc-table').innerHTML = `<div class="table-wrap"><table class="tbl">
      <thead><tr><th>Bucket</th><th>Region</th><th>Rules</th><th>Versioning</th><th>Storage</th><th></th></tr></thead><tbody>` +
      (res.buckets || []).map(b => `<tr>
        <td class="cell-main">${esc(b.bucket)}</td><td class="mono">${esc(b.region || '')}</td>
        <td>${b.rules ? `<span class="badge green">${b.rules} rule(s)</span>` : '<span class="badge orange">None</span>'}</td>
        <td>${S3X.statusBadge(b.versioning || 'Unknown')}</td>
        <td class="num">${fmtBytes(b.bytes)}</td>
        <td><button class="btn sm" data-b="${esc(b.bucket)}">Inspect</button></td></tr>`).join('') +
      '</tbody></table></div>';
    S3X.$$('#lc-table [data-b]').forEach(btn => btn.onclick = () => inspect(btn.dataset.b));

    const runs = await api('/api/inventory/runs');
    $('#sim-run').innerHTML = (runs.items || []).filter(r => r.status === 'completed')
      .map(r => `<option value="${esc(r.id)}">${esc(r.bucket)} — ${esc(r.id)}</option>`).join('') ||
      '<option value="">No completed inventory runs</option>';
  }

  async function inspect(bucket) {
    $('#lc-detail').innerHTML = skeleton(4);
    const res = await api(`/api/bucket/${encodeURIComponent(bucket)}/lifecycle`);
    if (!res.ok) { $('#lc-detail').innerHTML = errorState(res); return; }
    const a = res.analysis || {};
    $('#lc-detail').innerHTML = `<div class="card"><h3 class="card-title">${esc(bucket)} — lifecycle analysis</h3>
      ${(a.issues || []).map(i => `<div class="warn-box"><b>${esc(i.title)}</b> — ${esc(i.detail)} <span class="badge outline">${esc(i.severity)}</span></div>`).join('') || '<div class="badge green">No issues detected</div>'}
      ${(a.flow || []).map(lane => `
        <div style="margin-top:12px"><div class="small muted">${esc(lane.rule)} · <span class="mono">${esc(lane.prefix)}</span></div>
        <div class="flow" style="margin-top:5px">${lane.stages.map((s, i) =>
          `${i ? '<span class="flow-arrow">→</span>' : ''}<div class="flow-node" ${s.stage === 'EXPIRATION' ? 'style="border-color:var(--red);color:var(--red)"' : ''}>${esc(s.stage)}<span class="sub">day ${s.day}</span></div>`).join('')}
        </div></div>`).join('')}
      </div>`;
  }

  $('#sim-go').onclick = async () => {
    const runId = $('#sim-run').value;
    if (!runId) { toast('Run an inventory scan first', '', 'warn'); return; }
    let rules;
    try { rules = JSON.parse($('#sim-rules').value); }
    catch (e) { toast('Invalid JSON', e.message, 'err'); return; }
    $('#sim-result').innerHTML = skeleton(3);
    const res = await api('/api/lifecycle/simulate', { method: 'POST', body: { run_id: runId, rules } });
    if (res.error) { $('#sim-result').innerHTML = errorState(res); return; }
    $('#sim-result').innerHTML =
      `<div class="info-box">${esc(res.note)}</div>` +
      (res.issues || []).map(i => `<div class="warn-box small"><b>${esc(i.title)}</b> — ${esc(i.detail)}</div>`).join('') +
      (res.simulated || []).map(r => `<div class="card" style="margin-top:10px">
        <h3 class="card-title">${esc(r.rule)} <span class="mono small">${esc(r.prefix || '(all)')}</span></h3>
        <div class="table-wrap"><table class="tbl"><thead><tr><th>Action</th><th>Threshold</th><th>Objects affected today</th><th>Bytes</th></tr></thead><tbody>` +
        r.stages.map(s => `<tr><td>${esc(s.action)}</td><td>${s.after_days}d</td>
          <td class="num">${fmtCount(s.objects)}</td><td class="num">${fmtBytes(s.bytes)}</td></tr>`).join('') +
        '</tbody></table></div></div>').join('');
  };

  (async function init() {
    const sel = $('#lc-bucket');
    sel.insertAdjacentHTML('beforeend', await S3X.bucketOptions(''));
    sel.onchange = () => sel.value && inspect(sel.value);
    if (S3X_PAGE.bucket) { sel.value = S3X_PAGE.bucket; inspect(S3X_PAGE.bucket); }
    window.addEventListener('s3x:refresh', load);
    load();
  })();
})();
