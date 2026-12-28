"""Studio-owned downloads and setup. Only explicit, confirmed, bounded jobs can run."""
from __future__ import annotations
import importlib.util, json, os, re, shutil, subprocess, sys, threading, time, uuid
from pathlib import Path, PurePosixPath
from . import core

# Models are curated, not arbitrary URLs. The Hub reports exact revision, files, sizes and license.
MODELS = {
 'kimodo': ('nvidia/Kimodo-SOMA-RP-v1.2', 'Animation', 'SOMA text-to-motion; separate gated text encoder may be needed.'),
 'flowhmr': ('fafsaf1/flowhmr-0.46B','Animation','RESEARCH ONLY: pretrained weights explicitly non-commercial.'),
 'gemx': ('nvidia/GEM-X','Animation','Choose only the body/video files required by the official setup guide.'),
 'ace': ('ACE-Music/ACE-Music-V1-Flash','Music','Prefer native ACE installation; Hub files alone do not configure its service.'),
 'minimax_h3': ('Comfy-Org/MiniMax-H3','Cinematic','Native ComfyUI 0.30+ video + stereo audio; W6A8 + NVFP4 Qwen3-VL-32B recommended for 16 GB VRAM.'),
 'ltx': ('Lightricks/LTX-2.5','Cinematic','Select NVFP4 distilled transformer and compatible components only; not a complete runtime.'),
 'trellis': ('microsoft/TRELLIS-image-large','3D','Additional dependencies/checkpoints needed.'),
 'indicf5': ('ai4bharat/IndicF5','Audio','Review terms and reference voice consent.'),
 'kokoro': ('hexgrad/Kokoro-82M','Audio','For English TTS select config.json, kokoro-v1_0.pth, voices/af_heart.pt and license.'),
 'whisper': ('Systran/faster-whisper-small','Audio','Multilingual CPU transcription; select config.json, model.bin, tokenizer.json, vocabulary.txt and license/README.'),
 'stableaudio': ('stabilityai/stable-audio-open-1.0','Audio','Gated model; review commercial terms.'),
}
SOURCES = {
 'kimodo':'https://github.com/nv-tlabs/kimodo.git',
 'flowhmr':'https://github.com/flowhmr/flowhmr.git',
 'gemx':'https://github.com/NVlabs/GEM-X.git',
 'ltx':'https://github.com/Lightricks/LTX-Desktop.git',
 'trellis':'https://github.com/microsoft/TRELLIS.git',
 'unirig':'https://github.com/VAST-AI-Research/UniRig.git',
 'indicf5':'https://github.com/AI4Bharat/IndicF5.git',
 'demucs':'https://github.com/facebookresearch/demucs.git',
 'ace':'https://github.com/ACE-Music/ACE-Music-V1-Flash.git',
}
RUNTIMES = {'kimodo','whisper','kokoro','demucs'}
PLAN_TTL=1800
_plans={}; _lock=threading.Lock()
WEIGHT_EXT={'.safetensors','.gguf','.ckpt','.pth','.pt','.onnx','.bin','.npz','.h5'}
def roots():
    cfg=core.settings()
    from . import local_models
    shared=local_models.default_model_dir()
    engines=Path(cfg.get('engine_root') or core.DATA/'engines').expanduser().resolve()
    return shared,engines

def hub_cache():
    return Path(core.settings().get('hub_cache_dir') or roots()[0]/'StudioHubCache').expanduser().resolve()

def existing_parent(path):
    while not path.exists(): path=path.parent
    return path

