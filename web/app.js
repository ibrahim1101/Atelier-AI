const $ = s => document.querySelector(s);
const mainEl = $('#main');

let page = 'home';
let workshopDraft = null;
let toolTab = 'models';
let wsTab = 'projects', projectsList = [], memoriesList = [], pluginsList = [], capsMap = null, memQuery = '';
let chats = [], activeChatId = null, chatMessages = [], pipelines = [], productions = [], activeProdId = null, adapterAudit = null, resourceSnap = null, chatSearchQuery = '', chatSearchTimer = null;
let assets = [], jobs = [], profiles = [], presets = [], uePacks = [], cfg = {}, diag = {}, gpuState = {}, localScan = null, managerData = null;
let queueDrawerOpen = false, _prevJobStatuses = {}, _offlineCount = 0;
let selectedAssetId = null, assetReturnPage = 'gallery', assetReturnChatId = null, activeJobLog = null;
let pendingFiles = [], sending = false, attachPose = null, composerMenuOpen = false;
let composerMode = 'auto', composerQuality = 'balanced', composerProfile = '', composerCkpt = '', composerLoras = true, composerUpscale = false, composerSeed = '', composerBatch = 1;
let composerAspect = 'auto', composerNeg = '', composerHires = false, composerFaceFix = false, composerExtraLora = '', composerExtraLoraStr = 0.75;
let jobProgressMap = {};
let selectedMotion = null, frameIndex = 0, motionPlay = false, motionTimer = null, motionAxis = 'XZ';
let modelInfo = null, selectedModelFiles = new Set(), managerPlan = null, trainState = null;
let comfyWfText = '';
let pollTimer = null;

// Sync PIN from native Android bridge if running inside the APK WebView
let _nativePin = '';
try { if (window.StudioNative && typeof window.StudioNative.getPin === 'function') _nativePin = window.StudioNative.getPin() || ''; } catch (_) {}
let studioPin = _nativePin || '';
try { localStorage.removeItem('studio_pin'); } catch {}
if ('serviceWorker' in navigator && location.pathname.startsWith('/mobile')) {
  navigator.serviceWorker.register('/mobile/sw.js').catch(() => {});
}

const studioAuthHeaders = (extra = {}) => studioPin ? { ...extra, 'X-Studio-Pin': studioPin } : { ...extra };

function submitStudioPin() {
  studioPin = ($('#pinInput')?.value || '').trim();
  try { if (window.StudioNative && typeof window.StudioNative.savePin === 'function') window.StudioNative.savePin(studioPin); } catch (_) {}
  $('#pinOverlay')?.classList.remove('open');
  refreshAll();
}

function toggleDrawer(open) {
  const sb = $('#sidebar'), bd = $('#drawerBackdrop');
  if (!sb || !bd) return;
  const shouldOpen = open === undefined ? !sb.classList.contains('open') : !!open;
  sb.classList.toggle('open', shouldOpen);
  bd.classList.toggle('open', shouldOpen);
}

function openImgLightbox(src) {
  const lb = $('#imgLightbox'), img = $('#imgLightboxEl');
  if (!lb || !img) return;
  img.src = src;
  lb.classList.add('open');
}

const api = async (path, method = 'GET', body) => {
  const headers = studioAuthHeaders();
  const originChat=activeChatId;
  if(originChat&&method==='POST')headers['X-Studio-Chat']=originChat;
  const opts = { method, headers, credentials: 'same-origin' };
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const res = await fetch('/api/' + path, opts);
  if (res.status === 401) {
    $('#pinOverlay')?.classList.add('open');
    throw Error('Studio PIN required');
  }
  const raw = await res.text();
  let data;
  try { data = raw ? JSON.parse(raw) : null; }
  catch { throw Error(path + ' (' + res.status + ') — ' + (res.status >= 500 ? 'Server error. See studio_server.log.' : 'Unexpected response')); }
  if (!res.ok) throw Error(data?.detail || res.statusText);
  if(method==='POST'&&data?.engine&&data?.id&&data?.status&&!/\/(pause|resume|cancel)$/.test(path)) {
    activity.track([data]);
    if(originChat&&page==='chat'&&activeChatId===originChat) {
      const fresh=await api('chats/'+originChat+'/messages').catch(()=>null);
      if(fresh&&page==='chat'&&activeChatId===originChat) {
        chatMessages=fresh;
        if(!jobs.some(j=>j.id===data.id))jobs.unshift(data);
        render();
        const sc=$('#chatScroll');
        if(sc)sc.scrollTop=sc.scrollHeight;
      }
    }
  }
  if(method==='POST'&&data?.job?.id)activity.track(data.jobs?.length?data.jobs:[data.job]);
  if(method==='POST'&&path.endsWith('/send')&&data?.assistant_message&&!data.job&&!data.pipeline&&!data.production)
    toast(data.assistant_message.meta?.status?.startsWith('needs')?'Prompt needs attention':'Chat response ready');
  return data;
};
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtText = s => {
  const blocks = [];
  const withPlaceholders = String(s ?? '').replace(/```(html|htm|svg)?\s*\n([\s\S]*?)```/gi, (_, lang, code) => {
    const idx = blocks.length;
    blocks.push({ lang: (lang || '').toLowerCase(), code: code.replace(/\n$/, '') });
    return `\u0000CODEBLOCK_${idx}\u0000`;
  });
  let out = esc(withPlaceholders)
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*([^*\n]+)\*/g, '<em>$1</em>')
    .replace(/`([^`]+)`/g, '<code>$1</code>');
  blocks.forEach((b, i) => {
    const canPreview = b.lang === 'html' || b.lang === 'htm' || b.lang === 'svg' || /<!doctype\s+html|<html[\s>]/i.test(b.code);
    const enc = btoa(unescape(encodeURIComponent(b.code)));
    const bar = `<div class="chat-code-bar"><span>${esc((b.lang || 'code').toUpperCase())}</span><div>${canPreview ? `<button class="btn sm primary" onclick="webBuilder.openArtifact(decodeURIComponent(escape(atob('${enc}'))),'Chat HTML Preview')">▷ Live Preview</button> ` : ''}<button class="btn sm" onclick="copyText(decodeURIComponent(escape(atob('${enc}'))))">Copy</button></div></div>`;
    out = out.replace(`\u0000CODEBLOCK_${i}\u0000`, `<div class="chat-code-card">${bar}<pre><code>${esc(b.code)}</code></pre></div>`);
  });
  return out;
};
const gb = n => n == null ? '?' : n < 1024 ** 2 ? (n / 1024).toFixed(1) + ' KiB' : n < 1024 ** 3 ? (n / 1024 ** 2).toFixed(1) + ' MiB' : (n / 1024 ** 3).toFixed(2) + ' GiB';
const chip = (s, cls = '') => `<span class="chip ${cls}">${esc(s)}</span>`;
const statusCls = s => s === 'completed' ? 'good' : (s === 'failed' || s === 'interrupted') ? 'bad' : 'accent';
const toast = (s,native,jid) => {
  activity.alert(s,native,jid);
  const el = $('#toast');
  el.textContent = s;
  el.style.display = 'block';
  clearTimeout(el._t);
  el._t = setTimeout(() => el.style.display = 'none', 4200);
};

// ---------- Live GPU / Status ----------
function updateGpuPill(st) {
  gpuState = st || {};
  const dot = $('#gpuDot'), txt = $('#gpuText');
  if (!dot || !txt) return;
  const g = st?.gpu?.[0];
  if (!g) { dot.className = 'dot bad'; txt.textContent = 'GPU offline'; return; }
  const free = Number(g.free_mb ?? (Number(g.total_mb) - Number(g.used_mb)));
  dot.className = free < 2500 ? 'dot bad' : free < 4500 ? 'dot warn' : 'dot';
  const tags = [];
  if (st.ollama_running?.length) tags.push('OL');
  if (st.comfyui?.online) tags.push('CF');
  txt.textContent = `${g.name.replace('NVIDIA GeForce ', '')} · ${(free / 1024).toFixed(1)}G free` + (tags.length ? ' · ' + tags.join('/') : '');
}

async function freeAllVram() {
  try {
    const r = await api('gpu/free', 'POST', {});
    updateGpuPill({ gpu: r.gpu, ollama_running: [], comfyui: { online: false } });
    const parts = [];
    parts.push(r.ollama?.unloaded?.length ? `Ollama unloaded ${r.ollama.unloaded.join(', ')}` : 'Ollama idle');
    parts.push(r.comfyui?.ok ? 'ComfyUI freed' : 'ComfyUI offline');
    toast(parts.join(' · '));
  } catch (e) { toast(e.message); }
}

async function refreshAll() {
  try {
    // Authenticate with ONE lightweight call first so a wrong/missing PIN never fires 8 parallel 401s.
    chats = await api('chats' + (chatSearchQuery ? '?q=' + encodeURIComponent(chatSearchQuery) : ''));
    [assets, jobs, profiles, presets, cfg, diag, gpuState, localScan] = await Promise.all([
      api('assets'), api('jobs'), api('profiles'), api('presets').catch(() => []), api('settings'), api('diagnostics'), api('gpu/status'), api('local-models'),
    ]);
    _offlineCount = 0;
    $('#offlineBanner')?.classList.remove('open');
    activity.track(jobs);
    updateGpuPill(gpuState);
    updateQueueFab();
    // Privacy-first: NEVER auto-open the last conversation on fresh startup.
    if (activeChatId && chats.some(c => c.id === activeChatId)) {
      [chatMessages, pipelines, productions] = await Promise.all([
        api(`chats/${activeChatId}/messages`),
        api(`pipelines?chat_id=${encodeURIComponent(activeChatId)}`).catch(() => []),
        api('productions').catch(() => productions),
      ]);
    } else if (activeChatId) {
      activeChatId = null;
      chatMessages = [];
      pipelines = [];
    }
    if(activeChatId)await activity.hydrate(chatMessages);
    renderSidebarChats();
    render();
  } catch (e) {
    if (e.message !== 'Studio PIN required') toast('Connection error: ' + e.message);
  }
}

// ---------- Navigation & Android Back Stack ----------
let _suppressHistory = false;
function _pushNavState() {
  if (_suppressHistory || !window.history?.pushState) return;
  try {
    history.pushState({ page, activeChatId, selectedAssetId, assetReturnPage, assetReturnChatId, toolTab }, '');
  } catch (_) {}
}

window.addEventListener('popstate', async e => {
  const lm = $('#logModal');
  if (lm?.classList.contains('open')) { lm.classList.remove('open'); _pushNavState(); return; }
  const lb = $('#imgLightbox');
  if (lb?.classList.contains('open')) { lb.classList.remove('open'); _pushNavState(); return; }
  if (composerMenuOpen) { composerMenuOpen = false; $('#composerPopover')?.classList.remove('open'); _pushNavState(); return; }
  if ($('#sidebar')?.classList.contains('open')) { toggleDrawer(false); _pushNavState(); return; }

  const st = e.state;
  _suppressHistory = true;
  if (!st) {
    if (selectedAssetId) {
      selectedAssetId = null;
      page = assetReturnPage || 'home';
      activeChatId = assetReturnChatId || activeChatId;
    } else if (page !== 'home') {
      page = 'home';
    }
  } else {
    page = st.page || 'home';
    activeChatId = st.activeChatId || null;
    selectedAssetId = st.selectedAssetId || null;
    assetReturnPage = st.assetReturnPage || 'gallery';
    assetReturnChatId = st.assetReturnChatId || null;
    if (st.toolTab) toolTab = st.toolTab;
  }
  if (page === 'chat' && activeChatId) {
    try { chatMessages = await api(`chats/${activeChatId}/messages`); } catch (_) {}
  }
  renderSidebarChats();
  render();
  _suppressHistory = false;
});

function stopMotion() {
  motionPlay = false;
  clearInterval(motionTimer);
  motionTimer = null;
}

function goHome() {
  stopMotion();
  activeChatId = null;
  chatMessages = [];
  selectedAssetId = null;
  go('home');
}

function go(p, tab = null) {
  if (page === 'chat' && p === 'workshop') {
    workshopDraft = {chat:activeChatId, text:$('#composerInput')?.value || ''};
  }
  stopMotion();
  page = p;
  composerMenuOpen = false;
  if (tab) toolTab = tab;
  if (p !== 'gallery') selectedAssetId = null;
  document.querySelectorAll('#nav button').forEach(b => b.classList.toggle('active', b.dataset.page === page));
  toggleDrawer(false);
  _pushNavState();
  render();
}
document.querySelectorAll('#nav button').forEach(b => b.onclick = () => go(b.dataset.page));

function backFromAsset() {
  const target = assetReturnPage || 'gallery';
  const retChat = assetReturnChatId;
  selectedAssetId = null;
  if (target === 'chat' && retChat) {
    activeChatId = retChat;
    page = 'chat';
    renderSidebarChats();
    render();
    _pushNavState();
    return;
  }
  page = target;
  render();
  _pushNavState();
}

function toggleComposerMenu(force) {
  composerMenuOpen = force === undefined ? !composerMenuOpen : !!force;
  $('#composerPopover')?.classList.toggle('open', composerMenuOpen);
}
document.addEventListener('click', e => {
  if (!composerMenuOpen) return;
  if (e.target.closest('.composer-popover') || e.target.closest('.composer-plus')) return;
  toggleComposerMenu(false);
});

function renderSidebarChats() {
  const el = $('#chatList');
  if (!el) return;
  if (!chats.length) { el.innerHTML = `<div class="hint" style="padding:4px 10px">${chatSearchQuery ? 'No matching chats' : 'No chats yet'}</div>`; return; }
  el.innerHTML = chats.map(c => `
    <div class="chat-item ${c.id === activeChatId && page === 'chat' ? 'active' : ''}" onclick="openChat('${c.id}')">
      <span title="${esc(c.title)}">${c.pinned ? '📌 ' : ''}${esc(c.title)}</span>
      <div class="chat-item-acts">
        <button class="chat-del" title="${c.pinned ? 'Unpin' : 'Pin'}" onclick="event.stopPropagation();togglePinChat('${c.id}',${c.pinned ? 'false' : 'true'})">${c.pinned ? '•' : '📌'}</button>
        <button class="chat-del" title="Rename" onclick="event.stopPropagation();renameChatPrompt('${c.id}',decodeURIComponent('${encodeURIComponent(c.title)}'))">✎</button>
        <button class="chat-del" title="Delete chat" onclick="event.stopPropagation();deleteChat('${c.id}')">×</button>
      </div>
    </div>`).join('');
}

function onChatSearch(q) {
  chatSearchQuery = (q || '').trim();
  clearTimeout(chatSearchTimer);
  chatSearchTimer = setTimeout(async () => {
    try {
      chats = await api('chats' + (chatSearchQuery ? '?q=' + encodeURIComponent(chatSearchQuery) : ''));
      renderSidebarChats();
    } catch (_) {}
  }, 220);
}

async function togglePinChat(cid, pinned) {
  try {
    await api(`chats/${cid}`, 'PATCH', { pinned });
    chats = await api('chats' + (chatSearchQuery ? '?q=' + encodeURIComponent(chatSearchQuery) : ''));
    renderSidebarChats();
  } catch (e) { toast(e.message); }
}

async function renameChatPrompt(cid, curTitle) {
  const next = prompt('Rename chat:', curTitle);
  if (next === null || !next.trim()) return;
  try {
    await api(`chats/${cid}`, 'PATCH', { title: next.trim() });
    chats = await api('chats' + (chatSearchQuery ? '?q=' + encodeURIComponent(chatSearchQuery) : ''));
    renderSidebarChats();
    if (activeChatId === cid && page === 'chat') render();
  } catch (e) { toast(e.message); }
}

function applyPreset(pid) {
  const p = presets.find(x => x.id === pid);
  if (!p) return;
  composerMode = p.mode || 'auto';
  if (p.checkpoint) composerCkpt = p.checkpoint;
  composerLoras = !!p.use_loras;
  composerUpscale = !!p.upscale;
  composerBatch = Number(p.batch || 1);
  toggleComposerMenu(false);
  render();
  const inp = $('#composerInput');
  if (inp) {
    inp.value = inp.value.trim() ? `${inp.value.trim()}, ${p.prompt}` : p.prompt;
    inp.focus();
  }
  toast(`Applied preset: ${p.name}`);
}

async function saveCurrentAsPreset() {
  const inp = $('#composerInput');
  const text = (inp?.value || '').trim();
  if (!text) return toast('Type a prompt first to save it as a preset');
  const name = prompt('Preset name (e.g. Dark Neon Alley):', text.slice(0, 28));
  if (!name || !name.trim()) return;
  try {
    await api('presets', 'POST', {
      name: name.trim(),
      category: composerMode === 'auto' ? 'general' : composerMode,
      prompt: text,
      mode: composerMode,
      checkpoint: composerCkpt,
      use_loras: composerLoras,
      upscale: composerUpscale,
      batch: composerBatch,
    });
    presets = await api('presets');
    toggleComposerMenu(false);
    toast(`Saved preset "${name.trim()}"`);
  } catch (e) { toast(e.message); }
}

function toggleQueueDrawer(force) {
  queueDrawerOpen = force === undefined ? !queueDrawerOpen : !!force;
  $('#queueDrawer')?.classList.toggle('open', queueDrawerOpen);
  $('#queueBackdrop')?.classList.toggle('open', queueDrawerOpen);
  if (queueDrawerOpen) renderQueueDrawer();
}

function updateQueueFab() {
  const fab = $('#queueFab'), txt = $('#queueFabText');
  if (!fab || !txt) return;
  const active = jobs.filter(j => ['queued', 'running', 'cancel_requested'].includes(j.status));
  if (active.length) {
    fab.classList.add('show');
    txt.textContent = `${active.length} active`;
  } else {
    fab.classList.remove('show');
  }
  if (queueDrawerOpen) renderQueueDrawer();
}

function renderQueueDrawer() {
  const body = $('#queueDrawerBody');
  if (!body) return;
  const paused = !!resourceSnap?.queue_paused;
  const qCtrl = `<div class="actions" style="margin-bottom:8px">
    ${paused
      ? `<button class="btn sm primary" onclick="resumeQueue()">▶ Resume Queue</button>`
      : `<button class="btn sm" onclick="pauseQueue()">⏸ Pause Queue</button>`}
  </div>`;
  const list = jobs.slice(0, 18);
  if (!list.length) { body.innerHTML = qCtrl + '<div class="hint">No jobs queued yet.</div>'; return; }
  body.innerHTML = qCtrl + list.map(j => {
    const pr = jobProgressMap[j.id];
    const active = ['queued', 'running', 'cancel_requested'].includes(j.status);
    const bar = (j.status === 'running' && pr && pr.max > 0)
      ? `<div class="hint" style="margin-top:4px">Step ${pr.value}/${pr.max} · ${pr.pct}%</div><div class="prog-wrap"><div class="prog-bar" style="width:${Math.min(100, pr.pct)}%"></div></div>`
      : '';
    return `<div class="queue-item">
      <div class="flex between"><b>${esc(j.engine)}</b>${chip(j.status.toUpperCase(), statusCls(j.status))}</div>
      <small class="hint">${esc(j.error || (j.id || '').slice(0, 8))}</small>
      ${bar}
      <div class="actions" style="margin-top:6px">
        <button class="btn sm" onclick="openJobLog('${j.id}');toggleQueueDrawer(false)">Log</button>
        ${j.status === 'queued' ? `<button class="btn sm" onclick="pauseJob('${j.id}')">⏸</button>` : ''}
        ${j.status === 'paused' ? `<button class="btn sm primary" onclick="resumeJob('${j.id}')">▶</button>` : ''}
        ${active ? `<button class="btn sm danger" onclick="cancelJob('${j.id}')">Cancel</button>` : ''}
        ${['failed', 'cancelled', 'interrupted'].includes(j.status) ? `<button class="btn sm primary" onclick="retryJob('${j.id}')">↻ Retry</button>` : ''}
      </div>
    </div>`;
  }).join('');
}

async function pauseQueue() {
  try { await api('jobs/pause-queue', 'POST'); if (resourceSnap) resourceSnap.queue_paused = true; toast('Queue paused'); renderQueueDrawer(); } catch (e) { toast(e.message); }
}
async function resumeQueue() {
  try { await api('jobs/resume-queue', 'POST'); if (resourceSnap) resourceSnap.queue_paused = false; toast('Queue resumed'); renderQueueDrawer(); } catch (e) { toast(e.message); }
}
async function pauseJob(jid) {
  try { await api(`jobs/${jid}/pause`, 'POST'); jobs = await api('jobs'); renderQueueDrawer(); } catch (e) { toast(e.message); }
}
async function resumeJob(jid) {
  try { await api(`jobs/${jid}/resume`, 'POST'); jobs = await api('jobs'); renderQueueDrawer(); } catch (e) { toast(e.message); }
}

async function newChat() {
  try {
    const c = await api('chats', 'POST', { title: 'New Chat' });
    chats.unshift(c);
    activeChatId = c.id;
    chatMessages = [];
    clearDraftFiles();
    attachPose = null;
    composerProfile = ''; keepDetails='';videoPlan='classic';
    if (composerMode === 'character') composerMode = 'auto';
    go('chat');
    renderSidebarChats();
    setTimeout(() => $('#composerInput')?.focus(), 50);
  } catch (e) { toast(e.message); }
}

async function openChat(cid) {
  if (activeChatId !== cid) { clearDraftFiles(); attachPose = null; composerProfile = ''; keepDetails='';videoPlan='classic'; if (composerMode === 'character') composerMode = 'auto'; }
  activeChatId = cid;
  try {
    const loaded = await Promise.all([
      api(`chats/${cid}/messages`),
      api(`pipelines?chat_id=${encodeURIComponent(cid)}`).catch(() => []),
        api('productions').catch(() => productions),
    ]);
    await activity.hydrate(loaded[0]);
    if(activeChatId!==cid)return;
    [chatMessages,pipelines,productions]=loaded;
    go('chat');
    renderSidebarChats();
  } catch (e) { toast(e.message); }
}

async function deleteChat(cid) {
  try {
    await api(`chats/${cid}`, 'DELETE');
    chats = chats.filter(c => c.id !== cid);
    if (activeChatId === cid) {
      activeChatId = null;
      chatMessages = [];
      page = 'home';
    }
    renderSidebarChats();
    render();
  } catch (e) { toast(e.message); }
}

// ---------- Clean Private Home View ----------
function copySvcUrl(url, label) {
  navigator.clipboard?.writeText(url).then(() => toast(`Copied ${label}: ${url}`)).catch(() => {
    const ta = document.createElement('textarea');
    ta.value = url; document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); toast(`Copied ${label}: ${url}`); } catch { toast(url); }
    ta.remove();
  });
}

function svcPopHtml(name, online, localUrl, lanUrl) {
  if (!online) return `<div class="svc-pop"><div class="svc-pop-title"><span>${esc(name)}</span><span style="color:var(--bad)">Offline</span></div><div style="font-size:11.5px;color:var(--muted)">Click Start to launch and see Local &amp; LAN URLs for your phone or other devices.</div></div>`;
  const sameUrl = !lanUrl || lanUrl === localUrl;
  return `<div class="svc-pop">
    <div class="svc-pop-title"><span>${esc(name)} URLs</span><span style="color:var(--good)">● Running</span></div>
    <div class="svc-url-row" onclick="event.stopPropagation();copySvcUrl('${esc(localUrl)}','${esc(name)} Local')">
      <div><small>Local (This PC)</small><code>${esc(localUrl)}</code></div>
      <span class="svc-copy-tag">Copy</span>
    </div>
    ${sameUrl ? '' : `<div class="svc-url-row" onclick="event.stopPropagation();copySvcUrl('${esc(lanUrl)}','${esc(name)} LAN')">
      <div><small>Phone / LAN</small><code>${esc(lanUrl)}</code></div>
      <span class="svc-copy-tag">Copy</span>
    </div>`}
    <button class="btn sm" style="width:100%;margin-top:6px" onclick="event.stopPropagation();creativeUI?.openQrShare('${esc(lanUrl || localUrl)}')">▦ Show QR Code</button>
  </div>`;
}

function topbarSvcChipsHtml() {
  const comfyOn = gpuState?.comfyui?.online;
  const ollamaOn = gpuState?.ollama_online;
  const cfLocal = gpuState?.comfyui_url || 'http://127.0.0.1:8188';
  const cfLan = gpuState?.comfyui_lan_url || cfLocal;
  const olLocal = gpuState?.ollama_url || 'http://127.0.0.1:11434';
  const olLan = gpuState?.ollama_lan_url || olLocal;
  return `
        <div class="svc-group svc-desktop" tabindex="0">
          <span class="dot ${comfyOn ? '' : 'bad'}"></span> ComfyUI
          ${comfyOn
            ? `<button class="svc-btn" onclick="openComfyWeb()" title="Open ComfyUI in browser">Open ↗</button><button class="svc-btn" onclick="restartComfy()" title="Restart ComfyUI">↻</button><button class="svc-btn stop" onclick="stopComfy()">Stop</button>`
            : `<button class="svc-btn" onclick="startComfy()">Start</button>`}
          ${svcPopHtml('ComfyUI', comfyOn, cfLocal, cfLan)}
        </div>
        <div class="svc-group svc-desktop" tabindex="0">
          <span class="dot ${ollamaOn ? '' : 'bad'}"></span> Ollama
          ${ollamaOn
            ? `<button class="svc-btn" onclick="restartOllama()" title="Restart Ollama">↻</button><button class="svc-btn stop" onclick="stopOllama()">Stop</button>`
            : `<button class="svc-btn" onclick="startOllama()">Start</button>`}
          ${svcPopHtml('Ollama', ollamaOn, olLocal, olLan)}
        </div>
        <button class="svc-compact" onclick="${comfyOn ? 'stopComfy()' : 'startComfy()'}" title="Toggle ComfyUI"><span class="dot ${comfyOn ? '' : 'bad'}"></span>CF</button>
        <button class="svc-compact" onclick="${ollamaOn ? 'stopOllama()' : 'startOllama()'}" title="Toggle Ollama"><span class="dot ${ollamaOn ? '' : 'bad'}"></span>OL</button>`;
}

function homeView() {
  if(cfg.portable_build&&!cfg.setup_complete) return `<div class="page-scroll"><div class="page-inner"><h1>Welcome to Atelier AI</h1>${modelSetup()}</div></div>`;
  const ckpts = (localScan?.models?.checkpoints || []).filter(c=>!c.family||['SDXL','Unknown'].includes(c.family));
  const diffs = (localScan?.models?.diffusion_models || []).filter(d => d.ready);
  const g = gpuState?.gpu?.[0];
  const freeGb = g ? (Number(g.free_mb ?? (Number(g.total_mb) - Number(g.used_mb))) / 1024).toFixed(1) + ' GB free' : 'GPU offline';

  return `<div class="chat-shell">
    <div class="chat-topbar">
      <div class="chat-topbar-left">
        <button class="menu-btn" onclick="toggleDrawer(true)" aria-label="Open menu">☰</button>
        <div class="chat-topbar-title">Home</div>
      </div>
      <div class="topbar-chips">
        ${topbarSvcChipsHtml()}
      </div>
    </div>
    <div class="chat-scroll">
      <div class="home-wrap">
        <div class="hero-mark">A·</div>
        <h1>Atelier AI<span>.</span></h1>
        <p class="home-sub">Private local AI workspace (${esc(freeGb)} · ${ckpts.length + diffs.length} models · ${profiles.length} characters). Your previous chats &amp; gallery stay hidden until you open them.</p>
        <div class="home-kpi-strip" id="homeKpiStrip">
          <button class="kpi-pill" onclick="go('gallery')"><small>Assets</small><b>${assets.length}</b></button>
          <button class="kpi-pill" onclick="studioLab.openStorageStats()"><small>Disk Free</small><b id="kpiDisk">…</b></button>
          <button class="kpi-pill" onclick="studioNext?.openVramMode()"><small>VRAM Mode</small><b id="kpiVram">Balanced</b></button>
          <button class="kpi-pill" onclick="toolTab='updates';go('tools','updates')"><small>Updates</small><b id="kpiUpdates">…</b></button>
          <button class="kpi-pill" onclick="studioCraft.openVault()"><small>Recipes</small><b id="kpiVault">…</b></button>
        </div>
        <div class="home-grid">
          <button class="home-card" onclick="composerMode='image';newChat()"><span class="hc-ico">🎨</span><b>Generate Image</b><small>Auto-selects best local model</small></button>
          <button class="home-card" onclick="go('characters')"><span class="hc-ico">♙</span><b>Character Studio</b><small>Identity locks &amp; LoRAs</small></button>
          <button class="home-card" onclick="composerMode='video';newChat()"><span class="hc-ico">🎬</span><b>Video &amp; Motion</b><small>Clips, continuity &amp; audio</small></button>
          <button class="home-card" onclick="composerMode='music';newChat()"><span class="hc-ico">♪</span><b>Music &amp; Audio</b><small>Songs, lyrics, SFX &amp; voice</small></button>
          <button class="home-card" onclick="go('gallery')"><span class="hc-ico">▦</span><b>Gallery</b><small>${assets.length} saved assets</small></button>
          <button class="home-card" onclick="go('tools','models')"><span class="hc-ico">⚙</span><b>Tools &amp; Models</b><small>Profiles, downloads &amp; exports</small></button>
          <button class="home-card" onclick="go('tools','train')"><span class="hc-ico">🧪</span><b>LoRA Trainer</b><small>Train consistent faces &amp; styles</small></button>
          <button class="home-card" onclick="go('settings')"><span class="hc-ico">☰</span><b>Settings</b><small>Paths, endpoints, theme &amp; PIN</small></button>
        </div>
        <div class="home-cta">
          <button class="btn primary" onclick="newChat()">＋ Start New Chat</button>
          <button class="btn" onclick="studioSuite.openSetupWizard()">🧭 Setup &amp; Best Models</button>
          ${chats.length ? `<button class="btn" onclick="openChat('${chats[0].id}')">Open Latest Chat</button>` : ''}
        </div>
        ${window.studioNext ? studioNext.homeWidgetsHtml() : ''}
      </div>
    </div>
  </div>`;
}

// ---------- Chat View ----------
function modeHelp() {
  return ({
    video: 'Describe one video and its length. Longer clips are joined automatically. Attach a picture for the opening frame.',
    director: 'Plan several scenes first. You choose when to render and add music.',
    edit: 'Paste or drop one picture, choose Paint mask, then describe the change. You can also attach a separate mask and type inpaint.',
    character: 'Use + to choose a saved identity. Add a separate pose reference if needed.',
  })[composerMode] || '';
}

function chooseMode(mode) {
  composerMode = mode;
  if (['video', 'edit', 'director'].includes(mode)) {
    composerCkpt = '';
    if (window.modelToggler) modelToggler.syncTrigger();
  }
  $('#modeHelp').textContent = modeHelp();
}

function chatView() {
  const comfyOn = gpuState?.comfyui?.online;
  const ollamaOn = gpuState?.ollama_online;
  const curTitle = chats.find(c => c.id === activeChatId)?.title || "Atelier AI";
  const ckpts = (localScan?.models?.checkpoints || []).filter(c=>!c.family||['SDXL','Unknown'].includes(c.family));
  const diffs = (localScan?.models?.diffusion_models || []).filter(d => d.ready &&
    ['wan_i2v','wan_camera','upscaler','wan_ti2v','qwen_image_edit','trellis2','flux','krea2','z_image','minimax_h3_fl2va','minimax_h3_ref2va'].includes(d.family) &&
    !/low[-_]noise/i.test(d.name));
  const modelOptions = `<option value="">Auto model</option>` +
    (ckpts.length ? `<optgroup label="Image checkpoints">${ckpts.map(c => `<option value="${esc(c.name)}" ${composerCkpt === c.name ? 'selected' : ''}>${esc(c.stem)}</option>`).join('')}</optgroup>` : '') +
    (diffs.length ? `<optgroup label="Diffusion & Video">${diffs.map(d => `<option value="diff:${esc(d.name)}" ${composerCkpt === 'diff:' + d.name ? 'selected' : ''}>${esc((d.label || d.stem).replace('High Noise','') + (['wan_camera','wan_i2v','upscaler','qwen_image_edit','trellis2','minimax_h3_ref2va'].includes(d.family) ? ' · attach image' : ''))}</option>`).join('')}</optgroup>` : '');
  const starters = [
    'Generate a traveller standing in the rain, warm lantern lighting',
    'Create a cinematic Hyderabad alley concept image at dusk',
    'Make an animation of the mannequin vaulting over a wall',
    'Compose a 30s dark combat percussion music loop',
    'Plan a simple UE5 parkour vault mechanic',
  ];

  const body = chatMessages.length
    ? `<div class="chat-column">${chatMessages.map(renderMessage).join('')}</div>`
    : `<div class="empty-hero">
         <div class="hero-mark">A·</div>
         <h1>What are we building<span>?</span></h1>
         <p>Type what you want in plain English. I'll automatically pick your local models, Character DNA, LoRAs, and tools — or chat directly with Ollama.</p>
         <div class="starter-grid">${starters.map(s => `<button class="starter" onclick="useStarter(${JSON.stringify(s).replace(/"/g, '&quot;')})">${esc(s)}</button>`).join('')}</div>
       </div>`;

  const attachChips = [];
  attachChips.push(fileCards(),planChips());
  if (attachPose) attachChips.push(`<span class="attach-chip">🧍 ${esc(attachPose.name)} <button onclick="attachPose=null;renderComposerChips()">×</button></span>`);
  if (composerProfile) {
    const p = profiles.find(x => x.id === composerProfile);
    if (p) attachChips.push(`<span class="attach-chip">♙ ${esc(p.name)} <button onclick="composerProfile='';render()">×</button></span>`);
  }
  if (composerQuality !== 'balanced') attachChips.push(`<span class="attach-chip">${composerQuality === 'fast' ? '⚡ Fast' : '✦ Quality'} <button onclick="composerQuality='balanced';render()">×</button></span>`);
  if (composerUpscale) attachChips.push(`<span class="attach-chip">4× Up <button onclick="composerUpscale=false;render()">×</button></span>`);
  if (composerBatch > 1) attachChips.push(`<span class="attach-chip">×${composerBatch} <button onclick="composerBatch=1;render()">×</button></span>`);
  if (String(composerSeed).trim()) attachChips.push(`<span class="attach-chip">Seed ${esc(composerSeed)} <button onclick="composerSeed='';render()">×</button></span>`);

  return `<div class="chat-shell">
    <div class="chat-topbar">
      <div class="chat-topbar-left">
        <button class="menu-btn" onclick="toggleDrawer(true)" aria-label="Open menu">☰</button>
        <div class="chat-topbar-title">${esc(curTitle)}</div>
      </div>
      <div class="topbar-chips">
        ${topbarSvcChipsHtml()}
        <span class="chip svc-desktop">${ckpts.length + diffs.length} Models</span>
        <span class="chip svc-desktop">${profiles.length} Chars</span>
      </div>
    </div>
    <div class="chat-scroll" id="chatScroll">${body}</div>
    <div class="composer-wrap">
      <div class="composer">
        <div class="composer-popover ag-popover ${composerMenuOpen ? 'open' : ''}" id="composerPopover">
          <div class="ag-menu-label">Add Context</div>
          <button class="ag-menu-item" onclick="toggleComposerMenu(false);$('#refFileInput').click()"><span>📎</span><span>Files</span><small>Image, video, audio, doc</small></button>
          <button class="ag-menu-item" onclick="toggleComposerMenu(false);galleryCtx.openPicker()"><span>▦</span><span>From Gallery</span><small>Pick saved assets</small></button>
          <button class="ag-menu-item" onclick="toggleComposerMenu(false);$('#poseFileInput').click()"><span>🧍</span><span>Pose Reference</span><small>Guide character pose</small></button>
          ${profiles.length ? `<div class="ag-menu-row"><span>◎ Character</span><select class="mini-select" onchange="composerProfile=this.value;renderComposerChips()"><option value="">Auto</option>${profiles.map(p => `<option value="${p.id}" ${composerProfile === p.id ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}</select></div>` : ''}
          <div class="ag-menu-row">
            <span>⚡ Quality</span>
            <div class="qual-group">
              ${[['fast', 'Fast'], ['balanced', 'Auto'], ['quality', 'Max']].map(([k, l]) => `<button class="qual-btn ${composerQuality === k ? 'active' : ''}" onclick="composerQuality='${k}';this.parentElement.querySelectorAll('.qual-btn').forEach(b=>b.classList.remove('active'));this.classList.add('active');renderComposerChips()">${l}</button>`).join('')}
            </div>
          </div>
          <div class="ag-menu-row">
            <span>▢ Aspect</span>
            <select class="mini-select" onchange="composerAspect=this.value;renderComposerChips()">
              ${[['auto','Auto'],['1:1','1:1'],['3:4','3:4'],['2:3','2:3'],['4:3','4:3'],['3:2','3:2'],['16:9','16:9'],['9:16','9:16'],['21:9','21:9']].map(([k,l])=>`<option value="${k}" ${composerAspect===k?'selected':''}>${l}</option>`).join('')}
            </select>
          </div>
          ${presets.length ? `<div class="ag-menu-divider"></div><div class="plus-presets"><div class="plus-presets-head"><span>Prompt Presets</span><button class="tiny-link" onclick="saveCurrentAsPreset()">＋ Save</button></div><div class="preset-chips">${presets.map(p => `<button class="preset-chip" onclick="applyPreset('${esc(p.id)}');toggleComposerMenu(false)">${esc(p.name)}</button>`).join('')}</div></div>` : ''}
          <div class="ag-menu-divider"></div>
          <details class="ag-more"><summary>More Options</summary>
            <div class="plus-row">
              <label>Tweaks</label>
              <div class="plus-toggles">
                <button class="mini-btn ${composerLoras ? 'active' : ''}" onclick="composerLoras=!composerLoras;this.classList.toggle('active',composerLoras)">LoRAs</button>
                <button class="mini-btn ${composerFaceFix ? 'active' : ''}" onclick="composerFaceFix=!composerFaceFix;this.classList.toggle('active',composerFaceFix);renderComposerChips()">Face Fix</button>
                <button class="mini-btn ${composerHires ? 'active' : ''}" onclick="composerHires=!composerHires;this.classList.toggle('active',composerHires);renderComposerChips()">Hires</button>
                <button class="mini-btn ${composerUpscale ? 'active' : ''}" onclick="composerUpscale=!composerUpscale;this.classList.toggle('active',composerUpscale);renderComposerChips()">4× Up</button>
              </div>
            </div>
            ${studioOptions()}
            ${(localScan?.models?.loras || []).length ? `<div class="plus-row">
              <label>Extra LoRA</label>
              <div class="plus-toggles" style="gap:4px">
                <select class="mini-select" style="max-width:150px" onchange="composerExtraLora=this.value;renderComposerChips()">
                  <option value="">None</option>
                  ${(localScan.models.loras || []).map(l => `<option value="${esc(l.name)}" ${composerExtraLora===l.name?'selected':''}>${esc(l.stem)}</option>`).join('')}
                </select>
                <input class="mini-select" style="width:52px;cursor:text" type="number" step="0.05" min="0" max="1.5" value="${composerExtraLoraStr}" oninput="composerExtraLoraStr=Number(this.value)||0.75">
              </div>
            </div>` : ''}
            <div class="plus-row">
              <label>Avoid</label>
              <input class="mini-select" style="flex:1;min-width:130px;cursor:text" placeholder="Terms to avoid" value="${esc(composerNeg)}" oninput="composerNeg=this.value;renderComposerChips()">
            </div>
            <div class="plus-row">
              <label>Seed &amp; Batch</label>
              <div class="plus-toggles">
                <input class="mini-select" style="width:84px;cursor:text" type="number" placeholder="Auto" value="${esc(composerSeed)}" oninput="composerSeed=this.value;renderComposerChips()">
                <select class="mini-select" onchange="composerBatch=Number(this.value);renderComposerChips()">
                  <option value="1" ${composerBatch === 1 ? 'selected' : ''}>×1</option>
                  <option value="2" ${composerBatch === 2 ? 'selected' : ''}>×2</option>
                  <option value="4" ${composerBatch === 4 ? 'selected' : ''}>×4</option>
                </select>
              </div>
            </div>
            ${window.luFeatures ? luFeatures.templatesHtml() : ''}
            <div class="plus-grid plus-grid-3" style="margin-top:10px">
              <button class="plus-item" onclick="toggleComposerMenu(false);studioNext.enhancePrompt()">✦ Enhance</button>
              <button class="plus-item" onclick="toggleComposerMenu(false);studioNext.toggleVoice('composerInput')">🎤 Voice</button>
              <button class="plus-item" onclick="toggleComposerMenu(false);studioNext.streamChat()">⚡ Stream</button>
              <button class="plus-item" onclick="toggleComposerMenu(false);studioLab.openSketchCanvas()">✎ Sketch</button>
              <button class="plus-item" onclick="toggleComposerMenu(false);creativeUI.openBatchQueue()">🌙 Batch</button>
              <button class="plus-item" onclick="toggleComposerMenu(false);studioCraft.openVault()">★ Vault</button>
            </div>
            <div class="flex" style="gap:6px;margin-top:8px;flex-wrap:wrap">
              <button class="btn sm" onclick="toggleComposerMenu(false);studioUX.openWorkflows()">Workflows</button>
              <button class="btn sm" onclick="toggleComposerMenu(false);luFeatures.openSeedHunt()">Seed Hunt</button>
              <button class="btn sm" onclick="toggleComposerMenu(false);creativeUI.openExportChat()">Export</button>
              <button class="btn sm" onclick="toggleComposerMenu(false);creativeUI.openQrShare()">QR Share</button>
            </div>
          </details>
        </div>
        <div class="composer-attachments" id="composerChips">${attachChips.join('')}</div>
        <div id="modeHelp" class="hint">${modeHelp()}</div>
        <textarea id="composerInput" placeholder="Type a prompt, paste files or drop them here…" onkeydown="onComposerKey(event)"></textarea>
        <div class="composer-bar">
          <div class="composer-left clean">
            <button class="composer-plus" onclick="toggleComposerMenu()" title="More options (Ref, Pose, Character, LoRAs, Upscale, Seed, Batch)" aria-label="More options">＋</button>
            <button type="button" class="mini-select mt-trigger" onclick="modelToggler.open(this, event)" title="Select or toggle models ON/OFF"><span id="mtBtnLabel">${esc(window.modelToggler ? modelToggler.currentLabel() : 'Auto model')}</span> ▾</button>
          </div>
          <div class="composer-right">
            <select class="mini-select mode-sel" id="modeSel" onchange="chooseMode(this.value)" title="Generation mode">
              ${[['auto', '✦ Auto'], ['video', 'Video · direct'], ['director', 'Director · storyboard'], ['edit', 'Edit image'], ['image', 'Image'], ['character', 'Character'], ['animation', 'Animation'], ['music', 'Music'], ['speech', 'Speech'], ['transcribe', 'Transcribe'], ['chat', 'Chat']].map(([k, l]) => `<option value="${k}" ${composerMode === k ? 'selected' : ''}>${l}</option>`).join('')}
            </select>
            <button class="send-btn" id="sendBtn" onclick="sendChat()" title="Send (Enter)">↑</button>
          </div>
        </div>
      </div>
    </div>
  </div>`;
}

