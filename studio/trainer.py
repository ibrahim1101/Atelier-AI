"""OneTrainer headless LoRA training bridge tuned for RTX 5080 16GB & better face consistency."""
from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from typing import Any

from . import core, local_models, ollama

PRESETS: dict[str, dict[str, Any]] = {
    'face_lock': {
        'id': 'face_lock',
        'label': 'Face Lock (Recommended)',
        'model_type': 'STABLE_DIFFUSION_XL_10_BASE',
        'description': 'Learns facial likeness without baking armor/outfits. Best for changing clothes/poses freely.',
        'rank': 16,
        'alpha': 8,
        'unet_lr': 1e-4,
        'te_lr': 1.5e-5,
        'train_te': False,
        'epochs': 12,
        'resolution': 1024,
        'batch_size': 1,
        'grad_accum': 2,
        'repeats': 1,
        'dropout': 0.05,
        'optimizer': 'ADAMW_8BIT',
    },
    'character_full': {
        'id': 'character_full',
        'label': 'Character Full (Face + Outfit)',
        'model_type': 'STABLE_DIFFUSION_XL_10_BASE',
        'description': 'Higher capacity for locking both face AND canonical costume details together.',
        'rank': 32,
        'alpha': 16,
        'unet_lr': 8e-5,
        'te_lr': 1.5e-5,
        'train_te': False,
        'epochs': 16,
        'resolution': 1024,
        'batch_size': 1,
        'grad_accum': 2,
        'repeats': 1,
        'dropout': 0.05,
        'optimizer': 'ADAMW_8BIT',
    },
    'fast_test': {
        'id': 'fast_test',
        'label': 'Fast Test Run (~5 min)',
        'model_type': 'STABLE_DIFFUSION_XL_10_BASE',
        'description': 'Quick sanity check on dataset captions & likeness before a full run.',
        'rank': 16,
        'alpha': 8,
        'unet_lr': 1.2e-4,
        'te_lr': 1.5e-5,
        'train_te': False,
        'epochs': 6,
        'resolution': 1024,
        'batch_size': 1,
        'grad_accum': 2,
        'repeats': 1,
        'dropout': 0.05,
        'optimizer': 'ADAMW_8BIT',
    },
    'krea2_lora': {
        'id': 'krea2_lora',
        'label': 'Krea 2 LoRA (16 GB)',
        'model_type': 'KREA_2',
        'description': 'Uses OneTrainer\'s native Krea 2 16 GB LoRA preset with offload.',
        'rank': 16,
        'alpha': 16,
        'unet_lr': 2e-4,
        'te_lr': 0.0,
        'train_te': False,
        'epochs': 10,
        'resolution': 512,
        'batch_size': 1,
        'grad_accum': 2,
        'repeats': 1,
        'dropout': 0.0,
        'optimizer': 'ADAMW_8BIT',
    },
}


def default_onetrainer_dir() -> Path:
    cfg = core.settings()
    if cfg.get('onetrainer_dir'):
        return Path(cfg['onetrainer_dir']).expanduser().resolve()
    if core.PORTABLE:
        return core.DATA / 'OneTrainer'
    win_default = Path(r'E:\AI-Studio\OneTrainer')
    if os.name == 'nt' and win_default.is_dir():
        return win_default
    return win_default


def onetrainer_status() -> dict[str, Any]:
    root = default_onetrainer_dir()
    script = root / 'scripts' / 'train.py'
    py_candidates = [
        root / 'venv' / 'Scripts' / 'python.exe',
        root / '.venv' / 'Scripts' / 'python.exe',
    ]
    py = next((p for p in py_candidates if p.is_file()), py_candidates[0])
    return {
        'dir': str(root),
        'found': root.is_dir(),
        'script': str(script),
        'script_exists': script.is_file(),
        'python': str(py),
        'python_exists': py.is_file(),
        'presets': list(PRESETS.values()),
    }


def _safe_slug(name: str) -> str:
    clean = re.sub(r'[^a-zA-Z0-9_-]+', '_', name.strip()).strip('_')
    if not clean:
        raise ValueError('Provide a valid LoRA output name (letters, numbers, _, -)')
    return clean[:80]


