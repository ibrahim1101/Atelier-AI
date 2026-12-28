/* LU-inspired extensions for Atelier AI:
 * - Collapsible Thinking Mode trace renderer
 * - Civitai model & LoRA browser + safe local downloader
 * - Local/WireGuard phone pairing endpoint helper
 */
(function () {
  let civItems = [];
  let civDownloads = [];
  let civQuery = '';
  let civKind = 'all';
  let civBase = '';
  let civSort = 'Most Downloaded';
  let civNsfw = false;
  let civBusy = false;
  let civErr = '';
  let civTimer = null;
  let remoteInfo = null;
  let wfProfiles = [];
  let wfGrouped = {};
  let wfTemplates = [];
  let wfLoaded = false;
  let _lastProfilesSig = '';
  let _lastDownloadsSig = '';
  let _lastUpdatesSig = '';
  let updState = null;
  let updBusy = false;
  let dynPaths = [];
  let dynEndpoints = [];
  let dynLoaded = false;
  let epStatuses = {};

  async function loadDynamicConfig() {
    try {
      const [pr, er] = await Promise.all([api('paths'), api('endpoints')]);
      dynPaths = pr.paths || [];
      dynEndpoints = er.endpoints || [];
      dynLoaded = true;
      const box = document.getElementById('dynamicPathsEndpointsBox');
      if (box) box.innerHTML = dynamicConfigHtml();
    } catch (_) {}
  }

  async function addPath() {
    const inp = document.getElementById('dynPathInput');
    const kindSel = document.getElementById('dynPathKind');
    const path = (inp?.value || '').trim();
    if (!path) return toast('Enter a folder or executable path');
    try {
      const r = await api('paths', 'POST', { path, kind: kindSel?.value || 'auto' });
      inp.value = '';
      toast(`Added & auto-sorted (${r.entry.kind})`);
      await loadDynamicConfig();
      if (typeof refreshAll === 'function') refreshAll();
    } catch (e) { toast(e.message); }
  }

  async function removePath(pid) {
    try {
      await api(`paths/${encodeURIComponent(pid)}`, 'DELETE');
      await loadDynamicConfig();
      toast('Path removed');
    } catch (e) { toast(e.message); }
  }

  async function scanAllPaths() {
    try {
      const r = await api('paths/scan', 'POST');
      if (typeof localScan !== 'undefined') localScan = r;
      const total = Object.values(r.counts || {}).reduce((a, b) => a + Number(b || 0), 0);
      toast(`Auto-scanned all paths (${total} files ready)`);
    } catch (e) { toast(e.message); }
  }

  async function addEndpoint() {
    const urlInp = document.getElementById('dynEpUrl');
    const lblInp = document.getElementById('dynEpLabel');
    const kindSel = document.getElementById('dynEpKind');
    const url = (urlInp?.value || '').trim();
    if (!url) return toast('Enter an endpoint URL');
    try {
      await api('endpoints', 'POST', { url, label: (lblInp?.value || '').trim(), kind: kindSel?.value || 'custom' });
      urlInp.value = '';
      if (lblInp) lblInp.value = '';
      await loadDynamicConfig();
      toast('Endpoint added');
    } catch (e) { toast(e.message); }
  }

  async function removeEndpoint(eid) {
    try {
      await api(`endpoints/${encodeURIComponent(eid)}`, 'DELETE');
      await loadDynamicConfig();
      toast('Endpoint removed');
    } catch (e) { toast(e.message); }
  }

  async function testEndpoint(eid, url) {
    epStatuses[eid] = 'testing';
    const box = document.getElementById('dynamicPathsEndpointsBox');
    if (box) box.innerHTML = dynamicConfigHtml();
    try {
      const r = await api('endpoints/test', 'POST', { url });
      epStatuses[eid] = r.ok ? 'ok' : 'fail';
      toast(r.ok ? `Online (${r.status})` : `Offline: ${r.error || 'unreachable'}`);
    } catch (e) {
      epStatuses[eid] = 'fail';
      toast(e.message);
    }
    const box2 = document.getElementById('dynamicPathsEndpointsBox');
    if (box2) box2.innerHTML = dynamicConfigHtml();
  }

  function dynamicConfigHtml() {
    if (!dynLoaded) loadDynamicConfig();
    const pathRows = dynPaths.length
      ? dynPaths.map(p => `<div class="dyn-row">
          <div style="min-width:0;flex:1">
            <b>${esc(p.label || 'Folder')}</b> <span class="chip">${esc(p.kind || 'auto')}</span>
            ${p.exists ? '' : '<span class="chip bad">Missing</span>'}
            <div class="hint" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(p.path)}</div>
          </div>
          <button class="btn sm danger" onclick="luFeatures.removePath('${esc(p.id)}')">Delete</button>
        </div>`).join('')
      : '<p class="hint" style="margin:6px 0">Add any folder containing models, LoRAs, audio, or workflows — Studio scans &amp; assigns them automatically.</p>';

    const epRows = dynEndpoints.map(ep => {
      const st = epStatuses[ep.id];
      const dotCls = st === 'ok' ? '' : (st === 'fail' ? 'bad' : 'warn');
      return `<div class="dyn-row">
        <div style="min-width:0;flex:1">
          <span class="dot ${st ? dotCls : 'warn'}" style="display:inline-block;margin-right:6px"></span>
          <b>${esc(ep.label)}</b> <span class="chip">${esc(ep.kind)}</span>
          <div class="hint" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap"><code>${esc(ep.url)}</code></div>
        </div>
        <div class="flex" style="gap:6px">
          <button class="btn sm" onclick="luFeatures.testEndpoint('${esc(ep.id)}','${esc(ep.url)}')">${st === 'testing' ? '…' : 'Test'}</button>
          ${ep.builtin ? '' : `<button class="btn sm danger" onclick="luFeatures.removeEndpoint('${esc(ep.id)}')">Delete</button>`}
        </div>
      </div>`;
    }).join('');

    return `
      <div class="dyn-section">
        <div class="flex between" style="margin-bottom:6px;gap:8px;flex-wrap:wrap">
          <b>Dynamic Paths</b>
          <button class="btn sm" onclick="luFeatures.scanAllPaths()">↻ Auto-Scan All</button>
        </div>
        <div class="dyn-bar">
          <input id="dynPathInput" placeholder="Paste any folder path (models, LoRAs, audio, workflows…)" onkeydown="if(event.key==='Enter')luFeatures.addPath()">
          <select id="dynPathKind" class="mini-select">
            <option value="auto">Auto-detect</option>
            <option value="models">Models</option>
            <option value="workflows">Workflows</option>
            <option value="outputs">Outputs</option>
            <option value="executable">Tool / App</option>
          </select>
          <button class="btn sm primary" onclick="luFeatures.addPath()">＋ Add Path</button>
        </div>
        ${pathRows}
      </div>
      <div class="line"></div>
      <div class="dyn-section">
        <b style="display:block;margin-bottom:6px">Dynamic Endpoints</b>
        <div class="dyn-bar">
          <input id="dynEpUrl" placeholder="http://host:port (Ollama, ComfyUI, LM Studio…)" onkeydown="if(event.key==='Enter')luFeatures.addEndpoint()">
          <input id="dynEpLabel" placeholder="Label" style="max-width:120px">
          <select id="dynEpKind" class="mini-select">
            <option value="ollama">Ollama</option>
            <option value="comfyui">ComfyUI</option>
            <option value="openai_compat">OpenAI-compat</option>
            <option value="custom">Custom</option>
          </select>
          <button class="btn sm primary" onclick="luFeatures.addEndpoint()">＋ Add</button>
        </div>
        ${epRows}
      </div>`;
  }

  async function loadProfiles(forceRender = false) {
    try {
      const res = await api('workflow-profiles');
      const sig = JSON.stringify(res.profiles || []);
      const changed = sig !== _lastProfilesSig;
      _lastProfilesSig = sig;
      wfProfiles = res.profiles || [];
      wfGrouped = res.grouped || {};
      wfLoaded = true;
      if ((changed || forceRender) && page === 'tools' && toolTab === 'profiles') render();
    } catch (e) {
      if (forceRender) toast(e.message || 'Could not load workflow profiles');
    }
  }

  async function loadTemplates() {
    if (wfTemplates.length) return wfTemplates;
    try {
      const res = await api('workflow-profiles/templates');
      wfTemplates = res.templates || [];
    } catch (_) {}
    return wfTemplates;
  }

  function applyTemplate(id) {
    const t = wfTemplates.find(x => x.id === id);
    if (!t) return;
    const inp = document.getElementById('composerInput');
    if (inp) {
      inp.value = t.prompt;
      inp.focus();
    }
    if (typeof composerMode !== 'undefined') composerMode = 'video';
    if (typeof composerAspect !== 'undefined' && t.aspect) composerAspect = t.aspect;
    if (typeof composerMenuOpen !== 'undefined') composerMenuOpen = false;
    toast(`Loaded template: ${t.title}`);
    render();
  }

  function templatesHtml() {
    if (!wfTemplates.length) {
      loadTemplates().then(() => {
        const el = document.getElementById('h3TemplatesSelect');
        if (el && wfTemplates.length) {
          el.innerHTML = '<option value="">Choose H3 template…</option>' +
            wfTemplates.map(t => `<option value="${esc(t.id)}">${esc(t.title)}</option>`).join('');
        }
      });
    }
    return `<div class="cmenu-row">
      <label>Prompt template</label>
      <select class="mini-select" id="h3TemplatesSelect" onchange="if(this.value){luFeatures.applyTemplate(this.value);this.value='';}">
        <option value="">Choose template…</option>
        ${wfTemplates.map(t => `<option value="${esc(t.id)}">${esc(t.title)}</option>`).join('')}
      </select>
    </div>`;
  }

  async function importWorkflowFile(file) {
    if (!file) return;
    try {
      const text = await file.text();
      const json = JSON.parse(text);
      const res = await api('workflow-profiles/import', 'POST', {
        name: file.name.replace(/\.json$/i, ''),
        workflow: json,
      });
      const p = res.profile;
      const missing = (p && p.missing_nodes && p.missing_nodes.length)
        ? ` (${p.missing_nodes.length} custom node(s) missing in ComfyUI)`
        : '';
      toast(`Assigned profile "${p.name}" to ${(p.models || []).length || 1} model(s)${missing}`);
      await loadProfiles();
    } catch (e) {
      toast(e.message || 'Could not import workflow JSON');
    }
  }

  async function setDefaultProfile(pid) {
    try {
      await api(`workflow-profiles/${encodeURIComponent(pid)}/default`, 'POST');
      toast('Set as default profile for its model(s)');
      await loadProfiles();
    } catch (e) { toast(e.message); }
  }

  async function deleteProfile(pid) {
    if (!confirm('Remove this workflow profile?')) return;
    try {
      await api(`workflow-profiles/${encodeURIComponent(pid)}`, 'DELETE');
      toast('Workflow profile removed');
      await loadProfiles();
    } catch (e) { toast(e.message); }
  }

  function profilesTabHtml() {
    if (!wfLoaded) loadProfiles();
    const groups = Object.entries(wfGrouped || {});
    const groupHtml = groups.length ? groups.map(([modelName, list]) => `
      <div class="panel" style="margin-bottom:14px">
        <div class="flex between" style="margin-bottom:10px;gap:8px;flex-wrap:wrap">
          <div>
            <b style="font-size:14.5px">${esc(modelName)}</b>
            <div class="hint">${list.length} assigned profile${list.length === 1 ? '' : 's'} — Studio picks the best match automatically.</div>
          </div>
          <span class="chip accent">${list.length}</span>
        </div>
        ${list.map(p => {
          const t = p.tuning || {};
          const spec = [
            t.sampler_name && `sampler: ${t.sampler_name}`,
            t.scheduler && `sched: ${t.scheduler}`,
            t.steps != null && `${t.steps} steps`,
            t.cfg != null && `cfg: ${t.cfg}`,
            t.ref_image_size && `ref: ${t.ref_image_size}`,
            (t.loras || []).length && `${t.loras.length} LoRA(s)`,
          ].filter(Boolean).join(' · ');
          return `<div class="wp-card">
            <div class="flex between" style="gap:8px;flex-wrap:wrap">
              <div>
                <b>${esc(p.name)}</b>
                ${p.is_default ? '<span class="chip ok">Default</span>' : ''}
                ${p.builtin ? '<span class="chip">Built-in</span>' : ''}
                <span class="chip">${p.has_runnable_graph ? 'API Graph' : 'Auto-Tuning'}</span>
              </div>
              <div class="flex" style="gap:6px">
                ${!p.is_default ? `<button class="btn sm" onclick="luFeatures.setDefaultProfile('${esc(p.id)}')">Make Default</button>` : ''}
                ${!p.builtin ? `<button class="btn sm danger" onclick="luFeatures.deleteProfile('${esc(p.id)}')">Delete</button>` : ''}
              </div>
            </div>
            <div class="hint" style="margin-top:4px">${esc(spec || 'No sampling overrides detected')}</div>
            <div class="chip-row" style="margin-top:6px">${(p.tags || []).map(tag => `<span class="chip">${esc(tag)}</span>`).join('')}</div>
          </div>`;
        }).join('')}
      </div>`).join('') : '<div class="panel hint">No workflow profiles yet. Upload any ComfyUI workflow JSON above and Studio will auto-assign it to its model(s).</div>';

    return `
      <div class="panel" style="margin-bottom:14px">
        <div class="flex between" style="gap:10px;flex-wrap:wrap;align-items:center">
          <div>
            <h3 style="margin:0">Auto Workflow Profiles</h3>
            <p class="hint" style="margin:3px 0 0">Drop any ComfyUI JSON (API or UI export). Studio automatically detects the model, LoRAs, sampler, scheduler, steps &amp; CFG — and assigns profiles to each model automatically. Chat stays simple.</p>
          </div>
          <label class="btn primary sm" style="cursor:pointer">
            ＋ Import Workflow JSON
            <input type="file" accept=".json" hidden onchange="if(this.files[0]){luFeatures.importWorkflowFile(this.files[0]);this.value='';}">
          </label>
        </div>
      </div>
      ${groupHtml}`;
  }

  function initTheme() {
    let saved = 'dark';
    try { saved = localStorage.getItem('studio_theme') || 'dark'; } catch (_) {}
    document.documentElement.setAttribute('data-theme', saved);
  }

  function toggleTheme() {
    const cur = document.documentElement.getAttribute('data-theme') || 'dark';
    const next = cur === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    try { localStorage.setItem('studio_theme', next); } catch (_) {}
    toast(`Switched to ${next} theme`);
  }

  function stepAsset(delta) {
    if (typeof assets === 'undefined' || !Array.isArray(assets) || !assets.length || !selectedAssetId) return;
    const idx = assets.findIndex(a => a.id === selectedAssetId);
    if (idx < 0) return;
    const next = assets[(idx + delta + assets.length) % assets.length];
    if (next) openAsset(next.id);
  }

  function restoreInChat(assetId) {
    const a = (assets || []).find(x => x.id === assetId);
    if (!a) return;
    const meta = (typeof a.metadata === 'string' ? (() => { try { return JSON.parse(a.metadata); } catch { return {}; } })() : a.metadata) || {};
    const prompt = meta.user_prompt || meta.prompt_used || meta.prompt || '';
    if (typeof go === 'function') go('chat');
    setTimeout(() => {
      const inp = document.getElementById('composerInput');
      if (inp && prompt) { inp.value = prompt; inp.focus(); }
      if (meta.seed != null && typeof composerSeed !== 'undefined') composerSeed = String(meta.seed);
      toast(prompt ? 'Restored prompt & seed in Chat' : 'Opened Chat (no saved prompt on this file)');
    }, 60);
  }

  initTheme();
  window.addEventListener('keydown', e => {
    if (page !== 'gallery' || !selectedAssetId) return;
    if (e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
    if (document.querySelector('.retouch-overlay.open')) return;
    if (e.key === 'ArrowLeft') stepAsset(-1);
    if (e.key === 'ArrowRight') stepAsset(1);
  });

  function tierBadge(t) {
    if (!t || !t.tier) return '';
    const map = {
      fast: 'ok',
      fit: 'accent',
      offload: 'warn',
      heavy: 'bad',
    };
    return `<span class="chip ${map[t.tier] || ''}">${esc(t.label || t.tier)}</span>`;
  }

  function renderThinking(meta) {
    const t = meta && typeof meta.thinking === 'string' ? meta.thinking.trim() : '';
    if (!t) return '';
    return `<details class="thinking-box">
      <summary>💭 Reasoning trace</summary>
      <pre>${esc(t)}</pre>
    </details>`;
  }

  function civitaiTabHtml() {
    const dlHtml = civDownloads.length
      ? `<div class="panel" style="margin-bottom:14px">
          <h3 style="margin-bottom:8px">Active &amp; Recent Downloads</h3>
          ${civDownloads.map(d => {
            const mb = (Number(d.bytes_done || 0) / (1024 * 1024)).toFixed(1);
            const tot = d.bytes_total ? (Number(d.bytes_total) / (1024 * 1024)).toFixed(1) + ' MB' : '…';
            return `<div class="item" style="margin-bottom:8px">
              <div class="flex between">
                <b>${esc(d.filename)}</b>
                <span class="chip ${d.status === 'completed' ? 'ok' : d.status === 'failed' ? 'bad' : 'accent'}">${esc(d.status.toUpperCase())}${d.status === 'downloading' ? ` ${d.pct}%` : ''}</span>
              </div>
              <small>${esc(d.category)} · ${mb} / ${tot}${d.error ? ' · ' + esc(d.error) : ''}</small>
              ${d.status === 'downloading' ? `<div class="prog-wrap"><div class="prog-bar" style="width:${d.pct}%"></div></div>` : ''}
            </div>`;
          }).join('')}
        </div>`
      : '';

    const cards = civItems.map((it, idx) => `
      <div class="civ-card">
        <div class="civ-thumb">${it.thumbnail ? `<img loading="lazy" src="${esc(it.thumbnail)}" alt="">` : '<div class="civ-noimg">No preview</div>'}</div>
        <div class="civ-body">
          <div class="flex between" style="gap:6px;align-items:flex-start">
            <b class="civ-title" title="${esc(it.name)}">${esc(it.name)}</b>
            <span class="chip">${esc(it.type)}</span>
          </div>
          <div class="civ-meta">
            <span>${esc(it.base_model || 'Unknown')}</span>
            <span>· ${esc(it.size_gb)} GB</span>
            ${it.rating ? `<span>· ★ ${esc(it.rating)}</span>` : ''}
          </div>
          <div class="chip-row" style="margin:6px 0">${tierBadge(it.vram_tier)}${it.nsfw ? '<span class="chip warn">NSFW</span>' : ''}</div>
          ${it.trained_words?.length ? `<div class="hint" style="margin-bottom:6px;font-size:11px">Trigger: <code>${esc(it.trained_words.slice(0, 3).join(', '))}</code></div>` : ''}
          <div class="actions" style="margin-top:auto">
            <button class="btn sm primary" onclick="luFeatures.download(${idx})">⬇ Download</button>
            <a class="btn sm" href="${esc(it.page_url)}" target="_blank" rel="noopener">Page ↗</a>
          </div>
        </div>
      </div>`).join('');

    return `
      ${dlHtml}
      <div class="panel" style="margin-bottom:14px">
        <div class="flex between" style="gap:8px;flex-wrap:wrap;margin-bottom:10px">
          <div>
            <h3 style="margin:0">Civitai Model &amp; LoRA Browser</h3>
            <p class="hint" style="margin:2px 0 0">Downloads directly into your Models folder with SHA-256 verification and GPU VRAM badges.</p>
          </div>
        </div>
        <div class="civ-bar">
          <input class="field" id="civSearchInput" placeholder="Search SDXL, anime, realism, character LoRA…" value="${esc(civQuery)}" onkeydown="if(event.key==='Enter')luFeatures.search()">
          <select class="mini-select" onchange="luFeatures.setFilter('kind',this.value)">
            <option value="all" ${civKind === 'all' ? 'selected' : ''}>All</option>
            <option value="lora" ${civKind === 'lora' ? 'selected' : ''}>LoRAs</option>
            <option value="checkpoint" ${civKind === 'checkpoint' ? 'selected' : ''}>Checkpoints</option>
          </select>
          <select class="mini-select" onchange="luFeatures.setFilter('base',this.value)">
            <option value="" ${civBase === '' ? 'selected' : ''}>Any Base</option>
            <option value="SDXL 1.0" ${civBase === 'SDXL 1.0' ? 'selected' : ''}>SDXL 1.0</option>
            <option value="Pony" ${civBase === 'Pony' ? 'selected' : ''}>Pony</option>
            <option value="Illustrious" ${civBase === 'Illustrious' ? 'selected' : ''}>Illustrious</option>
            <option value="Flux.1 D" ${civBase === 'Flux.1 D' ? 'selected' : ''}>FLUX.1 D</option>
          </select>
          <select class="mini-select" onchange="luFeatures.setFilter('sort',this.value)">
            <option value="Most Downloaded" ${civSort === 'Most Downloaded' ? 'selected' : ''}>Popular</option>
            <option value="Highest Rated" ${civSort === 'Highest Rated' ? 'selected' : ''}>Top Rated</option>
            <option value="Newest" ${civSort === 'Newest' ? 'selected' : ''}>Newest</option>
          </select>
          <label class="hint" style="display:flex;align-items:center;gap:4px;cursor:pointer;white-space:nowrap">
            <input type="checkbox" ${civNsfw ? 'checked' : ''} onchange="luFeatures.setFilter('nsfw',this.checked)"> NSFW
          </label>
          <button class="btn primary sm" onclick="luFeatures.search()" ${civBusy ? 'disabled' : ''}>${civBusy ? 'Searching…' : 'Search'}</button>
        </div>
        ${civErr ? `<p class="hint" style="color:var(--bad);margin-top:8px">${esc(civErr)}</p>` : ''}
      </div>
      <div class="civ-grid">${cards || `<div class="panel hint" style="grid-column:1/-1">${civBusy ? 'Querying Civitai…' : 'Enter a search term and click Search to browse models and LoRAs.'}</div>`}</div>`;
  }

  async function search() {
    const inp = document.getElementById('civSearchInput');
    if (inp) civQuery = inp.value.trim();
    civBusy = true;
    civErr = '';
    if (page === 'tools' && toolTab === 'civitai') render();
    try {
      const qs = new URLSearchParams({
        q: civQuery,
        kind: civKind,
        base_model: civBase,
        sort: civSort,
        nsfw: civNsfw ? 'true' : 'false',
        limit: '16',
      });
      const res = await api('civitai/search?' + qs.toString());
      civItems = res.items || [];
    } catch (e) {
      civErr = e.message || 'Civitai search failed';
    } finally {
      civBusy = false;
      if (page === 'tools' && toolTab === 'civitai') render();
    }
  }

  async function pollDownloads(forceRender = false) {
    try {
      const res = await api('civitai/downloads');
      const list = res.downloads || [];
      const sig = JSON.stringify(list);
      const changed = sig !== _lastDownloadsSig;
      _lastDownloadsSig = sig;
      const prevRunning = civDownloads.some(d => d.status === 'downloading');
      civDownloads = list;
      const stillRunning = civDownloads.some(d => d.status === 'downloading');
      if (prevRunning && !stillRunning) {
        toast('Civitai download finished — rescanning models');
        try { localScan = await api('local-models'); } catch (_) {}
      }
      if ((changed || forceRender) && page === 'tools' && toolTab === 'civitai') render();
      if (stillRunning && !civTimer) {
        civTimer = setTimeout(() => { civTimer = null; pollDownloads(); }, 1500);
      }
    } catch (_) {}
  }

  async function download(idx) {
    const it = civItems[idx];
    if (!it) return;
    if (!confirm(`Download "${it.filename}" (${it.size_gb} GB) into Models/${it.target_category}?`)) return;
    try {
      await api('civitai/download', 'POST', {
        download_url: it.download_url,
        filename: it.filename,
        target_category: it.target_category,
        sha256: it.sha256 || '',
      });
      toast(`Started downloading ${it.filename}`);
      pollDownloads();
    } catch (e) {
      toast(e.message || 'Download failed');
    }
  }

  function setFilter(key, val) {
    if (key === 'kind') civKind = val;
    if (key === 'base') civBase = val;
    if (key === 'sort') civSort = val;
    if (key === 'nsfw') civNsfw = !!val;
    search();
  }

  async function loadRemoteInfo() {
    try {
      remoteInfo = await api('remote/info');
      const el = document.getElementById('remoteEndpointsBox');
      if (el) el.innerHTML = remoteEndpointsHtml();
    } catch (_) {}
  }

  function remoteEndpointsHtml() {
    if (!remoteInfo) return '<button class="btn sm" onclick="luFeatures.loadRemoteInfo()">Detect LAN / WireGuard IPs</button>';
    if (!remoteInfo.endpoints?.length) return '<p class="hint">No LAN/VPN IPv4 addresses detected yet.</p>';
    return `<div class="endpoint-list">${remoteInfo.endpoints.map(ep => `
      <div class="flex between item" style="margin-bottom:6px">
        <div><b>${esc(ep.label)}</b><br><small><code>${esc(ep.url)}</code></small></div>
        <button class="btn sm" onclick="copyText('${esc(ep.url)}')">Copy URL</button>
      </div>`).join('')}
      <p class="hint" style="margin-top:4px">${remoteInfo.remote_mode && remoteInfo.pin_set ? 'Remote Mode is active with a PIN.' : 'Enable Remote Mode + set a PIN, then restart Studio to connect from your phone.'}</p>
    </div>`;
  }

  async function openSeedHunt() {
    const inp = document.getElementById('composerInput');
    const promptVal = (inp?.value || '').trim();
    const p = promptVal || prompt('Describe what to draft (2-4 fast drafts, pick winner for full-res):');
    if (!p) return;
    const isVid = (typeof composerMode !== 'undefined' && composerMode === 'video') || /\b(video|clip|shot|cinematic)\b/i.test(p);
    try {
      const res = await api('seed-hunt', 'POST', { prompt: p, kind: isVid ? 'video' : 'image', count: isVid ? 2 : 4 });
      toast(`Queued ${res.drafts.length} fast ${isVid ? 'video' : 'image'} drafts — pick the winner!`);
      window._lastSeedHunt = res;
      if (typeof refreshAll === 'function') refreshAll();
      if (typeof page !== 'undefined' && typeof toolTab !== 'undefined' && typeof go === 'function') {
        toolTab = 'jobs';
        go('tools');
      }
    } catch (e) {
      toast(e.message || 'Could not queue Seed Hunt drafts');
    }
  }

  async function promoteSeedHunt(promptText, seed, kind = 'image') {
    try {
      await api('seed-hunt/promote', 'POST', { prompt: promptText, seed: Number(seed), kind });
      toast(`Promoted seed ${seed} to full-resolution quality render!`);
      if (typeof refreshAll === 'function') refreshAll();
    } catch (e) {
      toast(e.message || 'Promote failed');
    }
  }

  function seedHuntCardHtml() {
    const sh = window._lastSeedHunt;
    if (!sh || !sh.drafts?.length) return '';
    return `<div class="panel" style="margin-bottom:14px">
      <div class="flex between" style="margin-bottom:8px;gap:8px;flex-wrap:wrap">
        <div><b>Seed Hunt Drafts</b> <span class="chip accent">${esc(sh.kind.toUpperCase())}</span>
          <div class="hint">${esc(sh.prompt.slice(0, 90))}${sh.prompt.length > 90 ? '…' : ''}</div></div>
        <button class="btn sm" onclick="window._lastSeedHunt=null;render()">Dismiss</button>
      </div>
      <div class="sh-grid">${sh.drafts.map((d, i) => {
        const j = (jobs || []).find(x => x.id === d.job_id);
        const st = j?.status || 'queued';
        return `<div class="wp-card" style="margin:0">
          <div class="flex between"><b>Draft #${i + 1}</b><span class="chip ${st === 'completed' ? 'ok' : st === 'failed' ? 'bad' : 'accent'}">${esc(st.toUpperCase())}</span></div>
          <div class="hint" style="margin:4px 0">Seed: <code>${esc(d.seed)}</code></div>
          <button class="btn sm primary" onclick="luFeatures.promoteSeedHunt(${JSON.stringify(sh.prompt)},${Number(d.seed)},'${esc(sh.kind)}')">★ Promote Full-Res</button>
        </div>`;
      }).join('')}</div>
    </div>`;
  }

  async function loadUpdates(forceRender = false) {
    try {
      const res = await api('updates');
      const sig = JSON.stringify(res || {});
      const changed = sig !== _lastUpdatesSig;
      _lastUpdatesSig = sig;
      updState = res;
      if ((changed || forceRender) && page === 'tools' && toolTab === 'updates') render();
    } catch (_) {}
  }

  async function checkUpdatesNow() {
    updBusy = true;
    if (page === 'tools' && toolTab === 'updates') render();
    try {
      const res = await api('updates/check', 'POST', { include_models: true });
      updState = res;
      _lastUpdatesSig = JSON.stringify(res || {});
      toast(res.updates_count ? `${res.updates_count} update(s) found` : 'Everything checked is up to date');
    } catch (e) {
      toast(e.message || 'Update check failed');
    } finally {
      updBusy = false;
      if (page === 'tools' && toolTab === 'updates') render();
    }
  }

  async function setUpdateInterval(val) {
    try {
      await api('updates/interval', 'POST', { interval: val });
      if (updState) updState.interval = val;
      toast(`Auto update check: ${val}`);
    } catch (e) { toast(e.message); }
  }

  let updUpdating = '';
  async function applyUpdate(id) {
    updUpdating = id;
    if (page === 'tools' && toolTab === 'updates') render();
    try {
      const res = await api('updates/apply', 'POST', { id });
      if (res.state) {
        updState = res.state;
        _lastUpdatesSig = JSON.stringify(res.state);
      }
      if (id === 'all_nodes') {
        const done = (res.results || []).filter(r => r.ok).length;
        const total = (res.results || []).length;
        toast(`Updated ${done}/${total} custom node(s). Restart ComfyUI to load changes.`);
      } else {
        toast(res.ok ? `Updated ${id.replace('node:', '')}! Restart ComfyUI to load changes.` : (res.message || 'Update failed'));
      }
    } catch (e) {
      toast(e.message || 'Update failed');
    } finally {
      updUpdating = '';
      if (page === 'tools' && toolTab === 'updates') render();
    }
  }

  function updatesTabHtml() {
    if (!updState) loadUpdates();
    const st = updState || { items: [], updates_count: 0, interval: 'daily', checked_iso: '' };
    const autoCount = (st.items || []).filter(x => x.update_available && x.can_auto_update).length;
    const rows = (st.items || []).map(it => `
      <div class="wp-card">
        <div class="flex between" style="gap:8px;flex-wrap:wrap;align-items:center">
          <div>
            <b>${esc(it.name)}</b> <span class="chip">${esc(it.kind)}</span>
            ${it.update_available ? '<span class="chip warn">UPDATE</span>' : '<span class="chip ok">OK</span>'}
          </div>
          <div class="flex" style="gap:8px;align-items:center;flex-wrap:wrap">
            <span class="hint">${esc(it.installed)} → <b>${esc(it.latest)}</b></span>
            ${it.can_auto_update ? `<button class="btn primary sm" onclick="luFeatures.applyUpdate('${esc(it.id)}')" ${updUpdating ? 'disabled' : ''}>${updUpdating === it.id ? 'Updating…' : '↻ Update'}</button>` : ''}
            ${it.manual_cmd && it.update_available ? `<button class="btn sm" onclick="copyText(${JSON.stringify(it.manual_cmd).replace(/"/g,'&quot;')})">Copy cmd</button>` : ''}
          </div>
        </div>
        <div class="hint" style="margin-top:4px">${esc(it.note || '')} ${it.url ? `<a href="${esc(it.url)}" target="_blank" rel="noopener">Open release ↗</a>` : ''}</div>
      </div>`).join('');
    return `
      <div class="panel" style="margin-bottom:14px">
        <div class="flex between" style="gap:10px;flex-wrap:wrap;align-items:center">
          <div>
            <h3 style="margin:0">Updates Center</h3>
            <p class="hint" style="margin:3px 0 0">One-click updates for ComfyUI custom nodes, plus release links &amp; manual commands for engines and models.${st.checked_iso ? ` Last check: ${esc(st.checked_iso.slice(0,16).replace('T',' '))} UTC.` : ''}</p>
          </div>
          <div class="flex" style="gap:8px;align-items:center;flex-wrap:wrap">
            ${autoCount > 1 ? `<button class="btn sm" onclick="luFeatures.applyUpdate('all_nodes')" ${updUpdating ? 'disabled' : ''}>${updUpdating === 'all_nodes' ? 'Updating all…' : `⚡ Update All Nodes (${autoCount})`}</button>` : ''}
            <select class="mini-select" onchange="luFeatures.setUpdateInterval(this.value)" title="Background check schedule">
              <option value="daily" ${st.interval==='daily'?'selected':''}>Check Daily</option>
              <option value="weekly" ${st.interval==='weekly'?'selected':''}>Check Weekly</option>
              <option value="off" ${st.interval==='off'?'selected':''}>Manual Only</option>
            </select>
            <button class="btn primary sm" onclick="luFeatures.checkUpdatesNow()" ${updBusy?'disabled':''}>${updBusy ? 'Checking…' : '↻ Check Now'}</button>
          </div>
        </div>
      </div>
      ${rows || '<div class="panel hint">Click <b>Check Now</b> to scan engines, ComfyUI custom nodes, and installed models for updates.</div>'}`;
  }

  // Quietly run daily/weekly background check once after UI boot
  setTimeout(() => {
    try {
      api('updates/check-if-due', 'POST').then(r => {
        if (r && r.ran && r.state && r.state.updates_count > 0) {
          updState = r.state;
          const names = (r.state.items || []).filter(x => x.update_available).map(x => x.name).slice(0, 3).join(', ');
          const summary = `${r.state.updates_count} update(s) available${names ? `: ${names}` : ''} (Tools → Updates)`;
          toast(summary, summary);
        }
      }).catch(() => {});
    } catch (_) {}
  }, 4500);

  window.luFeatures = {
    tierBadge,
    renderThinking,
    civitaiTabHtml,
    search,
    pollDownloads,
    download,
    setFilter,
    loadRemoteInfo,
    remoteEndpointsHtml,
    profilesTabHtml,
    loadProfiles,
    importWorkflowFile,
    setDefaultProfile,
    deleteProfile,
    templatesHtml,
    applyTemplate,
    toggleTheme,
    stepAsset,
    restoreInChat,
    dynamicConfigHtml,
    loadDynamicConfig,
    addPath,
    removePath,
    scanAllPaths,
    addEndpoint,
    removeEndpoint,
    testEndpoint,
    openSeedHunt,
    promoteSeedHunt,
    seedHuntCardHtml,
    updatesTabHtml,
    loadUpdates,
    checkUpdatesNow,
    setUpdateInterval,
    applyUpdate,
  };
})();