function renderComposerChips() {
  const el = $('#composerChips');
  if (!el) return;
  const parts = [];
  parts.push(fileCards(),planChips());
  if (attachPose) parts.push(`<span class="attach-chip">🧍 ${esc(attachPose.name)} <button onclick="attachPose=null;renderComposerChips()">×</button></span>`);
  if (composerProfile) {
    const p = profiles.find(x => x.id === composerProfile);
    if (p) parts.push(`<span class="attach-chip">♙ ${esc(p.name)} <button onclick="composerProfile='';render()">×</button></span>`);
  }
  if (composerQuality !== 'balanced') parts.push(`<span class="attach-chip">${composerQuality === 'fast' ? '⚡ Fast' : '✦ Quality'} <button onclick="composerQuality='balanced';render()">×</button></span>`);
  if (composerAspect !== 'auto') parts.push(`<span class="attach-chip">${esc(composerAspect)} <button onclick="composerAspect='auto';render()">×</button></span>`);
  if (composerFaceFix) parts.push(`<span class="attach-chip">Face Fix <button onclick="composerFaceFix=false;render()">×</button></span>`);
  if (composerHires) parts.push(`<span class="attach-chip">Hires Fix <button onclick="composerHires=false;render()">×</button></span>`);
  if (composerExtraLora) parts.push(`<span class="attach-chip">LoRA: ${esc(composerExtraLora.replace(/\.safetensors$/i,''))} (${composerExtraLoraStr}) <button onclick="composerExtraLora='';render()">×</button></span>`);
  if (composerNeg.trim()) parts.push(`<span class="attach-chip">Neg: ${esc(composerNeg.slice(0,22))} <button onclick="composerNeg='';render()">×</button></span>`);
  if (composerUpscale) parts.push(`<span class="attach-chip">4× Up <button onclick="composerUpscale=false;render()">×</button></span>`);
  if (composerBatch > 1) parts.push(`<span class="attach-chip">×${composerBatch} <button onclick="composerBatch=1;render()">×</button></span>`);
  if (String(composerSeed).trim()) parts.push(`<span class="attach-chip">Seed ${esc(composerSeed)} <button onclick="composerSeed='';render()">×</button></span>`);
  el.innerHTML = parts.join('');
}

