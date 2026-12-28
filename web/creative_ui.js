/* Atelier AI — Color Palette Extractor (0-VRAM Canvas), Image-to-Prompt,
 * Chat Export (.md/.html/.json), Overnight Batch Queue & Offline QR Share Modal. */
window.creativeUI = (() => {
  /* ---------- 1. Dominant 5-Color Palette Extractor (Canvas, 0ms) ---------- */
  async function extractColorsCanvas(imgUrl, count = 5) {
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.src = imgUrl;
    await img.decode();
    const cv = document.createElement('canvas');
    cv.width = 64; cv.height = 64;
    const ctx = cv.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(img, 0, 0, 64, 64);
    const data = ctx.getImageData(0, 0, 64, 64).data;
    const buckets = new Map();
    for (let i = 0; i < data.length; i += 4) {
      if (data[i + 3] < 128) continue;
      // Quantize to 24-step buckets for crisp dominant clusters
      const r = Math.min(255, Math.round(data[i] / 24) * 24);
      const g = Math.min(255, Math.round(data[i + 1] / 24) * 24);
      const b = Math.min(255, Math.round(data[i + 2] / 24) * 24);
      const key = (r << 16) | (g << 8) | b;
      buckets.set(key, (buckets.get(key) || 0) + 1);
    }
    const total = 64 * 64;
    const sorted = [...buckets.entries()].sort((a, b) => b[1] - a[1]);
    const picked = [];
    for (const [key, cnt] of sorted) {
      const r = (key >> 16) & 255, g = (key >> 8) & 255, b = key & 255;
      // Keep visually distinct colors (distance > 38)
      const tooClose = picked.some(c => Math.hypot(c.r - r, c.g - g, c.b - b) < 38);
      if (!tooClose || sorted.length <= count) {
        picked.push({
          r, g, b,
          hex: `#${r.toString(16).padStart(2, '0')}${g.toString(16).padStart(2, '0')}${b.toString(16).padStart(2, '0')}`,
          pct: Math.round((cnt / total) * 1000) / 10,
        });
      }
      if (picked.length >= count) break;
    }
    return picked;
  }

  async function openPalette(a) {
    if (!a) return;
    const d = studioDialog(`Palette · ${a.name}`, '<div id="palBody" class="hint" style="padding:14px">Extracting dominant colors…</div>');
    try {
      const colors = await extractColorsCanvas(`/api/assets/${encodeURIComponent(a.id)}/file`, 5);
      const hexList = colors.map(c => c.hex).join(', ');
      const box = d.querySelector('#palBody');
      if (!box) return;
      box.innerHTML = `
        <div class="pal-strip">${colors.map(c => `
          <button class="pal-swatch" style="background:${c.hex}" onclick="copyText('${c.hex}')" title="Click to copy ${c.hex}">
            <span>${c.hex}</span>
          </button>`).join('')}
        </div>
        <div class="hint" style="margin:10px 0">Click any swatch to copy its hex code. Palette: <code>${esc(hexList)}</code></div>
        <div class="flex" style="gap:8px;flex-wrap:wrap">
          <button class="btn primary sm" id="palToWeb">Save as Web Builder Theme</button>
          <button class="btn sm" id="palToWs">Apply to Workshop</button>
          <button class="btn sm" onclick="copyText('${esc(hexList)}')">Copy All Hex</button>
        </div>`;
      box.querySelector('#palToWeb').onclick = async () => {
        try {
          const t = await api('web/themes', 'POST', {
            name: `Palette: ${String(a.name || 'Image').slice(0, 22)}`,
            prompt: `Use this exact 5-color palette harmoniously (dominant background, surface, accents, highlights): ${hexList}. Maintain accessible contrast.`,
          });
          toast(`Saved Web Builder theme "${t.name}"`);
          d.close();
        } catch (e) { toast(e.message); }
      };
      box.querySelector('#palToWs').onclick = () => {
        try {
          const st = JSON.parse(localStorage.getItem('studio.workshop.v1') || '{}');
          st.Character = { ...(st.Character || {}), Palette: hexList };
          localStorage.setItem('studio.workshop.v1', JSON.stringify(st));
          toast('Applied palette to Workshop!');
          d.close(); go('workshop');
        } catch (e) { toast(e.message); }
      };
    } catch (e) { toast(e.message || 'Could not extract palette'); d.close(); }
  }

  /* ---------- 2. Image-to-Prompt Reverse Engineer (qwen3-vl) ---------- */
  async function openExtractPrompt(a) {
    if (!a) return;
    const d = studioDialog(`Extract Prompt · ${a.name}`, '<div id="epBody" class="hint" style="padding:14px">Analyzing lighting, camera, pose &amp; style with local vision model…</div>');
    try {
      const r = await api(`assets/${encodeURIComponent(a.id)}/extract-prompt`, 'POST', {});
      const box = d.querySelector('#epBody');
      if (!box) return;
      box.innerHTML = `
        <div class="hint" style="margin-bottom:6px">Reverse-engineered by <b>${esc(r.model)}</b>:</div>
        <textarea id="epText" rows="5" style="width:100%;border-radius:10px;padding:10px;background:#0a0c11;color:var(--text);border:1px solid var(--border)">${esc(r.prompt)}</textarea>
        <div class="flex" style="gap:8px;margin-top:10px;flex-wrap:wrap">
          <button class="btn primary sm" id="epUseChat">Use in Chat</button>
          <button class="btn sm" id="epToWs">Send to Workshop</button>
          <button class="btn sm" onclick="copyText(document.getElementById('epText').value)">Copy</button>
        </div>`;
      box.querySelector('#epUseChat').onclick = () => {
        const txt = box.querySelector('#epText').value;
        d.close();
        newChat().then(() => { setTimeout(() => { if ($('#composerInput')) { $('#composerInput').value = txt; $('#composerInput').focus(); } }, 60); });
      };
      box.querySelector('#epToWs').onclick = () => {
        const txt = box.querySelector('#epText').value;
        const st = JSON.parse(localStorage.getItem('studio.workshop.v1') || '{}');
        st.Character = { ...(st.Character || {}), brief: txt.slice(0, 400) };
        localStorage.setItem('studio.workshop.v1', JSON.stringify(st));
        d.close(); go('workshop');
      };
    } catch (e) {
      const box = d.querySelector('#epBody');
      if (box) box.textContent = e.message || 'Could not extract prompt.';
    }
  }

  /* ---------- 3. Chat Export (.md / .html / .json) ---------- */
  function openExportChat() {
    if (!activeChatId) return toast('Open a chat first.');
    const cid = encodeURIComponent(activeChatId);
    studioDialog('Export Conversation', `
      <p class="hint" style="margin:0 0 12px">Download this conversation as a clean shareable document.</p>
      <div class="wf-grid">
        <a class="wf-card" href="/api/chats/${cid}/export?fmt=md" download><span class="wf-ico">M↓</span><div><b>Markdown (.md)</b><small>Great for GitHub, Notion, or Obsidian</small></div></a>
        <a class="wf-card" href="/api/chats/${cid}/export?fmt=html" download><span class="wf-ico">&lt;/&gt;</span><div><b>Standalone HTML (.html)</b><small>Styled dark document ready to share</small></div></a>
        <a class="wf-card" href="/api/chats/${cid}/export?fmt=json" download><span class="wf-ico">{ }</span><div><b>Raw JSON (.json)</b><small>Full messages &amp; metadata backup</small></div></a>
      </div>`);
  }

  /* ---------- 4. Overnight Sequential Batch Queue (with {a|b|c} Wildcards) ---------- */
  function openBatchQueue() {
    const d = studioDialog('Overnight Batch Queue', `
      <p class="hint" style="margin:0 0 8px">Paste one prompt per line (or use <code>{sunny|rainy|foggy}</code> wildcards to expand up to 40 structured variations).</p>
      <div class="flex" style="gap:8px;margin-bottom:8px;align-items:center;flex-wrap:wrap">
        <select class="mini-select" id="bqMode">
          <option value="image">Images</option>
          <option value="music">Music / Songs</option>
          <option value="sfx">Sound Effects (SFX)</option>
        </select>
        <label style="display:inline-flex;align-items:center;gap:6px;font-size:12px;margin:0"><input type="checkbox" id="bqFree" checked> Auto-unload VRAM between engines</label>
        <button class="btn sm" id="bqPreview" style="margin-left:auto">Preview Wildcards</button>
      </div>
      <textarea id="bqPrompts" rows="7" style="width:100%;border-radius:10px;padding:10px;background:#0a0c11;color:var(--text);border:1px solid var(--border)" placeholder="cyberpunk street in {sunny|rainy|foggy} weather, {dawn|midnight}, 35mm cinematic&#10;weathered medieval sword on stone altar, dramatic light"></textarea>
      <div id="bqPreviewOut" class="hint" style="margin-top:6px;max-height:110px;overflow:auto"></div>
      <div class="flex between" style="margin-top:10px;align-items:center">
        <span class="hint">Track progress live in Tools → Jobs or the bottom ticker.</span>
        <button class="btn primary sm" id="bqGo">Queue Batch</button>
      </div>`);
    d.querySelector('#bqPreview').onclick = async () => {
      const tpl = d.querySelector('#bqPrompts').value;
      const out = d.querySelector('#bqPreviewOut');
      if (!tpl.trim()) return (out.textContent = 'Enter a prompt or wildcard pattern first.');
      try {
        const r = await api('batch/expand-wildcards', 'POST', { template: tpl, limit: 40 });
        out.innerHTML = `<b>${r.count} variation(s):</b><br>` + r.prompts.map((p, i) => `${i + 1}. ${esc(p)}`).join('<br>');
      } catch (e) { out.textContent = e.message; }
    };
    d.querySelector('#bqGo').onclick = async () => {
      const lines = d.querySelector('#bqPrompts').value.split('\n').map(s => s.trim()).filter(Boolean);
      if (!lines.length) return toast('Enter at least one prompt.');
      try {
        const r = await api('batch/queue', 'POST', {
          prompts: lines,
          mode: d.querySelector('#bqMode').value,
          auto_free_vram: d.querySelector('#bqFree').checked,
          expand: true,
        });
        d.close();
        toast(`Queued ${r.queued}/${r.requested} batch job(s)!`);
        await refreshAll();
        openChat(r.chat_id);
      } catch (e) { toast(e.message || 'Batch failed'); }
    };
  }

  /* ---------- 5. Offline QR Code Share Modal ---------- */
  function qrSvg(text) {
    if (typeof window.qrcode !== 'function') return '';
    const qr = window.qrcode(0, 'M');
    qr.addData(String(text || ''));
    qr.make();
    return qr.createSvgTag(4, 2);
  }
  function openQrShare(urlOverride = '') {
    const olUrl = gpuState?.ollama_lan_url || gpuState?.ollama_url || 'http://127.0.0.1:11434';
    const cfUrl = gpuState?.comfyui_lan_url || gpuState?.comfyui_url || 'http://127.0.0.1:8188';
    const items = urlOverride
      ? [{ label: 'URL', url: urlOverride }]
      : [{ label: 'ComfyUI (Phone / LAN)', url: cfUrl }, { label: 'Ollama (Phone / LAN)', url: olUrl }];
    studioDialog('Scan QR to Connect Phone (Offline)', `
      <p class="hint" style="margin:0 0 12px">Scan directly with your phone camera to copy URLs into the <b>Atelier AI APK</b> — zero typing required.</p>
      <div class="qr-grid">${items.map(it => `
        <div class="qr-card">
          <div class="qr-box">${qrSvg(it.url) || '<span class="hint">QR lib unavailable</span>'}</div>
          <b style="font-size:12.5px">${esc(it.label)}</b>
          <code style="font-size:11px;color:var(--muted);word-break:break-all">${esc(it.url)}</code>
          <button class="btn sm" onclick="copyText('${esc(it.url)}')">Copy URL</button>
        </div>`).join('')}
      </div>`);
  }

  return { openPalette, openExtractPrompt, openExportChat, openBatchQueue, openQrShare, extractColorsCanvas };
})();
