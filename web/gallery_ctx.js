/* Gallery right-click context menu (Windows 11 style), multi-select batch bar,
 * sleek media thumbnails, and "From Gallery" picker modal for Chat. */
(() => {
  const selected = new Set();
  const favKey = 'studio.gallery.favs.v1';
  let favs = new Set();
  try { favs = new Set(JSON.parse(localStorage.getItem(favKey) || '[]')); } catch {}
  let kindFilter = 'all';
  let sortMode = 'newest';
  let densityMode = localStorage.getItem('studio.gallery.density') || 'cozy';
  function setDensity(m) {
    densityMode = ['compact', 'cozy', 'large'].includes(m) ? m : 'cozy';
    try { localStorage.setItem('studio.gallery.density', densityMode); } catch {}
    document.body.dataset.gdensity = densityMode;
    document.querySelectorAll('.g-dens-btn').forEach(b => b.classList.toggle('primary', b.dataset.d === densityMode));
  }
  document.body.dataset.gdensity = densityMode;
  let smartQuery = '';
  let menuEl = null;
  let lastClickedId = null;

  function saveFavs() { try { localStorage.setItem(favKey, JSON.stringify([...favs])); } catch {} }
  function isFav(id) { return favs.has(id); }
  function toggleFav(id, ev) {
    if (ev) ev.stopPropagation();
    if (favs.has(id)) favs.delete(id); else favs.add(id);
    saveFavs();
    render();
  }
  function setFilter(k) { kindFilter = k; render(); }
  function setSort(s) { sortMode = s; render(); }
  function setQuery(q) {
    smartQuery = String(q || '').trim().toLowerCase();
    // Smooth in-place card filtering so typing never steals focus or flickers!
    const grid = document.querySelector('.gallery-grid');
    if (!grid) { render(); return; }
    grid.querySelectorAll('.card-asset[data-aid]').forEach(el => {
      const a = assets.find(x => x.id === el.dataset.aid);
      if (!a) return;
      const hay = `${a.name || ''} ${a.kind || ''} ${a.tags || ''} ${a.source || ''} ${a.metadata || ''}`.toLowerCase();
      el.style.display = (!smartQuery || hay.includes(smartQuery)) ? '' : 'none';
    });
  }
  function filterList(list) {
    let out = kindFilter === 'all' ? list.slice()
      : kindFilter === 'fav' ? list.filter(a => favs.has(a.id))
      : list.filter(a => mediaType(a) === kindFilter);
    if (smartQuery) {
      out = out.filter(a => {
        const hay = `${a.name || ''} ${a.kind || ''} ${a.tags || ''} ${a.source || ''} ${a.metadata || ''}`.toLowerCase();
        return hay.includes(smartQuery);
      });
    }
    if (sortMode === 'oldest') out.reverse();
    else if (sortMode === 'largest') out.sort((a, b) => (b.bytes || 0) - (a.bytes || 0));
    else if (sortMode === 'name') out.sort((a, b) => String(a.name || '').localeCompare(String(b.name || '')));
    else if (sortMode === 'fav') out.sort((a, b) => Number(favs.has(b.id)) - Number(favs.has(a.id)));
    return out;
  }
  function filterBarHtml() {
    const tabs = [['all','All'],['image','Images'],['video','Video'],['audio','Audio'],['3d','3D'],['motion','Motion'],['fav',`★ Favorites (${favs.size})`]];
    return `<div class="g-filter-bar"><div class="flex" style="gap:6px;flex-wrap:wrap">${tabs.map(([k,l]) => `<button class="btn sm ${kindFilter===k?'primary':''}" onclick="galleryCtx.setFilter('${k}')">${l}</button>`).join('')}</div><div class="flex" style="gap:6px;margin-left:auto;flex-wrap:wrap;position:relative"><div class="g-dens-grp" title="Gallery density"><button class="btn sm g-dens-btn ${densityMode==='compact'?'primary':''}" data-d="compact" onclick="galleryCtx.setDensity('compact')">S</button><button class="btn sm g-dens-btn ${densityMode==='cozy'?'primary':''}" data-d="cozy" onclick="galleryCtx.setDensity('cozy')">M</button><button class="btn sm g-dens-btn ${densityMode==='large'?'primary':''}" data-d="large" onclick="galleryCtx.setDensity('large')">L</button></div><button class="btn sm" onclick="galleryCtx.toggleToolsPop(this, event)">Tools ▾</button><input class="mini-select" style="min-width:165px;cursor:text" placeholder="Search captions, tags, seed…" value="${esc(smartQuery)}" oninput="galleryCtx.setQuery(this.value)"><select class="mini-select" onchange="galleryCtx.setSort(this.value)" title="Sort assets">${[['newest','Newest'],['oldest','Oldest'],['largest','Largest'],['name','Name A–Z'],['fav','Favorites First']].map(([k,l]) => `<option value="${k}" ${sortMode===k?'selected':''}>Sort: ${l}</option>`).join('')}</select></div></div>`;
  }

  function mediaType(a) {
    const p = String(a?.stored_path || '').toLowerCase();
    if (/\.(png|jpg|jpeg|webp|gif|bmp)$/.test(p)) return 'image';
    if (/\.(mp4|webm|mov|mkv)$/.test(p)) return 'video';
    if (/\.(wav|mp3|ogg|flac|m4a|aac)$/.test(p)) return 'audio';
    if (/\.npz$|\.bvh$/.test(p)) return 'motion';
    if (/\.glb$|\.gltf$|\.fbx$|\.obj$/.test(p)) return '3d';
    return 'file';
  }

  function thumbHtml(a) {
    const url = `/api/assets/${encodeURIComponent(a.id)}/file`;
    const t = mediaType(a);
    if (t === 'image') return `<img loading="lazy" src="${url}" alt="${esc(a.name)}">`;
    if (t === 'video') return `<video preload="metadata" muted src="${url}"></video><span class="g-badge">VIDEO</span>`;
    if (t === 'audio') {
      const bars = [38, 72, 54, 92, 62, 84, 42, 68, 50, 78, 34, 60];
      return `<div class="g-audio-art"><div class="g-wave">${bars.map(h => `<i style="height:${h}%"></i>`).join('')}</div><small>♪ AUDIO</small></div>`;
    }
    if (t === 'motion') return `<div class="g-audio-art"><span style="font-size:24px;color:var(--accent)">◎</span><small>MOTION</small></div>`;
    if (t === '3d') return `<div class="g-audio-art"><span style="font-size:24px;color:var(--accent)">⬡</span><small>3D MODEL</small></div>`;
    return `<div class="g-audio-art"><span style="font-size:22px;color:var(--muted)">▤</span><small>FILE</small></div>`;
  }

  function isSelected(id) { return selected.has(id); }

  function toggleSelect(id, ev) {
    if (ev) ev.stopPropagation();
    if (ev?.shiftKey && lastClickedId && typeof assets !== 'undefined') {
      const ids = assets.map(x => x.id);
      const a = ids.indexOf(lastClickedId), b = ids.indexOf(id);
      if (a !== -1 && b !== -1) {
        const [lo, hi] = a < b ? [a, b] : [b, a];
        for (let i = lo; i <= hi; i++) selected.add(ids[i]);
      }
    } else {
      if (selected.has(id)) selected.delete(id);
      else selected.add(id);
    }
    lastClickedId = id;
    syncSelectionDom();
  }

  function selectAll() {
    if (typeof assets === 'undefined') return;
    document.querySelectorAll('.card-asset[data-aid]').forEach(el => selected.add(el.dataset.aid));
    syncSelectionDom();
  }

  function clearSelection() {
    selected.clear();
    syncSelectionDom();
  }

  function syncSelectionDom() {
    document.querySelectorAll('.card-asset[data-aid]').forEach(el => {
      const on = selected.has(el.dataset.aid);
      el.classList.toggle('selected', on);
      const cb = el.querySelector('.g-check');
      if (cb) cb.checked = on;
    });
    const bar = document.getElementById('gBatchBar');
    if (bar) {
      bar.classList.toggle('open', selected.size > 0);
      const cnt = bar.querySelector('#gBatchCount');
      if (cnt) cnt.textContent = `${selected.size} selected`;
    }
  }

  function handleCardClick(id, ev) {
    if (ev?.ctrlKey || ev?.metaKey || ev?.shiftKey || selected.size > 0) {
      toggleSelect(id, ev);
      return;
    }
    openAsset(id);
  }

  function batchBarHtml() {
    return `<div class="g-batch-bar ${selected.size ? 'open' : ''}" id="gBatchBar">
      <b id="gBatchCount">${selected.size} selected</b>
      <div class="g-batch-acts">
        <button class="btn sm" onclick="galleryCtx.compareSelected()">◧ Compare</button>
        <button class="btn sm" onclick="studioLab.openContactSheet([...document.querySelectorAll('.card-asset.selected')].map(e=>e.dataset.aid))">▦ Contact Sheet</button>
        <button class="btn sm" onclick="studioSuite.openSpriteSheet([...document.querySelectorAll('.card-asset.selected')].map(e=>e.dataset.aid))">▤ Sprite Sheet</button>
        <button class="btn sm" onclick="studioSuite.openBatchConvert([...document.querySelectorAll('.card-asset.selected')].map(e=>e.dataset.aid))">⇄ Convert ZIP</button>
        <button class="btn sm" onclick="studioSuite.exportPack([...document.querySelectorAll('.card-asset.selected')].map(e=>e.dataset.aid),'unreal')">UE Pack</button>
        <button class="btn sm" onclick="studioSuite.exportPack([...document.querySelectorAll('.card-asset.selected')].map(e=>e.dataset.aid),'web')">Web Pack</button>
        <button class="btn sm" onclick="galleryCtx.useSelectedInChat()">Use in Chat</button>
        <button class="btn sm" onclick="galleryCtx.exportZip()">Export ZIP</button>
        <button class="btn sm" onclick="galleryCtx.selectAll()">Select All</button>
        <button class="btn sm danger" onclick="galleryCtx.deleteSelected()">Delete</button>
        <button class="btn sm" onclick="galleryCtx.clearSelection()">Clear</button>
      </div>
    </div>`;
  }

  function closeMenu() {
    if (menuEl) { menuEl.remove(); menuEl = null; }
  }

  async function copyImageOrPath(a) {
    try {
      if (mediaType(a) === 'image' && window.ClipboardItem && navigator.clipboard?.write) {
        const resp = await fetch(`/api/assets/${encodeURIComponent(a.id)}/file`);
        const blob = await resp.blob();
        if (blob.type === 'image/png') {
          await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
          toast('Image copied to clipboard');
          return;
        }
      }
    } catch (_) {}
    copyText(a.stored_path || a.name);
  }

  function compareSelected() {
    const imgs = [...selected].map(id => assets.find(x => x.id === id)).filter(a => a && mediaType(a) === 'image');
    if (imgs.length < 2) return toast('Select 2 images to compare.');
    const [a, b] = imgs;
    const d = studioDialog('Before / After Compare', `
      <div class="flex between" style="margin-bottom:8px;font-size:12px;color:var(--muted)">
        <span>${esc(a.name)}</span><span>${esc(b.name)}</span>
      </div>
      <div class="g-cmp-wrap" style="--pos:50%">
        <img src="/api/assets/${encodeURIComponent(b.id)}/file" alt="After">
        <div class="g-cmp-top"><img src="/api/assets/${encodeURIComponent(a.id)}/file" alt="Before"></div>
        <div class="g-cmp-line"></div>
      </div>
      <input type="range" min="0" max="100" value="50" style="width:100%;margin-top:10px" oninput="this.previousElementSibling.style.setProperty('--pos',this.value+'%')">`);
    return d;
  }

  async function autoTagAsset(a) {
    toast(`Auto-tagging "${a.name}" with local vision model…`);
    try {
      const r = await api(`assets/${encodeURIComponent(a.id)}/describe`, 'POST', {});
      const idx = assets.findIndex(x => x.id === a.id);
      if (idx !== -1 && r.asset) assets[idx] = r.asset;
      toast(`Tagged (${r.tags.length}): ${r.tags.slice(0, 4).join(', ')}`);
      render();
    } catch (e) { toast(e.message || 'Auto-tag failed'); }
  }

  async function shareAsset(a) {
    const ids = selected.has(a.id) && selected.size > 1 ? [...selected] : [a.id];
    if (ids.length > 1) {
      await exportZip(ids);
      return;
    }
    const url = `${location.origin}/api/assets/${encodeURIComponent(a.id)}/file?download=1`;
    if (navigator.share) {
      try {
        await navigator.share({ title: a.name, url });
        return;
      } catch (_) {}
    }
    const link = document.createElement('a');
    link.href = url;
    link.download = a.name || 'asset';
    document.body.appendChild(link); link.click(); link.remove();
    toast('Download started for sharing');
  }

  async function renameAssetPrompt(a) {
    const next = prompt('Rename asset:', a.name || '');
    if (!next || !next.trim() || next.trim() === a.name) return;
    try {
      const updated = await api(`assets/${encodeURIComponent(a.id)}`, 'PATCH', { name: next.trim() });
      const idx = assets.findIndex(x => x.id === a.id);
      if (idx !== -1 && updated) assets[idx] = updated;
      toast('Renamed');
      render();
    } catch (e) { toast(e.message || 'Rename failed'); }
  }

  async function deleteSelected(overrideIds) {
    const ids = overrideIds ? [...overrideIds] : [...selected];
    if (!ids.length) return;
    if (!confirm(`Remove ${ids.length} item(s) from Gallery? (Linked external files in your outputs folder are never deleted.)`)) return;
    try {
      const res = await api('assets/batch-delete', 'POST', { ids });
      const gone = new Set(res.deleted || []);
      assets = assets.filter(x => !gone.has(x.id));
      gone.forEach(id => selected.delete(id));
      toast(`Removed ${gone.size} item(s)`);
      render();
    } catch (e) { toast(e.message || 'Delete failed'); }
  }

  async function exportZip(overrideIds) {
    const ids = overrideIds ? [...overrideIds] : [...selected];
    if (!ids.length) return toast('Select at least one asset first.');
    try {
      toast(`Preparing ZIP (${ids.length} item(s))…`);
      const resp = await fetch('/api/assets/batch-zip', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids }),
      });
      if (!resp.ok) throw new Error(`Export failed (${resp.status})`);
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = `atelier-assets-${ids.length}.zip`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 4000);
      toast(`Exported ${ids.length} item(s) to ZIP`);
    } catch (e) { toast(e.message || 'ZIP export failed'); }
  }

  async function useSelectedInChat(overrideIds) {
    const ids = overrideIds ? [...overrideIds] : [...selected];
    if (!ids.length) return;
    const chosen = ids.map(id => assets.find(x => x.id === id)).filter(Boolean);
    if (!chosen.length) return;
    if (typeof useAsRef === 'function' && chosen.length === 1) {
      await useAsRef(chosen[0].id);
      return;
    }
    if (typeof attachFiles !== 'undefined') {
      chosen.forEach(a => {
        if (!attachFiles.some(x => x.id === a.id)) {
          attachFiles.push({ id: a.id, name: a.name, kind: mediaType(a) });
        }
      });
    }
    if (typeof attachAssetId !== 'undefined') attachAssetId = chosen[0].id;
    clearSelection();
    toast(`Attached ${chosen.length} item(s) to Chat`);
    go('chat');
    setTimeout(() => { if (typeof renderComposerChips === 'function') renderComposerChips(); }, 40);
  }

  function useInWorkshop(a) {
    try {
      const key = 'studio.workshop.v1';
      const st = JSON.parse(localStorage.getItem(key) || '{}');
      st.Character = { ...(st.Character || {}), ref: a.id, profile: '' };
      localStorage.setItem(key, JSON.stringify(st));
    } catch (_) {}
    toast(`Loaded "${a.name}" into Workshop`);
    go('workshop');
  }

  function openMenu(id, ev) {
    ev.preventDefault();
    ev.stopPropagation();
    closeMenu();
    const a = assets.find(x => x.id === id);
    if (!a) return;
    const multi = selected.has(id) && selected.size > 1;
    const count = multi ? selected.size : 1;
    const menu = document.createElement('div');
    menu.className = 'g-ctx-menu';
    menu.innerHTML = `
      <div class="g-ctx-strip">
        <button title="Copy" data-act="copy"><span>⧉</span><small>Copy</small></button>
        <button title="Rename" data-act="rename" ${multi ? 'disabled' : ''}><span>✎</span><small>Rename</small></button>
        <button title="Share / Export" data-act="share"><span>↗</span><small>${multi ? 'ZIP' : 'Share'}</small></button>
        <button title="${selected.has(id) ? 'Deselect' : 'Select'}" data-act="select"><span>${selected.has(id) ? '☑' : '☐'}</span><small>${selected.has(id) ? 'Unselect' : 'Select'}</small></button>
        <button class="danger" title="Delete" data-act="delete"><span>🗑</span><small>Delete${multi ? ` (${count})` : ''}</small></button>
      </div>
      <div class="g-ctx-sep"></div>
      <div class="g-ctx-lbl">Quick Actions</div>
      <button class="g-ctx-item" data-act="open"><span>◈</span>Open preview</button>
      <button class="g-ctx-item" data-act="fav"><span>${isFav(id) ? '★' : '☆'}</span>${isFav(id) ? 'Remove from Favorites' : 'Add to Favorites'}</button>
      <button class="g-ctx-item" data-act="ref"><span>💬</span>Use ${multi ? `${count} items` : 'as reference'} in Chat</button>
      ${mediaType(a) === 'image' && !multi ? `<button class="g-ctx-item" data-act="workshop"><span>◇</span>Use in Workshop</button>` : ''}
      ${!multi && ['image','video','audio'].includes(mediaType(a)) ? `<div class="g-ctx-sep"></div><div class="g-ctx-lbl">AI Actions</div>` : ''}
      ${mediaType(a) === 'image' && !multi ? `<button class="g-ctx-item" data-act="autotag"><span>✦</span>Auto-Tag &amp; Describe</button>` : ''}
      ${mediaType(a) === 'image' && !multi ? `<button class="g-ctx-item" data-act="extractprompt"><span>⌘</span>Extract Prompt (VL)</button>` : ''}
      ${mediaType(a) === 'image' && !multi ? `<button class="g-ctx-item" data-act="palette"><span>🎨</span>Extract 5-Color Palette</button>` : ''}
      ${mediaType(a) === 'image' && !multi ? `<button class="g-ctx-item" data-act="inpaint"><span>🖌</span>Inpaint / Erase &amp; Replace</button>` : ''}
      ${mediaType(a) === 'image' && !multi ? `<button class="g-ctx-item" data-act="to3d"><span>⬡</span>Image → Textured 3D GLB</button>` : ''}
      ${mediaType(a) === 'image' && !multi ? `<button class="g-ctx-item" data-act="animate"><span>🎬</span>Animate to Video</button>` : ''}
      ${mediaType(a) === '3d' && !multi ? `<button class="g-ctx-item" data-act="autorig"><span>🦴</span>Auto-Rig &amp; Motion Bridge</button>` : ''}
      ${mediaType(a) === '3d' && !multi ? `<button class="g-ctx-item" data-act="blender"><span>⬡</span>Open in Blender</button>` : ''}
      <div class="g-ctx-sep"></div>
      <div class="g-ctx-lbl">Edit &amp; Convert</div>
      ${mediaType(a) === 'image' && !multi ? `<button class="g-ctx-item" data-act="transform"><span>◫</span>Crop / Resize / Watermark</button>` : ''}
      ${mediaType(a) === 'image' && !multi ? `<button class="g-ctx-item" data-act="tilecheck"><span>⊞</span>Seamless 3×3 Tile Check</button>` : ''}
      ${mediaType(a) === 'video' && !multi ? `<button class="g-ctx-item" data-act="videotools"><span>🎞</span>Video Tools &amp; Upscale</button>` : ''}
      ${mediaType(a) === 'audio' && !multi ? `<button class="g-ctx-item" data-act="audioedit"><span>♪</span>Waveform Trim / Convert</button>` : ''}
      ${['image','video','audio'].includes(mediaType(a)) && !multi ? `<button class="g-ctx-item" data-act="convert"><span>⇄</span>Convert Format…</button>` : ''}
      ${multi ? `<button class="g-ctx-item" data-act="bconvert"><span>⇄</span>Batch Convert (${count}) → ZIP</button>` : ''}
      ${multi ? `<button class="g-ctx-item" data-act="packue"><span>⬡</span>Export Unreal Engine Pack</button>` : ''}
      ${multi ? `<button class="g-ctx-item" data-act="packweb"><span>🌐</span>Export Web Pack</button>` : ''}
      <div class="g-ctx-sep"></div>
      <div class="g-ctx-lbl">Organize &amp; Export</div>
      ${mediaType(a) === 'image' && !multi ? `<button class="g-ctx-item" data-act="moodboard"><span>▦</span>Pin to Moodboard</button>` : ''}
      ${!multi ? `<button class="g-ctx-item" data-act="macros"><span>⚡</span>Run Action Macro…</button>` : ''}
      ${!multi ? `<button class="g-ctx-item" data-act="tags"><span>🏷</span>Manage Tags</button>` : ''}
      ${!multi ? `<button class="g-ctx-item" data-act="chain"><span>⎇</span>Version Chain</button>` : ''}
      ${!multi ? `<button class="g-ctx-item" data-act="vault"><span>★</span>Save to Prompt Vault</button>` : ''}
      <button class="g-ctx-item" data-act="zip"><span>⇩</span>Export ${multi ? `${count} selected` : 'file'} as ZIP</button>
      <button class="g-ctx-item" data-act="selall"><span>▦</span>Select all visible</button>
      ${selected.size ? `<button class="g-ctx-item" data-act="clear"><span>×</span>Clear selection (${selected.size})</button>` : ''}
      <button class="g-ctx-item" data-act="copypath"><span>📋</span>Copy file path</button>
      ${window.pywebview?.api?.reveal_asset && !multi ? `<button class="g-ctx-item" data-act="reveal"><span>📂</span>Show in File Explorer</button>` : ''}
    `;
    document.body.appendChild(menu);
    const mw = menu.offsetWidth || 248, mh = menu.offsetHeight || 320;
    const x = Math.min(ev.clientX, window.innerWidth - mw - 10);
    const y = Math.min(ev.clientY, window.innerHeight - mh - 10);
    menu.style.left = Math.max(8, x) + 'px';
    menu.style.top = Math.max(8, y) + 'px';
    menuEl = menu;

    menu.querySelectorAll('[data-act]').forEach(btn => {
      btn.onclick = () => {
        const act = btn.dataset.act;
        closeMenu();
        if (act === 'copy') copyImageOrPath(a);
        if (act === 'rename') renameAssetPrompt(a);
        if (act === 'share') shareAsset(a);
        if (act === 'select') toggleSelect(id);
        if (act === 'delete') deleteSelected(multi ? [...selected] : [id]);
        if (act === 'open') openAsset(id);
        if (act === 'fav') toggleFav(id);
        if (act === 'ref') useSelectedInChat(multi ? [...selected] : [id]);
        if (act === 'workshop') useInWorkshop(a);
        if (act === 'autotag') autoTagAsset(a);
        if (act === 'extractprompt') creativeUI?.openExtractPrompt(a);
        if (act === 'palette') creativeUI?.openPalette(a);
        if (act === 'moodboard') studioCraft?.openMoodboard(a);
        if (act === 'transform') studioSuite?.openImageTransform(a);
        if (act === 'tilecheck') studioSuite?.openTileChecker(a);
        if (act === 'videotools') studioSuite?.openVideoTools(a);
        if (act === 'audioedit') studioCraft?.openAudioEdit(a);
        if (act === 'convert') studioLab?.openConvert(a);
        if (act === 'bconvert') studioSuite?.openBatchConvert([...selected]);
        if (act === 'packue') studioSuite?.exportPack([...selected], 'unreal');
        if (act === 'packweb') studioSuite?.exportPack([...selected], 'web');
        if (act === 'inpaint') studioNext2?.openInpaint(a);
        if (act === 'autorig') studioNext2?.openAutoRigBridge(a);
        if (act === 'macros') studioNext2?.openMacros(a);
        if (act === 'to3d') studioSuite?.openTo3D(a);
        if (act === 'tags') studioSuite?.openTagEditor(a);
        if (act === 'chain') studioCraft?.openAssetChain(a);
        if (act === 'vault') studioCraft?.saveToVault({ asset: a });
        if (act === 'animate') animateAsset(a.id);
        if (act === 'blender') openPcApp('blender', a.stored_path);
        if (act === 'zip') exportZip(multi ? [...selected] : [id]);
        if (act === 'selall') selectAll();
        if (act === 'clear') clearSelection();
        if (act === 'copypath') copyText(a.stored_path || a.name);
        if (act === 'reveal') window.pywebview.api.reveal_asset(a.id);
      };
    });
  }

  /* "From Gallery" Picker Modal for Chat + menu */
  function openPicker() {
    let kindFilter = 'all';
    let q = '';
    const picked = new Set();
    const d = studioDialog('Pick from Gallery', `
      <div class="gp-toolbar">
        <input id="gpSearch" placeholder="Search assets…" style="flex:1;min-width:160px">
        <div class="gp-tabs">
          ${[['all','All'],['image','Images'],['video','Video'],['audio','Audio']].map(([k,l]) => `<button class="btn sm ${k==='all'?'primary':''}" data-gk="${k}">${l}</button>`).join('')}
        </div>
      </div>
      <div class="gp-grid" id="gpGrid"></div>
      <div class="gp-footer">
        <span class="hint" id="gpCount">Click items to select (or double-click to attach immediately)</span>
        <button class="btn primary sm" id="gpAttach" disabled>Attach to Chat</button>
      </div>
    `);
    const grid = d.querySelector('#gpGrid');
    const attachBtn = d.querySelector('#gpAttach');
    const cnt = d.querySelector('#gpCount');

    function syncBtn() {
      attachBtn.disabled = picked.size === 0;
      attachBtn.textContent = picked.size ? `Attach ${picked.size} to Chat` : 'Attach to Chat';
      cnt.textContent = picked.size ? `${picked.size} selected` : 'Click items to select, double-click for instant attach';
    }
    function draw() {
      const list = assets.filter(a => {
        if (kindFilter !== 'all' && mediaType(a) !== kindFilter) return false;
        if (q && !String(a.name || '').toLowerCase().includes(q)) return false;
        return true;
      });
      grid.innerHTML = list.map(a => `
        <button class="gp-card ${picked.has(a.id) ? 'selected' : ''}" data-gid="${esc(a.id)}">
          <div class="gp-thumb">${thumbHtml(a)}</div>
          <span title="${esc(a.name)}">${esc(a.name)}</span>
        </button>`).join('') || '<div class="hint" style="padding:20px">No matching assets.</div>';
      grid.querySelectorAll('[data-gid]').forEach(el => {
        const id = el.dataset.gid;
        el.onclick = () => {
          if (picked.has(id)) picked.delete(id); else picked.add(id);
          el.classList.toggle('selected', picked.has(id));
          syncBtn();
        };
        el.ondblclick = () => { picked.add(id); doAttach(); };
      });
    }
    async function doAttach() {
      const ids = [...picked];
      d.close();
      await useSelectedInChat(ids);
    }
    d.querySelector('#gpSearch').oninput = e => { q = e.target.value.trim().toLowerCase(); draw(); };
    d.querySelectorAll('[data-gk]').forEach(b => {
      b.onclick = () => {
        kindFilter = b.dataset.gk;
        d.querySelectorAll('[data-gk]').forEach(x => x.classList.toggle('primary', x === b));
        draw();
      };
    });
    attachBtn.onclick = doAttach;
    draw();
  }

  let toolsPop = null;
  function closeToolsPop() { if (toolsPop) { toolsPop.remove(); toolsPop = null; } }
  function toggleToolsPop(btn, ev) {
    ev.stopPropagation();
    if (toolsPop) { closeToolsPop(); return; }
    const pop = document.createElement('div');
    pop.className = 'g-ctx-menu g-tools-pop';
    pop.innerHTML = `
      <div class="g-ctx-lbl">Workspace &amp; Layout</div>
      <button class="g-ctx-item" data-t="collections"><span>◈</span>Smart Collections</button>
      <button class="g-ctx-item" data-t="moodboard"><span>▦</span>Moodboard Pinboard</button>
      <button class="g-ctx-item" data-t="vault"><span>★</span>Prompt Vault / Recipes</button>
      <div class="g-ctx-sep"></div>
      <div class="g-ctx-lbl">Export &amp; Create</div>
      <button class="g-ctx-item" data-t="grid"><span>⊞</span>Contact Sheet PNG Grid</button>
      <button class="g-ctx-item" data-t="sprite"><span>▤</span>Sprite Sheet Exporter</button>
      <button class="g-ctx-item" data-t="sketch"><span>✎</span>Quick Sketch Canvas</button>
      <div class="g-ctx-sep"></div>
      <div class="g-ctx-lbl">System</div>
      <button class="g-ctx-item" data-t="setup"><span>🧭</span>PC Setup &amp; Recommended Models</button>
      <button class="g-ctx-item" data-t="bench"><span>⚡</span>Model Benchmark Card</button>
      <button class="g-ctx-item" data-t="sync3d"><span>⬡</span>Sync 3D Outputs (output/3d)</button>
      <button class="g-ctx-item" data-t="storage"><span>◔</span>Storage Stats &amp; Cleanup</button>
      <button class="g-ctx-item" data-t="digest"><span>🩺</span>Health &amp; Duplicate Digest</button>
      <button class="g-ctx-item" data-t="dialogue"><span>♪</span>Dialogue Stem Stitcher</button>
      <button class="g-ctx-item" data-t="macros"><span>⚡</span>Workflow Action Macros</button>
      <button class="g-ctx-item" data-t="theme"><span>🎨</span>Accent Color &amp; Density</button>
      <button class="g-ctx-item" data-t="chime"><span>🔔</span>Toggle Completion Chime</button>`;
    document.body.appendChild(pop);
    const r = btn.getBoundingClientRect();
    pop.style.left = Math.max(8, Math.min(r.left, window.innerWidth - 245)) + 'px';
    pop.style.top = (r.bottom + 6) + 'px';
    toolsPop = pop;
    pop.querySelectorAll('[data-t]').forEach(el => {
      el.onclick = () => {
        const t = el.dataset.t; closeToolsPop();
        if (t === 'collections') studioSuite?.openCollections();
        if (t === 'moodboard') studioCraft?.openMoodboard();
        if (t === 'vault') studioCraft?.openVault();
        if (t === 'grid') studioLab?.openContactSheet();
        if (t === 'sprite') studioSuite?.openSpriteSheet();
        if (t === 'sketch') studioLab?.openSketchCanvas();
        if (t === 'setup') studioSuite?.openSetupWizard();
        if (t === 'bench') studioSuite?.openBenchmark();
        if (t === 'sync3d') studioSuite?.sync3dOutputs();
        if (t === 'storage') studioLab?.openStorageStats();
        if (t === 'digest') studioNext2?.openHealthDigest();
        if (t === 'dialogue') studioNext2?.openDialogueStitcher();
        if (t === 'macros') studioNext2?.openMacros();
        if (t === 'theme') studioNext2?.openAppearance();
        if (t === 'chime') studioSuite?.toggleChime();
      };
    });
  }

  document.addEventListener('click', ev => { if (menuEl && !menuEl.contains(ev.target)) closeMenu(); if (toolsPop && !toolsPop.contains(ev.target)) closeToolsPop(); });
  document.addEventListener('keydown', ev => { if (ev.key === 'Escape') { closeMenu(); closeToolsPop(); } });
  window.addEventListener('scroll', () => { closeMenu(); closeToolsPop(); }, true);

  window.galleryCtx = {
    mediaType, thumbHtml, isSelected, toggleSelect, selectAll, clearSelection,
    isFav, toggleFav, setFilter, setSort, setDensity, setQuery, filterList, filterBarHtml,
    handleCardClick, batchBarHtml, openMenu, toggleToolsPop, deleteSelected, exportZip, compareSelected, autoTagAsset,
    useSelectedInChat, openPicker,
  };
})();
