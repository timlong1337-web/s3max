(function () {
  const { $, $$, api, esc, toast, fmtBytes, fmtCount, skeleton, emptyState, errorState, statusBadge, sevBadge, watchJob } = S3X;
  const bucket = S3X_PAGE.bucket;
  let detail = null;
  const loaded = {};

  /* ---- helpers ---- */
  function checkVal(check, render) {
    if (!check) return '<span class="muted">—</span>';
    if (!check.ok) {
      const e = check.error || {};
      if (e.permission_required) return '<span class="perm-required">⚠ Permission Required</span>';
      if (e.unsupported) return '<span class="unsupported">Unsupported by this bucket</span>';
      return `<span class="badge red">${esc(e.code || 'Error')}</span>`;
    }
    if (check.unconfigured || check.data == null) return '<span class="badge outline">Not configured</span>';
    return render(check.data);
  }
  function kv(pairs) {
    return '<dl class="kv">' + pairs.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join('') + '</dl>';
  }
  function codeBlock(obj) {
    return `<div class="code-block">${esc(JSON.stringify(obj, null, 2))}</div>`;
  }

  /* ---- tab infra ---- */
  function activate(tab) {
    $$('.tab', $('#bd-tabs')).forEach(t => t.classList.toggle('active', t.dataset.tab === tab));
    $$('.tab-panel').forEach(p => p.classList.toggle('active', p.id === 'panel-' + tab));
    history.replaceState(null, '', `/bucket/${encodeURIComponent(bucket)}?tab=${tab}`);
    if (!loaded[tab]) { loaded[tab] = true; loaders[tab](); }
  }
  $$('#bd-tabs .tab').forEach(t => t.onclick = () => activate(t.dataset.tab));

  /* ---- loaders per tab ---- */
  const loaders = {
    async overview() {
      const p = $('#panel-overview');
      p.innerHTML = skeleton(6);
      detail = detail || await api(`/api/bucket/${encodeURIComponent(bucket)}`);
      const c = detail.checks || {};
      const metrics = await api(`/api/bucket/${encodeURIComponent(bucket)}/metrics`);
      const m = metrics.ok ? metrics.data : null;
      $('#bd-sub').textContent = `${detail.region || ''}` + (m ? ` · ${fmtCount(m.object_count)} objects · ${fmtBytes(m.total_bytes)}` : '');
      p.innerHTML = `
        <div class="grid cols-4">
          <div class="card stat"><div class="stat-label">Region</div><div class="stat-value sm mono">${esc(detail.region || '—')}</div></div>
          <div class="card stat"><div class="stat-label">Objects</div><div class="stat-value sm">${m ? fmtCount(m.object_count) : '—'}</div><div class="stat-sub">CloudWatch daily metric</div></div>
          <div class="card stat"><div class="stat-label">Storage</div><div class="stat-value sm">${m ? fmtBytes(m.total_bytes) : '—'}</div></div>
          <div class="card stat"><div class="stat-label">Versioning</div><div class="stat-value sm" style="font-size:15px">${checkVal(c.versioning, d => statusBadge(d.status))}</div></div>
        </div>
        <div class="grid cols-2" style="margin-top:14px">
          <div class="card"><h3 class="card-title">Protection & Access</h3>${kv([
            ['Block Public Access', checkVal(c.public_access_block, d => Object.values(d).every(Boolean)
              ? '<span class="badge green">Fully blocked</span>'
              : `<span class="badge yellow">Partial</span> <span class="small muted">${Object.entries(d).filter(([, v]) => !v).map(([k]) => k).join(', ')} off</span>`)],
            ['Policy is public', checkVal(c.policy_status, d => d.is_public ? '<span class="badge red">PUBLIC</span>' : '<span class="badge green">Not public</span>')],
            ['Object Ownership', checkVal(c.ownership, d => `<span class="badge ${d.object_ownership === 'BucketOwnerEnforced' ? 'green' : 'yellow'}">${esc(d.object_ownership || 'Not set')}</span>`)],
            ['Encryption', checkVal(c.encryption, d => `<span class="badge ${String(d.sse_algorithm).includes('kms') ? 'accent' : 'green'}">${esc(d.sse_algorithm)}</span>` + (d.bucket_key_enabled ? ' <span class="badge outline">Bucket Key</span>' : ''))],
            ['Object Lock', checkVal(c.object_lock, d => d.enabled ? `<span class="badge green">Enabled</span> ${esc(d.default_mode || '')} ${d.default_days ? d.default_days + 'd' : ''}` : '<span class="badge outline">Disabled</span>')],
            ['MFA Delete', checkVal(c.versioning, d => statusBadge(d.mfa_delete || 'Disabled'))],
          ])}</div>
          <div class="card"><h3 class="card-title">Operations</h3>${kv([
            ['Server access logging', checkVal(c.logging, d => d.enabled ? `<span class="badge green">On</span> → ${esc(d.target_bucket)}/${esc(d.target_prefix || '')}` : '<span class="badge outline">Off</span>')],
            ['Static website', checkVal(c.website, d => '<span class="badge orange">Enabled</span>')],
            ['Transfer acceleration', checkVal(c.accelerate, d => statusBadge(d.status))],
            ['Requester pays', checkVal(c.request_payment, d => d.payer === 'Requester' ? '<span class="badge yellow">Requester</span>' : '<span class="badge outline">Bucket owner</span>')],
            ['CORS rules', checkVal(c.cors, d => `<span class="badge blue">${d.length} rule(s)</span>`)],
          ])}</div>
        </div>
        <div class="card" style="margin-top:14px"><h3 class="card-title">Storage by class</h3><div class="chart-box" id="ov-class-chart"></div></div>`;
      if (m && m.by_class && Object.keys(m.by_class).length) {
        Charts.donut($('#ov-class-chart'), Object.entries(m.by_class).map(([k, v]) => ({
          label: k, value: v, fmt: fmtBytes(v) })),
          { center: `<div><b>${fmtBytes(m.total_bytes)}</b></div>` });
      } else {
        $('#ov-class-chart').innerHTML = emptyState('📊', 'No storage metrics',
          metrics.ok ? 'CloudWatch has no data yet for this bucket (new or empty bucket).' : S3X.errMsg(metrics));
      }
    },

    async security() {
      const p = $('#panel-security');
      p.innerHTML = skeleton(5);
      const res = await api(`/api/security/findings?resource=${encodeURIComponent(bucket)}&limit=200`);
      const items = res.items || [];
      if (!res.scan) { p.innerHTML = emptyState('🛡', 'No security scan yet', 'Run a scan from the Security Center.'); return; }
      if (!items.length) { p.innerHTML = emptyState('✅', 'No findings for this bucket', `Scan ${esc(res.scan)}`); return; }
      p.innerHTML = `<div class="table-wrap"><table class="tbl"><thead><tr>
        <th>Severity</th><th>Confidence</th><th>Finding</th><th>Rule</th></tr></thead><tbody>` +
        items.map(f => `<tr><td>${sevBadge(f.severity)}</td><td><span class="badge outline">${esc(f.confidence)}</span></td>
          <td><div class="cell-main">${esc(f.title)}</div><div class="cell-sub">${esc(f.description || '')}</div>
          <div class="cell-sub" style="margin-top:3px"><i>↳ ${esc(f.remediation || '')}</i></div></td>
          <td class="mono small">${esc(f.rule_id)}</td></tr>`).join('') + '</tbody></table></div>';
    },

    async policy() {
      const p = $('#panel-policy');
      p.innerHTML = skeleton(4);
      const res = await api(`/api/bucket/${encodeURIComponent(bucket)}/policy`);
      if (!res.ok) { p.innerHTML = errorState(res); return; }
      if (res.unconfigured || !res.data) {
        p.innerHTML = emptyState('§', 'No bucket policy', 'This bucket has no resource policy attached.');
        return;
      }
      const a = res.analysis || {};
      p.innerHTML = `
        <div class="grid cols-4" style="margin-bottom:14px">
          <div class="card stat"><div class="stat-label">Statements</div><div class="stat-value sm">${a.stats ? a.stats.statements : '—'}</div></div>
          <div class="card stat"><div class="stat-label">Allow / Deny</div><div class="stat-value sm">${a.stats ? a.stats.allow + ' / ' + a.stats.deny : '—'}</div></div>
          <div class="card stat"><div class="stat-label">Wildcard principals</div><div class="stat-value sm">${a.stats ? a.stats.wildcard_principals : '—'}</div></div>
          <div class="card stat"><div class="stat-label">Policy findings</div><div class="stat-value sm">${(a.findings || []).length}</div></div>
        </div>
        ${(a.findings || []).map(f => `<div class="${f.severity === 'CRITICAL' || f.severity === 'HIGH' ? 'danger-box' : 'warn-box'}">
          ${sevBadge(f.severity)} <b>${esc(f.title)}</b><div class="small" style="margin-top:4px">${esc(f.description)}</div></div>`).join('')}
        <div class="card" style="margin:14px 0"><h3 class="card-title">Statement flow</h3><div id="pol-flow"></div></div>
        <div class="card"><h3 class="card-title">Raw policy document</h3>${codeBlock(res.data)}</div>`;
      const flow = a.graph || [];
      $('#pol-flow').innerHTML = flow.map(s => `
        <div style="margin-bottom:14px">
          <div class="small muted" style="margin-bottom:6px">${esc(s.sid)}</div>
          <div class="flow">
            <div class="flow-node"><span class="sub">Principal</span>${s.principals.slice(0, 3).map(esc).join('<br>')}${s.principals.length > 3 ? '<br>…' : ''}</div>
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
        </div>`).join('') || '<div class="empty-min">No statements</div>';
    },

    async encryption() {
      const p = $('#panel-encryption');
      p.innerHTML = skeleton(3);
      detail = detail || await api(`/api/bucket/${encodeURIComponent(bucket)}`);
      const enc = (detail.checks || {}).encryption;
      const kms = await api(`/api/bucket/${encodeURIComponent(bucket)}/kms`);
      p.innerHTML = `
        <div class="card"><h3 class="card-title">Default encryption</h3>
        ${checkVal(enc, d => kv([
          ['Algorithm', `<span class="badge ${String(d.sse_algorithm).includes('kms') ? 'accent' : 'green'}">${esc(d.sse_algorithm)}</span>`],
          ['KMS key', d.kms_key ? `<span class="mono">${esc(d.kms_key)}</span>` : '<span class="muted">—</span>'],
          ['Bucket Key', d.bucket_key_enabled ? '<span class="badge green">Enabled</span>' : '<span class="badge outline">Disabled</span>'],
        ]))}</div>
        <div class="card" style="margin-top:14px"><h3 class="card-title">KMS key details</h3>
          ${kms.ok && kms.data ? kv([
            ['Key ARN', `<span class="mono">${esc(kms.data.arn || '')}</span>`],
            ['State', statusBadge(kms.data.state || '')],
            ['Manager', esc(kms.data.manager || '')],
            ['Description', esc(kms.data.description || '—')],
          ]) : (kms.unconfigured ? '<div class="muted">Bucket does not use a KMS key.</div>' :
              `<div class="muted">${esc(S3X.errMsg(kms))}</div>`)}
        </div>`;
    },

    async lifecycle() {
      const p = $('#panel-lifecycle');
      p.innerHTML = skeleton(3);
      const res = await api(`/api/bucket/${encodeURIComponent(bucket)}/lifecycle`);
      if (!res.ok) { p.innerHTML = errorState(res); return; }
      const a = res.analysis || {};
      const rules = a.rules || [];
      if (!rules.length) {
        p.innerHTML = emptyState('⟳', 'No lifecycle rules',
          'This bucket never transitions or expires objects automatically.') +
          (a.issues || []).map(i => `<div class="warn-box"><b>${esc(i.title)}</b> — ${esc(i.detail)}</div>`).join('');
        return;
      }
      p.innerHTML =
        (a.issues || []).map(i => `<div class="warn-box"><b>${esc(i.title)}</b> — ${esc(i.detail)}</div>`).join('') +
        `<div class="card" style="margin-top:10px"><h3 class="card-title">Transition flow</h3>` +
        (a.flow || []).map(lane => `
          <div style="margin-bottom:12px"><div class="small muted">${esc(lane.rule)} · prefix: <span class="mono">${esc(lane.prefix)}</span></div>
          <div class="flow" style="margin-top:5px">${lane.stages.map((s, i) =>
            `${i ? '<span class="flow-arrow">→</span>' : ''}<div class="flow-node ${s.stage === 'EXPIRATION' ? '' : ''}"
              ${s.stage === 'EXPIRATION' ? 'style="border-color:var(--red);color:var(--red)"' : ''}>
              ${esc(s.stage)}<span class="sub">day ${s.day}</span></div>`).join('')}</div></div>`).join('') +
        `</div><div class="card" style="margin-top:14px"><h3 class="card-title">Rules</h3>${codeBlock(res.data)}</div>`;
    },

    async replication() {
      const p = $('#panel-replication');
      p.innerHTML = skeleton(3);
      const res = await api(`/api/bucket/${encodeURIComponent(bucket)}/replication`);
      if (!res.ok) { p.innerHTML = errorState(res); return; }
      if (res.unconfigured || !res.data) { p.innerHTML = emptyState('⧉', 'No replication', 'This bucket has no replication configuration.'); return; }
      const d = res.data;
      p.innerHTML = `<div class="card"><h3 class="card-title">Replication rules</h3>
        <div class="small muted" style="margin-bottom:8px">Role: <span class="mono">${esc(d.role || '')}</span></div>
        <div class="table-wrap"><table class="tbl"><thead><tr><th>Rule</th><th>Status</th><th>Prefix</th>
        <th>Destination</th><th>Storage class</th><th>Delete markers</th><th>RTC</th></tr></thead><tbody>` +
        (d.rules || []).map(r => `<tr><td>${esc(r.id || '—')}</td><td>${statusBadge(r.status)}</td>
          <td class="mono">${esc(r.prefix || '(all)')}</td>
          <td><div class="cell-main">${esc(r.destination_bucket)}</div>${r.destination_account ? `<div class="cell-sub">account ${esc(r.destination_account)}</div>` : ''}</td>
          <td>${esc(r.destination_storage_class || 'same')}</td>
          <td>${statusBadge(r.delete_marker_replication || 'Disabled')}</td>
          <td>${statusBadge(r.replication_time || 'Disabled')}</td></tr>`).join('') +
        '</tbody></table></div></div>';
    },

    async objectlock() {
      const p = $('#panel-objectlock');
      p.innerHTML = skeleton(2);
      detail = detail || await api(`/api/bucket/${encodeURIComponent(bucket)}`);
      const lock = (detail.checks || {}).object_lock;
      p.innerHTML = `<div class="card"><h3 class="card-title">Object Lock configuration</h3>
        ${checkVal(lock, d => d.enabled ? kv([
          ['Status', '<span class="badge green">Enabled</span>'],
          ['Default mode', esc(d.default_mode || 'None')],
          ['Default retention', d.default_days ? d.default_days + ' days' : d.default_years ? d.default_years + ' years' : '—'],
        ]) : '<div class="muted">Object Lock is not enabled. It can only be enabled on versioned buckets, typically at creation time.</div>')}</div>`;
    },

    async notifications() {
      const p = $('#panel-notifications');
      p.innerHTML = skeleton(3);
      const res = await api(`/api/bucket/${encodeURIComponent(bucket)}/notifications`);
      if (!res.ok) { p.innerHTML = errorState(res); return; }
      const targets = res.data || [];
      if (!targets.length) { p.innerHTML = emptyState('🔔', 'No event notifications', 'No Lambda/SQS/SNS/EventBridge targets configured.'); return; }
      // simple SVG notification graph
      const H = Math.max(targets.length * 64 + 20, 120);
      let svg = `<svg viewBox="0 0 700 ${H}" width="100%">`;
      svg += `<rect x="10" y="${H / 2 - 22}" width="150" height="44" rx="9" fill="var(--accent-soft)" stroke="var(--accent)"/>
        <text x="85" y="${H / 2 + 4}" text-anchor="middle" font-size="12" fill="var(--accent)" font-weight="700">${esc(bucket).slice(0, 18)}</text>`;
      const colors = { lambda: 'var(--amber)', sqs: 'var(--green)', sns: 'var(--purple)', eventbridge: 'var(--blue)' };
      targets.forEach((t, i) => {
        const y = 30 + i * 64;
        svg += `<path d="M 160 ${H / 2} C 260 ${H / 2}, 260 ${y + 22}, 330 ${y + 22}" fill="none" stroke="var(--border-2)" stroke-width="1.5"/>`;
        svg += `<text x="245" y="${y + 12}" font-size="9.5" fill="var(--muted)">${esc((t.events || []).slice(0, 2).join(', ').slice(0, 34))}</text>`;
        svg += `<rect x="330" y="${y}" width="340" height="44" rx="9" fill="var(--surface-2)" stroke="${colors[t.type] || 'var(--border-2)'}"/>
          <text x="345" y="${y + 18}" font-size="10.5" font-weight="700" fill="${colors[t.type] || 'var(--text)'}">${esc(t.type.toUpperCase())}</text>
          <text x="345" y="${y + 33}" font-size="9.5" fill="var(--muted)">${esc(String(t.target_arn || '').slice(-46))}</text>`;
      });
      svg += '</svg>';
      p.innerHTML = `<div class="card"><h3 class="card-title">Notification graph</h3><div class="chart-box">${svg}</div></div>`;
    },

    async accesspoints() {
      const p = $('#panel-accesspoints');
      p.innerHTML = skeleton(3);
      const res = await api(`/api/bucket/${encodeURIComponent(bucket)}/access-points`);
      if (!res.ok) { p.innerHTML = errorState(res); return; }
      const aps = res.data || [];
      if (!aps.length) { p.innerHTML = emptyState('⌘', 'No access points', 'This bucket has no S3 Access Points.'); return; }
      p.innerHTML = `<div class="table-wrap"><table class="tbl"><thead><tr>
        <th>Name</th><th>Network origin</th><th>VPC</th><th>Alias</th></tr></thead><tbody>` +
        aps.map(a => `<tr><td class="cell-main">${esc(a.name)}</td>
          <td>${a.network_origin === 'VPC' ? '<span class="badge accent">VPC</span>' : '<span class="badge yellow">Internet</span>'}</td>
          <td class="mono">${esc(a.vpc_id || '—')}</td><td class="mono small">${esc(a.alias || '')}</td></tr>`).join('') +
        '</tbody></table></div>';
    },

    async inventory() {
      const p = $('#panel-inventory');
      p.innerHTML = skeleton(3);
      const [cfg, runs] = await Promise.all([
        api(`/api/bucket/${encodeURIComponent(bucket)}/inventory-configs`),
        api(`/api/inventory/runs?bucket=${encodeURIComponent(bucket)}`)
      ]);
      let html = '<div class="card"><h3 class="card-title">AWS S3 Inventory configurations</h3>';
      if (cfg.ok && cfg.data && cfg.data.length) {
        html += '<div class="table-wrap"><table class="tbl"><thead><tr><th>ID</th><th>Enabled</th><th>Frequency</th><th>Versions</th><th>Destination</th><th>Format</th></tr></thead><tbody>' +
          cfg.data.map(c => `<tr><td>${esc(c.id)}</td><td>${S3X.boolBadge(c.enabled)}</td><td>${esc(c.frequency || '')}</td>
          <td>${esc(c.included_versions || '')}</td><td class="mono small">${esc(c.destination_bucket)}/${esc(c.destination_prefix || '')}</td>
          <td>${esc(c.format || '')}</td></tr>`).join('') + '</tbody></table></div>';
      } else if (!cfg.ok) html += `<div class="muted">${esc(S3X.errMsg(cfg))}</div>`;
      else html += '<div class="muted">No AWS-managed inventory configurations.</div>';
      html += '</div><div class="card" style="margin-top:14px"><h3 class="card-title">S3X local inventory runs</h3>';
      const items = runs.items || [];
      if (items.length) {
        html += '<div class="table-wrap"><table class="tbl"><thead><tr><th>Run</th><th>Status</th><th>Objects</th><th>Bytes</th><th>Started</th><th></th></tr></thead><tbody>' +
          items.map(r => `<tr><td class="mono small">${esc(r.id)}</td><td>${statusBadge(r.status)}</td>
            <td class="num">${fmtCount(r.object_count)}</td><td class="num">${fmtBytes(r.total_bytes)}</td>
            <td class="small">${S3X.fmtDate(r.started_at)}</td>
            <td><a class="btn sm" href="/inventory?run=${esc(r.id)}">Open</a></td></tr>`).join('') + '</tbody></table></div>';
      } else html += '<div class="muted">No local inventory runs yet — use “Run inventory”.</div>';
      p.innerHTML = html + '</div>';
    },

    async cost() {
      const p = $('#panel-cost');
      p.innerHTML = skeleton(3);
      const res = await api(`/api/bucket/${encodeURIComponent(bucket)}/cost`);
      if (!res.ok) { p.innerHTML = errorState(res); return; }
      const est = res.estimate || {};
      p.innerHTML = `<div class="info-box">All costs are <b>estimates</b> computed from the configurable pricing model (storage only).</div>
        <div class="card"><h3 class="card-title">Estimated monthly storage cost</h3>
        <div class="stat-value">$${Number(est.monthly_total || 0).toLocaleString()} <span class="unit">/month est.</span></div>
        <div class="table-wrap" style="margin-top:12px"><table class="tbl"><thead><tr><th>Class</th><th>Size</th><th>Rate/GB-mo</th><th>Est. cost</th></tr></thead><tbody>` +
        (est.lines || []).map(l => `<tr><td>${esc(l.storage_class)}</td><td class="num">${fmtBytes(l.bytes)}</td>
          <td class="num">$${l.rate_gb_month}</td><td class="num">$${l.monthly_cost}</td></tr>`).join('') +
        '</tbody></table></div></div>';
    },

    async tags() {
      const p = $('#panel-tags');
      p.innerHTML = skeleton(2);
      detail = detail || await api(`/api/bucket/${encodeURIComponent(bucket)}`);
      const tags = (detail.checks || {}).tags;
      const data = tags && tags.ok ? (tags.data || {}) : {};
      p.innerHTML = `<div class="card"><h3 class="card-title">Bucket tags
          <span class="spacer"></span><button class="btn sm" id="btn-edit-tags">Edit</button></h3>
        <div id="tags-view">${Object.keys(data).length ?
          Object.entries(data).map(([k, v]) => `<span class="badge outline" style="margin:3px">${esc(k)} = ${esc(v)}</span>`).join('') :
          '<div class="muted">No tags</div>'}</div></div>`;
      $('#btn-edit-tags').onclick = () => {
        S3X.modal({
          title: 'Edit bucket tags',
          body: `<div class="field"><label>Tags (one per line, key=value)</label>
            <textarea class="input" id="tags-input" rows="8">${esc(Object.entries(data).map(([k, v]) => k + '=' + v).join('\n'))}</textarea></div>`,
          onOk: async (root, close) => {
            const lines = root.querySelector('#tags-input').value.split('\n').map(l => l.trim()).filter(Boolean);
            const newTags = {};
            for (const l of lines) {
              const i = l.indexOf('=');
              if (i > 0) newTags[l.slice(0, i)] = l.slice(i + 1);
            }
            const res = await api(`/api/bucket/${encodeURIComponent(bucket)}/tags`, { method: 'PUT', body: { tags: newTags } });
            close();
            if (res.ok) { toast('Tags updated', bucket, 'ok'); loaded.tags = false; activate('tags'); }
            else toast('Failed', S3X.errMsg(res), 'err');
          }
        });
      };
    },

    async config() {
      const p = $('#panel-config');
      p.innerHTML = skeleton(4);
      detail = detail || await api(`/api/bucket/${encodeURIComponent(bucket)}`);
      p.innerHTML = `<div class="card"><h3 class="card-title">All configuration checks (raw)</h3>${codeBlock(detail.checks)}</div>`;
    },
  };

  $('#btn-inventory').onclick = async () => {
    S3X.modal({
      title: 'Run inventory scan',
      body: `<div class="field"><label>Prefix (optional)</label><input class="input" id="inv-prefix"></div>
        <label class="checkbox-row"><input type="checkbox" id="inv-versions"> Include versions & delete markers</label>`,
      onOk: async (root, close) => {
        const res = await api('/api/inventory', { method: 'POST', body: {
          bucket, prefix: root.querySelector('#inv-prefix').value,
          include_versions: root.querySelector('#inv-versions').checked } });
        close();
        if (res.job_id) { toast('Inventory started', 'Job ' + res.job_id, 'ok'); watchJob(res.job_id, {}); }
        else toast('Failed', S3X.errMsg(res), 'err');
      }
    });
  };

  window.addEventListener('s3x:refresh', () => { detail = null; Object.keys(loaded).forEach(k => loaded[k] = false); activate(currentTab()); });
  function currentTab() { const t = $$('.tab.active', $('#bd-tabs'))[0]; return t ? t.dataset.tab : 'overview'; }
  activate(S3X_PAGE.tab || 'overview');
})();
