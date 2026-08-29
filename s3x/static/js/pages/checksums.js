(function () {
  const { $, api, esc, toast, skeleton, emptyState, statusBadge, watchJob } = S3X;

  function badge(status) {
    return { verified: '<span class="badge green">Verified</span>',
      mismatch: '<span class="badge red">Mismatch</span>',
      unavailable: '<span class="badge outline">Unavailable</span>' }[status] ||
      `<span class="badge yellow">${esc(status || 'pending')}</span>`;
  }

  async function loadRecent() {
    const res = await api('/api/jobs?kind=checksum&limit=10');
    const jobs = (res.items || []).filter(j => j.result);
    if (!jobs.length) {
      $('#ck-results').innerHTML = emptyState('#', 'No verifications yet', 'Results appear here with per-algorithm verdicts.');
      return;
    }
    $('#ck-results').innerHTML = jobs.map(j => renderJob(j)).join('');
  }

  function renderJob(j) {
    const items = (j.result && j.result.items) || [];
    return `<div style="margin-bottom:14px">
      <div class="small muted" style="margin-bottom:6px">${esc(j.title)} · ${statusBadge(j.status)} · <span class="mono">${esc(j.id)}</span></div>
      <div class="table-wrap"><table class="tbl"><thead><tr>
        <th>Object</th><th>Overall</th><th>ETag</th><th>CRC32</th><th>CRC32C</th><th>CRC64NVME</th><th>SHA1</th><th>SHA256</th></tr></thead><tbody>` +
      items.map(it => {
        const d = it.detail || {};
        const cell = a => d[a] ? `<span class="tooltip" data-tip="local: ${esc(d[a].local || '—')} / s3: ${esc(d[a].remote || '—')}">${badge(d[a].status)}</span>` : '—';
        return `<tr><td class="mono small">${esc(it.bucket)}/${esc(it.key)}</td>
          <td>${badge(it.overall)}</td>
          <td>${cell('ETAG')}</td><td>${cell('CRC32')}</td><td>${cell('CRC32C')}</td>
          <td>${cell('CRC64NVME')}</td><td>${cell('SHA1')}</td><td>${cell('SHA256')}</td></tr>`;
      }).join('') + '</tbody></table></div></div>';
  }

  $('#ck-run').onclick = async () => {
    const bucket = $('#ck-bucket').value;
    const keys = $('#ck-keys').value.split('\n').map(l => l.trim()).filter(Boolean);
    if (!bucket || !keys.length) { toast('Bucket and at least one key required', '', 'warn'); return; }
    const res = await api('/api/checksum/verify', { method: 'POST', body: {
      items: keys.map(k => ({ bucket, key: k })), max_bytes: +$('#ck-cap').value } });
    if (!res.job_id) { toast('Failed', S3X.errMsg(res), 'err'); return; }
    toast('Verification started', `${keys.length} object(s)`, 'ok');
    $('#ck-results').innerHTML = skeleton(3);
    watchJob(res.job_id, { onDone: loadRecent });
  };

  (async function init() {
    $('#ck-bucket').innerHTML = await S3X.bucketOptions(S3X_PAGE.bucket || '');
    if (S3X_PAGE.bucket) $('#ck-bucket').value = S3X_PAGE.bucket;
    if (S3X_PAGE.key) $('#ck-keys').value = S3X_PAGE.key;
    loadRecent();
    window.addEventListener('s3x:refresh', loadRecent);
  })();
})();
