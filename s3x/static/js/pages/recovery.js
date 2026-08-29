(function () {
  const { $, $$, api, esc, toast, fmtBytes, fmtCount, fmtDate, skeleton, emptyState, statusBadge, watchJob, confirmModal } = S3X;

  async function loadPlans() {
    const res = await api('/api/recovery/plans');
    const items = res.items || [];
    $('#plans').innerHTML = items.length ? `<div class="table-wrap"><table class="tbl"><thead><tr>
      <th>Plan</th><th>Bucket</th><th>Kind</th><th>Status</th><th>Items</th><th>Size</th><th>Est. cost</th><th>Created</th><th></th></tr></thead><tbody>` +
      items.map(p => `<tr>
        <td class="mono small">${esc(p.id)}</td><td class="cell-main">${esc(p.bucket)}</td>
        <td><span class="badge accent">${esc(p.kind)}</span></td><td>${statusBadge(p.status)}</td>
        <td class="num">${fmtCount(p.item_count)}</td><td class="num">${fmtBytes(p.total_bytes)}</td>
        <td class="num">${p.est_cost ? '$' + p.est_cost.toFixed(2) + ' est.' : '—'}</td>
        <td class="small">${fmtDate(p.created_at)}</td>
        <td style="white-space:nowrap"><button class="btn sm" data-open="${esc(p.id)}">Open</button>
        ${p.status === 'draft' ? `<button class="btn sm primary" data-exec="${esc(p.id)}">Execute</button>` : ''}</td>
      </tr>`).join('') + '</tbody></table></div>'
      : emptyState('↺', 'No recovery plans', 'Build a plan — S3X validates items, estimates costs, and flags conflicts before anything runs.');
    $$('#plans [data-open]').forEach(b => b.onclick = () => openPlan(b.dataset.open));
    $$('#plans [data-exec]').forEach(b => b.onclick = () => execute(b.dataset.exec));
  }

  async function openPlan(id) {
    $('#plan-detail').innerHTML = skeleton(4);
    const p = await api('/api/recovery/plan/' + id);
    if (p.error) { $('#plan-detail').innerHTML = ''; toast('Failed', S3X.errMsg(p), 'err'); return; }
    $('#plan-detail').innerHTML = `<div class="card">
      <h3 class="card-title">Plan ${esc(p.id)} — ${esc(p.kind)} on ${esc(p.bucket)}
        <span class="spacer"></span>${p.status === 'draft' ? `<button class="btn sm primary" id="pd-exec">Execute plan</button>` : statusBadge(p.status)}</h3>
      <div class="grid cols-4" style="margin-bottom:12px">
        <div><div class="stat-label">Objects selected</div><b>${fmtCount(p.item_count)}</b></div>
        <div><div class="stat-label">Estimated size</div><b>${fmtBytes(p.total_bytes)}</b></div>
        <div><div class="stat-label">Estimated cost</div><b>${p.est_cost ? '$' + p.est_cost.toFixed(2) + ' (estimate)' : '—'}</b></div>
        <div><div class="stat-label">Conflicts</div><b style="color:${(p.conflicts || []).length ? 'var(--orange)' : 'var(--green)'}">${(p.conflicts || []).length}</b></div>
      </div>
      ${(p.conflicts || []).map(c => `<div class="warn-box small"><b class="mono">${esc(c.key)}</b> — ${esc(c.issue)}</div>`).join('')}
      <div class="table-wrap" style="max-height:320px;overflow-y:auto"><table class="tbl"><thead><tr>
        <th>Key</th><th>Version</th><th>Size</th></tr></thead><tbody>` +
      (p.items || []).slice(0, 300).map(i => `<tr><td class="mono small">${esc(i.key)}</td>
        <td class="mono small">${esc((i.version_id || '').slice(0, 14))}</td><td class="num">${fmtBytes(i.size || 0)}</td></tr>`).join('') +
      `</tbody></table></div></div>`;
    const ex = $('#pd-exec');
    if (ex) ex.onclick = () => execute(p.id);
  }

  async function execute(id) {
    const preview = await api('/api/recovery/execute', { method: 'POST', body: { plan_id: id } });
    const pl = preview.plan || {};
    const ok = await confirmModal({
      title: 'Execute recovery plan', danger: true,
      warning: `Execute <b>${esc(pl.kind || '')}</b> on <b>${esc(pl.bucket || '')}</b>:
        ${fmtCount(pl.item_count || 0)} item(s), ${fmtBytes(pl.total_bytes || 0)}${pl.est_cost ? `, est. cost $${pl.est_cost.toFixed(2)}` : ''}.
        ${(pl.conflicts || []).length ? `<br><b style="color:var(--orange)">${pl.conflicts.length} conflict(s) will be skipped or may fail.</b>` : ''}`,
      okLabel: 'Execute' });
    if (!ok) return;
    const res = await api('/api/recovery/execute', { method: 'POST', body: { plan_id: id, confirm: true } });
    if (res.job_id) {
      toast('Recovery executing', 'Job ' + res.job_id, 'ok');
      watchJob(res.job_id, { onDone: () => { loadPlans(); openPlan(id); } });
    } else toast('Failed', S3X.errMsg(res), 'err');
  }

  $('#btn-new-plan').onclick = async () => {
    const opts = await S3X.bucketOptions('');
    S3X.modal({
      title: 'New recovery plan', wide: true,
      body: `
        <div class="form-row">
          <div class="field"><label>Bucket</label><select class="input" id="rp-bucket">${opts}</select></div>
          <div class="field"><label>Recovery kind</label><select class="input" id="rp-kind">
            <option value="glacier_restore">Restore archived objects (Glacier)</option>
            <option value="undelete">Undelete (remove delete markers)</option>
            <option value="restore_versions">Restore previous versions</option></select></div>
        </div>
        <div class="form-row" id="rp-glacier-opts">
          <div class="field"><label>Tier</label><select class="input" id="rp-tier">
            <option>Standard</option><option>Bulk</option><option>Expedited</option></select></div>
          <div class="field"><label>Days available</label><input class="input" id="rp-days" type="number" value="7"></div>
        </div>
        <div class="field"><label>Items (one per line: <span class="mono">key</span> or <span class="mono">key @ version_id</span>)</label>
          <textarea class="input" id="rp-items" rows="8" placeholder="archive/2023/data.bin
docs/report.pdf @ 3sL4kqtJlcpXro3fVBW0uZDkxlPMPU8k"></textarea>
          <div class="hint">Find delete markers and versions on the <a href="/versions">Version History</a> page; archived objects via Inventory (filter class GLACIER/DEEP_ARCHIVE).</div></div>`,
      onOk: async (root, close) => {
        const items = root.querySelector('#rp-items').value.split('\n').map(l => l.trim()).filter(Boolean).map(l => {
          const m = l.split(/\s*@\s*/);
          return { key: m[0], version_id: m[1] || undefined };
        });
        if (!items.length) { toast('No items', '', 'warn'); return; }
        const res = await api('/api/recovery/plan', { method: 'POST', body: {
          bucket: root.querySelector('#rp-bucket').value,
          kind: root.querySelector('#rp-kind').value, items,
          options: { tier: root.querySelector('#rp-tier').value, days: +root.querySelector('#rp-days').value } } });
        close();
        if (res.plan_id) {
          toast('Plan created', `${res.items_selected} item(s), ${res.conflicts.length} conflict(s)`, res.conflicts.length ? 'warn' : 'ok');
          loadPlans(); openPlan(res.plan_id);
        } else toast('Failed', S3X.errMsg(res), 'err');
      }
    });
  };

  window.addEventListener('s3x:refresh', loadPlans);
  loadPlans().then(() => { if (S3X_PAGE.plan) openPlan(S3X_PAGE.plan); });
})();
