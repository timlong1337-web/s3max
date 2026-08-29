(function () {
  const { $, api, esc, toast, sevBadge, skeleton, errorState } = S3X;

  function renderAnalysis(a) {
    const flow = (a.graph || []).map(s => `
      <div style="margin-bottom:14px">
        <div class="small muted" style="margin-bottom:5px">${esc(s.sid)}</div>
        <div class="flow">
          <div class="flow-node"><span class="sub">Principal</span>${s.principals.slice(0, 3).map(esc).join('<br>') || '—'}</div>
          <span class="flow-arrow">→</span>
          <div class="flow-node"><span class="sub">Condition</span>${s.conditions.slice(0, 3).map(esc).join('<br>')}</div>
          <span class="flow-arrow">→</span>
          <div class="flow-node"><span class="sub">Action</span>${s.actions.slice(0, 4).map(esc).join('<br>')}${s.actions.length > 4 ? '<br>…' : ''}</div>
          <span class="flow-arrow">→</span>
          <div class="flow-node"><span class="sub">Resource</span>${s.resources.slice(0, 2).map(esc).join('<br>')}</div>
          <span class="flow-arrow">→</span>
          <div class="flow-node" style="border-color:${s.effect === 'Allow' ? 'var(--green)' : 'var(--red)'};color:${s.effect === 'Allow' ? 'var(--green)' : 'var(--red)'}">
            <span class="sub">Effect</span>${esc(s.effect)}</div>
        </div>
      </div>`).join('');
    $('#pa-result').innerHTML = `
      <div class="grid cols-4" style="margin-bottom:12px">
        <div class="card stat"><div class="stat-label">Statements</div><div class="stat-value sm">${a.stats.statements}</div></div>
        <div class="card stat"><div class="stat-label">Allow / Deny</div><div class="stat-value sm">${a.stats.allow} / ${a.stats.deny}</div></div>
        <div class="card stat"><div class="stat-label">Wildcard principals</div><div class="stat-value sm" style="color:${a.stats.wildcard_principals ? 'var(--red)' : 'inherit'}">${a.stats.wildcard_principals}</div></div>
        <div class="card stat"><div class="stat-label">Findings</div><div class="stat-value sm">${a.findings.length}</div></div>
      </div>
      ${a.findings.map(f => `<div class="${['CRITICAL', 'HIGH'].includes(f.severity) ? 'danger-box' : 'warn-box'}">
        ${sevBadge(f.severity)} <span class="badge outline">${esc(f.confidence)}</span> <b>${esc(f.title)}</b>
        <div class="small" style="margin-top:4px">${esc(f.description)}</div>
        <div class="small" style="margin-top:3px"><i>↳ ${esc(f.remediation)}</i></div></div>`).join('')}
      <div class="card" style="margin-top:12px"><h3 class="card-title">Statement flow</h3>${flow || '<div class="empty-min">No statements parsed</div>'}</div>`;
  }

  $('#pa-analyze').onclick = async () => {
    const text = $('#pa-input').value.trim();
    if (!text) { toast('Paste a policy first', '', 'warn'); return; }
    $('#pa-result').innerHTML = skeleton(4);
    const res = await api('/api/policy/analyze', { method: 'POST', body: { policy: text } });
    if (res.error) { $('#pa-result').innerHTML = errorState(res); return; }
    renderAnalysis(res);
  };
  $('#pa-clear').onclick = () => { $('#pa-input').value = ''; $('#pa-result').innerHTML = ''; };

  $('#ex-run').onclick = async () => {
    const text = $('#pa-input').value.trim();
    if (!text) { toast('Paste or load a policy first', '', 'warn'); return; }
    const res = await api('/api/policy/explain', { method: 'POST', body: {
      policy: text, principal: $('#ex-principal').value,
      action: $('#ex-action').value, resource: $('#ex-resource').value } });
    if (res.error) { $('#ex-result').innerHTML = errorState(res); return; }
    const colors = { ALLOWED: 'green', ALLOWED_IF_CONDITIONS: 'yellow', DENIED: 'red', NOT_ALLOWED_HERE: 'outline' };
    $('#ex-result').innerHTML = `
      <div><span class="badge ${colors[res.verdict] || 'outline'}" style="font-size:13px">${esc(res.verdict.replace(/_/g, ' '))}</span></div>
      <div class="small" style="margin-top:8px">${esc(res.reason)}</div>
      ${(res.matching_allows || []).length ? `<div class="small" style="margin-top:8px"><b>Matching allows:</b> ${res.matching_allows.map(m => esc(m.sid)).join(', ')}</div>` : ''}
      ${(res.matching_denies || []).length ? `<div class="small" style="margin-top:4px;color:var(--red)"><b>Matching denies:</b> ${res.matching_denies.map(m => esc(m.sid)).join(', ')}</div>` : ''}
      <div class="info-box" style="margin-top:10px">${esc(res.caveat)}</div>`;
  };

  (async function init() {
    const sel = $('#pa-bucket');
    sel.insertAdjacentHTML('beforeend', await S3X.bucketOptions(''));
    sel.value = '';
    sel.onchange = async () => {
      if (!sel.value) return;
      const res = await api(`/api/bucket/${encodeURIComponent(sel.value)}/policy`);
      if (res.ok && res.data) {
        $('#pa-input').value = JSON.stringify(res.data, null, 2);
        $('#ex-resource').value = `arn:aws:s3:::${sel.value}/*`;
        if (res.analysis) renderAnalysis(res.analysis);
      } else if (res.unconfigured) {
        toast('No policy', `${sel.value} has no bucket policy`, 'warn');
      } else toast('Failed', S3X.errMsg(res), 'err');
    };
    if (S3X_PAGE.bucket) { sel.value = S3X_PAGE.bucket; sel.onchange(); }
  })();
})();