function renderMessage(m) {
  if (m.role === 'user') {
    const enc = encodeURIComponent(m.content).replace(/'/g, '%27');
    const sentFiles = (m.meta?.attachments || []).map(a =>
      `<button class="sent-file" onclick="openAsset('${esc(a.id)}')">${filePreview(a)}<span>${esc(a.name)}</span></button>`).join('');
    return `<div class="msg-user-wrap">
      <div class="msg-user">${sentFiles}<div>${esc(m.content)}</div></div>
      <div class="msg-actions">
        <button class="msg-act" onclick="copyText(decodeURIComponent('${enc}'))">Copy</button>
        <button class="msg-act" onclick="editPrompt(decodeURIComponent('${enc}'))">Edit</button>
        <button class="msg-act" onclick="rerunPrompt(decodeURIComponent('${enc}'), '${m.id}')">↻ Retry</button>
      </div>
    </div>`;
  }
  const meta = m.meta || {};
  const chipsHtml = (meta.chips || []).map((c, i) => chip(c, i === 0 ? 'accent' : '')).join('');
  let cardHtml = '';

  if (meta.production_id) {
    const prd = productions.find(x => x.id === meta.production_id);
    const finA = prd?.final_asset_id ? assets.find(a => a.id === prd.final_asset_id) : null;
    cardHtml = `<div class="result-card prod-card-chat">
      <div class="flex between">
        <b>${esc(prd?.title || 'AI Director Production')}</b>
        ${chip((prd?.status || meta.status || 'planned').toUpperCase(), statusCls(prd?.status || meta.status || 'planned'))}
      </div>
      ${finA ? `<video controls playsinline src="/api/assets/${finA.id}/file" style="width:100%;max-height:360px;border-radius:10px;background:#050608"></video>` : ''}
      <div class="actions">
        <button class="btn sm primary" onclick="openProductionInDirector('${esc(meta.production_id)}')">🎬 Open in Director</button>${downloadButtons(finA)}
        ${prd && prd.status !== 'running' ? `<button class="btn sm" onclick="runProduction('${esc(meta.production_id)}')">▶ Run Production</button>` : ''}
      </div>
    </div>`;
  } else if (meta.pipeline_id) {
    const pl = pipelines.find(x => x.id === meta.pipeline_id);
    const pst = pl?.status || meta.status || 'running';
    const pq = pl?.quality || 'balanced';
    const pStages = pl?.stages || [];
    const stepsHtml = pStages.map((s, idx) => {
      const sst = s.status || 'pending';
      const icon = sst === 'completed' ? '✓' : sst === 'failed' ? '✕' : sst === 'running' ? '●' : String(idx + 1);
      return `<div class="pipe-step ${esc(sst)}">
        <div class="pipe-step-left">
          <span class="pipe-idx">${icon}</span>
          <div>
            <div><b>${esc(s.label || s.kind)}</b></div>
            ${s.error ? `<div class="pipe-step-err">${esc(s.error)}</div>` : ''}
          </div>
        </div>
        <div class="flex">
          ${s.job_id ? `<button class="btn sm" onclick="openJobLog('${esc(s.job_id)}')">Log</button>` : ''}
          ${chip(sst.toUpperCase(), statusCls(sst))}
        </div>
      </div>`;
    }).join('');
    const seenAssets = new Set();
    const stageMedia = [];
    for (const s of pStages) {
      if (!s.asset_id || seenAssets.has(s.asset_id)) continue;
      seenAssets.add(s.asset_id);
      const a = assets.find(x => x.id === s.asset_id);
      if (!a) continue;
      const url = `/api/assets/${a.id}/file`;
      const ext = a.stored_path.split('.').pop().toLowerCase();
      const isFinal = pl?.final_asset_id === a.id;
      const lbl = isFinal ? `${s.label} (Final)` : s.label;
      if (['png', 'jpg', 'jpeg', 'webp', 'gif'].includes(ext)) stageMedia.push(`<div><div class="hint" style="margin-bottom:4px">${esc(lbl)}</div><img src="${url}" onclick="paintMask('${a.id}')"></div>`);
      else if (['mp4', 'webm', 'mov', 'mkv'].includes(ext)) stageMedia.push(`<div><div class="hint" style="margin-bottom:4px">${esc(lbl)}</div><video controls playsinline src="${url}"></video></div>`);
      else if (['wav', 'mp3', 'flac', 'ogg', 'm4a'].includes(ext)) stageMedia.push(`<div><div class="hint" style="margin-bottom:4px">${esc(lbl)}</div><audio controls src="${url}"></audio></div>`);
    }
    const finalAsset = pl?.final_asset_id ? assets.find(x => x.id === pl.final_asset_id) : null;
    cardHtml = `<div class="result-card pipeline-card" data-pipeline="${esc(meta.pipeline_id)}">
      <div class="pipe-head">
        <div class="flex">${chip(pst.toUpperCase(), statusCls(pst))}<span class="hint">Pipeline · ${esc(pq.charAt(0).toUpperCase() + pq.slice(1))}</span></div>
        ${finalAsset ? `<div class="flex"><button class="btn sm" onclick="openAsset('${finalAsset.id}')">Inspect Final</button>${downloadButtons(finalAsset)}${finalAsset.commercial_status !== 'approved' ? `<button class="btn sm primary" onclick="quickApprove('${finalAsset.id}')">Approve UE</button>` : ''}</div>` : ''}
      </div>
      ${stepsHtml ? `<div class="pipe-steps">${stepsHtml}</div>` : `<div class="hint">Preparing pipeline steps…</div>`}
      ${pl?.error ? `<div class="pipe-step-err">${esc(pl.error)}</div>` : ''}
      ${stageMedia.length ? `<div class="pipe-media">${stageMedia.join('')}</div>` : ''}
    </div>`;
  } else if (meta.job_ids && Array.isArray(meta.job_ids) && meta.job_ids.length > 1) {
    const variants = meta.job_ids.map((jid, idx) => {
      const vj = jobs.find(x => x.id === jid);
      const vst = vj?.status || (meta.results?.[jid]?'completed':'unavailable');
      const va = activity.outputs(meta,jid)[0];
      let vseed = '';
      try { vseed = JSON.parse(vj?.payload || '{}')?.params?.seed ?? ''; } catch (_) {}
      const pr = jobProgressMap[jid];
      const vurl = va ? `/api/assets/${va.id}/file` : '';
      return `<div class="ab-card">
        <div class="flex between" style="margin-bottom:6px">${chip(`#${idx + 1} · ${vst.toUpperCase()}`, statusCls(vst))}${vseed ? `<span class="hint">seed ${esc(vseed)}</span>` : ''}</div>
        ${va ? `<img src="${vurl}" onclick="paintMask('${va.id}')" title="Zoom or edit">`
             : (vst === 'running' && pr?.max > 0
                ? `<div class="hint">Step ${pr.value}/${pr.max} (${pr.pct}%)</div><div class="prog-wrap"><div class="prog-bar" style="width:${Math.min(100, pr.pct)}%"></div></div>`
                : `<div class="ab-placeholder">${vst === 'failed' ? 'Failed' : 'Generating…'}</div>`)}
        <button class="btn sm" onclick="activity.details('${jid}')">Job details</button>
        ${va ? `<div class="actions"  style="margin-top:6px">
          ${downloadButtons(va)}${activity.buttons(va,m.id)}
          ${vseed ? `<button class="btn sm" onclick="composerSeed='${esc(vseed)}';render();toast('Locked seed ${esc(vseed)}')">Lock</button>` : ''}
          <button class="btn sm" onclick="useAsRef('${va.id}')">Ref</button>
          <button class="btn sm" onclick="animateAsset('${va.id}')">🎬</button>
          <button class="btn sm" onclick="upscaleAsset('${va.id}')">↑</button>
          <button class="btn sm" onclick="make3dAsset('${va.id}')">🧊</button>
        </div>` : ''}
      </div>`;
    }).join('');
    const regenBtn = meta.user_prompt ? `<button class="btn sm" onclick="rerunPrompt(decodeURIComponent('${encodeURIComponent(meta.user_prompt).replace(/'/g,'%27')}'), '${m.id}')">↻ Regen Batch</button>` : '';
    cardHtml = `<div class="result-card"><div class="flex between" style="margin-bottom:8px"><b>A/B Batch (${meta.job_ids.length} variants)</b>${regenBtn}</div><div class="ab-grid">${variants}</div></div>`;
  } else if (meta.job_id) {
    const j = jobs.find(x => x.id === meta.job_id);
    const st = j?.status || (meta.results?.[meta.job_id]?'completed':meta.status || 'unavailable');
    const jobAssets = activity.outputs(meta,meta.job_id);
    const mediaHtml = jobAssets.map(a => {
      const url = `/api/assets/${a.id}/file`;
      const ext = a.stored_path.split('.').pop().toLowerCase();
      if (['png', 'jpg', 'jpeg', 'webp', 'gif'].includes(ext)) return `<img src="${url}" onclick="paintMask('${a.id}')" title="Zoom or edit">`;
      if (['mp4', 'webm', 'mov', 'mkv'].includes(ext)) return `<video controls playsinline src="${url}"></video>`;
      if (['wav', 'mp3', 'flac', 'ogg', 'm4a'].includes(ext)) return `<audio controls src="${url}"></audio>`;
      if(ext==='npz')return `<motion-preview data-id="${esc(a.id)}"></motion-preview><button class="btn sm" onclick="openAsset('${a.id}')">Motion and FBX export</button>`;
      if(ext==='glb')return `<studio-model data-id="${esc(a.id)}">Loading model...</studio-model>`;
      return `<button class="btn sm" onclick="openAsset('${a.id}')">Open ${esc(a.name)}</button>`;
    }).join('');
    const resultDetails=(()=>{try{return JSON.parse(jobAssets[0]?.metadata||'{}').settings?.review_result;}catch{return null;}})();
    const promptDrawer = meta.prompt_used ? `<details class="prompt-drawer">
      <summary>Original prompt &amp; negative${meta.seed ? ` (seed ${esc(meta.seed)})` : ''}</summary>
      <div class="hint" style="margin-top:6px">Positive:</div>
      <pre>${esc(meta.prompt_used)}</pre>
      <div class="actions" style="margin-top:4px"><button class="btn sm" onclick="copyText(decodeURIComponent('${encodeURIComponent(meta.prompt_used)}'))">Copy Positive</button></div>
      ${meta.negative_used ? `<div class="hint" style="margin-top:8px">Negative:</div><pre>${esc(meta.negative_used)}</pre><div class="actions" style="margin-top:4px"><button class="btn sm" onclick="copyText(decodeURIComponent('${encodeURIComponent(meta.negative_used)}'))">Copy Negative</button></div>` : ''}
    </details>` : '';
    const regenBtn = meta.user_prompt ? `<button class="btn sm" onclick="rerunPrompt(decodeURIComponent('${encodeURIComponent(meta.user_prompt).replace(/'/g,'%27')}'), '${m.id}')">↻ Regen</button>` : '';
    const firstImg = jobAssets.find(a => /\.(png|jpg|jpeg|webp)$/i.test(a.stored_path));
    const refBtn = firstImg ? `<button class="btn sm" onclick="useAsRef('${firstImg.id}')">📎 Ref</button>` : '';
    const animBtn = firstImg ? `<button class="btn sm" onclick="animateAsset('${firstImg.id}')" title="Animate with Wan 2.2 I2V (4-step fast)">🎬 Animate</button>` : '';
    const upBtn = firstImg ? `<button class="btn sm" onclick="upscaleAsset('${firstImg.id}')" title="Upscale 4× with RealESRGAN">⬆ Upscale</button>` : '';
    const threeBtn = firstImg ? `<button class="btn sm" onclick="make3dAsset('${firstImg.id}')" title="Convert image to 3D GLB (TRELLIS)">🧊 3D</button>` : '';
    const fixBtn = firstImg && meta.user_prompt ? `<button class="btn sm" onclick="autoFixAsset('${firstImg.id}', decodeURIComponent('${encodeURIComponent(meta.user_prompt)}'), '${esc(meta.options?.profile_id || '')}', '${esc(meta.options?.checkpoint || '')}')" title="Ollama Vision critique & regenerate">✨ Auto-Fix</button>` : '';
    const reviewed=resultDetails;
    const prog = jobProgressMap[meta.job_id];
    const gv = gpuState?.gpu?.[0];
    const freeGbLabel = gv ? `${(Number(gv.free_mb ?? (Number(gv.total_mb) - Number(gv.used_mb))) / 1024).toFixed(1)}G free` : '';
    const vramBarPct = gv && Number(gv.total_mb) > 0 ? Math.min(100, Math.round(100 * Number(gv.used_mb || 0) / Number(gv.total_mb))) : 0;
    const progHtml = (st === 'running' && prog && prog.max > 0)
      ? `<div class="flex between hint" style="margin-top:6px"><span>Step ${prog.value} / ${prog.max} (${prog.pct}%)</span><span>${freeGbLabel ? 'VRAM ' + freeGbLabel : ''}</span></div><div class="prog-wrap"><div class="prog-bar" style="width:${Math.min(100, prog.pct)}%"></div></div>`
      : (st === 'running' && gv ? `<div class="hint" style="margin-top:6px">GPU ${vramBarPct}% used · ${freeGbLabel}</div><div class="prog-wrap"><div class="prog-bar" style="width:${vramBarPct}%"></div></div>` : '');
    cardHtml = `<div class="result-card" data-job="${meta.job_id}">
      <div class="flex between" style="margin-bottom:${mediaHtml ? '10px' : '0'}">
        <div class="flex">${chip(st.toUpperCase(), statusCls(st))}<span class="hint">${j?.error ? esc(j.error) : st === 'running' ? 'Working on your GPU…' : st === 'queued' ? 'Queued…' : ''}</span></div>
        <div class="flex">
          ${timelineActions(meta,st)}
          ${reviewed ? chip('Review passed / attempt '+reviewed.attempt+' / seed '+reviewed.seed) : ''}
          ${jobAssets.filter(a=>/\.(mp4|mov|mkv|webm|wav|ogg|mp3|flac|aac|m4a)$/i.test(a.stored_path)).map(a=>`<button class="btn sm" onclick="rangeEditor('${a.id}')">Edit range</button>`).join('')}
          ${jobAssets.map(a=>downloadButtons(a)+activity.buttons(a,m.id)).join('')}
          ${regenBtn}
          ${fixBtn}
          ${animBtn}
          ${upBtn}
          ${threeBtn}
          ${refBtn}
          <button class="btn sm" onclick="activity.details('${meta.job_id}')">Job details</button>
          ${['queued', 'running'].includes(st) ? `<button class="btn sm danger" onclick="cancelJob('${meta.job_id}')">Cancel</button>` : ''}
          ${jobAssets.length === 1 && jobAssets[0].commercial_status !== 'approved' ? `<button class="btn sm primary" onclick="quickApprove('${jobAssets[0].id}')">Approve UE</button>` : ''}
        </div>
      </div>
      ${progHtml}
      ${mediaHtml ? `<div class="result-media">${mediaHtml}</div>` : ''}
      ${promptDrawer}
    </div>`;
  } else if (meta.actions?.length) {
    cardHtml = `<div class="actions">${meta.actions.map(act => {
      if (act.action === 'start_comfyui') return `<button class="btn primary sm" onclick="startComfy()">▶ ${esc(act.label)}</button>`;
      if (act.action === 'engine_setup') return `<button class="btn primary sm" onclick="runEngineAction('${esc(act.key)}','${esc(act.subaction || 'setup')}')">${esc(act.label)}</button>`;
      if (act.page === 'comfyui') return `<button class="btn sm" onclick="go('tools','comfy')">${esc(act.label)}</button>`;
      if (act.page === 'tools' || act.page === 'engines') return `<button class="btn sm" onclick="go('tools','models')">${esc(act.label)}</button>`;
      return `<button class="btn sm" onclick="go('${esc(act.page)}')">${esc(act.label)}</button>`;
    }).join('')}</div>`;
  }

  return `<div class="msg-ai">
    <div class="avatar">A·</div>
    <div class="bubble">
      ${chipsHtml ? `<div class="chip-row">${chipsHtml}</div>` : ''}
      ${window.luFeatures ? luFeatures.renderThinking(meta) : ''}
      <div class="msg-text">${fmtText(m.content)}</div>
      ${cardHtml}
    </div>
  </div>`;
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    toast('Copied to clipboard');
  } catch (_) {
    const ta = document.createElement('textarea');
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
    toast('Copied');
  }
}

function editPrompt(text) {
  const el = $('#composerInput');
  if (!el) return;
  el.value = text;
  el.focus();
  el.setSelectionRange(el.value.length, el.value.length);
  toast('Loaded prompt for editing');
}

async function rerunPrompt(text, id) {
  const previous = chatMessages.find(msg => msg.id === id);
  const meta = previous?.meta || {};
  const opts = previous?.role === 'user' ? {mode: meta.mode, asset_id:meta.asset_id,
    profile_id:meta.profile_id, wardrobe:meta.wardrobe, painted_mask:!!meta.painted_mask,
    attachment_ids:meta.attachments?.map(a=>a.id) || [], pose_asset_id:meta.pose_asset_id} : meta.recipe||meta.options;
  if (opts && Object.keys(opts).length) {
    if (pendingFiles.length || attachPose || $('#composerInput')?.value.trim()) return toast('Send or clear your current draft before retrying.');
    return sendChat({prompt:text,auto_director:false,...opts});
  }
  const el = $('#composerInput');
  if (el) el.value = text;
  await sendChat();
}

async function stopComfy() {
  try {
    const r = await api('comfyui/stop', 'POST');
    toast(r.ok ? 'ComfyUI stopped' : (r.error || 'Could not stop ComfyUI'));
    setTimeout(refreshAll, 800);
  } catch (e) { toast(e.message); }
}

async function openComfyWeb() {
  try {
    await api('comfyui/open', 'POST');
    toast('Opened ComfyUI in browser');
  } catch (e) { toast(e.message); }
}

async function startOllama() {
  try {
    const r = await api('ollama/start', 'POST');
    if (!r.ok) return toast(r.error || 'Could not start Ollama');
    toast(r.already_running ? 'Ollama already running' : 'Starting Ollama silently…');
    setTimeout(refreshAll, 2000);
  } catch (e) { toast(e.message); }
}

async function stopOllama() {
  try {
    const r = await api('ollama/stop', 'POST');
    toast(r.ok ? 'Ollama stopped & VRAM freed' : (r.error || 'Could not stop Ollama'));
    setTimeout(refreshAll, 800);
  } catch (e) { toast(e.message); }
}

async function restartComfy() {
  try {
    toast('Restarting ComfyUI…');
    await api('comfyui/restart', 'POST');
    setTimeout(refreshAll, 2500);
  } catch (e) { toast(e.message); }
}

async function restartOllama() {
  try {
    toast('Restarting Ollama…');
    await api('ollama/restart', 'POST');
    setTimeout(refreshAll, 1500);
  } catch (e) { toast(e.message); }
}

async function shutdownStudio() {
  if (!confirm("Shutdown Atelier AI, stop ComfyUI, and stop Ollama?")) return;
  const button = document.querySelector('.shutdown-btn');
  if (button) {
    button.disabled = true;
    button.textContent = 'Shutting down...';
  }
  try {
    if (window.pywebview?.api?.shutdown_studio && await window.pywebview.api.shutdown_studio()) return;
    const result = await api('studio/shutdown', 'POST');
    if (!result.stopping_server && !result.closing_window) {
      throw Error('This older background server cannot exit. End IbrahimsStudioHeadless in Task Scheduler, then reopen Studio.');
    }
    toast('Studio is shutting down.');
  } catch (e) {
    if (button) { button.disabled=false; button.textContent='Shutdown Studio'; }
    toast(e.message);
  }
}

function useStarter(text) {
  const el = $('#composerInput');
  if (!el) return;
  el.value = text;
  el.focus();
}

function onComposerKey(e) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    sendChat();
  }
}

async function sendChat(replay = null) {
  const input = $('#composerInput');
  const prompt = replay?.prompt || input?.value.trim();
  if (!prompt || sending) return;
  if (pendingFiles[0]?.mask && (pendingFiles.length!==1 || attachPose)) return toast('Remove other files and pose references before sending a painted edit.');
  if (pendingFiles.some(item => !item.asset)) return toast('Wait for uploads or remove failed files.');
  sending = true;
  const btn = $('#sendBtn');
  if (btn) btn.disabled = true;
  try {
    if (!activeChatId) {
      const c = await api('chats', 'POST', { title: prompt.slice(0, 52) });
      chats.unshift(c);
      activeChatId = c.id;
    }
    const payload = replay?.prompt ? replay : {
      prompt,
      mode: composerMode,
      auto_director: false,
      quality: composerQuality,
      use_loras: composerLoras,
      upscale: composerUpscale,
      batch: composerBatch,
      aspect: composerAspect,
      negative_prompt: composerNeg.trim(),
      hires_fix: composerHires,
      face_detailer: composerFaceFix,
      extra_loras: composerExtraLora ? [{ filename: composerExtraLora, strength_model: composerExtraLoraStr, strength_clip: Math.min(composerExtraLoraStr, 0.75), enabled: true }] : [],
      h3_mode:videoPlan,h3_detail:composerQuality==='quality',...reviewOptions(),
    };
    if (!replay?.prompt && composerSeed !== '') payload.seed = Number(composerSeed);
    if (pendingFiles.length) payload.attachment_ids = pendingFiles.map(item => item.asset.id);
    if (attachPose) payload.pose_asset_id = attachPose.id;
    if (!replay?.prompt && composerProfile) payload.profile_id = composerProfile;
    if (!replay?.prompt && composerCkpt) payload.checkpoint = composerCkpt;

    const painted = pendingFiles[0]?.mask;
    if (painted) {
      input.readOnly = true;
      const original = pendingFiles[0], chat = activeChatId;
      painted.asset ||= await uploadEditorFile(painted.file);
      if (original!==pendingFiles[0] || original.mask!==painted || chat!==activeChatId || page!=='chat') return;
      Object.assign(payload,{mode:'edit',painted_mask:true,attachment_ids:[original.asset.id,painted.asset.id],
        profile_id:null,checkpoint:null,pose_asset_id:null});
    }
    input.readOnly = true;
    const sendingTo = activeChatId;
    const res = await api(`chats/${sendingTo}/send`, 'POST', payload);
    if (sendingTo !== activeChatId || page !== 'chat') return;
    if (!['needs_input','needs_setup','needs_start','needs_asset'].includes(res.assistant_message?.meta?.status)) {
      clearDraftFiles();
      attachPose = null;
      input.value = '';
    }
    chatMessages.push(res.user_message, res.assistant_message);
    if (res.job) {const queued=res.jobs?.length?res.jobs:[res.job];jobs.unshift(...queued);}
    if (res.pipeline) {
      pipelines = [res.pipeline, ...pipelines.filter(x => x.id !== res.pipeline.id)];
    }
    if (res.production) {
      productions = [res.production, ...productions.filter(x => x.id !== res.production.id)];
      activeProdId = res.production.id;
    }
    chats = await api('chats');
    renderSidebarChats();
    render();
    const sc = $('#chatScroll');
    if (sc) sc.scrollTop = sc.scrollHeight;
  } catch (e) { toast(e.message); }
  finally { input.readOnly = false; sending = false; if ($('#sendBtn')) $('#sendBtn').disabled = false; }
}

async function uploadToAttach(file, target) {
  if (!file) return;
  const form = new FormData();
  form.append('file', file);
  try {
    const r = await fetch('/api/upload', { method: 'POST', headers: studioAuthHeaders(), body: form, credentials: 'same-origin' });
    const data = await r.json();
    if (!r.ok) throw Error(data.detail);
    attachPose = data.asset;
    assets = await api('assets');
    renderComposerChips();
    toast(`Attached ${file.name}`);
  } catch (e) { toast(e.message); }
}

function filePreview(a) {
  const ext = a.name.split('.').pop().toLowerCase();
  if (/^(png|jpe?g|webp|gif|bmp)$/.test(ext)) return `<img loading="lazy" src="/api/assets/${esc(a.id)}/file" alt="">`;
  return `<b>${esc(ext.slice(0,6).toUpperCase())}</b>`;
}

function removeDraftFile(i) {
  const [item] = pendingFiles.splice(i,1);
  if (item?.url) URL.revokeObjectURL(item.url);
  renderComposerChips();
}
function clearDraftFiles() {
  for (const item of pendingFiles) if (item.url) URL.revokeObjectURL(item.url);
  pendingFiles = [];
}
function fileCards() {
  return pendingFiles.map((f,i) => {
    const photo = /\.(png|jpe?g|webp|gif|bmp|avif)$/i.test(f.name);
    const video = /\.(mp4|webm|mov|m4v)$/i.test(f.name);
    const src = f.url || (f.asset && '/api/assets/'+encodeURIComponent(f.asset.id)+'/file');
    const status = f.error || (f.asset ? Math.max(1,Math.round(f.asset.bytes/1024)).toLocaleString()+' KB' : 'Uploading…');
    const thumb = src && (photo || video);
    const preview = thumb ? (photo ? '<img alt="" src="'+esc(src)+'">' :
      '<video muted playsinline preload="metadata" src="'+esc(src)+'#t=0.1"></video>') : filePreview(f);
    return '<div class="file-tile'+(thumb?' draft-thumb':'')+'" title="'+esc(f.name+' · '+status)+'">'+preview+
      (thumb && f.asset ? '' : '<span>'+esc(f.name)+'<small>'+esc(status)+'</small></span>')+
      '<button type="button" aria-label="Remove '+esc(f.name)+'" onclick="removeDraftFile('+i+')">×</button></div>';
  }).join('') + draftImageTools();
}

async function attachFiles(files) {
  if (sending) return toast('Wait for the current message to finish.');
  if (pendingFiles[0]?.mask) return toast('Remove the mask before adding other files.');
  const room = 16 - pendingFiles.length;
  if (files.length > room) return toast('Attach up to 16 files per message.');
  const items = Array.from(files, file => ({file,name:file.name,
    url: /\.(png|jpe?g|webp|gif|bmp|avif|mp4|webm|mov|m4v)$/i.test(file.name) && file.size <= 2 * 1024 ** 3 ? URL.createObjectURL(file) : null}));
  pendingFiles.push(...items);
  renderComposerChips();
  $('#composerInput')?.focus({preventScroll:true});
  for (const item of items) {
    if (!pendingFiles.includes(item)) continue;
    try {
      if (item.file.size > 2 * 1024 ** 3) throw Error('Over 2 GiB');
      const form = new FormData();
      form.append('file', item.file);
      const response = await fetch('/api/upload?chat=true', {method:'POST', headers:studioAuthHeaders(),body:form});
      const data = await response.json();
      if (!response.ok) throw Error(data.detail || 'Upload failed');
      item.asset = data.asset;
      if (!assets.some(a => a.id === item.asset.id)) assets.unshift(item.asset);
    } catch (e) { item.error = e.message; toast(item.name + ' — ' + e.message); }
    finally { delete item.file; renderComposerChips(); }
  }
}

$('#refFileInput').onchange = e => { attachFiles([...e.target.files]); e.target.value = ''; };
document.addEventListener('paste', e => {
  if (document.querySelector('dialog[open]')) return;
  if (page !== 'chat' || (!e.target.closest('.composer') && e.target.closest('input,textarea,[contenteditable=true]'))) return;
  const files = [...(e.clipboardData?.files || [])];
  if (files.length) { e.preventDefault(); attachFiles(files); }
});
for (const event of ['dragover','drop','dragleave']) document.addEventListener(event, e => {
  if (page !== 'chat' || !e.dataTransfer?.types.includes('Files')) return;
  e.preventDefault();
  if (document.querySelector('dialog[open]')) return;
  $('.composer')?.classList.toggle('file-hover',event === 'dragover');
  if (event === 'drop') attachFiles([...e.dataTransfer.files]);
});

$('#poseFileInput').onchange = e => { uploadToAttach(e.target.files[0], 'pose'); e.target.value = ''; };

async function quickApprove(aid) {
  try {
    await api(`assets/${aid}`, 'PATCH', { commercial_status: 'approved' });
    assets = await api('assets');
    toast('Approved for Unreal staging');
    render();
  } catch (e) { toast(e.message); }
}

function openJobLog(jid) {
  viewLog(jid);
}

function closeLogModal() {
  $('#logModal')?.classList.remove('open');
}

function exportCurrentLog() {
  const id = activeJobLog;
  if (!id) return toast('No job log selected');
  const fmt = $('#logExportFmt')?.value || 'log';
  const rawLog = $('#logModalPre')?.textContent || $('#jobLog')?.textContent || '';
  const job = jobs.find(j => j.id === id) || { id };
  let content = rawLog, mime = 'text/plain;charset=utf-8', ext = fmt;

  if (fmt === 'json') {
    let parsedPayload = job.payload;
    try { parsedPayload = JSON.parse(job.payload || '{}'); } catch (_) {}
    content = JSON.stringify({
      exported_at: new Date().toISOString(),
      app: "Atelier AI",
      job: { id: job.id, engine: job.engine, status: job.status, error: job.error, created: job.created, updated: job.updated, payload: parsedPayload },
      gpu: gpuState?.gpu?.[0] || null,
      services: { comfyui_online: !!gpuState?.comfyui?.online, ollama_online: !!gpuState?.ollama_online },
      log: rawLog,
    }, null, 2);
    mime = 'application/json;charset=utf-8';
  } else if (fmt === 'md') {
    content = [
      `# Atelier AI — Job Diagnostic Report`,
      `- **Job ID:** \`${job.id}\``,
      `- **Engine:** \`${job.engine || 'unknown'}\``,
      `- **Status:** \`${job.status || 'unknown'}\``,
      `- **Error:** ${job.error || 'None'}`,
      `- **Created:** ${job.created || 'unknown'}`,
      `- **GPU:** ${gpuState?.gpu?.[0]?.name || 'unknown'} (${gpuState?.gpu?.[0]?.free_mb || '?'} MB free)`,
      ``,
      `## Output Log`,
      '```text',
      rawLog,
      '```',
    ].join('\n');
    mime = 'text/markdown;charset=utf-8';
  }

  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `studio-job-${String(id).slice(0, 8)}.${ext}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  toast(`Exported ${a.download}`);
}

async function startComfy() {
  try {
    const r = await api('comfyui/start', 'POST');
    if (!r.ok) return toast(r.error || 'Could not start ComfyUI');
    toast(r.already_running ? 'ComfyUI is already running' : 'Starting ComfyUI silently in background (no browser popup)…');
    setTimeout(refreshAll, 5000);
  } catch (e) { toast(e.message); }
}

async function animateAsset(aid) {
  const hasH3 = (localScan?.models?.diffusion_models || []).some(d => d.family === 'minimax_h3_fl2va' && d.ready);
  const label = hasH3 ? 'MiniMax H3 first-frame video' : 'Wan 2.2 I2V (4-step fast)';
  const motion = prompt(`Motion & audio description for ${label}:`, 'subtle natural movement, cinematic slow camera push-in, ambient atmosphere');
  if (motion === null) return;
  try {
    await api(`assets/${aid}/animate`, 'POST', { prompt: motion, fast_4step: composerQuality!=='quality', length: hasH3 ? 124 : 49, engine: hasH3 ? 'minimax_h3' : 'wan' });
    toast(`Queued ${label}!`);
    refreshAll();
  } catch (e) { toast(e.message); }
}

async function upscaleAsset(aid) {
  try {
    await api(`assets/${aid}/upscale`, 'POST', {});
    toast('Queued RealESRGAN 4× upscale!');
    refreshAll();
  } catch (e) { toast(e.message); }
}

async function make3dAsset(aid) {
  try {
    await api(`assets/${aid}/to-3d`, 'POST', {});
    toast('Queued TRELLIS Image → 3D GLB!');
    refreshAll();
  } catch (e) { toast(e.message); }
}

async function autoFixAsset(aid, userPrompt, profileId, checkpoint) {
  if (!activeChatId) return toast('Open a chat first');
  toast('Running Ollama Vision critique & regenerating…');
  try {
    const r = await api(`chats/${activeChatId}/auto-fix`, 'POST', {
      asset_id: aid,
      user_prompt: userPrompt,
      profile_id: profileId || null,
      checkpoint: checkpoint || null,
    });
    chatMessages.push(r.user_message, r.assistant_message);
    if (r.job) jobs.unshift(r.job);
    toast('Refined prompt queued!');
    render();
  } catch (e) { toast(e.message); }
}

async function exportFbxAsset(aid) {
  try {
    await api(`assets/${aid}/export-fbx`, 'POST', {});
    toast('Queued Blender FBX export for Unreal!');
    go('tools', 'jobs');
  } catch (e) { toast(e.message); }
}

// ---------- Gallery ----------
function openAsset(aid) {
  assetReturnPage = page === 'chat' ? 'chat' : 'gallery';
  assetReturnChatId = page === 'chat' ? activeChatId : null;
  selectedAssetId = aid;
  page = 'gallery';
  document.querySelectorAll('#nav button').forEach(b => b.classList.toggle('active', b.dataset.page === page));
  _pushNavState();
  render();
}

function galleryHtml(list) {
  const bar = window.galleryCtx ? galleryCtx.filterBarHtml() : '';
  const shown = window.galleryCtx ? galleryCtx.filterList(list) : list;
  if (!shown.length) return `${bar}<div class="empty">${list.length ? 'No items match this filter.' : 'No assets yet. Generate something in Chat or import your existing Outputs folder.'}</div>`;
  return `${bar}<div class="gallery-grid">${shown.map(a => {
    const sel = window.galleryCtx?.isSelected(a.id);
    const fav = window.galleryCtx?.isFav(a.id);
    const thumb = window.galleryCtx ? galleryCtx.thumbHtml(a) : `<img loading="lazy" src="/api/assets/${a.id}/file">`;
    return `<div class="card-asset ${sel ? 'selected' : ''}" data-aid="${esc(a.id)}" onclick="galleryCtx.handleCardClick('${esc(a.id)}', event)" oncontextmenu="galleryCtx.openMenu('${esc(a.id)}', event)">
      <input type="checkbox" class="g-check" ${sel ? 'checked' : ''} onclick="galleryCtx.toggleSelect('${esc(a.id)}', event)" aria-label="Select ${esc(a.name)}">
      <button class="g-star ${fav ? 'on' : ''}" onclick="galleryCtx.toggleFav('${esc(a.id)}', event)" title="${fav ? 'Remove favorite' : 'Favorite'}">${fav ? '★' : '☆'}</button>
      <div class="thumb">${thumb}</div>
      <div class="body">
        <strong title="${esc(a.name)}">${esc(a.name)}</strong>
        <small>${esc(a.kind)} · ${(a.bytes / 1048576).toFixed(1)} MB · ${esc(a.commercial_status)}</small>
      </div>
    </div>`;
  }).join('')}</div>${window.galleryCtx ? galleryCtx.batchBarHtml() : ''}`;
}

function galleryView() {
  if (selectedAssetId) {
    const a = assets.find(x => x.id === selectedAssetId);
    if (!a) { selectedAssetId = null; return galleryView(); }
    const ext = a.stored_path.split('.').pop().toLowerCase();
    const url = `/api/assets/${a.id}/file`;
    const preview = ['png', 'jpg', 'jpeg', 'webp', 'gif'].includes(ext)
      ? `<img style="max-width:100%;max-height:460px;border-radius:10px" src="${url}">`
      : ['mp4', 'webm', 'mov', 'mkv'].includes(ext)
        ? `<video controls style="width:100%;max-height:460px;border-radius:10px" src="${url}"></video>`
        : ['wav', 'mp3', 'ogg', 'flac', 'm4a'].includes(ext)
          ? `<audio controls style="width:100%" src="${url}"></audio>`
          : ext==='npz' ? `<motion-preview data-id="${esc(a.id)}"></motion-preview>`
          : ext==='glb' ? `<studio-model data-id="${esc(a.id)}">Loading 3D viewer…</studio-model>`
          : `<div class="empty">${esc(ext.toUpperCase())} file</div>`;
    let tags = [];
    try { tags = JSON.parse(a.tags); } catch (_) {}
    let metaObj = {};
    try { metaObj = JSON.parse(a.metadata || '{}'); } catch (_) {}
    return `<div class="page-scroll"><div class="page-inner">
      <div class="actions between" style="margin-bottom:16px">
        <button class="btn" onclick="backFromAsset()">← Back to ${assetReturnPage === 'chat' ? 'Chat' : 'Gallery'}</button>
        <div class="flex" style="gap:6px">
          <button class="btn sm" onclick="luFeatures.stepAsset(-1)" title="Previous (Left Arrow)">← Prev</button>
          <button class="btn sm" onclick="luFeatures.stepAsset(1)" title="Next (Right Arrow)">Next →</button>
        </div>
      </div>
      <div class="grid cols2">
        <div class="panel">
          <h3>${esc(a.name)}</h3>
          <div style="text-align:center;padding:12px;background:#090a0d;border-radius:10px">${preview}</div>
          <p class="hint" style="margin-top:12px">Source: ${esc(a.source)} ${metaObj.linked ? '(linked in place — original untouched)' : ''}<br>SHA-256: <code>${esc(a.sha256.slice(0, 20))}…</code></p>
          ${bench.location(a)}${activity.buttons(a)}
          <div class="actions">
            ${downloadButtons(a)}
            <button class="btn" onclick="useAsRef('${a.id}')">Use as Ref in Chat</button>
            <button class="btn" onclick="luFeatures.restoreInChat('${a.id}')">Restore in Chat</button>
            ${['png', 'jpg', 'jpeg', 'webp'].includes(ext) ? `<button class="btn" onclick="retouchTool.open(assets.find(x=>x.id==='${a.id}'))">Retouch</button><button class="btn" onclick="animateAsset('${a.id}')">🎬 Animate</button><button class="btn" onclick="upscaleAsset('${a.id}')">⬆ 4× Upscale</button><button class="btn" onclick="make3dAsset('${a.id}')">🧊 Make 3D</button>` : ''}
            ${['mp4', 'mov', 'webm', 'mkv'].includes(ext) ? `<button class="btn primary" onclick="studioSuite.openVideoTools(assets.find(x=>x.id==='${a.id}'))">↑ Upscale / Video Tools</button><button class="btn" onclick="enhanceVideo('${a.id}','realesrgan')">⚡ RealESRGAN 4×</button><button class="btn" onclick="enhanceVideo('${a.id}','esrgan_rife')">✨ 4× → 48 FPS</button><button class="btn" onclick="enhanceVideo('${a.id}','rife')">⇄ 2× FPS (RIFE)</button>` : ''}
            ${['npz', 'bvh'].includes(ext) ? `<button class="btn" onclick="inspectMotionAsset('${a.id}')">Inspect Motion</button><button class="btn" onclick="exportFbxAsset('${a.id}')">Export FBX via Blender</button>` : ''}
            <button class="btn danger" onclick="deleteAsset('${a.id}')">Delete</button>
          </div>
          <pre id="inspectOut" style="display:none;margin-top:12px"></pre>
        </div>
        <div class="panel">
          <h3>Metadata &amp; Unreal Clearance</h3>
          <label>Name</label><input id="edName" value="${esc(a.name)}">
          <label>Kind</label><input id="edKind" value="${esc(a.kind)}">
          <label>License</label><input id="edLic" value="${esc(a.license)}">
          <label>Commercial Status</label>
          <select class="field" id="edStat">${['unknown', 'review_required', 'approved', 'restricted'].map(s => `<option ${s === a.commercial_status ? 'selected' : ''}>${s}</option>`).join('')}</select>
          <label>Tags (comma separated)</label><input id="edTags" value="${esc(tags.join(', '))}">
          <div class="actions"><button class="btn primary" onclick="saveAssetMeta('${a.id}')">Save Metadata</button></div>
        </div>
      </div>
    </div></div>`;
  }
  const kinds = [...new Set(assets.map(a => a.kind))].sort();
  return `<div class="page-scroll"><div class="page-inner">
    <div class="page-head">
      <div><h1>Gallery</h1><p>${assets.length} local assets · linked &amp; generated in one place.</p></div>
      <div class="flex">
        <button class="btn" onclick="indexExistingOutputs()">Index configured outputs folder</button>
        <button class="btn primary" onclick="$('#libUploadInput').click()">＋ Upload</button>
      </div>
    </div>
    <div class="panel">
      <div class="flex">
        <input id="galSearch" style="flex:1;min-width:200px" placeholder="Search name, tag, or source…" oninput="filterGallery()">
        <select class="field" id="galKind" style="width:auto;min-width:130px" onchange="filterGallery()"><option value="">All kinds</option>${kinds.map(k => `<option value="${esc(k)}">${esc(k)}</option>`).join('')}</select>
        <select class="field" id="galDate" style="width:auto;min-width:120px" onchange="filterGallery()"><option value="">All time</option><option value="today">Today</option><option value="7d">Last 7 days</option></select>
        <select class="field" id="galStat" style="width:auto;min-width:130px" onchange="filterGallery()"><option value="">All statuses</option>${['unknown', 'review_required', 'approved', 'restricted'].map(s => `<option value="${s}">${s}</option>`).join('')}</select>
      </div>
    </div>
    <div id="galGrid">${galleryHtml(assets)}</div>
  </div></div>`;
}

function filterGallery() {
  const q = ($('#galSearch')?.value || '').toLowerCase();
  const k = $('#galKind')?.value || '';
  const s = $('#galStat')?.value || '';
  const d = $('#galDate')?.value || '';
  const cutoff = d === 'today' ? Date.now() - 86400e3 : d === '7d' ? Date.now() - 7 * 86400e3 : 0;
  const list = assets.filter(a =>
    (!q || a.name.toLowerCase().includes(q) || a.tags.toLowerCase().includes(q) || (a.source || '').toLowerCase().includes(q) || (a.metadata || '').toLowerCase().includes(q)) &&
    (!k || a.kind === k) &&
    (!s || a.commercial_status === s) &&
    (!cutoff || Date.parse(a.created || 0) >= cutoff)
  );
  $('#galGrid').innerHTML = galleryHtml(list);
}

$('#libUploadInput').onchange = async e => {
  for (const f of e.target.files) {
    const form = new FormData();
    form.append('file', f);
    try {
      const r = await fetch('/api/upload', { method: 'POST', headers: studioAuthHeaders(), body: form, credentials: 'same-origin' });
      const data = await r.json();
      if (!r.ok) throw Error(data.detail);
      toast(`Imported ${f.name}`);
    } catch (err) { toast(err.message); }
  }
  e.target.value = '';
  refreshAll();
};

function useAsRef(aid) {
  const a = assets.find(x => x.id === aid);
  if (a) { clearDraftFiles(); pendingFiles = [{asset:a,name:a.name}]; go('chat'); toast(`Attached ${a.name} as reference`); }
}

async function inspectMotionAsset(aid) {
  try {
    const d = await api(`assets/${aid}/inspect`);
    const el = $('#inspectOut');
    if (el) { el.style.display = 'block'; el.textContent = JSON.stringify(d, (k, v) => k === 'points' ? `<${v.length} frames>` : v, 2); }
  } catch (e) { toast(e.message); }
}

async function saveAssetMeta(aid) {
  try {
    await api(`assets/${aid}`, 'PATCH', {
      name: $('#edName').value,
      kind: $('#edKind').value,
      license: $('#edLic').value,
      commercial_status: $('#edStat').value,
      tags: $('#edTags').value.split(',').map(x => x.trim()).filter(Boolean),
    });
    toast('Saved');
    await refreshAll();
  } catch (e) { toast(e.message); }
}

async function deleteAsset(aid) {
  if (!confirm('Remove this asset from Atelier AI? (Linked external files in configured outputs folder are never deleted.)')) return;
  try {
    await api(`assets/${aid}`, 'DELETE');
    selectedAssetId = null;
    toast('Removed');
    refreshAll();
  } catch (e) { toast(e.message); }
}

async function indexExistingOutputs() {
  try {
    const r = await api('bridge/index-outputs', 'POST', {});
    toast(`Indexed ${r.added} new files (${r.duplicates_skipped} already present) — zero disk copies made.`);
    refreshAll();
  } catch (e) { toast(e.message); }
}

// ---------- Characters (Merged Character Studio DNA) ----------
function charactersView() {
  const csFound = localScan?.character_studio_found;
  return `<div class="page-scroll"><div class="page-inner">
    <div class="page-head">
      <div><h1>Characters</h1><p>Character DNA profiles imported from Character Studio — mention a name in Chat and its LoRAs auto-apply.</p></div>
      <div class="flex">
        <button class="btn primary" onclick="editIdentity()">New identity</button>
        ${csFound ? `<button class="btn primary" onclick="importCSProfiles()">⬇ Import Character Studio Profiles</button>` : ''}
        <button class="btn" onclick="indexExistingOutputs()">Link configured outputs folder (${localScan?.outputs_count ?? 0})</button>
      </div>
    </div>
    <div class="grid cols2">
      ${profiles.map(p => {
        const pl = p.payload || {};
        const loras = pl.loras || [];
        return `<div class="panel">
          <div class="flex between"><h3>♙ ${esc(p.name)}</h3>${chip(p.id, 'accent')}</div>
          <div class="face-strip">${(pl.face_refs || []).map(id=>'<img src="/api/assets/'+encodeURIComponent(id)+'/file" alt="Face reference">').join('')}</div>
          <p><b>Identity:</b> ${esc(pl.identity || '—')}</p>
          <p><b>Costume:</b> ${esc(pl.costume || '—')}</p>
          <div class="chip-row" style="margin-top:8px">${loras.map(l => chip(`${l.role || 'lora'}: ${l.filename}`)).join('') || chip('No LoRAs')}</div>
          <div class="char-sliders">
            <label>Identity LoRA strength: <b id="idv_${esc(p.id)}">${Number(pl.identity_strength ?? 0.72).toFixed(2)}</b></label>
            <input type="range" min="0.2" max="1.0" step="0.02" value="${Number(pl.identity_strength ?? 0.72)}" oninput="$('#idv_${esc(p.id)}').textContent=Number(this.value).toFixed(2)" onchange="updateCharStrength('${esc(p.id)}','identity_strength',Number(this.value))">
            <label>Costume strength: <b id="cov_${esc(p.id)}">${Number(pl.costume_strength ?? 0.60).toFixed(2)}</b></label>
            <input type="range" min="0.0" max="1.0" step="0.02" value="${Number(pl.costume_strength ?? 0.60)}" oninput="$('#cov_${esc(p.id)}').textContent=Number(this.value).toFixed(2)" onchange="updateCharStrength('${esc(p.id)}','costume_strength',Number(this.value))">
          </div>
          <div class="actions">
            <button class="btn primary sm" onclick="chatWithChar('${p.id}')">✦ Generate in Chat</button>
            <button class="btn sm" onclick="editIdentity('${p.id}')">Edit identity</button>
            <button class="btn sm" onclick="testCharPortrait('${p.id}')">Test Portrait</button>
            <button class="btn sm danger" onclick="deleteProfile('${p.id}')">Delete</button>
          </div>
        </div>`;
      }).join('') || '<div class="empty">No Character DNA profiles yet. Click <b>Import Character Studio Profiles</b> above or add one below.</div>'}
    </div>
    <div class="panel" style="margin-top:16px">
      <h3>Add / Update Character Profile</h3>
      <div class="row2">
        <div><label>Profile ID</label><input id="pfId" placeholder="hero_01"></div>
        <div><label>Display Name</label><input id="pfName" placeholder="Character name"></div>
      </div>
      <label>Identity description</label><textarea class="field" id="pfIdent"></textarea>
      <label>Costume description</label><textarea class="field" id="pfCost"></textarea>
      <div class="row2">
        <div><label>Identity LoRA filename (optional)</label><input id="pfLora" placeholder="Identity_SDXL.safetensors"></div>
        <div><label>Trigger word (optional)</label><input id="pfTrig" placeholder="bai"></div>
      </div>
      <div class="actions"><button class="btn primary" onclick="saveNewProfile()">Save Character</button></div>
    </div>
  </div></div>`;
}

async function importCSProfiles() {
  try {
    const r = await api('bridge/import-profiles', 'POST', {});
    toast(`Imported ${r.count} profile(s): ${r.imported.join(', ')}`);
    refreshAll();
  } catch (e) { toast(e.message); }
}

function chatWithChar(pid) {
  composerCkpt = '';
  composerProfile = pid;
  composerMode = 'character';
  go('chat');
}

async function updateCharStrength(pid, field, val) {
  const p = profiles.find(x => x.id === pid);
  if (!p) return;
  const payload = { ...(p.payload || {}), [field]: val };
  try {
    await api('profiles', 'POST', { id: p.id, name: p.name, payload });
    p.payload = payload;
    toast(`Updated ${p.name} ${field.replace('_', ' ')} to ${val.toFixed(2)}`);
  } catch (e) { toast(e.message); }
}

async function testCharPortrait(pid) {
  const p = profiles.find(x => x.id === pid);
  if (!p) return;
  await newChat();
  chatWithChar(pid);
  const inp = $('#composerInput');
  if (inp) {
    inp.value = `portrait of ${p.name}, neutral studio lighting, clean sharp face, looking at camera`;
    sendChat();
  }
}

async function saveNewProfile() {
  const id = $('#pfId').value.trim(), name = $('#pfName').value.trim();
  if (!id || !name) return toast('Enter ID and name');
  const loras = $('#pfLora').value.trim()
    ? [{ role: 'identity', filename: $('#pfLora').value.trim(), strength_model: 0.9, strength_clip: 0.9, enabled: true, trigger: $('#pfTrig').value.trim() }]
    : [];
  try {
    const old = profiles.find(p=>p.id===id.toLowerCase().replace(/[^\p{L}\p{N}_-]/gu,'_').replace(/^_+|_+$/g,''))?.payload || {};
    await api('profiles', 'POST', { id, name, payload: { ...old, name, identity: $('#pfIdent').value.trim(), costume: $('#pfCost').value.trim(), loras } });
    toast('Character saved');
    refreshAll();
  } catch (e) { toast(e.message); }
}

async function deleteProfile(pid) {
  if (!confirm(`Delete character profile "${pid}"?`)) return;
  try {
    await api(`profiles/${pid}`, 'DELETE');
    if (composerProfile === pid) composerProfile = '';
    refreshAll();
  } catch (e) { toast(e.message); }
}

// ---------- Tools & Models ----------
function toolsView() {
  const tabs = [
    ['models', 'Models & Engines'],
    ['profiles', 'Workflow Profiles'],
    ['updates', 'Updates'],
    ['civitai', 'Civitai'],
    ['train', 'Train (LoRA)'],
    ['jobs', `Jobs (${jobs.length})`],
    ['media', 'Motion & Audio'],
    ['unreal', 'Unreal Bridge'],
    ['comfy', 'ComfyUI Advanced'],
  ];
  let body = '';
  if (toolTab === 'models') body = modelsTabHtml();
  else if (toolTab === 'profiles') body = window.luFeatures ? luFeatures.profilesTabHtml() : '<div class="panel hint">Reload Studio to load Workflow Profiles.</div>';
  else if (toolTab === 'updates') body = window.luFeatures ? luFeatures.updatesTabHtml() : '<div class="panel hint">Reload Studio to load Updates.</div>';
  else if (toolTab === 'civitai') body = window.luFeatures ? luFeatures.civitaiTabHtml() : '<div class="panel hint">Reload Studio to load Civitai browser.</div>';
  else if (toolTab === 'train') body = trainTabHtml();
  else if (toolTab === 'jobs') body = jobsTabHtml();
  else if (toolTab === 'media') body = mediaTabHtml();
  else if (toolTab === 'unreal') body = unrealTabHtml();
  else if (toolTab === 'comfy') body = comfyTabHtml();

  return `<div class="page-scroll"><div class="page-inner">
    <div class="page-head"><div><h1>Tools &amp; Models</h1><p>Manage local AI models, face-lock LoRA training, queue logs, Unreal staging, and advanced workflows.</p></div></div>
    <div class="tabs">${tabs.map(([k, l]) => `<button class="tab ${toolTab === k ? 'active' : ''}" onclick="toolTab='${k}';render()">${esc(l)}</button>`).join('')}</div>
    ${body}
  </div></div>`;
}

function trainTabHtml() {
  const ckpts = (localScan?.models?.checkpoints || []).filter(c=>!c.family||['SDXL','Unknown'].includes(c.family));
  return `<div class="grid cols2">
    <div class="panel">
      <div class="flex between"><h3>Train Character LoRA (OneTrainer)</h3><div id="otBadge">${chip('Checking…')}</div></div>
      <p class="hint">Presets tuned for 16 GB VRAM. Auto-unloads Ollama &amp; ComfyUI VRAM before starting, and saves finished LoRAs directly into <code>${esc(localScan?.model_dir || "Models")}/loras</code>.</p>
      <label>Output LoRA name</label><input id="trName" placeholder="Character_Face">
      <label>Trigger word</label><input id="trTrig" placeholder="bai_face">
      <label>Dataset folder (12–25 clear images)</label><input id="trDir" placeholder="Select a local dataset">
      <div class="actions">
        <button class="btn sm" onclick="checkTrainDataset()">Check Dataset</button>
        <button class="btn sm" onclick="autoCaptionTrain()">✨ Auto-Caption (Outfit Only)</button>
      </div>
      <div id="trDatasetInfo" class="hint" style="margin-top:8px"></div>
      <label>Training preset</label>
      <select class="field" id="trPreset" onchange="onTrainPresetChange()">
        <option value="face_lock" selected>Face Lock (Recommended — rank 16/8, keeps outfits changeable)</option>
        <option value="character_full">Character Full (Face + Outfit — rank 32/16)</option>
        <option value="fast_test">Fast Test Run (~5 min — 6 epochs)</option>
        <option value="krea2_lora">Krea 2 LoRA (16 GB native preset)</option>
      </select>
      <label>Base model</label>
      <select class="field" id="trBase">${ckpts.map(c => `<option value="${esc(c.path)}">${esc(c.stem)}</option>`).join('')}</select>
      <div class="row3">
        <div><label>Epochs</label><input id="trEpochs" type="number" min="1" max="100" value="12"></div>
        <div><label>Rank</label><input id="trRank" type="number" min="4" max="128" value="16"></div>
        <div><label>Alpha</label><input id="trAlpha" type="number" min="1" max="128" value="8"></div>
      </div>
      <div class="actions"><button class="btn primary" onclick="startLoRATraining()">▶ Start LoRA Training</button></div>
    </div>
    <div>
      <div class="panel">
        <h3>Why Old LoRAs Had Weak Faces &amp; Baked Armor</h3>
        <div class="item"><b>1. 60% clear face close-ups</b><small>Include front, 3/4, and side angles with neutral lighting. Full-body distant shots don't have enough face pixels.</small></div>
        <div class="item"><b>2. Vary outfits &amp; backgrounds</b><small>If every photo wears the same red armor, the LoRA memorizes the armor instead of her face.</small></div>
        <div class="item"><b>3. Caption outfits — NOT the face</b><small>Use <b>Auto-Caption</b> above so the trigger word learns <i>only</i> her face, letting you type "bikini" or "modern jacket" freely.</small></div>
        <div class="item"><b>4. Use rank 16/8 + lower strength</b><small>High LR / rank 64 + strength 1.0 melts anatomy. Test new LoRAs at <code>0.65–0.80</code> strength.</small></div>
      </div>
      <div class="panel">
        <h3>OneTrainer Status</h3>
        <div id="otMeta" class="hint">Loading…</div>
      </div>
    </div>
  </div>`;
}

async function loadTrainStatus() {
  try {
    trainState = await api('training/status');
    const b = $('#otBadge'), m = $('#otMeta');
    const ok = trainState.script_exists && trainState.python_exists;
    if (b) b.innerHTML = chip(ok ? 'OneTrainer Ready' : 'Not Ready', ok ? 'good' : 'bad');
    if (m) m.innerHTML = `Folder: <code>${esc(trainState.dir)}</code><br>Python: ${trainState.python_exists ? 'OK' : 'Missing'}<br>Script: ${trainState.script_exists ? 'OK' : 'Missing'}`;
  } catch (e) { toast(e.message); }
}

function onTrainPresetChange() {
  const id = $('#trPreset')?.value;
  const presets = {
    face_lock: [12, 16, 8],
    character_full: [16, 32, 16],
    fast_test: [6, 16, 8],
    krea2_lora: [10, 16, 16],
  };
  const vals = presets[id];
  if (!vals) return;
  if ($('#trEpochs')) $('#trEpochs').value = vals[0];
  if ($('#trRank')) $('#trRank').value = vals[1];
  if ($('#trAlpha')) $('#trAlpha').value = vals[2];
}

async function checkTrainDataset() {
  const dir = $('#trDir')?.value.trim();
  if (!dir) return toast('Enter a dataset folder path');
  try {
    const r = await api('training/dataset', 'POST', { dataset_dir: dir });
    $('#trDatasetInfo').innerHTML = `<b>${r.image_count} images</b> (${r.captioned_count} captioned, ${r.missing_captions} missing)` + (r.tips?.length ? '<br>' + r.tips.map(t => '• ' + esc(t)).join('<br>') : '');
  } catch (e) { toast(e.message); }
}

async function autoCaptionTrain() {
  const dir = $('#trDir')?.value.trim(), trig = $('#trTrig')?.value.trim();
  if (!dir || !trig) return toast('Enter dataset folder and trigger word');
  toast('Auto-captioning via Ollama Vision (this may take a moment)…');
  try {
    const r = await api('training/caption', 'POST', { dataset_dir: dir, trigger: trig, overwrite: false });
    toast(`Captioned ${r.written} images (${r.skipped} skipped, ${r.errors.length} errors) using ${r.model}`);
    checkTrainDataset();
  } catch (e) { toast(e.message); }
}

async function startLoRATraining() {
  const name = $('#trName')?.value.trim(), trigger = $('#trTrig')?.value.trim(), dataset_dir = $('#trDir')?.value.trim();
  if (!name || !trigger || !dataset_dir) return toast('Fill name, trigger word, and dataset folder');
  if (!confirm(`Start OneTrainer LoRA training for "${name}"?\nStudio will unload Ollama VRAM before starting.`)) return;
  try {
    await api('training/start', 'POST', {
      name, trigger, dataset_dir,
      preset: $('#trPreset').value,
      base_model: $('#trBase')?.value || '',
      epochs: Number($('#trEpochs').value),
      rank: Number($('#trRank').value),
      alpha: Number($('#trAlpha').value),
    });
    toast('Training job queued — watch live output in Jobs tab');
    go('tools', 'jobs');
  } catch (e) { toast(e.message); }
}

function modelsTabHtml() {
  const s = localScan || { counts: {}, models: {}, broken: [] };
  const comfyOn = gpuState?.comfyui?.online;
  return `
    <div class="panel">
      <div class="flex between">
        <div>
          <h3>Local AI-Studio Detection</h3>
          <p class="hint">Models: <code>${esc(s.model_dir || '—')}</code> · ComfyUI: <code>${esc(s.comfyui_dir || 'not found')}</code> · Outputs: <code>${esc(s.outputs_dir || '—')}</code> (${s.outputs_count ?? 0} files)</p>
        </div>
        <div class="flex">
          ${comfyOn ? chip('ComfyUI Online', 'good') : `<button class="btn primary sm" onclick="startComfy()">▶ Start ComfyUI</button>`}
          <button class="btn sm" onclick="refreshAll()">↻ Rescan</button>
        </div>
      </div>
      <div class="grid cols4" style="margin-top:12px">
        <div class="panel" style="margin:0"><div class="hint">Checkpoints</div><div class="stat-num">${s.counts.checkpoints ?? 0}</div></div>
        <div class="panel" style="margin:0"><div class="hint">Diffusion / Video</div><div class="stat-num">${s.counts.diffusion_models ?? 0}</div></div>
        <div class="panel" style="margin:0"><div class="hint">Audio / SFX / TTS</div><div class="stat-num">${s.counts['audio.cpp'] ?? 0}</div></div>
        <div class="panel" style="margin:0"><div class="hint">LoRAs / VAE / Up</div><div class="stat-num">${(s.counts.loras ?? 0) + (s.counts.vae ?? 0) + (s.counts.upscale_models ?? 0) + (s.counts.latent_upscale_models ?? 0)}</div></div>
      </div>
      ${s.broken?.length ? `<div class="warn-box" style="margin-top:14px"><b>⚠ Incomplete / 0-byte downloads detected in Models folder:</b><br>${s.broken.map(b => `• ${esc(b.category)}/${esc(b.name)} (${gb(b.bytes)} — ${esc(b.reason)})`).join('<br>')}</div>` : ''}
      <details style="margin-top:12px"><summary>View detected local model files</summary><pre>${esc(Object.entries(s.models || {}).filter(([, arr]) => arr.length).map(([k, arr]) => `[${k}]\n` + arr.map(f => `  ${gb(f.bytes)}  ${f.name}`).join('\n')).join('\n\n') || 'None')}</pre></details>
    </div>
    <div id="managerWrap"><p class="hint">Loading Engine Manager…</p></div>
    <div id="modelDetail"></div>
  `;
}

async function loadManager() {
  try {
    managerData = await api('manager');
    const wrap = $('#managerWrap');
    if (!wrap) return;
    wrap.innerHTML = `
      <h3 style="margin:20px 0 12px">Installed &amp; Managed Engines</h3>
      <div class="grid cols3">${managerData.engines.map(e => `
        <div class="panel" style="margin:0;display:flex;flex-direction:column;gap:8px">
          <div class="flex between"><h3>${esc(e.id.toUpperCase())}</h3>${chip(e.id === 'ace' ? (e.executable ? 'CLI Ready' : 'Missing') : (e.python_exists ? 'Ready' : 'Not Installed'), (e.id === 'ace' ? e.executable : e.python_exists) ? 'good' : '')}</div>
          <p class="hint" style="overflow-wrap:anywhere">${esc(e.executable || e.directory)}</p>
          <div class="actions" style="margin-top:auto">${e.id === 'ace'
            ? ['version', 'download_plan', 'native_setup', 'native_download', 'service_stop'].map(a => `<button class="btn sm" onclick="runEngineAction('${e.id}','${a}')">${a.replace('_', ' ')}</button>`).join('')
            : `${e.source_clone_supported ? `<button class="btn sm" onclick="runEngineAction('${e.id}','clone')">Clone</button>` : ''}${e.setup_supported ? `<button class="btn sm primary" onclick="runEngineAction('${e.id}','${e.runtime_managed ? 'repair' : 'setup'}')">${e.runtime_managed ? 'Repair' : 'Install'}</button>` : ''}${e.adapter ? `<button class="btn sm" onclick="runEngineAction('${e.id}','probe')">Probe</button>` : ''}`
          }</div>
        </div>`).join('')}
      </div>
      <h3 style="margin:24px 0 12px">Download Models from Hugging Face</h3>
      <div class="grid cols3">${managerData.models.map(m => `
        <div class="panel" style="margin:0;display:flex;flex-direction:column;gap:8px">
          <div class="hint">${esc(m.group)}</div>
          <h3>${esc(m.repo)}</h3>
          <p class="hint">${esc(m.note)}</p>
          <div class="actions" style="margin-top:auto">
            <button class="btn sm primary" onclick="inspectModel('${m.id}')">Inspect &amp; Download</button>
            <a class="btn sm" href="${esc(m.url)}" target="_blank" rel="noreferrer">Source ↗</a>
          </div>
        </div>`).join('')}
      </div>
    `;
  } catch (e) { toast(e.message); }
}

async function runEngineAction(key, action) {
  if (!confirm(`Run "${action}" for ${key.toUpperCase()}? This executes inside Atelier AI managed folders only.`)) return;
  try {
    await api('manager/action', 'POST', { key, action, confirmed: true });
    toast(`Queued ${key} ${action}`);
    go('tools', 'jobs');
  } catch (e) { toast(e.message); }
}

async function inspectModel(key) {
  const box = $('#modelDetail');
  if (!box) return;
  box.innerHTML = '<div class="panel">Fetching live Hugging Face metadata…</div>';
  selectedModelFiles = new Set();
  managerPlan = null;
  try {
    modelInfo = await api(`manager/models/${key}`);
    renderModelDetail();
  } catch (e) { box.innerHTML = `<div class="warn-box">${esc(e.message)}</div>`; }
}

function renderModelDetail() {
  if (!modelInfo || !$('#modelDetail')) return;
  const m = modelInfo;
  $('#modelDetail').innerHTML = `<div class="panel" style="margin-top:16px">
    <div class="flex between"><h3>${esc(m.repo)}</h3><div class="flex">${chip('License: ' + m.license, 'accent')}${m.gated ? chip('GATED', 'bad') : ''}</div></div>
    <p class="hint">Commit: <code>${esc(m.revision.slice(0, 12))}</code> · ${esc(m.note)}</p>
    <div class="actions"><button class="btn sm" onclick="selectSuggested()">Select suggested files</button><button class="btn sm" onclick="selectedModelFiles.clear();renderModelDetail()">Clear</button></div>
    <div class="model-files">${m.files.map((f, i) => `<label class="model-file"><input type="checkbox" ${selectedModelFiles.has(f.name) ? 'checked' : ''} ${f.bytes == null ? 'disabled' : ''} onchange="toggleModelFile(${i},this.checked)"><span>${esc(f.name)}</span><small>${gb(f.bytes)} ${f.cached ? '· cached' : ''}</small></label>`).join('')}</div>
    <div id="selSize" class="hint"></div>
    <div class="actions"><button class="btn primary sm" onclick="reviewModelPlan()">Review download</button></div>
    <div id="downloadPlan"></div>
  </div>`;
  updateSelectedSize();
}

function selectSuggested() {
  const map = {
    whisper: ['config.json', 'model.bin', 'tokenizer.json', 'vocabulary.txt'],
    kokoro: ['config.json', 'kokoro-v1_0.pth', 'voices/af_heart.pt'],
    kimodo: ['config.yaml', 'model.safetensors'],
  };
  const list = map[modelInfo.id] || [];
  if (!list.length) return toast('Pick files manually for this model.');
  selectedModelFiles = new Set(modelInfo.files.filter(f => f.bytes != null && (list.includes(f.name) || /^(LICENSE|README\.md)$/i.test(f.name))).map(f => f.name));
  renderModelDetail();
}

function toggleModelFile(i, checked) {
  const f = modelInfo.files[i];
  if (checked) selectedModelFiles.add(f.name);
  else selectedModelFiles.delete(f.name);
  managerPlan = null;
  if ($('#downloadPlan')) $('#downloadPlan').innerHTML = '';
  updateSelectedSize();
}

function updateSelectedSize() {
  const files = modelInfo.files.filter(f => selectedModelFiles.has(f.name));
  if ($('#selSize')) $('#selSize').textContent = `${files.length} selected · ${gb(files.reduce((s, f) => s + (f.bytes || 0), 0))} total`;
}

async function reviewModelPlan() {
  try {
    if (!selectedModelFiles.size) return toast('Select files first');
    const plan = await api('manager/download/plan', 'POST', { key: modelInfo.id, files: [...selectedModelFiles] });
    managerPlan = plan;
    $('#downloadPlan').innerHTML = `<div class="line"></div>
      <p>${gb(plan.download_bytes)} missing · ${gb(plan.free_bytes)} free · License: ${esc(plan.license)}</p>
      <label class="check"><input id="licOk" type="checkbox"> I approve downloading these pinned files.</label>
      <button class="btn primary sm" onclick="startModelDownload()">Start Download</button>`;
  } catch (e) { toast(e.message); }
}

async function startModelDownload() {
  if (!managerPlan || !$('#licOk')?.checked) return toast('Check approval first');
  try {
    await api('manager/download/start', 'POST', { token: managerPlan.token, confirmed: true });
    managerPlan = null;
    toast('Download queued');
    go('tools', 'jobs');
  } catch (e) { toast(e.message); }
}

function jobRowsHtml() {
  return jobs.length ? jobs.map(j => `<div class="item">
    <div class="flex between">
      <div class="flex"><b>${esc(j.engine.toUpperCase())}</b> ${chip(j.status, statusCls(j.status))}</div>
      <div class="flex">
        <button class="btn sm" onclick="activity.link('${j.id}')">View in Chat</button>
        <button class="btn sm" onclick="viewLog('${j.id}')">Log</button>
        ${!['queued', 'running', 'cancel_requested', 'model_download', 'engine_setup'].includes(j.engine) && !['queued', 'running', 'cancel_requested'].includes(j.status) ? `<button class="btn sm" onclick="retryJob('${j.id}')">↻ Retry</button>` : ''}
        ${['queued', 'running'].includes(j.status) ? `<button class="btn sm danger" onclick="cancelJob('${j.id}')">Cancel</button>` : `<button class="btn sm" onclick="deleteJob('${j.id}')">Delete</button>`}
      </div>
    </div>
    <small>${esc(j.created)} · ${esc(j.id)}</small>
    ${j.error ? `<small style="color:var(--bad)">${esc(j.error)}</small>` : ''}
  </div>`).join('') : '<p class="hint">No jobs yet.</p>';
}

async function enhanceVideo(aid, mode = 'rife') {
  try {
    await api(`assets/${encodeURIComponent(aid)}/enhance-video`, 'POST', { mode });
    const labels = { lanczos: 'FFmpeg upscale', realesrgan: 'RealESRGAN 4× upscale', esrgan_rife: '4× Upscale → 48 FPS', pid: 'ComfyUI-PiD 4K upscale', rife: '2× FPS (RIFE)' };
    toast(`Queued ${labels[mode] || mode}`);
    go('tools', 'jobs');
  } catch (e) { toast(e.message || 'Video enhancement failed'); }
}

function jobsTabHtml() {
  return `${window.luFeatures ? luFeatures.seedHuntCardHtml() : ''}
  <div class="panel" id="jobListPanel">${jobRowsHtml()}</div>
  <div class="panel"><h3>Output Log</h3><pre id="jobLog">Select a job to inspect logs.</pre></div>`;
}

async function viewLog(id, openModal = true) {
  activeJobLog = id;
  const modal = $('#logModal');
  const mPre = $('#logModalPre');
  const mTitle = $('#logModalTitle');
  if (openModal && modal && mPre) {
    modal.classList.add('open');
    mPre.textContent = 'Loading log…';
    if (mTitle) mTitle.textContent = `Job Log · ${String(id).slice(0, 8)}`;
  }
  try {
    const r = await api(`jobs/${id}/log`);
    const text = r.log || `No output yet (${r.status})`;
    const el = $('#jobLog');
    if (el) {
      el.dataset.lock = id;
      el.textContent = text;

    }
    if (mPre && (openModal || modal?.classList.contains('open'))) {
      const follow = openModal || mPre.scrollHeight - mPre.clientHeight - mPre.scrollTop < 12;
      if (mPre.textContent !== text) mPre.textContent = text;
      if (mTitle) mTitle.textContent = `Job Log · ${String(id).slice(0, 8)} (${r.status})`;
      if (follow) mPre.scrollTop = mPre.scrollHeight;
    }
  } catch (e) {
    if (mPre && openModal) mPre.textContent = `Could not load log: ${e.message}`;
    toast(e.message);
  }
}

async function cancelJob(id) {
  try { await api(`jobs/${id}/cancel`, 'POST', {}); toast('Cancel requested'); pollTick(); } catch (e) { toast(e.message); }
}
async function retryJob(id) {
  try { await api(`jobs/${id}/retry`, 'POST', {}); toast('Job re-queued'); pollTick(); } catch (e) { toast(e.message); }
}
async function deleteJob(id) {
  try { await api(`jobs/${id}`, 'DELETE'); if (activeJobLog === id) activeJobLog = null; toast('Deleted'); pollTick(); } catch (e) { toast(e.message); }
}

function mediaTabHtml() {
  const audioAssets = assets.filter(a => /\.(wav|mp3|flac|ogg|m4a)$/i.test(a.stored_path));
  const motionAssets = assets.filter(a => /\.(npz|bvh)$/i.test(a.stored_path));
  return `<div class="grid cols2">
    <div class="panel">
      <h3>Motion Viewer (NPZ / BVH)</h3>
      <div class="viewer"><canvas id="motionCanvas"></canvas></div>
      <div class="actions">
        <button class="btn sm" onclick="toggleMotion()">▶ / ❚❚</button>
        <input type="range" id="motionFrame" min="0" max="100" value="0" style="max-width:160px" oninput="frameIndex=Number(this.value);drawMotion()">
        ${['XZ', 'XY', 'YZ'].map(ax => `<button class="btn sm ${motionAxis === ax ? 'primary' : ''}" onclick="motionAxis='${ax}';render()">${ax}</button>`).join('')}
      </div>
      <select class="field" id="motionSelect" style="margin-top:10px"><option value="">Select NPZ or BVH</option>${motionAssets.map(a => `<option value="${a.id}">${esc(a.name)}</option>`).join('')}</select>
      <div class="actions"><button class="btn sm" onclick="loadMotion()">Load Motion</button></div>
    </div>
    <div class="panel">
      <h3>Music Editor &amp; Loop Preview</h3>
      <select class="field" id="musAsset" onchange="const p=$('#musLoop');if(p&&this.value)p.src='/api/assets/'+this.value+'/file'"><option value="">Choose audio</option>${audioAssets.map(a => `<option value="${a.id}">${esc(a.name)}</option>`).join('')}</select>
      <div class="flex" style="margin:10px 0">
        <audio id="musLoop" controls loop style="flex:1"></audio>
        <label class="check" style="margin:0"><input type="checkbox" checked onchange="const p=$('#musLoop');if(p)p.loop=this.checked"> 🔁 Loop</label>
      </div>
      <div class="row2">
        <div><label>Start (s)</label><input id="mStart" type="number" step="0.1" value="0"></div>
        <div><label>Duration (s)</label><input id="mDur" type="number" step="0.1" value="30"></div>
      </div>
      <div class="row3">
        <div><label>Gain (dB)</label><input id="mGain" type="number" step="0.5" value="0"></div>
        <div><label>Fade In</label><input id="mFi" type="number" step="0.1" value="0"></div>
        <div><label>Fade Out</label><input id="mFo" type="number" step="0.1" value="0"></div>
      </div>
      <div class="actions"><button class="btn primary sm" onclick="runMusicEdit()">Export Edited Copy</button></div>
    </div>
  </div>`;
}

async function loadMotion() {
  const id = $('#motionSelect')?.value;
  if (!id) return;
  try {
    selectedMotion = await api(`assets/${id}/inspect`);
    frameIndex = 0;
    $('#motionFrame').max = Math.max(0, (selectedMotion.points?.length || 1) - 1);
    drawMotion();
  } catch (e) { toast(e.message); }
}
function toggleMotion() {
  if (!selectedMotion?.points?.length) return toast('Load an NPZ motion file first');
  motionPlay = !motionPlay;
  clearInterval(motionTimer);
  if (motionPlay) motionTimer = setInterval(() => {
    if (page !== 'tools' || toolTab !== 'media' || !selectedMotion?.points) { stopMotion(); return; }
    frameIndex = (frameIndex + 1) % selectedMotion.points.length;
    drawMotion();
  }, 100);
}
function drawMotion() {
  const c = $('#motionCanvas');
  if (!c) return;
  const w = c.clientWidth, h = c.clientHeight;
  c.width = w * devicePixelRatio; c.height = h * devicePixelRatio;
  const ctx = c.getContext('2d');
  ctx.scale(devicePixelRatio, devicePixelRatio);
  ctx.fillStyle = '#090a0d'; ctx.fillRect(0, 0, w, h);
  if (!selectedMotion?.points?.length) { ctx.fillStyle = '#666'; ctx.textAlign = 'center'; ctx.fillText('Load an NPZ motion to preview', w / 2, h / 2); return; }
  const pts = selectedMotion.points[frameIndex] || [];
  const fin = pts.filter(p => p.every(Number.isFinite));
  if (!fin.length) return;
  const [ai, bi] = motionAxis === 'XY' ? [0, 1] : motionAxis === 'YZ' ? [2, 1] : [0, 2];
  const xs = fin.map(p => p[ai]), ys = fin.map(p => p[bi]);
  const xmin = Math.min(...xs), xmax = Math.max(...xs), ymin = Math.min(...ys), ymax = Math.max(...ys);
  const scale = Math.min((w - 60) / Math.max(0.1, xmax - xmin), (h - 60) / Math.max(0.1, ymax - ymin));
  const proj = p => [(p[ai] - (xmin + xmax) / 2) * scale + w / 2, h / 2 - (p[bi] - (ymin + ymax) / 2) * scale];
  ctx.strokeStyle = '#e59164'; ctx.lineWidth = 2;
  for (let i = 1; i < pts.length; i++) {
    const a = proj(pts[i - 1]), b = proj(pts[i]);
    if (Math.hypot(a[0] - b[0], a[1] - b[1]) < Math.min(w, h) * 0.4) { ctx.beginPath(); ctx.moveTo(...a); ctx.lineTo(...b); ctx.stroke(); }
  }
  ctx.fillStyle = '#f3c1a2';
  for (const p of pts) { const xy = proj(p); ctx.beginPath(); ctx.arc(...xy, 3, 0, Math.PI * 2); ctx.fill(); }
}

async function runMusicEdit() {
  try {
    await api('music/edit', 'POST', {
      asset_id: $('#musAsset').value,
      start: Number($('#mStart').value),
      duration: Number($('#mDur').value),
      gain: Number($('#mGain').value),
      fade_in: Number($('#mFi').value),
      fade_out: Number($('#mFo').value),
      format: 'wav',
    });
    toast('Edited copy saved to Gallery');
    refreshAll();
  } catch (e) { toast(e.message); }
}

function unrealTabHtml() {
  const approved = assets.filter(a => a.commercial_status === 'approved');
  const packsHtml = uePacks.length
    ? uePacks.map(pk => `<div class="item flex between">
        <div><b>${esc(pk.id)}</b><small>${esc(pk.destination || '/Game')} · ${pk.asset_count} assets<br><code>${esc(pk.directory)}</code></small></div>
        <button class="btn sm danger" onclick="deleteUEPack('${esc(pk.id)}')">Delete</button>
      </div>`).join('')
    : '<p class="hint">No staged packs yet.</p>';
  return `${enginePanel()}<div class="grid cols2">
    <div class="panel">
      <h3>Stage Approved Assets for Unreal Engine</h3>
      <p class="hint">Creates a safe staging folder with <code>manifest.json</code> and <code>unreal_import.py</code>. Never modifies your live UE project.</p>
      <label>Unreal destination path</label><input id="ueDest" value="/Game/IbrahimsStudio/Incoming">
      <label>Approved assets (${approved.length})</label>
      <div style="max-height:260px;overflow:auto">${approved.map(a => `<label class="check"><input type="checkbox" class="ueCk" value="${a.id}">${esc(a.name)}</label>`).join('') || '<p class="hint">No assets approved yet. Open any asset in Gallery and set status to <code>approved</code>.</p>'}</div>
      <div class="actions"><button class="btn primary" onclick="stageUE()">Create Staging Package</button></div>
      <pre id="ueOut" style="display:none;margin-top:12px"></pre>
    </div>
    <div class="panel">
      <div class="flex between"><h3>Staged UE Packs (${uePacks.length})</h3><button class="btn sm" onclick="loadUEPacks()">↻</button></div>
      ${packsHtml}
    </div>
  </div>`;
}

async function loadUEPacks() {
  try {
    const incoming=await api('unreal/packs');
    if(JSON.stringify(incoming)===JSON.stringify(uePacks))return;
    uePacks = incoming;
    if (page === 'tools' && toolTab === 'unreal') render();
  } catch (_) {}
}

async function deleteUEPack(id) {
  if (!confirm(`Delete staged pack ${id}? (Originals stay untouched.)`)) return;
  try {
    await api(`unreal/packs/${id}`, 'DELETE');
    toast(`Deleted pack ${id}`);
    loadUEPacks();
  } catch (e) { toast(e.message); }
}

async function packCurrentChatUE() {
  if (!activeChatId) return toast('Open a chat first');
  const includeDrafts = confirm('Include unapproved draft assets from this chat? (OK = include drafts, Cancel = approved only)');
  try {
    const d = await api(`unreal/pack-chat/${activeChatId}`, 'POST', { destination: '/Game/IbrahimsStudio/Incoming', include_unapproved: includeDrafts });
    toast(`Packed ${d.asset_count} asset(s) into ${d.id}`);
  } catch (e) { toast(e.message); }
}

async function stageUE() {
  const ids = [...document.querySelectorAll('.ueCk:checked')].map(x => x.value);
  if (!ids.length) return toast('Select approved assets');
  try {
    const d = await api('unreal/stage', 'POST', { asset_ids: ids, destination: $('#ueDest').value });
    const el = $('#ueOut');
    if (el) { el.style.display = 'block'; el.textContent = JSON.stringify(d, null, 2); }
    toast('Staging package created');
  } catch (e) { toast(e.message); }
}

function comfyTabHtml() {
  return `<div class="panel">
    <div class="flex between"><h3>Advanced ComfyUI API Workflow (Optional)</h3><div class="flex"><button class="btn sm" onclick="loadStarterWf()">Load SDXL Starter</button><button class="btn sm" onclick="$('#comfyJsonInput').click()">Import JSON</button><button class="btn sm" onclick="validateWf()">Validate</button></div></div>
    <p class="hint">You don't need this for normal Chat generation — it's here if you want to run custom Wan 2.2, LTX, or ControlNet API JSON workflows.</p>
    <textarea class="field code" id="comfyJson" oninput="comfyWfText=this.value" placeholder="Paste ComfyUI API-format JSON…">${esc(comfyWfText)}</textarea>
    <div class="actions"><button class="btn primary sm" onclick="runRawComfy()">Queue Workflow</button></div>
    <pre id="comfyVal" style="display:none;margin-top:10px"></pre>
  </div>`;
}

async function loadStarterWf() {
  const r = await api('comfyui/template');
  comfyWfText = JSON.stringify(r.workflow, null, 2);
  if ($('#comfyJson')) $('#comfyJson').value = comfyWfText;
}
$('#comfyJsonInput').onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  comfyWfText = await f.text();
  if ($('#comfyJson')) $('#comfyJson').value = comfyWfText;
  e.target.value = '';
};
async function validateWf() {
  try {
    const r = await api('comfyui/validate', 'POST', { workflow: $('#comfyJson').value });
    const el = $('#comfyVal'); el.style.display = 'block'; el.textContent = JSON.stringify(r, null, 2);
  } catch (e) { toast(e.message); }
}
async function runRawComfy() {
  try {
    const wf = JSON.parse($('#comfyJson').value);
    await api('jobs', 'POST', { engine: 'comfyui', payload: { workflow: wf, params: {} } });
    toast('Workflow queued');
    go('tools', 'jobs');
  } catch (e) { toast(e.message); }
}

// ---------- Settings ----------
function downloadButtons(a) {
  if (!a) return '';
  const desktop = window.pywebview?.api?.save_asset;
  if (!desktop) return `<a class="btn sm" href="/api/assets/${a.id}/file?download=true" download="${esc(a.name)}">Download</a>`;
  return `<button class="btn sm" onclick="saveResult('${a.id}',true)">Save as…</button>
    ${cfg.download_dir ? `<button class="btn sm" title="${esc(cfg.download_dir)}" onclick="saveResult('${a.id}',false)">Download</button>` : ''}`;
}

async function saveResult(id, ask) {
  try {
    const target = await window.pywebview.api.save_asset(id, ask);
    if (target) toast('Saved to ' + target);
  } catch (e) { toast('Could not save file. ' + e.message); }
}

async function pickDownloads() {
  try {
    const dir = await window.pywebview.api.choose_folder();
    if (dir) {
      await api('settings', 'PATCH', { download_dir: dir });
      cfg.download_dir = dir;
      $('#downloadFolder').value = dir;
      toast('Download folder saved');
    }
  } catch (e) { toast(e.message); }
}

function modelSetup() {
  const models=localScan?.models||{};
  const names=compatibleNames(models.checkpoints||[]);
  return `<section class="panel wb-setup">
    <h3>Set up this PC</h3>
    <p class="hint">Use either local service or both. Studio connects to existing installations. No model downloads are required for setup.</p>
    <div class="grid cols2">
    ${[['comfyui_url','ComfyUI URL','http://127.0.0.1:8188'],['ollama_url','Ollama URL','http://127.0.0.1:11434'],
      ['comfyui_dir','ComfyUI installation (optional)','Choose the portable or application folder'],
      ['model_dir','Models root (optional)','Folder containing checkpoints, loras, vae…']].map(([k,label,ph])=>
      `<div><label for="setup_${k}">${label}</label><div class="wb-row"><input class="field" id="setup_${k}" data-set="${k}" value="${esc(cfg[k])}" placeholder="${ph}">
      ${k.endsWith('_dir')&&window.pywebview?.api?.choose_folder?`<button class="btn sm" onclick="setupBrowse('${k}')">Browse</button>`:''}</div></div>`).join('')}
    </div>
    <button class="btn" onclick="detectServices(this)">Save connections &amp; scan</button>
    <p id="setupReport" role="status">${esc(localScan?.model_dir)} · ${names.length} local checkpoints</p>
    <div class="grid cols2"><label>Default SDXL checkpoint
    <select class="field" data-set="default_checkpoint" id="setup_default_checkpoint">${setupChoices(names,cfg.default_checkpoint)}</select></label>
    <label>Default Ollama chat model
    <select class="field" data-set="default_chat_model" id="setup_default_chat_model">${setupChoices([],cfg.default_chat_model)}</select></label></div>
    <p class="hint">Leave Auto for Studio routing. Match the checkpoint to SDXL. ComfyUI must also have access to your weights. Other architectures can use Workshop API workflows.</p>
    <div class="wb-row"><button class="btn primary" onclick="finishSetup()">Save model setup</button>
    <button class="btn" onclick="inspectCompatibility()">Check hardware &amp; models</button></div>
    <div id="compatReport" aria-live="polite"></div>
  </section>`;
}
function setupChoices(list,selected) {
  return '<option value="">Auto</option>'+[...new Set([selected,...list].filter(Boolean))].map(x=>
    `<option value="${esc(x)}" ${selected===x?'selected':''}>${esc(x)}</option>`).join('');
}
async function setupBrowse(key) {
  try {
    const folder=await window.pywebview.api.choose_folder();
    if(folder) $('#setup_'+key).value=folder;
  } catch(e){toast(e.message);}
}
async function saveConnections(includeModels) {
  const patch={};
  for(const el of document.querySelectorAll('.wb-setup [data-set]')) {
    if(includeModels||el.tagName==='INPUT') patch[el.dataset.set]=el.value.trim();
  }
  if(includeModels) patch.setup_complete='yes';
  await api('settings','PATCH',patch);
  Object.assign(cfg,patch);
}
async function detectServices(btn) {
  btn.disabled=true;
  try {
    await saveConnections(false);
    const [c,o,s]=await Promise.all([api('comfyui/checkpoints'),api('ollama/models'),api('local-models')]);
    localScan=s;
    if(!btn.isConnected)return;
    const checkpoints=compatibleNames(s.models.checkpoints,c.online?c.checkpoints:null);
    const chats=o.models.map(m=>m.name);
    const ck=$('#setup_default_checkpoint'), chat=$('#setup_default_chat_model');
    ck.innerHTML=setupChoices(checkpoints,ck.value);
    chat.innerHTML=setupChoices(chats,chat.value);
    $('#setupReport').textContent=[
      c.online?'ComfyUI · '+checkpoints.length+' checkpoints':'ComfyUI offline · showing local files',
      o.online?'Ollama · '+chats.length+' models':'Ollama offline',
      s.exists?s.model_dir:'Models folder missing — '+s.model_dir,
      s.broken.length+' incomplete files',
      ck.value&&!checkpoints.includes(ck.value)?'Saved checkpoint unavailable':'',
      chat.value&&!chats.includes(chat.value)?'Saved chat model unavailable':''
    ].filter(Boolean).join(' / ');
  } catch(e){toast(e.message);} finally {btn.disabled=false;}
}
async function finishSetup() {
  try {
    await saveConnections(true);
    toast('Model setup saved');
    if(page==='home') await refreshAll();
  } catch(e){toast(e.message);}
}

function settingsView() {
  const fields = [
    ['output_dir', 'Outputs folder override', 'Auto-detected'],
    ['unreal_editor', 'Unreal Editor executable', 'Optional'],
    ['unreal_project', 'Unreal .uproject file', 'Optional'],
    ['ace_exe', 'Audio engine executable', 'Optional'],
    ['onetrainer_dir', 'LoRA trainer folder', 'Optional'],
    ['engine_root', 'Managed engines folder', 'Optional'],
    ['hub_cache_dir', 'Model cache folder', 'Optional'],
  ];
  const g = diag.gpu?.[0];
  return `<div class="page-scroll"><div class="page-inner">
    <div class="page-head"><div><h1>Settings</h1><p>Local paths, GPU memory guardrails, and workstation diagnostics.</p></div><div class="flex" style="gap:6px;flex-wrap:wrap"><button class="btn sm" onclick="studioPro.openBackups()">💾 Backups</button><button class="btn sm" onclick="studioPro.openAudit()">🧹 Audit Assets</button><button class="btn sm" onclick="studioNext.batchAutoTag()">✦ Auto-Tag (5)</button><button class="btn sm" onclick="studioNext.purgeHandoffs()">Purge Old Handoffs</button><button class="btn sm" onclick="studioPro.openShortcuts()">? Shortcuts</button><button class="btn primary sm" onclick="studioUX.runSelfCheck()">🩺 Run Self-Check</button></div></div>
    ${modelSetup()}
    <div class="grid cols2">
      <div class="panel">
        ${window.pywebview?.api?.choose_folder ? `<h3>Downloads</h3>
        <label for="downloadFolder">Default folder</label>
        <input id="downloadFolder" data-set="download_dir" value="${esc(cfg.download_dir || '')}" placeholder="Ask where to save each time">
        <button class="btn sm" onclick="pickDownloads()">Choose folder…</button>
        <p class="hint">Download saves a copy here. Save as… lets you choose a different location each time.</p>` : ''}
        <h3>GPU memory Guardrails</h3>
        <label>VRAM budget (GB)</label><input data-set="vram_budget_gb" type="number" min="1" max="128" placeholder="Auto ${esc(diag.automatic?.budget||'when detected')}" value="${esc(cfg.vram_budget_gb ?? '')}">
        <label><input type="checkbox" data-bool="adaptive_images" ${cfg.adaptive_images!==false?'checked':''}> Adapt SDXL resolution to memory</label>
        <label class="check"><input data-bool="auto_unload_ollama" type="checkbox" ${cfg.auto_unload_ollama !== false ? 'checked' : ''}> Auto-unload Ollama before GPU-heavy jobs</label>
        <label class="check"><input data-bool="auto_free_comfyui" type="checkbox" ${cfg.auto_free_comfyui === true ? 'checked' : ''}> Ask idle ComfyUI to free VRAM before non-ComfyUI jobs</label>
        <div class="line"></div>
        <h3>Remote &amp; Mobile Access (LAN / VPN / Any URL)</h3>
        <p class="hint">Works over home Wi-Fi/LAN, any VPN (Tailscale, WireGuard, ZeroTier), or reverse proxy. Keep disabled for local-only use. Standalone mobile clients can connect straight to any Ollama + ComfyUI endpoint — no PC Studio window needed.</p>
        ${(window.StudioNative && typeof window.StudioNative.openConnectionSettings === 'function') ? `<div class="actions" style="margin:6px 0 10px"><button class="btn primary sm" onclick="window.StudioNative.openConnectionSettings()">⚙ Connection Setup</button></div>` : ''}
        <label class="check"><input data-bool="remote_mode" type="checkbox" ${cfg.remote_mode === true ? 'checked' : ''}> Enable Remote Access (<code>/mobile</code> + standalone clients)</label>
        <label>Access PIN (required for remote connections)</label><input data-set="remote_pin" type="password" value="" placeholder="${cfg.remote_pin_set ? 'PIN is set (leave blank to keep)' : 'Set a strong PIN'}">
        <div class="row2">
          <div><label>Wake-on-LAN MAC (optional)</label><input data-set="wol_mac" value="${esc(cfg.wol_mac || '')}" placeholder="AA:BB:CC:DD:EE:FF"></div>
          <div><label>Broadcast IP</label><input data-set="wol_broadcast" value="${esc(cfg.wol_broadcast || '255.255.255.255')}" placeholder="255.255.255.255"></div>
        </div>
        <div id="remoteEndpointsBox" style="margin-top:8px">${window.luFeatures ? luFeatures.remoteEndpointsHtml() : ''}</div>
        <div class="line"></div>
        <h3>Appearance, LLM Backend &amp; Civitai</h3>
        <div class="actions" style="margin-bottom:10px"><button class="btn sm" onclick="luFeatures.toggleTheme()">Toggle Dark / Light Theme</button></div>
        <div class="row2">
          <div>
            <label>Chat LLM Backend</label>
            <select data-set="llm_backend">
              <option value="ollama" ${(cfg.llm_backend||'ollama')==='ollama'?'selected':''}>Ollama (default)</option>
              <option value="openai_compat" ${cfg.llm_backend==='openai_compat'?'selected':''}>OpenAI-compatible (LM Studio / llama.cpp / vLLM)</option>
            </select>
          </div>
          <div>
            <label>Local OpenAI-compat URL</label>
            <input data-set="openai_base_url" value="${esc(cfg.openai_base_url || '')}" placeholder="http://127.0.0.1:1234/v1">
          </div>
        </div>
        <label>Civitai API Key (optional, for gated downloads)</label>
        <input data-set="civitai_api_key" type="password" value="" placeholder="${cfg.civitai_api_key_set ? 'API key is set (leave blank to keep)' : 'Optional Civitai key'}">
        <div class="line"></div>
        <h3>Dynamic Paths &amp; Endpoints</h3>
        <div id="dynamicPathsEndpointsBox">${window.luFeatures ? luFeatures.dynamicConfigHtml() : ''}</div>
        <details style="margin-top:12px">
          <summary class="hint" style="cursor:pointer">Single-tool path overrides (optional)</summary>
          <div style="margin-top:8px">
            ${fields.map(([k, l, ph]) => `<label>${l}</label><input data-set="${k}" value="${esc(cfg[k] || '')}" placeholder="${esc(ph)}">`).join('')}
          </div>
        </details>
        <div class="actions"><button class="btn primary" onclick="saveSettings()">Save Settings</button></div>
      </div>
      <div>
        <div class="panel">
          <h3>Workstation</h3>
          <div class="item"><b>GPU</b><small>${g ? `${esc(g.name)} · ${g.used_mb}/${g.total_mb} MB (${g.free_mb} free) · Compute ${esc(g.compute_cap)} · Driver ${esc(g.driver_version)}` : 'Not detected'}</small></div>
          <div class="item"><b>RAM</b><small>${diag.ram_used_gb} / ${diag.ram_total_gb} GB</small></div>
          <div class="item"><b>Data Directory</b><small>${esc(diag.storage)}</small></div>
          <div class="line"></div>
          <pre>${esc(JSON.stringify(diag.tools, null, 2))}</pre>
        </div>
      </div>
    </div>
  </div></div>`;
}

async function saveSettings() {
  const patch = {};
  document.querySelectorAll('[data-set]').forEach(el => {
    const k = el.dataset.set;
    if (k === 'remote_pin' && !el.value.trim()) return;
    if (k === 'civitai_api_key' && !el.value.trim()) return;
    patch[k] = el.type === 'number' && !el.value ? null : el.type === 'number' ? Number(el.value) : el.value;
  });
  document.querySelectorAll('[data-bool]').forEach(el => patch[el.dataset.bool] = el.checked);
  try { await api('settings', 'PATCH', patch); toast('Settings saved'); refreshAll(); } catch (e) { toast(e.message); }
}

// ---------- AI Director & Cinematic Production Workspace ----------
let directorShot = '', directorLoading = false;
async function loadDirectorData() {
  if (directorLoading) return;
  directorLoading = true;
  try {
    [productions, adapterAudit, resourceSnap, assets] = await Promise.all([
      api('productions'),
      api('adapters?live=false'),
      api('resource/status'),
      api('assets'),
    ]);
    if (!productions.some(p => p.id === activeProdId)) activeProdId = productions[0]?.id || null;
    if (page === 'director' && !document.activeElement?.matches('input,textarea,select') && ![...mainEl.querySelectorAll('video,audio')].some(el => !el.paused)) render();
  } catch (e) { toast('Director load error: ' + e.message); } finally { directorLoading = false; }
}

function openProductionInDirector(pid) {
  activeProdId = pid;
  go('director');
}

async function createDirectorProduction(autoRun = false) {
  const prompt = ($('#dirPrompt')?.value || '').trim();
  if (prompt.length < 3) return toast('Describe your trailer, scene, or storyboard first');
  const project_mode = $('#dirMode')?.value || 'cinematic';
  const profile = $('#dirProfile')?.value || 'production';
  const cid = $('#dirChar')?.value || '';
  try {
    const p = await api('productions', 'POST', {
      prompt,
      project_mode,
      profile,
      character_ids: cid ? [cid] : [],
      use_ollama: true,
      auto_run: autoRun,
    });
    productions.unshift(p);
    activeProdId = p.id;
    toast(autoRun ? 'Production planned & started!' : 'Production storyboard created!');
    $('#newFilm').open = false;
    render();
  } catch (e) { toast(e.message); }
}

async function runProduction(pid) {
  try {
    await api(`productions/${pid}/run`, 'POST', { include_video: true, include_music: true });
    toast('AI Director started sequential rendering');
    loadDirectorData();
  } catch (e) { toast(e.message); }
}

async function assembleProd(pid) {
  try {
    await api(`productions/${pid}/assemble`, 'POST');
    toast('Final video assembled via FFmpeg!');
    loadDirectorData();
  } catch (e) { toast(e.message); }
}

async function regenProdMusic(pid) {
  const mp = prompt('New background music prompt (leave empty to keep current):', '');
  if (mp === null) return;
  try {
    await api(`productions/${pid}/music`, 'POST', mp.trim() ? { music_prompt: mp.trim() } : {});
    toast('Background music generated!');
    loadDirectorData();
  } catch (e) { toast(e.message); }
}

async function saveShotField(sid, field, val) {
  try {
    const saved = await api(`shots/${sid}`, 'PATCH', { [field]: field === 'duration_sec' ? Number(val) : val });
    const shot = productions.flatMap(p => p.shots || []).find(s => s.id === sid);
    if (shot) Object.assign(shot, saved);
    toast('Shot saved');
  } catch (e) { toast(e.message); }
}

async function renderSingleShot(pid, sid) {
  try {
    await api(`productions/${pid}/shots/${sid}/render`, 'POST');
    toast('Rendering shot in background…');
    setTimeout(loadDirectorData, 1200);
  } catch (e) { toast(e.message); }
}

async function deleteProd(pid) {
  if (!confirm('Delete this production plan? Generated assets in Gallery stay safe.')) return;
  try {
    await api(`productions/${pid}`, 'DELETE');
    productions = productions.filter(x => x.id !== pid);
    activeProdId = productions[0]?.id || null;
    render();
  } catch (e) { toast(e.message); }
}

function directorView() {
  const rs = resourceSnap;
  const g = rs?.gpu?.[0];
  const vramTxt = g ? `${(Number(g.free_mb || 0) / 1024).toFixed(1)} / ${(Number(g.total_mb || 0) / 1024).toFixed(0)} GB free` : 'Checking GPU…';
  const cpuTxt = rs ? `${rs.cpu_pct}%` : '—';
  const ramTxt = rs ? `${rs.ram_used_gb} / ${rs.ram_total_gb} GB` : '—';
  const diskTxt = rs?.disk ? `${rs.disk.free_gb} GB free` : '—';
  const leases = rs?.active_leases ? Object.keys(rs.active_leases) : [];

  const cur = productions.find(p => p.id === activeProdId) || null;
  const finA = cur?.final_asset_id ? assets.find(a => a.id === cur.final_asset_id) : null;
  const selected = cur?.shots?.find(s => s.id === directorShot) || cur?.shots?.[0];
  const musA = cur?.music_asset_id ? assets.find(a => a.id === cur.music_asset_id) : null;
  const subA = cur?.subtitle_asset_id ? assets.find(a => a.id === cur.subtitle_asset_id) : null;

  const prodPicker = productions.length
    ? `<div class="actions" style="flex-wrap:wrap;margin-bottom:12px">${productions.map(p => `<button class="btn sm ${p.id === activeProdId ? 'primary' : ''}" onclick="activeProdId='${p.id}';render()">${p.project_mode === 'slumdawg' ? '🎮 ' : '🎬 '}${esc(p.title)} (${p.shots?.length || 0})</button>`).join('')}</div>`
    : `<div class="hint" style="margin-bottom:12px">No productions yet. Plan one above or type a trailer prompt in Chat.</div>`;

  const boardHtml = cur ? `
    <div class="card" style="margin-bottom:14px">
      <div class="flex between" style="flex-wrap:wrap;gap:8px;margin-bottom:8px">
        <div>
          <h3 style="margin:0">${cur.project_mode === 'slumdawg' ? '🎮 ' : '🎬 '}${esc(cur.title)}</h3>
          <small class="hint">${esc(cur.profile)} · ${cur.shots.length} shots · ${Math.round(cur.shots.reduce((n,s)=>n+s.duration_sec,0))} seconds</small>
        </div>
        <div class="flex" style="flex-wrap:wrap;gap:6px">
          ${chip((cur.status || 'planned').toUpperCase(), statusCls(cur.status || 'planned'))}
          <button class="btn sm primary" ${cur.status === 'running' ? 'disabled' : ''} onclick="runProduction('${cur.id}')">▶ Render film</button>
          <button class="btn sm" onclick="regenProdMusic('${cur.id}')">♪ Music</button>
          <button class="btn sm" onclick="assembleProd('${cur.id}')">✂ Assemble .mp4</button>
          <button class="btn sm danger" onclick="deleteProd('${cur.id}')">Delete</button>
        </div>
      </div>
      ${cur.style_bible?.continuity_notes ? `<div class="hint" style="margin-bottom:6px"><b>Continuity:</b> ${esc(cur.style_bible.continuity_notes)}</div>` : ''}
       ${cur.error ? `<p role="alert" class="pipe-step-err">${esc(cur.error)}</p>` : ''}
      <div class="shot-timeline">${(cur.shots || []).map(s => `<button aria-pressed="${s.id === selected?.id}" onclick="directorShot='${s.id}';render()" class="tl-block ${esc(s.status)}"><b>#${s.shot_index} ${esc(s.title)}</b><div class="hint">${s.duration_sec}s · ${esc(s.status)}</div></button>`).join('')}</div>
      ${finA ? `<div style="margin:10px 0"><div class="hint" style="margin-bottom:4px">Final Assembled Production ${downloadButtons(finA)}</div><video controls playsinline src="/api/assets/${finA.id}/file" style="width:100%;max-height:380px;border-radius:10px;background:#050608"></video></div>` : ''}
      ${musA ? `<div style="margin:8px 0"><div class="hint" style="margin-bottom:4px">Background Score</div><audio controls src="/api/assets/${musA.id}/file" style="width:100%"></audio></div>` : ''}
      ${subA ? `<div class="hint" style="margin-bottom:8px">Subtitles ready: ${downloadButtons(subA)}</div>` : ''}
      <div class="shot-grid">
        ${(selected ? [selected] : []).map(s => {
          const kf = s.keyframe_asset_id ? assets.find(a => a.id === s.keyframe_asset_id) : null;
          const vd = s.video_asset_id ? assets.find(a => a.id === s.video_asset_id) : null;
          const primaryA = vd || kf;
          return `<div class="shot-card director-split">
            <div class="director-media">
              <div class="flex between" style="margin-bottom:6px"><b>Shot #${s.shot_index}: ${esc(s.title)}</b>${chip(s.status.toUpperCase(), statusCls(s.status))}</div>
              ${vd ? `<video controls playsinline src="/api/assets/${vd.id}/file"></video>` : (kf ? `<img src="/api/assets/${kf.id}/file" onclick="openAsset('${kf.id}')">` : '<div class="hint" style="padding:36px 12px;text-align:center;border:1px dashed var(--border);border-radius:10px">No preview yet — click Render this shot</div>')}
              <div class="actions" style="margin-top:8px">${primaryA ? downloadButtons(primaryA) : ''}</div>
              ${s.error ? `<div class="pipe-step-err">${esc(s.error)}</div>` : ''}
            </div>
            <div class="director-controls">
              <label class="hint">Visual Prompt</label>
              <textarea style="min-height:84px" onchange="saveShotField('${s.id}','visual_prompt',this.value)">${esc(s.visual_prompt)}</textarea>
              <div class="row2" style="margin-top:6px">
                <div><label class="hint">Camera Move</label><input value="${esc(s.camera_movement)}" onchange="saveShotField('${s.id}','camera_movement',this.value)"></div>
                <div><label class="hint">Duration (s)</label><input type="number" min="1.5" max="15" step="0.5" value="${s.duration_sec}" onchange="saveShotField('${s.id}','duration_sec',this.value)"></div>
              </div>
              <div class="row2">
                <div><label class="hint">Lighting</label><input value="${esc(s.lighting)}" onchange="saveShotField('${s.id}','lighting',this.value)"></div>
                <div><label class="hint">Costume Lock</label><input value="${esc(s.costume)}" onchange="saveShotField('${s.id}','costume',this.value)"></div>
              </div>
              <label class="hint">Dialogue / Narration (auto-SRT)</label>
              <input value="${esc(s.dialogue)}" onchange="saveShotField('${s.id}','dialogue',this.value)">
              <div class="actions" style="margin-top:10px"><button class="btn sm primary" ${cur.status === 'running' || s.status === 'running' ? 'disabled' : ''} onclick="renderSingleShot('${cur.id}','${s.id}')">↻ Render this shot</button></div>
            </div>
          </div>`;
        }).join('')}
      </div>
      ${(cur.logs || []).length ? `<details style="margin-top:12px"><summary class="hint" style="cursor:pointer">Production Logs (${cur.logs.length})</summary><pre style="max-height:180px;overflow:auto;font-size:11px;margin-top:6px">${esc(cur.logs.join('\n'))}</pre></details>` : ''}
    </div>` : '';

  const adRows = (adapterAudit?.adapters || []).map(a => `
    <tr>
      <td><b>${esc(a.name)}</b><div class="hint">${esc(a.category)} · ${esc(a.ue_asset_class)}</div></td>
      <td>${chip(a.ready ? 'READY' : (a.installed ? 'SETUP' : 'MISSING'), a.ready ? 'good' : (a.installed ? 'accent' : ''))}</td>
      <td>${a.vram_gb ? a.vram_gb + ' GB' : 'CPU'}</td>
      <td>${esc(a.license)} <div class="hint">Commercial: <b>${esc(a.commercial_ok)}</b></div></td>
      <td>${a.models_found?.length ? esc(a.models_found.slice(0, 2).join(', ')) + (a.models_found.length > 2 ? ` (+${a.models_found.length - 2})` : '') : '<span class="hint">—</span>'}</td>
    </tr>`).join('');

  return `<div class="page-scroll director-page"><div class="page-inner">
    <div class="flex between" style="margin-bottom:10px;flex-wrap:wrap;gap:8px">
      <div><h2>Director</h2><p class="hint">For one video, choose Video · direct in Chat. Use Director to plan and edit several scenes.</p></div>
      <button class="btn sm" onclick="loadDirectorData()">↻ Refresh</button>
    </div>






    <details class="card" id="newFilm" ${cur ? "" : "open"}>
      <summary>1 · Describe a new film</summary>
      <textarea id="dirPrompt" placeholder="e.g. Create a 30-second cinematic trailer for a game in a rainy neon street with intense fight beats and dark synthwave music..." style="width:100%;min-height:68px;margin-bottom:8px"></textarea>
      <div class="row3" style="margin-bottom:8px">
        <select id="dirMode"><option value="cinematic">🎬 Cinematic Mode</option><option value="slumdawg">🎮 Project Slumdawg Mode</option></select>
        <select id="dirProfile">
          <option value="draft">⚡ Draft (Fast / Low VRAM)</option>
          <option value="production" selected>● Production (Balanced)</option>
          <option value="max">✦ Maximum Local Quality</option>
        </select>
        <select id="dirChar"><option value="">No Character Lock</option>${profiles.map(p => `<option value="${p.id}">♙ ${esc(p.name)}</option>`).join('')}</select>
      </div>
      <div class="actions">
        <button class="btn primary" onclick="createDirectorProduction(false)">Plan Storyboard</button>
        <button class="btn" onclick="createDirectorProduction(true)">Plan &amp; Run All</button>
      </div>
    </details>
    <details class="card"><summary>How Director works</summary>
      <p><b>Plan storyboard</b> writes a list of scenes, called shots. No video is rendered yet. Plan &amp; Run All starts rendering right away.</p>
      <p><b>Pick a shot</b> to change what happens, how long it lasts and how the camera moves. Render this shot previews just that scene.</p>
      <p><b>Render film</b> generates the remaining scenes, creates background music and joins them into one video. This can take several minutes per shot.</p>
      <p><b>Music</b> makes a replacement score. <b>Assemble</b> joins existing clips and the latest score without regenerating scenes. Dialogue is subtitle text, not spoken audio.</p>
      <p><b>Save as…</b> chooses a destination for the final MP4. Logs show which step failed if a scene stops.</p>
    </details>
    ${prodPicker}
    ${boardHtml}
    <details class="card"><summary>System &amp; model details</summary>    <div class="telemetry-strip">
      <div class="tel-card"><small>RTX VRAM</small><b>${esc(vramTxt)}</b></div>
      <div class="tel-card"><small>CPU / RAM</small><b>${esc(cpuTxt)} · ${esc(ramTxt)}</b></div>
      <div class="tel-card"><small>Disk Free</small><b>${esc(diskTxt)}</b></div>
      <div class="tel-card"><small>Active Model Leases</small><b>${leases.length ? esc(leases.join(', ')) : 'Idle'}</b></div>
    </div>
      <h3 style="margin-top:0">Engine Adapter Audit &amp; Licenses</h3>
      <p class="hint" style="margin-top:-6px">Honest on-disk availability &amp; commercial licensing status. Large missing models are never auto-downloaded.</p>
      <div style="overflow-x:auto"><table class="adapter-table"><thead><tr><th>Engine</th><th>Status</th><th>Est. VRAM</th><th>License</th><th>Detected</th></tr></thead><tbody>${adRows}</tbody></table></div>
    </details>
  </div></div>`;
}

// ---------- M1 Extensible Core: Projects, Memory, Plugins & Capabilities ----------
async function loadWorkspaceData() {
  try {
    const [pr, mm, pl, cp] = await Promise.all([
      api('projects'),
      api(memQuery ? `memory/search?q=${encodeURIComponent(memQuery)}` : 'memory'),
      api('plugins'),
      api('capabilities?live=false'),
    ]);
    projectsList = pr;
    memoriesList = mm;
    pluginsList = pl.plugins || [];
    capsMap = cp;
    if (page === 'workspace') render();
  } catch (e) { toast('Workspace load error: ' + e.message); }
}

async function createProjectUI() {
  const name = ($('#wsProjName')?.value || '').trim();
  if (!name) return toast('Enter a project name');
  const kind = $('#wsProjKind')?.value || 'general';
  const desc = ($('#wsProjDesc')?.value || '').trim();
  try { await api('projects', 'POST', { name, kind, description: desc }); toast('Project created'); loadWorkspaceData(); } catch (e) { toast(e.message); }
}
async function deleteProjectUI(pid) {
  if (!confirm(`Delete project "${pid}"? Assets stay in Gallery.`)) return;
  try { await api(`projects/${pid}`, 'DELETE'); toast('Project deleted'); loadWorkspaceData(); } catch (e) { toast(e.message); }
}
async function addMemoryUI() {
  const content = ($('#wsMemText')?.value || '').trim();
  if (!content) return toast('Enter memory text');
  const scope = $('#wsMemScope')?.value || 'personal';
  const scope_id = ($('#wsMemScopeId')?.value || '').trim();
  try { await api('memory', 'POST', { content, scope, scope_id }); toast('Memory saved'); loadWorkspaceData(); } catch (e) { toast(e.message); }
}
async function deleteMemoryUI(mid) {
  try { await api(`memory/${mid}`, 'DELETE'); loadWorkspaceData(); } catch (e) { toast(e.message); }
}
async function syncPluginsUI() {
  try { await api('plugins/sync', 'POST'); toast('Plugins synced'); loadWorkspaceData(); } catch (e) { toast(e.message); }
}
async function togglePluginUI(pid, enable) {
  try {
    await api(`plugins/${pid}/${enable ? 'enable' : 'disable'}`, 'POST', enable ? { approved_permissions: [] } : undefined);
    toast(enable ? 'Plugin enabled' : 'Plugin disabled');
    loadWorkspaceData();
  } catch (e) { toast(e.message); }
}
async function pluginHealthUI(pid) {
  try { const r = await api(`plugins/${pid}/health`, 'POST'); toast(r.ok ? `✓ ${pid} healthy` : `✕ ${r.error}`); loadWorkspaceData(); } catch (e) { toast(e.message); }
}
async function rollbackPluginUI(pid) {
  try { await api(`plugins/${pid}/rollback`, 'POST'); toast(`Rolled back ${pid}`); loadWorkspaceData(); } catch (e) { toast(e.message); }
}

let pcApps = [], pcHandoffs = [];
async function loadAppsBridge() {
  try {
    const r = await api('apps');
    pcApps = r.apps || [];
    pcHandoffs = r.handoffs || [];
    if (page === 'workspace' && wsTab === 'apps') render();
  } catch (e) { toast(e.message); }
}
async function openPcApp(app_id, target_path = '') {
  try {
    const r = await api('apps/open', 'POST', { app_id, target_path: target_path || null });
    toast(`Opened ${r.app}`);
  } catch (e) { toast(e.message || 'Could not open app'); }
}
async function addCustomAppUI() {
  const name = $('#appCustomName')?.value.trim();
  const exe = $('#appCustomExe')?.value.trim();
  if (!name || !exe) return toast('Enter both app name and executable path.');
  try {
    await api('apps/custom', 'POST', { name, exe });
    toast(`Added ${name}`);
    await loadAppsBridge();
  } catch (e) { toast(e.message); }
}
async function removeCustomAppUI(id) {
  try { await api(`apps/custom/${encodeURIComponent(id)}`, 'DELETE'); await loadAppsBridge(); } catch (e) { toast(e.message); }
}
async function debugLogInAntigravity() {
  const title = $('#logModalTitle')?.textContent || 'Debug Job Error';
  const log = $('#logModalPre')?.textContent || '';
  try {
    const r = await api('apps/handoff', 'POST', {
      app_id: 'antigravity',
      title,
      summary: `Help me diagnose and fix this Atelier AI job log / error:\n\n\`\`\`\n${log.slice(-6000)}\n\`\`\``,
      files: { 'job_log.txt': log },
      open_now: true,
    });
    if (r.clipboard_prompt) navigator.clipboard?.writeText(r.clipboard_prompt).catch(() => {});
    toast(r.launched ? 'Opened in Antigravity! Prompt copied — press Ctrl+V.' : `Saved handoff to ${r.folder}`);
  } catch (e) { toast(e.message || 'Handoff failed'); }
}

