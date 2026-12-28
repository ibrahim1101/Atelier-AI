/* Atelier AI — Lab Suite:
 *  1. Contact Sheet / Grid Exporter (0-VRAM Canvas labeled PNG grid)
 *  2. Universal Format Converter (Audio: 8, Video: 6, Image: 8 via FFmpeg)
 *  3. Interactive Prompt A/B Matrix (Model x CFG comparison sharing 1 seed)
 *  4. Live Asset Stats & Storage Breakdown (+ safe temp staging cleanup)
 *  5. Quick Sketch-to-Prompt Canvas (attach doodle directly to Chat!) */
window.studioLab = (() => {
  const fmtBytes = b => {
    const n = Number(b || 0);
    if (n >= 1024 ** 3) return (n / 1024 ** 3).toFixed(2) + ' GB';
    if (n >= 1024 ** 2) return (n / 1024 ** 2).toFixed(1) + ' MB';
    if (n >= 1024) return (n / 1024).toFixed(0) + ' KB';
    return n + ' B';
  };

  /* ---------- 1. Contact Sheet / Grid Exporter (Canvas PNG) ---------- */
  async function openContactSheet(overrideIds = null) {
    const pool = (typeof assets !== 'undefined' ? assets : []).filter(a => window.galleryCtx?.mediaType(a) === 'image');
    const chosen = (overrideIds && overrideIds.length)
      ? overrideIds.map(id => pool.find(a => a.id === id)).filter(Boolean)
      : pool.slice(0, 12);
    if (!chosen.length) return toast('Select or generate image assets first.');

    const d = studioDialog(`Contact Sheet Exporter (${chosen.length} image(s))`, `
      <div class="flex between" style="gap:8px;margin-bottom:10px;flex-wrap:wrap;align-items:center">
        <div class="flex" style="gap:8px;align-items:center;flex-wrap:wrap">
          <input id="csTitle" value="Atelier AI Contact Sheet" style="min-width:200px" placeholder="Sheet title">
          <select class="mini-select" id="csCols">
            <option value="2">2 Columns</option>
            <option value="3" selected>3 Columns</option>
            <option value="4">4 Columns</option>
          </select>
        </div>
        <button class="btn primary sm" id="csDownload">⇩ Download PNG Grid</button>
      </div>
      <div style="background:#080a0e;border:1px solid var(--border-strong);border-radius:12px;padding:10px;max-height:62vh;overflow:auto;text-align:center">
        <canvas id="csCanvas" style="max-width:100%;height:auto;border-radius:8px"></canvas>
      </div>
    `);
    d.classList.add('mb-dialog');
    const cv = d.querySelector('#csCanvas');

    async function draw() {
      const cols = Math.max(2, Math.min(4, Number(d.querySelector('#csCols').value || 3)));
      const rows = Math.ceil(chosen.length / cols);
      const cellW = 360, cellH = 360, capH = 54, pad = 16, headH = 52;
      cv.width = pad + cols * (cellW + pad);
      cv.height = headH + pad + rows * (cellH + capH + pad);
      const ctx = cv.getContext('2d');
      ctx.fillStyle = '#0b0d12';
      ctx.fillRect(0, 0, cv.width, cv.height);
      ctx.fillStyle = '#f3c1a2';
      ctx.font = 'bold 22px system-ui, Segoe UI, sans-serif';
      ctx.fillText(d.querySelector('#csTitle').value || 'Atelier AI Contact Sheet', pad, 34);
      ctx.fillStyle = '#8b8f99';
      ctx.font = '13px system-ui, Segoe UI, sans-serif';
      ctx.fillText(`${chosen.length} image(s)`, cv.width - 108, 34);

      for (let i = 0; i < chosen.length; i++) {
        const a = chosen[i];
        const col = i % cols, row = Math.floor(i / cols);
        const x = pad + col * (cellW + pad);
        const y = headH + pad + row * (cellH + capH + pad);
        ctx.fillStyle = '#151820';
        ctx.fillRect(x, y, cellW, cellH + capH);
        try {
          const img = new Image();
          img.crossOrigin = 'anonymous';
          img.src = `/api/assets/${encodeURIComponent(a.id)}/file`;
          await img.decode();
          const scale = Math.max(cellW / img.width, cellH / img.height);
          const sw = cellW / scale, sh = cellH / scale;
          const sx = (img.width - sw) / 2, sy = (img.height - sh) / 2;
          ctx.drawImage(img, sx, sy, sw, sh, x, y, cellW, cellH);
        } catch {
          ctx.fillStyle = '#252a36'; ctx.fillRect(x, y, cellW, cellH);
        }
        let meta = {};
        try { meta = typeof a.metadata === 'string' ? JSON.parse(a.metadata || '{}') : (a.metadata || {}); } catch {}
        ctx.fillStyle = '#f2f1ef';
        ctx.font = 'bold 13px system-ui, Segoe UI, sans-serif';
        ctx.fillText(`#${i + 1} ${String(a.name || '').slice(0, 32)}`, x + 10, y + cellH + 21);
        ctx.fillStyle = '#9aa0ac';
        ctx.font = '11px ui-monospace, Consolas, monospace';
        const sub = [meta.seed ? `seed:${meta.seed}` : '', meta.checkpoint || meta.model || ''].filter(Boolean).join(' · ') || a.kind || '';
        ctx.fillText(sub.slice(0, 44), x + 10, y + cellH + 40);
      }
    }
    d.querySelector('#csCols').onchange = draw;
    d.querySelector('#csTitle').oninput = draw;
    d.querySelector('#csDownload').onclick = () => {
      const a = document.createElement('a');
      a.download = `atelier-contact-sheet-${chosen.length}.png`;
      a.href = cv.toDataURL('image/png');
      document.body.appendChild(a); a.click(); a.remove();
      toast('Exported Contact Sheet PNG!');
    };
    draw();
  }

  /* ---------- 2. Universal Format Converter (Audio/Video/Image) ---------- */
  async function openConvert(a) {
    if (!a) return;
    const t = window.galleryCtx?.mediaType(a) || 'image';
    let fmts = {
      audio: ['mp3', 'ogg', 'wav', 'flac', 'm4a', 'aac', 'opus', 'aiff'],
      video: ['mp4', 'webm', 'mkv', 'mov', 'avi', 'gif'],
      image: ['png', 'jpg', 'webp', 'bmp', 'tiff', 'avif', 'gif', 'ico'],
    };
    try { fmts = await api('convert/formats'); } catch {}
    const list = fmts[t] || fmts.image;
    const d = studioDialog(`Convert Format · ${a.name}`, `
      <p class="hint" style="margin:0 0 10px">Converts locally via FFmpeg (0 VRAM) and automatically links the new file into this asset's <b>Version Chain</b>.</p>
      <div class="ae-grid">
        <label>Target Format
          <select id="cvFmt" class="mini-select" style="width:100%;padding:8px">
            ${list.map(f => `<option value="${f}">.${f.toUpperCase()}</option>`).join('')}
          </select>
        </label>
        <label>Max Width (0 = original px)
          <input id="cvWidth" type="number" min="0" max="4096" step="64" value="0">
        </label>
      </div>
      ${t === 'image' ? `<label class="hint" style="display:grid;gap:4px;margin-top:10px">Quality (JPG / WebP / AVIF): <b id="cvQVal">90</b><input id="cvQ" type="range" min="40" max="100" value="90" oninput="document.getElementById('cvQVal').textContent=this.value"></label>` : ''}
      <div class="flex between" style="margin-top:14px;align-items:center">
        <span class="hint">Supported ${t}: ${list.map(x => '.' + x).join(' ')}</span>
        <button class="btn primary sm" id="cvGo">⇄ Convert &amp; Save</button>
      </div>
    `);
    d.querySelector('#cvGo').onclick = async () => {
      const btn = d.querySelector('#cvGo');
      btn.disabled = true; btn.textContent = 'Converting…';
      try {
        const res = await api(`assets/${encodeURIComponent(a.id)}/convert`, 'POST', {
          fmt: d.querySelector('#cvFmt').value,
          max_width: Number(d.querySelector('#cvWidth').value || 0),
          quality: Number(d.querySelector('#cvQ')?.value || 90),
        });
        toast(`Converted → ${res.asset?.name}`);
        d.close();
        if (typeof refreshAll === 'function') await refreshAll();
      } catch (e) {
        toast(e.message || 'Conversion failed');
        btn.disabled = false; btn.textContent = '⇄ Convert & Save';
      }
    };
  }

  /* ---------- 3. Interactive Prompt A/B Matrix ---------- */
  async function openAbMatrix() {
    let ckpts = [];
    try {
      const inv = await api('local-models');
      const m = inv.models || inv || {};
      ckpts = [...(m.checkpoints || []), ...(m.diffusion_models || [])].map(x => (typeof x === 'string' ? x : x.name || x.id)).filter(Boolean).slice(0, 12);
    } catch {}
    const d = studioDialog('Prompt A/B Matrix', `
      <p class="hint" style="margin:0 0 8px">Compare up to 12 <b>Model × CFG</b> variations sharing one exact seed — find the winner and save it straight to Prompt Vault.</p>
      <textarea id="mxPrompt" rows="3" style="width:100%;margin-bottom:8px" placeholder="Dramatic portrait of a cyberpunk courier in warm neon rain, 35mm lens"></textarea>
      <div class="ae-grid">
        <label>Fixed Seed (blank = random)<input id="mxSeed" type="number" placeholder="e.g. 4242"></label>
        <label>CFG values (comma-separated)<input id="mxCfgs" value="5.0, 7.0"></label>
      </div>
      <div style="margin-top:10px">
        <span class="hint">Select Models to Compare (leave blank for Auto):</span>
        <div class="mx-models">${ckpts.map(m => `<label class="mx-chip"><input type="checkbox" value="${esc(m)}"> ${esc(String(m).slice(0, 28))}</label>`).join('') || '<span class="hint"> No checkpoints detected — will run CFG sweep on Auto model.</span>'}</div>
      </div>
      <div class="flex between" style="margin-top:14px;align-items:center">
        <span class="hint">Queues sequentially in a fresh comparison chat.</span>
        <button class="btn primary sm" id="mxGo">⊞ Run A/B Matrix</button>
      </div>
    `);
    d.querySelector('#mxGo').onclick = async () => {
      const prompt = d.querySelector('#mxPrompt').value.trim();
      if (!prompt) return toast('Enter a prompt to compare.');
      const models = [...d.querySelectorAll('.mx-models input:checked')].map(el => el.value);
      const cfgs = d.querySelector('#mxCfgs').value.split(',').map(s => parseFloat(s.trim())).filter(n => Number.isFinite(n));
      const seedRaw = d.querySelector('#mxSeed').value.trim();
      try {
        const res = await api('batch/matrix', 'POST', {
          prompt,
          models,
          cfgs: cfgs.length ? cfgs : [5.5],
          seed: seedRaw ? parseInt(seedRaw, 10) : null,
        });
        toast(`Queued ${res.cells.length} A/B cell(s) (seed ${res.seed})`);
        d.close();
        if (typeof refreshAll === 'function') await refreshAll();
        openChat(res.chat_id);
      } catch (e) { toast(e.message || 'Matrix failed'); }
    };
  }

  /* ---------- 4. Live Asset Stats & Storage Breakdown ---------- */
  async function openStorageStats() {
    const d = studioDialog('Storage Breakdown & Cleanup', '<div id="stBody" class="hint" style="padding:14px">Calculating disk footprint…</div>');
    async function paint() {
      const box = d.querySelector('#stBody'); if (!box) return;
      try {
        const s = await api('system/storage-stats');
        const maxCat = Math.max(1, ...(s.categories || []).map(c => c.bytes));
        box.innerHTML = `
          <div class="st-summary">
            <div><small>Gallery Assets</small><b>${fmtBytes(s.total_assets_bytes)}</b></div>
            <div><small>Temp Staging</small><b>${fmtBytes(s.staging_bytes)} (${s.staging_files})</b></div>
            <div><small>DB Backups</small><b>${fmtBytes(s.backup_bytes)}</b></div>
            <div><small>Disk Free</small><b>${fmtBytes(s.disk_free_bytes)}</b></div>
          </div>
          <div style="display:grid;gap:8px;margin:12px 0">${(s.categories || []).map(c => `
            <div>
              <div class="flex between" style="font-size:12px;margin-bottom:3px"><span><b>${esc(c.label)}</b> · ${c.count} file(s)</span><span>${fmtBytes(c.bytes)}</span></div>
              <div class="st-bar"><i style="width:${Math.max(2, Math.round((c.bytes / maxCat) * 100))}%"></i></div>
            </div>`).join('')}
          </div>
          <div class="flex between" style="padding-top:10px;border-top:1px solid var(--border);align-items:center;flex-wrap:wrap;gap:8px">
            <span class="hint">Safe cleanup only removes temp staging files (never Gallery assets or linked files).</span>
            <button class="btn primary sm" id="stClean">🧹 Clean Temp Staging</button>
          </div>`;
        box.querySelector('#stClean').onclick = async () => {
          try {
            const r = await api('system/cleanup-staging', 'POST', { min_age_sec: 0 });
            toast(`Cleaned ${r.removed} temp file(s), freed ${fmtBytes(r.freed_bytes)}`);
            paint();
          } catch (e) { toast(e.message); }
        };
      } catch (e) { box.textContent = e.message || 'Could not load storage stats.'; }
    }
    paint();
  }

  /* ---------- 5. Quick Sketch-to-Prompt Canvas ---------- */
  function openSketchCanvas() {
    const d = studioDialog('Quick Sketch-to-Prompt Canvas', `
      <div class="flex between" style="gap:8px;margin-bottom:8px;flex-wrap:wrap;align-items:center">
        <div class="flex" style="gap:6px;align-items:center;flex-wrap:wrap">
          ${['#ffffff', '#e59164', '#6ee7b7', '#60a5fa', '#f472b6', '#0c0d10'].map(c => `<button class="sk-dot" data-col="${c}" style="background:${c}" title="${c}"></button>`).join('')}
          <label class="hint" style="display:inline-flex;align-items:center;gap:5px;margin-left:6px">Size <input type="range" id="skSize" min="2" max="28" value="6" style="width:76px"></label>
        </div>
        <div class="flex" style="gap:6px">
          <button class="btn sm" id="skClear">Clear</button>
          <button class="btn sm" id="skDl">⇩ PNG</button>
          <button class="btn primary sm" id="skAttach">Attach to Chat</button>
        </div>
      </div>
      <canvas id="skCanvas" width="768" height="460" style="width:100%;height:auto;border-radius:12px;border:1px solid var(--border-strong);background:#12151c;cursor:crosshair;touch-action:none"></canvas>
      <p class="hint" style="margin:6px 0 0">Doodle a quick pose, framing, or layout — click <b>Attach to Chat</b> to use it as a visual reference.</p>
    `);
    d.classList.add('mb-dialog');
    const cv = d.querySelector('#skCanvas');
    const ctx = cv.getContext('2d');
    ctx.fillStyle = '#12151c'; ctx.fillRect(0, 0, cv.width, cv.height);
    let color = '#e59164', drawing = false, lastX = 0, lastY = 0;

    d.querySelectorAll('[data-col]').forEach(b => { b.onclick = () => { color = b.dataset.col; }; });
    const getPos = ev => {
      const r = cv.getBoundingClientRect();
      return [(ev.clientX - r.left) * (cv.width / r.width), (ev.clientY - r.top) * (cv.height / r.height)];
    };
    cv.addEventListener('pointerdown', ev => { drawing = true; [lastX, lastY] = getPos(ev); cv.setPointerCapture(ev.pointerId); });
    cv.addEventListener('pointermove', ev => {
      if (!drawing) return;
      const [x, y] = getPos(ev);
      ctx.strokeStyle = color;
      ctx.lineWidth = Number(d.querySelector('#skSize').value || 6);
      ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      ctx.beginPath(); ctx.moveTo(lastX, lastY); ctx.lineTo(x, y); ctx.stroke();
      [lastX, lastY] = [x, y];
    });
    cv.addEventListener('pointerup', () => { drawing = false; });
    d.querySelector('#skClear').onclick = () => { ctx.fillStyle = '#12151c'; ctx.fillRect(0, 0, cv.width, cv.height); };
    d.querySelector('#skDl').onclick = () => {
      const a = document.createElement('a'); a.download = 'atelier-sketch.png'; a.href = cv.toDataURL('image/png');
      document.body.appendChild(a); a.click(); a.remove();
    };
    d.querySelector('#skAttach').onclick = () => {
      cv.toBlob(async blob => {
        if (!blob) return;
        const fd = new FormData();
        fd.append('file', blob, `sketch-${Date.now()}.png`);
        try {
          const r = await fetch('/api/upload', { method: 'POST', body: fd });
          if (!r.ok) throw new Error('Upload failed');
          const res = await r.json();
          const id = res.asset?.id || res.id;
          if (id && typeof attachFiles !== 'undefined') {
            attachFiles.push({ id, name: res.asset?.name || 'sketch.png', kind: 'image' });
          }
          toast('Sketch attached to Chat!');
          d.close();
          go('chat');
          setTimeout(() => { if (typeof renderComposerChips === 'function') renderComposerChips(); }, 60);
        } catch (e) { toast(e.message || 'Could not attach sketch'); }
      }, 'image/png');
    };
  }

  return { openContactSheet, openConvert, openAbMatrix, openStorageStats, openSketchCanvas };
})();