def inspect_dataset(dataset_dir: str) -> dict[str, Any]:
    folder = Path(dataset_dir).expanduser().resolve()
    if not folder.is_dir():
        raise ValueError(f'Dataset folder does not exist: {folder}')
    exts = {'.png', '.jpg', '.jpeg', '.webp'}
    images = sorted(f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in exts)
    captioned = sum(1 for img in images if img.with_suffix('.txt').is_file() and img.with_suffix('.txt').stat().st_size > 0)
    tips = []
    if len(images) < 10:
        tips.append('Use at least 12–25 clear images for reliable face likeness.')
    if len(images) > 60:
        tips.append('Large dataset (>60 images): reduce epochs to 6–8 to avoid overfitting.')
    if captioned < len(images):
        tips.append(f'{len(images) - captioned} image(s) have no .txt caption yet — run Auto-Caption so the trigger word learns ONLY the face.')
    return {
        'folder': str(folder),
        'image_count': len(images),
        'captioned_count': captioned,
        'missing_captions': len(images) - captioned,
        'tips': tips,
    }


def auto_caption_dataset(dataset_dir: str, trigger: str, model: str | None = None, overwrite: bool = False) -> dict[str, Any]:
    """Use local Ollama vision model to write outfit/pose-only captions (keeps face locked to trigger)."""
    folder = Path(dataset_dir).expanduser().resolve()
    if not folder.is_dir():
        raise ValueError(f'Dataset folder does not exist: {folder}')
    info = ollama.list_models(timeout=2.5)
    if not info.get('online'):
        raise ConnectionError('Ollama is offline. Start Ollama first to auto-caption images.')
    names = [m.get('name') for m in info.get('models', []) if m.get('name')]
    chosen = model or next((n for n in names if 'vl' in n.lower() or 'vision' in n.lower() or 'llava' in n.lower()), None)
    if not chosen:
        raise LookupError('No vision model found in Ollama (expected e.g. qwen3-vl:8b). Pull a vision model first.')

    exts = {'.png', '.jpg', '.jpeg', '.webp'}
    images = sorted(f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in exts)
    if not images:
        raise ValueError('No images found in dataset folder')

    trig = trigger.strip()
    written = 0
    skipped = 0
    errors: list[str] = []
    for img in images:
        txt_path = img.with_suffix('.txt')
        if txt_path.is_file() and txt_path.stat().st_size > 0 and not overwrite:
            skipped += 1
            continue
        try:
            b64 = base64.b64encode(img.read_bytes()).decode('ascii')
            payload = {
                'model': chosen,
                'stream': False,
                'keep_alive': '2m',
                'messages': [{
                    'role': 'user',
                    'content': (
                        'Write ONE short comma-separated caption (max 30 words) describing ONLY: '
                        'camera framing, pose, expression, clothing/outfit, accessories, background, and lighting. '
                        'Do NOT describe face shape, eye color, or skin tone — those belong to the character trigger word. '
                        'Return ONLY the caption.'
                    ),
                    'images': [b64],
                }],
            }
            res = ollama._request('/api/chat', method='POST', payload=payload, timeout=90)
            caption = (res.get('message', {}).get('content') or '').strip()
            caption = re.sub(r'<think>.*?</think>', '', caption, flags=re.S).strip().strip('"')
            full = f'{trig}, {caption}' if trig and caption else (trig or caption)
            if full:
                txt_path.write_text(full, encoding='utf8')
                written += 1
        except Exception as e:
            errors.append(f'{img.name}: {e}')
    ollama.unload(chosen)
    return {'written': written, 'skipped': skipped, 'errors': errors, 'model': chosen}