function workspaceView() {
  const tabs = [['projects', 'Projects'], ['apps', 'PC Apps'], ['memory', 'Memory'], ['plugins', 'Plugins'], ['capabilities', 'Capabilities']];
  let body = '';
  if (wsTab === 'apps') {
    if (!pcApps.length) loadAppsBridge();
    body = `<div class="card ws-create-bar">
      <div class="ws-create-grid" style="grid-template-columns:minmax(150px,1fr) minmax(240px,2fr) auto">
        <input id="appCustomName" placeholder="Custom app name (e.g. Godot)">
        <input id="appCustomExe" placeholder="Full path to .exe">
        <button class="btn primary sm" onclick="addCustomAppUI()">＋ Add App</button>
      </div>
    </div>
    <div class="ws-grid">${pcApps.map(a => `<div class="card ws-card">
      <div class="flex between" style="gap:8px;align-items:center"><b>${esc(a.name)}</b>${chip(a.installed ? 'READY' : 'MISSING', a.installed ? 'good' : 'bad')}</div>
      <div class="hint" style="margin:6px 0 10px;line-height:1.4">${esc(a.description || '')}</div>
      <div class="actions" style="margin-top:auto;flex-wrap:wrap">
        <button class="btn primary sm" ${a.installed ? '' : 'disabled'} onclick="openPcApp('${esc(a.id)}')">Open</button>
        ${a.supports_folder && a.installed ? `<button class="btn sm" onclick="openPcApp('${esc(a.id)}','@studio')">Open Studio Repo</button>` : ''}
        ${a.custom ? `<button class="btn sm danger" onclick="removeCustomAppUI('${esc(a.id)}')">Remove</button>` : ''}
      </div>
    </div>`).join('') || '<div class="hint">Scanning installed apps…</div>'}</div>
    ${pcHandoffs.length ? `<h3 style="margin:18px 0 8px">Recent Handoffs</h3><div class="ws-grid">${pcHandoffs.map(h => `<div class="card"><b>${esc(h.title)}</b><div class="hint" style="margin:4px 0">${esc((h.files || []).join(', '))}</div><button class="btn sm" onclick="openPcApp('explorer',${JSON.stringify(h.folder).replace(/"/g,'&quot;')})">Open Folder</button></div>`).join('')}</div>` : ''}`;
  } else if (wsTab === 'projects') {
    body = `<div class="card ws-create-bar">
      <div class="ws-create-grid">
        <input id="wsProjName" placeholder="New project name (e.g. YouTube Channel)">
        <select id="wsProjKind"><option value="general">General</option><option value="game">Game</option><option value="film">Film</option><option value="software">Software</option><option value="research">Research</option><option value="content">Content</option></select>
        <input id="wsProjDesc" placeholder="Short description">
        <button class="btn primary sm" onclick="createProjectUI()">＋ Create Project</button>
      </div>
    </div>
    <div class="ws-grid">${projectsList.map(p => `<div class="card ws-card"><div class="flex between" style="gap:8px;align-items:center"><b style="font-size:15px">${esc(p.name)}</b>${chip(p.kind.toUpperCase())}</div><p class="hint" style="margin:8px 0 12px;line-height:1.45">${esc(p.description || '—')}</p><div class="actions" style="margin-top:auto">${p.id !== 'general' ? `<button class="btn sm danger" onclick="deleteProjectUI('${esc(p.id)}')">Delete</button>` : chip('DEFAULT', 'good')}</div></div>`).join('') || '<div class="hint">Loading projects…</div>'}</div>`;
  } else if (wsTab === 'memory') {
    body = `<div class="card" style="margin-bottom:12px">
      <textarea id="wsMemText" placeholder="Store a preference, goal, project rule, or style note (secrets blocked automatically)…" style="width:100%;min-height:56px;margin-bottom:8px"></textarea>
      <div class="row3" style="margin-bottom:8px">
        <select id="wsMemScope">${['personal','project','character','style','goal','skill','task','feedback','workflow','config'].map(s => `<option value="${s}">${s}</option>`).join('')}</select>
        <input id="wsMemScopeId" placeholder="Scope ID (optional, e.g. slumdawg)">
        <button class="btn primary sm" onclick="addMemoryUI()">Save Memory</button>
      </div>
      <div class="flex" style="gap:8px"><input style="flex:1" placeholder="Search memories (SQLite FTS5)…" value="${esc(memQuery)}" oninput="memQuery=this.value" onkeydown="if(event.key==='Enter')loadWorkspaceData()"><button class="btn sm" onclick="loadWorkspaceData()">Search</button><a class="btn sm" href="/api/memory/export" target="_blank">Export JSON</a></div>
    </div>
    <div style="display:grid;gap:8px">${memoriesList.map(m => `<div class="card"><div class="flex between"><div>${chip(m.scope.toUpperCase())} ${m.scope_id ? `<span class="hint">${esc(m.scope_id)}</span>` : ''} <b>${esc(m.title)}</b></div><button class="btn sm danger" onclick="deleteMemoryUI('${esc(m.id)}')">Delete</button></div><div class="hint" style="margin-top:6px">${esc(m.content)}</div></div>`).join('') || '<div class="hint">No memories stored yet.</div>'}</div>`;
  } else if (wsTab === 'plugins') {
    body = `<div class="actions" style="margin-bottom:12px"><button class="btn sm primary" onclick="syncPluginsUI()">↻ Rescan plugins/</button></div>
    <div style="display:grid;gap:10px">${pluginsList.map(p => `<div class="card">
      <div class="flex between"><div><b>${esc(p.name)}</b> <span class="hint">v${esc(p.version)} · API ${esc(p.api_version)}</span></div>${chip(p.status.toUpperCase(), p.status === 'enabled' ? 'good' : (p.status === 'error' ? 'bad' : ''))}</div>
      <div class="hint" style="margin:6px 0">Capabilities: ${esc((p.manifest?.capabilities || []).join(', ') || 'none')} · Permissions: ${esc((p.manifest?.permissions || []).join(', ') || 'none')} · License: ${esc(p.manifest?.license || '—')}</div>
      ${p.last_error ? `<div class="pipe-step-err">${esc(p.last_error)}</div>` : ''}
      <div class="actions">
        ${p.enabled ? `<button class="btn sm" onclick="togglePluginUI('${esc(p.id)}',false)">Disable</button>` : `<button class="btn sm primary" onclick="togglePluginUI('${esc(p.id)}',true)">Enable</button>`}
        <button class="btn sm" onclick="pluginHealthUI('${esc(p.id)}')">Health</button>
        ${p.has_rollback ? `<button class="btn sm" onclick="rollbackPluginUI('${esc(p.id)}')">Rollback</button>` : ''}
      </div>
    </div>`).join('') || '<div class="hint">No plugins discovered.</div>'}</div>`;
  } else {
    const entries = Object.entries(capsMap || {}).filter(([, arr]) => arr.length);
    body = `<div style="overflow-x:auto"><table class="adapter-table"><thead><tr><th>Capability</th><th>Providers (Ready / Total)</th><th>Top Ready Engine</th></tr></thead><tbody>${entries.map(([cap, arr]) => {
      const ready = arr.filter(x => x.ready);
      return `<tr><td><b>${esc(cap)}</b></td><td>${ready.length} / ${arr.length}</td><td>${ready.length ? esc(ready[0].name) + ' ' + chip(ready[0].source.toUpperCase(), 'good') : '<span class="hint">None ready</span>'}</td></tr>`;
    }).join('')}</tbody></table></div>`;
  }
  return `<div class="page">
    <div class="flex between" style="margin-bottom:10px;flex-wrap:wrap;gap:8px">
      <div><h2 style="margin:0">Modular Workspace</h2><p class="hint" style="margin:2px 0 0">General-purpose projects, scoped SQLite FTS5 memory, isolated plugins &amp; capability routing.</p></div>
      <button class="btn sm" onclick="loadWorkspaceData()">↻ Refresh</button>
    </div>
    <div class="actions" style="margin-bottom:14px">${tabs.map(([k, l]) => `<button class="btn sm ${wsTab === k ? 'primary' : ''}" onclick="wsTab='${k}';render()">${l}</button>`).join('')}</div>
    ${body}
  </div>`;
}

