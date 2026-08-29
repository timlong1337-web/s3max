(function () {
  const { $, $$, api, esc, toast, fmtBytes, fmtDate, skeleton, emptyState, errorState, confirmModal } = S3X;
  let bucket = S3X_PAGE.bucket || '', prefix = S3X_PAGE.prefix || '';
  let markers = { key: null, ver: null };

  async function load(append) {
    if (!bucket) { $('#v-body').innerHTML = emptyState('🕘', 'Pick a bucket', 'Choose a bucket and optional key prefix, then Load.'); return; }
    if (!append) { $('#v-body').innerHTML = skeleton(6); markers = { key: null, ver: null }; }
    const q = new URLSearchParams({ prefix, limit: 300 });
    if (markers.key) { q.set('key_marker', markers.key); if (markers.ver) q.set('version_marker', markers.ver); }
    const res = await api(`/api/bucket/${encodeURIComponent(bucket)}/versions?` + q);
    if (!res.ok) { $('#v-body').innerHTML = errorState(res); return; }
    const d = res.data;
    markers = { key: d.next_key_marker, ver: d.next_version_marker };

    // group by key → timeline
    const groups = {};
    (d.versions || []).forEach(v => (groups[v.key] = groups[v.key] || []).push(v));
    const keys = Object.keys(groups);
    $('#v-sub').textContent = `${bucket}/${prefix} · ${keys.length} key(s), ${(d.versions || []).length} version(s) on this page`;
    if (!keys.length) { $('#v-body').innerHTML = emptyState('🕘', 'No versions found', 'Bucket may be unversioned or prefix has no matches.'); return; }

    const html = keys.map(k => {
      const vs = groups[k].slice().sort((a, b) => (b.last_modified || '').localeCompare(a.last_modified || ''));
      return `<div class="card" style="margin-bottom:12px">
        <h3 class="card-title mono" style="text-transform:none;letter-spacing:0">${esc(k)}
          <span class="spacer"></span>
          <a class="small" href="/object?bucket=${encodeURIComponent(bucket)}&key=${encodeURIComponent(k)}">open current →</a></h3>
        <div class="table-wrap"><table class="tbl"><thead><tr>
          <th></th><th>Version</th><th>Modified</th><th>Size</th><th>Class</th><th>ETag</th><th>Actions</th>
        </tr></thead><tbody>` +
        vs.map(v => `
          <tr>
            <td>${v.is_latest ? '<span class="badge green">CURRENT</span>' : v.delete_marker ? '<span class="badge red">DELETE MARKER</span>' : '<span class="badge outline">v</span>'}</td>
            <td class="mono small" title="${esc(v.version_id)}">${esc((v.version_id || '').slice(0, 16))}…</td>
            <td class="small">${fmtDate(v.last_modified)}</td>
            <td class="num">${v.delete_marker ? '—' : fmtBytes(v.size)}</td>
            <td>${v.delete_marker ? '—' : `<span class="badge outline">${esc(v.storage_class || '')}</span>`}</td>
            <td class="mono small">${esc((v.etag || '').slice(0, 10))}${v.etag ? '…' : ''}</td>
            <td style="white-space:nowrap">
              ${v.delete_marker ?
                `<button class="btn sm" data-act="undelete" data-key="${esc(v.key)}" data-v="${esc(v.version_id)}">Undelete</button>` :
                `<button class="btn sm" data-act="download" data-key="${esc(v.key)}" data-v="${esc(v.version_id)}">⇩</button>
                 ${!v.is_latest ? `<button class="btn sm" data-act="promote" data-key="${esc(v.key)}" data-v="${esc(v.version_id)}">Restore</button>
                 <button class="btn sm" data-act="compare" data-key="${esc(v.key)}" data-v="${esc(v.version_id)}">Compare</button>` : ''}
                 <a class="btn sm ghost" href="/object?bucket=${encodeURIComponent(bucket)}&key=${encodeURIComponent(v.key)}&version=${encodeURIComponent(v.version_id)}">Detail</a>`}
              <button class="btn sm danger" data-act="delver" data-key="${esc(v.key)}" data-v="${esc(v.version_id)}">✕</button>
            </td>
          </tr>`).join('') + '</tbody></table></div></div>';
    }).join('') + (d.truncated ? '<button class="btn" id="v-more">Load more ↓</button>' : '');

    if (append) { $('#v-body').insertAdjacentHTML('beforeend', html); }
    else $('#v-body').innerHTML = html;
    bind();
  }

  function bind() {
    const more = $('#v-more');
    if (more) more.onclick = () => { more.remove(); load(true); };
    $$('#v-body [data-act]').forEach(btn => btn.onclick = () => act(btn.dataset.act, btn.dataset.key, btn.dataset.v));
  }

  async function act(action, key, versionId) {
    if (action === 'download') {
      const r = await api(`/api/object/download?bucket=${encodeURIComponent(bucket)}&key=${encodeURIComponent(key)}&version=${encodeURIComponent(versionId)}`);
      r.ok ? window.open(r.url, '_blank') : toast('Failed', S3X.errMsg(r), 'err');
    } else if (action === 'promote') {
      const ok = await confirmModal({ title: 'Restore version as current',
        warning: `Copy version <span class="mono">${esc(versionId.slice(0, 12))}…</span> of <b class="mono">${esc(key)}</b> over the current version?` });
      if (!ok) return;
      const r = await api('/api/version/restore', { method: 'POST', body: { bucket, key, version_id: versionId, confirm: true } });
      r.ok ? (toast('Version restored', key, 'ok'), load()) : toast('Failed', S3X.errMsg(r), 'err');
    } else if (action === 'undelete') {
      const ok = await confirmModal({ title: 'Undelete object',
        warning: `Remove the delete marker so the previous version of <b class="mono">${esc(key)}</b> becomes visible again?` });
      if (!ok) return;
      const r = await api('/api/version/undelete', { method: 'POST', body: { bucket, key, version_id: versionId, confirm: true } });
      r.ok ? (toast('Undeleted', key, 'ok'), load()) : toast('Failed', S3X.errMsg(r), 'err');
    } else if (action === 'delver') {
      const ok = await confirmModal({ title: 'Permanently delete version', danger: true, typeToConfirm: 'DELETE',
        warning: `Permanently delete this specific version of <b class="mono">${esc(key)}</b>? This cannot be undone.`, okLabel: 'Delete version' });
      if (!ok) return;
      const r = await api('/api/object/delete', { method: 'POST', body: { bucket, key, version_id: versionId, confirm: true } });
      r.ok ? (toast('Version deleted', key, 'ok'), load()) : toast('Failed', S3X.errMsg(r), 'err');
    } else if (action === 'compare') {
      const [cur, old] = await Promise.all([
        api(`/api/object?bucket=${encodeURIComponent(bucket)}&key=${encodeURIComponent(key)}`),
        api(`/api/object?bucket=${encodeURIComponent(bucket)}&key=${encodeURIComponent(key)}&version=${encodeURIComponent(versionId)}`),
      ]);
      const rows = ['size', 'etag', 'storage_class', 'encryption', 'content_type', 'last_modified'].map(f => {
        const a = cur.ok ? cur.data[f] : '?', b = old.ok ? old.data[f] : '?';
        const diff = String(a) !== String(b);
        return `<tr><td>${esc(f)}</td><td class="${diff ? '' : 'muted'}">${esc(String(b))}</td>
          <td class="${diff ? '' : 'muted'}">${esc(String(a))}</td><td>${diff ? '<span class="badge yellow">≠</span>' : '<span class="badge green">=</span>'}</td></tr>`;
      }).join('');
      S3X.modal({ title: 'Compare versions', wide: true,
        body: `<table class="tbl"><thead><tr><th>Field</th><th>Selected version</th><th>Current</th><th></th></tr></thead><tbody>${rows}</tbody></table>`,
        foot: '<button class="btn" data-act="cancel">Close</button>' });
    }
  }

  (async function init() {
    const sel = $('#v-bucket');
    sel.insertAdjacentHTML('beforeend', await S3X.bucketOptions(bucket));
    sel.value = bucket;
    $('#v-prefix').value = prefix;
    $('#v-go').onclick = () => { bucket = sel.value; prefix = $('#v-prefix').value; load(); };
    $('#v-prefix').addEventListener('keydown', e => { if (e.key === 'Enter') $('#v-go').click(); });
    window.addEventListener('s3x:refresh', () => load());
    load();
  })();
})();
