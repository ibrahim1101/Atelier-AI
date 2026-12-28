/* Atelier AI — Split-pane Local Web Builder & Universal Artifact Preview */
window.webBuilder = (() => {
  let projects = [];
  let active = null;
  let modelsInfo = null;
  let themes = [];
  let themeId = '';
  let multiMode = false;
  let codeFile = 'index.html';
  let previewErrors = [];
  let rightTab = 'preview'; // preview | code | raw
  let viewport = 'desktop'; // desktop | tablet | mobile
  let busy = false;
  let selectedTags = new Set();
  let previewDataHtml = '';

  window.addEventListener('message', e => {
    if (e.data && e.data.type === 'atelier-preview-error' && e.data.message) {
      const msg = String(e.data.message).slice(0, 220);
      if (!previewErrors.includes(msg)) {
        previewErrors.push(msg);
        previewErrors = previewErrors.slice(-5);
        const bar = document.getElementById('wbErrBar');
        if (bar) {
          bar.style.display = 'flex';
          const span = bar.querySelector('#wbErrText');
          if (span) span.textContent = previewErrors[previewErrors.length - 1];
        }
      }
    }
  });

  const STYLE_TAGS = ['Hero', 'Features', 'Pricing', 'Testimonials', 'FAQ', 'Contact Form', 'Scroll Animations', 'Glassmorphism', 'Minimalist', 'Dark Mode'];
  let loadedOnce = false;
  let loading = false;

  async function ensureLoaded() {
    if (loadedOnce || loading) return;
    loading = true;
    try { await refresh(); } finally { loadedOnce = true; loading = false; }
  }

  async function refresh() {
    try {
      const [list, mdl, th] = await Promise.all([api('web/projects'), api('web/models'), api('web/themes').catch(() => ({ themes: [] }))]);
      projects = Array.isArray(list) ? list : [];
      modelsInfo = mdl || null;
      themes = th?.themes || [];
      if (active) {
        const still = projects.some(p => p.id === active.id);
        if (still) await loadProject(active.id, false);
        else active = null;
      }
      if (!active && projects.length) await loadProject(projects[0].id, false);
      if (page === 'webbuilder') render();
    } catch (e) { toast(e.message || 'Could not load Web Builder'); }
  }

  async function loadProject(id, doRender = true) {
    try {
      active = await api(`web/projects/${encodeURIComponent(id)}`);
      await syncPreviewHtml();
      if (doRender && page === 'webbuilder') render();
    } catch (e) { toast(e.message); }
  }

  async function syncPreviewHtml() {
    if (!active) { previewDataHtml = ''; return; }
    try {
      const res = await api(`web/projects/${encodeURIComponent(active.id)}/preview`);
      previewDataHtml = res.html || active.html || '';
    } catch {
      previewDataHtml = active.html || '';
    }
  }

  async function createSite() {
    const title = prompt('Website name:', 'New Landing Page');
    if (title === null) return;
    try {
      const p = await api('web/projects', 'POST', { title: title.trim() || 'Untitled Website' });
      active = p; previewDataHtml = '';
      await refresh();
      toast('Created new website project');
    } catch (e) { toast(e.message); }
  }

  async function deleteSite() {
    if (!active) return;
    if (!confirm(`Delete "${active.title}"?`)) return;
    try {
      await api(`web/projects/${encodeURIComponent(active.id)}`, 'DELETE');
      active = null; previewDataHtml = '';
      await refresh();
    } catch (e) { toast(e.message); }
  }

  async function generate(overridePrompt = '') {
    if (busy) return;
    const inp = $('#wbSitePrompt');
    const txt = (overridePrompt || inp?.value || '').trim();
    if (!txt) return toast('Describe the website or the edit you want.');
    if (!active) {
      active = await api('web/projects', 'POST', { title: txt.slice(0, 44) });
    }
    const model = $('#wbModelSel')?.value || active.model || '';
    previewErrors = [];
    busy = true;
    rightTab = 'raw';
    render();
    let streamBuf = '';
    try {
      const resp = await fetch(`/api/web/projects/${encodeURIComponent(active.id)}/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prompt: txt,
          model,
          style_tags: [...selectedTags],
          multi_file: multiMode,
          theme_id: themeId,
        }),
      });
      if (!resp.ok || !resp.body) throw new Error(`Stream failed (${resp.status})`);
      const reader = resp.body.getReader();
      const dec = new TextDecoder();
      let carry = '';
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        carry += dec.decode(value, { stream: true });
        const parts = carry.split('\n\n');
        carry = parts.pop() || '';
        for (const chunk of parts) {
          const line = chunk.trim();
          if (!line.startsWith('data:')) continue;
          const evt = JSON.parse(line.slice(5).trim());
          if (evt.type === 'delta') {
            streamBuf += evt.text;
            const rawEl = document.querySelector('.wsite-raw');
            if (rawEl) { rawEl.textContent = streamBuf; rawEl.scrollTop = rawEl.scrollHeight; }
          } else if (evt.type === 'done' && evt.project) {
            active = evt.project;
          } else if (evt.type === 'error') {
            throw new Error(evt.message || 'Generation failed');
          }
        }
      }
      selectedTags.clear();
      await syncPreviewHtml();
      rightTab = 'preview';
      toast(`Site updated (${(active.html || '').length.toLocaleString()} chars)`);
      const list = await api('web/projects');
      if (Array.isArray(list)) projects = list;
    } catch (e) {
      toast(e.message || 'Generation failed');
    } finally {
      busy = false;
      if (page === 'webbuilder') render();
    }
  }

  async function applyManualCode() {
    if (!active) return;
    const code = $('#wbCodeEditor')?.value || '';
    try {
      active = await api(`web/projects/${encodeURIComponent(active.id)}`, 'PATCH', {
        html: code, save_version: true, version_label: 'Manual edit',
      });
      await syncPreviewHtml();
      rightTab = 'preview';
      toast('Preview updated');
      render();
    } catch (e) { toast(e.message); }
  }

  async function restoreVersion(v) {
    if (!active) return;
    try {
      active = await api(`web/projects/${encodeURIComponent(active.id)}/restore`, 'POST', { version: v });
      await syncPreviewHtml();
      toast(`Restored v${v}`);
      render();
    } catch (e) { toast(e.message); }
  }

  async function pickGalleryAsset() {
    if (!active) active = await api('web/projects', 'POST', { title: 'New Website' });
    const imgAssets = assets.filter(a => /\.(png|jpe?g|webp|gif)$/i.test(a.stored_path || ''));
    if (!imgAssets.length) return toast('No images in Gallery yet. Generate or upload one first!');
    const d = studioDialog('Insert Gallery Image into Site', `
      <div class="gp-grid">${imgAssets.map(a => `
        <button class="gp-card" data-wa="${esc(a.id)}">
          <div class="gp-thumb"><img src="/api/assets/${encodeURIComponent(a.id)}/file" alt="${esc(a.name)}"></div>
          <span>${esc(a.name)}</span>
        </button>`).join('')}
      </div>`);
    d.querySelectorAll('[data-wa]').forEach(el => {
      el.onclick = async () => {
        const aid = el.dataset.wa;
        d.close();
        try {
          active = await api(`web/projects/${encodeURIComponent(active.id)}/asset`, 'POST', { asset_id: aid });
          await syncPreviewHtml();
          toast('Image attached — mention it in your next prompt to place it!');
          render();
        } catch (e) { toast(e.message); }
      };
    });
  }

  async function generateHeroImage() {
    const desc = prompt('Describe the hero / banner image to generate via ComfyUI:', 'sleek dark futuristic landing page hero artwork, warm amber lighting, dramatic atmosphere');
    if (!desc?.trim()) return;
    if (!active) active = await api('web/projects', 'POST', { title: 'New Website' });
    toast('Queueing hero image in ComfyUI…');
    try {
      const chat = await api('chats', 'POST', { title: 'Web Hero / ' + active.title });
      const res = await api(`chats/${chat.id}/send`, 'POST', { prompt: desc.trim(), mode: 'image', auto_director: false });
      const jid = res?.job?.id || res?.jobs?.[0]?.id;
      if (!jid) return toast(res?.assistant?.content || 'Could not queue image — check ComfyUI.');
      for (let i = 0; i < 90; i++) {
        await new Promise(r => setTimeout(r, 1500));
        const j = await api('jobs/' + jid);
        if (j.status === 'completed') {
          await refreshAll();
          const hit = assets.find(a => { try { return JSON.parse(a.metadata || '{}').job_id === jid; } catch { return false; } });
          if (hit) {
            active = await api(`web/projects/${encodeURIComponent(active.id)}/asset`, 'POST', { asset_id: hit.id, label: 'Hero Image' });
            await syncPreviewHtml();
            toast('Hero image ready & linked to site! Ask the builder to embed it.');
            if (page === 'webbuilder') render();
          }
          return;
        }
        if (j.status === 'failed' || j.status === 'cancelled') return toast('Hero image failed: ' + (j.error || j.status));
      }
    } catch (e) { toast(e.message || 'Hero image failed'); }
  }

  async function handoffToIde(appId = 'antigravity') {
    if (!active?.html?.trim()) return toast('Generate a site first before handing off.');
    try {
      const r = await api('apps/handoff', 'POST', {
        app_id: appId,
        title: `Web Builder: ${active.title}`,
        summary: `Continue developing, debugging, or converting this website generated in Atelier AI.\n\nProject title: ${active.title}\nLast model: ${active.model || 'auto'}\n\nFiles included: index.html`,
        files: { 'index.html': previewDataHtml || active.html },
        open_now: true,
      });
      if (r.clipboard_prompt) navigator.clipboard?.writeText(r.clipboard_prompt).catch(() => {});
      toast(r.launched ? `Opened in ${r.app}! Prompt copied — press Ctrl+V.` : `Saved handoff to ${r.folder}`);
    } catch (e) { toast(e.message || 'Handoff failed'); }
  }

  const SNIPPETS = [
    { name: 'Navbar', html: '<header style="display:flex;justify-content:space-between;align-items:center;padding:18px 6vw;border-bottom:1px solid rgba(255,255,255,.1)"><b>Brand</b><nav style="display:flex;gap:20px;font-size:14px"><a href="#features" style="color:inherit;text-decoration:none">Features</a><a href="#pricing" style="color:inherit;text-decoration:none">Pricing</a><a href="#contact" style="color:#e59164;text-decoration:none">Contact</a></nav></header>' },
    { name: 'Hero', html: '<section style="padding:90px 6vw;text-align:center"><h1 style="font-size:clamp(34px,5vw,60px);margin:0 0 14px">Build Something Extraordinary.</h1><p style="max-width:560px;margin:0 auto 24px;opacity:.75;line-height:1.6">Fast, local, crafted with precision. Customize every section effortlessly.</p><a href="#pricing" style="display:inline-block;padding:13px 26px;border-radius:999px;background:#e59164;color:#14100d;font-weight:700;text-decoration:none">Get Started</a></section>' },
    { name: 'Pricing (3-Tier)', html: '<section id="pricing" style="padding:64px 6vw"><h2 style="text-align:center;margin:0 0 28px">Simple Pricing</h2><div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px"><div style="padding:24px;border:1px solid rgba(255,255,255,.12);border-radius:16px"><h3>Starter</h3><p style="font-size:28px;font-weight:800">$0</p><p style="opacity:.7">Personal projects &amp; previews.</p></div><div style="padding:24px;border:1px solid #e59164;border-radius:16px"><h3>Pro</h3><p style="font-size:28px;font-weight:800">$19</p><p style="opacity:.7">Full workflow &amp; commercial export.</p></div><div style="padding:24px;border:1px solid rgba(255,255,255,.12);border-radius:16px"><h3>Studio</h3><p style="font-size:28px;font-weight:800">$49</p><p style="opacity:.7">Team libraries &amp; priority support.</p></div></div></section>' },
    { name: 'FAQ Accordion', html: '<section style="padding:64px 6vw;max-width:760px;margin:0 auto"><h2 style="text-align:center;margin:0 0 20px">FAQ</h2><details style="padding:14px;border:1px solid rgba(255,255,255,.12);border-radius:12px;margin-bottom:8px"><summary style="cursor:pointer;font-weight:600">Does this work offline?</summary><p style="opacity:.75;margin:8px 0 0">Yes — everything exports as clean static HTML/CSS/JS.</p></details><details style="padding:14px;border:1px solid rgba(255,255,255,.12);border-radius:12px"><summary style="cursor:pointer;font-weight:600">Can I host it anywhere?</summary><p style="opacity:.75;margin:8px 0 0">Drop the ZIP straight onto Cloudflare Pages, Netlify, or GitHub Pages.</p></details></section>' },
    { name: 'Contact Form', html: '<section id="contact" style="padding:64px 6vw;max-width:560px;margin:0 auto"><h2 style="text-align:center;margin:0 0 18px">Contact</h2><form onsubmit="event.preventDefault();alert(\'Thanks! Message captured locally.\')" style="display:grid;gap:10px"><input placeholder="Your name" required style="padding:12px;border-radius:10px;border:1px solid rgba(255,255,255,.16);background:rgba(255,255,255,.04);color:inherit"><input type="email" placeholder="Email" required style="padding:12px;border-radius:10px;border:1px solid rgba(255,255,255,.16);background:rgba(255,255,255,.04);color:inherit"><textarea rows="4" placeholder="Tell us about your project…" style="padding:12px;border-radius:10px;border:1px solid rgba(255,255,255,.16);background:rgba(255,255,255,.04);color:inherit"></textarea><button style="padding:12px;border-radius:10px;border:none;background:#e59164;color:#14100d;font-weight:700;cursor:pointer">Send Message</button></form></section>' },
    { name: 'Footer', html: '<footer style="padding:28px 6vw;border-top:1px solid rgba(255,255,255,.1);text-align:center;font-size:13px;opacity:.65">© 2026 Built locally with Atelier AI.</footer>' },
  ];

  async function openSnippets() {
    if (!active) active = await api('web/projects', 'POST', { title: 'New Website' });
    const d = studioDialog('Insert Component Snippet', `
      <p class="hint" style="margin:0 0 10px">Zero AI wait — drops a responsive section right into your current page.</p>
      <div class="wf-grid">${SNIPPETS.map((s, i) => `<button class="wf-card" data-sn="${i}"><span class="wf-ico">＋</span><div><b>${esc(s.name)}</b><small>Insert section into HTML</small></div></button>`).join('')}</div>`);
    d.querySelectorAll('[data-sn]').forEach(btn => {
      btn.onclick = async () => {
        const sn = SNIPPETS[Number(btn.dataset.sn)];
        d.close();
        let html = String(active.html || '').trim();
        if (!html) {
          html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0;background:#0a0b0e;color:#f5f4f0;font-family:system-ui,sans-serif}</style></head><body>\n${sn.html}\n</body></html>`;
        } else if (/<\/body>/i.test(html)) {
          html = html.replace(/<\/body>/i, `\n${sn.html}\n</body>`);
        } else {
          html += `\n${sn.html}`;
        }
        try {
          active = await api(`web/projects/${encodeURIComponent(active.id)}`, 'PATCH', { html, save_version: true, version_label: `Snippet: ${sn.name}` });
          await syncPreviewHtml(); rightTab = 'preview';
          toast(`Inserted ${sn.name}`); render();
        } catch (e) { toast(e.message); }
      };
    });
  }

  async function autoInjectGalleryAsset() {
    if (!active) active = await api('web/projects', 'POST', { title: 'New Website' });
    const imgAssets = assets.filter(a => /\.(png|jpe?g|webp|gif)$/i.test(a.stored_path || ''));
    if (!imgAssets.length) return toast('No images in Gallery yet.');
    const d = studioDialog('Auto-Inject Image into Site', `
      <p class="hint" style="margin:0 0 10px">Instantly swaps your hero/banner image with zero AI wait time.</p>
      <div class="gp-grid">${imgAssets.map(a => `
        <button class="gp-card" data-ai="${esc(a.id)}">
          <div class="gp-thumb"><img src="/api/assets/${encodeURIComponent(a.id)}/file" alt="${esc(a.name)}"></div>
          <span>${esc(a.name)}</span>
        </button>`).join('')}
      </div>`);
    d.querySelectorAll('[data-ai]').forEach(el => {
      el.onclick = async () => {
        d.close();
        try {
          active = await api(`web/projects/${encodeURIComponent(active.id)}/auto-inject`, 'POST', { asset_id: el.dataset.ai, slot: 'hero' });
          await syncPreviewHtml();
          rightTab = 'preview';
          toast('Image injected into live preview!');
          render();
        } catch (e) { toast(e.message); }
      };
    });
  }

  function showModelsModal() {
    const pulls = modelsInfo?.suggested_pulls || [];
    studioDialog('Recommended Local Coding Models (16 GB VRAM)', `
      <p class="hint" style="margin:0 0 12px">Your currently installed models already work (<b>${esc(modelsInfo?.recommended_default || 'none')}</b> auto-selected). For even sharper responsive layouts, pull any of these via Ollama:</p>
      <div style="display:grid;gap:8px">${pulls.map(m => `
        <div class="card">
          <div class="flex between" style="gap:8px;align-items:center">
            <div><b>${esc(m.name)}</b> <span class="chip">${esc(m.vram)}</span> <span class="chip ok">${esc(m.fit)}</span></div>
            <button class="btn sm" onclick="copyText('${esc(m.cmd)}')">Copy pull</button>
          </div>
          <div class="hint" style="margin-top:5px">${esc(m.note)} — <code>${esc(m.cmd)}</code></div>
        </div>`).join('')}
      </div>`);
  }

  function fixWithAI() {
    if (!previewErrors.length) return;
    const errText = previewErrors.join('; ');
    generate(`Fix these JavaScript runtime errors in the preview without changing the design: ${errText}`);
  }

  async function saveCustomTheme() {
    const name = prompt('Theme name (e.g. Slumdawg Dark):');
    if (!name?.trim()) return;
    const rules = prompt('Colors, fonts & style rules:', 'Deep charcoal #0f1116 background, terracotta #e59164 accents, bold condensed headings, crisp glass cards.');
    if (!rules?.trim()) return;
    try {
      const t = await api('web/themes', 'POST', { name: name.trim(), prompt: rules.trim() });
      themes.push(t); themeId = t.id;
      toast(`Saved theme "${t.name}"`);
      render();
    } catch (e) { toast(e.message); }
  }

  function popoutPreview() {
    if (!previewDataHtml) return toast('Nothing to preview yet.');
    const blob = new Blob([previewDataHtml], { type: 'text/html' });
    const url = URL.createObjectURL(blob);
    window.open(url, '_blank', 'noopener');
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  }

  function exportZip() {
    if (!active?.html?.trim()) return toast('Generate a site first.');
    window.location.href = `/api/web/projects/${encodeURIComponent(active.id)}/export-zip`;
    toast('Downloading standalone ZIP…');
  }

  function openArtifact(html, title = 'Live HTML Preview') {
    let vp = 'desktop';
    const d = studioDialog(title, `
      <div class="flex between" style="margin-bottom:8px;gap:8px;flex-wrap:wrap">
        <div class="flex" style="gap:4px">
          <button class="btn sm primary" data-avp="desktop">Desktop</button>
          <button class="btn sm" data-avp="tablet">Tablet</button>
          <button class="btn sm" data-avp="mobile">Mobile</button>
        </div>
        <div class="flex" style="gap:6px">
          <button class="btn sm" id="artSaveSite">Save to Web Builder</button>
          <button class="btn sm" id="artCopy">Copy HTML</button>
        </div>
      </div>
      <div class="wb-iframe-stage desktop" id="artStage" style="height:66vh">
        <iframe sandbox="allow-scripts" title="${esc(title)}"></iframe>
      </div>`);
    const frame = d.querySelector('iframe');
    frame.srcdoc = html;
    const stage = d.querySelector('#artStage');
    d.querySelectorAll('[data-avp]').forEach(b => {
      b.onclick = () => {
        vp = b.dataset.avp;
        stage.className = 'wb-iframe-stage ' + vp;
        d.querySelectorAll('[data-avp]').forEach(x => x.classList.toggle('primary', x === b));
      };
    });
    d.querySelector('#artCopy').onclick = () => copyText(html);
    d.querySelector('#artSaveSite').onclick = async () => {
      try {
        const p = await api('web/projects', 'POST', { title, html });
        d.close();
        active = p; previewDataHtml = html;
        projects.unshift(p);
        toast('Saved to Web Builder');
        go('webbuilder');
      } catch (e) { toast(e.message); }
    };
  }

  function toggleTag(t) {
    if (selectedTags.has(t)) selectedTags.delete(t); else selectedTags.add(t);
    document.querySelectorAll('[data-wtag]').forEach(b => b.classList.toggle('active', selectedTags.has(b.dataset.wtag)));
  }

  function view() {
    ensureLoaded();
    const installed = modelsInfo?.installed || [];
    const curModel = active?.model || modelsInfo?.recommended_default || '';
    const history = active?.history || [];
    const versions = active?.versions || [];
    const siteAssets = active?.assets || [];

    return `<div class="wsite-shell">
      <div class="wsite-topbar">
        <div class="flex" style="gap:8px;align-items:center;min-width:0">
          <button class="menu-btn" onclick="toggleDrawer(true)" aria-label="Open menu">☰</button>
          <b style="font-size:15px">Web Builder</b>
          <select class="mini-select" style="max-width:210px" onchange="webBuilder.loadProject(this.value)">
            ${projects.map(p => `<option value="${esc(p.id)}" ${active?.id === p.id ? 'selected' : ''}>${esc(p.title)}</option>`).join('') || '<option>New Website</option>'}
          </select>
          <button class="btn sm" onclick="webBuilder.createSite()">＋ New</button>
          ${active ? `<button class="btn sm danger" onclick="webBuilder.deleteSite()" title="Delete project">✕</button>` : ''}
        </div>
        <div class="flex" style="gap:6px;align-items:center;flex-wrap:wrap">
          <select class="mini-select" style="max-width:138px" title="Saved Design Theme" onchange="webBuilder.setTheme(this.value)">
            <option value="">Auto Theme</option>
            ${themes.map(t => `<option value="${esc(t.id)}" ${themeId === t.id ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}
          </select>
          <button class="btn sm" onclick="webBuilder.saveCustomTheme()" title="Save custom design theme">＋ Theme</button>
          <button class="btn sm ${multiMode ? 'primary' : ''}" onclick="webBuilder.toggleMulti()" title="Generate separate index.html + styles.css + app.js">${multiMode ? 'Multi-File' : 'Single HTML'}</button>
          <select class="mini-select" id="wbModelSel" style="max-width:165px" title="Coding model (auto-prefers best installed)">
            ${installed.map(m => `<option value="${esc(m.name)}" ${curModel === m.name ? 'selected' : ''}>${esc(m.name)}${m.size_gb ? ` (${m.size_gb}G)` : ''}</option>`).join('') || '<option value="">Auto model</option>'}
          </select>
          <button class="btn sm" onclick="webBuilder.showModelsModal()">Models</button>
          <button class="btn sm" onclick="webBuilder.handoffToIde('antigravity')" title="Send site + TASK.md to Antigravity">↗ Antigravity</button>
          <button class="btn sm" onclick="webBuilder.popoutPreview()">↗ Tab</button>
          <button class="btn primary sm" onclick="webBuilder.exportZip()">⇩ Export .zip</button>
        </div>
      </div>

      <div class="wsite-split">
        <section class="wsite-left">
          <div class="wsite-history">
            ${history.length ? history.map(m => `<div class="wsite-msg ${m.role}">${esc(m.text)}</div>`).join('') : `
              <div class="wsite-empty">
                <div style="font-size:28px;color:var(--accent)">◈</div>
                <b>Build high-end websites locally.</b>
                <p class="hint">Give one big planned prompt or iterate step by step (*"make the hero brighter"*, *"add a pricing table"*). Preview renders live in a strict sandbox right beside you.</p>
              </div>`}
            ${busy ? '<div class="wsite-msg assistant">Crafting HTML/CSS/JS…</div>' : ''}
          </div>

          <div class="wsite-tags">
            ${STYLE_TAGS.map(t => `<button class="wsite-tag ${selectedTags.has(t) ? 'active' : ''}" data-wtag="${esc(t)}" onclick="webBuilder.toggleTag('${esc(t)}')">${esc(t)}</button>`).join('')}
          </div>

          <div class="wsite-assets">
            <button class="btn sm" onclick="webBuilder.generateHeroImage()">✦ Generate Hero (ComfyUI)</button>
            <button class="btn sm" onclick="webBuilder.autoInjectGalleryAsset()">⚡ Auto-Inject Hero</button>
            <button class="btn sm" onclick="webBuilder.openSnippets()">＋ Snippets</button>
            <button class="btn sm" onclick="webBuilder.pickGalleryAsset()">▦ Link from Gallery</button>
            ${siteAssets.map(a => `<span class="chip" title="Paste into prompt: {{ASSET:${esc(a.id)}}}">${esc(a.label)}</span>`).join('')}
          </div>

          ${versions.length ? `<div class="wsite-versions">
            <span class="hint">Versions:</span>
            ${versions.slice(-8).map(v => `<button class="btn sm" onclick="webBuilder.restoreVersion(${v.v})" title="${esc(v.label)}">v${v.v}</button>`).join('')}
          </div>` : ''}

          <div class="wsite-compose">
            <textarea id="wbSitePrompt" rows="3" placeholder="Describe the website you want — or request edits to the current preview…" onkeydown="if((e=event).ctrlKey&&e.key==='Enter')webBuilder.generate()"></textarea>
            <button class="btn primary" onclick="webBuilder.generate()" ${busy ? 'disabled' : ''}>${busy ? 'Building…' : 'Generate ↑'}</button>
          </div>
        </section>

        <section class="wsite-right">
          <div class="wsite-preview-bar">
            <div class="flex" style="gap:4px">
              <button class="btn sm ${rightTab === 'preview' ? 'primary' : ''}" onclick="webBuilder.setTab('preview')">Preview</button>
              <button class="btn sm ${rightTab === 'code' ? 'primary' : ''}" onclick="webBuilder.setTab('code')">Code</button>
              <button class="btn sm ${rightTab === 'raw' ? 'primary' : ''}" onclick="webBuilder.setTab('raw')">Raw</button>
            </div>
            <div class="flex" style="gap:4px">
              <button class="btn sm ${viewport === 'desktop' ? 'primary' : ''}" onclick="webBuilder.setViewport('desktop')">Desktop</button>
              <button class="btn sm ${viewport === 'tablet' ? 'primary' : ''}" onclick="webBuilder.setViewport('tablet')">Tablet</button>
              <button class="btn sm ${viewport === 'mobile' ? 'primary' : ''}" onclick="webBuilder.setViewport('mobile')">Mobile</button>
              <button class="btn sm ${viewport === 'split' ? 'primary' : ''}" onclick="webBuilder.setViewport('split')" title="View Desktop + Mobile side-by-side">Split</button>
              <button class="btn sm" onclick="webBuilder.syncAndRender()" title="Reload preview">↻</button>
            </div>
          </div>
          <div class="wb-err-bar" id="wbErrBar" style="display:${previewErrors.length ? 'flex' : 'none'}">
            <span>⚠ <span id="wbErrText">${esc(previewErrors[previewErrors.length - 1] || '')}</span></span>
            <button class="btn sm primary" onclick="webBuilder.fixWithAI()">✦ Fix with AI</button>
          </div>
          ${rightTab === 'code'
            ? `<div class="wsite-code-wrap"><textarea id="wbCodeEditor" spellcheck="false">${esc(active?.html || '')}</textarea><div class="flex between" style="margin-top:8px"><button class="btn sm" onclick="copyText($('#wbCodeEditor').value)">Copy HTML</button><button class="btn primary sm" onclick="webBuilder.applyManualCode()">Apply &amp; Preview</button></div></div>`
            : rightTab === 'raw'
              ? `<pre class="wsite-raw">${esc(active?.html || 'No HTML generated yet.')}</pre>`
              : viewport === 'split' && previewDataHtml
                ? `<div class="wb-split-view">
                    <div class="wb-split-pane"><small>Desktop</small><iframe sandbox="allow-scripts" title="Desktop Preview" srcdoc="${esc(previewDataHtml)}"></iframe></div>
                    <div class="wb-split-pane mobile"><small>Mobile (390px)</small><iframe sandbox="allow-scripts" title="Mobile Preview" srcdoc="${esc(previewDataHtml)}"></iframe></div>
                  </div>`
                : `<div class="wb-iframe-stage ${viewport}">${previewDataHtml ? `<iframe id="wbLiveFrame" sandbox="allow-scripts" title="Website Live Preview" srcdoc="${esc(previewDataHtml)}"></iframe>` : '<div class="wsite-empty"><span style="font-size:34px;color:var(--accent)">⬡</span><b>Sandboxed Live Preview</b><p class="hint">Generated websites render here isolated from Studio APIs, cookies, and your PIN.</p></div>'}</div>`}
        </section>
      </div>
    </div>`;
  }

  return {
    view, refresh, loadProject, createSite, deleteSite, generate, applyManualCode,
    restoreVersion, pickGalleryAsset, generateHeroImage, showModelsModal, popoutPreview,
    exportZip, openArtifact, toggleTag, handoffToIde, fixWithAI, saveCustomTheme, autoInjectGalleryAsset, openSnippets,
    setTheme: id => { themeId = id; },
    toggleMulti: () => { multiMode = !multiMode; render(); },
    setTab: t => { rightTab = t; render(); },
    setTab: t => { rightTab = t; render(); },
    setViewport: v => { viewport = v; render(); },
    syncAndRender: async () => { await syncPreviewHtml(); render(); },
  };
})();