// ---------- Router ----------
function mobileSectionHeader(title) {
  return `<div class="mobile-page-bar"><button class="menu-btn" onclick="toggleDrawer(true)" aria-label="Open menu">☰</button><b>${esc(title)}</b></div>`;
}

function render() {
  if (page === 'home') {
    mainEl.innerHTML = homeView();
  } else if (page === 'chat') {
    const oldScroll = $('#chatScroll');
    const sameChat = oldScroll && (oldScroll.dataset.chat||'') === (activeChatId||'');
    const top = sameChat ? oldScroll.scrollTop : null;
    const draftText = sameChat ? $('#composerInput')?.value : '';
    mainEl.innerHTML = chatView();
    if (draftText) $('#composerInput').value = draftText;
    else if (!sameChat && workshopDraft?.chat === activeChatId && workshopDraft) {
      $('#composerInput').value = workshopDraft.text;
      workshopDraft = null;
    }
    const sc = $('#chatScroll');
    if (sc) {
      sc.dataset.chat = activeChatId;
      sc.scrollTop = top ?? sc.scrollHeight;
    }
  } else if (page === 'director') {
    const oldDirector = mainEl.querySelector('.director-page');
    const draft = [...mainEl.querySelectorAll('#newFilm [id]')].map(el => [el.id, el.value]);
    const offset = oldDirector?.scrollTop || 0;
    const planning = $('#newFilm')?.open;
    mainEl.innerHTML = mobileSectionHeader('AI Director') + directorView();
    if (planning && draft.some(([id, val]) => id === 'dirPrompt' && val)) {
      $('#newFilm').open = true;
      draft.forEach(([id,val]) => { if ($('#'+id)) $('#'+id).value = val; });
    }
    mainEl.querySelector('.director-page').scrollTop = offset;
    if (!oldDirector || !adapterAudit || !resourceSnap) loadDirectorData();
  } else if (page === 'workspace') {
    mainEl.innerHTML = mobileSectionHeader('Workspace') + workspaceView();
    if (!capsMap) loadWorkspaceData();
  } else if (page === 'gallery') {
    mainEl.innerHTML = mobileSectionHeader('Gallery') + galleryView();
  } else if (page === 'workshop') {
    const offset = mainEl.querySelector('.wb')?.scrollTop || 0;
    mainEl.innerHTML = mobileSectionHeader('Workshop') + bench.view();
    mainEl.querySelector('.wb').scrollTop = offset;
  } else if (page === 'webbuilder') {
    mainEl.innerHTML = webBuilder.view();
  } else if (page === 'characters') {
    mainEl.innerHTML = mobileSectionHeader('Characters') + charactersView();
  } else if (page === 'tools') {
    mainEl.innerHTML = mobileSectionHeader('Tools & Models') + toolsView();
    if (toolTab === 'models') loadManager();
  if (toolTab === 'civitai' && window.luFeatures) luFeatures.pollDownloads();
  if (toolTab === 'profiles' && window.luFeatures) luFeatures.loadProfiles();
  if (toolTab === 'updates' && window.luFeatures) luFeatures.loadUpdates();
    if (toolTab === 'train') loadTrainStatus();
    if (toolTab === 'unreal') loadUEPacks();
    if (toolTab === 'jobs' && activeJobLog) viewLog(activeJobLog, false);
    if (toolTab === 'media') drawMotion();
  } else if (page === 'settings') {
    mainEl.innerHTML = mobileSectionHeader('Settings') + settingsView();
  }
  document.querySelectorAll('#nav button').forEach(b => b.classList.toggle('active', b.dataset.page === page));
}

