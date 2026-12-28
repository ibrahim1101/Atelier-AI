/* Atelier AI — Wave 2 Power Suite:
 *  1. Custom Accent Color Picker & UI Spacing Density
 *  2. Inpainting / Erase & Replace Mask Canvas (hands off cleanly to Chat edit mode!)
 *  3. Multi-Speaker Dialogue Stem Stitcher (+ BG Music Ducking via FFmpeg)
 *  4. Reusable Workflow Action Macros (1-click multi-step FFmpeg chains)
 *  5. Auto-Rigging & Motion Bridge (honest Blender 5.2 / Kimodo / UniRig launcher)
 *  6. Automated Health & Duplicate Digest Banner/Modal
 *  7. Auto-embed Interactive 3D Turntable Viewer for .glb items in Chat */
window.studioNext2 = (() => {
  const ACCENT_KEY = 'studio.accent.v1';
  const SPACE_KEY = 'studio.density.v1';
  const ACCENTS = {
    amber: { name: 'Warm Amber', hex: '#e59164', soft: 'rgba(229,145,100,0.14)', glow: 'rgba(229,145,100,0.28)' },
    cyan: { name: 'Electric Cyan', hex: '#38bdf8', soft: 'rgba(56,189,248,0.14)', glow: 'rgba(56,189,248,0.28)' },
    emerald: { name: 'Emerald', hex: '#34d399', soft: 'rgba(52,211,153,0.14)', glow: 'rgba(52,211,153,0.28)' },
    violet: { name: 'Violet', hex: '#a78bfa', soft: 'rgba(167,139,250,0.14)', glow: 'rgba(167,139,250,0.28)' },
    rose: { name: 'Rose', hex: '#fb7185', soft: 'rgba(251,113,133,0.14)', glow: 'rgba(251,113,133,0.28)' },
  };

  /* ---------- 1. Custom Accent Color & Spacing Density ---------- */
  function applyAccent(id) {
    const p = ACCENTS[id] || ACCENTS.amber;
    document.documentElement.style.setProperty('--accent', p.hex);
    document.documentElement.style.setProperty('--accent-soft', p.soft);
    document.documentElement.style.setProperty('--accent-glow', p.glow);
    try { localStorage.setItem(ACCENT_KEY, id in ACCENTS ? id : 'amber'); } catch {}
  }
  function applySpacing(mode) {
    document.body.dataset.spacing = mode === 'compact' ? 'compact' : 'relaxed';
    try { localStorage.setItem(SPACE_KEY, document.body.dataset.spacing); } catch {}
  }
  applyAccent(localStorage.getItem(ACCENT_KEY) || 'amber');
  applySpacing(localStorage.getItem(SPACE_KEY) || 'relaxed');

  function openAppearance() {
    const curA = localStorage.getItem(ACCENT_KEY) || 'amber';
    const curS = localStorage.getItem(SPACE_KEY) || 'relaxed';
    const d = studioDialog('Appearance & Accent Theme', `
      <p class="hint" style="margin:0 0 10px">Pick your signature accent color and UI spacing density.</p>
      <div class="acc-grid">${Object.entries(ACCENTS).map(([k, v]) => `
        <button class="acc-pill ${curA === k ? 'active' : ''}" data-acc="${k}">
          <i style="background:${v.hex}"></i><span>${v.name}</span>
        </button>`).join('')}
      </div>
      <div class="flex between" style="margin-top:14px;padding-top:12px;border-top:1px solid var(--border);align-items:center">
        <span class="hint">UI Spacing Density</span>
        <div class="flex" style="gap:6px">
          <button class="btn sm ${curS === 'relaxed' ? 'primary' : ''}" data-sp="relaxed">Relaxed</button>
          <button class="btn sm ${curS === 'compact' ? 'primary' : ''}" data-sp="compact">Compact</button>
        </div>
      </div>`);
    d.querySelectorAll('[data-acc]').forEach(b => {
      b.onclick = () => {
        applyAccent(b.dataset.acc);
        d.querySelectorAll('[data-acc]').forEach(x => x.classList.toggle('active', x === b));
        toast(`Accent → ${ACCENTS[b.dataset.acc].name}`);
      };
    });
    d.querySelectorAll('[data-sp]').forEach(b => {
      b.onclick = () => {
        applySpacing(b.dataset.sp);
        d.querySelectorAll('[data-sp]').forEach(x => x.classList.toggle('primary', x === b));
      };
    });
  }

  /* ---------- 2. Inpainting / Erase & Replace Mask Canvas ---------- */
  async function openInpaint(a) {
    if (!a) return;
    const url = `/api/assets/${encodeURIComponent(a.id)}/file`;
    const d = studioDialog(`Inpaint / Erase & Replace · ${a.name}`, `
      <div class="flex between" style="margin-bottom:8px;gap:8px;flex-wrap:wrap;align-items:center">
        <label class="hint" style="display:inline-flex;align-items:center;gap:6px">Brush Size <input id="ipSize" type="range" min="10" max="80" value="32" style="width:90px"></label>
        <div class="flex" style="gap:6px">
          <button class="btn sm" id="ipClear">Clear Mask</button>
          <button class="btn primary sm" id="ipSend">Edit in Chat →</button>
        </div>
      </div>
      <div class="ip-stage">
        <img id="ipImg" src="${url}" crossorigin="anonymous" alt="${esc(a.name)}">
        <canvas id="ipMask"></canvas>
      </div>
      <input id="ipPrompt" style="width:100%;margin-top:10px" placeholder="Describe replacement (e.g. replace jacket with matte black leather armor)">
      <p class="hint" style="margin:6px 0 0">Paint over the area you want changed, describe it, then click <b>Edit in Chat</b>.</p>
    `);
    d.classList.add('mb-dialog');
    const img = d.querySelector('#ipImg');
    const cv = d.querySelector('#ipMask');
    const ctx = cv.getContext('2d');
    img.onload = () => { cv.width = img.naturalWidth || 768; cv.height = img.naturalHeight || 768; };
    if (img.complete && img.naturalWidth) { cv.width = img.naturalWidth; cv.height = img.naturalHeight; }

    let dn = false, lx = 0, ly = 0;
    const pos = e => {
      const r = cv.getBoundingClientRect();
      return [(e.clientX - r.left) * (cv.width / r.width), (e.clientY - r.top) * (cv.height / r.height)];
    };
    cv.addEventListener('pointerdown', e => { dn = true; [lx, ly] = pos(e); cv.setPointerCapture(e.pointerId); });
    cv.addEventListener('pointermove', e => {
      if (!dn) return;
      const [x, y] = pos(e);
      ctx.strokeStyle = 'rgba(255, 80, 120, 0.72)';
      ctx.lineWidth = Number(d.querySelector('#ipSize').value || 32) * (cv.width / Math.max(1, cv.clientWidth));
      ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      ctx.beginPath(); ctx.moveTo(lx, ly); ctx.lineTo(x, y); ctx.stroke();
      [lx, ly] = [x, y];
    });
    cv.addEventListener('pointerup', () => { dn = false; });
    d.querySelector('#ipClear').onclick = () => ctx.clearRect(0, 0, cv.width, cv.height);
    d.querySelector('#ipSend').onclick = async () => {
      const promptTxt = d.querySelector('#ipPrompt').value.trim();
      if (!promptTxt) return toast('Enter what to replace or remove.');
      // Export flattened guide (image + highlighted mask) for transparent visual edit handoff
      cv.toBlob(async blob => {
        try {
          let maskId = '';
          if (blob) {
            const fd = new FormData();
            fd.append('file', blob, `mask-${a.id.slice(0, 6)}.png`);
            const r = await fetch('/api/upload', { method: 'POST', body: fd });
            if (r.ok) { const j = await r.json(); maskId = j.asset?.id || j.id || ''; }
          }
          d.close();
          if (typeof composerMode !== 'undefined') composerMode = 'edit';
          if (typeof attachAssetId !== 'undefined') attachAssetId = a.id;
          if (typeof attachFiles !== 'undefined') {
            attachFiles.push({ id: a.id, name: a.name, kind: 'image' });
            if (maskId) attachFiles.push({ id: maskId, name: 'inpaint-mask.png', kind: 'image' });
          }
          await newChat();
          setTimeout(() => {
            const inp = $('#composerInput');
            if (inp) { inp.value = `Edit the masked region: ${promptTxt}`; inp.focus(); }
            if (typeof renderComposerChips === 'function') renderComposerChips();
          }, 80);
          toast('Mask & image ready in Chat Edit mode!');
        } catch (e) { toast(e.message || 'Could not hand off mask'); }
      }, 'image/png');
    };
  }

  /* ---------- 3. Multi-Speaker Dialogue Stitcher (+ BG Music Ducking) ---------- */
  function openDialogueStitcher() {
    const audioList = (typeof assets !== 'undefined' ? assets : []).filter(a => window.galleryCtx?.mediaType(a) === 'audio');
    if (!audioList.length) return toast('Generate or import audio stems in Gallery first.');
    const d = studioDialog('Multi-Speaker Dialogue Stitcher', `
      <p class="hint" style="margin:0 0 8px">Check voice/dialogue stems in order, optionally add a background music bed (auto-ducked!), and mix into one clean track via FFmpeg.</p>
      <div class="ds-list">${audioList.slice(0, 24).map(a => `<label class="ds-row"><input type="checkbox" value="${esc(a.id)}"> <span>${esc(a.name)}</span></label>`).join('')}</div>
      <div class="ae-grid" style="margin-top:10px">
        <label>Background Music (optional)
          <select id="dsBg" class="mini-select" style="width:100%;padding:7px">
            <option value="">None (voice only)</option>
            ${audioList.map(a => `<option value="${esc(a.id)}">${esc(a.name)}</option>`).join('')}
          </select>
        </label>
        <label>Output Format
          <select id="dsFmt" class="mini-select" style="width:100%;padding:7px">
            <option value="mp3">MP3</option><option value="ogg">OGG (UE5)</option><option value="wav">WAV</option><option value="flac">FLAC</option>
          </select>
        </label>
        <label>Gap Between Stems (sec)<input id="dsGap" type="number" step="0.1" min="0" max="4" value="0.35"></label>
        <label>BG Music Volume (0.05–0.8)<input id="dsVol" type="number" step="0.05" min="0.05" max="0.8" value="0.2"></label>
      </div>
      <div class="flex between" style="margin-top:12px;align-items:center">
        <span class="hint">Zero VRAM via FFmpeg · auto-linked in Version Chain.</span>
        <button class="btn primary sm" id="dsGo">♪ Mix &amp; Save</button>
      </div>
    `);
    d.querySelector('#dsGo').onclick = async () => {
      const stems = [...d.querySelectorAll('.ds-list input:checked')].map(el => el.value);
      if (!stems.length) return toast('Select at least one dialogue stem.');
      const btn = d.querySelector('#dsGo'); btn.disabled = true; btn.textContent = 'Mixing…';
      try {
        const res = await api('audio/stitch-dialogue', 'POST', {
          stem_ids: stems,
          bg_music_id: d.querySelector('#dsBg').value,
          gap_sec: Number(d.querySelector('#dsGap').value || 0.35),
          bg_volume: Number(d.querySelector('#dsVol').value || 0.2),
          fmt: d.querySelector('#dsFmt').value,
        });
        toast(`Mixed ${res.stems_mixed} stem(s) → ${res.asset?.name}`);
        d.close();
        if (typeof refreshAll === 'function') await refreshAll();
      } catch (e) { toast(e.message || 'Mix failed'); btn.disabled = false; btn.textContent = '♪ Mix & Save'; }
    };
  }

  /* ---------- 4. Reusable Workflow Action Macros ---------- */
  async function openMacros(targetAsset = null) {
    const d = studioDialog(targetAsset ? `Run Action Macro · ${targetAsset.name}` : 'Workflow Action Macros', '<div id="macBody" class="hint" style="padding:12px">Loading macros…</div>');
    async function paint() {
      const box = d.querySelector('#macBody'); if (!box) return;
      const res = await api('macros');
      const list = res.macros || [];
      box.innerHTML = `
        <p class="hint" style="margin:0 0 10px">One-click zero-VRAM FFmpeg chains (crop, watermark, convert, fade, 1080p upscale).</p>
        <div style="display:grid;gap:7px;margin-bottom:12px">${list.map(m => `
          <div class="card" style="padding:9px 12px;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
            <div><b>${esc(m.name)}</b> <div class="hint">${esc((m.steps || []).join(' → '))}</div></div>
            <div class="flex" style="gap:6px">
              ${targetAsset ? `<button class="btn sm primary" data-run="${esc(m.id)}">▶ Run</button>` : ''}
              ${!m.builtin ? `<button class="btn sm danger" data-del="${esc(m.id)}">Delete</button>` : '<span class="chip">BUILTIN</span>'}
            </div>
          </div>`).join('')}
        </div>
        <div style="border-top:1px solid var(--border);padding-top:10px;display:grid;grid-template-columns:1fr 1.3fr auto;gap:6px">
          <input id="macName" placeholder="Custom macro name">
          <input id="macSteps" placeholder="crop:1:1, wm:Atelier, fmt:webp">
          <button class="btn sm primary" id="macSave">＋ Save</button>
        </div>`;
      box.querySelector('#macSave').onclick = async () => {
        try {
          await api('macros', 'POST', { name: box.querySelector('#macName').value, steps: box.querySelector('#macSteps').value.split(',').map(s => s.trim()).filter(Boolean) });
          toast('Macro saved!'); paint();
        } catch (e) { toast(e.message); }
      };
      box.querySelectorAll('[data-run]').forEach(b => {
        b.onclick = async () => {
          b.disabled = true; b.textContent = 'Running…';
          try {
            const r = await api(`macros/${encodeURIComponent(b.dataset.run)}/run`, 'POST', { asset_id: targetAsset.id });
            toast(`Ran "${r.macro}" → ${r.final_asset?.name}`);
            d.close();
            if (typeof refreshAll === 'function') await refreshAll();
          } catch (e) { toast(e.message); b.disabled = false; b.textContent = '▶ Run'; }
        };
      });
      box.querySelectorAll('[data-del]').forEach(b => {
        b.onclick = async () => { await api(`macros/${encodeURIComponent(b.dataset.del)}`, 'DELETE'); paint(); };
      });
    }
    paint();
  }

  /* ---------- 5. Auto-Rigging & Motion Bridge (Honest Blender 5.2 / Kimodo) ---------- */
  function openAutoRigBridge(a) {
    if (!a) return;
    studioDialog(`Auto-Rig & Motion Bridge · ${a.name}`, `
      <p class="hint" style="margin:0 0 12px">Bridge generated 3D GLB assets into <b>Blender 5.2</b> for armature rigging, weight painting &amp; Unreal FBX export — and pair with <b>Kimodo</b> skeletal motions.</p>
      <div class="wf-grid">
        <button class="wf-card" onclick="openPcApp('blender','${esc(String(a.stored_path || '').replace(/\\/g, '\\\\'))}')"><span class="wf-ico">⬡</span><div><b>Open GLB in Blender 5.2</b><small>Auto-rig, inspect UVs/Normals &amp; export Unreal FBX</small></div></button>
        <button class="wf-card" onclick="studioSuite.open3dViewer('${esc(a.id)}','${esc(a.name)}')"><span class="wf-ico">◈</span><div><b>Turntable PBR Inspector</b><small>Studio / Warm / Rim / Cyber lighting + wireframe</small></div></button>
        <button class="wf-card" onclick="go('tools','media')"><span class="wf-ico">◎</span><div><b>Pair with Kimodo Motion</b><small>Generate skeletal motion clips in Motion &amp; Audio</small></div></button>
      </div>
      <p class="hint" style="margin:10px 0 0">Note: Standalone <b>UniRig</b> automated rigging venv is optional and not installed yet — Blender 5.2 is ready immediately.</p>
    `);
  }

  /* ---------- 6. Automated Health & Duplicate Digest ---------- */
  async function openHealthDigest() {
    const d = studioDialog('Daily Health & Duplicate Digest', '<div id="hdBody" class="hint" style="padding:14px">Scanning Gallery hashes, links &amp; staging…</div>');
    try {
      const h = await api('system/health-digest');
      d.querySelector('#hdBody').innerHTML = `
        <div class="st-summary">
          <div><small>Total Assets</small><b>${h.total_assets}</b></div>
          <div><small>Missing Files</small><b style="color:${h.missing_files ? 'var(--bad)' : 'var(--good)'}">${h.missing_files}</b></div>
          <div><small>Duplicates</small><b style="color:${h.duplicate_assets ? 'var(--warn)' : 'var(--good)'}">${h.duplicate_assets}</b></div>
          <div><small>Temp Staging</small><b>${h.staging_mb} MB (${h.staging_files})</b></div>
          <div><small>Disk Free</small><b>${h.disk_free_gb} GB</b></div>
        </div>
        <div class="flex between" style="margin-top:12px;padding-top:10px;border-top:1px solid var(--border)">
          <span class="hint">${h.needs_attention ? 'Some items need cleanup.' : 'Everything looks crisp and healthy!'}</span>
          <div class="flex" style="gap:6px">
            <button class="btn sm" onclick="studioPro.openAudit()">🧹 Audit Broken</button>
            <button class="btn sm primary" onclick="studioLab.openStorageStats()">◔ Storage</button>
          </div>
        </div>`;
    } catch (e) { d.querySelector('#hdBody').textContent = e.message; }
  }

  /* ---------- 7. Auto-embed Interactive 3D Viewer Button for GLB links in Chat ---------- */
  setInterval(() => {
    if (typeof page === 'undefined' || page !== 'chat') return;
    document.querySelectorAll('.chat-column a[href*="/api/assets/"][href*="/file"]').forEach(a => {
      if (a.dataset.glbWired || !/\.glb(\?|$)/i.test(a.textContent + ' ' + a.getAttribute('title'))) return;
      const m = a.getAttribute('href').match(/\/api\/assets\/([^/?]+)\/file/);
      if (!m) return;
      a.dataset.glbWired = '1';
      const btn = document.createElement('button');
      btn.className = 'btn sm primary';
      btn.style.marginLeft = '6px';
      btn.textContent = '⬡ Preview 3D';
      btn.onclick = () => studioSuite.open3dViewer(decodeURIComponent(m[1]), a.textContent.trim());
      a.after(btn);
    });
  }, 1500);

  return { openAppearance, applyAccent, applySpacing, openInpaint, openDialogueStitcher, openMacros, openAutoRigBridge, openHealthDigest };
})();