def inventory():
    root,eng=roots(); files=[]; count=0; total=0; truncated=False
    if root.is_dir():
        # Do not follow junctions/symlinks. Cache snapshots are aliases, not extra files.
        for directory,dirs,names in os.walk(root,followlinks=False):
            dirs[:]=[d for d in dirs if d not in {'StudioHubCache','.cache','.git','__pycache__'} and not (Path(directory)/d).is_symlink() and not getattr(Path(directory)/d,'is_junction',lambda:False)()]
            for name in names:
                p=Path(directory)/name
                if p.suffix.lower() not in WEIGHT_EXT:continue
                try:
                    if not p.is_file():continue
                    size=p.stat().st_size;count+=1;total+=size
                    if len(files)<1500:files.append({'path':str(p),'bytes':size})
                    else:truncated=True
                except OSError:continue
    usage=shutil.disk_usage(existing_parent(root))
    cached=[]
    cache=hub_cache()
    if cache.is_dir():
        for p in cache.glob('models--*'):
            if p.is_dir():
                for snap in (p/'snapshots').glob('*'):
                    if snap.is_dir():cached.append({'repo':p.name.removeprefix('models--').replace('--','/',1),'revision':snap.name,'path':str(snap),'files':sum(1 for f in snap.rglob('*') if f.is_file())})
    return {'model_root':str(root),'engine_root':str(eng),'free_bytes':usage.free,'hub_cache':str(cache),'hub_free_bytes':shutil.disk_usage(existing_parent(cache)).free,'weight_count':count,'weight_bytes':total,'files':files,'truncated':truncated,'cached_snapshots':cached}

def model_catalog():
    return [dict(id=k,repo=v[0],group=v[1],note=v[2],url='https://huggingface.co/'+v[0]) for k,v in MODELS.items()]

def _hub():
    try:import huggingface_hub as hf
    except ImportError:raise ValueError('Hugging Face client missing. Run the update installer to install it.')
    return hf

def _file_safe(name):
    p=PurePosixPath(name)
    return bool(name and not p.is_absolute() and '..' not in p.parts and '\\' not in name and ':' not in name and not name.startswith('-'))

def inspect_model(key):
    if key not in MODELS:raise ValueError('Unknown model')
    hf=_hub();repo=MODELS[key][0]
    info=hf.HfApi().model_info(repo,files_metadata=True,timeout=30)
    rev=info.sha
    if not rev or not re.fullmatch(r'[a-f0-9]{40}',rev):raise ValueError('Hub did not provide a pinned commit')
    card=info.card_data
    license=getattr(card,'license',None) or 'unknown'
    if isinstance(license,list):license=', '.join(license)
    result=[]
    for f in info.siblings or []:
        name=f.rfilename
        if not _file_safe(name):continue
        cached=hf.try_to_load_from_cache(repo,name,revision=rev,cache_dir=str(hub_cache()))
        size=f.size if isinstance(f.size,int) and f.size>=0 else None
        if isinstance(cached,str) and Path(cached).is_file() and size is not None:
            present=Path(cached).stat().st_size==size
        else:present=False
        result.append(dict(name=name,bytes=size,cached=present))
    return {'id':key,'repo':repo,'revision':rev,'license':str(license),'gated':info.gated,'files':result,'note':MODELS[key][2]}

def prepare_download(key, names):
    info=inspect_model(key)
    if not isinstance(names,list) or not names or len(names)>500 or any(not isinstance(n,str) for n in names):raise ValueError('Select 1–500 explicit files')
    available={f['name']:f for f in info['files']}
    names=list(dict.fromkeys(names))
    if any(n not in available for n in names):raise ValueError('Selection contains unknown files')
    selected=[available[n] for n in names]
    if any(f['bytes'] is None for f in selected):raise ValueError('Cannot estimate unknown file sizes; selection rejected')
    need=sum(f['bytes'] for f in selected if not f['cached'])
    free=shutil.disk_usage(existing_parent(hub_cache())).free
    # Extra safety margin for Hub's temporary data, especially Xet.
    reserve=max(512*1024**2,int(need*.15))
    if need and free<need+reserve:raise ValueError('Not enough disk space including download safety margin')
    token=uuid.uuid4().hex
    plan={'key':key,'repo':info['repo'],'revision':info['revision'],'license':info['license'],'gated':info['gated'],'files':selected,'download_bytes':need,'total_bytes':sum(f['bytes'] for f in selected),'free_bytes':free,'cache_dir':str(hub_cache()),'restricted':key=='flowhmr'}
    with _lock:
        for k,v in list(_plans.items()):
            if time.monotonic()-v[0]>PLAN_TTL:_plans.pop(k,None)
        if len(_plans)>=20:raise ValueError('Too many active plans; wait or restart Studio')
        _plans[token]=(time.monotonic(),plan)
    return {'token':token,**plan}

