// No Studio process or service. Exercise the chat controls with synthetic records.
const assert=require('node:assert/strict');
const vm=require('node:vm'),fs=require('node:fs');
const ctx={assets:[],jobs:[],_prevJobStatuses:{},$(){return null;},toast:(...args)=>events.push(args),
  localScan:{models:{checkpoints:[{name:'custom',family:'SDXL'},{name:'movie',family:'LTX'}],diffusion_models:[
    {name:'z',family:'z_image',ready:true},{name:'edit',family:'qwen_image_edit',ready:true},
    {name:'ref',family:'minimax_h3_ref2va',ready:true},{name:'fl',family:'minimax_h3_fl2va',ready:true},
    {name:'wan',family:'wan_i2v',ready:true},{name:'mesh',family:'trellis2',ready:true}]}}};
const events=[];
vm.runInNewContext(fs.readFileSync('web/activity.js','utf8')+'\nthis.mod=activity',ctx);
const a=ctx.mod;
const img={id:'file',stored_path:'photo.png',metadata:'{}'};
const video={stored_path:'clip.mp4'};
const keys=(file,recipe)=>Array.from(a.options(file,{recipe}),x=>x[0]);
assert.deepEqual(keys(img,{}),['custom','diff:z']);
assert.deepEqual(keys(img,{checkpoint:'diff:z'}),['custom']);
assert.deepEqual(keys(img,{profile_id:'test'}),['custom']);
assert.deepEqual(keys(img,{painted_mask:true,attachment_ids:['a','b']}),['diff:edit']);
assert.deepEqual(keys(video,{}),['diff:fl']);
assert.deepEqual(keys(video,{asset_id:'a'}),['diff:ref','diff:fl','diff:wan']);
assert.deepEqual(keys(video,{asset_id:'a',h3_mode:'bridge'}),['diff:fl']);
assert.deepEqual(keys({stored_path:'model.glb'},{}),['diff:mesh']);
assert.deepEqual(keys({stored_path:'track.wav'},{}),[]);
ctx.assets.push(img);
assert.equal(a.outputs({results:{j:['file']}},'j')[0],img);
a.track([{id:'old',engine:'fixture',status:'completed'}]);
assert.equal(events.length,0);
a.track([{id:'new',engine:'fixture',status:'queued'}]);
a.track([{id:'new',engine:'fixture',status:'completed'}]);
a.track([{id:'new',engine:'fixture',status:'completed'}]);
assert.equal(events.length,2);
assert.equal(events[1][2],'new');
console.log('Chat routing, comparison source and alert checks passed');
