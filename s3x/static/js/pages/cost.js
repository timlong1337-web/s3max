(function () {
  const { $, api, esc, toast, fmtBytes, fmtCount, emptyState } = S3X;

  async function load() {
    const res = await api('/api/cost/overview');
    const cur = res.currency || 'USD';
    $('#c-total').textContent = `$${Number(res.monthly_total || 0).toLocaleString()}`;
    $('#c-year').textContent = `$${Number((res.monthly_total || 0) * 12).toLocaleString()}`;
    $('#c-buckets').textContent = (res.buckets || []).length;
    $('#cost-note').innerHTML = `Estimates computed from the pricing model (as of <b>${esc(res.pricing_as_of || '?')}</b>, ${esc(cur)}). ${esc(res.note || '')}`;

    const top = (res.buckets || []).slice(0, 10);
    Charts.hbars($('#c-chart'), top.map(b => ({
      label: b.bucket, value: b.monthly_cost, fmt: '$' + b.monthly_cost })), { mono: true, labelWidth: 170 });

    $('#c-recs').innerHTML = (res.recommendations || []).map(r => `
      <div style="padding:9px 0;border-bottom:1px solid var(--border)">
        <b>${esc(r.title)}</b><div class="small muted" style="margin-top:3px">${esc(r.detail)}</div>
        ${(r.buckets || []).map(b => `<a class="badge outline" style="margin:3px" href="/bucket/${encodeURIComponent(b)}?tab=cost">${esc(b)}</a>`).join('')}
      </div>`).join('') || emptyState('✓', 'No recommendations', 'Run inventory scans for object-level savings analysis.');

    $('#c-table').innerHTML = `<div class="table-wrap"><table class="tbl"><thead><tr>
      <th>Bucket</th><th>Region</th><th>Objects</th><th>Storage</th><th>Lifecycle rules</th><th>Est. monthly (${esc(cur)})</th></tr></thead><tbody>` +
      (res.buckets || []).map(b => `<tr>
        <td class="cell-main"><a href="/bucket/${encodeURIComponent(b.bucket)}?tab=cost">${esc(b.bucket)}</a></td>
        <td class="mono">${esc(b.region || '')}</td>
        <td class="num">${fmtCount(b.objects)}</td><td class="num">${fmtBytes(b.bytes)}</td>
        <td class="num">${b.lifecycle_rules || 0}</td>
        <td class="num">$${b.monthly_cost}</td></tr>`).join('') + '</tbody></table></div>';
  }

  $('#btn-cost-report').onclick = async () => {
    const r = await api('/api/reports/generate', { method: 'POST', body: { kind: 'cost', format: 'html' } });
    if (r.ok) window.open(`/api/report/${r.report_id}/download`, '_blank');
    else toast('Failed', S3X.errMsg(r), 'err');
  };

  window.addEventListener('s3x:refresh', load);
  load();
})();
