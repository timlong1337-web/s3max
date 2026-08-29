(function () {
  const { $, api, toast, fmtBytes, fmtCount, esc, watchJob, emptyState } = S3X;

  async function load() {
    const [dash, buckets] = await Promise.all([api('/api/dashboard'), api('/api/buckets?limit=500')]);
    const s = dash.summary || {};
    $('#st-buckets').textContent = s.bucket_count ?? 0;
    $('#st-regions').textContent = (s.regions || []).length + ' region(s)';
    $('#st-objects').textContent = fmtCount(s.object_count);
    $('#st-storage').textContent = fmtBytes(s.total_bytes);
    $('#st-cost').innerHTML = dash.cost ? `$${Number(dash.cost.monthly_total).toLocaleString()} <span class="unit">/mo est.</span>` : '—';
    $('#st-jobs').textContent = (dash.jobs.running || 0) + (dash.jobs.queued || 0);
    $('#st-jobs-sub').textContent = `${dash.jobs.running || 0} running · ${dash.jobs.queued || 0} queued · ${dash.jobs.paused || 0} paused`;
    $('#st-failed').textContent = dash.jobs.failed || 0;

    // security
    if (dash.security) {
      Charts.gauge($('#sec-gauge'), dash.security.score || 0);
      const c = dash.security;
      $('#sec-counts').innerHTML = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'].map(sv => {
        const n = c[sv.toLowerCase()] || 0;
        return `<div style="display:flex;justify-content:space-between;padding:4px 0;border-bottom:1px solid var(--border)">
          <span class="badge sev-${sv}">${sv}</span><b>${n}</b></div>`;
      }).join('') + `<div class="small muted" style="margin-top:6px">scan ${S3X.fmtAgo(c.finished_at)}</div>`;
    } else {
      $('#sec-counts').innerHTML = emptyState('🛡', 'No scan yet', 'Run a security scan to populate findings.');
    }

    // coverage bars
    const cov = s.coverage || {};
    const covRows = [
      ['Versioning', cov.versioning], ['Encryption', cov.encryption],
      ['Public access blocked', cov.public_blocked], ['Object Lock', cov.object_lock],
      ['Replication', cov.replication], ['Lifecycle', cov.lifecycle], ['Logging', cov.logging],
    ];
    $('#coverage').innerHTML = covRows.map(([label, pct]) => `
      <div style="margin-bottom:10px">
        <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:3px">
          <span>${label}</span><span class="muted">${pct ?? 0}%</span></div>
        <div class="progress"><div class="bar ${pct >= 80 ? 'green' : ''}" style="width:${pct || 0}%"></div></div>
      </div>`).join('');

    const rows = buckets.items || [];
    // storage class chart (approximate: total per bucket, colored by risk)
    const top = rows.slice().sort((a, b) => (b.total_bytes || 0) - (a.total_bytes || 0)).slice(0, 8);
    Charts.hbars($('#bucket-chart'), top.map(b => ({
      label: b.name, value: b.total_bytes || 0, fmt: fmtBytes(b.total_bytes || 0)
    })), { mono: true, labelWidth: 170 });

    const risk = s.risk || {};
    Charts.donut($('#risk-chart'), [
      { label: 'CRITICAL', value: risk.CRITICAL || 0, color: 'var(--red)' },
      { label: 'HIGH', value: risk.HIGH || 0, color: 'var(--orange)' },
      { label: 'MEDIUM', value: risk.MEDIUM || 0, color: 'var(--yellow)' },
      { label: 'LOW', value: risk.LOW || 0, color: 'var(--green)' },
    ], { center: `<div><b style="font-size:20px">${s.bucket_count || 0}</b><div class="small muted">buckets</div></div>` });

    // encryption/storage distribution
    const encDist = {};
    rows.forEach(b => { const k = b.encryption_type || 'None'; encDist[k] = (encDist[k] || 0) + 1; });
    Charts.donut($('#class-chart'), Object.entries(encDist).map(([k, v]) => ({ label: k, value: v })),
      { center: `<div><b style="font-size:16px">${Object.keys(encDist).length}</b><div class="small muted">enc. types</div></div>` });

    $('#refreshed-note').textContent = s.refreshed_at ? `Discovery data refreshed ${S3X.fmtAgo(s.refreshed_at)}` :
      'No discovery data yet — run Refresh discovery.';
    if (!rows.length) {
      $('#dash-sub').innerHTML = 'No cached bucket data — click <b>Refresh discovery</b> to enumerate your S3 estate.';
    } else {
      const acc = dash.account || {};
      $('#dash-sub').textContent = `${acc.profile || ''} · ${acc.account_id || 'not connected'} · ${acc.region || ''}`;
    }
  }

  $('#btn-discover').onclick = async () => {
    const res = await api('/api/buckets/refresh', { method: 'POST', body: {} });
    if (res.job_id) {
      toast('Discovery started', 'Enumerating and enriching buckets…', 'ok');
      watchJob(res.job_id, { onDone: load });
    } else toast('Failed', S3X.errMsg(res), 'err');
  };
  $('#btn-scan').onclick = async () => {
    const res = await api('/api/security/scan', { method: 'POST', body: {} });
    if (res.job_id) {
      toast('Security scan started', 'Job ' + res.job_id, 'ok');
      watchJob(res.job_id, { onDone: load });
    } else toast('Failed', S3X.errMsg(res), 'err');
  };

  window.addEventListener('s3x:refresh', load);
  load();
})();
