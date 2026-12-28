"""Structured scanner for local AI-Studio models, apps, and incomplete downloads."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from . import core, compatibility

CATEGORIES = (
    'checkpoints',
    'diffusion_models',
    'text_encoders',
    'loras',
    'controlnet',
    'ipadapter',
    'clip_vision',
    'vae',
    'upscale_models',
    'latent_upscale_models',
    'ultralytics',
    'audio.cpp',
)
WEIGHT_EXT = {'.safetensors', '.ckpt', '.pth', '.pt', '.gguf', '.onnx', '.bin'}


def default_model_dir() -> Path:
    cfg = core.settings()
    if cfg.get('model_dir'):
        return Path(cfg['model_dir']).expanduser().resolve()
    if cfg.get('comfyui_dir'):
        base = Path(cfg['comfyui_dir']).expanduser()
        for candidate in (base/'ComfyUI'/'models', base/'models'):
            if candidate.is_dir():
                return candidate.resolve()
    if core.PORTABLE:
        return core.DATA / 'models'
    win_default = Path(r'E:\AI-Studio\Models')
    if os.name == 'nt' and win_default.is_dir():
        return win_default
    return (core.DATA / 'models').resolve()


def default_character_studio_dir() -> Path:
    cfg = core.settings()
    if cfg.get('character_studio_dir'):
        return Path(cfg['character_studio_dir']).expanduser().resolve()
    if core.PORTABLE:
        return core.DATA / 'characters'
    win_default = Path(r'E:\AI-Studio\character_studio')
    if os.name == 'nt' and win_default.is_dir():
        return win_default
    return win_default


def default_outputs_dir() -> Path:
    cfg = core.settings()
    if cfg.get('output_dir'):
        return Path(cfg['output_dir']).expanduser().resolve()
    if core.PORTABLE:
        return core.DATA / 'exports'
    win_default = Path(r'E:\AI-Studio\Outputs')
    if os.name == 'nt' and win_default.is_dir():
        return win_default
    return (core.DATA / 'exports').resolve()


def default_comfyui_dir() -> Path | None:
    cfg = core.settings()
    if cfg.get('comfyui_dir'):
        p = Path(cfg['comfyui_dir']).expanduser().resolve()
        return p if p.is_dir() else None
    if core.PORTABLE:
        return None
    for candidate in (
        Path(r'C:\AI-Studio\ComfyUI_windows_portable'),
        Path(r'E:\AI-Studio\ComfyUI_windows_portable'),
        Path(r'E:\AI-Studio\ComfyUI'),
    ):
        if os.name == 'nt' and candidate.is_dir():
            return candidate
    return None


def _classify_diffusion(name: str, models: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    low = name.lower()
    normalized = low.replace('-', '_').replace(' ', '_')
    if 'minimax' in normalized and 'h3' in normalized:
        for family in ('ref2va','fl2va'):
            if family in normalized and not low.endswith('.gguf'):
                low = 'minimax_h3_'+family+'_'+low
    if 'trellis2' in normalized or 'trellis_2' in normalized:
        low = 'trellis_2_'+low
    if 'wan2.2' in normalized or 'wan_2.2' in normalized:
        for mode in ('ti2v','i2v'):
            if mode in normalized:
                low='wan2.2_'+mode+'_'+normalized
                break
    te_names = [x['name'].lower() for x in models.get('text_encoders', [])]
    vae_names = [Path(x['name']).name.lower() for x in models.get('vae', [])]
    krea_dir = Path(r'D:\AI\Models\Krea-2-Turbo')
    has_krea_te = (
        any('qwen3vl' in t or 'qwen_3_vl' in t or 'krea2' in t or t == 'model.safetensors' for t in te_names)
        or (not core.PORTABLE and os.name == 'nt' and (krea_dir / 'text_encoder' / 'model.safetensors').is_file())
    )
    if 'z_image' in low:
        ok = any('qwen_3_4b' in t for t in te_names) and any(v == 'ae.safetensors' for v in vae_names)
        return {'family': 'z_image', 'kind': 'image', 'ready': ok, 'label': 'Z-Image Turbo (Fast)'}
    if 'flux' in low:
        if 'flux-2-klein' in low or 'flux2' in low:
            has_qwen_te = any('qwen_3_4b' in t or 'qwen_3_8b' in t or 'qwen3' in t for t in te_names)
            has_f2_vae = any('flux2-vae' in v or v == 'ae.safetensors' for v in vae_names)
            return {'family': 'flux', 'kind': 'image', 'ready': has_qwen_te and has_f2_vae, 'label': f'FLUX.2 Klein ({Path(name).stem})'}
        has_t5 = any('t5xxl' in t for t in te_names)
        has_clip = any('clip_l' in t for t in te_names)
        ok = has_t5 and has_clip and any(v == 'ae.safetensors' for v in vae_names)
        return {'family': 'flux', 'kind': 'image', 'ready': ok, 'label': f'FLUX ({Path(name).stem})'}
    if 'qwen' in low and 'image' in low and 'edit' in low:
        ok = any('qwen_2.5_vl' in t for t in te_names) and any(v in {'wan_2.1_vae.safetensors', 'qwen_image_vae.safetensors'} for v in vae_names)
        return {'family': 'qwen_image_edit', 'kind': 'image_edit', 'ready': ok, 'label': f'Qwen Image Edit ({Path(name).stem})'}
    if 'trellis_2' in low:
        ok = any('trellis_2_shape_vae' in v for v in vae_names) and any('dino_v3' in m['name'].lower() for m in models.get('clip_vision', []))
        return {'family': 'trellis2', 'kind': '3d', 'ready': ok, 'label': f'TRELLIS.2 Native 3D ({Path(name).stem})'}
    if 'qwen' in low and 'image' in low:
        return {'family': 'qwen_image', 'kind': 'image', 'ready': any('qwen_image' in v for v in vae_names), 'label': f'Qwen-Image ({Path(name).stem})'}
    if 'krea' in low or name == 'turbo.safetensors':
        has_krea_vae = any(v in {'ae.safetensors', 'krea2_vae.safetensors'} for v in vae_names) or (not core.PORTABLE and os.name == 'nt' and (krea_dir / 'vae' / 'diffusion_pytorch_model.safetensors').is_file())
        ok = any('qwen3vl_4b' in name for name in te_names) and 'wan_2.1_vae.safetensors' in vae_names
        lbl = 'Lustify Krea Turbo (FP8)' if 'lustify' in low else ('Krea 2 Turbo (BF16)' if 'bf16' in low or name == 'turbo.safetensors' else f'Krea 2 ({Path(name).stem})')
        return {'family': 'krea2', 'kind': 'image', 'ready': ok, 'label': lbl}
    if 'wan2.2_fun_camera' in low or ('wan' in low and 'camera' in low):
        ok = any('umt5_xxl' in t for t in te_names) and any('wan_2.1_vae' in v or 'wan2.2_vae' in v for v in vae_names)
        part = 'High' if 'high' in low else ('Low' if 'low' in low else '')
        return {'family': 'wan_camera', 'kind': 'video', 'ready': ok, 'label': f'Wan 2.2 Camera Control{" " + part if part else ""} (Video)'}
    if 'wan2.2_ti2v' in low:
        ok = any('umt5_xxl' in t for t in te_names) and any('wan2.2_vae' in v for v in vae_names)
        return {'family': 'wan_ti2v', 'kind': 'video', 'ready': ok, 'label': 'Wan 2.2 TI2V 5B (Video)'}
    if 'wan2.2_i2v' in low:
        ok = any('umt5_xxl' in t for t in te_names) and any('wan_2.1_vae' in v for v in vae_names)
        return {'family': 'wan_i2v', 'kind': 'video', 'ready': ok, 'label': 'Wan 2.2 I2V 14B (Video)'}
    if 'minimax' in low and low.endswith('.gguf'):
        return dict(family='other',kind='video',ready=False,label='H3 GGUF - custom loader required')
    if 'minimax_h3_fl2va' in low:
        has_h3_te = any('qwen3vl_32b_minimax_h3' in t for t in te_names)
        has_h3_vvae = any('minimax_h3_video_vae' in v for v in vae_names)
        has_h3_avae = any('minimax_h3_audio_vae' in v for v in vae_names)
        quant = 'W6A8' if 'w6a8' in low else ('INT8' if 'int8' in low else ('FP8' if 'fp8' in low else 'BF16'))
        return {'family': 'minimax_h3_fl2va', 'kind': 'video', 'ready': has_h3_te and has_h3_vvae and has_h3_avae, 'label': f'MiniMax H3 Video + Audio ({quant})'}
    if 'minimax_h3_ref2va' in low:
        has_h3_te = any('qwen3vl_32b_minimax_h3' in t for t in te_names)
        has_h3_vvae = any('minimax_h3_video_vae' in v for v in vae_names)
        has_h3_avae = any('minimax_h3_audio_vae' in v for v in vae_names)
        quant = 'W6A8' if 'w6a8' in low else ('INT8' if 'int8' in low else ('FP8' if 'fp8' in low else 'BF16'))
        return {'family': 'minimax_h3_ref2va', 'kind': 'video', 'ready': has_h3_te and has_h3_vvae and has_h3_avae, 'label': f'MiniMax H3 Singularity V2 Reference ({quant})' if 'singularity' in low and 'v2' in low else f'MiniMax H3 Ref2V + Audio ({quant})'}
    if 'seedvr2' in low:
        return {'family': 'upscaler', 'kind': 'upscaler', 'ready': 'seedvr2_ema_vae_fp16.safetensors' in vae_names, 'label': 'SeedVR2 · 2× image upscale'}
    return {'family': 'other', 'kind': 'image', 'ready': False, 'label': Path(name).stem}


def scan() -> dict[str, Any]:
    root = default_model_dir()
    found: dict[str, list[dict[str, Any]]] = {k: [] for k in CATEGORIES}
    broken: list[dict[str, Any]] = []
    if root.is_dir():
        for cat in CATEGORIES:
            folder = root / cat
            if not folder.is_dir():
                continue
            for p in sorted(folder.rglob('*')):
                if not p.is_file():
                    continue
                try:
                    size = p.stat().st_size
                except OSError:
                    continue
                rel = str(p.relative_to(folder))
                if p.suffix.lower() == '.part':
                    broken.append({'name': p.name, 'category': cat, 'bytes': size, 'reason': 'incomplete .part download', 'path': str(p)})
                    continue
                if p.suffix.lower() not in WEIGHT_EXT:
                    continue
                if size == 0:
                    broken.append({'name': p.name, 'category': cat, 'bytes': 0, 'reason': '0-byte empty placeholder', 'path': str(p)})
                    continue
                found[cat].append({'name': rel, 'stem': p.stem, 'bytes': size, 'path': str(p)})

    # Also detect Krea-2-Turbo bundle on D:\AI\Models\Krea-2-Turbo (only when using default/shared model_dir)
    krea_dir = Path(r'D:\AI\Models\Krea-2-Turbo')
    using_default_root = not core.settings().get('model_dir') or root == Path(r'E:\AI-Studio\Models').resolve()
    if not core.PORTABLE and os.name == 'nt' and using_default_root and (krea_dir / 'turbo.safetensors').is_file():
        tfile = krea_dir / 'turbo.safetensors'
        found['diffusion_models'].append({
            'name': 'D:\\AI\\Models\\Krea-2-Turbo\\turbo.safetensors',
            'stem': 'Krea-2-Turbo (BF16, D:)',
            'bytes': tfile.stat().st_size,
            'path': str(tfile),
        })

    gpu_list = core.query_gpu() or []
    try:
        total_vram_mb = int((gpu_list[0] if gpu_list else {}).get('total_mb', 0))
    except (ValueError, TypeError):
        total_vram_mb = 0

    for entry in found['checkpoints']:
        try:
            entry['family'] = compatibility.checkpoint_kind(entry['path'],entry['bytes'],Path(entry['path']).stat().st_mtime_ns)
        except OSError:
            entry['family'] = 'Unknown'
        entry['vram_tier'] = compatibility.vram_tier(entry['bytes'], total_vram_mb)

    # Enrich diffusion_models with family & readiness metadata
    for item in found['diffusion_models']:
        info = _classify_diffusion(Path(item['name']).name, found)
        item.update(info)
        item['vram_tier'] = compatibility.vram_tier(item['bytes'], total_vram_mb)

    for item in found['diffusion_models']:
        if item['family'] in ('wan_camera','wan_i2v'):
            peers=[m['name'].lower().replace('-','_') for m in found['diffusion_models'] if m['family']==item['family']]
            if not all(any(part in p for p in peers) for part in ('high_noise','low_noise')):
                item['ready']=False
                item['missing']='Requires both high and low noise weights'

    # Enrich audio.cpp GGUF models (ACE Music, Stable Audio 3, MOSS SFX, Chatterbox, OmniVoice, Kokoro, Seed-VC, Deformer)
    audio_labels = {
        'ace-music-v1-flash': ('music', 'ACE Music V1 Flash (Q4_0)'),
        'ace-step-1.5': ('music', 'ACE-Step 1.5 Turbo (BF16)'),
        'stable-audio-3-medium': ('music', 'Stable Audio 3 Medium (Q8_0)'),
        'heartmula': ('music', 'HeartMuLa Music (Q8_0)'),
        'yue2': ('music', 'YuE2 3B Music (Q8_0)'),
        'minimax-music3': ('music', 'MiniMax Music 3 (Q4_0)'),
        'moss-soundeffect-v2': ('sfx', 'MOSS Sound Effects v2 (Q8_0)'),
        'controlfoley': ('sfx', 'ControlFoley Large 44k (Q8_0)'),
        'chatterbox': ('tts', 'Chatterbox TTS (Q8_0)'),
        'omnivoice': ('tts', 'OmniVoice TTS (Q8_0)'),
        'kokoro-82m': ('tts', 'Kokoro-82M TTS (Q8_0)'),
        'moss_voicegen': ('tts', 'MOSS VoiceGenerator (BF16)'),
        'seed-vc': ('vc', 'Seed-VC Voice Conversion (Q8_0)'),
        'deformer': ('audio_fx', 'Deformer Audio (F32)'),
        'overtone': ('audio_fx', 'Overtone 48kHz Restore (F16)'),
        'beat_this': ('analysis', 'Beat This! Beat Tracker'),
    }
    for item in found.get('audio.cpp', []):
        low = item['name'].lower()
        for key, (kind, label) in audio_labels.items():
            if key in low:
                item.update({'family': key.replace('-', '_'), 'kind': kind, 'ready': True, 'label': label})
                break
        else:
            item.update({'family': 'audio_cpp', 'kind': 'audio', 'ready': True, 'label': Path(item['name']).stem})

    for item in found.get('latent_upscale_models', []):
        if 'minimax_h3' in item['name'].lower():
            item.update({'family': 'minimax_h3_upscaler', 'kind': 'video_upscaler', 'ready': True, 'label': 'MiniMax H3 3D Video Upscaler (BF16)'})

    # Automatically scan & sort any user-added dynamic model/asset folders
    extra_roots: list[Path] = []
    for entry in (core.settings().get('custom_paths') or []):
        if not isinstance(entry, dict):
            continue
        raw_p = str(entry.get('path') or '').strip()
        if not raw_p:
            continue
        ep = Path(raw_p).expanduser()
        if ep.is_dir() and ep.resolve() != root.resolve():
            extra_roots.append(ep.resolve())
    seen_files = {item.get('path') for vals in found.values() for item in vals if item.get('path')}
    for er in extra_roots:
        for cat in CATEGORIES:
            sub = er / cat
            if not sub.is_dir():
                continue
            try:
                for f in sub.rglob('*'):
                    if not f.is_file() or f.suffix.lower() not in WEIGHT_EXT:
                        continue
                    fp = str(f)
                    if fp in seen_files:
                        continue
                    seen_files.add(fp)
                    sz = f.stat().st_size
                    found.setdefault(cat, []).append({
                        'name': str(f.relative_to(sub)).replace('\\', '/'),
                        'stem': f.stem,
                        'path': fp,
                        'size_gb': round(sz / (1024 ** 3), 2),
                        'ready': True,
                        'source_root': str(er),
                    })
            except OSError:
                continue
        # If user pointed directly at a flat folder of weights, auto-sort them into checkpoints / loras
        try:
            for f in er.iterdir():
                if not f.is_file() or f.suffix.lower() not in WEIGHT_EXT:
                    continue
                fp = str(f)
                if fp in seen_files:
                    continue
                seen_files.add(fp)
                sz = f.stat().st_size
                low_n = f.name.lower()
                if 'lora' in low_n or sz < 1_500_000_000:
                    target_cat = 'loras'
                elif low_n.endswith('.gguf') and any(k in low_n for k in ('music', 'sfx', 'foley', 'audio', 'heartmula', 'yue', 'kokoro')):
                    target_cat = 'audio.cpp'
                else:
                    target_cat = 'checkpoints'
                found.setdefault(target_cat, []).append({
                    'name': f.name,
                    'stem': f.stem,
                    'path': fp,
                    'size_gb': round(sz / (1024 ** 3), 2),
                    'ready': True,
                    'source_root': str(er),
                })
        except OSError:
            continue

    cs_dir = default_character_studio_dir()
    out_dir = default_outputs_dir()
    comfy_dir = default_comfyui_dir()
    output_count = 0
    if out_dir.is_dir():
        try:
            output_count = sum(1 for f in out_dir.iterdir() if f.is_file() and f.suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp', '.mp4', '.webm'})
        except OSError:
            output_count = 0

    return {
        'model_dir': str(root),
        'exists': root.is_dir(),
        'models': found,
        'counts': {k: len(v) for k, v in found.items()},
        'broken': broken,
        'character_studio_dir': str(cs_dir),
        'character_studio_found': (cs_dir / 'profiles.json').is_file(),
        'outputs_dir': str(out_dir),
        'outputs_count': output_count,
        'comfyui_dir': str(comfy_dir) if comfy_dir else '',
        'comfyui_found': bool(comfy_dir),
        'krea2_bundle_found': not core.PORTABLE and os.name == 'nt' and (krea_dir / 'text_encoder' / 'model.safetensors').is_file(),
    }


def pick_best_checkpoint(
    models: dict[str, list[dict[str, Any]]] | None = None,
    preferred: str | None = None,
    *,
    prompt: str = '',
) -> str | None:
    if preferred:
        return preferred
    if models is None:
        models = scan()['models']
    ckpts = [c['name'] for c in models.get('checkpoints', []) if c.get('family') in (None,'SDXL','Unknown')]
    known = [c['name'] for c in models.get('checkpoints', []) if c.get('family') == 'SDXL']
    if known:
        ckpts = known
    if not ckpts:
        return None
    low = (prompt or '').lower()
    if any(w in low for w in ('nsfw', 'nude', 'naked', 'topless', 'explicit', 'erotic')):
        for hint in ('lustify', 'cyberrealisticxl'):
            for c in ckpts:
                if hint in c.lower():
                    return c
    if any(w in low for w in ('photo', 'photorealistic', 'portrait', 'selfie', 'camera', 'dslr', 'raw photo')):
        for hint in ('RealVisXL', 'CyberRealisticXL', 'JuggernautXL_Ragnarok', 'Juggernaut-XL_v9'):
            for c in ckpts:
                if hint.lower() in c.lower():
                    return c
    for hint in ('RealVisXL', 'CyberRealisticXL', 'JuggernautXL_Ragnarok', 'Juggernaut-XL_v9'):
        for c in ckpts:
            if hint.lower() in c.lower():
                return c
    return ckpts[0]


def find_diffusion_model(hint: str, models: dict[str, list[dict[str, Any]]] | None = None) -> str | None:
    if models is None:
        models = scan()['models']
    for item in models.get('diffusion_models', []):
        if hint.lower() in item['name'].lower():
            return item['name']
    return None
