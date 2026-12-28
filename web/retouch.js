/* Client-side Retouch Modal (0 VRAM, pure HTML Canvas):
 * - Spot Heal (light local blend to fix blemishes/moles/stray marks)
 * - Liquify Push / Shrink / Grow
 * - Hold for Original, Undo/Redo (Ctrl+Z / Ctrl+Shift+Z), [ / ] brush size
 * - Save Copy directly back to Studio Gallery
 */
(function () {
  let overlay = null;
  let canvas = null;
  let ctx = null;
  let origData = null;
  let undoStack = [];
  let redoStack = [];
  let tool = 'heal';
  let brush = 36;
  let strength = 0.45;
  let dragging = false;
  let lastPt = null;
  let showingOrig = false;
  let currentAsset = null;
  let savedSnapshot = null;

  function ensureModal() {
    if (overlay) return overlay;
    overlay = document.createElement('div');
    overlay.className = 'retouch-overlay';
    overlay.innerHTML = `
      <div class="retouch-box">
        <div class="retouch-head">
          <div class="flex" style="gap:8px;align-items:center;flex-wrap:wrap">
            <b>Retouch</b>
            <span class="hint">0 VRAM · Instant local edit</span>
          </div>
          <div class="flex" style="gap:6px;flex-wrap:wrap">
            <button class="btn sm" id="rtOrigBtn">Hold: Original</button>
            <button class="btn sm" id="rtUndoBtn" title="Ctrl+Z">Undo</button>
            <button class="btn sm" id="rtRedoBtn" title="Ctrl+Shift+Z">Redo</button>
            <button class="btn sm primary" id="rtSaveBtn">Save Copy</button>
            <button class="btn sm" id="rtCloseBtn">✕</button>
          </div>
        </div>
        <div class="retouch-tools">
          <div class="flex" style="gap:6px;flex-wrap:wrap">
            ${[['heal','Spot Heal'],['push','Push'],['shrink','Shrink'],['grow','Grow']].map(([k,l]) =>
              `<button class="btn sm ${k==='heal'?'primary':''}" data-rt-tool="${k}">${l}</button>`).join('')}
          </div>
          <div class="flex" style="gap:10px;align-items:center;flex-wrap:wrap">
            <label class="hint">Size <input type="range" id="rtSize" min="10" max="140" value="36"> <span id="rtSizeVal">36</span></label>
            <label class="hint">Strength <input type="range" id="rtStr" min="10" max="100" value="45"> <span id="rtStrVal">45%</span></label>
          </div>
        </div>
        <div class="retouch-stage">
          <canvas id="rtCanvas"></canvas>
        </div>
      </div>`;
    document.body.appendChild(overlay);
    canvas = overlay.querySelector('#rtCanvas');
    ctx = canvas.getContext('2d', { willReadFrequently: true });

    overlay.querySelector('#rtCloseBtn').onclick = close;
    overlay.querySelector('#rtUndoBtn').onclick = undo;
    overlay.querySelector('#rtRedoBtn').onclick = redo;
    overlay.querySelector('#rtSaveBtn').onclick = saveCopy;
    overlay.querySelectorAll('[data-rt-tool]').forEach(btn => {
      btn.onclick = () => {
        tool = btn.dataset.rtTool;
        overlay.querySelectorAll('[data-rt-tool]').forEach(b => b.classList.toggle('primary', b === btn));
      };
    });
    const sz = overlay.querySelector('#rtSize');
    sz.oninput = () => { brush = Number(sz.value); overlay.querySelector('#rtSizeVal').textContent = brush; };
    const st = overlay.querySelector('#rtStr');
    st.oninput = () => { strength = Number(st.value) / 100; overlay.querySelector('#rtStrVal').textContent = st.value + '%'; };

    const origBtn = overlay.querySelector('#rtOrigBtn');
    const showOrig = () => {
      if (!origData || showingOrig) return;
      showingOrig = true;
      savedSnapshot = ctx.getImageData(0, 0, canvas.width, canvas.height);
      ctx.putImageData(origData, 0, 0);
    };
    const hideOrig = () => {
      if (!showingOrig) return;
      showingOrig = false;
      if (savedSnapshot) ctx.putImageData(savedSnapshot, 0, 0);
      savedSnapshot = null;
    };
    origBtn.onpointerdown = showOrig;
    origBtn.onpointerup = hideOrig;
    origBtn.onpointerleave = hideOrig;

    canvas.onpointerdown = e => {
      if (showingOrig) return;
      dragging = true;
      pushUndo();
      redoStack = [];
      lastPt = canvasPt(e);
      if (tool === 'heal' || tool === 'shrink' || tool === 'grow') applyAt(lastPt.x, lastPt.y, 0, 0);
    };
    canvas.onpointermove = e => {
      if (!dragging || showingOrig) return;
      const pt = canvasPt(e);
      if (tool === 'push') {
        applyAt(pt.x, pt.y, pt.x - lastPt.x, pt.y - lastPt.y);
      } else {
        applyAt(pt.x, pt.y, 0, 0);
      }
      lastPt = pt;
    };
    const endDrag = () => { dragging = false; lastPt = null; };
    canvas.onpointerup = endDrag;
    canvas.onpointerleave = endDrag;

    window.addEventListener('keydown', onKey);
    return overlay;
  }

  function onKey(e) {
    if (!overlay || !overlay.classList.contains('open')) return;
    if (e.key === 'Escape') { close(); return; }
    if (e.key === '[') { brush = Math.max(10, brush - 6); overlay.querySelector('#rtSize').value = brush; overlay.querySelector('#rtSizeVal').textContent = brush; }
    if (e.key === ']') { brush = Math.min(140, brush + 6); overlay.querySelector('#rtSize').value = brush; overlay.querySelector('#rtSizeVal').textContent = brush; }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
      e.preventDefault();
      if (e.shiftKey) redo(); else undo();
    }
  }

  function canvasPt(e) {
    const r = canvas.getBoundingClientRect();
    return {
      x: Math.round((e.clientX - r.left) * (canvas.width / r.width)),
      y: Math.round((e.clientY - r.top) * (canvas.height / r.height)),
    };
  }

  function pushUndo() {
    if (undoStack.length >= 20) undoStack.shift();
    undoStack.push(ctx.getImageData(0, 0, canvas.width, canvas.height));
  }

  function undo() {
    if (!undoStack.length) return;
    redoStack.push(ctx.getImageData(0, 0, canvas.width, canvas.height));
    ctx.putImageData(undoStack.pop(), 0, 0);
  }

  function redo() {
    if (!redoStack.length) return;
    undoStack.push(ctx.getImageData(0, 0, canvas.width, canvas.height));
    ctx.putImageData(redoStack.pop(), 0, 0);
  }

  function applyAt(cx, cy, dx, dy) {
    const r = Math.max(6, Math.round(brush * (canvas.width / Math.max(1, canvas.getBoundingClientRect().width))));
    const x0 = Math.max(0, cx - r), y0 = Math.max(0, cy - r);
    const x1 = Math.min(canvas.width - 1, cx + r), y1 = Math.min(canvas.height - 1, cy + r);
    const w = x1 - x0 + 1, h = y1 - y0 + 1;
    if (w <= 2 || h <= 2) return;
    const src = ctx.getImageData(x0, y0, w, h);
    const dst = ctx.createImageData(w, h);
    dst.data.set(src.data);

    if (tool === 'heal') {
      // Sample surrounding ring average & gently blend inside brush to preserve skin texture
      let sr = 0, sg = 0, sb = 0, n = 0;
      for (let py = 0; py < h; py++) {
        for (let px = 0; px < w; px++) {
          const dist = Math.hypot(x0 + px - cx, y0 + py - cy);
          if (dist >= r * 0.72 && dist <= r) {
            const i = (py * w + px) * 4;
            sr += src.data[i]; sg += src.data[i + 1]; sb += src.data[i + 2]; n++;
          }
        }
      }
      if (!n) return;
      sr /= n; sg /= n; sb /= n;
      for (let py = 0; py < h; py++) {
        for (let px = 0; px < w; px++) {
          const dist = Math.hypot(x0 + px - cx, y0 + py - cy);
          if (dist < r * 0.85) {
            const t = (1 - dist / (r * 0.85));
            const alpha = t * t * Math.min(0.65, strength);
            const i = (py * w + px) * 4;
            dst.data[i] = src.data[i] * (1 - alpha) + sr * alpha;
            dst.data[i + 1] = src.data[i + 1] * (1 - alpha) + sg * alpha;
            dst.data[i + 2] = src.data[i + 2] * (1 - alpha) + sb * alpha;
          }
        }
      }
    } else {
      // Liquify warp: Push / Shrink / Grow
      const str = Math.max(0.05, Math.min(0.9, strength * 0.65));
      const scaleDx = dx * (canvas.width / Math.max(1, canvas.getBoundingClientRect().width));
      const scaleDy = dy * (canvas.height / Math.max(1, canvas.getBoundingClientRect().height));
      for (let py = 0; py < h; py++) {
        for (let px = 0; px < w; px++) {
          const rx = x0 + px - cx, ry = y0 + py - cy;
          const dist = Math.hypot(rx, ry);
          if (dist >= r || dist < 0.001) continue;
          const fall = Math.pow(1 - dist / r, 2);
          let sx = px, sy = py;
          if (tool === 'push') {
            sx = px - scaleDx * fall * str * 1.4;
            sy = py - scaleDy * fall * str * 1.4;
          } else if (tool === 'shrink') {
            sx = px + rx * fall * str * 0.22;
            sy = py + ry * fall * str * 0.22;
          } else if (tool === 'grow') {
            sx = px - rx * fall * str * 0.22;
            sy = py - ry * fall * str * 0.22;
          }
          const ix = Math.max(0, Math.min(w - 1, Math.round(sx)));
          const iy = Math.max(0, Math.min(h - 1, Math.round(sy)));
          const di = (py * w + px) * 4;
          const si = (iy * w + ix) * 4;
          dst.data[di] = src.data[si];
          dst.data[di + 1] = src.data[si + 1];
          dst.data[di + 2] = src.data[si + 2];
          dst.data[di + 3] = src.data[si + 3];
        }
      }
    }
    ctx.putImageData(dst, x0, y0);
  }

  async function open(asset) {
    if (!asset || !asset.id) return;
    currentAsset = asset;
    ensureModal();
    undoStack = [];
    redoStack = [];
    const img = new Image();
    img.crossOrigin = 'same-origin';
    img.src = `/api/assets/${encodeURIComponent(asset.id)}/file`;
    await new Promise((res, rej) => { img.onload = res; img.onerror = () => rej(Error('Could not load image')); });
    // Cap canvas size for snappy zero-lag editing
    const maxDim = 1600;
    const scale = Math.min(1, maxDim / Math.max(img.naturalWidth, img.naturalHeight));
    canvas.width = Math.max(1, Math.round(img.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    origData = ctx.getImageData(0, 0, canvas.width, canvas.height);
    overlay.classList.add('open');
  }

  function close() {
    if (overlay) overlay.classList.remove('open');
    currentAsset = null;
  }

  async function saveCopy() {
    if (!canvas || !currentAsset) return;
    const btn = overlay.querySelector('#rtSaveBtn');
    btn.disabled = true;
    btn.textContent = 'Saving…';
    try {
      const blob = await new Promise(res => canvas.toBlob(res, 'image/png'));
      const base = (currentAsset.name || 'image').replace(/\.[^.]+$/, '');
      const fd = new FormData();
      fd.append('file', blob, `${base}_retouch.png`);
      const res = await fetch('/api/assets/upload', { method: 'POST', headers: studioAuthHeaders(), body: fd });
      if (!res.ok) throw Error('Save failed');
      const created = await res.json();
      if (typeof assets !== 'undefined' && Array.isArray(assets)) assets.unshift(created);
      toast('Saved retouched copy to Gallery');
      close();
      if (typeof render === 'function') render();
    } catch (e) {
      toast(e.message || 'Could not save copy');
    } finally {
      btn.disabled = false;
      btn.textContent = 'Save Copy';
    }
  }

  window.retouchTool = { open, close };
})();
