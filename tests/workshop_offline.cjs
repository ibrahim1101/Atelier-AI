// No server, desktop window, model calls or file uploads.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const calls = [], errors = [];
const ctx = {
  localStorage:{ getItem(){},setItem(){} }, assets:[], profiles:[], page:'workshop',
  window:{pywebview:{api:{reveal_asset(){}}}}, esc:String, $:()=>null,
  toast:m=>errors.push(m), render(){}, go(){}, refreshAll(){}, openChat(){},
  async api(path,method,payload) {
    calls.push({path,payload});
    if(path==='chats') return {id:'mock'};
    if(path==='comfyui/node-types') return ['CLIPTextEncode'];
    if(path==='comfyui/validate') return {placeholders:['prompt']};
  }
};
vm.runInNewContext(fs.readFileSync('web/workshop.js','utf8')+'\nthis.b=bench',ctx);
const b=ctx.b;
const tick=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  b.set('Hair','locked-value'); b.set('lockHair',true); b.shuffle();
  assert.match(b.view(),/locked-value/);
  for(const k of ['Costume','Prop','Sheet','Compare','3D','Workflow','Character']) {
    b.tab(k); assert.ok(b.view().includes('Workshop'));
  }
  assert.match(b.location({stored_path:'test.glb'}),/Show in folder/);
  assert.equal(calls.length,0);
  b.set('profile','saved'); b.set('ref','inactive'); b.generate(); await tick();
  assert.equal(calls[1].path,'chats/mock/send');
  assert.equal(calls[1].payload.asset_id,null);
  assert.equal(calls[1].payload.profile_id,'saved');
  b.use();
  b.load({name:'mock',text:async()=>JSON.stringify({1:{class_type:'CLIPTextEncode',inputs:{text:'old'}}})});
  await tick(); b.bind(0,'prompt'); b.queue(); await tick();
  assert.equal(calls.at(-1).path,'jobs',errors.join(' '));
  assert.equal(calls.at(-1).payload.payload.workflow[1].inputs.text,'{{prompt}}');
  b.set('ref','unused'); b.queue(); await tick();
  assert.equal(calls.filter(c=>c.path==='jobs').length,1);
  assert.match(errors.at(-1),/unused image/);
  b.tab('Character');
  b.set('Jawline',90); b.set('Leg length',-50);
  assert.match(b.view(),/very angular jawline/);
  assert.match(b.view(),/short leg length/);
  b.set('garment','coat'); b.set('fabric','cloth');
  ctx.crypto=require('node:crypto').webcrypto;
  ctx.confirm=()=>true;
  const sent=[];
  ctx.api=async(path,method,payload)=>{
    if(path==='chats')return {id:'fixture'};
    sent.push(payload);return {job:{id:'mock'}};
  };
  b.generate(true);await tick();
  assert.equal(sent.length,3);
  assert.equal(new Set(sent.map(x=>x.seed)).size,1);
  assert.equal(sent[1].wardrobe.garment,'coat');
  assert.equal(sent[2].wardrobe.fabric,'cloth');
  assert.match(sent[2].prompt,/rear view only/);
  assert.match(sent[0].prompt,/front view only/);
  b.zero('Face');assert.doesNotMatch(b.view(),/very angular jawline/);
  console.log('Offline Workshop checks passed');
})();
