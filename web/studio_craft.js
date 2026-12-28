/* Atelier AI — Moodboard Pinboard, Audio Trim/Fade/Convert (FFmpeg),
 * Asset Version Chains, Ambient Focus Mode (F11 / Zen), & Local Prompt Vault. */
window.studioCraft = (() => {
  const BOARD_KEY = 'studio.moodboard.v1';
  const FOCUS_KEY = 'studio.zen.focus';

  /* ---------- 1. Ambient Focus Mode (F11 / Zen Toggle) ---------- */
  let zenBadge = null;
  function ensureZenBadge() {
    if (!zenBadge) {
      zenBadge = document.createElement('button');
      zenBadge.className = 'zen-exit-pill';
      zenBadge.innerHTML = '⛶ Exit Focus Mode <kbd>F11</kbd>';
      zenBadge.onclick = () => setFocus(false);
      document.body.appendChild(zenBadge);
    }
    return zenBadge;
  }
  function setFocus(on) {
    document.body.classList.toggle('zen-focus', !!on);
    ensureZenBadge();
    try { localStorage.setItem(FOCUS_KEY, on ? '1' : '0'); } catch {}
    if (on) toast('Focus Mode ON — press F11 or click top-right pill to exit');
  }
  function toggleFocus() { setFocus(!document.body.classList.contains('zen-focus')); }

  document.addEventListener('keydown', e => {
    if (e.key === 'F11') {
      e.preventDefault();
      toggleFocus();
    }
  });

  /* ---------- 2. Moodboard / Storyboard Pinboard (Free Drag Canvas) ---------- */
  function loadBoard() {
    try {
      const d = JSON.parse(localStorage.getItem(BOARD_KEY) || '[]');
      return Array.isArray(d) ? d : [];
    } catch { return []; }
  }
  function saveBoard(items) {
    try { localStorage.setItem(BOARD_KEY, JSON.stringify(items.slice(0, 40))); } catch {}
  }
  function pinToBoard(asset) {
    if (!asset) return;
    const board = loadBoard();
    if (!board.some(it => it.id === asset.id)) {
      const n = board.length;
      board.push({
        id: asset.id,
        name: asset.name || 'Frame',
        x: 24 + (n % 4) * 185,
        y: 24 + Math.floor(n / 4) * 195,
        w: 170,
        note: '',
      });
      saveBoard(board);
    }
    toast(`Pinned "${asset.name}" to Moodboard`);
  }

  function openMoodboard(prePinAsset = null) {
    if (prePinAsset) pinToBoard(prePinAsset);
    let board = loadBoard();
    const d = studioDialog('Moodboard / Storyboard Pinboard', `
      <div class="mb-toolbar">
        <span class="hint">Drag frames on the canvas to arrange visual direction. Drop or click images below to pin.</span>
        <div class="flex" style="gap:6px;flex-wrap:wrap">
          <button class="btn sm" id="mbToDirector">🎬 Send to Director</button>
          <button class="btn sm primary" id="mbToWeb">&lt;/&gt; Send to Web Builder</button>
          <button class="btn sm danger" id="mbClear">Clear</button>
        </div>
      </div>
      <div class="mb-canvas" id="mbCanvas"></div>
      <div class="mb-tray-label">Gallery Tray (click or drag onto canvas)</div>
      <div class="mb-tray" id="mbTray"></div>
    `);
    d.classList.add('mb-dialog');
    const canvas = d.querySelector('#mbCanvas');
    const tray = d.querySelector('#mbTray');

    function renderCanvas() {
      if (!board.length) {
        canvas.innerHTML = '<div class="mb-empty">Your board is empty — click or drag images from the Gallery tray below!</div>';
        return;
      }
      canvas.innerHTML = board.map((it, idx) => `
        <div class="mb-node" data-mid="${esc(it.id)}" style="left:${Math.round(it.x)}px;top:${Math.round(it.y)}px;width:${Math.round(it.w || 170)}px">
          <div class="mb-node-head">
            <span>#${idx + 1}</span>
            <button title="Remove frame" data-rm="${esc(it.id)}">×</button>
          </div>
          <img src="/api/assets/${encodeURIComponent(it.id)}/file" draggable="false" alt="${esc(it.name)}">
          <input class="mb-note" data-note="${esc(it.id)}" placeholder="Add note / shot beat…" value="${esc(it.note || '')}">
        </div>`).join('');

      canvas.querySelectorAll('.mb-node').forEach(node => {
        const id = node.dataset.mid;
        let dragging = false, sx = 0, sy = 0, ox = 0, oy = 0;
        const item = board.find(x => x.id === id);
        if (!item) return;

        node.addEventListener('pointerdown', ev => {
          if (ev.target.tagName === 'INPUT' || ev.target.tagName === 'BUTTON') return;
          dragging = true;
          sx = ev.clientX; sy = ev.clientY;
          ox = item.x; oy = item.y;
          node.setPointerCapture(ev.pointerId);
          node.style.zIndex = String(Date.now() % 10000);
        });
        node.addEventListener('pointermove', ev => {
          if (!dragging) return;
          item.x = Math.max(4, Math.min(canvas.clientWidth - 110, ox + (ev.clientX - sx)));
          item.y = Math.max(4, Math.min(canvas.clientHeight - 80, oy + (ev.clientY - sy)));
          node.style.left = `${Math.round(item.x)}px`;
          node.style.top = `${Math.round(item.y)}px`;
        });
        node.addEventListener('pointerup', () => { if (dragging) { dragging = false; saveBoard(board); } });
      });

      canvas.querySelectorAll('[data-rm]').forEach(btn => {
        btn.onclick = () => { board = board.filter(x => x.id !== btn.dataset.rm); saveBoard(board); renderCanvas(); };
      });
      canvas.querySelectorAll('[data-note]').forEach(inp => {
        inp.oninput = () => {
          const item = board.find(x => x.id === inp.dataset.note);
          if (item) { item.note = inp.value; saveBoard(board); }
        };
      });
    }

    // Native drag-and-drop from Gallery tray onto Canvas
    canvas.ondragover = ev => { ev.preventDefault(); canvas.classList.add('dragover'); };
    canvas.ondragleave = () => canvas.classList.remove('dragover');
    canvas.ondrop = ev => {
      ev.preventDefault();
      canvas.classList.remove('dragover');
      const aid = ev.dataTransfer.getData('text/atelier-aid');
      const a = (typeof assets !== 'undefined' ? assets : []).find(x => x.id === aid);
      if (!a) return;
      const rect = canvas.getBoundingClientRect();
      const existing = board.find(x => x.id === a.id);
      const x = Math.max(6, ev.clientX - rect.left - 80);
      const y = Math.max(6, ev.clientY - rect.top - 50);
      if (existing) { existing.x = x; existing.y = y; }
      else board.push({ id: a.id, name: a.name, x, y, w: 170, note: '' });
      saveBoard(board);
      renderCanvas();
    };

    const imgAssets = (typeof assets !== 'undefined' ? assets : [])
      .filter(a => window.galleryCtx?.mediaType(a) === 'image').slice(0, 48);
    tray.innerHTML = imgAssets.map(a => `
      <button class="mb-tray-item" draggable="true" data-aid="${esc(a.id)}" title="Click or drag to pin: ${esc(a.name)}">
        <img src="/api/assets/${encodeURIComponent(a.id)}/file" loading="lazy" alt="${esc(a.name)}">
      </button>`).join('') || '<span class="hint">Generate or import images in Gallery first.</span>';
    tray.querySelectorAll('.mb-tray-item').forEach(btn => {
      const a = imgAssets.find(x => x.id === btn.dataset.aid);
      btn.ondragstart = ev => ev.dataTransfer.setData('text/atelier-aid', btn.dataset.aid);
      btn.onclick = () => { pinToBoard(a); board = loadBoard(); renderCanvas(); };
    });

    function buildBrief() {
      const ordered = board.slice().sort((a, b) => (a.y - b.y) || (a.x - b.x));
      return `Visual Moodboard / Storyboard Brief (${ordered.length} frame(s)):\n` +
        ordered.map((it, i) => `Frame ${i + 1}: ${it.name}${it.note ? ` — ${it.note}` : ''}`).join('\n');
    }
    d.querySelector('#mbToDirector').onclick = () => {
      if (!board.length) return toast('Pin at least one image first.');
      const brief = buildBrief();
      d.close();
      go('director');
      setTimeout(() => {
        const el = document.querySelector('#dirPrompt, textarea');
        if (el) { el.value = brief; el.focus(); }
      }, 80);
      toast('Moodboard brief sent to Director!');
    };
    d.querySelector('#mbToWeb').onclick = () => {
      if (!board.length) return toast('Pin at least one image first.');
      const brief = `Design a cohesive website matching this visual moodboard:\n${buildBrief()}`;
      d.close();
      go('webbuilder');
      setTimeout(() => {
        const el = document.querySelector('#wbSitePrompt, textarea');
        if (el) { el.value = brief; el.focus(); }
      }, 80);
      toast('Moodboard brief sent to Web Builder!');
    };
    d.querySelector('#mbClear').onclick = () => {
      if (!confirm('Clear all pinned frames from the Moodboard?')) return;
      board = []; saveBoard(board); renderCanvas();
    };
    renderCanvas();
  }

  /* ---------- 3. Audio Waveform Scrubber, Loop Checker & Trim/Convert ---------- */
  function openAudioEdit(a) {
    if (!a) return;
    const url = `/api/assets/${encodeURIComponent(a.id)}/file`;
    const d = studioDialog(`Audio Waveform, Trim & Convert · ${a.name}`, `
      <div class="wf-wrap">
        <canvas id="aeWave" width="760" height="118" style="width:100%;height:118px;border-radius:10px;background:#0a0c11;border:1px solid var(--border-strong);cursor:ew-resize"></canvas>
        <div class="flex between" style="margin-top:6px;align-items:center;gap:8px;flex-wrap:wrap">
          <div class="flex" style="gap:6px;align-items:center">
            <button class="btn sm" id="aePlay">▶ Play Selection</button>
            <button class="btn sm" id="aeLoop">⇄ Loop: OFF</button>
            <span class="hint" id="aeRange">Full track</span>
          </div>
          <audio id="aeAudio" controls src="${url}" style="height:30px;max-width:300px"></audio>
        </div>
      </div>
      <div class="ae-grid" style="margin-top:10px">
        <label>Start (sec)<input type="number" id="aeStart" min="0" step="0.05" value="0"></label>
        <label>Duration (0 = full)<input type="number" id="aeDur" min="0" max="600" step="0.05" value="0"></label>
        <label>Fade In (sec)<input type="number" id="aeFi" min="0" max="30" step="0.1" value="0.2"></label>
        <label>Fade Out (sec)<input type="number" id="aeFo" min="0" max="30" step="0.1" value="0.4"></label>
      </div>
      <div class="flex between" style="margin-top:12px;align-items:center;gap:8px;flex-wrap:wrap">
        <div class="flex" style="gap:8px;align-items:center">
          <span class="hint">Format:</span>
          <select class="mini-select" id="aeFmt">
            ${[['mp3','MP3 (share)'],['ogg','OGG (UE5 / game)'],['wav','WAV (lossless)'],['flac','FLAC (archival)'],['m4a','M4A (Apple/AAC)'],['aac','AAC (stream)'],['opus','OPUS (ultra-compact)'],['aiff','AIFF (studio PCM)']].map(([k,l]) => `<option value="${k}">${l}</option>`).join('')}
          </select>
        </div>
        <button class="btn primary sm" id="aeGo">Export &amp; Link to Gallery</button>
      </div>
      <p class="hint" style="margin:8px 0 0">Click &amp; drag on the waveform to set start/end trim markers. Runs via FFmpeg (0 VRAM).</p>
    `);
    d.classList.add('mb-dialog');
    const cv = d.querySelector('#aeWave');
    const ctx = cv.getContext('2d');
    const aud = d.querySelector('#aeAudio');
    const sInp = d.querySelector('#aeStart');
    const dInp = d.querySelector('#aeDur');
    const rng = d.querySelector('#aeRange');
    let peaks = [], totalDur = 0, selA = 0, selB = 1, loopOn = false, dragging = false;

    function drawWave() {
      const w = cv.width, h = cv.height;
      ctx.fillStyle = '#090b10'; ctx.fillRect(0, 0, w, h);
      const xA = Math.round(Math.min(selA, selB) * w);
      const xB = Math.round(Math.max(selA, selB) * w);
      ctx.fillStyle = 'rgba(229,145,100,0.16)'; ctx.fillRect(xA, 0, Math.max(2, xB - xA), h);
      if (peaks.length) {
        const step = w / peaks.length;
        for (let i = 0; i < peaks.length; i++) {
          const x = i * step;
          const bh = Math.max(3, peaks[i] * (h - 16));
          ctx.fillStyle = (x >= xA && x <= xB) ? '#e59164' : '#3a3f4b';
          ctx.fillRect(x, (h - bh) / 2, Math.max(1.5, step - 1), bh);
        }
      } else {
        ctx.fillStyle = '#6f7582'; ctx.font = '13px system-ui, sans-serif';
        ctx.fillText('Decoding waveform…', 16, h / 2 + 4);
      }
      ctx.fillStyle = '#f3c1a2'; ctx.fillRect(xA, 0, 2, h); ctx.fillRect(xB - 2, 0, 2, h);
    }
    function syncInputs() {
      if (!totalDur) return;
      const lo = Math.min(selA, selB), hi = Math.max(selA, selB);
      const st = lo * totalDur, dur = Math.max(0.1, (hi - lo) * totalDur);
      sInp.value = st.toFixed(2);
      dInp.value = dur.toFixed(2);
      rng.textContent = `${st.toFixed(2)}s → ${(st + dur).toFixed(2)}s (${dur.toFixed(2)}s)`;
      drawWave();
    }
    (async () => {
      try {
        const buf = await (await fetch(url)).arrayBuffer();
        const ac = new (window.AudioContext || window.webkitAudioContext)();
        const decoded = await ac.decodeAudioData(buf);
        totalDur = decoded.duration;
        const ch = decoded.getChannelData(0);
        const bars = 180, block = Math.max(1, Math.floor(ch.length / bars));
        peaks = [];
        for (let i = 0; i < bars; i++) {
          let m = 0;
          for (let j = 0; j < block; j++) { const v = Math.abs(ch[i * block + j] || 0); if (v > m) m = v; }
          peaks.push(m);
        }
        ac.close();
        rng.textContent = `0.00s → ${totalDur.toFixed(2)}s (${totalDur.toFixed(2)}s)`;
        drawWave();
      } catch {
        ctx.fillStyle = '#8b8f99'; ctx.font = '12px system-ui'; ctx.fillText('Waveform preview unavailable for this codec (trim/convert still works!)', 16, 62);
      }
    })();
    drawWave();

    const frac = ev => { const r = cv.getBoundingClientRect(); return Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width)); };
    cv.addEventListener('pointerdown', ev => { dragging = true; selA = frac(ev); selB = selA; cv.setPointerCapture(ev.pointerId); drawWave(); });
    cv.addEventListener('pointermove', ev => { if (dragging) { selB = frac(ev); syncInputs(); } });
    cv.addEventListener('pointerup', () => { if (dragging) { dragging = false; if (Math.abs(selB - selA) < 0.01) { selA = 0; selB = 1; } syncInputs(); } });

    d.querySelector('#aeLoop').onclick = e => {
      loopOn = !loopOn;
      e.target.textContent = `⇄ Loop: ${loopOn ? 'ON' : 'OFF'}`;
      e.target.classList.toggle('primary', loopOn);
    };
    d.querySelector('#aePlay').onclick = () => {
      const st = Number(sInp.value || 0);
      aud.currentTime = st;
      aud.play().catch(() => {});
    };
    aud.addEventListener('timeupdate', () => {
      const st = Number(sInp.value || 0), dur = Number(dInp.value || 0);
      if (dur > 0 && aud.currentTime >= st + dur) {
        if (loopOn) { aud.currentTime = st; aud.play().catch(() => {}); }
        else aud.pause();
      }
    });
    d.addEventListener('close', () => aud.pause());

    d.querySelector('#aeGo').onclick = async () => {
      const btn = d.querySelector('#aeGo');
      btn.disabled = true; btn.textContent = 'Processing…';
      try {
        const res = await api(`assets/${encodeURIComponent(a.id)}/audio-edit`, 'POST', {
          start_sec: Number(sInp.value || 0),
          duration_sec: Number(dInp.value || 0),
          fade_in: Number(d.querySelector('#aeFi').value || 0),
          fade_out: Number(d.querySelector('#aeFo').value || 0),
          fmt: d.querySelector('#aeFmt').value,
        });
        toast(`Saved "${res.asset?.name}" & linked in Version Chain!`);
        d.close();
        if (typeof refreshAll === 'function') await refreshAll();
      } catch (e) {
        toast(e.message || 'Audio edit failed');
        btn.disabled = false; btn.textContent = 'Export & Link to Gallery';
      }
    };
  }

  /* ---------- 4. Asset Version Chains (Visual Tree Strip) ---------- */
  async function openAssetChain(a) {
    if (!a) return;
    const d = studioDialog(`Version Chain · ${a.name}`, '<div id="chBody" class="hint" style="padding:14px">Loading lineage…</div>');
    async function paint() {
      const box = d.querySelector('#chBody'); if (!box) return;
      try {
        const res = await api(`assets/${encodeURIComponent(a.id)}/chain`);
        const nodes = res.nodes || [];
        const candidates = (typeof assets !== 'undefined' ? assets : []).filter(x => x.id !== a.id).slice(0, 120);
        box.innerHTML = `
          <p class="hint" style="margin:0 0 10px">Original → Upscaled → Retouched → Animated → 3D GLB lineage.</p>
          <div class="chain-strip">${nodes.map((n, i) => `
            ${i > 0 ? '<span class="chain-arrow">→</span>' : ''}
            <button class="chain-node ${n.is_current ? 'current' : ''}" data-open="${esc(n.id)}" title="${esc(n.name)}">
              <div class="chain-step">${esc(n.step)}</div>
              <div class="chain-thumb">${n.kind === 'concept' || /\.(png|jpg|jpeg|webp)$/i.test(n.name)
                ? `<img src="${n.url}" alt="${esc(n.name)}">`
                : `<span>${n.kind === 'music' ? '♪' : (n.kind === '3d' ? '⬡' : (n.kind === 'video' ? '🎬' : '◈'))}</span>`}</div>
              <small>${esc(n.name)}</small>
            </button>`).join('')}
          </div>
          <div class="chain-link-bar">
            <select class="mini-select" id="chParent" style="flex:1;min-width:160px">
              <option value="">Link parent asset…</option>
              ${candidates.map(c => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join('')}
            </select>
            <select class="mini-select" id="chStep">
              ${['Upscaled','Retouched','Animated','3D GLB','Audio Edit','Variant'].map(s => `<option value="${s}">${s}</option>`).join('')}
            </select>
            <button class="btn sm primary" id="chSave">Link Parent</button>
          </div>`;
        box.querySelectorAll('[data-open]').forEach(btn => {
          btn.onclick = () => { d.close(); openAsset(btn.dataset.open); };
        });
        box.querySelector('#chSave').onclick = async () => {
          const pid = box.querySelector('#chParent').value;
          if (!pid) return toast('Choose a parent asset.');
          try {
            await api(`assets/${encodeURIComponent(a.id)}/chain-link`, 'POST', {
              parent_id: pid,
              step: box.querySelector('#chStep').value,
            });
            toast('Version chain updated!');
            paint();
          } catch (e) { toast(e.message || 'Could not link parent'); }
        };
      } catch (e) { box.textContent = e.message || 'Could not load version chain.'; }
    }
    paint();
  }

  /* ---------- 5. Local Prompt Vault / Recipe Cards ---------- */
  async function saveToVault(preset = {}) {
    const meta = (() => {
      if (!preset.asset) return {};
      try { return typeof preset.asset.metadata === 'string' ? JSON.parse(preset.asset.metadata || '{}') : (preset.asset.metadata || {}); }
      catch { return {}; }
    })();
    const defPrompt = preset.prompt || meta.prompt || preset.asset?.name || '';
    const d = studioDialog('Save Prompt Recipe to Vault', `
      <div style="display:grid;gap:8px">
        <label class="hint">Recipe Name<input id="rvName" value="${esc(String(preset.name || defPrompt).slice(0, 42))}" style="width:100%"></label>
        <label class="hint">Prompt<textarea id="rvPrompt" rows="3" style="width:100%">${esc(defPrompt)}</textarea></label>
        <label class="hint">Negative Prompt<input id="rvNeg" value="${esc(preset.negative || meta.negative || '')}" style="width:100%"></label>
        <div class="ae-grid" style="grid-template-columns:1fr 1fr 1fr">
          <label class="hint">Seed<input id="rvSeed" value="${esc(String(preset.seed ?? meta.seed ?? ''))}"></label>
          <label class="hint">Model<input id="rvModel" value="${esc(preset.model || meta.checkpoint || meta.model || '')}"></label>
          <label class="hint">Palette (hex)<input id="rvPal" value="${esc(preset.palette || '')}" placeholder="#0c0d10, #e59164"></label>
        </div>
        <div class="flex between" style="margin-top:6px">
          <span class="hint">Synced locally across Gallery &amp; Chat.</span>
          <button class="btn primary sm" id="rvSave">★ Save Recipe</button>
        </div>
      </div>`);
    d.querySelector('#rvSave').onclick = async () => {
      try {
        await api('vault', 'POST', {
          name: d.querySelector('#rvName').value,
          prompt: d.querySelector('#rvPrompt').value,
          negative: d.querySelector('#rvNeg').value,
          seed: d.querySelector('#rvSeed').value,
          model: d.querySelector('#rvModel').value,
          palette: d.querySelector('#rvPal').value,
          mode: preset.mode || 'image',
        });
        toast('Saved recipe to Prompt Vault!');
        d.close();
      } catch (e) { toast(e.message || 'Could not save recipe'); }
    };
  }

  async function openVault() {
    const d = studioDialog('Prompt Vault / Recipe Cards', '<div id="pvBody" class="hint" style="padding:14px">Loading recipes…</div>');
    async function paint(q = '') {
      const box = d.querySelector('#pvBody'); if (!box) return;
      try {
        const res = await api('vault');
        const all = res.cards || [];
        const needle = q.trim().toLowerCase();
        const list = needle ? all.filter(c => `${c.name} ${c.prompt} ${c.model} ${c.palette}`.toLowerCase().includes(needle)) : all;
        box.innerHTML = `
          <div class="flex" style="gap:8px;margin-bottom:10px;flex-wrap:wrap;align-items:center">
            <input id="pvSearch" placeholder="Search recipes…" value="${esc(q)}" style="flex:1;min-width:140px">
            <a class="btn sm" href="/api/vault/export" download title="Export JSON for Android">⇩ JSON</a>
            <label class="btn sm" style="margin:0;cursor:pointer" title="Import JSON from Android">⇧ JSON<input type="file" id="pvImport" accept=".json,application/json" hidden></label>
            <button class="btn primary sm" id="pvNew">＋ New</button>
          </div>
          <div class="pv-grid">${list.map(c => `
            <div class="pv-card">
              <div class="flex between" style="gap:6px;align-items:center">
                <b>${esc(c.name)}</b>
                <span class="chip">${esc((c.mode || 'image').toUpperCase())}</span>
              </div>
              <p>${esc(c.prompt)}</p>
              <div class="pv-meta">
                ${c.model ? `<span>⬡ ${esc(c.model)}</span>` : ''}
                ${c.seed ? `<span># ${esc(c.seed)}</span>` : ''}
                ${c.palette ? `<span class="pv-dots">${c.palette.split(',').slice(0,5).map(h=>`<i style="background:${esc(h.trim())}"></i>`).join('')}</span>` : ''}
              </div>
              <div class="flex" style="gap:6px;margin-top:8px">
                <button class="btn sm primary" data-use="${esc(c.id)}">Use in Chat</button>
                <button class="btn sm" data-copy="${esc(c.id)}">Copy</button>
                <button class="btn sm danger" data-del="${esc(c.id)}">Delete</button>
              </div>
            </div>`).join('') || '<div class="hint" style="padding:12px">No saved recipes yet — right-click any Gallery image or click ＋ New Recipe!</div>'}
          </div>`;
        const sr = box.querySelector('#pvSearch');
        sr.oninput = () => paint(sr.value);
        box.querySelector('#pvNew').onclick = () => { d.close(); saveToVault({}); };
        const imp = box.querySelector('#pvImport');
        if (imp) imp.onchange = async () => {
          const f = imp.files?.[0]; if (!f) return;
          try {
            const parsed = JSON.parse(await f.text());
            const cards = Array.isArray(parsed) ? parsed : (parsed.cards || []);
            const r = await api('vault/import', 'POST', { cards });
            toast(`Imported ${r.added} new recipe(s) (${r.total} total)`);
            paint(sr.value);
          } catch (e) { toast(e.message || 'Invalid vault JSON'); }
        };
        box.querySelectorAll('[data-use]').forEach(b => {
          b.onclick = () => {
            const c = all.find(x => x.id === b.dataset.use);
            if (!c) return;
            d.close();
            newChat().then(() => setTimeout(() => {
              const inp = $('#composerInput');
              if (inp) { inp.value = c.prompt; inp.focus(); }
              toast(`Loaded recipe "${c.name}"`);
            }, 60));
          };
        });
        box.querySelectorAll('[data-copy]').forEach(b => {
          b.onclick = () => {
            const c = all.find(x => x.id === b.dataset.copy);
            if (c) copyText(c.prompt);
          };
        });
        box.querySelectorAll('[data-del]').forEach(b => {
          b.onclick = async () => {
            try { await api(`vault/${encodeURIComponent(b.dataset.del)}`, 'DELETE'); paint(sr.value); }
            catch (e) { toast(e.message); }
          };
        });
      } catch (e) { box.textContent = e.message || 'Could not load vault.'; }
    }
    paint();
  }

  return { toggleFocus, setFocus, pinToBoard, openMoodboard, openAudioEdit, openAssetChain, saveToVault, openVault };
})();
