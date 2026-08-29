(function () {
  const { $, api, esc, skeleton, emptyState, statusBadge } = S3X;

  async function load() {
    $('#r-topo').innerHTML = skeleton(3);
    const res = await api('/api/replication/overview');
    $('#r-count').textContent = res.replicated_buckets ?? 0;
    $('#r-total').textContent = res.total_buckets ?? 0;
    const topo = res.topology || [];
    if (!topo.length) {
      $('#r-topo').innerHTML = emptyState('⧉', 'No replication configured',
        'No cached bucket has a replication configuration. Run discovery first if the cache is empty.');
      $('#r-rules').innerHTML = '<div class="empty-min">—</div>';
      return;
    }
    // SVG topology: source buckets left, destinations right
    const pairs = [];
    topo.forEach(t => (t.rules || []).forEach(r => pairs.push({
      src: t.bucket, srcRegion: t.region, dst: r.destination_bucket,
      status: r.status, class: r.destination_storage_class, account: r.destination_account })));
    const H = Math.max(pairs.length * 70 + 20, 120);
    let svg = `<svg viewBox="0 0 720 ${H}" width="100%">`;
    pairs.forEach((p, i) => {
      const y = 20 + i * 70;
      const ok = p.status === 'Enabled';
      svg += `<rect x="10" y="${y}" width="240" height="46" rx="9" fill="var(--surface-2)" stroke="var(--accent)"/>
        <text x="24" y="${y + 20}" font-size="11.5" font-weight="700" fill="var(--text)">${esc(p.src).slice(0, 30)}</text>
        <text x="24" y="${y + 35}" font-size="9.5" fill="var(--muted)">${esc(p.srcRegion || '')}</text>
        <line x1="250" y1="${y + 23}" x2="460" y2="${y + 23}" stroke="${ok ? 'var(--green)' : 'var(--muted)'}" stroke-width="2" stroke-dasharray="${ok ? '0' : '5 4'}"/>
        <polygon points="460,${y + 23} 450,${y + 18} 450,${y + 28}" fill="${ok ? 'var(--green)' : 'var(--muted)'}"/>
        <text x="355" y="${y + 15}" text-anchor="middle" font-size="9.5" fill="${ok ? 'var(--green)' : 'var(--muted)'}">${esc(p.status || '')}${p.class ? ' → ' + esc(p.class) : ''}</text>
        <rect x="462" y="${y}" width="240" height="46" rx="9" fill="var(--surface-2)" stroke="var(--green)"/>
        <text x="476" y="${y + 20}" font-size="11.5" font-weight="700" fill="var(--text)">${esc(p.dst).slice(0, 30)}</text>
        <text x="476" y="${y + 35}" font-size="9.5" fill="var(--muted)">${p.account ? 'account ' + esc(p.account) : 'same account'}</text>`;
    });
    svg += '</svg>';
    $('#r-topo').innerHTML = `<div class="chart-box">${svg}</div>`;

    $('#r-rules').innerHTML = `<div class="table-wrap"><table class="tbl"><thead><tr>
      <th>Source</th><th>Rule</th><th>Status</th><th>Prefix</th><th>Destination</th><th>Class</th><th>Delete markers</th><th>RTC</th><th>Existing objects</th></tr></thead><tbody>` +
      topo.flatMap(t => (t.rules || []).map(r => `<tr>
        <td class="cell-main">${esc(t.bucket)}</td><td>${esc(r.id || '—')}</td>
        <td>${statusBadge(r.status)}</td><td class="mono">${esc(r.prefix || '(all)')}</td>
        <td>${esc(r.destination_bucket)}</td><td>${esc(r.destination_storage_class || 'same')}</td>
        <td>${statusBadge(r.delete_marker_replication || 'Disabled')}</td>
        <td>${statusBadge(r.replication_time || 'Disabled')}</td>
        <td>${statusBadge(r.existing_object_replication || 'Disabled')}</td></tr>`)).join('') +
      '</tbody></table></div>' +
      `<div class="info-box" style="margin-top:10px">Per-object pending/failed replication counts require CloudWatch replication metrics (enabled per rule) or S3 Batch Replication reports — inspect an object's <b>Replication status</b> on its detail page.</div>`;
  }

  window.addEventListener('s3x:refresh', load);
  load();
})();
