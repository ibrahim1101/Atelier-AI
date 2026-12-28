"""Auto-import & auto-assign ComfyUI workflow profiles per model.

Supports BOTH ComfyUI API-format graphs and GUI export JSONs (nodes/links).
Extracts checkpoints, UNETs, LoRAs + strengths, text encoders, VAEs, sampler,
scheduler, steps, CFG, denoise, resolution, and reference settings so Studio
automatically picks and tunes the right profile for each model behind the scenes.
"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

from . import core

PROFILES_DIR = core.DATA / 'workflow_profiles'
MAX_JSON_BYTES = 8 * 1024 * 1024

_TAG_KEYWORDS: dict[str, tuple[str, ...]] = {
    'portrait': ('portrait', 'closeup', 'close-up', 'face', 'facial', 'headshot', 'selfie', 'vlog', 'talking'),
    'realism': ('real', 'realism', 'realistic', 'photo', 'photorealistic', 'skin', 'hyper', 'natural', 'dslr', 'imax'),
    'anime': ('anime', 'manga', 'cel', '2d', 'illustration', 'cartoon'),
    'fast': ('fast', 'turbo', 'lightning', '4step', '4-step', 'draft', 'quick', 'lcm'),
    'quality': ('quality', 'ultra', 'detail', 'hires', '4k', 'master', 'singularity', 'pro'),
    'action': ('action', 'fight', 'run', 'chase', 'vault', 'jump', 'dynamic', 'combat', 'montage'),
    'cinematic': ('cinematic', 'film', 'movie', 'trailer', 'dramatic', 'moody', 'noir'),
    'edit': ('edit', 'inpaint', 'replace', 'outfit', 'recolor', 'swap'),
    'video': ('video', 'minimax', 'h3', 'wan', 'ltx', 'i2v', 't2v', 'ref2v', 'fl2v', 'animate', 'motion'),
    'character': ('character', 'sheet', 'turnaround', 'identity', 'consistency'),
    'mirror': ('mirror', 'selfie', 'full-body', 'outfit'),
}

# Built-in verified AiSeek H3 Singularity V2 prompt templates (condensed from the user's HTML collection)
H3_PROMPT_TEMPLATES: list[dict[str, str]] = [
    {
        'id': 'h3-talking-vlog',
        'title': 'Talking Vlog (10s · 16:9)',
        'aspect': '16:9',
        'seconds': '10',
        'prompt': (
            'Create a photorealistic 10-second horizontal 16:9 talking-to-camera vlog video with an f/16 aperture look and deep depth of field. '
            '@[Image 1] is the sole character identity reference. Preserve her exact facial identity, hairstyle, outfit, and body proportions throughout. '
            '0-2s: Seated at a desk, she looks into the lens with an impressed smile and says: "This method is incredible!" '
            '2-7s: She leans closer naturally and says: "Look at my skin—it\'s so real, no plastic skin at all." Direct sunlight briefly hits her face; she reacts naturally while continuing to speak. '
            '7-10s: Amused disbelief, small palm-up gesture, says: "Pff... this can\'t be real!" End with natural movement. '
            'Accurate lip-sync, quiet indoor ambience, no music, no cuts, no subtitles, no extra fingers.'
        ),
    },
    {
        'id': 'h3-mirror-selfie',
        'title': 'Mirror Selfie (11s · 9:16)',
        'aspect': '9:16',
        'seconds': '11',
        'prompt': (
            'Create a photorealistic 11-second vertical 9:16 mirror-selfie video with an f/16 aperture look and deep depth of field. '
            '@[Image 1] is the sole character reference. Preserve exact facial identity, hairstyle, outfit, and body proportions throughout. '
            '0-2s: Full-body mirror view in a bright dressing room; she addresses the reflection and says: "This model is completely free." '
            '2-5s: She walks forward into a waist-up view and says: "And it can create videos this realistic." '
            '5-9s: Raises index finger playfully: "But the secret is in the prompting and settings." '
            '9-11s: Smooth zoom onto her reflected face: "The details are really impressive." '
            'Room ambience, footsteps, no music, no cuts, consistent mirror geometry, no subtitles.'
        ),
    },
    {
        'id': 'h3-street-vlog',
        'title': 'Walking Street Vlog (10s · 9:16)',
        'aspect': '9:16',
        'seconds': '10',
        'prompt': (
            'Create a photorealistic 10-second vertical 9:16 handheld selfie-style outdoor vlog with an f/16 aperture look and deep depth of field. '
            '@[Image 1] is the sole character identity reference. Preserve exact facial identity, hairstyle, and outfit throughout. '
            'She walks slowly at arm\'s length (holding arm partially visible at bottom edge, phone out of frame), face and background both sharp. '
            '0-3s: Wide eyes, amazed smile: "Oh MY GOD! I was shocked!" '
            '3-7s: Conversational delivery: "This new method is great for realism... It\'s MiniMax H3 Singularity Version 2!" '
            '7-10s: Warm close selfie smile and small wave: "I\'ll teach you how to use it!" '
            'Smartphone mic voice quality, light wind and footsteps, accurate lip-sync, no cuts, no subtitles.'
        ),
    },
    {
        'id': 'h3-memory-montage',
        'title': '5-Shot Memory Montage (15s · 16:9)',
        'aspect': '16:9',
        'seconds': '15',
        'prompt': (
            'Create a photorealistic 15-second horizontal 16:9 personal memory montage with an f/16 aperture look and deep depth of field. '
            '@[Image 1] is the sole facial identity reference across all 5 shots. Hard cuts ONLY at 3s, 6s, 9s, 12s (no dissolves). '
            '0-3s (University courtyard, afternoon, forest-green varsity jacket): Laughing selfie walk with a friend. HARD CUT. '
            '3-6s (Late-night cafe, charcoal hoodie, low bun): Tired exhale over notebook and coffee. HARD CUT. '
            '6-9s (Seaside sunset, burgundy cardigan, loose hair): Sad distant look toward the horizon. HARD CUT. '
            '9-12s (Evening living room, dark-green satin blouse): Warm glass toast with a friend. HARD CUT. '
            '12-15s (Train window, daylight, beige trench coat): Watching scenery, turns thoughtfully to camera. '
            'Natural location sound only, no dialogue, no music, no subtitles.'
        ),
    },
]

_SEED_AISEEK_H3: dict[str, Any] = {
    'id': 'builtin-aiseek-h3-singularity-v2',
    'name': 'AiSeek Super Realistic MiniMax H3 (Singularity V2)',
    'format': 'ui',
    'models': ['Minimax-h3_Singularity_ref2va_v2_pruned_int8.safetensors'],
    'family': 'minimax_h3_ref2va',
    'tags': ['video', 'realism', 'portrait', 'quality', 'cinematic', 'talking', 'vlog'],
    'is_default': True,
    'builtin': True,
    'tuning': {
        'sampler_name': 'euler',
        'scheduler': 'beta',
        'steps': 10,
        'denoise': 1.0,
        'cfg': None,
        'width': 1344,
        'height': 768,
        'megapixels': 1.5,
        'ref_image_size': 'max',
        'loras': [
            {'name': 'minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors', 'strength_model': 1.0, 'strength_clip': 1.0},
            {'name': 'minimax-h3-facial-realism-closeup-cp2000.safetensors', 'strength_model': 1.0, 'strength_clip': 1.0},
        ],
        'text_encoders': ['qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors'],
        'vaes': ['minimax_h3_video_vae_fp16.safetensors', 'minimax_h3_audio_vae_fp32.safetensors'],
        'node_types': [
            'UNETLoader', 'CLIPLoader', 'VAELoader', 'LoraLoaderModelOnly',
            'MiniMaxH3ReferenceToVideo', 'BasicGuider', 'BasicScheduler',
            'KSamplerSelect', 'SamplerCustomAdvanced', 'VAEDecode', 'VAEDecodeAudio',
        ],
        'notes': 'Verified AiSeek Singularity V2 ref2va tuning: euler + beta, 10 steps, ref_image_size=max, 4-step Turbo LoRA 1.0 + Facial Realism LoRA 1.0.',
    },
}


def init_table() -> None:
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    with core.connect() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS workflow_profiles(
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            format TEXT NOT NULL DEFAULT 'ui',
            family TEXT NOT NULL DEFAULT '',
            models TEXT NOT NULL DEFAULT '[]',
            tags TEXT NOT NULL DEFAULT '[]',
            tuning TEXT NOT NULL DEFAULT '{}',
            file_path TEXT NOT NULL DEFAULT '',
            is_default INTEGER NOT NULL DEFAULT 0,
            builtin INTEGER NOT NULL DEFAULT 0,
            created TEXT NOT NULL,
            updated TEXT NOT NULL
        );
        ''')
    seed_defaults()


def seed_defaults() -> None:
    ts = core.now()
    p = _SEED_AISEEK_H3
    with core.connect() as c:
        row = c.execute('SELECT id FROM workflow_profiles WHERE id=?', (p['id'],)).fetchone()
        if not row:
            c.execute(
                'INSERT INTO workflow_profiles(id,name,format,family,models,tags,tuning,file_path,is_default,builtin,created,updated) '
                'VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                (
                    p['id'], p['name'], p['format'], p['family'],
                    json.dumps(p['models']), json.dumps(p['tags']), json.dumps(p['tuning']),
                    '', 1 if p['is_default'] else 0, 1, ts, ts,
                ),
            )


def _norm_model_key(name: str) -> str:
    return Path(str(name or '').replace('\\', '/')).name.lower()


def _infer_family(models: list[str], node_types: list[str]) -> str:
    joined = ' '.join(models).lower()
    nt = {t.lower() for t in node_types}
    if 'minimaxh3referencetovideo' in nt or ('minimax' in joined and 'ref2va' in joined):
        return 'minimax_h3_ref2va'
    if 'minimaxh3imagetovideo' in nt or ('minimax' in joined and 'fl2va' in joined):
        return 'minimax_h3_fl2va'
    if 'wan' in joined:
        return 'wan'
    if 'ltx' in joined:
        return 'ltx'
    if 'krea' in joined:
        return 'krea'
    if 'flux' in joined:
        return 'flux'
    if 'z_image' in joined or 'zimage' in joined:
        return 'z_image'
    if 'qwen' in joined and 'edit' in joined:
        return 'qwen_edit'
    if any(k in joined for k in ('xl', 'sdxl', 'juggernaut', 'realvis', 'cyberrealistic', 'lustify', 'pony', 'illustrious')):
        return 'sdxl'
    return 'general'


def _infer_tags(name: str, models: list[str], loras: list[dict[str, Any]], notes: str, steps: int | None) -> list[str]:
    blob = ' '.join([
        name,
        ' '.join(models),
        ' '.join(l.get('name', '') for l in loras),
        notes,
    ]).lower()
    tags: list[str] = []
    for tag, kws in _TAG_KEYWORDS.items():
        if any(k in blob for k in kws):
            tags.append(tag)
    if steps is not None and steps <= 8 and 'fast' not in tags:
        tags.append('fast')
    if not tags:
        tags.append('general')
    return sorted(set(tags))


def _safe_float(v: Any) -> float | None:
    try:
        if v is None or isinstance(v, bool):
            return None
        return round(float(v), 4)
    except (TypeError, ValueError):
        return None


def _safe_int(v: Any) -> int | None:
    try:
        if v is None or isinstance(v, bool):
            return None
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _as_dict_from_ui_node(node: dict[str, Any]) -> dict[str, Any]:
    named = node.get('widgets_values_named')
    if isinstance(named, dict):
        return named
    return {}


def parse_workflow_json(raw: dict[str, Any], name: str = '') -> dict[str, Any]:
    """Extract models, LoRAs, sampler/scheduler/steps/CFG/resolution from either UI or API ComfyUI JSON."""
    if not isinstance(raw, dict):
        raise ValueError('Workflow JSON must be an object.')

    models: list[str] = []
    loras: list[dict[str, Any]] = []
    text_encoders: list[str] = []
    vaes: list[str] = []
    node_types: list[str] = []
    notes_parts: list[str] = []

    sampler_name: str | None = None
    scheduler: str | None = None
    steps: int | None = None
    cfg: float | None = None
    denoise: float | None = None
    width: int | None = None
    height: int | None = None
    megapixels: float | None = None
    ref_image_size: str | None = None

    def add_unique(lst: list[str], val: Any) -> None:
        s = str(val or '').strip()
        if s and not s.startswith('{{') and s not in lst:
            lst.append(s)

    def inspect_node(ntype: str, inputs: dict[str, Any], wvals: list[Any] | None = None, mode: int = 0) -> None:
        nonlocal sampler_name, scheduler, steps, cfg, denoise, width, height, megapixels, ref_image_size
        # Skip bypassed/muted UI nodes (mode 2 or 4)
        if mode in (2, 4):
            return
        if not ntype or ntype in ('MarkdownNote', 'Note', 'Label (rgthree)', 'Reroute'):
            if ntype in ('MarkdownNote', 'Note'):
                txt = inputs.get('text') or (wvals[0] if wvals and isinstance(wvals[0], str) else '')
                if txt:
                    notes_parts.append(str(txt)[:400])
            return
        if ntype not in node_types:
            node_types.append(ntype)

        # Models
        if ntype in ('CheckpointLoaderSimple', 'CheckpointLoader'):
            add_unique(models, inputs.get('ckpt_name') or (wvals[0] if wvals else ''))
        elif ntype in ('UNETLoader', 'UnetLoaderGGUF', 'DiffusionModelLoader'):
            cand = inputs.get('unet_name') or (wvals[0] if wvals else '')
            # Prefer safetensors over fallback gguf if both present
            if cand:
                add_unique(models, cand)
        elif ntype in ('CLIPLoader', 'DualCLIPLoader', 'TripleCLIPLoader'):
            for k in ('clip_name', 'clip_name1', 'clip_name2', 'clip_name3'):
                add_unique(text_encoders, inputs.get(k))
            if wvals and not text_encoders:
                add_unique(text_encoders, wvals[0])
        elif ntype == 'VAELoader':
            add_unique(vaes, inputs.get('vae_name') or (wvals[0] if wvals else ''))
        elif ntype in ('LoraLoader', 'LoraLoaderModelOnly'):
            lname = str(inputs.get('lora_name') or (wvals[0] if wvals else '')).strip()
            sm = _safe_float(inputs.get('strength_model', wvals[1] if wvals and len(wvals) > 1 else 1.0))
            sc = _safe_float(inputs.get('strength_clip', wvals[2] if ntype == 'LoraLoader' and wvals and len(wvals) > 2 else sm))
            if lname and not lname.startswith('{{') and not any(l['name'] == lname for l in loras):
                loras.append({
                    'name': lname,
                    'strength_model': 1.0 if sm is None else sm,
                    'strength_clip': (1.0 if sm is None else sm) if sc is None else sc,
                })
        elif ntype in ('KSampler', 'KSamplerAdvanced'):
            if inputs.get('steps') is not None:
                steps = _safe_int(inputs.get('steps'))
            elif wvals and len(wvals) >= 3:
                steps = _safe_int(wvals[2])
            if inputs.get('cfg') is not None:
                cfg = _safe_float(inputs.get('cfg'))
            elif wvals and len(wvals) >= 4:
                cfg = _safe_float(wvals[3])
            sn = inputs.get('sampler_name') or (wvals[4] if wvals and len(wvals) >= 5 else None)
            if isinstance(sn, str) and sn:
                sampler_name = sn
            sch = inputs.get('scheduler') or (wvals[5] if wvals and len(wvals) >= 6 else None)
            if isinstance(sch, str) and sch:
                scheduler = sch
            dn = inputs.get('denoise') if inputs.get('denoise') is not None else (wvals[6] if wvals and len(wvals) >= 7 else None)
            if dn is not None:
                denoise = _safe_float(dn)
        elif ntype == 'KSamplerSelect':
            sn = inputs.get('sampler_name') or (wvals[0] if wvals else None)
            if isinstance(sn, str) and sn:
                sampler_name = sn
        elif ntype == 'BasicScheduler':
            sch = inputs.get('scheduler') or (wvals[0] if wvals else None)
            if isinstance(sch, str) and sch:
                scheduler = sch
            if inputs.get('steps') is not None:
                steps = _safe_int(inputs.get('steps'))
            elif wvals and len(wvals) >= 2:
                steps = _safe_int(wvals[1])
            dn = inputs.get('denoise') if inputs.get('denoise') is not None else (wvals[2] if wvals and len(wvals) >= 3 else None)
            if dn is not None:
                denoise = _safe_float(dn)
        elif ntype in ('EmptyLatentImage', 'EmptySD3LatentImage', 'EmptyHunyuanLatentVideo'):
            width = _safe_int(inputs.get('width', wvals[0] if wvals else None)) or width
            height = _safe_int(inputs.get('height', wvals[1] if wvals and len(wvals) > 1 else None)) or height
        elif ntype == 'ResolutionSelector':
            mp = _safe_float(inputs.get('megapixels', wvals[1] if wvals and len(wvals) > 1 else None))
            if mp is not None:
                megapixels = mp
        elif ntype in ('MiniMaxH3ReferenceToVideo', 'MiniMaxH3ImageToVideo'):
            w = _safe_int(inputs.get('width'))
            h = _safe_int(inputs.get('height'))
            if w and h:
                width, height = w, h
            ris = inputs.get('ref_image_size') or (wvals[4] if wvals and len(wvals) > 4 else None)
            if isinstance(ris, str) and ris:
                ref_image_size = ris

    if isinstance(raw.get('nodes'), list):
        fmt = 'ui'
        for n in raw['nodes']:
            if not isinstance(n, dict):
                continue
            wv = n.get('widgets_values') if isinstance(n.get('widgets_values'), list) else None
            inspect_node(str(n.get('type') or ''), _as_dict_from_ui_node(n), wv, int(n.get('mode') or 0))
    else:
        fmt = 'api'
        for node in raw.values():
            if not isinstance(node, dict) or not isinstance(node.get('class_type'), str):
                continue
            inp = node.get('inputs') if isinstance(node.get('inputs'), dict) else {}
            inspect_node(node['class_type'], inp, None, 0)
        if not node_types:
            raise ValueError('Not a recognized ComfyUI workflow JSON (expected API graph or UI nodes list).')

    # Prefer safetensors first if both safetensors and gguf exist in same graph
    models.sort(key=lambda m: (0 if m.lower().endswith('.safetensors') else 1, m.lower()))

    family = _infer_family(models, node_types)
    notes = ' '.join(notes_parts)[:600]
    tags = _infer_tags(name, models, loras, notes, steps)
    return {
        'format': fmt,
        'family': family,
        'models': models,
        'tags': tags,
        'tuning': {
            'sampler_name': sampler_name,
            'scheduler': scheduler,
            'steps': steps,
            'cfg': cfg,
            'denoise': denoise,
            'width': width,
            'height': height,
            'megapixels': megapixels,
            'ref_image_size': ref_image_size,
            'loras': loras,
            'text_encoders': text_encoders,
            'vaes': vaes,
            'node_types': node_types,
            'notes': notes,
        },
    }


def _row_to_dict(r: Any) -> dict[str, Any]:
    return {
        'id': r['id'],
        'name': r['name'],
        'format': r['format'],
        'family': r['family'],
        'models': json.loads(r['models'] or '[]'),
        'tags': json.loads(r['tags'] or '[]'),
        'tuning': json.loads(r['tuning'] or '{}'),
        'has_runnable_graph': r['format'] == 'api' and bool(r['file_path']) and Path(r['file_path']).is_file(),
        'is_default': bool(r['is_default']),
        'builtin': bool(r['builtin']),
        'created': r['created'],
        'updated': r['updated'],
    }


def list_profiles(model: str | None = None) -> list[dict[str, Any]]:
    init_table()
    with core.connect() as c:
        rows = c.execute(
            'SELECT * FROM workflow_profiles ORDER BY is_default DESC, updated DESC'
        ).fetchall()
    out = [_row_to_dict(r) for r in rows]
    if model:
        target = _norm_model_key(model)
        stem = Path(target).stem
        out = [
            p for p in out
            if any(_norm_model_key(m) == target or Path(_norm_model_key(m)).stem == stem for m in p['models'])
        ]
    return out


def grouped_by_model() -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for p in list_profiles():
        keys = p['models'] or ['Unassigned / General']
        for m in keys:
            groups.setdefault(m, []).append(p)
    return groups


def import_profile(name: str, raw_json: str | dict[str, Any], tags: list[str] | None = None, make_default: bool = False) -> dict[str, Any]:
    init_table()
    if isinstance(raw_json, str):
        if len(raw_json.encode('utf-8')) > MAX_JSON_BYTES:
            raise ValueError('Workflow JSON exceeds 8 MB limit.')
        try:
            data = json.loads(raw_json)
        except json.JSONDecodeError as e:
            raise ValueError(f'Invalid JSON: {e}') from e
    elif isinstance(raw_json, dict):
        encoded = json.dumps(raw_json)
        if len(encoded.encode('utf-8')) > MAX_JSON_BYTES:
            raise ValueError('Workflow JSON exceeds 8 MB limit.')
        data = raw_json
    else:
        raise ValueError('Provide a workflow JSON file or object.')

    clean_name = re.sub(r'[\r\n\t]+', ' ', str(name or '').strip())[:100]
    if not clean_name:
        clean_name = 'Imported Workflow Profile'
    if clean_name.lower().endswith('.json'):
        clean_name = clean_name[:-5].strip()

    parsed = parse_workflow_json(data, name=clean_name)
    merged_tags = sorted(set(parsed['tags'] + [t.strip().lower() for t in (tags or []) if t.strip()]))
    pid = 'wp-' + uuid.uuid4().hex[:12]
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    save_path = PROFILES_DIR / f'{pid}.json'
    save_path.write_text(json.dumps(data, indent=2), encoding='utf-8')
    ts = core.now()

    with core.connect() as c:
        if make_default and parsed['models']:
            # Unset default for other profiles sharing the same primary model
            primary_key = _norm_model_key(parsed['models'][0])
            existing = c.execute('SELECT id, models FROM workflow_profiles').fetchall()
            for r in existing:
                ms = [_norm_model_key(m) for m in json.loads(r['models'] or '[]')]
                if primary_key in ms:
                    c.execute('UPDATE workflow_profiles SET is_default=0 WHERE id=?', (r['id'],))
        c.execute(
            'INSERT INTO workflow_profiles(id,name,format,family,models,tags,tuning,file_path,is_default,builtin,created,updated) '
            'VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
            (
                pid, clean_name, parsed['format'], parsed['family'],
                json.dumps(parsed['models']), json.dumps(merged_tags), json.dumps(parsed['tuning']),
                str(save_path), 1 if make_default else 0, 0, ts, ts,
            ),
        )
        row = c.execute('SELECT * FROM workflow_profiles WHERE id=?', (pid,)).fetchone()
    return _row_to_dict(row)


def set_default(pid: str) -> dict[str, Any]:
    init_table()
    with core.connect() as c:
        row = c.execute('SELECT * FROM workflow_profiles WHERE id=?', (pid,)).fetchone()
        if not row:
            raise ValueError('Workflow profile not found.')
        models = {_norm_model_key(m) for m in json.loads(row['models'] or '[]')}
        for other in c.execute('SELECT id, models FROM workflow_profiles').fetchall():
            if models.intersection(_norm_model_key(m) for m in json.loads(other['models'] or '[]')):
                c.execute('UPDATE workflow_profiles SET is_default=0 WHERE id=?', (other['id'],))
        c.execute('UPDATE workflow_profiles SET is_default=1, updated=? WHERE id=?', (core.now(), pid))
        updated = c.execute('SELECT * FROM workflow_profiles WHERE id=?', (pid,)).fetchone()
    return _row_to_dict(updated)


def delete_profile(pid: str) -> bool:
    init_table()
    with core.connect() as c:
        row = c.execute('SELECT file_path, builtin FROM workflow_profiles WHERE id=?', (pid,)).fetchone()
        if not row:
            return False
        if row['builtin']:
            raise ValueError('Built-in profile cannot be deleted.')
        fp = row['file_path']
        c.execute('DELETE FROM workflow_profiles WHERE id=?', (pid,))
    if fp:
        try:
            Path(fp).unlink(missing_ok=True)
        except OSError:
            pass
    return True


def match_profile(
    model_name: str,
    prompt: str = '',
    intent: str = 'image',
    quality: str = 'balanced',
) -> dict[str, Any] | None:
    """Automatically choose the best Workflow Profile for a given model and prompt."""
    candidates = list_profiles(model=model_name)
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]

    low_p = (prompt or '').lower()
    prompt_tags = {tag for tag, kws in _TAG_KEYWORDS.items() if any(k in low_p for k in kws)}
    if intent:
        prompt_tags.add(intent.lower())
    if quality == 'fast':
        prompt_tags.add('fast')
    elif quality == 'quality':
        prompt_tags.add('quality')

    def score(prof: dict[str, Any]) -> tuple[int, int, str]:
        s = 0
        ptags = set(prof.get('tags') or [])
        overlap = len(ptags.intersection(prompt_tags))
        s += overlap * 10
        if prof.get('is_default'):
            s += 3
        if prof.get('has_runnable_graph'):
            s += 2
        steps = (prof.get('tuning') or {}).get('steps')
        if quality == 'fast' and isinstance(steps, int) and steps <= 10:
            s += 4
        if quality == 'quality' and isinstance(steps, int) and steps >= 18:
            s += 4
        return (s, 1 if prof.get('is_default') else 0, prof.get('updated') or '')

    candidates.sort(key=score, reverse=True)
    return candidates[0]
