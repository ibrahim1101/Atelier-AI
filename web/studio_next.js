/* Atelier AI — Prompt History (↑/↓), Home Dashboard Widgets,
 * Live Cancellable Chat SSE Stream, and Purge Stale Handoffs. */
window.studioNext = (() => {
  const HIST_KEY = 'studio.prompt_history.v1';
  let hist = [];
  try { hist = JSON.parse(localStorage.getItem(HIST_KEY) || '[]'); } catch {}
  let histIdx = -1;
  let activeStreamCtrl = null;

  function recordPrompt(text) {
    const t = String(text || '').trim();
    if (!t || hist[0] === t) return;
    hist.unshift(t);
    hist = hist.slice(0, 25);
    histIdx = -1;
    try { localStorage.setItem(HIST_KEY, JSON.stringify(hist)); } catch {}
  }

  /* ---------- Prompt History ↑/↓ inside Chat Composer ---------- */
  document.addEventListener('keydown', e => {
    const el = e.target;
    if (!el || el.id !== 'composerInput') return;
    if (e.key === 'Enter' && !e.shiftKey && el.value.trim()) {
      recordPrompt(el.value);
    } else if (e.key === 'ArrowUp' && el.selectionStart === 0 && (!el.value || histIdx >= 0)) {
      if (!hist.length) return;
      e.preventDefault();
      histIdx = Math.min(hist.length - 1, histIdx + 1);
      el.value = hist[histIdx];
      el.setSelectionRange(el.value.length, el.value.length);
    } else if (e.key === 'ArrowDown' && histIdx >= 0 && el.selectionEnd === el.value.length) {
      e.preventDefault();
      histIdx--;
      el.value = histIdx >= 0 ? hist[histIdx] : '';
    }
  });

  /* ---------- Live Cancellable Chat Stream (SSE) ---------- */
  function stopStream() {
    if (activeStreamCtrl) {
      activeStreamCtrl.abort();
      activeStreamCtrl = null;
      toast('Stream stopped');
    }
  }
  async function streamChat(promptText) {
    if (activeStreamCtrl) stopStream();
    const inp = $('#composerInput');
    const txt = (promptText || inp?.value || '').trim();
    if (!txt) return toast('Type a message first.');
    recordPrompt(txt);
    if (!activeChatId) await newChat();
    if (inp) inp.value = '';
    const d = studioDialog('Live Streaming Reply', `
      <div class="flex between" style="margin-bottom:8px;align-items:center;gap:8px">
        <span class="hint" id="csModel">Connecting to Ollama…</span>
        <button class="btn sm danger" id="csStop">■ Stop</button>
      </div>
      <pre id="csOut" style="white-space:pre-wrap;max-height:58vh;overflow:auto;background:#0a0c11;border:1px solid var(--border);border-radius:10px;padding:12px;font-size:13px;line-height:1.5;margin:0"></pre>`);
    activeStreamCtrl = new AbortController();
    d.querySelector('#csStop').onclick = () => stopStream();
    d.onclose = () => { if (activeStreamCtrl) { activeStreamCtrl.abort(); activeStreamCtrl = null; } d.remove(); openChat(activeChatId); };
    const outEl = d.querySelector('#csOut');
    const mEl = d.querySelector('#csModel');
    let buf = '';
    try {
      const resp = await fetch(`/api/chats/${encodeURIComponent(activeChatId)}/stream`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: txt }), signal: activeStreamCtrl.signal,
      });
      if (!resp.ok || !resp.body) throw new Error(`Stream error (${resp.status})`);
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
          if (evt.type === 'status') mEl.textContent = `Streaming with ${evt.model}…`;
          else if (evt.type === 'delta') { buf += evt.text; outEl.textContent = buf; outEl.scrollTop = outEl.scrollHeight; }
          else if (evt.type === 'done') mEl.textContent = `Done (${evt.model})`;
          else if (evt.type === 'error') throw new Error(evt.message);
        }
      }
    } catch (e) {
      if (e.name === 'AbortError') mEl.textContent = 'Stopped by user.';
      else { mEl.textContent = e.message; outEl.textContent = buf || e.message; }
    } finally {
      activeStreamCtrl = null;
    }
  }

  /* ---------- Home Dashboard Widgets (Recent Creations + Quick Web Card) ---------- */
  function homeWidgetsHtml() {
    if (typeof assets === 'undefined' || !assets.length) return '';
    const recentImgs = assets.filter(a => /\.(png|jpe?g|webp|gif)$/i.test(a.stored_path || '')).slice(0, 6);
    if (!recentImgs.length) return '';
    return `<div class="home-widgets">
      <div class="hw-head">
        <span>Recent Creations</span>
        <button class="tiny-link" onclick="go('gallery')">View all (${assets.length}) →</button>
      </div>
      <div class="hw-strip">${recentImgs.map(a => `
        <button class="hw-thumb" onclick="openAsset('${esc(a.id)}')" title="${esc(a.name)}">
          <img loading="lazy" src="/api/assets/${encodeURIComponent(a.id)}/file" alt="${esc(a.name)}">
        </button>`).join('')}
      </div>
    </div>`;
  }

  async function purgeHandoffs() {
    try {
      const r = await api('maintenance/purge-handoffs', 'POST', { max_age_days: 14 });
      toast(`Purged ${r.removed_count} stale handoff folder(s) (>14 days old).`);
    } catch (e) { toast(e.message); }
  }

  async function enhancePrompt() {
    const inp = $('#composerInput');
    const raw = inp?.value.trim() || '';
    if (!raw) return toast('Type a short prompt first.');
    toast('Enhancing prompt locally…');
    try {
      const r = await api('prompt/enhance', 'POST', { prompt: raw, kind: composerMode === 'video' ? 'video' : 'image' });
      if (r.prompt && inp) { inp.value = r.prompt; inp.focus(); toast(`Enhanced with ${r.model}`); }
    } catch (e) { toast(e.message || 'Enhance failed'); }
  }

  async function batchAutoTag() {
    toast('Auto-tagging up to 5 untagged images with local vision…');
    try {
      const r = await api('maintenance/auto-tag-batch', 'POST', { limit: 5 });
      await refreshAll();
      toast(`Tagged ${r.tagged} image(s)${r.errors?.length ? ` (${r.errors.length} skipped)` : ''}`);
    } catch (e) { toast(e.message); }
  }

  let recog = null;
  function toggleVoice(targetId = 'composerInput') {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) return toast('Voice input is not supported in this WebView.');
    if (recog) { try { recog.stop(); } catch {} recog = null; return toast('Mic stopped'); }
    recog = new SR();
    recog.lang = 'en-US'; recog.interimResults = false;
    recog.onresult = e => {
      const txt = e.results?.[0]?.[0]?.transcript || '';
      const el = document.getElementById(targetId);
      if (el && txt) { el.value = (el.value ? el.value + ' ' : '') + txt; el.focus(); toast('Voice captured'); }
    };
    recog.onerror = e => { toast('Mic error: ' + (e.error || 'unavailable')); recog = null; };
    recog.onend = () => { recog = null; };
    try { recog.start(); toast('Listening… speak now'); } catch (e) { toast(e.message); recog = null; }
  }

  async function openVramMode() {
    let cur = 'balanced';
    try { cur = (await api('system/vram-mode')).mode || 'balanced'; } catch {}
    const d = studioDialog('VRAM Guardrail Profile', `
      <p class="hint" style="margin:0 0 10px">Tunes safe GPU headroom &amp; adaptive sizing for your 16 GB VRAM card.</p>
      <div class="wf-grid">
        ${[
          ['eco', 'Eco · 10 GB', 'Leaves max VRAM free for games/apps & uses adaptive sizing.'],
          ['balanced', 'Balanced · 13.5 GB', 'Recommended default — safe speed & quality balance.'],
          ['turbo', 'Turbo · 15.2 GB', 'Maximum quality & resolution (close heavy GPU apps first).'],
        ].map(([k, title, desc]) => `<button class="wf-card ${cur === k ? 'active' : ''}" data-vm="${k}" style="${cur===k?'border-color:var(--accent);background:var(--accent-soft)':''}"><span class="wf-ico">${cur===k?'●':'○'}</span><div><b>${title}</b><small>${desc}</small></div></button>`).join('')}
      </div>`);
    d.querySelectorAll('[data-vm]').forEach(btn => {
      btn.onclick = async () => {
        try {
          const r = await api('system/vram-mode', 'POST', { mode: btn.dataset.vm });
          d.close();
          toast(`VRAM mode set to ${r.mode.toUpperCase()} (${r.vram_budget_gb} GB cap)`);
        } catch (e) { toast(e.message); }
      };
    });
  }

  return { recordPrompt, streamChat, stopStream, homeWidgetsHtml, purgeHandoffs, enhancePrompt, batchAutoTag, toggleVoice, openVramMode };
})();
