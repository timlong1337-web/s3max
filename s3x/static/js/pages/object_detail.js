(function () {
  const { $, api, esc, toast, fmtBytes, fmtDate, skeleton, errorState, confirmModal, watchJob } = S3X;
  const bucket = S3X_PAGE.bucket, key = S3X_PAGE.key, version = S3X_PAGE.version || null;
  let meta = null;

  const qs = `bucket=${encodeURIComponent(bucket)}&key=${encodeURIComponent(key)}` + (version ? `&version=${encodeURIComponent(version)}` : '');

  function kv(pairs) {
    return '<dl class="kv">' + pairs.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v == null || v === '' ? '<span class="muted">—</span>' : v}</dd>`).join('') + '</dl>';
  }

  async function load() {
    $('#od-crumbs').innerHTML = `<a href="/buckets">Buckets</a><span class="sep">/</span>
      <a href="/bucket/${encodeURIComponent(bucket)}">${esc(bucket)}</a><span class="sep">/</span>
      <a href="/objects?bucket=${encodeURIComponent(bucket)}&prefix=${encodeURIComponent(key.split('/').slice(0, -1).join('/') + (key.includes('/') ? '/' : ''))}">objects</a>
      <span class="sep">/</span><span class="current mono">${esc(key.split('/').pop())}</span>`;
    $('#a-versions').href = `/versions?bucket=${encodeURIComponent(bucket)}&prefix=${encodeURIComponent(key)}`;
    $('#od-body').innerHTML = skeleton(8);
    const res = await api('/api/object?' + qs);
    if (!res.ok) { $('#od-body').innerHTML = errorState(res); return; }
    meta = res.data;
    const tags = res.tags && res.tags.ok ? (res.tags.data || {}) : null;
    const restore = res.restore_status;
    const checksums = [
      ['CRC32', meta.checksum_crc32], ['CRC32C', meta.checksum_crc32c],
      ['CRC64NVME', meta.checksum_crc64nvme], ['SHA1', meta.checksum_sha1], ['SHA256', meta.checksum_sha256],
    ].filter(([, v]) => v);

    $('#od-sub').textContent = `${bucket} · ${fmtBytes(meta.size)} · ${meta.storage_class}` + (version ? ` · version ${version}` : '');
    $('#od-body').innerHTML = `
      <div class="grid cols-2">
        <div class="card"><h3 class="card-title">Object</h3>${kv([
          ['Key', `<span class="mono">${esc(meta.key)}</span>`],
          ['Bucket', esc(meta.bucket)],
          ['Size', fmtBytes(meta.size) + ` <span class="muted small">(${Number(meta.size).toLocaleString()} bytes)</span>`],
          ['Last modified', fmtDate(meta.last_modified)],
          ['Version ID', meta.version_id ? `<span class="mono small">${esc(meta.version_id)}</span>` : '—'],
          ['ETag', `<span class="mono small">${esc(meta.etag)}</span>`],
          ['Storage class', `<span class="badge outline">${esc(meta.storage_class)}</span>`],
          ['Content type', esc(meta.content_type || '')],
          ['Cache control', esc(meta.cache_control || '')],
          ['Content disposition', esc(meta.content_disposition || '')],
          ['Content encoding', esc(meta.content_encoding || '')],
          ['Parts', meta.parts_count || '—'],
          ['Expiration', esc(meta.expiration || '')],
        ])}</div>
        <div class="card"><h3 class="card-title">Protection & Integrity</h3>${kv([
          ['Encryption', `<span class="badge ${String(meta.encryption).includes('kms') ? 'accent' : 'green'}">${esc(meta.encryption)}</span>`],
          ['KMS key', meta.kms_key ? `<span class="mono small">${esc(meta.kms_key)}</span>` : '—'],
          ['Bucket Key', meta.bucket_key_enabled == null ? '—' : (meta.bucket_key_enabled ? 'Enabled' : 'Disabled')],
          ['Replication status', meta.replication_status ? `<span class="badge blue">${esc(meta.replication_status)}</span>` : '—'],
          ['Object Lock mode', meta.object_lock_mode ? `<span class="badge yellow">${esc(meta.object_lock_mode)}</span>` : '—'],
          ['Retain until', meta.object_lock_retain_until ? fmtDate(meta.object_lock_retain_until) : '—'],
          ['Legal hold', meta.object_lock_legal_hold || '—'],
          ['Restore', restore ? (restore.ongoing ? '<span class="badge yellow">In progress</span>' :
            restore.restored ? `<span class="badge green">Restored until ${esc(restore.expiry)}</span>` : '—') : '—'],
          ['Checksum type', meta.checksum_type || '—'],
          ...checksums.map(([a, v]) => [a, `<span class="mono small">${esc(v)}</span>`]),
        ])}</div>
      </div>
      <div class="grid cols-2" style="margin-top:14px">
        <div class="card"><h3 class="card-title">User metadata
          <span class="spacer"></span><button class="btn sm" id="btn-edit-meta">Edit</button></h3>
          <div id="meta-view">${Object.keys(meta.metadata || {}).length ?
            kv(Object.entries(meta.metadata).map(([k, v]) => [k, esc(v)])) : '<div class="muted">No user metadata</div>'}</div></div>
        <div class="card"><h3 class="card-title">Tags
          <span class="spacer"></span><button class="btn sm" id="btn-edit-tags">Edit</button></h3>
          <div>${tags === null ? '<span class="perm-required">⚠ Permission required for GetObjectTagging</span>' :
            Object.keys(tags).length ? Object.entries(tags).map(([k, v]) =>
              `<span class="badge outline" style="margin:3px">${esc(k)} = ${esc(v)}</span>`).join('') :
            '<div class="muted">No tags</div>'}</div></div>
      </div>
      <div class="card" style="margin-top:14px"><h3 class="card-title">Preview
        <span class="spacer"></span><button class="btn sm" id="btn-preview">Load preview</button></h3>
        <div id="preview-box" class="muted small">First 64 KB, text formats only.</div></div>`;

    $('#btn-preview').onclick = async () => {
      $('#preview-box').innerHTML = skeleton(3);
      const p = await api('/api/object/preview?' + qs);
      if (!p.ok) { $('#preview-box').innerHTML = errorState(p); return; }
      $('#preview-box').innerHTML = p.is_text ?
        `<div class="code-block">${esc(p.content)}</div>` :
        `<div class="muted">Binary content (${esc(p.content_type || 'unknown type')}) — use Download.</div>`;
    };
    $('#btn-edit-tags').onclick = () => editTags(tags || {});
    $('#btn-edit-meta').onclick = () => editMeta(meta.metadata || {});
  }

  function editTags(tags) {
    S3X.modal({
      title: 'Edit object tags',
      body: `<div class="field"><label>Tags (key=value per line)</label>
        <textarea class="input" rows="7" id="t-in">${esc(Object.entries(tags).map(([k, v]) => k + '=' + v).join('\n'))}</textarea></div>`,
      onOk: async (root, close) => {
        const newTags = {};
        root.querySelector('#t-in').value.split('\n').map(l => l.trim()).filter(Boolean).forEach(l => {
          const i = l.indexOf('='); if (i > 0) newTags[l.slice(0, i)] = l.slice(i + 1);
        });
        const r = await api('/api/object/tags', { method: 'PUT', body: { bucket, key, version_id: version, tags: newTags } });
        close();
        if (r.ok) { toast('Tags updated', key, 'ok'); load(); } else toast('Failed', S3X.errMsg(r), 'err');
      }
    });
  }

  function editMeta(md) {
    S3X.modal({
      title: 'Replace user metadata',
      body: `<div class="warn-box">Replacing metadata rewrites the object (self-copy) and replaces ALL user metadata.</div>
        <div class="field"><label>Metadata (key=value per line)</label>
        <textarea class="input" rows="7" id="m-in">${esc(Object.entries(md).map(([k, v]) => k + '=' + v).join('\n'))}</textarea></div>`,
      onOk: async (root, close) => {
        const metadata = {};
        root.querySelector('#m-in').value.split('\n').map(l => l.trim()).filter(Boolean).forEach(l => {
          const i = l.indexOf('='); if (i > 0) metadata[l.slice(0, i)] = l.slice(i + 1);
        });
        const r = await api('/api/object/metadata', { method: 'PUT', body: { bucket, key, metadata, confirm: true } });
        close();
        if (r.ok) { toast('Metadata replaced', key, 'ok'); load(); } else toast('Failed', S3X.errMsg(r), 'err');
      }
    });
  }

  $('#a-download').onclick = async () => {
    const r = await api('/api/object/download?' + qs);
    if (r.ok) window.open(r.url, '_blank'); else toast('Failed', S3X.errMsg(r), 'err');
  };
  $('#a-copy').onclick = async () => {
    const opts = await S3X.bucketOptions(bucket);
    S3X.modal({
      title: 'Copy object',
      body: `<div class="field"><label>Destination bucket</label><select class="input" id="cp-b">${opts}</select></div>
        <div class="field"><label>Destination key</label><input class="input" id="cp-k" value="${esc(key)}"></div>`,
      onOk: async (root, close) => {
        const r = await api('/api/object/copy', { method: 'POST', body: {
          src_bucket: bucket, src_key: key, src_version: version,
          dst_bucket: root.querySelector('#cp-b').value, dst_key: root.querySelector('#cp-k').value } });
        close();
        r.ok ? toast('Copied', '', 'ok') : toast('Failed', S3X.errMsg(r), 'err');
      }
    });
  };
  $('#a-move').onclick = async () => {
    const opts = await S3X.bucketOptions(bucket);
    S3X.modal({
      title: 'Move object',
      body: `<div class="field"><label>Destination bucket</label><select class="input" id="mv-b">${opts}</select></div>
        <div class="field"><label>Destination key</label><input class="input" id="mv-k" value="${esc(key)}"></div>`,
      onOk: async (root, close) => {
        const r = await api('/api/object/move', { method: 'POST', body: {
          src_bucket: bucket, src_key: key, dst_bucket: root.querySelector('#mv-b').value,
          dst_key: root.querySelector('#mv-k').value, confirm: true } });
        close();
        if (r.ok) { toast('Moved', '', 'ok'); setTimeout(() => history.back(), 700); }
        else toast('Failed', S3X.errMsg(r), 'err');
      }
    });
  };
  $('#a-restore').onclick = () => {
    S3X.modal({
      title: 'Restore from archive',
      body: `<div class="form-row">
          <div class="field"><label>Days available</label><input class="input" id="rs-days" type="number" value="7"></div>
          <div class="field"><label>Tier</label><select class="input" id="rs-tier">
            <option>Standard</option><option>Bulk</option><option>Expedited</option></select></div></div>
        <div class="info-box">Restore applies to GLACIER / DEEP_ARCHIVE objects. Retrieval fees are estimated on the Recovery page.</div>`,
      onOk: async (root, close) => {
        const r = await api('/api/object/restore', { method: 'POST', body: {
          bucket, key, version_id: version, days: +root.querySelector('#rs-days').value,
          tier: root.querySelector('#rs-tier').value } });
        close();
        if (r.ok) toast('Restore initiated', key, 'ok');
        else toast(r.error && r.error.code === 'InvalidObjectState' ? 'Not archived' : 'Failed', S3X.errMsg(r), 'err');
      }
    });
  };
  $('#a-verify').onclick = async () => {
    const r = await api('/api/checksum/verify', { method: 'POST', body: { bucket, key, version_id: version } });
    if (!r.ok) { toast('Failed', S3X.errMsg(r), 'err'); return; }
    toast('Verification started', 'Job ' + r.job_id, 'ok');
    watchJob(r.job_id, { onDone: job => {
      const item = job.result && job.result.items && job.result.items[0];
      if (item) {
        const kind = item.overall === 'verified' ? 'ok' : item.overall === 'mismatch' ? 'err' : 'warn';
        toast('Checksum ' + item.overall, key, kind);
      }
    } });
  };
  $('#a-delete').onclick = async () => {
    const ok = await confirmModal({ title: 'Delete object', danger: true,
      warning: `Delete <b class="mono">${esc(key)}</b>${version ? ' (this version)' : ''}?`, okLabel: 'Delete' });
    if (!ok) return;
    const r = await api('/api/object/delete', { method: 'POST', body: { bucket, key, version_id: version, confirm: true } });
    if (r.ok) { toast('Deleted', key, 'ok'); setTimeout(() => history.back(), 700); }
    else toast('Failed', S3X.errMsg(r), 'err');
  };

  window.addEventListener('s3x:refresh', load);
  load();
})();
