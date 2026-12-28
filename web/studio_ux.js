/* Atelier AI — Global Ctrl+K Command Palette, Chat Drag-and-Drop,
 * Chat Bubble Right-Click Context Menu, Multi-Step Workflow Templates,
 * and One-Click System Self-Check UI. */
(() => {
  /* ---------- #10 Multi-Step Workflow Templates ---------- */
  const WORKFLOWS = [
    { id: 'concept-3d', icon: '🧊', title: 'Concept Art → 3D Asset', desc: 'Generate a clean subject image, then convert to GLB in TRELLIS.2.', mode: 'image', prompt: 'Clean full-body isolated game prop concept, neutral studio background, even lighting, sharp silhouette — ' },
    { id: 'vocal-song', icon: '♪', title: 'Lyrics → Vocal Song (HeartMuLa)', desc: 'Auto-writes lyrics with Ollama and synthesizes vocals + music on GPU Vulkan.', mode: 'music', prompt: 'Write lyrics and compose a song with vocals: ' },
    { id: 'hero-video', icon: '🎬', title: 'Image → Cinematic Video', desc: 'Turn a concept image or scene into a smooth animated video clip.', mode: 'video', prompt: 'Slow cinematic dolly-in with atmospheric lighting and subtle motion: ' },
    { id: 'sfx-pack', icon: '⚡', title: 'Game SFX (MOSS SFX v2)', desc: 'Fast GPU Vulkan sound effect generation (48 kHz WAV).', mode: 'music', prompt: 'sound effect: ' },
    { id: 'web-hero', icon: '</>', title: 'Landing Page + ComfyUI Hero', desc: 'Jump straight into Web Builder with a polished starter brief.', action: () => { go('webbuilder'); setTimeout(() => { if ($('#wbSitePrompt')) { $('#wbSitePrompt').value = 'Build a sleek dark product landing page with a bold hero section, 3-column feature grid, pricing table, FAQ accordion, and working contact form.'; $('#wbSitePrompt').focus(); } }, 120); } },
  ];

  function openWorkflows() {
    const d = studioDialog('Multi-Step Workflow Templates', `
      <p class="hint" style="margin:0 0 12px">Pick a ready-made creative flow. Studio handles model selection, VRAM swapping, and prompts automatically.</p>
      <div class="wf-grid">${WORKFLOWS.map(w => `
        <button class="wf-card" data-wfid="${esc(w.id)}">
          <span class="wf-ico">${w.icon}</span>
          <div><b>${esc(w.title)}</b><small>${esc(w.desc)}</small></div>
        </button>`).join('')}
      </div>`);
    d.querySelectorAll('[data-wfid]').forEach(btn => {
      btn.onclick = () => {
        const w = WORKFLOWS.find(x => x.id === btn.dataset.wfid);
        d.close();
        if (!w) return;
        if (w.action) return w.action();
        composerMode = w.mode || 'auto';
        newChat().then(() => {
          setTimeout(() => {
            const inp = $('#composerInput');
            if (inp) { inp.value = w.prompt; inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
          }, 80);
        });
      };
    });
  }

  /* ---------- #8 One-Click System Self-Check ---------- */
  async function runSelfCheck() {
    const d = studioDialog('System Self-Check', '<div id="scBody" class="hint" style="padding:14px">Scanning GPU, disk, Ollama, ComfyUI, audio engine, FFmpeg &amp; apps…</div>');
    try {
      const res = await api('system/self-check');
      const s = res.summary || {};
      const html = `
        <div class="flex between" style="margin-bottom:10px;align-items:center;gap:8px">
          <div><b>${s.ok || 0} OK</b> · <span style="color:var(--warn)">${s.warn || 0} Warnings</span> · <span style="color:var(--bad)">${s.fail || 0} Errors</span></div>
          <button class="btn sm" id="scRecheck">↻ Re-run</button>
        </div>
        <div style="display:grid;gap:7px">${(res.checks || []).map(c => `
          <div class="card" style="padding:9px 12px">
            <div class="flex between" style="gap:8px;align-items:center">
              <b>${esc(c.name)}</b>
              ${chip(c.status.toUpperCase(), c.status === 'ok' ? 'good' : (c.status === 'fail' ? 'bad' : 'warn'))}
            </div>
            <div class="hint" style="margin-top:3px">${esc(c.detail)}</div>
            ${c.fix ? `<div class="hint" style="margin-top:3px;color:var(--accent)">Fix: ${esc(c.fix)}</div>` : ''}
          </div>`).join('')}
        </div>`;
      const content = d.querySelector('#scBody');
      if (content) content.innerHTML = html;
      const re = d.querySelector('#scRecheck');
      if (re) re.onclick = () => { d.close(); runSelfCheck(); };
    } catch (e) {
      toast(e.message || 'Self-check failed');
    }
  }

  /* ---------- #1 Global Ctrl+K Command Palette ---------- */
  let paletteEl = null;
  function buildCommands() {
    const cmds = [
      { label: 'Go to Home', group: 'Navigate', run: () => go('home') },
      { label: 'Go to Chat', group: 'Navigate', run: () => go('chat') },
      { label: 'Go to Director', group: 'Navigate', run: () => go('director') },
      { label: 'Go to Workspace', group: 'Navigate', run: () => go('workspace') },
      { label: 'Go to Gallery', group: 'Navigate', run: () => go('gallery') },
      { label: 'Go to Workshop', group: 'Navigate', run: () => go('workshop') },
      { label: 'Go to Web Builder', group: 'Navigate', run: () => go('webbuilder') },
      { label: 'Go to Characters', group: 'Navigate', run: () => go('characters') },
      { label: 'Go to Tools & Models', group: 'Navigate', run: () => go('tools', 'models') },
      { label: 'Go to Settings', group: 'Navigate', run: () => go('settings') },
      { label: 'New Chat', group: 'Actions', run: () => newChat() },
      { label: 'New Website (Web Builder)', group: 'Actions', run: () => { go('webbuilder'); setTimeout(() => webBuilder.createSite(), 120); } },
      { label: 'Multi-Step Workflow Templates', group: 'Actions', run: openWorkflows },
      { label: 'Moodboard / Storyboard Pinboard', group: 'Actions', run: () => studioCraft?.openMoodboard() },
      { label: 'Prompt Vault / Recipe Cards', group: 'Actions', run: () => studioCraft?.openVault() },
      { label: 'Contact Sheet / Grid Exporter', group: 'Actions', run: () => studioLab?.openContactSheet() },
      { label: 'Prompt A/B Matrix (Model × CFG)', group: 'Actions', run: () => studioLab?.openAbMatrix() },
      { label: 'Quick Sketch-to-Prompt Canvas', group: 'Actions', run: () => studioLab?.openSketchCanvas() },
      { label: 'Storage Breakdown & Cleanup', group: 'System', run: () => studioLab?.openStorageStats() },
      { label: 'Smart Collections (Gallery Filters)', group: 'Actions', run: () => studioSuite?.openCollections() },
      { label: 'Toggle Completion Sound Chime', group: 'System', run: () => studioSuite?.toggleChime() },
      { label: 'Overnight Batch Queue (Wildcards)', group: 'Actions', run: () => creativeUI?.openBatchQueue() },
      { label: 'Toggle Ambient Focus Mode (F11)', group: 'System', run: () => studioCraft?.toggleFocus() },
      { label: 'Offline QR Share (Phone Connect)', group: 'System', run: () => creativeUI?.openQrShare() },
      { label: 'Pick from Gallery into Chat', group: 'Actions', run: () => galleryCtx?.openPicker() },
      { label: 'Run System Self-Check', group: 'System', run: runSelfCheck },
      { label: 'Check for Updates', group: 'System', run: () => { toolTab = 'updates'; go('tools', 'updates'); setTimeout(() => luFeatures?.checkUpdatesNow(), 100); } },
      { label: 'Open Alerts', group: 'System', run: () => activity?.inbox() },
      { label: 'Free GPU VRAM', group: 'System', run: () => freeAllVram() },
      { label: 'Restart ComfyUI', group: 'System', run: () => restartComfy() },
      { label: 'Restart Ollama', group: 'System', run: () => restartOllama() },
      { label: 'Toggle Light / Dark Theme', group: 'System', run: () => luFeatures?.toggleTheme() },
      { label: 'Open Antigravity (Studio Repo)', group: 'PC Apps', run: () => openPcApp('antigravity', '@studio') },
      { label: 'Open VS Code (Studio Repo)', group: 'PC Apps', run: () => openPcApp('vscode', '@studio') },
      { label: 'Open Blender', group: 'PC Apps', run: () => openPcApp('blender') },
    ];
    if (typeof chats !== 'undefined') {
      chats.slice(0, 8).forEach(c => cmds.push({ label: `Chat: ${c.title || 'Untitled'}`, group: 'Recent Chats', run: () => openChat(c.id) }));
    }
    return cmds;
  }

  function closePalette() {
    if (paletteEl) { paletteEl.remove(); paletteEl = null; }
  }

  function openPalette() {
    if (paletteEl) { closePalette(); return; }
    const all = buildCommands();
    let idx = 0, filtered = all.slice();
    const wrap = document.createElement('div');
    wrap.className = 'cmdk-scrim';
    wrap.innerHTML = `<div class="cmdk-box">
      <input class="cmdk-input" placeholder="Search pages, actions, chats, or PC apps… (Esc to close)" autofocus>
      <div class="cmdk-list"></div>
    </div>`;
    wrap.onclick = ev => { if (ev.target === wrap) closePalette(); };
    document.body.appendChild(wrap);
    paletteEl = wrap;
    const inp = wrap.querySelector('.cmdk-input');
    const list = wrap.querySelector('.cmdk-list');

    function draw() {
      list.innerHTML = filtered.slice(0, 14).map((c, i) => `
        <button class="cmdk-item ${i === idx ? 'active' : ''}" data-ci="${i}">
          <span>${esc(c.label)}</span><small>${esc(c.group)}</small>
        </button>`).join('') || '<div class="hint" style="padding:14px;text-align:center">No matches.</div>';
      list.querySelectorAll('[data-ci]').forEach(el => {
        el.onclick = () => { const cmd = filtered[Number(el.dataset.ci)]; closePalette(); cmd?.run(); };
      });
    }
    inp.oninput = () => {
      const q = inp.value.trim().toLowerCase();
      filtered = q ? all.filter(c => c.label.toLowerCase().includes(q) || c.group.toLowerCase().includes(q)) : all.slice();
      idx = 0; draw();
    };
    inp.onkeydown = e => {
      if (e.key === 'ArrowDown') { e.preventDefault(); idx = Math.min(filtered.length - 1, idx + 1); draw(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); idx = Math.max(0, idx - 1); draw(); }
      else if (e.key === 'Enter') { e.preventDefault(); const cmd = filtered[idx]; closePalette(); cmd?.run(); }
      else if (e.key === 'Escape') { closePalette(); }
    };
    draw();
    setTimeout(() => inp.focus(), 10);
  }

  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      openPalette();
    } else if (e.key === 'Escape' && paletteEl) {
      closePalette();
    }
  });

  /* ---------- #3 Drag-and-Drop onto Chat ---------- */
  let dropOverlay = null;
  function ensureDropOverlay() {
    if (!dropOverlay) {
      dropOverlay = document.createElement('div');
      dropOverlay.className = 'chat-drop-overlay';
      dropOverlay.innerHTML = '<div><b>Drop files to attach to Chat</b><small>Images, videos, audio, or documents</small></div>';
      document.body.appendChild(dropOverlay);
    }
    return dropOverlay;
  }
  let dragDepth = 0;
  document.addEventListener('dragenter', e => {
    if (page !== 'chat' || !e.dataTransfer?.types?.includes('Files')) return;
    dragDepth++;
    ensureDropOverlay().classList.add('show');
  });
  document.addEventListener('dragleave', () => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (!dragDepth && dropOverlay) dropOverlay.classList.remove('show');
  });
  document.addEventListener('dragover', e => {
    if (page !== 'chat' || !e.dataTransfer?.types?.includes('Files')) return;
    e.preventDefault();
  });
  document.addEventListener('drop', async e => {
    if (page !== 'chat' || !e.dataTransfer?.files?.length) return;
    e.preventDefault();
    dragDepth = 0;
    if (dropOverlay) dropOverlay.classList.remove('show');
    for (const file of [...e.dataTransfer.files].slice(0, 6)) {
      try {
        const a = await uploadEditorFile(file);
        if (!assets.some(x => x.id === a.id)) assets.unshift(a);
        if (typeof attachFiles !== 'undefined') attachFiles.push({ id: a.id, name: a.name, kind: galleryCtx?.mediaType(a) || 'file' });
        if (typeof attachAssetId !== 'undefined' && !attachAssetId) attachAssetId = a.id;
        toast(`Attached ${a.name}`);
      } catch (err) { toast(err.message || 'Upload failed'); }
    }
    if (typeof renderComposerChips === 'function') renderComposerChips();
  });

  /* ---------- #3 Right-Click Context Menu on Chat Messages ---------- */
  let chatMenu = null;
  function closeChatMenu() { if (chatMenu) { chatMenu.remove(); chatMenu = null; } }
  document.addEventListener('contextmenu', e => {
    if (page !== 'chat') return;
    const msgEl = e.target.closest?.('.msg-bubble, .msg');
    if (!msgEl) return;
    // Allow right-clicking images inside Gallery via galleryCtx instead
    if (e.target.closest('.card-asset')) return;
    e.preventDefault();
    closeChatMenu();
    const rawText = msgEl.innerText?.trim() || '';
    const htmlCode = msgEl.querySelector('.chat-code-card pre code')?.textContent || '';
    const hasHtml = Boolean(htmlCode && /<!doctype|<html|<svg/i.test(htmlCode));
    const m = document.createElement('div');
    m.className = 'g-ctx-menu';
    m.innerHTML = `
      <button class="g-ctx-item" data-cm="copy"><span>⧉</span>Copy text</button>
      <button class="g-ctx-item" data-cm="reuse"><span>↻</span>Reuse as prompt</button>
      <button class="g-ctx-item" data-cm="workshop"><span>◇</span>Send to Workshop</button>
      ${hasHtml ? `<button class="g-ctx-item" data-cm="preview"><span>▷</span>Open Live Preview</button>` : ''}
      <div class="g-ctx-sep"></div>
      <button class="g-ctx-item" data-cm="cmdk"><span>⌘</span>Command Palette (Ctrl+K)</button>
    `;
    document.body.appendChild(m);
    m.style.left = Math.max(8, Math.min(e.clientX, window.innerWidth - 260)) + 'px';
    m.style.top = Math.max(8, Math.min(e.clientY, window.innerHeight - 200)) + 'px';
    chatMenu = m;
    m.querySelectorAll('[data-cm]').forEach(b => {
      b.onclick = () => {
        const act = b.dataset.cm;
        closeChatMenu();
        if (act === 'copy') copyText(rawText);
        if (act === 'reuse' && $('#composerInput')) { $('#composerInput').value = rawText; $('#composerInput').focus(); }
        if (act === 'workshop') {
          try {
            const st = JSON.parse(localStorage.getItem('studio.workshop.v1') || '{}');
            st.Character = { ...(st.Character || {}), brief: rawText.slice(0, 400) };
            localStorage.setItem('studio.workshop.v1', JSON.stringify(st));
          } catch (_) {}
          go('workshop');
        }
        if (act === 'preview') webBuilder?.openArtifact(htmlCode, 'Chat HTML Preview');
        if (act === 'cmdk') openPalette();
      };
    });
  });
  document.addEventListener('click', e => { if (chatMenu && !chatMenu.contains(e.target)) closeChatMenu(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeChatMenu(); });

  window.studioUX = { openPalette, closePalette, openWorkflows, runSelfCheck };
})();
