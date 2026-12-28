"""Read-only model inspection. Never deserialize checkpoint weights."""
from functools import lru_cache
from pathlib import Path
import json
import math
import shutil
import platform
import psutil

@lru_cache(maxsize=256)
def checkpoint_kind(path, size, modified):
    p = Path(path)
    if p.suffix.lower() == '.safetensors':
        try:
            with p.open('rb') as stream:
                length = int.from_bytes(stream.read(8), 'little')
                if 0 < length <= min(size-8, 16*1024*1024):
                    header = json.loads(stream.read(length))
                    meta = header.get('__metadata__', {})
                    arch = str(meta.get('modelspec.architecture','')).lower()
                    if 'ltx' in arch or any('patchify_proj' in k for k in header):
                        return 'LTX'
                    if any('final_linear_video.' in k for k in header):
                        return 'Video'
                    if any('lora_down.weight' in k for k in header):
                        return 'LoRA adapter'
                    if 'flux' in arch or any('double_blocks.' in k for k in header):
                        return 'FLUX'
                    if 'refiner' in arch:
                        return 'Refiner'
                    if (
                        any('conditioner.embedders.1.' in k for k in header)
                        or any('label_emb.' in k for k in header)
                        or 'stable-diffusion-xl' in arch
                        or 'sdxl' in arch
                    ):
                        return 'SDXL'
                    if any('cond_stage_model.transformer.text_model.' in k for k in header):
                        return 'SD1'
        except (ValueError, OSError, AttributeError, RecursionError):
            pass
    name = p.stem.lower()
    for token, kind in [
        ('ltx-', 'LTX'),
        ('flux', 'FLUX'),
        ('refiner', 'Refiner'),
        ('sdxl', 'SDXL'),
        ('juggernaut-xl', 'SDXL'),
        ('juggernautxl', 'SDXL'),
        ('realvisxl', 'SDXL'),
        ('cyberrealisticxl', 'SDXL'),
        ('lustify', 'SDXL'),
        ('pony', 'SDXL'),
        ('illustrious', 'SDXL'),
    ]:
        if token in name:
            return kind
    return 'Unknown'


def vram_tier(size_bytes: int, total_vram_mb: int = 0) -> dict[str, str]:
    """LU-inspired hardware compatibility tier badge for a model file."""
    gb = max(0.0, float(size_bytes) / (1024 ** 3))
    vram_gb = (total_vram_mb / 1024.0) if total_vram_mb > 0 else 16.0
    # Leave ~2.5 GB headroom for activations/VAE/desktop compositor
    usable = max(2.0, vram_gb - 2.5)
    if gb <= 0:
        return {'tier': 'unknown', 'label': 'Size unknown'}
    if gb <= usable * 0.58:
        return {'tier': 'fast', 'label': 'Fast in VRAM'}
    if gb <= usable:
        return {'tier': 'fit', 'label': f'Fits {round(vram_gb)} GB'}
    if gb <= vram_gb * 1.45:
        return {'tier': 'offload', 'label': 'Needs Offload'}
    return {'tier': 'heavy', 'label': 'Heavy · Offload'}

def hardware(gpus=None, budget=None):
    from . import core
    if gpus is None:
        gpus = core.query_gpu() or []
    gpu = gpus[0] if gpus else {}
    try:
        total = int(gpu.get('total_mb',0))
    except (ValueError,TypeError):
        total = 0
    ram = psutil.virtual_memory().total / 2**30
    capacity = total/1024
    automatic = max(1, min(128, math.floor(capacity*.9))) if total else None
    usable = min(float(budget or automatic),capacity) if total else None
    pixels = 1024 if usable is None or usable >= 9 else 832 if usable >= 6 else 640
    if ram < 12:
        pixels = min(pixels,768)
    return dict(gpus=gpus,ram=round(ram,1),cores=psutil.cpu_count(),cpu=platform.processor(),
                disk=round(shutil.disk_usage(core.DATA if core.DATA.exists() else Path.home()).free/2**30,1),
                budget=automatic, effective=usable, edge=pixels,
                tools={tool:bool(shutil.which(tool)) for tool in ['git','ffmpeg','ffprobe','ollama','py','python','winget']})

