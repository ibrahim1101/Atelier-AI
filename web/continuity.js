let videoPlan='classic', keepDetails='', maxAttempts=2;
function reviewOptions() {
  return {review_details:keepDetails.trim(),review_attempts:maxAttempts};
}
function studioOptions() {
  return '<div class="plus-row"><label>Video continuity</label><select class="mini-select" onchange="videoPlan=this.value;renderComposerChips()">'+
    Object.entries({classic:'Auto / Single Shot',motion:'Motion Continuity',bridge:'Bridge Anchors',preview:'Draft Preview'}).map(([k,v])=>
      '<option value="'+k+'" '+(videoPlan===k?'selected':'')+'>'+v+'</option>').join('')+'</select></div>'+
    '<div class="plus-row"><label>Identity check</label><select class="mini-select" onchange="maxAttempts=Number(this.value);renderComposerChips()">'+
    [1,2,3,4].map(i=>'<option '+(maxAttempts===i?'selected':'')+' value="'+i+'">'+i+' attempt'+(i===1?'':'s')+'</option>').join('')+'</select></div>'+
    '<input class="keep-details" maxlength="300" placeholder="Keep face, outfit… (blank = auto)" value="'+esc(keepDetails)+'" oninput="keepDetails=this.value;renderComposerChips()">';
}
function planChips(){
  return (videoPlan!=='classic'?'<span class="attach-chip">Continuity: '+esc(videoPlan)+'<button onclick="videoPlan=\'classic\';render()">×</button></span>':'')+
    (keepDetails.trim()?'<span class="attach-chip" title="'+esc(keepDetails)+'">Review · max '+maxAttempts+'<button onclick="keepDetails=\'\';render()">×</button></span>':'');
}
function timelineActions(meta,status) {
  if(!meta.timeline)return '';
  const action=(text,val)=>'<button class="btn sm" onclick="timelineJob(\''+meta.job_id+'\','+val+','+meta.timeline+')">'+text+'</button>';
  if(['failed','interrupted','cancelled'].includes(status)) return action('Resume saved takes',0);
  if(status!=='completed')return '';
  return action('Refine 720p',1280)+action('Refine 1080p',1920)+action('Repair section',-1);
}
async function timelineJob(id,width,count) {
  let section=null;
  if(width<0){
    section=Number(prompt('Which section (1 to '+count+')? This also rebuilds dependent transitions.'));
    if(!Number.isInteger(section)||section<1||section>count)return;
    width=0;
  }
  if(!confirm('Queue GPU work using the saved H3 timeline?'))return;
  try {
    await api('chats/'+activeChatId+'/timeline/'+id,'POST',{width,section});
    await refreshAll();
  } catch(e){toast(e.message);}
}
function rangeEditor(id) {
  const asset=assets.find(a=>a.id===id),chat=activeChatId;
  if(!asset)return;
  const video=/\.(mp4|mov|webm|mkv|m4v)$/i.test(asset.stored_path);
  const d=studioDialog('Edit a time range',
    '<div class="range-stage">'+(video?'<video playsinline></video><div class="selection-box"></div>':'<audio></audio>')+'</div>'+
    '<div class="mask-tools"><button class="btn" data-play>Play / pause</button><input type="range" min="0" max="1" step=".01" value="0"><output>0.00s</output></div>'+
    '<div class="mask-tools"><button class="btn" data-in>Mark start</button><input type="number" min="0" step=".01" value="0"><button class="btn" data-out>Mark end</button><input type="number" min="0" step=".01"></div>'+
    '<label>Edit<select><option value="extract">Save only this range</option><option value="mute">Mute range</option><option value="quieter">Reduce volume by half</option><option value="louder">Raise volume by 40%</option>'+
    (video?'<option value="blur">Blur a fixed rectangle</option>':'')+'</select></label>'+
    '<p>Mark the start and end on the timeline.'+(video?' For blur, drag a rectangle on the paused video. It stays in place.':'')+'</p>'+
    '<footer><small>FFmpeg saves a new copy. No model call.</small><button class="btn primary" disabled>Save edit</button></footer>');
  const q=s=>d.querySelector(s),player=q('audio,video'),seek=q('[type=range]'),save=q('footer button');
  const [start,end]=d.querySelectorAll('[type=number]');
  let box=null,origin=null;
  player.onloadedmetadata=()=>{seek.max=player.duration;end.value=player.duration.toFixed(3);save.disabled=false;};
  player.ontimeupdate=()=>{seek.value=player.currentTime;q('output').textContent=player.currentTime.toFixed(2)+'s';};
  player.onerror=()=>q('.editor-error').textContent='This format cannot be previewed here.';
  player.src='/api/assets/'+encodeURIComponent(id)+'/file';
  player.preload='metadata';
  q('[data-play]').onclick=()=>player.paused?player.play():player.pause();
  seek.oninput=()=>{player.pause();player.currentTime=Number(seek.value);};
  q('[data-in]').onclick=()=>start.value=player.currentTime.toFixed(3);
  q('[data-out]').onclick=()=>end.value=player.currentTime.toFixed(3);
  d.addEventListener('close',()=>{player.pause();player.removeAttribute('src');player.load();});
  if(video){
    function pos(e){const r=player.getBoundingClientRect();return [(e.clientX-r.left)/r.width,(e.clientY-r.top)/r.height].map(v=>Math.min(1,Math.max(0,v)));}
    player.onpointerdown=e=>{player.pause();player.setPointerCapture(e.pointerId);origin=pos(e);q('select').value='blur';};
    player.onpointermove=e=>{
      if(!origin)return;
      const [x,y]=pos(e),[a,b]=origin;
      box=[Math.min(a,x),Math.min(b,y),Math.abs(x-a),Math.abs(y-b)];
      ['left','top','width','height'].forEach((k,i)=>q('.selection-box').style[k]=box[i]*100+'%');
      q('.selection-box').style.display='block';
    };
    player.onlostpointercapture=()=>origin=null;
    q('select').onchange=()=>q('.selection-box').style.display=box&&q('select').value==='blur'?'block':'none';
  }
  save.onclick=async()=>{
    const effect=q('select').value;
    if(!(start.value&&end.value&&+start.value>=0&&+start.value<+end.value&&+end.value<=player.duration+.01) || (effect==='blur'&&!box))
      return q('.editor-error').textContent='Check the time range and select a rectangle for blur.';
    save.disabled=true;player.pause();
    try {
      await api('chats/'+chat+'/edit-range/'+id,'POST',{effect,start:+start.value,end:+end.value,box});
      d.close();await refreshAll();
    }catch(e){save.disabled=false;q('.editor-error').textContent=e.message;}
  };
}
