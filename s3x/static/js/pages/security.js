(function () {
  const { $, $$, api, esc, toast, skeleton, emptyState, sevBadge, watchJob } = S3X;

  async function load() {
    const q = new URLSearchParams({ limit: 500 });
    if (S3X_PAGE.scan) q.set('scan', S3X_PAGE.scan);
    if ($('#f-sev').value) q.set('severity', $('#f-sev').value);
    if ($('#f-q').value) q.set('q', $('#f-q').value);
    const [summary, res] = await Promise.all([
      api('/api/security/summary'), api('/api/security/findings?' + q)]);

    const scan = summary.scan;
    if (scan) {
      Charts.gauge($('#sec-gauge'), scan.score || 0);
      $('#scan-meta').innerHTML = `${scan.buckets_scanned} buckets audited<br>${S3X.fmtAgo(scan.finished_at)} · <span class="mono">${esc(scan.id)}</span>`;
      $('#c-CRITICAL').textContent = scan.critical;
      $('#c-HIGH').textContent = scan.high;
      $('#c-MEDIUM').textContent = scan.medium;
      $('#c-LOW').textContent = `${scan.low} / ${scan.info}`;
    } else {
      Charts.gauge($('#sec-gauge'), 0);
      $('#scan-meta').textContent = 'No scan yet';
    }

    const items = res.items || [];
    $('#f-count').textContent = `${items.length} finding(s) shown`;
    if (!items.length) {
      $('#findings').innerHTML = emptyState('🛡', scan ? 'No findings match' : 'No security scan yet',
        scan ? 'Adjust filters.' : 'Run a scan — S3X audits BPA, policies, ACLs, encryption, versioning, logging, Object Lock, lifecycle and website hosting.');
      return;
    }
    // group by resource
    const byRes = {};
    items.forEach(f => (byRes[f.resource] = byRes[f.resource] || []).push(f));
    $('#findings').innerHTML = Object.entries(byRes).map(([resource, fs]) => `
      <div class="card" style="margin-bottom:12px">
        <h3 class="card-title" style="text-transform:none;letter-spacing:0">
          <a href="/bucket/${encodeURIComponent(resource)}" class="mono">${esc(resource)}</a>
          <span class="spacer"></span>
          ${['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO'].map(s => {
            const n = fs.filter(f => f.severity === s).length;
            return n ? `<span class="badge sev-${s}">${s} ${n}</span>` : '';
          }).join(' ')}
        </h3>
        ${fs.map(f => `
          <div style="padding:10px 0;border-top:1px solid var(--border)">
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
              ${sevBadge(f.severity)}
              <span class="badge outline">${esc(f.confidence)}</span>
              <b>${esc(f.title)}</b>
              <span class="mono small muted">${esc(f.rule_id)}</span>
              <span class="spacer" style="flex:1"></span>
              <button class="btn sm ghost" data-fid="${esc(f.id)}">Evidence</button>
            </div>
            <div class="small" style="margin-top:5px;color:var(--text-2)">${esc(f.description || '')}</div>
            <div class="small" style="margin-top:4px"><i>↳ Remediation: ${esc(f.remediation || '')}</i></div>
            <div class="code-block hidden" id="ev-${esc(f.id)}" style="margin-top:8px">${esc(JSON.stringify(f.evidence, null, 2))}</div>
          </div>`).join('')}
      </div>`).join('');
    $$('#findings [data-fid]').forEach(b => b.onclick = () => {
      $('#ev-' + b.dataset.fid).classList.toggle('hidden');
    });
  }

  $('#btn-scan').onclick = async () => {
    const res = await api('/api/security/scan', { method: 'POST', body: {} });
    if (!res.job_id) { toast('Failed', S3X.errMsg(res), 'err'); return; }
    toast('Security scan started', 'Auditing all cached buckets…', 'ok');
    watchJob(res.job_id, { onDone: load });
  };
  $('#btn-report').onclick = async () => {
    const res = await api('/api/reports/generate', { method: 'POST', body: { kind: 'security', format: 'html' } });
    if (res.ok) {
      toast('Report generated', '', 'ok');
      window.open(`/api/report/${res.report_id}/download`, '_blank');
    } else toast('Failed', S3X.errMsg(res), 'err');
  };
  $('#f-sev').onchange = load;
  $('#f-q').addEventListener('input', () => { clearTimeout(window.__sq); window.__sq = setTimeout(load, 300); });
  if (S3X_PAGE.q) $('#f-q').value = S3X_PAGE.q;

  $('#findings').innerHTML = skeleton(6);
  window.addEventListener('s3x:refresh', load);
  load();
})();