def build_training_config(payload: dict[str, Any], job_dir: Path) -> tuple[Path, Path, str]:
    """Write a complete OneTrainer train config + concepts JSON for a job."""
    st = onetrainer_status()
    if not st['script_exists'] or not st['python_exists']:
        raise RuntimeError(f'OneTrainer runtime not ready at {st["dir"]}')

    preset_id = str(payload.get('preset') or 'face_lock')
    if preset_id not in PRESETS:
        raise ValueError(f'Unknown training preset: {preset_id}')
    preset = PRESETS[preset_id]

    name = _safe_slug(str(payload.get('name') or 'character_lora'))
    trigger = str(payload.get('trigger') or name.lower()).strip()
    dataset_dir = str(payload.get('dataset_dir') or '').strip()
    ds = inspect_dataset(dataset_dir)
    if ds['image_count'] == 0:
        raise ValueError('Dataset folder contains no images')

    base_model = str(payload.get('base_model') or '').strip()
    if not base_model:
        scan = local_models.scan()['models']
        ckpt = local_models.pick_best_checkpoint(scan)
        if not ckpt:
            raise ValueError('Select a base checkpoint in your Models folder first')
        base_model = str(local_models.default_model_dir() / 'checkpoints' / ckpt)

    lora_out_dir = local_models.default_model_dir() / 'loras'
    lora_out_dir.mkdir(parents=True, exist_ok=True)
    out_file = lora_out_dir / f'{name}.safetensors'

    workspace = job_dir / 'ot_workspace'
    workspace.mkdir(parents=True, exist_ok=True)

    concepts = [{
        'name': name,
        'path': ds['folder'],
        'seed': int(payload.get('seed', 42)),
        'enabled': True,
        'type': 'STANDARD',
        'include_subdirectories': False,
        'image_variations': int(payload.get('repeats', preset['repeats'])),
        'text_variations': 1,
        'balancing': 1.0,
        'balancing_strategy': 'REPEATS',
        'loss_weight': 1.0,
        'image': {
            'enable_crop_jitter': True,
            'enable_random_flip': False,
            'enable_fixed_flip': False,
            'enable_random_rotate': False,
            'enable_random_brightness': False,
            'enable_random_contrast': False,
            'enable_random_saturation': False,
            'enable_random_hue': False,
        },
        'text': {
            'prompt_source': 'sample',
            'prompt_path': '',
            'enable_tag_shuffling': True,
            'tag_delimiter': ',',
            'keep_tags_count': 1,
            'tag_dropout_enable': False,
            'caps_randomize_enable': False,
            'caption_prefix': trigger + ', ',
        },
    }]
    concepts_path = job_dir / 'concepts.json'
    concepts_path.write_text(json.dumps(concepts, indent=2), encoding='utf8')

    epochs = max(1, min(100, int(payload.get('epochs', preset['epochs']))))
    rank = max(4, min(128, int(payload.get('rank', preset['rank']))))
    alpha = max(1, min(128, int(payload.get('alpha', preset['alpha']))))
    unet_lr = float(payload.get('unet_lr', preset['unet_lr']))
    te_lr = float(payload.get('te_lr', preset['te_lr']))
    resolution = int(payload.get('resolution', preset['resolution']))
    train_te = bool(payload.get('train_te', preset['train_te']))

    cfg: dict[str, Any] = {
        'model_type': preset['model_type'],
        'training_method': 'LORA',
        'base_model_name': base_model,
        'output_model_destination': str(out_file),
        'output_model_format': 'DIFFUSERS_LORA' if preset['model_type'] == 'KREA_2' else 'KOHYA_LORA',
        'output_dtype': 'BFLOAT_16',
        'workspace_dir': str(workspace),
        'cache_dir': str(workspace / 'cache'),
        'concept_file_name': str(concepts_path),
        'resolution': str(resolution),
        'batch_size': int(payload.get('batch_size', preset['batch_size'])),
        'gradient_accumulation_steps': int(payload.get('grad_accum', preset['grad_accum'])),
        'epochs': epochs,
        'learning_rate': unet_lr,
        'weight_dtype': 'BFLOAT_16',
        'train_dtype': 'BFLOAT_16',
        'gradient_checkpointing': 'ON',
        'enable_aspect_ratio_bucketing': True,
        'lora_rank': rank,
        'lora_alpha': alpha,
        'lora_dropout': float(preset['dropout']),
        'layer_filter_preset': 'attn-mlp',
        'backup_after': 0,
        'save_every': 0,
        'optimizer': {'optimizer': preset['optimizer']},
        'unet': {'train': True, 'weight_dtype': 'BFLOAT_16', 'learning_rate': unet_lr},
        'text_encoder': {'train': train_te, 'weight_dtype': 'BFLOAT_16', 'learning_rate': te_lr},
        'text_encoder_2': {'train': train_te, 'weight_dtype': 'BFLOAT_16', 'learning_rate': te_lr},
        'vae': {'weight_dtype': 'FLOAT_32'},
    }
    if preset['model_type'] == 'KREA_2':
        cfg['transformer'] = {'train': True, 'weight_dtype': 'INT_W8A8', 'offload_fraction': 0.3}
        cfg['text_encoder'] = {'train': False, 'weight_dtype': 'FLOAT_8'}
        cfg['timestep_distribution'] = 'LOGIT_NORMAL'

    cfg_path = job_dir / 'train_config.json'
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding='utf8')
    return cfg_path, out_file, name
