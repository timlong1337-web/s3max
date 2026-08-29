(function () {
  const { $, $$, api, esc, toast, fmtCount, fmtDate, skeleton, emptyState, errorState, statusBadge, confirmModal } = S3X;

  async function load() {
    $('#batch-jobs').innerHTML = skeleton(4);
    const res = await api('/api/batch/jobs');
    if (!res.ok) { $('#batch-jobs').innerHTML = errorState(res); return; }
    const items = res.data || [];
    $('#batch-jobs').innerHTML = items.length ? `<div class="table-wrap"><table class="tbl"><thead><tr>
      <th>Job</th><th>Operation</th><th>Status</th><th>Priority</th><th>Tasks</th><th>Succeeded / Failed</th><th>Created</th><th>Actions</th></tr></thead><tbody>` +
      items.map(j => `<tr>
        <td><div class="cell-main mono small">${esc(j.job_id)}</div><div class="cell-sub">${esc(j.description || '')}</div></td>
        <td><span class="badge accent">${esc(j.operation || '')}</span></td>
        <td>${statusBadge(j.status)}</td><td class="num">${j.priority ?? ''}</td>
        <td class="num">${j.total_tasks != null ? fmtCount(j.total_tasks) : '—'}</td>
        <td class="num">${j.succeeded ?? '—'} / <span style="color:${j.failed ? 'var(--red)' : 'inherit'}">${j.failed ?? '—'}</span></td>
        <td class="small">${fmtDate(j.created)}</td>
        <td style="white-space:nowrap">
          ${j.status === 'Suspended' ? `<button class="btn sm primary" data-s="Ready" data-j="${esc(j.job_id)}">Activate</button>` : ''}
          ${['Active', 'Ready'].includes(j.status) ? `<button class="btn sm danger" data-s="Cancelled" data-j="${esc(j.job_id)}">Cancel</button>` : ''}
        </td></tr>`).join('') + '</tbody></table></div>'
      : emptyState('≣', 'No batch jobs', 'Create one — S3X writes the CSV manifest to S3 and creates the job with AWS-side confirmation enabled.');
    $$('#batch-jobs [data-s]').forEach(b => b.onclick = async () => {
      const ok = await confirmModal({ title: `${b.dataset.s === 'Cancelled' ? 'Cancel' : 'Activate'} batch job`,
        danger: b.dataset.s === 'Cancelled',
        warning: `Set job <span class="mono">${esc(b.dataset.j)}</span> to <b>${esc(b.dataset.s)}</b>?`, okLabel: 'Confirm' });
      if (!ok) return;
      const r = await api(`/api/batch/job/${b.dataset.j}/status`, { method: 'POST', body: { status: b.dataset.s } });
      r.ok ? (toast('Status updated', '', 'ok'), load()) : toast('Failed', S3X.errMsg(r), 'err');
    });
  }

  $('#btn-new-batch').onclick = async () => {
    const opts = await S3X.bucketOptions('');
    S3X.modal({
      title: 'Create S3 Batch Operations job', wide: true,
      body: `
        <div class="form-row">
          <div class="field"><label>Operation</label><select class="input" id="bo-kind">
            <option value="copy">Copy objects</option>
            <option value="tag">Replace object tags</option>
            <option value="delete_tagging">Delete object tags</option>
            <option value="restore">Initiate restore</option>
            <option value="legal_hold">Set legal hold</option>
            <option value="retention">Set retention</option></select></div>
          <div class="field"><label>Region (optional)</label><input class="input" id="bo-region" placeholder="bucket region"></div>
        </div>
        <div class="field"><label>Objects (one per line: <span class="mono">bucket,key</span> or <span class="mono">bucket,key,versionId</span>)</label>
          <textarea class="input" id="bo-items" rows="6" placeholder="my-bucket,path/file1.dat"></textarea></div>
        <div class="form-row">
          <div class="field"><label>Manifest bucket</label><select class="input" id="bo-manifest">${opts}</select>
            <div class="hint">CSV manifest is written to s3x-batch-manifests/ in this bucket</div></div>
          <div class="field"><label>Report bucket</label><select class="input" id="bo-report">${opts}</select></div>
        </div>
        <div class="field"><label>Batch Operations IAM role ARN</label>
          <input class="input" id="bo-role" placeholder="arn:aws:iam::123456789012:role/s3-batch-role">
          <div class="hint">The role S3 Batch Operations assumes — S3X never bypasses IAM.</div></div>
        <div class="field" id="bo-opts-wrap"><label>Operation options (JSON)</label>
          <textarea class="input" id="bo-opts" rows="3">{}</textarea>
          <div class="hint">copy: {"target_bucket":"...","target_prefix":"...","storage_class":"..."} · tag: {"tags":{"k":"v"}} · restore: {"days":7,"tier":"Bulk"}</div></div>
        <div class="field"><label>Description</label><input class="input" id="bo-desc" value="S3X batch job"></div>`,
      onOk: async (root, close) => {
        let options;
        try { options = JSON.parse(root.querySelector('#bo-opts').value || '{}'); }
        catch (e) { toast('Options JSON invalid', e.message, 'err'); return; }
        const items = root.querySelector('#bo-items').value.split('\n').map(l => l.trim()).filter(Boolean).map(l => {
          const p = l.split(',');
          return { bucket: p[0], key: p[1], version_id: p[2] || undefined };
        }).filter(i => i.bucket && i.key);
        if (!items.length) { toast('No objects listed', '', 'warn'); return; }
        const body = {
          kind: root.querySelector('#bo-kind').value, options, items,
          manifest_bucket: root.querySelector('#bo-manifest').value,
          report_bucket: root.querySelector('#bo-report').value,
          role_arn: root.querySelector('#bo-role').value,
          description: root.querySelector('#bo-desc').value,
          region: root.querySelector('#bo-region').value || undefined,
        };
        // preview first
        const preview = await api('/api/batch/create', { method: 'POST', body });
        if (preview.error) { toast('Failed', S3X.errMsg(preview), 'err'); return; }
        close();
        const ok = await confirmModal({
          title: 'Confirm batch job', danger: true,
          warning: `Create an S3 Batch Operations job (<b>${esc(body.kind)}</b>) over <b>${items.length}</b> object(s)?
            The job is created with AWS-side confirmation required — it stays Suspended until activated.`,
          okLabel: 'Create job' });
        if (!ok) return;
        const res = await api('/api/batch/create', { method: 'POST', body: { ...body, confirm: true } });
        if (res.ok) { toast('Batch job created', (res.data && res.data.JobId) || '', 'ok'); load(); }
        else toast('Failed', S3X.errMsg(res), 'err');
      }
    });
  };

  $('#btn-reload').onclick = load;
  window.addEventListener('s3x:refresh', load);
  load();
})();
