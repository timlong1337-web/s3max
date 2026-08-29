(function () {
  const { $, api, esc, toast, fmtBytes, fmtDate, skeleton, emptyState, watchJob } = S3X;

  function renderResult(r, el) {
    el.innerHTML = `
      <div class="grid cols-3" style="gap:8px;margin-bottom:12px">
        <div><div class="stat-label">Avg latency</div><b>${r.latency_ms_avg} ms</b></div>
        <div><div class="stat-label">p50 / p95 / p99</div><b>${r.latency_ms_p50} / ${r.latency_ms_p95} / ${r.latency_ms_p99} ms</b></div>
        <div><div class="stat-label">Throughput</div><b>${r.throughput_mbps} Mbps</b></div>
        <div><div class="stat-label">Requests/sec</div><b>${r.requests_per_sec}</b></div>
        <div><div class="stat-label">Failures</div><b style="color:${r.failures ? 'var(--red)' : 'inherit'}">${r.failures}</b></div>
        <div><div class="stat-label">Config</div><b>${fmtBytes(r.object_size)} × ${r.object_count} @ c${r.concurrency}</b></div>
      </div>
      <div class="small muted">Latency distribution (PUT samples)</div>
      <div class="chart-box" id="lat-spark"></div>`;
    const samples = (r.put_samples || []).concat(r.get_samples || []);
    if (samples.length) Charts.sparkline(el.querySelector('#lat-spark'), samples, { height: 90 });
  }

  async function loadHistory() {
    const res = await api('/api/benchmarks');
    const items = res.items || [];
    if (items.length) renderResult({ ...items[0], put_samples: (items[0].samples || {}).put, get_samples: (items[0].samples || {}).get }, $('#b-latest'));
    else $('#b-latest').innerHTML = emptyState('⚡', 'No benchmarks yet', '');
    $('#b-history').innerHTML = items.length ? `<div class="table-wrap"><table class="tbl"><thead><tr>
      <th>When</th><th>Bucket</th><th>Region</th><th>Op</th><th>Size × Count</th><th>Conc</th>
      <th>Avg (ms)</th><th>p95</th><th>Mbps</th><th>Req/s</th><th>Fail</th></tr></thead><tbody>` +
      items.map(b => `<tr><td class="small">${fmtDate(b.created_at)}</td>
        <td>${esc(b.bucket)}</td><td class="mono small">${esc(b.region || '')}</td>
        <td><span class="badge outline">${esc(b.operation)}</span></td>
        <td>${fmtBytes(b.object_size)} × ${b.object_count}</td><td class="num">${b.concurrency}</td>
        <td class="num">${b.latency_ms_avg}</td><td class="num">${b.latency_ms_p95}</td>
        <td class="num">${b.throughput_mbps}</td><td class="num">${b.requests_per_sec}</td>
        <td class="num" style="color:${b.failures ? 'var(--red)' : 'inherit'}">${b.failures}</td></tr>`).join('') +
      '</tbody></table></div>' : emptyState('⚡', 'No benchmark history', '');
  }

  $('#b-run').onclick = async () => {
    const res = await api('/api/benchmark', { method: 'POST', body: {
      bucket: $('#b-bucket').value, operation: $('#b-op').value,
      object_size: +$('#b-size').value, object_count: +$('#b-count').value,
      concurrency: +$('#b-conc').value } });
    if (!res.job_id) { toast('Failed', S3X.errMsg(res), 'err'); return; }
    toast('Benchmark started', 'Job ' + res.job_id, 'ok');
    $('#b-live').innerHTML = skeleton(2);
    watchJob(res.job_id, {
      onUpdate: job => { $('#b-live').innerHTML = S3X.jobProgressHtml(job); },
      onDone: job => { $('#b-live').innerHTML = ''; if (job.result) renderResult(job.result, $('#b-latest')); loadHistory(); }
    });
  };

  (async function init() {
    $('#b-bucket').innerHTML = await S3X.bucketOptions('');
    loadHistory();
    window.addEventListener('s3x:refresh', loadHistory);
  })();
})();
