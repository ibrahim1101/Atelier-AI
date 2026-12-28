/* Atelier AI — Collapsible Sidebar Rail, Active Job Ticker,
 * Keyboard Shortcuts Sheet (?), DB Backups Modal & Asset Audit Modal. */
window.studioPro = (() => {
  const RAIL_KEY = 'studio.sidebar.rail';

  /* ---------- Collapsible Sidebar / Mini Icon Rail ---------- */
  function applyRail(collapsed) {
    document.body.classList.toggle('sidebar-rail', !!collapsed);
    const btn = document.getElementById('railToggleBtn');
    if (btn) btn.textContent = collapsed ? '»' : '«';
    try { localStorage.setItem(RAIL_KEY, collapsed ? '1' : '0'); } catch {}
  }
  function toggleRail() { applyRail(!document.body.classList.contains('sidebar-rail')); }

  /* ---------- Persistent Bottom Active Job Ticker ---------- */
  let tickerEl = null;
  function ensureTicker() {
    if (!tickerEl) {
      tickerEl = document.createElement('button');
      tickerEl.className = 'job-ticker';
      tickerEl.id = 'jobTicker';
      tickerEl.onclick = () => { if (tickerEl.dataset.jid) activity?.details(tickerEl.dataset.jid); };
      document.body.appendChild(tickerEl);
    }
    return tickerEl;
  }
  function updateTicker() {
    if (typeof jobs === 'undefined') return;
    const active = jobs.find(j => j.status === 'running') || jobs.find(j => j.status === 'queued');
    const el = ensureTicker();
    if (!active) { el.classList.remove('show'); return; }
    const runningCount = jobs.filter(j => j.status === 'running' || j.status === 'queued').length;
    el.dataset.jid = active.id;
    el.innerHTML = `<svg class="jt-ring" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" class="bg"/><circle cx="12" cy="12" r="9" class="fg"/></svg><b>${esc(active.engine)}</b> · ${esc(active.status)}${runningCount > 1 ? ` (+${runningCount - 1} queued)` : ''} <span class="jt-act">View log →</span>`;
    el.classList.add('show');
  }
  setInterval(updateTicker, 2200);

  /* ---------- Keyboard Shortcuts Sheet (?) ---------- */
  function openShortcuts() {
    studioDialog('Keyboard Shortcuts', `
      <div class="sc-list">
        ${[
          ['Ctrl + K', 'Open Command Palette'],
          ['Ctrl + B', 'Collapse / expand sidebar icon rail'],
          ['F11', 'Toggle Ambient Focus Mode (Zen)'],
          ['Ctrl + N', 'Start a new Chat'],
          ['Space', 'Quick preview hovered item in Gallery'],
          ['← / →', 'Previous / next asset in Gallery preview'],
          ['Ctrl + Enter', 'Generate website in Web Builder'],
          ['Esc', 'Close any popup, menu, or lightbox'],
          ['?', 'Show this shortcuts cheat sheet'],
        ].map(([k, d]) => `<div class="sc-row"><kbd>${k}</kbd><span>${d}</span></div>`).join('')}
      </div>`);
  }

  document.addEventListener('keydown', e => {
    const tag = (document.activeElement?.tagName || '').toLowerCase();
    const typing = tag === 'input' || tag === 'textarea' || tag === 'select' || document.activeElement?.isContentEditable;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'b') {
      e.preventDefault(); toggleRail(); return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'n' && !typing) {
      e.preventDefault(); newChat(); return;
    }
    if (e.key === '?' && !typing && !e.ctrlKey && !e.metaKey) {
      e.preventDefault(); openShortcuts(); return;
    }
    if (e.key === ' ' && !typing && page === 'gallery' && !selectedAssetId) {
      const hovered = document.querySelector('.card-asset:hover[data-aid]');
      if (hovered) { e.preventDefault(); openAsset(hovered.dataset.aid); }
    }
  });

  /* ---------- Rolling SQLite Backups Modal ---------- */
  async function openBackups() {
    const d = studioDialog('Database Backups', '<div id="bkBody" class="hint" style="padding:12px">Loading backups…</div>');
    async function paint() {
      try {
        const res = await api('backups');
        const list = res.backups || [];
        const box = d.querySelector('#bkBody');
        if (!box) return;
        box.innerHTML = `
          <div class="flex between" style="margin-bottom:10px;align-items:center;gap:8px">
            <span class="hint">Daily rolling backups keep the last 7 snapshots safely.</span>
            <button class="btn primary sm" id="bkNowBtn">＋ Backup Now</button>
          </div>
          <div style="display:grid;gap:6px">${list.map(b => `
            <div class="card" style="padding:9px 12px;display:flex;justify-content:space-between;align-items:center;gap:8px">
              <div><b>${esc(b.name)}</b><div class="hint">${b.size_mb} MB</div></div>
              <button class="btn sm" data-rst="${esc(b.name)}">Restore</button>
            </div>`).join('') || '<div class="hint">No backups yet. Click Backup Now!</div>'}
          </div>`;
        box.querySelector('#bkNowBtn').onclick = async () => {
          try { await api('backups', 'POST'); toast('Backup created!'); paint(); } catch (err) { toast(err.message); }
        };
        box.querySelectorAll('[data-rst]').forEach(btn => {
          btn.onclick = async () => {
            if (!confirm(`Restore "${btn.dataset.rst}"? A pre-restore snapshot will be saved first.`)) return;
            try { const r = await api('backups/restore', 'POST', { name: btn.dataset.rst }); toast(r.note || 'Restored!'); } catch (err) { toast(err.message); }
          };
        });
      } catch (e) { toast(e.message); }
    }
    paint();
  }

  /* ---------- Asset Audit & Duplicate Scanner ---------- */
  async function openAudit() {
    const d = studioDialog('Asset Storage Audit', '<div id="auBody" class="hint" style="padding:12px">Scanning assets &amp; SHA-256 duplicates…</div>');
    async function paint() {
      try {
        const res = await api('maintenance/audit');
        const box = d.querySelector('#auBody');
        if (!box) return;
        box.innerHTML = `
          <div class="flex between" style="margin-bottom:10px;align-items:center;gap:8px;flex-wrap:wrap">
            <div><b>${res.total}</b> assets · <span style="color:${res.missing_count ? 'var(--warn)' : 'var(--good)'}">${res.missing_count} missing links</span> · <b>${res.duplicate_groups}</b> duplicate groups (${res.reclaim_mb} MB)</div>
            ${res.missing_count ? `<button class="btn primary sm" id="auCleanBtn">Clean ${res.missing_count} Missing</button>` : ''}
          </div>
          ${res.missing_count ? `<h4 style="margin:8px 0 4px">Missing File Entries</h4><div style="max-height:140px;overflow:auto;font-size:12px;color:var(--muted)">${res.missing.map(m => `<div>• ${esc(m.name)}</div>`).join('')}</div>` : ''}
          ${res.duplicate_groups ? `<h4 style="margin:10px 0 4px">Duplicate SHA-256 Groups</h4><div style="display:grid;gap:6px;max-height:220px;overflow:auto">${res.duplicates.map(g => `<div class="card" style="padding:7px 10px"><b>${g.count}× copies</b> <span class="hint">(${(g.bytes_each/1048576).toFixed(2)} MB each)</span><div class="hint">${g.items.map(x => esc(x.name)).join(' · ')}</div></div>`).join('')}</div>` : '<div class="hint" style="margin-top:8px">No duplicate files found — storage is clean!</div>'}`;
        const cb = box.querySelector('#auCleanBtn');
        if (cb) cb.onclick = async () => {
          if (!confirm(`Remove ${res.missing_count} broken Gallery links? (Real files on disk are never touched.)`)) return;
          const r = await api('maintenance/clean-missing', 'POST');
          toast(`Removed ${r.removed_count} broken link(s)`);
          await refreshAll(); paint();
        };
      } catch (e) { toast(e.message); }
    }
    paint();
  }

  // Restore saved sidebar rail state on boot
  setTimeout(() => {
    try { if (localStorage.getItem(RAIL_KEY) === '1') applyRail(true); } catch {}
  }, 50);

  return { toggleRail, applyRail, openShortcuts, openBackups, openAudit, updateTicker };
})();