// ---------- Smart Background Polling ----------
async function pollTick() {
  try {
    const prevActive = jobs.some(j => j.status === 'queued' || j.status === 'running' || j.status === 'cancel_requested');
    const prevPipeActive = pipelines.some(p => p.status === 'running');
    [jobs, gpuState] = await Promise.all([api('jobs'), api('gpu/status')]);
    _offlineCount = 0;
    $('#offlineBanner')?.classList.remove('open');
    const changed=activity.track(jobs);
    activity.scan();
    updateGpuPill(gpuState);
    updateQueueFab();
    const nowActive = jobs.some(j => j.status === 'queued' || j.status === 'running' || j.status === 'cancel_requested');
    if (prevPipeActive && activeChatId) {
      try {
        const freshPipes = await api(`pipelines?chat_id=${encodeURIComponent(activeChatId)}`);
        for (const fp of freshPipes) {
          const old = pipelines.find(x => x.id === fp.id);
          if (old && old.status === 'running' && fp.status === 'completed') toast('✓ Multi-step pipeline completed');
          else if (old && old.status === 'running' && fp.status === 'failed') toast('✕ Multi-step pipeline failed');
        }
        pipelines = freshPipes;
      } catch (_) {}
    }
    const nowPipeActive = pipelines.some(p => p.status === 'running');
    if (page === 'director' && productions.some(p => p.status === 'running' || (p.shots || []).some(s => s.status === 'running'))) {
      loadDirectorData();
    }
    if (page === 'tools' && toolTab === 'jobs') {
      const panel = $('#jobListPanel');
      if (panel) panel.innerHTML = jobRowsHtml();
      if (activeJobLog && $('#jobLog')?.dataset.lock === activeJobLog) viewLog(activeJobLog, false);
    }
    const filmActive = page === 'chat' && productions.some(p => p.chat_id === activeChatId && p.status === 'running');
    if (page === 'chat' && (changed || filmActive || prevActive || nowActive || prevPipeActive || nowPipeActive)) {
      if (filmActive) productions = await api('productions');
      const origin=activeChatId;
      assets = await api('assets');
      if((changed||prevActive&&!nowActive)&&origin) {
        const messages=await api('chats/'+origin+'/messages');
        if(origin===activeChatId&&page==='chat') {
          const added=messages.length!==chatMessages.length;
          chatMessages=messages;
          await activity.hydrate(messages);
          if(added&&page==='chat'&&origin===activeChatId)render();
        }
      }
      if(!changed&&nowActive)await activity.hydrate(chatMessages);
      // Fetch live ComfyUI step progress for running jobs
      const runningJobs = jobs.filter(j => j.status === 'running');
      for (const rj of runningJobs) {
        try {
          const pr = await api(`jobs/${rj.id}/progress`);
          if (pr.progress) jobProgressMap[rj.id] = pr.progress;
        } catch (_) {}
      }
      const sc = $('#chatScroll');
      if (sc) {
        const atBottom = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 80;
        const col = sc.querySelector('.chat-column');
        if (col) {
          const rows = [...col.children];
          chatMessages.forEach((msg, index) => {
            const row = rows[index];
            if (!row || msg.role !== 'assistant' || !msg.meta) return;
            const meta = typeof msg.meta === 'string' ? JSON.parse(msg.meta) : msg.meta;
            if (!meta.job_id && !meta.job_ids && !meta.pipeline_id && !meta.production_id) return;
            const html = renderMessage(msg);
            if (row._lastRender === html) return;
            const next = document.createElement('template');
            next.innerHTML = html.trim();
            const fresh = next.content.firstElementChild;
            if (!fresh) return;
            if (row.isEqualNode(fresh)) { row._lastRender = html; return; }
            for (const media of row.querySelectorAll('img,video,audio')) {
              const replacement = [...fresh.querySelectorAll(media.tagName)].find(el => el.src === media.src);
              if (replacement) replacement.replaceWith(media);
            }
            fresh._lastRender = html;
            row.replaceWith(fresh);
          });
        }
        if (atBottom) sc.scrollTop = sc.scrollHeight;
      }
    }
  } catch (e) {
    if (e.message !== 'Studio PIN required') {
      _offlineCount++;
      if (_offlineCount===2)toast('Studio connection interrupted');
      if (_offlineCount >= 2) $('#offlineBanner')?.classList.add('open');
    }
  }
  clearTimeout(pollTimer);
  const busy = jobs.some(j => j.status === 'queued' || j.status === 'running' || j.status === 'cancel_requested') || pipelines.some(p => p.status === 'running');
  pollTimer = setTimeout(pollTick, busy ? 2500 : 8000);
}

