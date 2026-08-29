(function () {
  const { $, $$, api, esc, toast, fmtBytes, fmtCount, skeleton, emptyState, statusBadge, confirmModal } = S3X;

  function spec() {
    return {
      src_bucket: $('#mg-src').value, src_prefix: $('#mg-src-prefix').value,
      dst_bucket: $('#mg-dst').value, dst_prefix: $('#mg-dst-prefix').value,
      regex: $('#mg-regex').value || undefined, wildcard: $('#mg-wild').value || undefined,
      min_size: $('#mg-min').value || undefined, max_size: $('#mg-max').value || undefined,
      modified_after: $('#mg-after').value || undefined, modified_before: $('#mg-before').value || undefined,
      incremental: $('#mg-incr').checked, verify: $('#mg-verify').checked,
    };
  }

  $('#mg-preview').onclick = async () => {
    const s = spec();
    if (!s.src_bucket || !s.dst_bucket) { toast('Pick source and destination', '', 'warn'); return; }
    $('#mg-preview-out').innerHTML = skeleton(4);
    const res = await api('/api/migration/preview', { method: 'POST', body: { spec: s } });
    if (res.error) { $('#mg-preview-out').innerHTML = `<div class="danger-box">${esc(S3X.errMsg(res))}</div>`; return; }
    $('#mg-preview-out').innerHTML = `
      <div class="grid cols-3" style="gap:8px;margin-bottom:10px">
        <div><div class="stat-label">Matched (scanned)</div><b>${fmtCount(res.scanned)}</b></div>
        <div><div class="stat-label">Bytes</div><b>${fmtBytes(res.bytes)}</b></div>
        <div><div class="stat-label">Scan</div><b>${res.truncated ? 'capped' : 'complete'}</b></div>
      </div>
      <div class="info-box small">${esc(res.note)}</div>
      <div class="table-wrap" style="max-height:260px;overflow-y:auto"><table class="tbl"><thead>
        <tr><th>Source key</th><th>→ Destination key</th><th>Size</th></tr></thead><tbody>` +
      (res.sample || []).map(it => `<tr><td class="mono small">${esc(it.src_key)}</td>
        <td class="mono small">${esc(it.dst_key)}</td><td class="num">${fmtBytes(it.size)}</td></tr>`).join('') +
      '</tbody></table></div>';
    $('#mg-launch').disabled = false;
  };

  $('#mg-launch').onclick = async () => {
    const s = spec();
    const ok = await confirmModal({
      title: 'Launch migration', danger: false,
      warning: `Copy objects from <b>${esc(s.src_bucket)}/${esc(s.src_prefix || '')}</b> to
        <b>${esc(s.dst_bucket)}/${esc(s.dst_prefix || '')}</b>? The job is resumable and can be paused or cancelled.`,
      okLabel: 'Launch' });
    if (!ok) return;
    const res = await api('/api/migration', { method: 'POST', body: { spec: s, confirm: true } });
    if (res.job_id) { toast('Migration launched', 'Job ' + res.job_id, 'ok'); loadJobs(); }
    else toast('Failed', S3X.errMsg(res), 'err');
  };

  async function loadJobs() {
    const res = await api('/api/jobs?kind=migration');
    const items = res.items || [];
    $('#mg-jobs').innerHTML = items.length ? `<div class="table-wrap"><table class="tbl"><thead><tr>
      <th>Job</th><th>Status</th><th>Progress</th><th>Objects</th><th>Bytes</th><th>Actions</th></tr></thead><tbody>` +
      items.map(j => `<tr>
        <td><div class="cell-main">${esc(j.title)}</div><div class="cell-sub mono">${esc(j.id)}</div></td>
        <td>${statusBadge(j.status)}</td>
        <td style="min-width:140px">${S3X.jobProgressHtml(j)}</td>
        <td class="num">${fmtCount(j.done_items)} / ${fmtCount(j.total_items)}</td>
        <td class="num">${fmtBytes(j.done_bytes)}</td>
        <td style="white-space:nowrap">
          ${j.status === 'running' ? `<button class="btn sm" data-a="pause" data-j="${esc(j.id)}">⏸</button>
            <button class="btn sm danger" data-a="cancel" data-j="${esc(j.id)}">✕</button>` : ''}
          ${['paused', 'failed'].includes(j.status) ? `<button class="btn sm primary" data-a="resume" data-j="${esc(j.id)}">▶ Resume</button>` : ''}
          <a class="btn sm ghost" href="/transfers">Live view</a>
        </td></tr>`).join('') + '</tbody></table></div>'
      : emptyState('⇄', 'No migrations yet', 'Plan one above — preview first, then launch.');
    $$('#mg-jobs [data-a]').forEach(b => b.onclick = async () => {
      await api(`/api/job/${b.dataset.j}/${b.dataset.a}`, { method: 'POST', body: {} });
      loadJobs();
    });
  }

  (async function init() {
    const opts = await S3X.bucketOptions('');
    $('#mg-src').innerHTML = opts;
    $('#mg-dst').innerHTML = opts;
    loadJobs();
    setInterval(loadJobs, 4000);
    window.addEventListener('s3x:refresh', loadJobs);
  })();
})();
