/* Atelier AI — Interactive Chat Model Selector with Per-Model ON/OFF Toggles */
window.modelToggler = (() => {
  const KEY = 'studio.disabled_models.v1';
  let popEl = null;

  function getDisabled() {
    try {
      const d = JSON.parse(localStorage.getItem(KEY) || '[]');
      return new Set(Array.isArray(d) ? d : []);
    } catch { return new Set(); }
  }
  function saveDisabled(set) {
    try { localStorage.setItem(KEY, JSON.stringify([...set])); } catch {}
  }
  function isDisabled(key) { return getDisabled().has(key); }

  function listChatModels() {
    const ckpts = (localScan?.models?.checkpoints || [])
      .filter(c => !c.family || ['SDXL', 'Unknown'].includes(c.family))
      .map(c => ({ key: c.name, label: c.stem || c.name, group: 'Image Checkpoints' }));
    const diffs = (localScan?.models?.diffusion_models || [])
      .filter(d => d.ready && ['wan_i2v','wan_camera','upscaler','wan_ti2v','qwen_image_edit','trellis2','flux','krea2','z_image','minimax_h3_fl2va','minimax_h3_ref2va'].includes(d.family) && !/low[-_]noise/i.test(d.name))
      .map(d => ({
        key: 'diff:' + d.name,
        label: (d.label || d.stem || d.name).replace('High Noise', '').trim(),
        group: 'Diffusion & Video',
      }));
    return [...ckpts, ...diffs];
  }

  function currentLabel() {
    if (!composerCkpt) return 'Auto model';
    const all = listChatModels();
    const hit = all.find(m => m.key === composerCkpt);
    return hit ? hit.label.slice(0, 24) : composerCkpt.replace(/^diff:/, '').slice(0, 24);
  }

  function close() {
    if (popEl) { popEl.remove(); popEl = null; }
  }

  function syncTrigger() {
    const lbl = document.getElementById('mtBtnLabel');
    if (lbl) lbl.textContent = currentLabel();
  }

  function toggleModel(key, ev) {
    if (ev) ev.stopPropagation();
    const dis = getDisabled();
    if (dis.has(key)) dis.delete(key);
    else {
      dis.add(key);
      if (composerCkpt === key) { composerCkpt = ''; syncTrigger(); }
    }
    saveDisabled(dis);
    renderPopover();
  }

  function pick(key) {
    composerCkpt = key;
    syncTrigger();
    close();
    toast(key ? `Model: ${currentLabel()}` : 'Model: Auto (Studio picks best)');
  }

  function renderPopover() {
    if (!popEl) return;
    const all = listChatModels();
    const dis = getDisabled();
    const activeCount = all.filter(m => !dis.has(m.key)).length;
    const groups = [...new Set(all.map(m => m.group))];

    popEl.innerHTML = `
      <div class="mt-head">
        <b>Models</b>
        <small>${all.length ? `${activeCount}/${all.length} ON` : '0 scanned'}</small>
      </div>
      <button class="mt-row ${!composerCkpt ? 'selected' : ''}" onclick="modelToggler.pick('')">
        <span class="mt-name">✦ Auto model <small>(picks best enabled)</small></span>
        <span class="mt-badge">AUTO</span>
      </button>
      ${all.length ? groups.map(g => `
        <div class="mt-group">${esc(g)}</div>
        ${all.filter(m => m.group === g).map(m => {
          const off = dis.has(m.key);
          return `<div class="mt-row ${composerCkpt === m.key ? 'selected' : ''} ${off ? 'is-off' : ''}" onclick="${off ? '' : `modelToggler.pick('${esc(m.key)}')`}">
            <span class="mt-name" title="${esc(m.key)}">${esc(m.label)}</span>
            <button type="button" class="mt-switch ${off ? '' : 'on'}" role="switch" aria-checked="${!off}" title="${off ? 'Enable model' : 'Disable model'}" onclick="modelToggler.toggleModel('${esc(m.key)}', event)"><i></i></button>
          </div>`;
        }).join('')}`).join('') : `
        <div class="hint" style="padding:12px 10px;text-align:center">
          No models scanned yet.<br>
          <button class="btn sm primary" style="margin-top:8px" onclick="modelToggler.close();go('settings')">Set Models Folder →</button>
        </div>`}
      ${all.length ? `<div class="mt-foot">
        <button class="btn sm" onclick="modelToggler.enableAll()">All ON</button>
        <button class="btn sm" onclick="modelToggler.close();refreshAll()">↻ Rescan</button>
      </div>` : ''}`;
  }

  function open(btn, ev) {
    if (ev) ev.stopPropagation();
    if (popEl) { close(); return; }
    const el = document.createElement('div');
    el.className = 'mt-popover';
    document.body.appendChild(el);
    popEl = el;
    renderPopover();
    const r = btn.getBoundingClientRect();
    const pw = Math.min(340, window.innerWidth - 20);
    el.style.width = pw + 'px';
    el.style.left = Math.max(10, Math.min(r.left, window.innerWidth - pw - 10)) + 'px';
    el.style.bottom = (window.innerHeight - r.top + 8) + 'px';
  }

  function enableAll() {
    saveDisabled(new Set());
    renderPopover();
    toast('All models enabled');
  }

  document.addEventListener('click', e => {
    if (popEl && !popEl.contains(e.target) && !e.target.closest('.mt-trigger')) close();
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });

  return { open, close, pick, toggleModel, enableAll, isDisabled, currentLabel, syncTrigger, listChatModels };
})();
