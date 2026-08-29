(function () {
  const { $, $$, api, esc, toast, fmtDate, emptyState, confirmModal } = S3X;

  async function load() {
    const res = await api('/api/reports');
    const items = res.items || [];
    $('#rpt-list').innerHTML = items.length ? `<div class="table-wrap"><table class="tbl"><thead><tr>
      <th>Report</th><th>Kind</th><th>Format</th><th>Created</th><th>Summary</th><th></th></tr></thead><tbody>` +
      items.map(r => `<tr>
        <td class="cell-main">${esc(r.title)}</td>
        <td><span class="badge accent">${esc(r.kind)}</span></td>
        <td><span class="badge outline">${esc(r.format.toUpperCase())}</span></td>
        <td class="small">${fmtDate(r.created_at)}</td>
        <td class="small muted">${esc(JSON.stringify(r.summary || {}).slice(0, 70))}</td>
        <td style="white-space:nowrap">
          <a class="btn sm" target="_blank" href="/api/report/${esc(r.id)}/download">View</a>
          <a class="btn sm ghost" href="/api/report/${esc(r.id)}/download?dl=1">⇩</a>
          <button class="btn sm danger" data-del="${esc(r.id)}">✕</button></td></tr>`).join('') +
      '</tbody></table></div>' :
      emptyState('▤', 'No reports yet', 'Generate a security, inventory or cost report.');
    $$('#rpt-list [data-del]').forEach(b => b.onclick = async () => {
      const ok = await confirmModal({ title: 'Delete report', warning: 'Remove this report file and record?', okLabel: 'Delete' });
      if (!ok) return;
      await api('/api/report/' + b.dataset.del, { method: 'DELETE' });
      load();
    });
  }

  async function loadAudit() {
    const res = await api('/api/audit?limit=50');
    const items = res.items || [];
    $('#audit-list').innerHTML = items.length ? `<div class="table-wrap"><table class="tbl"><thead><tr>
      <th>Time</th><th>User</th><th>Profile</th><th>Account</th><th>Operation</th><th>Resource</th><th>Result</th><th>Op ID</th></tr></thead><tbody>` +
      items.map(a => `<tr><td class="small">${fmtDate(a.ts)}</td><td>${esc(a.app_user || '')}</td>
        <td class="mono small">${esc(a.profile || '')}</td><td class="mono small">${esc(a.account_id || '—')}</td>
        <td><span class="badge outline">${esc(a.operation)}</span></td>
        <td class="mono small">${esc(a.resource || '')}</td>
        <td>${a.result === 'ok' ? '<span class="badge green">ok</span>' : `<span class="badge red">${esc(a.result || '')}</span>`}</td>
        <td class="mono small">${esc(a.operation_id || '')}</td></tr>`).join('') + '</tbody></table></div>'
      : emptyState('§', 'No audit entries', 'Operations are recorded here as you use S3X.');
  }

  $('#btn-generate').onclick = async () => {
    const runs = await api('/api/inventory/runs');
    const runOpts = (runs.items || []).filter(r => r.status === 'completed')
      .map(r => `<option value="${esc(r.id)}">${esc(r.bucket)} — ${esc(r.id)}</option>`).join('');
    S3X.modal({
      title: 'Generate report',
      body: `<div class="field"><label>Kind</label><select class="input" id="g-kind">
          <option value="security">Security audit</option>
          <option value="inventory">Inventory</option>
          <option value="cost">Cost estimate</option></select></div>
        <div class="field hidden" id="g-run-wrap"><label>Inventory run</label>
          <select class="input" id="g-run">${runOpts || '<option value="">No completed runs</option>'}</select></div>
        <div class="field"><label>Format</label><select class="input" id="g-fmt">
          <option value="html">HTML</option><option value="md">Markdown</option>
          <option value="csv">CSV</option><option value="json">JSON</option></select></div>`,
      onOpen: root => {
        root.querySelector('#g-kind').onchange = e =>
          root.querySelector('#g-run-wrap').classList.toggle('hidden', e.target.value !== 'inventory');
      },
      onOk: async (root, close) => {
        const kind = root.querySelector('#g-kind').value;
        const res = await api('/api/reports/generate', { method: 'POST', body: {
          kind, format: root.querySelector('#g-fmt').value,
          run_id: root.querySelector('#g-run').value || undefined } });
        close();
        if (res.ok) { toast('Report generated', '', 'ok'); load(); window.open(`/api/report/${res.report_id}/download`, '_blank'); }
        else toast('Failed', S3X.errMsg(res), 'err');
      }
    });
  };

  window.addEventListener('s3x:refresh', () => { load(); loadAudit(); });
  load(); loadAudit();
})();