refreshAll().then(() => pollTick());

function compatibleNames(files,server=null) {
  const key=x=>x.replaceAll('\\','/').toLowerCase();
  const rejected=new Set(files.filter(f=>f.family&&!['SDXL','Unknown'].includes(f.family)).map(f=>key(f.name)));
  return (server||files.map(f=>f.name)).filter(n=>!rejected.has(key(n))&&!/^(ltx-|flux)/i.test(key(n).split('/').pop()));
}
function quickActions(btn,open=$('#quickPanel').hidden) {
  $('#quickPanel').hidden=!open;
  btn.setAttribute('aria-expanded',String(open));
}
document.addEventListener('click',e=>{
  if(!$('#quickPanel').hidden&&!e.target.closest('.quick-fab')) quickActions($('.quick-fab'),false);
});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&!$('#quickPanel').hidden) {
    quickActions($('.quick-fab'),false);$('.quick-fab').focus();
  }
});
async function installTool(key) {
  const tool={'python':'Python 3.11','git':'Git','ffmpeg':'FFmpeg','ollama':'Ollama'}[key];
  if(!tool||!confirm('Install '+tool+' on this PC via Windows Package Manager? This downloads software and may require Windows approval. Restart Studio afterwards.'))return;
  try {
    await api('manager/action','POST',{key,action:'install_tool',confirmed:true});
    toast('Installer queued. Check the job queue for progress.');
  } catch(e){toast(e.message);}
}
async function inspectCompatibility() {
  const el=$('#compatReport');
  if(!el)return;
  el.textContent='Checking saved paths and hardware…';
  try {
    const r=await api('compatibility'),h=r.hardware;
    const gpu=h.gpus[0], cards=h.gpus.length?h.gpus.map(g=>g.name):r.adapters;
    const missing=Object.keys(r.installers).filter(k=>!h.tools[k]&&!(k==='python'&&h.tools.py));
    el.innerHTML=`<div class="compat-grid">
      <div><small>Graphics</small><strong>${esc(cards.join(', ')||'No adapter detected')}</strong>
      ${gpu?esc(gpu.free_mb)+' MiB free · '+esc(gpu.total_mb)+' MiB total':'Dedicated VRAM unknown'}</div>
      <div><small>System</small><strong>${h.cores} threads · ${h.ram} GB RAM</strong>${h.disk} GB free on data drive</div>
      <div><small>Automatic image sizing</small><strong>${cfg.adaptive_images===false?'Disabled':h.edge+' px target'}</strong>
      ${h.effective?Number(h.effective).toFixed(1)+' GB budget':'No VRAM estimate'} · SDXL</div>
    </div>
    <p class="hint">Saved paths · ${r.rows.length} weights checked · ${r.broken.length} incomplete files. Detection estimates compatibility. ComfyUI checks node and file names before submission.</p>
    ${r.broken.length?'<p>'+esc(r.broken.join(', '))+'</p>':''}
    <details><summary>Model inventory &amp; usage</summary><p class="hint">No record means no filename match in retained jobs, profiles or the default checkpoint. External workflows can still use these files.</p>
    <div class="compat-list">${r.rows.map(f=>`<div><strong>${esc(f.name)}</strong><span>${esc(f.kind)} · ${f.gb} GB · ${esc(f.state)} · ${f.referenced?'Referenced':'No record'}</span></div>`).join('')}</div></details>
    <details><summary>Optional tools &amp; engine setup</summary>
    <p class="hint">Tools missing from PATH · ${esc(missing.join(', ')||'None')}. Use only what you need. WinGet installs PC software. Engine setup installs isolated packages and may require Python 3.11, Git and multiple GB of downloads.</p>
    <div class="wb-row">${h.tools.winget?missing.map(k=>`<button class="btn sm" onclick="installTool('${k}')">Install ${esc(r.installers[k])}</button>`).join(''):'WinGet unavailable. Use Windows App Installer for tool setup.'}</div>
    <div class="wb-row">${r.runtimes.map(k=>`<button class="btn sm" onclick="runEngineAction('${k}','setup')">Set up ${esc(k)}</button>`).join('')}</div>
    <button class="btn sm" onclick="go('tools','models')">Browse model downloads</button></details>`;
    el.scrollIntoView({block:'nearest'});
  } catch(e){el.textContent=e.message;}
}