def accept_plan(token):
    with _lock:item=_plans.pop(token,None)
    if not item or time.monotonic()-item[0]>PLAN_TTL:raise ValueError('Plan expired. Review the files again.')
    return item[1]

def ace_executable():
    cfg=core.settings()
    fallback=Path(r'E:\AI-Studio\ACE Music\acemusic.exe' if not core.PORTABLE and os.name=='nt' else '/nonexistent/acemusic')
    path=Path(cfg.get('ace_exe') or fallback).expanduser()
    if path.is_file():return path.resolve()
    which=shutil.which('acemusic')
    if which:return Path(which).resolve()
    raise ValueError('Set the existing ACE Music executable path in Engine Manager')

def engine_path(key):
    cfg=core.settings();base=roots()[1]/key
    return Path(cfg.get(key+'_dir') or (base/'repo' if key in SOURCES and key not in {'ace','demucs'} else base)).expanduser().resolve(),Path(cfg.get(key+'_python') or base/'.venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')).expanduser().resolve()

def engine_status():
    rows=[]
    for k in sorted(set(SOURCES)|RUNTIMES):
        base,py=engine_path(k)
        row={'id':k,'source':SOURCES.get(k),'directory':str(base),'python':str(py),'directory_exists':base.is_dir(),'python_exists':py.is_file(),'setup_supported':k in RUNTIMES,'source_clone_supported':k in SOURCES,'runtime_managed':(roots()[1]/k/'studio-managed.json').is_file(),'adapter':k in {'kimodo','flowhmr','gemx','ace','whisper','kokoro','demucs'},'validated':False}
        if k=='ace':
            try:row['executable']=str(ace_executable())
            except ValueError:row['executable']=None
        rows.append(row)
    return rows

def environment():
    env=os.environ.copy();cache=hub_cache()
    env['HF_HUB_CACHE']=str(cache)
    env['TORCH_HOME']=str(cache.parent/'StudioTorch')
    env['PYTHONUNBUFFERED']='1'
    # limit Xet's separate chunk cache; standard Hub cache still retains downloaded files
    env['HF_XET_CHUNK_CACHE_SIZE_BYTES']='0'
    return env

PACKAGES={'git':'Git.Git','python':'Python.Python.3.11','ffmpeg':'Gyan.FFmpeg','ollama':'Ollama.Ollama'}

def validate_action(key,action):
    if action=='install_tool' and key in PACKAGES:return
    if action=='clone' and key in SOURCES:return
    if action in {'setup','repair'} and key in RUNTIMES:return
    if action=='probe' and key in RUNTIMES|{'flowhmr','gemx'}:return
    if key=='ace' and action in {'version','download_plan','native_setup','native_download','service_stop'}:return
    raise ValueError('This action has no implemented recipe')

def setup_payload(key,action):
    validate_action(key,action)
    return {'key':key,'action':action}

def model_snapshot(key):
    cfg=core.settings()
    required={'whisper':['config.json','model.bin','tokenizer.json','vocabulary.txt'],'kokoro':['config.json','kokoro-v1_0.pth','voices/af_heart.pt']}.get(key,[])
    value=cfg.get(key+'_model')
    if value:
        p=Path(value).expanduser().resolve()
        if not p.is_dir():raise ValueError(f'{key} model folder does not exist')
        missing=[f for f in required if not (p/f).is_file()]
        if missing:raise ValueError(f'{key} model folder is missing required file(s): {", ".join(missing)}')
        return p
    repo=MODELS[key][0]
    candidates=list((hub_cache()/('models--'+repo.replace('/','--'))/'snapshots').glob('*'))
    candidates=[p for p in candidates if p.is_dir() and all((p/f).is_file() for f in required)]
    if not candidates:raise ValueError(f'Download the required {key} files in Engine Manager or set its existing local model folder.')
    return max(candidates,key=lambda p:p.stat().st_mtime)
