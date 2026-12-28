import * as T from './three.module.min.js';
import { GLTFLoader } from './GLTFLoader.js';
import { OrbitControls } from './OrbitControls.js';

function dispose(root) {
  root.traverse(o=>{
    o.geometry?.dispose();
    for(const m of [o.material].flat().filter(Boolean)) {
      for(const value of Object.values(m)) if(value?.isTexture) {
        value.image?.close?.();
        value.dispose();
      }
      m.dispose();
    }
  });
}

class StudioModel extends HTMLElement {
  connectedCallback() {
    this.abort=new AbortController();
    this.load(this.abort.signal).catch(e=>{
      if(this.isConnected) {
        this.cleanup?.();
        this.textContent='Preview unavailable. '+e.message;
      }
    });
  }
  disconnectedCallback() { this.abort.abort(); this.cleanup?.(); }
  async load(signal) {
    this.textContent='Loading model…';
    const response=await fetch('/api/assets/'+encodeURIComponent(this.dataset.id)+'/file',{signal});
    if(!response.ok) throw Error('Check the Gallery file.');
    const manager=new T.LoadingManager();
    manager.setURLModifier(url=>{
      if(!/^(blob:|data:)/i.test(url)) throw Error('Use a GLB with embedded textures and buffers.');
      return url;
    });
    const {scene:object,animations}=await new GLTFLoader(manager).parseAsync(await response.arrayBuffer(),'');
    if(signal.aborted) return dispose(object);
    this.cleanup=()=>dispose(object);
    const box=new T.Box3().setFromObject(object);
    const radius=box.getBoundingSphere(new T.Sphere()).radius;
    if(!Number.isFinite(radius)||radius<=0) throw Error('No visible mesh.');
    const root=new T.Group();
    object.position.sub(box.getCenter(new T.Vector3()));
    root.add(object); root.scale.setScalar(1/radius);
    const scene=new T.Scene(), camera=new T.PerspectiveCamera(40,1,.01,150);
    const keyLight=new T.DirectionalLight(0xfff3db,2.4);
    keyLight.position.set(3,5,4);
    const rimLight=new T.DirectionalLight(0x60a5fa,0.8);
    rimLight.position.set(-4,2,-3);
    const hemi=new T.HemisphereLight(0xffffff,0xbec8df,2);
    scene.add(root,keyLight,rimLight,hemi);
    const renderer=new T.WebGLRenderer({antialias:true});
    renderer.setPixelRatio(Math.min(devicePixelRatio,2));
    renderer.toneMapping=T.ACESFilmicToneMapping;
    renderer.toneMappingExposure=1.05;
    renderer.setClearColor(0x161b24);
    this.innerHTML='<div class="stage"></div><div class="wb-row"><button class="btn sm">Reset</button><select class="mini-select" title="Lighting preset"><option value="studio">Studio</option><option value="warm">Warm</option><option value="rim">Rim</option><option value="cyber">Cyber</option></select><label><input type="checkbox"> Wireframe</label><label><input type="checkbox"> Turntable</label><small></small></div><small>Drag to orbit · Hover or toggle Turntable · Scroll to zoom</small>';
    const stage=this.firstChild;
    stage.append(renderer.domElement);
    const controls=new OrbitControls(camera,renderer.domElement);
    controls.minDistance=.12; controls.maxDistance=40;
    const draw=()=>renderer.render(scene,camera);
    const lightSel=this.querySelector('select');
    const LIGHTING={
      studio:{k:[0xfff3db,2.4],r:[0x9bb8ff,0.6],h:[0xffffff,0xbec8df,2.0],bg:0x161b24},
      warm:{k:[0xffd2a1,2.9],r:[0xe59164,1.1],h:[0xfff0dd,0x4a3528,1.5],bg:0x181310},
      rim:{k:[0xffffff,1.1],r:[0x60a5fa,3.2],h:[0x9fb8df,0x11151d,0.9],bg:0x0b0e15},
      cyber:{k:[0xf472b6,2.2],r:[0x22d3ee,2.6],h:[0x312e81,0x090b10,1.2],bg:0x090812},
    };
    lightSel.onchange=()=>{
      const p=LIGHTING[lightSel.value]||LIGHTING.studio;
      keyLight.color.setHex(p.k[0]); keyLight.intensity=p.k[1];
      rimLight.color.setHex(p.r[0]); rimLight.intensity=p.r[1];
      hemi.color.setHex(p.h[0]); hemi.groundColor.setHex(p.h[1]); hemi.intensity=p.h[2];
      renderer.setClearColor(p.bg); draw();
    };
    function reset() {
      controls.target.set(0,0,0);
      camera.position.set(0,.2,3.3/Math.min(1,camera.aspect));
      controls.update(); draw();
    }
    const observer=new ResizeObserver(()=>{
      const {clientWidth:w,clientHeight:h}=stage;
      if(!w||!h) return;
      renderer.setSize(w,h);
      camera.aspect=w/h; camera.updateProjectionMatrix(); reset();
    });
    observer.observe(stage);
    this.querySelector('button').onclick=reset;
    const [wire,spin]=this.querySelectorAll('input');
    wire.onchange=()=>{
      object.traverse(o=>{if(o.isMesh) for(const m of [o.material].flat()) m.wireframe=wire.checked;});
      draw();
    };
    controls.addEventListener('change',draw);
    const setSpin=on=>{ controls.autoRotate=on; renderer.setAnimationLoop(on?()=>controls.update():null); };
    spin.onchange=()=>setSpin(spin.checked);
    stage.addEventListener('pointerenter',()=>{ if(!spin.checked) setSpin(true); });
    stage.addEventListener('pointerleave',()=>{ if(!spin.checked) setSpin(false); });
    this.cleanup=()=>{
      observer.disconnect(); renderer.setAnimationLoop(null);
      controls.dispose(); dispose(object); renderer.dispose(); renderer.forceContextLoss();
    };
    reset();
    this.querySelector('small').textContent=renderer.info.render.triangles.toLocaleString()+' triangles · '+animations.length+' clips';
  }
}
customElements.define('studio-model',StudioModel);
