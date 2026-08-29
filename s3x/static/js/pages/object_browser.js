(function () {
  const { $, $$, api, esc, toast, fmtBytes, fmtDate, skeleton, emptyState, errorState, confirmModal } = S3X;
  let bucket = S3X_PAGE.bucket || '';
  let prefix = S3X_PAGE.prefix || '';
  let token = null, loadedRows = [], selected = new Map();
  let filters = {};

  function classBadge(c) {
    const map = { STANDARD: 'outline', STANDARD_IA: 'blue', ONEZONE_IA: 'blue', INTELLIGENT_TIERING: 'accent',
      GLACIER: 'yellow', GLACIER_IR: 'yellow', DEEP_ARCHIVE: 'orange', EXPRESS_ONEZONE: 'accent' };
    return `<span class="badge ${map[c] || 'outline'}">${esc(c || 'STANDARD')}</span>`;
  }

  function crumbs() {
    const parts = prefix.split('/').filter(Boolean);
    let html = `<a href="/buckets">Buckets</a><span class="sep">/</span>` +
      (bucket ? `<a href="#" data-p="">${esc(bucket)}</a>` : '<span class="muted">select a bucket</span>');
    let acc = '';
    parts.forEach((p, i) => {
      acc += p + '/';
      html += `<span class="sep">/</span>` + (i === parts.length - 1 ?
        `<span class="current">${esc(p)}</span>` : `<a href="#" data-p="${esc(acc)}">${esc(p)}</a>`);
    });
    $('#ob-crumbs').innerHTML = html;
    $$('#ob-crumbs a[data-p]').forEach(a => a.onclick = e => { e.preventDefault(); nav(a.dataset.p); });
  }

  function nav(p) {
    prefix = p; token = null; loadedRows = []; selected.clear(); updateSel();
    $('#ob-rows').innerHTML = '';
    history.replaceState(null, '', `/objects?bucket=${encodeURIComponent(bucket)}&prefix=${encodeURIComponent(prefix)}`);
    load();
  }

  async function load(append) {
    if (!bucket) { $('#ob-rows').innerHTML = `<tr><td colspan="9">${emptyState('🗎', 'Pick a bucket', 'Choose a bucket from the selector above to browse objects.')}</td></tr>`; crumbs(); return; }
    crumbs();
    if (!append) $('#ob-rows').innerHTML = `<tr><td colspan="9">${skeleton(6)}</td></tr>`;
    const q = new URLSearchParams({ prefix, limit: 200 });
    if (token) q.set('token', token);
    for (const [k, v] of Object.entries(filters)) if (v) q.set(k, v);
    const res = await api(`/api/bucket/${encodeURIComponent(bucket)}/objects?` + q);
    if (!res.ok) { $('#ob-rows').innerHTML = `<tr><td colspan="9">${errorState(res)}</td></tr>`; return; }
    const d = res.data;
    token = d.next_token;
    $('#ob-more').style.display = d.truncated ? '' : 'none';

    const folderRows = (d.prefixes || []).map(p => `
      <tr class="clickable folder" data-p="${esc(p)}">
        <td></td>
        <td colspan="7"><span style="margin-right:8px">📁</span><span class="cell-main">${esc(p.slice(prefix.length))}</span></td>
        <td></td></tr>`);
    const objRows = (d.objects || []).map(o => {
      const name = o.key.slice(prefix.length);
      if (!name) return '';
      const restore = o.restore_status ? (o.restore_status.IsRestoreInProgress ?
        '<span class="badge yellow">Restoring…</span>' : '<span class="badge green">Restored</span>') :
        (['GLACIER', 'DEEP_ARCHIVE'].includes(o.storage_class) ? '<span class="badge outline">Archived</span>' : '—');
      return `
      <tr class="clickable obj" data-key="${esc(o.key)}">
        <td class="select-col"><input type="checkbox" class="ob-sel" data-key="${esc(o.key)}"></td>
        <td><span style="margin-right:8px">🗎</span><span class="cell-main">${esc(name)}</span></td>
        <td class="num">${fmtBytes(o.size)}</td>
        <td class="small">${fmtDate(o.last_modified)}</td>
        <td>${classBadge(o.storage_class)}</td>
        <td>${restore}</td>
        <td class="mono small" title="${esc(o.etag)}">${esc((o.etag || '').slice(0, 10))}…</td>
        <td>${o.checksum_algorithm ? `<span class="badge blue">${esc(o.checksum_algorithm)}</span>` : '—'}</td>
        <td><button class="btn sm ghost row-menu" data-key="${esc(o.key)}">⋯</button></td>
      </tr>`;
    });
    const html = folderRows.join('') + objRows.join('');
    if (append) $('#ob-rows').insertAdjacentHTML('beforeend', html);
    else $('#ob-rows').innerHTML = html || `<tr><td colspan="9">${emptyState('∅', 'Empty prefix', 'No objects or folders here.')}</td></tr>`;
    loadedRows = append ? loadedRows.concat(d.objects || []) : (d.objects || []);
    $('#ob-count').textContent = `${loadedRows.length} object(s) loaded${d.truncated ? ' (more available)' : ''}`;
    $('#ob-info').textContent = prefix ? `prefix: ${prefix}` : '';

    bindRows();
  }

  function bindRows() {
    $$('#ob-rows tr.folder').forEach(tr => tr.onclick = () => nav(tr.dataset.p));
    $$('#ob-rows tr.obj').forEach(tr => tr.onclick = e => {
      if (e.target.closest('input') || e.target.closest('button')) return;
      location.href = `/object?bucket=${encodeURIComponent(bucket)}&key=${encodeURIComponent(tr.dataset.key)}`;
    });
    $$('.ob-sel').forEach(cb => cb.onchange = () => {
      cb.checked ? selected.set(cb.dataset.key, true) : selected.delete(cb.dataset.key);
      updateSel();
    });
    $$('.row-menu').forEach(btn => btn.onclick = () => rowMenu(btn.dataset.key));
  }

  function updateSel() {
    $('#btn-del-sel').classList.toggle('hidden', !selected.size);
    $('#btn-del-sel').textContent = `Delete selected (${selected.size})`;
  }

  function rowMenu(key) {
    S3X.drawer({
      title: key.split('/').pop(),
      body: `<div class="grid" style="gap:8px">
        <a class="btn" href="/object?bucket=${encodeURIComponent(bucket)}&key=${encodeURIComponent(key)}">Open detail</a>
        <button class="btn" id="dm-download">Download (presigned)</button>
        <button class="btn" id="dm-copy">Copy to…</button>
        <button class="btn" id="dm-move">Move to…</button>
        <button class="btn" id="dm-class">Change storage class</button>
        <a class="btn" href="/versions?bucket=${encodeURIComponent(bucket)}&prefix=${encodeURIComponent(key)}">Versions</a>
        <a class="btn" href="/checksums?bucket=${encodeURIComponent(bucket)}&key=${encodeURIComponent(key)}">Verify checksum</a>
        <button class="btn danger" id="dm-delete">Delete</button>
      </div>`,
      onOpen: (root, close) => {
        root.querySelector('#dm-download').onclick = async () => {
          const r = await api(`/api/object/download?bucket=${encodeURIComponent(bucket)}&key=${encodeURIComponent(key)}`);
          if (r.ok) window.open(r.url, '_blank'); else toast('Failed', S3X.errMsg(r), 'err');
        };
        root.querySelector('#dm-copy').onclick = () => { close(); copyMoveDialog(key, false); };
        root.querySelector('#dm-move').onclick = () => { close(); copyMoveDialog(key, true); };
        root.querySelector('#dm-class').onclick = () => { close(); classDialog(key); };
        root.querySelector('#dm-delete').onclick = async () => {
          close();
          const ok = await confirmModal({ title: 'Delete object', danger: true,
            warning: `Delete <b class="mono">${esc(key)}</b>? On versioned buckets this adds a delete marker; otherwise it is permanent.`,
            okLabel: 'Delete' });
          if (!ok) return;
          const r = await api('/api/object/delete', { method: 'POST', body: { bucket, key, confirm: true } });
          if (r.ok) { toast('Deleted', key, 'ok'); nav(prefix); } else toast('Failed', S3X.errMsg(r), 'err');
        };
      }
    });
  }

  async function copyMoveDialog(key, move) {
    const opts = await S3X.bucketOptions(bucket);
    S3X.modal({
      title: (move ? 'Move' : 'Copy') + ' object',
      body: `<div class="field"><label>Destination bucket</label><select class="input" id="cm-bucket">${opts}</select></div>
        <div class="field"><label>Destination key</label><input class="input" id="cm-key" value="${esc(key)}"></div>`,
      onOk: async (root, close) => {
        const dst_bucket = root.querySelector('#cm-bucket').value;
        const dst_key = root.querySelector('#cm-key').value;
        const path = move ? '/api/object/move' : '/api/object/copy';
        const r = await api(path, { method: 'POST', body: {
          src_bucket: bucket, src_key: key, dst_bucket, dst_key, confirm: true } });
        close();
        if (r.ok) { toast(move ? 'Moved' : 'Copied', `${key} → ${dst_bucket}/${dst_key}`, 'ok'); nav(prefix); }
        else toast('Failed', S3X.errMsg(r), 'err');
      }
    });
  }

  function classDialog(key) {
    const classes = ['STANDARD', 'STANDARD_IA', 'ONEZONE_IA', 'INTELLIGENT_TIERING', 'GLACIER_IR', 'GLACIER', 'DEEP_ARCHIVE'];
    S3X.modal({
      title: 'Change storage class',
      body: `<div class="field"><label>New storage class</label>
        <select class="input" id="sc-pick">${classes.map(c => `<option>${c}</option>`).join('')}</select>
        <div class="hint">Executed as an in-place self-copy; versioned buckets keep the old copy as a noncurrent version.</div></div>`,
      onOk: async (root, close) => {
        const storage_class = root.querySelector('#sc-pick').value;
        const r = await api('/api/object/storage-class', { method: 'POST', body: { bucket, key, storage_class, confirm: true } });
        close();
        if (r.ok) { toast('Storage class changed', `${key} → ${storage_class}`, 'ok'); nav(prefix); }
        else toast('Failed', S3X.errMsg(r), 'err');
      }
    });
  }

  $('#btn-adv-filter').onclick = () => {
    S3X.modal({
      title: 'Object filters (applied per page)',
      body: `
        <div class="form-row">
          <div class="field"><label>Regex</label><input class="input" id="ff-regex" value="${esc(filters.regex || '')}"></div>
          <div class="field"><label>Wildcard</label><input class="input" id="ff-wild" placeholder="*.log" value="${esc(filters.wildcard || '')}"></div>
        </div>
        <div class="form-row">
          <div class="field"><label>Min size (bytes)</label><input class="input" id="ff-min" type="number" value="${esc(filters.min_size || '')}"></div>
          <div class="field"><label>Max size (bytes)</label><input class="input" id="ff-max" type="number" value="${esc(filters.max_size || '')}"></div>
        </div>
        <div class="form-row">
          <div class="field"><label>Modified after</label><input class="input" id="ff-after" type="date" value="${esc(filters.modified_after || '')}"></div>
          <div class="field"><label>Modified before</label><input class="input" id="ff-before" type="date" value="${esc(filters.modified_before || '')}"></div>
        </div>
        <div class="field"><label>Storage class</label>
          <select class="input" id="ff-class"><option value="">Any</option>
          ${['STANDARD', 'STANDARD_IA', 'ONEZONE_IA', 'INTELLIGENT_TIERING', 'GLACIER_IR', 'GLACIER', 'DEEP_ARCHIVE'].map(c =>
            `<option ${filters.storage_class === c ? 'selected' : ''}>${c}</option>`).join('')}</select></div>`,
      onOk: (root, close) => {
        filters = {
          regex: root.querySelector('#ff-regex').value,
          wildcard: root.querySelector('#ff-wild').value,
          min_size: root.querySelector('#ff-min').value,
          max_size: root.querySelector('#ff-max').value,
          modified_after: root.querySelector('#ff-after').value,
          modified_before: root.querySelector('#ff-before').value,
          storage_class: root.querySelector('#ff-class').value,
        };
        const active = Object.entries(filters).filter(([, v]) => v).map(([k]) => k);
        $('#active-filters').textContent = active.length ? `filters: ${active.join(', ')}` : '';
        close(); nav(prefix);
      }
    });
  };

  $('#btn-upload').onclick = () => {
    if (!bucket) { toast('Pick a bucket first', '', 'warn'); return; }
    S3X.modal({
      title: 'Upload object',
      body: `<div class="field"><label>File</label><input type="file" id="up-file" class="input"></div>
        <div class="field"><label>Key prefix</label><input class="input" id="up-prefix" value="${esc(prefix)}"></div>
        <div id="up-progress" class="hidden"><div class="progress"><div class="bar striped" style="width:100%"></div></div>
        <div class="small muted" style="margin-top:4px">Uploading…</div></div>`,
      onOk: async (root, close) => {
        const f = root.querySelector('#up-file').files[0];
        if (!f) { toast('No file selected', '', 'warn'); return; }
        root.querySelector('#up-progress').classList.remove('hidden');
        const fd = new FormData();
        fd.append('file', f);
        fd.append('prefix', root.querySelector('#up-prefix').value);
        const r = await api(`/api/object/upload?bucket=${encodeURIComponent(bucket)}`, { method: 'POST', body: fd });
        close();
        if (r.ok) { toast('Uploaded', r.key, 'ok'); nav(prefix); } else toast('Upload failed', S3X.errMsg(r), 'err');
      }
    });
  };

  $('#btn-del-sel').onclick = async () => {
    const keys = [...selected.keys()];
    const ok = await confirmModal({
      title: `Delete ${keys.length} object(s)`, danger: true, typeToConfirm: 'DELETE',
      warning: `This deletes <b>${keys.length}</b> object(s) from <b>${esc(bucket)}</b>.`,
      body: `<div class="code-block" style="max-height:160px">${keys.slice(0, 40).map(esc).join('\n')}${keys.length > 40 ? '\n…' : ''}</div>`,
      okLabel: 'Delete all'
    });
    if (!ok) return;
    const r = await api('/api/object/delete', { method: 'POST', body: {
      bucket, items: keys.map(k => ({ key: k })), confirm: true } });
    if (r.ok) {
      const errs = (r.data && r.data.errors) || [];
      toast('Bulk delete finished', `${keys.length - errs.length} deleted, ${errs.length} failed`, errs.length ? 'warn' : 'ok');
      selected.clear(); updateSel(); nav(prefix);
    } else toast('Failed', S3X.errMsg(r), 'err');
  };

  $('#ob-more').onclick = () => load(true);
  $('#ob-prefix-input').addEventListener('keydown', e => { if (e.key === 'Enter') nav(e.target.value); });
  $('#ob-sel-all').onchange = e => {
    $$('.ob-sel').forEach(cb => { cb.checked = e.target.checked;
      cb.checked ? selected.set(cb.dataset.key, true) : selected.delete(cb.dataset.key); });
    updateSel();
  };

  (async function init() {
    const sel = $('#ob-bucket');
    sel.insertAdjacentHTML('beforeend', await S3X.bucketOptions(bucket));
    sel.value = bucket;
    sel.onchange = () => { bucket = sel.value; nav(''); };
    $('#ob-prefix-input').value = prefix;
    window.addEventListener('s3x:refresh', () => nav(prefix));
    load();
  })();
})();
