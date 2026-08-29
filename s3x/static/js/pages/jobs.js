(function () {
  const { $, $$, api, esc, toast, fmtBytes, fmtCount, fmtDate, skeleton, emptyState, statusBadge, confirmModal } = S3X;

  function duration(j) {
    if (!j.started_at) return '—';
    const start = new Date(j.started_at.replace(' ', 'T') + 'Z');
    const end = j.finished_at ? new Date(j.finished_at.replace(' ', 'T') + 'Z') : new Date();
    const s = Math.max(0, (end - start) / 1000);
    if (s < 60) return Math.round(s) + 's';
    if (s < 3600) return Math.round(s / 60) + 'm';
    return (s / 3600).toFixed(1) + 'h';
  }

  async function load() {
    const q = new URLSearchParams({ limit: 100 });
    if ($('#j-status').value) q.set('status', $('#j-status').value);
    if ($('#j-kind').value) q.set('kind', $('#j-kind').value);
    const res = await api('/api/jobs?' + q);
    const items = res.items || [];
    const c = res.counts || {};
    $('#j-counts').textContent = `running ${c.running || 0} · queued ${c.queued || 0} · paused ${c.paused || 0} · failed ${c.failed || 0} · completed ${c.completed || 0}`;
    if (!items.length) { $('#j-list').innerHTML = emptyState('◔', 'No jobs', 'Background jobs appear here as you use S3X.'); return; }
    $('#j-list').innerHTML = `<div class="table-wrap"><table class="tbl"><thead><tr>
      <th>Job</th><th>Kind</th><th>Status</th><th>Progress</th><th>Items</th><th>Bytes</th><th>Started</th><th>Duration</th><th>Actions</th>
      </tr></thead><tbody>` +
      items.map(j => `<tr>
        <td><div class="cell-main">${esc(j.title)}</div><div class="cell-sub mono">${esc(j.id)}</div>
          ${j.error ? `<div class="cell-sub" style="color:var(--red)">${esc(j.error)}</div>` : ''}</td>
        <td><span class="badge outline">${esc(j.kind)}</span></td>
        <td>${statusBadge(j.status)}</td>
        <td style="min-width:130px">${S3X.jobProgressHtml(j)}</td>
        <td class="num">${fmtCount(j.done_items)} / ${fmtCount(j.total_items)}${j.failed_items ? ` <span style="color:var(--red)">(${j.failed_items} failed)</span>` : ''}</td>
        <td class="num">${fmtBytes(j.done_bytes)}</td>
        <td class="small">${fmtDate(j.started_at || j.created_at)}</td>
        <td class="small">${duration(j)}</td>
        <td style="white-space:nowrap">
          <button class="btn sm ghost" data-a="view" data-j="${esc(j.id)}">View</button>
          ${j.status === 'running' ? `<button class="btn sm" data-a="pause" data-j="${esc(j.id)}">⏸</button>
            <button class="btn sm danger" data-a="cancel" data-j="${esc(j.id)}">✕</button>` : ''}
          ${['paused', 'failed'].includes(j.status) ? `<button class="btn sm primary" data-a="retry" data-j="${esc(j.id)}">↻ Retry</button>` : ''}
          ${['completed', 'failed', 'cancelled', 'paused'].includes(j.status) ? `<button class="btn sm danger" data-a="delete" data-j="${esc(j.id)}">🗑</button>` : ''}
        </td></tr>`).join('') + '</tbody></table></div>';
    $$('#j-list [data-a]').forEach(b => b.onclick = () => act(b.dataset.a, b.dataset.j));
  }

  async function act(a, id) {
    if (a === 'view') { view(id); return; }
    if (a === 'delete') {
      const ok = await confirmModal({ title: 'Delete job record', warning: 'Remove this job and its local records (events, transfer items)? AWS resources are unaffected.', okLabel: 'Delete' });
      if (!ok) return;
      await api('/api/job/' + id, { method: 'DELETE' });
    } else {
      const r = await api(`/api/job/${id}/${a}`, { method: 'POST', body: {} });
      if (r.ok === false) toast('Not possible', S3X.errMsg(r), 'warn');
    }
    load();
  }

  async function view(id) {
    const [job, events] = await Promise.all([api('/api/job/' + id), api(`/api/job/${id}/events`)]);
    S3X.drawer({
      title: job.title || id,
      body: `
        <dl class="kv">
          <dt>Job ID</dt><dd class="mono">${esc(job.id)}</dd>
          <dt>Kind</dt><dd>${esc(job.kind)}</dd>
          <dt>Status</dt><dd>${statusBadge(job.status)}</dd>
          <dt>Created</dt><dd>${fmtDate(job.created_at)}</dd>
          <dt>Started</dt><dd>${fmtDate(job.started_at)}</dd>
          <dt>Finished</dt><dd>${fmtDate(job.finished_at)}</dd>
          <dt>Error</dt><dd>${job.error ? `<span style="color:var(--red)">${esc(job.error)}</span>` : '—'}</dd>
        </dl>
        <h3 class="card-title" style="margin-top:16px">Result</h3>
        <div class="code-block">${esc(JSON.stringify(job.result, null, 2))}</div>
        <h3 class="card-title" style="margin-top:16px">Event log</h3>
        <div class="code-block">${(events.events || []).map(e =>
          `[${esc(e.ts)}] ${esc(e.level)} ${esc(e.message)}`).join('\n') || '(no events)'}</div>`
    });
  }

  $('#j-status').onchange = load;
  $('#j-kind').onchange = load;
  $('#j-list').innerHTML = skeleton(6);
  window.addEventListener('s3x:refresh', load);
  load();
  setInterval(load, 4000);
  if (S3X_PAGE.job) view(S3X_PAGE.job);
})();
