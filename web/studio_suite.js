/* Atelier AI — Suite Wave:
 *  1. Batch Convert Selected Assets -> ZIP
 *  2. Image Watermark / Resize / Aspect-Crop Studio
 *  3. Sprite Sheet Exporter & Seamless 3x3 Texture Checker
 *  4. Video Frame Grabber, Speed, Mute, Reverse & Lanczos Upscaler
 *  5. Custom Tag Manager & Smart Collections
 *  6. Live Progress Ring & Subtle Completion Sound Chime */
window.studioSuite = (() => {
  const CHIME_KEY = 'studio.completion.chime';

  /* ---------- 1. Batch Convert Selected Assets -> ZIP ---------- */
  function openBatchConvert(ids) {
    const list = (ids || []).filter(Boolean);
    if (!list.length) return toast('Select one or more Gallery items first.');
    const d = studioDialog(`Batch Convert (${list.length} item(s)) → ZIP`, `
      <p class="hint" style="margin:0 0 10px">Converts all compatible selected assets locally via FFmpeg and downloads a single ZIP (keeps Gallery clean!).</p>
      <div class="ae-grid">
        <label>Target Format
          <select id="bcFmt" class="mini-select" style="width:100%;padding:8px">
            <optgroup label="Images">
              ${['webp','png','jpg','avif','bmp','tiff','ico'].map(f => `<option value="${f}">.${f.toUpperCase()}</option>`).join('')}
            </optgroup>
            <optgroup label="Audio (UE5 / Game)">
              ${['ogg','mp3','wav','flac','opus','m4a','aac','aiff'].map(f => `<option value="${f}">.${f.toUpperCase()}</option>`).join('')}
            </optgroup>
            <optgroup label="Video">
              ${['mp4','webm','gif','mkv','mov','avi'].map(f => `<option value="${f}">.${f.toUpperCase()}</option>`).join('')}
            </optgroup>
          </select>
        </label>
        <label>Max Image Width (0 = original)<input id="bcW" type="number" min="0" max="4096" step="64" value="0"></label>
      </div>
      <div class="flex between" style="margin-top:14px;align-items:center">
        <span class="hint">Incompatible file types are safely skipped.</span>
        <button class="btn primary sm" id="bcGo">⇩ Convert &amp; Download ZIP</button>
      </div>
    `);
    d.querySelector('#bcGo').onclick = async () => {
      const btn = d.querySelector('#bcGo');
      const fmt = d.querySelector('#bcFmt').value;
      btn.disabled = true; btn.textContent = 'Converting…';
      try {
        const resp = await fetch('/api/assets/batch-convert-zip', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ids: list, fmt, max_width: Number(d.querySelector('#bcW').value || 0), quality: 88 }),
        });
        if (!resp.ok) throw new Error((await resp.json().catch(() => ({}))).detail || 'Batch convert failed');
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = `atelier-converted-${list.length}-${fmt}.zip`;
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 4000);
        toast(`Downloaded converted .${fmt.toUpperCase()} ZIP!`);
        d.close();
      } catch (e) {
        toast(e.message || 'Batch convert failed');
        btn.disabled = false; btn.textContent = '⇩ Convert & Download ZIP';
      }
    };
  }

  /* ---------- 2. Image Watermark / Resize / Aspect-Crop Studio ---------- */
  function openImageTransform(a) {
    if (!a) return;
    const url = `/api/assets/${encodeURIComponent(a.id)}/file`;
    const presets = [
      ['orig', 'Original'],
      ['16:9', '16:9 YouTube (1920×1080)'],
      ['9:16', '9:16 Reels (1080×1920)'],
      ['1:1', '1:1 Icon (1024×1024)'],
      ['ue512', 'UE Texture 512×512'],
      ['ue1024', 'UE Texture 1024×1024'],
      ['ue2048', 'UE Texture 2048×2048'],
      ['4:3', '4:3 Classic (1440×1080)'],
    ];
    const d = studioDialog(`Crop / Resize / Watermark · ${a.name}`, `
      <div style="text-align:center;background:#080a0e;border:1px solid var(--border);border-radius:12px;padding:8px;margin-bottom:10px">
        <img src="${url}" style="max-height:220px;max-width:100%;border-radius:8px" alt="${esc(a.name)}">
      </div>
      <div class="ae-grid">
        <label>Crop / Resize Preset
          <select id="trPreset" class="mini-select" style="width:100%;padding:8px">
            ${presets.map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}
          </select>
        </label>
        <label>Output Format
          <select id="trFmt" class="mini-select" style="width:100%;padding:8px">
            ${['png','webp','jpg','bmp','tiff','avif'].map(f => `<option value="${f}">.${f.toUpperCase()}</option>`).join('')}
          </select>
        </label>
        <label>Corner Watermark (optional)<input id="trWm" placeholder="e.g. © Atelier AI"></label>
        <label>Watermark Corner
          <select id="trPos" class="mini-select" style="width:100%;padding:8px">
            <option value="br">Bottom Right</option><option value="bl">Bottom Left</option>
            <option value="tr">Top Right</option><option value="tl">Top Left</option>
          </select>
        </label>
      </div>
      <div class="flex between" style="margin-top:12px;align-items:center">
        <span class="hint">Zero VRAM via FFmpeg · auto-linked in Version Chain.</span>
        <button class="btn primary sm" id="trGo">Apply &amp; Save</button>
      </div>
    `);
    d.querySelector('#trGo').onclick = async () => {
      const btn = d.querySelector('#trGo');
      btn.disabled = true; btn.textContent = 'Applying…';
      try {
        const res = await api(`assets/${encodeURIComponent(a.id)}/transform`, 'POST', {
          preset: d.querySelector('#trPreset').value,
          watermark_text: d.querySelector('#trWm').value,
          watermark_pos: d.querySelector('#trPos').value,
          fmt: d.querySelector('#trFmt').value,
        });
        toast(`Saved "${res.asset?.name}"!`);
        d.close();
        if (typeof refreshAll === 'function') await refreshAll();
      } catch (e) {
        toast(e.message || 'Transform failed');
        btn.disabled = false; btn.textContent = 'Apply & Save';
      }
    };
  }

  /* ---------- 3. Seamless 3x3 Texture Checker & Sprite Sheet ---------- */
  function openTileChecker(a) {
    if (!a) return;
    const url = `/api/assets/${encodeURIComponent(a.id)}/file`;
    const d = studioDialog(`Seamless 3×3 Texture Checker · ${a.name}`, `
      <div class="flex between" style="margin-bottom:8px;align-items:center;gap:8px">
        <span class="hint">Inspect horizontal &amp; vertical seams for Unreal/Blender tiling materials.</span>
        <div class="flex" style="gap:6px">
          <button class="btn sm" id="tc2">2×2</button>
          <button class="btn sm primary" id="tc3">3×3</button>
          <button class="btn sm" id="tc4">4×4</button>
        </div>
      </div>
      <div id="tcBox" class="tile-check-box" style="background-image:url('${url}');background-size:33.333% 33.333%"></div>
    `);
    d.classList.add('mb-dialog');
    const box = d.querySelector('#tcBox');
    [['#tc2','50% 50%'],['#tc3','33.333% 33.333%'],['#tc4','25% 25%']].forEach(([sel, sz]) => {
      d.querySelector(sel).onclick = e => {
        box.style.backgroundSize = sz;
        d.querySelectorAll('.btn.sm').forEach(b => b.classList.remove('primary'));
        e.target.classList.add('primary');
      };
    });
  }

  async function openSpriteSheet(overrideIds = null) {
    const pool = (typeof assets !== 'undefined' ? assets : []).filter(a => window.galleryCtx?.mediaType(a) === 'image');
    const chosen = (overrideIds && overrideIds.length)
      ? overrideIds.map(id => pool.find(a => a.id === id)).filter(Boolean)
      : pool.slice(0, 8);
    if (chosen.length < 2) return toast('Select at least 2 images to build a sprite sheet.');
    const d = studioDialog(`Sprite Sheet Exporter (${chosen.length} frame(s))`, `
      <div class="flex between" style="margin-bottom:8px;gap:8px;flex-wrap:wrap;align-items:center">
        <div class="flex" style="gap:8px;align-items:center">
          <label class="hint">Frame px <input id="spSz" type="number" min="64" max="1024" step="64" value="256" style="width:76px"></label>
          <label class="hint">Cols <input id="spCols" type="number" min="1" max="16" value="${chosen.length}" style="width:60px"></label>
        </div>
        <button class="btn primary sm" id="spDl">⇩ Export Sprite Sheet PNG</button>
      </div>
      <div style="background:#080a0e;border:1px solid var(--border);border-radius:10px;padding:10px;overflow:auto;text-align:center">
        <canvas id="spCanvas" style="max-width:100%;height:auto"></canvas>
      </div>
    `);
    d.classList.add('mb-dialog');
    const cv = d.querySelector('#spCanvas');
    async function draw() {
      const sz = Math.max(64, Math.min(1024, Number(d.querySelector('#spSz').value || 256)));
      const cols = Math.max(1, Math.min(16, Number(d.querySelector('#spCols').value || chosen.length)));
      const rows = Math.ceil(chosen.length / cols);
      cv.width = cols * sz; cv.height = rows * sz;
      const ctx = cv.getContext('2d');
      ctx.clearRect(0, 0, cv.width, cv.height);
      for (let i = 0; i < chosen.length; i++) {
        try {
          const im = new Image(); im.crossOrigin = 'anonymous';
          im.src = `/api/assets/${encodeURIComponent(chosen[i].id)}/file`;
          await im.decode();
          ctx.drawImage(im, (i % cols) * sz, Math.floor(i / cols) * sz, sz, sz);
        } catch {}
      }
    }
    d.querySelector('#spSz').onchange = draw;
    d.querySelector('#spCols').onchange = draw;
    d.querySelector('#spDl').onclick = () => {
      const a = document.createElement('a');
      a.download = `sprite-sheet-${chosen.length}f.png`; a.href = cv.toDataURL('image/png');
      document.body.appendChild(a); a.click(); a.remove();
      toast('Exported Sprite Sheet PNG!');
    };
    draw();
  }

  /* ---------- 4. Video Frame Grabber, Speed, Mute, Reverse & Neural Upscaler ---------- */
  async function openVideoTools(a) {
    if (!a) return;
    const url = `/api/assets/${encodeURIComponent(a.id)}/file`;
    let enh = { lanczos: { ready: true }, realesrgan: { ready: false }, pid: { ready: false }, rife: { ready: false } };
    try { enh = await api('video/enhancers'); } catch {}
    const badge = ok => ok ? '<span class="chip good">READY</span>' : '<span class="chip warn">SETUP</span>';
    const d = studioDialog(`Video Tools & Neural Upscale · ${a.name}`, `
      <video id="vtVid" controls src="${url}" style="width:100%;max-height:260px;border-radius:10px;background:#000"></video>
      <div class="hint" id="vtTime" style="margin:6px 0 10px">Current timestamp: 0.00s (scrub video before grabbing frame)</div>
      <div class="vt-grid">
        <button class="btn primary sm" data-vt="grab_frame">📸 Grab PNG Frame</button>
        <button class="btn sm" data-vt="mute">🔇 Strip Audio</button>
        <button class="btn sm" data-vt="reverse">⏪ Reverse</button>
        <button class="btn sm" data-vt="speed" data-spd="0.5">0.5× Slow-Mo</button>
        <button class="btn sm" data-vt="speed" data-spd="1.5">1.5× Fast</button>
        <button class="btn sm" data-vt="speed" data-spd="2">2× Timelapse</button>
        <button class="btn sm" data-vt="upscale" data-h="1080">↑ FFmpeg 1080p</button>
        <button class="btn sm" data-vt="upscale" data-h="1440">↑ FFmpeg 1440p</button>
        <button class="btn sm" data-vt="upscale" data-h="2160">↑ FFmpeg 4K</button>
      </div>
      <div class="vt-neural">
        <div class="hint" style="font-weight:700;margin-bottom:6px;text-transform:uppercase;letter-spacing:.06em;font-size:10px">Neural GPU Video Enhancement</div>
        <div class="flex" style="gap:7px;flex-wrap:wrap;align-items:center">
          <button class="btn sm" data-enh="realesrgan">⚡ RealESRGAN 4× ${badge(enh.realesrgan?.ready)}</button>
          <button class="btn sm primary" data-enh="esrgan_rife">✨ 4× Upscale → 48 FPS ${badge(enh.realesrgan?.ready && enh.rife?.ready)}</button>
          <button class="btn sm" data-enh="pid">✦ ComfyUI-PiD 4K ${badge(enh.pid?.ready)}</button>
          <button class="btn sm" data-enh="rife">⇄ RIFE 2× FPS ${badge(enh.rife?.ready)}</button>
          ${!enh.rife?.ready ? `<button class="btn sm primary" id="vtGetRife">⬇ Install rife47.pth (~21 MB)</button>` : ''}
        </div>
      </div>
    `);
    d.classList.add('mb-dialog');
    const vid = d.querySelector('#vtVid');
    const tm = d.querySelector('#vtTime');
    vid.addEventListener('timeupdate', () => { tm.textContent = `Current timestamp: ${vid.currentTime.toFixed(2)}s`; });
    d.addEventListener('close', () => vid.pause());
    d.querySelectorAll('[data-vt]').forEach(btn => {
      btn.onclick = async () => {
        const action = btn.dataset.vt;
        btn.disabled = true; const old = btn.textContent; btn.textContent = 'Working…';
        try {
          const res = await api(`assets/${encodeURIComponent(a.id)}/video-tool`, 'POST', {
            action,
            time_sec: vid.currentTime || 0,
            speed: Number(btn.dataset.spd || 1.0),
            target_height: Number(btn.dataset.h || 1080),
          });
          toast(`Saved "${res.asset?.name}" & linked in Version Chain!`);
          if (typeof refreshAll === 'function') await refreshAll();
        } catch (e) { toast(e.message || 'Video tool failed'); }
        finally { btn.disabled = false; btn.textContent = old; }
      };
    });
    const getRife = d.querySelector('#vtGetRife');
    if (getRife) getRife.onclick = async () => {
      getRife.disabled = true; getRife.textContent = 'Downloading ~21 MB…';
      try {
        const r = await api('video/download-rife', 'POST', {});
        toast(`rife47.pth ready (${(Number(r.bytes || 0) / 1048576).toFixed(1)} MB)!`);
        d.close(); openVideoTools(a);
      } catch (e) { toast(e.message || 'Download failed'); getRife.disabled = false; getRife.textContent = '⬇ Install rife47.pth (~21 MB)'; }
    };
    d.querySelectorAll('[data-enh]').forEach(btn => {
      btn.onclick = async () => {
        const mode = btn.dataset.enh;
        btn.disabled = true;
        try {
          await api(`assets/${encodeURIComponent(a.id)}/enhance-video`, 'POST', { mode });
          toast(`Queued ${mode.toUpperCase()} enhancement job!`);
          d.close();
          if (typeof refreshAll === 'function') await refreshAll();
        } catch (e) { toast(e.message || 'Enhancement failed'); }
        finally { btn.disabled = false; }
      };
    });
  }

  /* ---------- 4b. Textured TRELLIS.2 3D Modal (Quality Slider) ---------- */
  function openTo3D(a) {
    if (!a) return;
    const d = studioDialog(`Image → Textured 3D GLB (TRELLIS.2) · ${a.name}`, `
      <div class="ae-grid" style="align-items:center">
        <label>Voxel Resolution
          <select id="t3Res" class="mini-select" style="width:100%;padding:8px">
            <option value="32">Draft · 32 (fastest)</option>
            <option value="64" selected>Standard · 64 (sharp, recommended)</option>
            <option value="128">High · 128 (detailed, heavy VRAM)</option>
          </select>
        </label>
        <label style="display:flex;align-items:center;gap:8px;color:var(--text)">
          <input type="checkbox" id="t3Tex" checked> Texturing (trellis_2_texture_vae)
        </label>
        <label style="display:flex;align-items:center;gap:8px;color:var(--text)">
          <input type="checkbox" id="t3Bake" checked> Bake UV PBR Maps (BaseColor + Metal/Rough)
        </label>
        <label style="display:flex;align-items:center;gap:8px;color:var(--text)">
          <input type="checkbox" id="t3Game"> Game-Ready Unreal (Decimate + FillHoles + Normal + AO)
        </label>
        <label>UV Texture Atlas
          <select id="t3Atlas" class="mini-select" style="width:100%;padding:8px">
            <option value="1024" selected>1024×1024 (Fast / Balanced)</option>
            <option value="2048">2048×2048 (Crisp Unreal PBR)</option>
          </select>
        </label>
      </div>
      <div class="ae-grid" style="margin-top:10px">
        <label class="hint">Diffusion Steps: <b id="t3StVal">20</b>
          <input id="t3Steps" type="range" min="8" max="36" step="2" value="20" oninput="document.getElementById('t3StVal').textContent=this.value">
        </label>
        <label class="hint">Target Polycount (Game-Ready): <b id="t3FaceVal">50,000</b>
          <input id="t3Faces" type="range" min="5000" max="200000" step="5000" value="50000" oninput="document.getElementById('t3FaceVal').textContent=Number(this.value).toLocaleString()">
        </label>
      </div>
      <div class="flex between" style="margin-top:14px;align-items:center">
        <span class="hint">23-node Game-Ready pipeline outputs PBR BaseColor, Roughness, Metallic, Normal &amp; AO maps.</span>
        <button class="btn primary sm" id="t3Go">⬡ Generate 3D GLB</button>
      </div>
    `);
    d.querySelector('#t3Go').onclick = async () => {
      try {
        await api(`assets/${encodeURIComponent(a.id)}/to-3d`, 'POST', {
          resolution: d.querySelector('#t3Res').value,
          steps: Number(d.querySelector('#t3Steps').value || 20),
          textured: d.querySelector('#t3Tex').checked,
          bake_pbr: d.querySelector('#t3Bake').checked,
          game_ready: d.querySelector('#t3Game').checked,
          target_faces: Number(d.querySelector('#t3Faces').value || 50000),
          texture_size: Number(d.querySelector('#t3Atlas').value || 1024),
        });
        toast('Queued Textured TRELLIS.2 3D job!');
        d.close();
        if (typeof refreshAll === 'function') await refreshAll();
      } catch (e) { toast(e.message || '3D generation failed'); }
    };
  }

  /* ---------- 4c. Batch Export Preset Packs (Unreal / Web) ---------- */
  async function exportPack(ids, pack = 'unreal') {
    const list = (ids || []).filter(Boolean);
    if (!list.length) return toast('Select one or more Gallery items first.');
    toast(`Building ${pack === 'unreal' ? 'Unreal Engine' : 'Web'} pack (${list.length} item(s))…`);
    try {
      const resp = await fetch('/api/assets/export-pack', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids: list, pack }),
      });
      if (!resp.ok) throw new Error((await resp.json().catch(() => ({}))).detail || 'Export pack failed');
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = `atelier-${pack}-pack-${list.length}.zip`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 4000);
      toast(`Downloaded ${pack === 'unreal' ? 'Unreal Engine' : 'Web'} ZIP pack!`);
    } catch (e) { toast(e.message || 'Pack export failed'); }
  }

  /* ---------- 5. Custom Tag Manager & Smart Collections ---------- */
  function openTagEditor(a) {
    if (!a) return;
    let curTags = [];
    try { curTags = Array.isArray(a.tags) ? a.tags : JSON.parse(a.tags || '[]'); } catch {}
    const d = studioDialog(`Manage Tags · ${a.name}`, `
      <label class="hint" style="display:grid;gap:6px">Comma-separated tags
        <input id="tgInp" value="${esc(curTags.join(', '))}" placeholder="slumdawg, portrait, neon, hero">
      </label>
      <div class="flex between" style="margin-top:12px">
        <span class="hint">Use tags with Smart Collections for instant filtering.</span>
        <button class="btn primary sm" id="tgSave">Save Tags</button>
      </div>
    `);
    d.querySelector('#tgSave').onclick = async () => {
      const tags = d.querySelector('#tgInp').value.split(',').map(s => s.trim()).filter(Boolean);
      try {
        const updated = await api(`assets/${encodeURIComponent(a.id)}`, 'PATCH', { tags });
        const idx = assets.findIndex(x => x.id === a.id);
        if (idx !== -1 && updated) assets[idx] = updated;
        toast('Tags saved!');
        d.close();
        if (typeof render === 'function') render();
      } catch (e) { toast(e.message || 'Could not save tags'); }
    };
  }

  async function openCollections() {
    const d = studioDialog('Smart Collections', '<div id="colBody" class="hint" style="padding:12px">Loading collections…</div>');
    async function paint() {
      const box = d.querySelector('#colBody'); if (!box) return;
      try {
        const res = await api('collections');
        const list = res.collections || [];
        box.innerHTML = `
          <div style="display:grid;grid-template-columns:1.1fr 110px 1.2fr auto;gap:6px;margin-bottom:12px">
            <input id="colName" placeholder="Collection name (e.g. Hero Portraits)">
            <select id="colKind" class="mini-select"><option value="all">All</option><option value="image">Images</option><option value="video">Videos</option><option value="audio">Audio</option><option value="3d">3D</option><option value="fav">★ Favs</option></select>
            <input id="colQ" placeholder="Tag / keyword filter">
            <button class="btn primary sm" id="colAdd">＋ Save</button>
          </div>
          <div style="display:grid;gap:7px">${list.map(c => `
            <div class="card" style="padding:9px 12px;display:flex;justify-content:space-between;align-items:center;gap:8px">
              <div><b>${esc(c.name)}</b> <span class="chip">${esc(c.kind.toUpperCase())}</span>${c.query ? ` <span class="hint">"${esc(c.query)}"</span>` : ''}</div>
              <div class="flex" style="gap:6px">
                <button class="btn sm primary" data-apply="${esc(c.id)}">Apply</button>
                <button class="btn sm danger" data-del="${esc(c.id)}">Delete</button>
              </div>
            </div>`).join('') || '<div class="hint">No smart collections yet — save a filter rule above!</div>'}
          </div>`;
        box.querySelector('#colAdd').onclick = async () => {
          try {
            await api('collections', 'POST', { name: box.querySelector('#colName').value, kind: box.querySelector('#colKind').value, query: box.querySelector('#colQ').value });
            toast('Smart Collection saved!'); paint();
          } catch (e) { toast(e.message); }
        };
        box.querySelectorAll('[data-apply]').forEach(b => {
          b.onclick = () => {
            const c = list.find(x => x.id === b.dataset.apply);
            if (!c) return;
            d.close();
            go('gallery');
            setTimeout(() => { galleryCtx?.setFilter(c.kind || 'all'); galleryCtx?.setQuery(c.query || ''); }, 60);
          };
        });
        box.querySelectorAll('[data-del]').forEach(b => {
          b.onclick = async () => { try { await api(`collections/${encodeURIComponent(b.dataset.del)}`, 'DELETE'); paint(); } catch (e) { toast(e.message); } };
        });
      } catch (e) { box.textContent = e.message; }
    }
    paint();
  }

  /* ---------- 6. Subtle Completion Sound Chime + Title Pulse ---------- */
  const chimeOn = () => localStorage.getItem(CHIME_KEY) !== '0';
  function toggleChime() {
    const next = !chimeOn();
    localStorage.setItem(CHIME_KEY, next ? '1' : '0');
    toast(`Completion Chime ${next ? 'ON 🔔' : 'OFF'}`);
    if (next) playChime();
  }
  function playChime() {
    if (!chimeOn()) return;
    try {
      const ac = new (window.AudioContext || window.webkitAudioContext)();
      const now = ac.currentTime;
      [523.25, 659.25].forEach((freq, i) => {
        const osc = ac.createOscillator(), gain = ac.createGain();
        osc.type = 'sine'; osc.frequency.value = freq;
        gain.gain.setValueAtTime(0.001, now + i * 0.11);
        gain.gain.exponentialRampToValueAtTime(0.08, now + i * 0.11 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.001, now + i * 0.11 + 0.35);
        osc.connect(gain); gain.connect(ac.destination);
        osc.start(now + i * 0.11); osc.stop(now + i * 0.11 + 0.38);
      });
      setTimeout(() => ac.close(), 700);
    } catch {}
  }

  let prevRunning = 0;
  async function hydrateHomeKpis() {
    const strip = document.getElementById('homeKpiStrip');
    if (!strip) return;
    try {
      const h = await api('system/home-health');
      const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
      set('kpiDisk', `${h.disk_free_gb} GB`);
      set('kpiVram', String(h.vram_mode || 'balanced').replace(/^./, c => c.toUpperCase()));
      set('kpiUpdates', h.pending_updates ? `${h.pending_updates} due` : 'Up to date');
      set('kpiVault', String(h.vault_count || 0));
    } catch {}
  }
  setInterval(() => {
    if (document.getElementById('kpiDisk')?.textContent === '…') hydrateHomeKpis();
  }, 600);
  setInterval(() => {
    if (typeof jobs === 'undefined') return;
    const running = jobs.filter(j => j.status === 'running' || j.status === 'queued').length;
    if (prevRunning > 0 && running === 0) {
      playChime();
      const orig = document.title;
      if (!orig.startsWith('✓ ')) {
        document.title = '✓ Done · Atelier AI';
        setTimeout(() => { document.title = 'Atelier AI'; }, 6000);
      }
    }
    prevRunning = running;
  }, 2400);

  async function sync3dOutputs() {
    try {
      const r = await api('3d/recent?auto_import=true');
      const added = (r.models || []).filter(x => x.imported).length;
      toast(`Synced ${(r.models || []).length} GLB(s) from output/3d (+${added} new in Gallery)`);
      if (typeof refreshAll === 'function') await refreshAll();
    } catch (e) { toast(e.message || '3D sync failed'); }
  }

  function open3dViewer(aid, name = '3D Model') {
    const d = studioDialog(`3D Turntable · ${name}`, `<studio-model data-id="${esc(aid)}" style="display:block;min-height:420px"></studio-model>`);
    d.classList.add('mb-dialog');
  }

  async function openSetupWizard() {
    const d = studioDialog('First-Time PC Setup & Recommended Models', '<div id="swBody" class="hint" style="padding:14px">Inspecting your PC &amp; installed models…</div>');
    try {
      const g = await api('system/setup-guide');
      const ch = g.checks || {};
      const row = (lbl, ok) => `<span class="chip ${ok ? 'good' : 'warn'}">${ok ? '✓' : '!'} ${esc(lbl)}</span>`;
      d.querySelector('#swBody').innerHTML = `
        <div class="flex" style="gap:6px;flex-wrap:wrap;margin-bottom:12px">
          ${row('ComfyUI Folder', ch.comfyui_dir)}${row('FFmpeg', ch.ffmpeg)}${row('Ollama Models', ch.ollama_online)}${row('RIFE 4.7', ch.rife47)}
        </div>
        <div style="display:grid;gap:8px">${(g.recommended_models || []).map(r => `
          <div class="card" style="padding:10px 12px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
            <div><small class="hint">${esc(r.role)}</small><br><b>${esc(r.name)}</b><div class="hint">${esc(r.note)}</div></div>
            <span class="chip ${r.status === 'installed' ? 'good' : (r.status === 'partial' ? 'warn' : '')}">${esc(r.status.toUpperCase())}</span>
          </div>`).join('')}
        </div>
        <div class="flex between" style="margin-top:12px;padding-top:10px;border-top:1px solid var(--border)">
          <button class="btn sm" onclick="studioSuite.openBenchmark()">⚡ Model Benchmark</button>
          <button class="btn primary sm" onclick="studioSuite.sync3dOutputs()">⬡ Sync 3D Outputs</button>
        </div>`;
    } catch (e) { d.querySelector('#swBody').textContent = e.message; }
  }

  async function openBenchmark() {
    const d = studioDialog('Model Benchmark Card (RTX 5080)', '<div id="bmBody" class="hint" style="padding:14px">Loading flagship models…</div>');
    try {
      const res = await api('system/benchmark', 'POST', {});
      d.querySelector('#bmBody').innerHTML = `
        <p class="hint" style="margin:0 0 10px"><b>${esc(res.gpu)}</b> · Detected flagship models ready for head-to-head testing:</p>
        <div style="display:grid;gap:8px">${(res.models || []).map(m => `
          <div class="card" style="padding:10px 12px;display:flex;justify-content:space-between;align-items:center">
            <div><b>${esc(m.name)}</b><div class="hint">${esc(m.family)}</div></div>
            <span class="chip good">${m.size_gb ? `${m.size_gb} GB` : 'READY'}</span>
          </div>`).join('') || '<div class="hint">No flagship checkpoints found yet.</div>'}
        </div>
        <div class="flex between" style="margin-top:12px;align-items:center">
          <span class="hint">${esc(res.note || '')}</span>
          <button class="btn primary sm" onclick="studioLab.openAbMatrix()">⊞ Run Live A/B Test</button>
        </div>`;
    } catch (e) { d.querySelector('#bmBody').textContent = e.message; }
  }

  return { openBatchConvert, openImageTransform, openTileChecker, openSpriteSheet, openVideoTools, openTo3D, exportPack, sync3dOutputs, open3dViewer, openSetupWizard, openBenchmark, openTagEditor, openCollections, toggleChime, playChime, chimeOn };
})();