def fit(width,height,profile):
    edge = profile['edge']
    if edge >= 1024 or width*height <= edge**2:
        return width,height
    ratio = edge/math.sqrt(width*height)
    return tuple(max(64,int(v*ratio/64)*64) for v in (width,height))

LOADERS={'ckpt_name','unet_name','clip_name','clip_name1','clip_name2','vae_name',
         'ipadapter_file','control_net_name','lora_name','upscale_model','model_name'}

def resolve_graph(graph, catalog):
    """Resolve unique subfolder changes only. Never silently substitute different weights."""
    changes, missing = [], set()
    for node in graph.values():
        kind = node['class_type']
        if kind not in catalog:
            missing.add('node '+kind)
            continue
        spec = catalog[kind].get('input',{})
        for field, value in node['inputs'].items():
            if field not in LOADERS or not isinstance(value,str):
                continue
            rule = spec.get('required',{}).get(field) or spec.get('optional',{}).get(field)
            if not rule:
                continue
            choices = rule[0]
            if choices == 'COMBO' and len(rule)>1:
                choices = rule[1].get('options')
            if not isinstance(choices,list) or value in choices:
                continue
            key = value.replace('\\','/').lower()
            matches = [x for x in choices if isinstance(x,str) and x.replace('\\','/').lower()==key]
            if not matches and '/' not in key:
                matches = [x for x in choices if isinstance(x,str) and x.replace('\\','/').split('/')[-1].lower()==key]
            if len(matches)==1:
                node['inputs'][field]=matches[0]
                changes.append(value+' -> '+matches[0])
            else:
                missing.add(('ambiguous ' if matches else 'missing ')+kind+' '+value)
    if missing:
        raise ValueError('ComfyUI compatibility check — '+', '.join(sorted(missing)[:12])+'. Check Settings and ComfyUI model paths or load a compatible Workshop graph.')
    return changes

def display_adapters():
    # Windows registry inventory only. Shared-memory figures are not VRAM budgets.
    try:
        import winreg
    except ImportError:
        return []
    names=set()
    for i in range(16):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,rf'SYSTEM\CurrentControlSet\Control\Class\{{4d36e968-e325-11ce-bfc1-08002be10318}}\{i:04d}') as key:
                names.add(winreg.QueryValueEx(key,'DriverDesc')[0])
        except OSError:
            continue
    return sorted(names)


def report():
    from . import core,local_models
    scan=local_models.scan()
    models=scan['models']
    cfg=core.settings()
    with core.connect() as db:
        history='\n'.join(row[0] for row in db.execute('SELECT payload FROM jobs UNION ALL SELECT payload FROM profiles')).casefold()
    rows=[]
    for category in ('checkpoints','diffusion_models','loras'):
        for f in models.get(category,[]):
            kind=f.get('family','LoRA')
            state='Workflow-specific'
            if category=='checkpoints':
                state={'SDXL':'Image and identity candidate','Unknown':'Verify architecture before choosing'}.get(kind,'Custom workflow')
            elif category=='diffusion_models':
                state='Detected dependencies' if f.get('ready') else 'Missing dependencies or unsupported family'
                if kind in ('other','qwen_image'):
                    state='Custom workflow'
            used=Path(f['name']).name.casefold() in history or f['name']==cfg.get('default_checkpoint')
            rows.append(dict(name=f['name'],kind=kind,state=state,referenced=used,gb=round(f['bytes']/2**30,2)))
    from . import engine_manager
    return dict(adapters=display_adapters(), installers=engine_manager.PACKAGES,
                runtimes=[e['id'] for e in engine_manager.engine_status() if e['setup_supported'] and not e['python_exists']],
                hardware=hardware(budget=cfg.get('vram_budget_gb')),rows=rows,
                broken=[x['name'] for x in scan['broken']],counts=scan['counts'])
