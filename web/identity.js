// Local profile editor and draft-only mask painter. Opening either never queues a job.
function studioDialog(title, body) {
  const d = document.createElement('dialog');
  d.className = 'studio-editor';
  d.setAttribute('aria-label', title);
  d.innerHTML = '<header><h2>'+esc(title)+'</h2><button class="btn" aria-label="Close">×</button></header>'+body+
    '<div class="editor-error" role="alert"></div>';
  d.querySelector('header button').onclick = () => d.close();
  d.onclose = () => d.remove();
  document.body.appendChild(d);
  d.showModal();
  return d;
}

async function uploadEditorFile(file) {
  const form = new FormData();
  form.append('file',file);
  const res = await fetch('/api/upload?chat=true',{method:'POST',headers:studioAuthHeaders(),body:form});
  const data = await res.json();
  if (!res.ok) throw Error(data.detail || 'Upload failed');
  return data.asset;
}

function editIdentity(pid='', fromChat=false) {
  if (sending) return;
  const current = profiles.find(p=>p.id===pid);
  if (pid && !current) return toast('Character unavailable');
  const saved = current?.payload || {};
  const refs = fromChat ? pendingFiles.map(f=>f.asset.id) : [...(saved.face_refs || [])];
  const d = studioDialog(current?'Edit identity':'Save identity',
    '<label>Character name<input id="faceName" maxlength="120" placeholder="Choose a distinctive name"></label>'+
    '<p>Use 1–3 centered photos of the same face. Try a front view and a slight turn. Photos stay in your Studio library.</p>'+
    '<div class="face-strip"></div><label class="btn">Add photos<input hidden type="file" multiple accept=".png,.jpg,.jpeg,.webp,.bmp"></label>'+
    '<label>Face strength <output></output><input type="range" min="0.3" max="1" step="0.01"></label>'+
    '<small>Lower for more freedom of pose. Higher for more resemblance.</small>'+
    '<label>Consistent features (optional)<textarea placeholder="Hair, eye color, distinctive features"></textarea></label>'+
    '<footer><button class="btn primary">Save'+(fromChat?' and use in Chat':' identity')+'</button></footer>');
  const q = s=>d.querySelector(s);
  const photoInput = q('input[type=file]'), save = q('footer button'), strength = q('input[type=range]');
  q('#faceName').value=current?.name || '';
  q('textarea').value=saved.identity || '';
  strength.value=saved.face_strength ?? .72;
  strength.oninput=()=>q('output').textContent=Number(strength.value).toFixed(2);
  strength.oninput();
  function draw() {
    q('.face-strip').innerHTML = refs.map(id=>'<div><img src="/api/assets/'+encodeURIComponent(id)+'/file" alt="Face reference"><button aria-label="Remove photo">×</button></div>').join('');
    q('.face-strip').querySelectorAll('button').forEach((b,i)=>b.onclick=()=>{refs.splice(i,1);draw();});
    photoInput.disabled=refs.length>=3;
    save.textContent=!refs.length&&current?'Save without face photos':fromChat?'Save and use in Chat':'Save identity';
  }
  draw();
  photoInput.onchange=async()=>{
    const chosen=[...photoInput.files];
    photoInput.value='';
    if (refs.length+chosen.length>3) return q('.editor-error').textContent='Choose up to three photos total.';
    save.disabled=photoInput.disabled=true;
    q('.editor-error').textContent='Uploading…';
    try {
      for (const file of chosen) {
        if (!d.open) break;
        const asset=await uploadEditorFile(file);
        if (!refs.includes(asset.id)) refs.push(asset.id);
      }
      q('.editor-error').textContent='';
    } catch(e) {q('.editor-error').textContent=e.message;}
    finally { save.disabled=false;draw(); }
  };
  save.onclick=async()=>{
    const name=q('#faceName').value.trim();
    if (!name || (!current && !refs.length)) return q('.editor-error').textContent='Add a name and at least one photo.';
    if (profiles.some(p=>p.id!==pid && p.name.toLowerCase()===name.toLowerCase()))
      return q('.editor-error').textContent='Name already used. Edit the existing character or choose another name.';
    save.disabled=true;
    try {
      const payload={...saved,name,identity:q('textarea').value.trim(),face_refs:refs,face_strength:Number(strength.value)};
      const profile=await api('profiles','POST',{id:pid||'face_'+Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join(''),name,payload});
      profiles=[profile,...profiles.filter(p=>p.id!==profile.id)];
      d.close();
      if (fromChat) {
        clearDraftFiles();
        composerProfile=profile.id;
        composerMode='character';
        composerCkpt='';
      }
      render();
      toast('Character saved');
    } catch(e) {q('.editor-error').textContent=e.message;save.disabled=false;}
  };
}

