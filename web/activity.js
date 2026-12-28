// Chat activity and result tools. No work is submitted until the user confirms.
const activity=(()=>{
  const history=[];
  let initialized=false, unread=0, scanning=false, lastScan=0;
  const media=a=>{
    const ext=a?.stored_path?.split('.').pop().toLowerCase();
    return ['png','jpg','jpeg','gif','webp','bmp'].includes(ext)?'image':
      ['mp4','webm','mov','mkv'].includes(ext)?'video':
      ['wav','flac','mp3','ogg','m4a','aac'].includes(ext)?'audio':ext==='glb'?'3d':'file';
  };
  const json=x=>{try{return typeof x==='string'?JSON.parse(x):x||{};}catch{return {};}};
  const asset=id=>assets.find(a=>a.id===id);
  const outputs=(meta,id)=>assets.filter(a=>meta.results?.[id]?.includes(a.id)||json(a.metadata).job_id===id);
  const source=(a,m)=>m.source_id||m.recipe?.asset_id||json(a.metadata).settings?.asset_id;
  function inferAction(text, jid) {
    if (jid) return { kind: 'job', icon: '⚡', label: 'Open job log →', run: () => details(jid) };
    const low = String(text || '').toLowerCase();
    if (low.includes('update')) return { kind: 'update', icon: '↻', label: 'Open Updates →', run: () => { toolTab = 'updates'; go('tools', 'updates'); } };
    if (low.includes('removed') || low.includes('saved') || low.includes('asset') || low.includes('gallery')) return { kind: 'asset', icon: '▦', label: 'Open Gallery →', run: () => go('gallery') };
    if (low.includes('comfyui') || low.includes('ollama') || low.includes('vram')) return { kind: 'engine', icon: '●', label: 'Open Home →', run: () => go('home') };
    if (low.includes('workshop') || low.includes('preview')) return { kind: 'workshop', icon: '◈', label: 'Open Workshop →', run: () => go('workshop') };
    return { kind: 'info', icon: 'i', label: '', run: null };
  }
  function sanitizeNotify(raw) {
    // Include helpful non-sensitive details while stripping Windows/POSIX file paths
    const clean = String(raw || '').replace(/[A-Za-z]:\\[^\s]+/g, '[path]').replace(/\/(?:Users|home|tmp)\/[^\s]+/g, '[path]').trim();
    return clean.slice(0, 180) || 'Atelier AI has an update.';
  }
  function alert(text, native = null, jid = null) {
    const msg = String(text || '').trim();
    if (!msg) return;
    const act = inferAction(msg, jid);
    history.unshift({ text: msg, time: new Date().toLocaleTimeString(), jid, kind: act.kind, icon: act.icon, actionLabel: act.label });
    history.length = Math.min(80, history.length);
    const count = $('#alertCount');
    if (count) count.textContent = String(++unread);
    const body = sanitizeNotify(native || msg);
    if (localStorage.getItem('studio.notifications') !== 'off' && body) {
      const bridge = window.pywebview?.api;
      if (bridge?.notify) Promise.resolve(bridge.notify(body)).catch(() => {});
      else if (window.Notification?.permission === 'granted') new Notification('Atelier AI', { body });
    }
  }
  function inbox() {
    unread = 0; $('#alertCount').textContent = '';
    const notifOn = localStorage.getItem('studio.notifications') !== 'off';
    const d = studioDialog('Alerts', `
      <div class="alert-toolbar">
        <label class="alert-toggle"><input type="checkbox" ${notifOn ? 'checked' : ''}><span>Desktop notifications</span></label>
        <button class="btn sm" id="alertClearBtn" ${history.length ? '' : 'disabled'}>Clear all</button>
      </div>
      <p class="hint" style="margin:6px 0 10px">Click any alert to jump directly to its panel. Notifications show concise details without prompts or local paths.</p>
      <div class="alert-list">${history.map((e, i) => `
        <button class="alert-card ${e.kind || 'info'} ${e.actionLabel ? 'clickable' : ''}" data-row="${i}">
          <span class="alert-ico">${e.icon || 'i'}</span>
          <span class="alert-body">
            <b>${esc(e.text)}</b>
            <small>${esc(e.time)}${e.actionLabel ? ` · <span>${esc(e.actionLabel)}</span>` : ''}</small>
          </span>
        </button>`).join('') || '<div class="hint" style="padding:18px 0;text-align:center">No alerts yet.</div>'}
      </div>`);
    d.querySelector('input').onchange = async e => {
      localStorage.setItem('studio.notifications', e.target.checked ? 'on' : 'off');
      if (e.target.checked && !window.pywebview?.api?.notify && window.Notification) await Notification.requestPermission();
    };
    const clr = d.querySelector('#alertClearBtn');
    if (clr) clr.onclick = () => { history.length = 0; d.close(); inbox(); };
    const snapshot = history.slice();
    d.querySelectorAll('[data-row]').forEach(b => {
      const e = snapshot[b.dataset.row];
      const act = inferAction(e.text, e.jid);
      if (act.run) b.onclick = () => { d.close(); act.run(); };
    });
  }
  function track(list) {
    let changed = false;
    for (const j of list) {
      const previous = _prevJobStatuses[j.id];
      if (initialized && previous !== j.status) {
        changed = true;
        const label = j.engine + ' · ' + j.status;
        const errShort = j.error ? ' — ' + String(j.error).slice(0, 90) : '';
        const detail = j.status === 'completed'
          ? `${j.engine} job finished successfully. Click to inspect output.`
          : j.status === 'failed'
            ? `${j.engine} job failed${errShort}. Click to view log.`
            : `${j.engine} job is now ${j.status}.`;
        toast(label + errShort, detail, j.id);
      }
      _prevJobStatuses[j.id] = j.status;
    }
    initialized = true;
    return changed;
  }
  async function scan(force=false) {
    if(scanning||(!force&&(page!=='chat'||Date.now()-lastScan<60000||document.hidden)))return;
    scanning=true;lastScan=Date.now();
    try {
      const next=await api('local-models');
      const fingerprint=s=>JSON.stringify(Object.values(s?.models||{}).flat().map(m=>[m.name,m.bytes,m.ready]));
      const changed=fingerprint(next)!==fingerprint(localScan);
      localScan=next;
      if(changed||force) {
        if(page==='chat'&&!sending){
          if(composerCkpt&&!next.models.checkpoints.some(m=>m.name===composerCkpt)&&!next.models.diffusion_models.some(m=>'diff:'+m.name===composerCkpt&&m.ready))composerCkpt='';
          render();
        }
        toast(changed?'Installed models refreshed':'Model inventory is current');
      }
    } catch(e){if(force)toast(e.message);} finally{scanning=false;}
  }
  async function hydrate(messages) {
    const ids=new Set(),missing=new Set();
    for(const m of messages) {
      const meta=json(m.meta);
      for(const jid of meta.job_ids||[meta.job_id])if(jid&&!jobs.some(j=>j.id===jid))missing.add(jid);
      Object.values(meta.results||{}).flat().forEach(id=>ids.add(id));
      if(meta.source_id)ids.add(meta.source_id);
    }
    const more=await Promise.all([...ids].filter(id=>!asset(id)).map(id=>api('assets/'+encodeURIComponent(id)).catch(()=>null)));
    for(const a of more)if(a?.id&&!asset(a.id))assets.push(a);
    const old=await Promise.all([...missing].map(id=>api('jobs/'+encodeURIComponent(id)).catch(()=>null)));
    for(const j of old)if(j?.id&&!jobs.some(x=>x.id===j.id))jobs.push(j);
  }
  async function details(id) {
    const d=studioDialog('Job details','<div class="job-info">Loading…</div><pre class="event-log"></pre>');
    async function tick() {
      try {
        const [j,l]=await Promise.all([api('jobs/'+id),api('jobs/'+id+'/log')]);
        if(!d.open)return;
        const p=json(j.payload),model=Object.values(p.workflow||{}).find(n=>n.inputs?.unet_name||n.inputs?.ckpt_name)?.inputs;
        d.querySelector('.job-info').textContent=[j.engine,j.status,j.id,model?.unet_name||model?.ckpt_name,j.error].filter(Boolean).join(' · ');
        d.querySelector('pre').textContent=l.log||'No log entries yet.';
        if(['queued','running','paused','cancel_requested'].includes(j.status))setTimeout(()=>{if(d.open)tick();},3000);
      } catch(e){d.querySelector('.editor-error').textContent=e.message;}
    }
    await tick();
  }
  function options(a,meta) {
    const m=localScan?.models||{}, kind=media(a);
    const p=meta.recipe||meta.options||{};
    const ref=p.asset_id||p.attachment_ids?.[0];
    const locked=p.profile_id||p.pose_asset_id||Object.keys(p.wardrobe||{}).length;
    const list=[];
    if(kind==='image'&&!p.painted_mask&&p.mode!=='edit')
      for(const model of m.checkpoints||[])if(!model.family||['SDXL','Unknown'].includes(model.family))list.push([model.name,model.name]);
    for(const x of m.diffusion_models||[]) {
      if(!x.ready||/low[-_]noise/i.test(x.name))continue;
      if(kind==='image'&&(locked||(ref?!['qwen_image_edit'].includes(x.family):!['flux','krea2','z_image'].includes(x.family))))continue;
      if(kind==='video') {
        if(!['wan_ti2v','wan_i2v','wan_camera','minimax_h3_fl2va','minimax_h3_ref2va'].includes(x.family))continue;
        if(!ref&&!p.profile_id&&!['wan_ti2v','minimax_h3_fl2va'].includes(x.family))continue;
        if(p.profile_id&&!ref&&!x.family.startsWith('minimax'))continue;
        if(p.h3_mode&&p.h3_mode!=='classic'&&x.family!=='minimax_h3_fl2va')continue;
      }
      if(kind==='3d'&&x.family!=='trellis2')continue;
      if(['image','video','3d'].includes(kind))list.push(['diff:'+x.name,x.label+' · '+x.name]);
    }
    const settings=json(a.metadata).settings||{};
    const current=Object.values(settings.workflow||{}).map(n=>n.inputs?.unet_name||n.inputs?.ckpt_name).filter(Boolean);
    if(p.checkpoint)current.push(p.checkpoint.replace(/^diff:/,''));
    return list.filter(([key])=>!current.includes(key.replace(/^diff:/,'')));
  }
  function buttons(a,mid='') {
    if(!a||media(a)==='file')return '';
    const extra = media(a)==='video'
      ? `<button class="btn sm primary" onclick="studioSuite.openVideoTools(assets.find(x=>x.id==='${a.id}'))">↑ Upscale / Video Tools</button>`
      : media(a)==='3d'
        ? `<button class="btn sm primary" onclick="studioSuite.open3dViewer('${a.id}','${esc(a.name)}')">⬡ View 3D</button>`
        : '';
    return `${extra}<button class="btn sm" onclick="activity.actions('${a.id}','${mid}')">${mid?'Compare / Retry':'Compare'}</button>`;
  }
  function actions(id,mid) {
    const a=asset(id);
    if(!a)return toast('This file is no longer in Gallery.');
    const meta=json(chatMessages.find(m=>m.id===mid)?.meta);
    const candidates=assets.filter(b=>b.id!==id&&media(b)===media(a));
    const prior=source(a,meta);
    const models=mid?options(a,meta):[];
    const original=prior&&chatMessages.find(msg=>msg.role==='assistant'&&
      (msg.meta?.job_ids||[msg.meta?.job_id]).some(j=>j&&outputs(msg.meta,j).some(b=>b.id===prior)));
    const canReturn=original&&(meta.recipe?.painted_mask||meta.recipe?.mode==='edit'||meta.options?.mode==='edit');
    const recipe=meta.recipe||meta.options||{};
    const prompt=recipe.prompt||meta.user_prompt||(media(a)==='3d'&&meta.source_id?'3D mesh':null);
    const d=studioDialog('Compare or retry',`<p>${esc(a.name)}</p>
      ${candidates.length?`<label>Before<select class="field" id="prior">${candidates.map(b=>`<option value="${esc(b.id)}" ${prior===b.id?'selected':''}>${esc(b.name)}</option>`).join('')}</select></label><button class="btn" id="split">Compare with this result</button>`:'<p>Choose another output of this type once it exists.</p>'}
      ${mid?'<h3>Retry with another model</h3>':''}
      ${canReturn?'<button class="btn" id="original">Retry the original before this edit</button>':''}
      ${models.length&&prompt?`<p class="hint">One new job with the original request and references. A different model can interpret the same seed differently.</p><select class="field" id="alternate">${models.map(([k,v])=>`<option value="${esc(k)}">${esc(v)}</option>`).join('')}</select>
      <details><summary>Original request</summary><p>${esc(prompt)}</p></details>
      <button class="btn primary" id="reroute">Generate one alternative</button>`:!mid?'':'<p class="hint">No compatible automatic retry for this input. Use a matching Workshop workflow.</p>'}`);
    const earlier=d.querySelector('#original');
    if(earlier)earlier.onclick=()=>{d.close();actions(prior,original.id);};
    const split=d.querySelector('#split');
    if(split)split.onclick=()=>{const before=asset(d.querySelector('#prior').value);d.close();compare(before,a);};
    const retry=d.querySelector('#reroute');
    if(retry)retry.onclick=()=>{
      if(sending||pendingFiles.length||attachPose||$('#composerInput')?.value.trim())return toast('Finish or clear the current draft before retrying.');
      const checkpoint=d.querySelector('#alternate').value;
      const mode=media(a)==='video'?'video':media(a)==='3d'?'3d':recipe.painted_mask||checkpoint.includes('qwen_image_edit')?'edit':recipe.profile_id||Object.keys(recipe.wardrobe||{}).length?'character':'image';
      const seed=json(json(a.metadata).settings).params?.seed??meta.seed??recipe.seed;
      d.close();
      sendChat({...recipe,...(media(a)==='3d'&&meta.source_id?{asset_id:recipe.asset_id||meta.source_id}:{}),prompt,checkpoint,mode,seed,batch:1,review_attempts:1,compare_id:id,auto_director:false});
    };
  }
  function compare(before,after) {
    if(!before||!after)return;
    const kind=media(after),overlap=['image','video'].includes(kind);
    const tag=a=>{
      const src='/api/assets/'+encodeURIComponent(a.id)+'/file';
      if(kind==='image')return '<img alt="Comparison" src="'+src+'">';
      if(kind==='3d')return '<studio-model data-id="'+esc(a.id)+'"></studio-model>';
      return '<'+kind+' controls preload="metadata" src="'+src+'"></'+kind+'>';
    };
    const d=studioDialog('Before / After',`<div class="comparison-names"><span>${esc(before.name)}</span><span>${esc(after.name)}</span></div>
      <div class="${overlap?'wb-compare':'compare-pair'}">${tag(before)}${tag(after)}</div>
      ${overlap?'<input aria-label="Comparison divider" type="range" value="50" style="width:100%">':''}
      ${kind==='video'?'<button class="btn">Play / pause both</button> <button class="btn">Sync to first</button>':''}`);
    d.classList.add('comparison');
    if(overlap)d.querySelector('input').oninput=e=>d.querySelector('.wb-compare').style.setProperty('--split',e.target.value+'%');
    if(kind==='video') {
      const [x,y]=d.querySelectorAll('video');y.muted=true;
      const [play,sync]=d.querySelectorAll('.wb-compare ~ button');
      sync.onclick=()=>{y.currentTime=x.currentTime;};
      play.onclick=()=>{if(!x.paused||!y.paused){x.pause();y.pause();}else{sync.click();Promise.all([x.play(),y.play()]).catch(()=>{x.pause();y.pause();});}};
      x.ontimeupdate=()=>{if(!y.paused&&Math.abs(y.currentTime-x.currentTime)>.25)y.currentTime=x.currentTime;};
    }
  }
  async function link(id) {
    try {
      const cid=activeChatId||(await api('chats','POST',{title:'Studio jobs'})).id;
      await api('chats/'+cid+'/jobs/'+id,'POST',{});
      chats=await api('chats');
      await openChat(cid);
      document.querySelector('[data-job="'+id+'"]')?.scrollIntoView({block:'center'});
    } catch(e){toast(e.message);}
  }
  function shot() {
    const input=$('#composerInput');
    if(!input||sending)return;
    toggleComposerMenu(false);
    const d=studioDialog('Video direction',`
      <p class="hint">Add only the directions you want. This edits the draft without submitting a job.</p>
      <label>Subject and action<textarea rows="3"></textarea></label>
      <label>Keep consistent<input class="field" placeholder="Identity, outfit, location or materials"></label>
      <label>Camera and focus<input class="field" placeholder="Framing, lens and movement"></label>
      <label>Timeline<input class="field" placeholder="Describe each beat in seconds"></label>
      <label>Sound and dialogue<input class="field" placeholder="Optional directions"></label>
      <label>Frame<select class="field"><option value="">Keep prompt framing</option><option>Horizontal 16:9</option><option>Vertical 9:16</option></select></label>
      <button class="btn primary" id="useShot">Apply to draft</button>`);
    const brief=d.querySelector('textarea');
    brief.value=input.value;
    d.querySelector('#useShot').onclick=()=>{
      const notes=[...d.querySelectorAll('input')].map((el,i)=>el.value.trim()&&
        ['Preserve','Camera','Action beats','Audio'][i]+' - '+el.value.trim());
      input.value=[brief.value.trim(),d.querySelector('select').value,...notes].filter(Boolean).join('\n');
      composerMode='video';
      const text=input.value;d.close();render();$('#composerInput').value=text;$('#composerInput').focus();
    };
  }
  return {shot,link,outputs,track,alert,inbox,details,buttons,actions,scan,hydrate,options};
})();
