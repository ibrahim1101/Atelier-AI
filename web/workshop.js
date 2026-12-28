// Keep designs local to this webview. Only asset IDs are persisted for references.
const bench = (() => {
  const traits = {
    Character: {
      Face:'angular|oval|round|square jaw', Eyes:'hazel|amber|grey|dark brown',
      Hair:'braided|short curls|shaved|long and straight', Build:'lean|athletic|stocky|broad shoulders',
      Outfit:'streetwear|field jacket|armour|tailored suit', Pose:'relaxed stance|A-pose|running|T-pose'
    },
    Costume: {
      Silhouette:'fitted|oversized|layered', Top:'bomber jacket|tunic|breastplate',
      Bottom:'cargo trousers|pleated skirt|greaves', Footwear:'boots|trainers|sandals',
      Accessories:'belt|satchel|gauntlets', Fabric:'denim|linen|leather|silk'
    },
    Prop: {
      Object:'backpack|sword|helmet|radio', Shape:'geometric|organic|streamlined',
      Material:'bronze|oak|steel|ceramic', Finish:'polished|weathered|matte', Detail:'engraved|riveted|painted'
    }
  };
  const common = {Palette:'earth tones|indigo and gold|monochrome', View:'front|rear|three-quarter|side',
    Style:'photorealistic|stylized game art|anime|ink drawing', Background:'neutral studio|city street|forest'};
  const key = 'studio.workshop.v1';
  let state = {};
  try { state = JSON.parse(localStorage.getItem(key)) || {}; } catch {}
  let mode = 'Character', graph = null, bindings = [], busy = false;
  let previewAssetId = null, previewChatId = null, previewStatus = '', previewBusy = false;
  const data = () => state[mode] ||= {};
  const fields = () => ({...traits[mode], ...common});
  function save() {
    try { localStorage.setItem(key, JSON.stringify(state)); }
    catch { toast('Storage full. Changes will last for this session only.'); }
  }
  function run(fn) {
    if (busy) return;
    busy = true;
    return Promise.resolve().then(fn).catch(e=>toast(e.message)).finally(()=>{busy=false;});
  }
  function prompt(angle) {
    const d = angle ? {...data(),View:angle+" view only, orthographic single subject"} : data();
    return [angle&&d.View,d.brief,...(mode==="Prop"?[]:proportions(d)), {Character:'Full body character concept, head to toe', Costume:'Full outfit design, head to toe', Prop:'Game asset concept, entire object visible'}[mode],
      ...Object.keys(fields()).filter(k=>d[k]&&!(angle&&k==='View')).map(k=>k+' '+d[k])].filter(Boolean).join(', ');
  }
  function set(k,v) {
    data()[k] = v;
    save();
    if ($('#benchPrompt')) $('#benchPrompt').textContent = prompt();
  }
  function shuffle() {
    for (const [k,choices] of Object.entries(fields())) {
      if (data()['lock'+k]) continue;
      const pool = choices.split('|').filter(v=>v!==data()[k]);
      data()[k] = pool[Math.floor(Math.random()*pool.length)];
    }
    save(); render();
  }
  let hoverPop = null;
  function showHover(aid, name, ev) {
    hideHover();
    if (!aid) return;
    const p = document.createElement('div');
    p.className = 'ws-hover-pop';
    p.innerHTML = `<img src="/api/assets/${encodeURIComponent(aid)}/file" alt=""><small>${esc(name || '')}</small>`;
    document.body.appendChild(p);
    const x = Math.min(ev.clientX + 14, window.innerWidth - 172);
    const y = Math.min(ev.clientY - 170, window.innerHeight - 190);
    p.style.left = Math.max(8, x) + 'px';
    p.style.top = Math.max(8, y) + 'px';
    hoverPop = p;
  }
  function hideHover() { if (hoverPop) { hoverPop.remove(); hoverPop = null; } }
  function openVisualPicker(k, title) {
    hideHover();
    const imgs = assets.filter(a => /\.(png|webp|jpe?g)$/i.test(a.stored_path));
    const d = studioDialog(`Pick ${title} (${imgs.length} images)`, `
      <input id="wspQ" placeholder="Search images…" style="width:100%;margin-bottom:10px">
      <div class="gp-grid" id="wspGrid"></div>`);
    const grid = d.querySelector('#wspGrid');
    const draw = (q = '') => {
      const needle = q.trim().toLowerCase();
      const list = needle ? imgs.filter(a => String(a.name || '').toLowerCase().includes(needle)) : imgs;
      grid.innerHTML = list.map(a => `
        <button class="gp-card ${data()[k]===a.id?'selected':''}" data-aid="${esc(a.id)}">
          <div class="gp-thumb"><img loading="lazy" src="/api/assets/${encodeURIComponent(a.id)}/file" alt="${esc(a.name)}"></div>
          <span title="${esc(a.name)}">${esc(a.name)}</span>
        </button>`).join('') || '<div class="hint" style="padding:16px">No matching images.</div>';
      grid.querySelectorAll('[data-aid]').forEach(b => {
        b.onclick = () => { set(k, b.dataset.aid); d.close(); render(); };
      });
    };
    d.querySelector('#wspQ').oninput = e => draw(e.target.value);
    draw();
  }
  function picker(k,title) {
    const id = data()[k];
    const imgs = assets.filter(a=>/\.(png|webp|jpe?g)$/i.test(a.stored_path));
    return `<div class="wb-pick"><strong>${title}</strong>
      ${id ? `<img alt="${title}" src="/api/assets/${encodeURIComponent(id)}/file">` : ''}
      <div class="ws-thumb-strip">${imgs.slice(0, 18).map(a => `<button type="button" class="ws-thumb-btn ${id===a.id?'active':''}" title="${esc(a.name)}" onpointerenter="bench.showHover('${esc(a.id)}','${esc(a.name)}',event)" onpointermove="bench.showHover('${esc(a.id)}','${esc(a.name)}',event)" onpointerleave="bench.hideHover()" onclick="bench.hideHover();bench.set('${k}','${esc(a.id)}');render()"><img loading="lazy" src="/api/assets/${encodeURIComponent(a.id)}/file" alt=""></button>`).join('')}</div>
      <div class="flex" style="gap:6px;width:100%">
        <select class="field" style="flex:1" aria-label="${title}" onchange="bench.set('${k}',this.value);render()">
          <option value="">${id?'Remove reference':'Choose from Gallery'}</option>
          ${id&&!assets.some(a=>a.id===id)?'<option selected>Saved reference</option>':''}
          ${imgs.map(a=>`<option value="${esc(a.id)}" ${id===a.id?'selected':''}>${esc(a.name)}</option>`).join('')}
        </select>
        <button type="button" class="btn sm" onclick="bench.openVisualPicker('${k}','${esc(title)}')">Browse…</button>
        <label class="btn sm">Upload<input hidden type="file" accept="image/png,image/jpeg,image/webp" onchange="bench.upload('${k}',this.files[0])"></label>
      </div></div>`;
  }
  function upload(k,file) {
    const target = data();
    if (file) run(async()=>{
      const a = await uploadEditorFile(file);
      target[k]=a.id;
      if (!assets.some(x=>x.id===a.id)) assets.unshift(a);
      save(); if(page==='workshop') render();
    });
  }
  function design() {
    const d=data();
    return `<div class="wb-grid"><section>
      ${collection()}<h3>${mode} brief</h3>
      <textarea class="field" rows="3" placeholder="Describe your design and what to preserve" oninput="bench.set('brief',this.value)">${esc(d.brief)}</textarea>
      <div class="wb-row"><button class="btn sm" onclick="bench.shuffle()">Shuffle unlocked traits</button>
      <span class="hint">Check a lock to keep a trait during shuffle.</span></div>
      <div class="wb-fields">${Object.entries(fields()).map(([k,v])=>`
        <div class="wb-field-item"><div class="wb-field-head"><label for="wb${k}">${k}</label>
        <label class="wb-lock"><input type="checkbox" ${d['lock'+k]?'checked':''} onchange="bench.set('lock${k}',this.checked)"> Lock</label></div>
        <input class="field" id="wb${k}" list="opt${k}" placeholder="Choose or type" value="${esc(d[k])}" oninput="bench.set('${k}',this.value)">
        <datalist id="opt${k}">${v.split('|').map(x=>`<option value="${x}">`).join('')}</datalist></div>`).join('')}</div>
      ${mode==='Prop'?'':sliders(d)}
      </section><section>
      <div class="wb-preview-box">
        ${previewAssetId
          ? `<img alt="Workshop preview" src="/api/assets/${encodeURIComponent(previewAssetId)}/file" onclick="openAsset('${esc(previewAssetId)}')">`
          : `<div class="wb-preview-empty">${previewBusy ? '⏳ Generating preview…' : '<span>◈</span><small>Click <b>Preview Here</b> to iterate without leaving Workshop</small>'}</div>`}
        ${previewStatus ? `<div class="hint" style="margin-top:6px">${esc(previewStatus)}</div>` : ''}
        ${previewAssetId ? `<div class="wb-row" style="margin-top:8px">
          <button class="btn primary sm" onclick="bench.useInChat()">Use in Chat</button>
          ${previewChatId ? `<button class="btn sm" onclick="openChat('${esc(previewChatId)}')">Open thread</button>` : ''}
          <button class="btn sm" onclick="openAsset('${esc(previewAssetId)}')">Gallery</button>
        </div>` : ''}
      </div>
      ${mode!=='Prop'?`<label>Saved identity<select class="field" onchange="bench.set('profile',this.value);render()"><option value="">No identity</option>
      ${profiles.map(p=>`<option value="${esc(p.id)}" ${p.id===d.profile?'selected':''}>${esc(p.name)}</option>`).join('')}</select></label>`:''}
      ${d.profile?'<p class="hint">Using the saved identity. Clear it to use a separate reference.</p>':picker('ref','Reference image')}
      ${mode==='Prop'?'':`<details ${d.garment||d.fabric?'open':''}><summary>Clothing &amp; fabric references</summary><p class="hint">Uses your reference images to guide garments &amp; texture.</p>${picker('garment','Garment cut')}${picker('fabric','Fabric texture')}</details>`}
      <h3 style="margin:10px 0 4px">Generation prompt</h3><p id="benchPrompt" class="wb-prompt-box">${esc(prompt())}</p>
      <div class="wb-row">
        <button class="btn primary" onclick="bench.previewHere()" ${previewBusy?'disabled':''}>${previewBusy ? 'Generating…' : 'Preview Here'}</button>
        <button class="btn" onclick="bench.generate()">Generate in Chat</button>
        <button class="btn sm" onclick="bench.generate(true)">3 Views</button>
        <button class="btn sm" onclick="bench.use()">Workflow</button>
      </div>
      <p class="hint" style="margin-top:6px">Tweak sliders &amp; click <b>Preview Here</b> to iterate live, then <b>Use in Chat</b> when happy.</p>
      </section></div>`;
  }
  const ranges={
    Face:{'Eye size':['small','large'],'Eye spacing':['close-set','wide-set'],'Brow thickness':['fine','thick'],
      'Nose width':['narrow','wide'],'Cheekbones':['soft','prominent'],'Jawline':['rounded','angular'],'Lips':['thin','full']},
    Body:{'Height':['short','tall'],'Shoulders':['narrow','broad'],'Arm length':['short','long'],
      'Torso length':['short','long'],'Waist':['narrow','wide'],'Leg length':['short','long'],'Musculature':['slender','muscular']}
  };
  function proportions(d) {
    return Object.values(ranges).flatMap(group=>Object.entries(group).flatMap(([k,ends])=>{
      const v=Number(d[k]||0);
      return v?[(Math.abs(v)>65?'very ':Math.abs(v)<30?'slightly ':'')+ends[Number(v>0)]+' '+k.toLowerCase()]:[];
    }));
  }
  function sliders(d) {
    return Object.entries(ranges).map(([name,group])=>`<details><summary>${name} proportions</summary>
      <div class="wb-slider-grid">${Object.entries(group).map(([k,ends])=>`<label class="wb-range">${k}
      <output>${Number(d[k]||0)}</output><input type="range" min="-100" max="100" step="5" value="${Number(d[k]||0)}"
      oninput="this.previousElementSibling.value=this.value;bench.set('${k}',Number(this.value))">
      <span>${ends[0]}</span><span>${ends[1]}</span></label>`).join('')}</div>
      <button class="btn sm" onclick="bench.zero('${name}')">Reset ${name.toLowerCase()}</button></details>`).join('');
  }
  function zero(group) {
    Object.keys(ranges[group]).forEach(k=>data()[k]=0); save(); render();
  }
  function collection() {
    const list=state.library||[];
    return `<details><summary>Saved designs · ${list.length}</summary>
      <div class="wb-row"><input class="field" placeholder="Version name" maxlength="72" id="wbName">
      <button class="btn" onclick="bench.snapshot()">Save current ${mode.toLowerCase()}</button></div>
      ${list.map((x,i)=>`<div class="wb-row"><button class="btn sm" onclick="bench.restore(${i})">${esc(x.mode)} · ${esc(x.name)}</button>
      ${x.mode==='Costume'&&mode==='Character'?`<button class="btn sm" onclick="bench.dress(${i})">Apply outfit</button>`:''}
      <button class="btn sm" onclick="bench.remove(${i})">Delete</button></div>`).join('')}</details>`;
  }
  function snapshot() {
    const name=$('#wbName').value.trim();
    if(!name) return toast('Enter a version name.');
    (state.library||=[]).unshift({name,mode,values:{...data()}}); save();render();
  }
  function restore(i) {
    const x=state.library[i];
    if(!confirm('Replace the current '+x.mode+' draft with this version?')) return;
    state[x.mode]={...x.values};save();tab(x.mode);
  }
  function dress(i) {
    const v=state.library[i].values;
    data().Outfit=[v.brief,...Object.keys(traits.Costume).map(k=>v[k]),v.Palette].filter(Boolean).join(', ');
    data().garment=v.garment||'';data().fabric=v.fabric||'';save();render();
  }
  function remove(i) {
    if(confirm('Delete this saved design? Gallery files remain.')) {state.library.splice(i,1);save();render();}
  }
  function compare() {
    const d=data();
    return `<div class="wb-grid">${picker('before','Before')}${picker('after','After')}</div>
      ${d.before&&d.after?`<div class="wb-compare">
      <img alt="Before" src="/api/assets/${encodeURIComponent(d.before)}/file">
      <img alt="After" src="/api/assets/${encodeURIComponent(d.after)}/file">
      </div><input type="range" aria-label="Before and after split" style="width:100%" oninput="this.previousElementSibling.style.setProperty('--split',this.value+'%')">`:''}`;
  }
  function viewer() {
    const models=assets.filter(a=>/\.glb$/i.test(a.stored_path));
    const id=data().model||models[0]?.id;
    return `<h3>Model viewer</h3><p>Choose a self-contained GLB from Gallery or import a file.</p>
      <label class="btn">Import GLB<input type="file" hidden accept=".glb" onchange="bench.upload('model',this.files[0])"></label>
      <select class="field" aria-label="Gallery model" onchange="bench.set('model',this.value);render()">
      ${models.map(a=>`<option value="${esc(a.id)}" ${a.id===id?'selected':''}>${esc(a.name)}</option>`).join('')}</select>
      ${id?`<studio-model data-id="${esc(id)}">Loading 3D viewer…</studio-model>`:''}`;
  }
  function request(d,kind,angle,seed) {
    const wardrobe={};
    for(const key of ['garment','fabric']) if(d[key]&&kind!=='Prop') wardrobe[key]=d[key];
    return {prompt:prompt(angle),mode:d.profile||Object.keys(wardrobe).length||angle?'character':'image',
      wardrobe,profile_id:d.profile||null,asset_id:d.profile?null:d.ref||null,auto_director:false,seed};
  }
  async function previewHere() {
    if (previewBusy) return;
    const d = data();
    previewBusy = true;
    previewStatus = 'Starting preview…';
    render();
    try {
      const chat = previewChatId ? { id: previewChatId } : await api('chats', 'POST', { title: 'Workshop / ' + mode });
      previewChatId = chat.id;
      const payload = request(d, mode, null, null);
      const res = await api('chats/' + chat.id + '/send', 'POST', payload);
      const jid = res?.job?.id || res?.jobs?.[0]?.id;
      if (!jid) {
        previewStatus = res?.assistant?.content || 'Check ComfyUI & try again.';
        return;
      }
      previewStatus = 'Rendering preview…';
      if (page === 'workshop') render();
      for (let i = 0; i < 90; i++) {
        await new Promise(r => setTimeout(r, 1500));
        const j = await api('jobs/' + jid);
        if (j.status === 'completed') {
          await refreshAll();
          const hit = assets.find(a => {
            try { return JSON.parse(a.metadata || '{}').job_id === jid; } catch { return false; }
          }) || assets[0];
          if (hit) {
            previewAssetId = hit.id;
            previewStatus = 'Preview ready — tweak & regenerate, or send to Chat.';
          } else {
            previewStatus = 'Finished — open Gallery to view.';
          }
          return;
        }
        if (j.status === 'failed' || j.status === 'cancelled') {
          previewStatus = 'Preview ' + j.status + (j.error ? ': ' + j.error : '');
          return;
        }
      }
      previewStatus = 'Still running — check Queue.';
    } catch (e) {
      previewStatus = e.message || 'Preview failed.';
      toast(previewStatus);
    } finally {
      previewBusy = false;
      if (page === 'workshop') render();
    }
  }
  function useInChat() {
    if (!previewAssetId) return;
    if (typeof attachAssetId !== 'undefined') attachAssetId = previewAssetId;
    if (typeof composerPrompt !== 'undefined') composerPrompt = prompt();
    const img = assets.find(a => a.id === previewAssetId);
    if (img && typeof attachFiles !== 'undefined') {
      attachFiles = [{ id: img.id, name: img.name, kind: 'image' }];
    }
    toast('Attached preview to Chat');
    newChat().then(() => {
      if ($('#composerInput')) $('#composerInput').value = prompt();
      renderComposerChips();
    }).catch(() => go('chat'));
  }
  function generate(multi=false) {
    const d=data(), title='Workshop / '+mode;
    if(multi && !confirm('Queue three separate images in one Chat? This uses three renders.')) return;
    const seed=multi?crypto.getRandomValues(new Uint32Array(1))[0]>>>1:null;
    const requests=(multi?['front','side profile','rear']:[null]).map(a=>request(d,mode,a,seed));
    run(async()=>{
      const chat=await api('chats','POST',{title});
      try {
        for(const payload of requests) {
          const result=await api('chats/'+chat.id+'/send','POST',payload);
          if(!result?.job&&!result?.jobs?.length) break;
        }
      } finally { await refreshAll(); await openChat(chat.id); }
    });
  }

  function sheet() {
    const ids=['Front','Back','Portrait'].map(k=>data()[k]);
    run(async()=>{
      if(ids.some(x=>!x)) throw Error('Choose all three views first.');
      const images=await Promise.all(ids.map(async id=>{
        const im=new Image();
        im.src='/api/assets/'+encodeURIComponent(id)+'/file';
        await im.decode();
        return im;
      }));
      const canvas=document.createElement('canvas');
      canvas.width=3072; canvas.height=1600;
      const ctx=canvas.getContext('2d');
      ctx.fillStyle='#22252b'; ctx.fillRect(0,0,3072,1600);
      images.forEach((im,i)=>{
        const scale=Math.min(992/im.width,1568/im.height);
        const w=im.width*scale,h=im.height*scale;
        ctx.drawImage(im,i*1024+(1024-w)/2,(1600-h)/2,w,h);
      });
      const blob=await new Promise(resolve=>canvas.toBlob(resolve));
      if(!blob) throw Error('Could not export sheet.');
      const a=await uploadEditorFile(new File([blob],'Character-sheet.png',{type:'image/png'}));
      assets.unshift(a); openAsset(a.id);
    });
  }
  function workflow() {
    const d=data();
    return `<div class="wb-grid"><section>
      <h3>ComfyUI workflow</h3>
      <p>Export API format JSON from ComfyUI. Only run graphs from sources you trust. Custom nodes can execute code.</p>
      <div class="wb-row"><label class="btn">Load API JSON<input hidden type="file" accept=".json" onchange="bench.load(this.files[0])"></label>
      <button class="btn" onclick="openComfyWeb()">Open node editor</button></div>
      ${graph?`<h3>${esc(graph.name)}</h3>
      <p>${graph.types.length} node types · ${esc(graph.types.join(', '))}</p>
      <button class="btn sm" onclick="bench.check()">Check installed nodes</button>
      <p id="wbCheck" role="status">${esc(graph.report)}</p>
      <h3>Input mapping</h3><p class="hint">Keep the graph values or replace individual inputs. Existing {{placeholders}} are bound automatically.</p>
      ${bindings.map(([id,key,value,kind],i)=>`<label>${esc(id+' / '+graph.wf[id].class_type+' / '+key)}
      <select class="field" onchange="bench.bind(${i},this.value)">
        <option value="">Keep · ${esc(String(value).slice(0,70))}</option>
        ${kind.map(v=>`<option ${graph.map[i]===v?'selected':''} value="${v}">${v}</option>`).join('')}
      </select></label>`).join('')}`:'<p class="hint">Loaded graphs stay in memory for this session. Chat keeps its automatic workflow.</p>'}
      </section><section><h3>Workshop inputs</h3>
      ${['prompt','negative_prompt','seed'].map(k=>`<label>${k.replace('_',' ')}<textarea class="field" rows="${k==='prompt'?5:1}" oninput="bench.set('${k}',this.value)">${esc(d[k])}</textarea></label>`).join('')}
      ${picker('ref','Image')}
      <button class="btn primary" ${graph?'':'disabled'} onclick="bench.queue()">Run custom workflow</button>
      <p class="hint">Follow progress in Queue and find results in Gallery. Node checks verify names only.</p>
      </section></div>`;
  }
  function load(file) {
    if(!file) return;
    run(async()=>{
      graph=null; bindings=[];
      try {
        const wf=JSON.parse(await file.text());
        await api('comfyui/validate','POST',{workflow:wf});
        const types=new Set();
        for(const [id,node] of Object.entries(wf)) {
          if(typeof node.class_type!=='string'||!node.inputs||typeof node.inputs!=='object'||Array.isArray(node.inputs))
            throw Error('Invalid node '+id);
          types.add(node.class_type);
          for(const [k,v] of Object.entries(node.inputs)) {
            if(typeof v==='string' && /^(text|prompt|positive_prompt|negative_prompt|image)$/.test(k))
              bindings.push([id,k,v,k==='image'?['image']:['prompt','negative_prompt']]);
            if(typeof v==='number' && /^(noise_)?seed$/.test(k)) bindings.push([id,k,v,['seed']]);
          }
        }
        graph={wf,name:file.name,types:[...types],map:{},report:'Unchecked'};
      } finally { if(mode==='Workflow'&&page==='workshop') render(); }
    });
  }
  async function check() {
    const current=graph;
    try {
      const installed=new Set(await api('comfyui/node-types'));
      const missing=current.types.filter(t=>!installed.has(t));
      current.report=missing.length?'Missing nodes — '+missing.join(', '):'All node types found';
      return !missing.length;
    } catch(e) { current.report=e.message; return false; }
    finally { if(graph===current&&$('#wbCheck')) $('#wbCheck').textContent=current.report; }
  }
  function queue() {
    run(async()=>{
      const d={...data()}, workflow=JSON.parse(JSON.stringify(graph.wf));
      bindings.forEach(([id,k],i)=>{
        if(graph.map[i]) workflow[id].inputs[k]='{{'+graph.map[i]+'}}';
      });
      const {placeholders:keys}=await api('comfyui/validate','POST',{workflow});
      const params={prompt:d.prompt||'',negative_prompt:d.negative_prompt||''};
      if(d.seed?.trim()) {
        params.seed=Number(d.seed);
        if(!Number.isSafeInteger(params.seed)||params.seed<0) throw Error('Use a nonnegative whole seed.');
      }
      const extra=keys.filter(k=>!['prompt','negative_prompt','image','seed','width','height','steps','cfg'].includes(k));
      if(extra.length) throw Error('Set these in ComfyUI before export — '+extra.join(', '));
      if(keys.includes('image')&&!d.ref) throw Error('Select a reference image.');
      if(keys.includes('prompt')&&!params.prompt.trim()) throw Error('Enter a prompt.');
      for(const [k,v] of Object.entries({...params,image:d.ref})) {
        if(v!==undefined && v!=='' && !keys.includes(k)) throw Error('Map or clear the unused '+k+' input.');
      }
      if(!await check()) throw Error(graph.report);
      await api('jobs','POST',{engine:'comfyui',payload:{workflow,params,asset_id:d.ref||null}});
      toast('Workflow queued'); await refreshAll();
    });
  }
  function view() {
    const steps = [['Character','1. Face'],['Costume','2. Outfit'],['Prop','3. Prop'],['Sheet','4. Sheet']];
    return `<div class="wb"><h2>Workshop</h2>
      <div class="wb-row" style="margin-bottom:6px">
        ${steps.map(([k,lbl])=>`<button class="btn sm ${mode===k?'primary':''}" onclick="bench.tab('${k}')">${lbl}</button>`).join('')}
        <span style="width:1px;height:20px;background:var(--border);margin:0 4px"></span>
        ${['Compare','3D','Workflow'].map(k=>`<button class="btn sm ${mode===k?'primary':''}" onclick="bench.tab('${k}')">${k}</button>`).join('')}
      </div>
      <p class="hint" style="margin:0 0 12px">Simple flow: <b>1. Face</b> → <b>2. Outfit</b> → <b>3. Prop</b> → <b>4. Sheet</b>. Studio auto-selects compatible models &amp; settings behind the scenes.</p>
      ${mode==='3D'?viewer():mode==='Compare'?compare():mode==='Workflow'?workflow():mode==='Sheet'?`
      <p>Arrange three existing images on a 3072 × 1600 character sheet without cropping.</p>
      <div class="wb-sheet">${['Front','Back','Portrait'].map(k=>picker(k,k)).join('')}</div>
      <button class="btn primary" onclick="bench.sheet()">Save sheet to Gallery</button>`:design()}</div>`;
  }
  function tab(k) { if($('.wb')) $('.wb').scrollTop=0; mode=k; go('workshop'); }
  function use() {
    const profile=data().profile||data().garment||data().fabric;
    state.Workflow={...state.Workflow,prompt:prompt(),ref:data().profile?'':data().ref};
    save(); tab('Workflow');
    if(profile) toast('Custom graphs need their own identity and wardrobe inputs.');
  }
  function location(a) {
    return `<div class="wb-path"><small>Saved location</small><code>${esc(a.stored_path)}</code>
      <button class="btn sm" onclick="copyText(this.parentElement.querySelector('code').textContent)">Copy path</button>
      ${window.pywebview?.api?.reveal_asset?`<button class="btn sm" title="Show in File Explorer" aria-label="Show in File Explorer" onclick="bench.reveal('${a.id}')">📂 Show in folder</button>`:''}</div>`;
  }
  return {zero,restore,dress,remove,snapshot,view,tab,location,set,shuffle,upload,sheet,generate,previewHere,useInChat,use,load,queue,check,showHover,hideHover,openVisualPicker,
    bind:(i,v)=>graph.map[i]=v,reveal:id=>run(()=>window.pywebview.api.reveal_asset(id))};
})();