class MotionPreview extends HTMLElement {
  disconnectedCallback(){cancelAnimationFrame(this.raf);this.resize?.disconnect()}
  async connectedCallback(){
    this.textContent='Reading motion...';
    try {
      const m=await api('assets/'+encodeURIComponent(this.dataset.id)+'/inspect');
      if(!this.isConnected)return;
      if(!m.points?.length){this.textContent='No joint positions found for preview.';return}
      this.innerHTML='<canvas style="width:100%;height:320px;display:block"></canvas><div class="actions"><button class="btn">Play</button><input type="range" aria-label="Motion frame" min="0" value="0" style="flex:1;min-width:72px"><output></output><select aria-label="View"><option>Side</option><option>Front</option><option>Top</option></select></div>';
      const q=k=>this.querySelector(k),c=q('canvas'),slider=q('input'),view=q('select'),btn=q('button');
      const pts=m.points,max=pts.length-1,rate=(m.fps||30)/(m.frame_stride||1);
      slider.max=max;
      const bounds=[0,1,2].map(i=>pts.flat().reduce(([a,b],p)=>[Math.min(a,p[i]),Math.max(b,p[i])],[Infinity,-Infinity]));
      if(bounds[0][1]-bounds[0][0]>bounds[2][1]-bounds[2][0])view.selectedIndex=1;
      function draw(){
        const [x,y]=[[2,1],[0,1],[0,2]][view.selectedIndex],w=c.clientWidth,h=c.clientHeight;
        c.width=w*devicePixelRatio;c.height=h*devicePixelRatio;
        const ctx=c.getContext('2d');ctx.scale(devicePixelRatio,devicePixelRatio);
        const span=i=>Math.max(.1,bounds[i][1]-bounds[i][0]),mid=i=>(bounds[i][0]+bounds[i][1])/2;
        const scale=Math.min((w-36)/span(x),(h-36)/span(y));
        const joints=pts[+slider.value].map(p=>[w/2+(p[x]-mid(x))*scale,h/2-(p[y]-mid(y))*scale]);
        ctx.strokeStyle='#ed9866';ctx.lineWidth=3;ctx.lineCap='round';
        m.parents?.forEach((parent,i)=>{if(parent>=0){ctx.beginPath();ctx.moveTo(...joints[parent]);ctx.lineTo(...joints[i]);ctx.stroke()}});
        ctx.fillStyle='#ffe1cb';
        for(const p of joints){ctx.beginPath();ctx.arc(...p,2,0,2*Math.PI);ctx.fill()}
        q('output').textContent=(+slider.value+1)+' / '+pts.length;
      }
      let playing=false,start=0;
      const seek=()=>{start=performance.now()-slider.value*1000/rate;draw()};
      const tick=t=>{if(!playing||!this.isConnected)return;slider.value=Math.floor(Math.max(0,t-start)*rate/1000)%pts.length;draw();this.raf=requestAnimationFrame(tick)};
      btn.onclick=()=>{playing=!playing;btn.textContent=playing?'Pause':'Play';cancelAnimationFrame(this.raf);seek();if(playing)this.raf=requestAnimationFrame(tick)};
      slider.oninput=seek;view.onchange=draw;
      this.resize=new ResizeObserver(draw);this.resize.observe(c);draw();
    } catch(e){this.textContent='Motion unavailable. '+e.message}
  }
}
customElements.define('motion-preview',MotionPreview);

function enginePanel(){
  const d=cfg.desktop_tools;
  if(!d)return '';
  const pick=(key,values)=>'<select class="field" id="'+key+'"><option value="">Choose...</option>'+values.map(v=>'<option '+(cfg[key]===v?'selected':'')+'>'+esc(v)+'</option>').join('')+'</select>';
  return '<section class="panel" style="margin-bottom:14px"><h3>Desktop connections</h3><p>Blender &middot; '+esc(d.blender||'Not detected')+'</p><label>Unreal Editor</label>'+pick('unreal_editor',d.editors)+'<label>Project</label>'+pick('unreal_project',d.projects)+'<div class="actions"><button class="btn" onclick="connectProject(false)">Save selection</button><button class="btn" onclick="connectProject(true)">Save and open project</button></div><p class="hint">Add other paths in Settings. Opening the editor does not import files. For animation FBX, choose the matching source skeleton in Unreal and retarget to your mannequin.</p></section>';
}
async function connectProject(open){
  const patch={unreal_project:$('#unreal_project').value,unreal_editor:$('#unreal_editor').value};
  if(!patch.unreal_project||!patch.unreal_editor)return toast('Select both the editor and the project.');
  try{
    await api('settings','PATCH',patch);Object.assign(cfg,patch);
    if(open)await api('unreal/open-project','POST',{});
    toast(open?'Unreal launch requested':'Project selection saved');
  }catch(e){toast(e.message)}
}
