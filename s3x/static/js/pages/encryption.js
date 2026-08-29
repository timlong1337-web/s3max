(function () {
  const { $, api, esc, toast, fmtBytes, emptyState } = S3X;

  async function load() {
    const res = await api('/api/encryption/overview');
    $('#e-cov').textContent = (res.coverage_pct ?? 0) + '%';
    $('#e-kms').textContent = res.sse_kms_buckets ?? 0;
    $('#e-s3').textContent = res.sse_s3_buckets ?? 0;
    $('#e-bad').textContent = (res.non_compliant_buckets || []).length;

    Charts.donut($('#enc-chart'), Object.entries(res.distribution || {}).map(([k, v]) => ({
      label: k, value: v,
      color: k === 'None' ? 'var(--orange)' : k === 'Unknown' ? 'var(--muted)' :
        String(k).includes('kms') ? 'var(--accent)' : 'var(--green)'
    })), { center: `<div><b style="font-size:18px">${res.bucket_count || 0}</b><div class="small muted">buckets</div></div>` });

    const kms = res.kms_key_distribution || [];
    $('#kms-list').innerHTML = kms.length ? kms.map(k => `
      <div style="display:flex;justify-content:space-between;padding:7px 0;border-bottom:1px solid var(--border)">
        <span class="mono small">${esc(k.key)}</span><span class="badge accent">${k.buckets} bucket(s)</span></div>`).join('')
      : '<div class="empty-min">No customer KMS keys in use</div>';

    const bad = res.non_compliant_buckets || [];
    $('#bad-list').innerHTML = bad.length ? `<div class="table-wrap"><table class="tbl">
      <thead><tr><th>Bucket</th><th>Region</th><th>State</th><th>Reason</th><th></th></tr></thead><tbody>` +
      bad.map(b => `<tr><td class="cell-main">${esc(b.bucket)}</td><td class="mono">${esc(b.region || '')}</td>
        <td><span class="badge orange">${esc(b.encryption)}</span></td><td class="small">${esc(b.reason)}</td>
        <td><a class="btn sm" href="/bucket/${encodeURIComponent(b.bucket)}?tab=encryption">Inspect</a></td></tr>`).join('') +
      '</tbody></table></div>' : emptyState('🔒', 'All buckets have default encryption', '');

    const runs = await api('/api/inventory/runs');
    $('#re-run').innerHTML = (runs.items || []).filter(r => r.status === 'completed')
      .map(r => `<option value="${esc(r.id)}">${esc(r.bucket)} — ${esc(r.id)}</option>`).join('') ||
      '<option value="">No completed inventory runs</option>';
  }

  $('#re-plan').onclick = async () => {
    const runId = $('#re-run').value;
    if (!runId) { toast('Run an inventory scan first', '', 'warn'); return; }
    const runs = await api('/api/inventory/runs');
    const run = (runs.items || []).find(r => r.id === runId);
    const res = await api('/api/encryption/reencrypt-plan', { method: 'POST', body: {
      run_id: runId, bucket: run ? run.bucket : '', target: $('#re-target').value, kms_key: $('#re-key').value } });
    if (res.error) { toast('Failed', S3X.errMsg(res), 'err'); return; }
    $('#re-result').innerHTML = `
      <div class="info-box"><b>Dry run.</b> ${res.objects.toLocaleString()} object(s), ${fmtBytes(res.bytes)} would be rewritten
      to ${esc(res.target_encryption)}${res.kms_key ? ' with key ' + esc(res.kms_key) : ''}.
      ${res.archived_objects_requiring_restore ? `<br><b style="color:var(--orange)">${res.archived_objects_requiring_restore} archived object(s) must be restored first.</b>` : ''}</div>
      ${res.warnings.map(w => `<div class="warn-box small">${esc(w)}</div>`).join('')}
      <div class="small muted">To execute, use the Migration Center with the same bucket as source and destination — the transfer engine applies encryption on copy.</div>`;
  };

  window.addEventListener('s3x:refresh', load);
  load();
})();
