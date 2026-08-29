(function () {
  const { $, $$, api, esc, toast, fmtBytes, fmtCount, fmtDate, skeleton, emptyState, statusBadge, watchJob, confirmModal } = S3X;
  const speeds = {};  // job_id -> {t, bytes} for speed estimation
  let pollTimer = null;

  async function load() {
    const res = await api('/api/transfers');
    const items = res.items || [];
    if (!items.length) {
      $('#t-list').innerHTML = emptyState('⇅', 'No transfer jobs',
        'Create a transfer, or launch a migration from the Migration Center.');
      return;
    }
    $('#t-list').innerHTML = items.map(j => {
      const st = j.transfer_stats || {};
      const totalB = st.total_bytes || j.total_bytes || 0;
      const doneB = st.done_bytes || j.done_bytes || 0;
      const pct = Math.round((j.progress || 0) * 100);
      // speed + ETA
      let speed = '', eta = '';
      const prev = speeds[j.id];
      const now = Date.now();
      if (prev && j.status === 'running' && doneB > prev.bytes) {
        const bps = (doneB - prev.bytes) / ((now - prev.t) / 1000);
        speed = fmtBytes(bps) + '/s';
        if (totalB > doneB && bps > 0) {
          const secs = (totalB - doneB) / bps;
          eta = secs > 3600 ? Math.round(secs / 3600) + 'h' : secs > 60 ? Math.round(secs / 60) + 'm' : Math.round(secs) + 's';
        }
      }
      speeds[j.id] = { t: now, bytes: doneB };
      return `<div class="card" style="margin-bottom:12px" data-job="${esc(j.id)}">
        <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
          <b>${esc(j.title)}</b> ${statusBadge(j.status)}
          <span class="mono small muted">${esc(j.id)}</span>
          <span class="spacer" style="flex:1"></span>
          ${j.status === 'running' ? `<button class="btn sm" data-act="pause">⏸ Pause</button>
            <button class="btn sm danger" data-act="cancel">✕ Cancel</button>` : ''}
          ${['paused', 'failed'].includes(j.status) ? `<button class="btn sm primary" data-act="resume">▶ Resume</button>` : ''}
          <button class="btn sm ghost" data-act="items">Items</button>
        </div>
        <div style="margin-top:10px">
          <div class="progress"><div class="bar ${j.status === 'failed' ? 'red' : j.status === 'completed' ? 'green' : 'striped'}" style="width:${pct}%"></div></div>
        </div>
        <div class="grid cols-6" style="margin-top:10px;gap:8px">
          <div><div class="stat-label">Objects</div><b>${fmtCount(st.done || 0)} / ${fmtCount(st.total || 0)}</b></div>
          <div><div class="stat-label">Bytes</div><b>${fmtBytes(doneB)} / ${fmtBytes(totalB)}</b></div>
          <div><div class="stat-label">Speed</div><b>${speed || '—'}</b></div>
          <div><div class="stat-label">ETA</div><b>${eta || '—'}</b></div>
          <div><div class="stat-label">Retries</div><b>${st.retries || 0}</b></div>
          <div><div class="stat-label">Failures / Checksum</div><b style="color:${(st.failed || st.checksum_errors) ? 'var(--red)' : 'inherit'}">${st.failed || 0} / ${st.checksum_errors || 0}</b></div>
        </div>
        <div class="small muted" style="margin-top:6px">${esc(j.progress_text || '')} · started ${fmtDate(j.started_at)}</div>
      </div>`;
    }).join('');

    $$('#t-list [data-act]').forEach(b => b.onclick = () => {
      const jobId = b.closest('[data-job]').dataset.job;
      act(b.dataset.act, jobId);
    });
  }

  async function act(action, jobId) {
    if (action === 'items') {
      const res = await api(`/api/job/${jobId}/items?limit=200`);
      S3X.drawer({
        title: 'Transfer items',
        body: `<div class="table-wrap"><table class="tbl"><thead><tr><th>Source</th><th>Dest</th><th>Size</th><th>Status</th><th>Checksum</th></tr></thead><tbody>` +
          (res.items || []).map(i => `<tr><td class="mono small">${esc(i.src_bucket)}/${esc(i.src_key)}</td>
            <td class="mono small">${esc(i.dst_bucket)}/${esc(i.dst_key)}</td>
            <td class="num">${fmtBytes(i.size)}</td><td>${statusBadge(i.status)}${i.error ? `<div class="small" style="color:var(--red)">${esc(i.error)}</div>` : ''}</td>
            <td>${i.checksum_status === 'verified' ? '<span class="badge green">Verified</span>' :
              i.checksum_status === 'mismatch' ? '<span class="badge red">Mismatch</span>' :
              i.checksum_status ? `<span class="badge outline">${esc(i.checksum_status)}</span>` : '—'}</td></tr>`).join('') +
          '</tbody></table></div>'
      });
      return;
    }
    if (action === 'cancel') {
      const ok = await confirmModal({ title: 'Cancel transfer', warning: 'Stop this transfer job? Completed items stay copied; pending items are skipped.', okLabel: 'Cancel job' });
      if (!ok) return;
    }
    const r = await api(`/api/job/${jobId}/${action}`, { method: 'POST', body: {} });
    r.ok !== false ? toast('Job ' + action, jobId, 'ok') : toast('Failed', S3X.errMsg(r), 'err');
    load();
  }

  $('#btn-new').onclick = async () => {
    const opts = await S3X.bucketOptions('');
    S3X.modal({
      title: 'New transfer (S3 → S3 copy)', wide: true,
      body: `
        <div class="form-row">
          <div class="field"><label>Source bucket</label><select class="input" id="t-src">${opts}</select></div>
          <div class="field"><label>Destination bucket</label><select class="input" id="t-dst">${opts}</select></div>
        </div>
        <div class="field"><label>Objects (one key per line: <span class="mono">src_key</span> or <span class="mono">src_key → dst_key</span>)</label>
          <textarea class="input" id="t-keys" rows="8" placeholder="path/file1.dat
path/file2.dat -> newpath/file2.dat"></textarea>
          <div class="hint">For prefix-level or filtered copies use the Migration Center — it enumerates server-side.</div></div>
        <label class="checkbox-row"><input type="checkbox" id="t-verify" checked> Verify checksums/ETags after copy</label>`,
      onOk: async (root, close) => {
        const src = root.querySelector('#t-src').value, dst = root.querySelector('#t-dst').value;
        const items = root.querySelector('#t-keys').value.split('\n').map(l => l.trim()).filter(Boolean).map(l => {
          const m = l.split(/\s*->\s*/);
          return { src_bucket: src, src_key: m[0], dst_bucket: dst, dst_key: m[1] || m[0] };
        });
        if (!items.length) { toast('No keys given', '', 'warn'); return; }
        const r = await api('/api/transfer', { method: 'POST', body: { items, verify: root.querySelector('#t-verify').checked } });
        close();
        if (r.job_id) { toast('Transfer started', `${items.length} object(s)`, 'ok'); load(); }
        else toast('Failed', S3X.errMsg(r), 'err');
      }
    });
  };

  $('#btn-mpu').onclick = async () => {
    const opts = await S3X.bucketOptions('');
    S3X.modal({
      title: 'Abandoned multipart-upload cleanup',
      body: `<div class="field"><label>Bucket</label><select class="input" id="m-bucket">${opts}</select></div>
        <div class="field"><label>Older than (days)</label><input class="input" id="m-days" type="number" value="7"></div>
        <div class="info-box">Runs a dry run first. Execute the actual abort from the preview results.</div>`,
      onOk: async (root, close) => {
        const bucket = root.querySelector('#m-bucket').value;
        const days = +root.querySelector('#m-days').value;
        const r = await api(`/api/bucket/${encodeURIComponent(bucket)}/multipart-cleanup`, {
          method: 'POST', body: { older_than_days: days } });
        close();
        if (!r.job_id) { toast('Failed', S3X.errMsg(r), 'err'); return; }
        toast('Dry run started', 'Job ' + r.job_id, 'ok');
        watchJob(r.job_id, { onDone: async job => {
          const result = job.result || {};
          const stale = result.stale_count || 0;
          if (!stale) { toast('No abandoned uploads', bucket, 'ok'); return; }
          const ok = await confirmModal({
            title: `Abort ${stale} abandoned upload(s)?`, danger: true,
            warning: `${stale} multipart upload(s) older than ${days} days in <b>${esc(bucket)}</b> will be aborted and their stored parts freed.`,
            okLabel: 'Abort uploads' });
          if (!ok) return;
          const r2 = await api(`/api/bucket/${encodeURIComponent(bucket)}/multipart-cleanup`, {
            method: 'POST', body: { older_than_days: days, confirm: true } });
          if (r2.job_id) watchJob(r2.job_id, {});
        } });
      }
    });
  };

  $('#t-list').innerHTML = skeleton(4);
  window.addEventListener('s3x:refresh', load);
  load();
  pollTimer = setInterval(load, 3000);
  window.addEventListener('beforeunload', () => clearInterval(pollTimer));
})();