function draftImageTools() {
  if (!pendingFiles.length || pendingFiles.length>3 ||
      !pendingFiles.every(f=>f.asset && /\.(png|jpe?g|bmp|webp)$/i.test(f.name))) return '';
  const masked=!!pendingFiles[0].mask;
  const paint=pendingFiles.length===1 ? '<button class="btn sm" onclick="paintMask()">'+(masked?'Edit mask':'Paint mask')+'</button>' : '';
  return '<div class="draft-tools">'+paint+(masked?
    '<button class="btn sm" onclick="delete pendingFiles[0].mask;renderComposerChips()">Remove mask</button><small>Masked edit</small>':
    '<button class="btn sm" onclick="editIdentity(\'\',true)">Save identity</button>')+'</div>';
}

async function paintMask(aid) {
  const direct=!!aid, chat=activeChatId;
  const asset=direct && assets.find(a=>a.id===aid);
  if (sending || (direct ? !asset : pendingFiles.length!==1)) return;
  const item=direct?{asset,name:asset.name}:pendingFiles[0], img=new Image();
  img.src=item.url || '/api/assets/'+encodeURIComponent(item.asset.id)+'/file';
  try {await img.decode();} catch {return toast('Cannot open this image for painting.');}
  if ((!direct && (item!==pendingFiles[0] || pendingFiles.length!==1)) || sending || page!=='chat' || document.querySelector('dialog[open]')) return;
  const d=studioDialog(direct?'View and edit':'Paint mask',
    '<div class="mask-tools"><button class="btn" data-tool="out">-</button><button class="btn" data-tool="fit">100%</button><button class="btn" data-tool="in">+</button><button class="btn" data-tool="pan">Pan</button><button class="btn" data-tool="circle">Circle</button></div>'+
    '<p>Paint over what should change. The rest stays protected.</p>'+
    '<div class="mask-tools"><button class="btn" data-tool="paint">Brush</button><button class="btn" data-tool="erase">Eraser</button>'+
    '<label>Size <input type="range" min="1" max="140" value="32"></label>'+
    '<button class="btn" data-tool="undo">Undo</button><button class="btn" data-tool="redo">Redo</button><button class="btn" data-tool="clear">Clear</button></div>'+
    '<div class="zoom-box"><div class="mask-stage"><canvas></canvas><i></i></div></div>'+
    (direct?'<textarea rows="2" placeholder="Describe the change inside the selection"></textarea>':'')+
    '<footer><small>Apply saves the mask in this draft. Send uses Qwen Edit on this photo only.</small><button class="btn primary">Apply mask</button></footer>');
  const q=s=>d.querySelector(s), canvas=q('canvas'), ctx=canvas.getContext('2d');
  d.classList.add('image-viewer');
  const applyBtn=q('footer button');
  if (direct) {
    q('footer small').textContent='Optional: brush to edit only that area, or just type a prompt and click Apply edit.';
    applyBtn.textContent='Apply edit';
    const library=document.createElement('button');
    library.className='btn';library.textContent='Open in Gallery';
    library.onclick=()=>{d.close();openAsset(aid);};
    q('footer').prepend(library);
    const parent=chatMessages.find(m=>m.role==='assistant'&&
      (m.meta?.job_ids||[m.meta?.job_id]).some(j=>j&&activity.outputs(m.meta,j).some(a=>a.id===aid)));
    if(parent){
      const compare=document.createElement('button');
      compare.className='btn';compare.textContent='Compare / Retry';
      compare.onclick=()=>{d.close();activity.actions(aid,parent.id);};
      q('footer').prepend(compare);
    }
  }
  const tool=name=>q('[data-tool='+name+']');
  const scale=Math.min(1,2048/Math.max(img.naturalWidth,img.naturalHeight));
  canvas.width=Math.max(1,Math.round(img.naturalWidth*scale));
  canvas.height=Math.max(1,Math.round(img.naturalHeight*scale));
  const stage=q('.mask-stage'), ring=q('i');
  stage.style.aspectRatio=canvas.width+'/'+canvas.height;
  stage.style.width='min(100%, '+(55*canvas.width/canvas.height)+'vh)';
  stage.style.backgroundImage='url("'+img.src+'")';
  const strokes=[...(item.mask?.strokes||[])], redo=[];
  let erase=false, active=null, mode=direct?'pan':'paint', drag=null, zoom=1;
  const box=q('.zoom-box');
  const fitWidth=Math.min(box.clientWidth,innerHeight*.55*canvas.width/canvas.height);
  function magnify(factor,e) {
    const old=stage.getBoundingClientRect(), outer=box.getBoundingClientRect();
    const px=e?.clientX ?? outer.left+box.clientWidth/2, py=e?.clientY ?? outer.top+box.clientHeight/2;
    zoom=Math.min(10,Math.max(.25,factor));
    stage.style.width=fitWidth*zoom+'px';
    const r=stage.getBoundingClientRect();
    box.scrollLeft+=r.left+(px-old.left)*r.width/old.width-px;
    box.scrollTop+=r.top+(py-old.top)*r.height/old.height-py;
    tool('fit').textContent=Math.round(zoom*100)+'%';
  }
  tool('in').onclick=()=>magnify(zoom*1.3);
  tool('out').onclick=()=>magnify(zoom/1.3);
  tool('fit').onclick=()=>magnify(1);
  box.onwheel=e=>{e.preventDefault();magnify(zoom*(e.deltaY<0?1.15:1/1.15),e);};
  magnify(1);
  function select(value) {
    mode=value;erase=mode==='erase';
    canvas.style.cursor=mode==='pan'?'grab':'crosshair';
    ring.style.display='none';
    for(const name of ['paint','erase','pan','circle']) tool(name).classList.toggle('primary',name===value);
  }
  function segment(s,a,b) {
    ctx.globalCompositeOperation=s.erase?'destination-out':'source-over';
    ctx.lineCap=ctx.lineJoin='round';
    ctx.lineWidth=s.size;
    ctx.strokeStyle=ctx.fillStyle='#ff7044';
    ctx.beginPath();
    if (a===b) {ctx.arc(a.x,a.y,s.size/2,0,2*Math.PI);ctx.fill();}
    else {ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.stroke();}
  }
  function refresh() {
    ctx.clearRect(0,0,canvas.width,canvas.height);
    for (const s of strokes) {
      if (s.clear) ctx.clearRect(0,0,canvas.width,canvas.height);
      else if(s.circle) {
        const a=s.points[0],b=s.points.at(-1);
        ctx.globalCompositeOperation='source-over';ctx.fillStyle='#ff7044';ctx.beginPath();
        ctx.ellipse((a.x+b.x)/2,(a.y+b.y)/2,Math.abs(a.x-b.x)/2,Math.abs(a.y-b.y)/2,0,0,Math.PI*2);ctx.fill();
      }
      else s.points.forEach((p,i)=>segment(s,s.points[i-1]||p,p));
    }
    tool('undo').disabled=!strokes.length;
    tool('redo').disabled=!redo.length;
  }
  select(mode);refresh();
  for(const name of ['paint','erase','pan','circle']) tool(name).onclick=()=>select(name);
  tool('undo').onclick=()=>{if(strokes.length)redo.push(strokes.pop());refresh();};
  tool('redo').onclick=()=>{if(redo.length)strokes.push(redo.pop());refresh();};
  tool('clear').onclick=()=>{strokes.push({clear:true});redo.length=0;refresh();};
  d.onkeydown=e=>{
    if ((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='z') {
      e.preventDefault();tool(e.shiftKey?'redo':'undo').click();
    }
  };
  function point(e) {
    const r=canvas.getBoundingClientRect(), x=e.clientX-r.left, y=e.clientY-r.top;
    const size=Number(q('input').value);
    Object.assign(ring.style,{display:['pan','circle'].includes(mode)?'none':'block',left:x+'px',top:y+'px',width:size+'px',height:size+'px'});
    return {x:x*canvas.width/r.width,y:y*canvas.height/r.height};
  }
  canvas.onpointerdown=e=>{
    if (!e.isPrimary || e.button!==0 || active) return;
    canvas.setPointerCapture(e.pointerId);
    const p=point(e);
    if(mode==='pan'){drag=[e.clientX,e.clientY,box.scrollLeft,box.scrollTop];return;}
    active={circle:mode==='circle',erase,size:Number(q('input').value)*canvas.width/canvas.getBoundingClientRect().width,points:[p]};
    strokes.push(active);redo.length=0;segment(active,p,p);
  };
  canvas.onpointermove=e=>{
    if (!e.isPrimary) return;
    const p=point(e);
    if(drag){box.scrollLeft=drag[2]+drag[0]-e.clientX;box.scrollTop=drag[3]+drag[1]-e.clientY;return;}
    if(active?.circle){active.points[1]=p;refresh();return;}
    if (active) {segment(active,active.points.at(-1),p);active.points.push(p);}
  };
  canvas.onpointerleave=()=>ring.style.display='none';
  canvas.onlostpointercapture=()=>{drag=null;active=null;refresh();};
  applyBtn.onclick=()=>{
    q('.editor-error').textContent='';
    const out=document.createElement('canvas');
    out.width=canvas.width;out.height=canvas.height;
    const dest=out.getContext('2d');
    dest.drawImage(canvas,0,0);
    const pixels=dest.getImageData(0,0,out.width,out.height);
    let any=false;
    for (let i=0;i<pixels.data.length;i+=4) {
      const v=pixels.data[i+3];
      if (v) any=true;
      pixels.data[i]=pixels.data[i+1]=pixels.data[i+2]=v;
      pixels.data[i+3]=255;
    }
    if(direct){
      const instruction=q('textarea').value.trim();
      if(!instruction)return q('.editor-error').textContent='Describe your edit first.';
      if(applyBtn.disabled)return;
      applyBtn.disabled=true;
      const runSend=async (maskId=null)=>{
        try{
          if(!d.open || chat!==activeChatId) { applyBtn.disabled=false; return; }
          const payload={
            mode:'edit',
            painted_mask:Boolean(maskId),
            auto_director:false,
            attachment_ids:maskId?[aid,maskId]:[aid],
            prompt:instruction,
            ...reviewOptions(),
          };
          const reply=await api('chats/'+chat+'/send','POST',payload);
          if(!reply.job) throw Error(reply.assistant_message?.content||'Could not queue edit.');
          d.close();await refreshAll();
        }catch(err){q('.editor-error').textContent=err.message;applyBtn.disabled=false;}
      };
      if(!any){
        // Prompt-only full-image edit via Qwen Image Edit — no brushing required!
        runSend(null);
        return;
      }
      dest.putImageData(pixels,0,0);
      out.toBlob(async blob=>{
        if(!d.open) return;
        if(!blob){ q('.editor-error').textContent='Could not save this mask.'; applyBtn.disabled=false; return; }
        item.mask={strokes,file:new File([blob],'brush-mask.png',{type:'image/png'})};
        try{
          const mask=await uploadEditorFile(item.mask.file);
          await runSend(mask.id);
        }catch(err){q('.editor-error').textContent=err.message;applyBtn.disabled=false;}
      },'image/png');
      return;
    }
    if (!any) return q('.editor-error').textContent='Paint an area before applying the mask.';
    dest.putImageData(pixels,0,0);
    out.toBlob(async blob=>{
      if (!d.open) return;
      if (!blob) return q('.editor-error').textContent='Could not save this mask.';
      item.mask={strokes,file:new File([blob],'brush-mask.png',{type:'image/png'})};
      d.close();renderComposerChips();$('#composerInput')?.focus();
    },'image/png');
  };
}
