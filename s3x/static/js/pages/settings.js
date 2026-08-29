(function () {
  const { $, api, esc, toast } = S3X;

  async function load() {
    const [profiles, settings] = await Promise.all([api('/api/profiles'), api('/api/settings')]);
    $('#s-profiles').innerHTML = (profiles.profiles || []).map(p => `
      <div style="display:flex;align-items:center;gap:8px;padding:7px 0;border-bottom:1px solid var(--border)">
        <span class="mono">${esc(p.name)}</span>
        ${p.active ? '<span class="badge green">active</span>' : `<button class="btn sm ghost" data-p="${esc(p.name)}">Use</button>`}
      </div>`).join('');
    S3X.$$('#s-profiles [data-p]').forEach(b => b.onclick = async () => {
      await api('/api/profile', { method: 'POST', body: { profile: b.dataset.p === '(default chain)' ? null : b.dataset.p } });
      toast('Profile switched', b.dataset.p, 'ok');
      setTimeout(() => location.reload(), 500);
    });

    const cfg = settings.config || {};
    $('#s-config').innerHTML = '<dl class="kv">' + Object.entries(cfg).map(([k, v]) =>
      `<dt>${esc(k)}</dt><dd class="mono">${esc(String(v))}</dd>`).join('') + '</dl>';
    $('#s-pricing').value = JSON.stringify(settings.pricing || {}, null, 2);
  }

  $('#s-save-pricing').onclick = async () => {
    let pricing;
    try { pricing = JSON.parse($('#s-pricing').value); }
    catch (e) { toast('Invalid JSON', e.message, 'err'); return; }
    const res = await api('/api/settings/pricing', { method: 'POST', body: { pricing } });
    res.ok ? toast('Pricing saved', 'New estimates take effect immediately', 'ok') : toast('Failed', S3X.errMsg(res), 'err');
  };

  window.addEventListener('s3x:refresh', load);
  load();
})();
