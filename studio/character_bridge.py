"""Bridge for Character Studio DNA, intelligent SDXL prompting, and zero-node ComfyUI workflows."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import core, local_models, ollama

BASE_NEGATIVE = [
    'bad anatomy', 'deformed', 'disfigured', 'twisted limbs',
    'extra limbs', 'missing limbs', 'extra arms', 'extra legs',
    'extra fingers', 'missing fingers', 'fused fingers', 'malformed hands', 'mutated hands',
    'poorly drawn face', 'asymmetric eyes', 'duplicated face',
    'blurry', 'low quality', 'lowres', 'jpeg artifacts',
    'collage', 'split screen', 'watermark', 'text', 'signature', 'cropped head',
]
SFW_NEGATIVE = [
    'nsfw', 'nude', 'naked', 'topless', 'explicit', 'nipples',
]
EXPLICIT_NSFW_RE = re.compile(r'\b(nsfw|nude|naked|topless|bikini|swimsuit|lingerie|explicit|erotic)\b', re.I)
STYLE_ANIME_RE = re.compile(r'\b(anime|manga|cel[- ]?shad(?:ed|ing)|chibi|manhwa|webtoon|lineart|2d\s+illustration|cartoon)\b', re.I)
STYLE_PHOTO_RE = re.compile(r'\b(photo|photoreal|photograph|dslr|candid|raw\s+photo|editorial|street\s+photo|35mm|film\s+grain|portrait\s+photo)\b', re.I)
STYLE_ART_RE = re.compile(r'\b(concept\s+art|oil\s+painting|watercolor|watercolour|digital\s+painting|sketch|charcoal|pixel\s+art|3d\s+render|unreal\s+engine|blender|low\s+poly)\b', re.I)

ASPECT_PRESETS_IMAGE: dict[str, tuple[int, int]] = {
    '1:1': (1024, 1024),
    '3:4': (896, 1152),
    '2:3': (832, 1216),
    '4:3': (1152, 896),
    '3:2': (1216, 832),
    '16:9': (1344, 768),
    '9:16': (768, 1344),
    '21:9': (1536, 640),
}
ASPECT_PRESETS_VIDEO: dict[str, tuple[int, int]] = {
    '16:9': (960, 544),
    '9:16': (544, 960),
    '1:1': (704, 704),
    '4:3': (832, 608),
    '3:4': (608, 832),
    '21:9': (1152, 480),
}


def resolve_aspect_size(
    prompt: str,
    aspect: str = 'auto',
    *,
    video: bool = False,
    is_character: bool = False,
    fast: bool = False,
) -> tuple[int, int]:
    """Resolve pixel (width, height) from explicit aspect selector or prompt cues."""
    presets = ASPECT_PRESETS_VIDEO if video else ASPECT_PRESETS_IMAGE
    key = (aspect or 'auto').strip().lower()
    if key in presets:
        w, h = presets[key]
    else:
        low = (prompt or '').lower()
        if re.search(r'\b(21:9|ultrawide|ultra[- ]wide|anamorphic)\b', low):
            w, h = presets['21:9']
        elif re.search(r'\b(9:16|vertical|phone wallpaper|story format|reel|tiktok|shorts)\b', low):
            w, h = presets['9:16']
        elif re.search(r'\b(16:9|widescreen|wide[- ]?screen|youtube|desktop wallpaper)\b', low):
            w, h = presets['16:9']
        elif re.search(r'\b(1:1|square|avatar|icon|pfp|profile picture)\b', low):
            w, h = presets['1:1']
        elif video:
            w, h = presets['9:16'] if re.search(r'\b(portrait video|vertical)\b', low) else presets['16:9']
        elif re.search(r'\b(full[- ]body|head to toe|head-to-toe|standing|full[- ]length)\b', low):
            w, h = presets['2:3']
        elif WIDE_RE.search(low) and not CLOSE_RE.search(low):
            w, h = presets['3:2']
        elif is_character or CLOSE_RE.search(low) or FULL_BODY_RE.search(low):
            w, h = presets['3:4']
        else:
            w, h = presets['1:1']
    if video and fast:
        w = max(320, round((w * 0.67) / 32) * 32)
        h = max(320, round((h * 0.67) / 32) * 32)
    return (w, h)


def sdxl_preset(checkpoint_name: str, quality: str = 'balanced') -> dict[str, Any]:
    """Model-aware sampler / CFG / step presets for SDXL checkpoints."""
    low = (checkpoint_name or '').lower()
    if 'lustify' in low:
        base_steps, cfg, sampler, scheduler = 28, 4.8, 'dpmpp_2m_sde', 'karras'
    elif 'realvisxl' in low:
        base_steps, cfg, sampler, scheduler = 28, 5.0, 'dpmpp_sde', 'karras'
    elif 'cyberrealistic' in low:
        base_steps, cfg, sampler, scheduler = 28, 5.2, 'dpmpp_2m_sde', 'karras'
    elif 'juggernaut' in low:
        base_steps, cfg, sampler, scheduler = 28, 5.5, 'dpmpp_2m_sde', 'karras'
    else:
        base_steps, cfg, sampler, scheduler = 28, 5.5, 'dpmpp_2m', 'karras'

    q = (quality or 'balanced').lower()
    if q == 'fast':
        steps = max(18, base_steps - 10)
    elif q == 'quality':
        steps = min(40, base_steps + 8)
    else:
        steps = base_steps
    return {'steps': steps, 'cfg': cfg, 'sampler_name': sampler, 'scheduler': scheduler}


def _apply_extra_loras_model_only(
    wf: dict[str, Any],
    extra_loras: list[dict[str, Any]] | None,
    available_loras: dict[str, str],
    model_ref: list[Any],
    next_id: int = 50,
) -> tuple[list[Any], int]:
    """Attach optional model-only LoRAs for FLUX/Z-Image/Krea2 graphs."""
    for lora in (extra_loras or []):
        if not lora or not lora.get('enabled', True):
            continue
        fname = str(lora.get('filename') or '').strip()
        if not fname:
            continue
        resolved = available_loras.get(fname.lower(), available_loras.get(Path(fname).name.lower(), fname))
        nid = str(next_id)
        next_id += 1
        wf[nid] = {
            'class_type': 'LoraLoaderModelOnly',
            'inputs': {
                'model': model_ref,
                'lora_name': resolved,
                'strength_model': float(lora.get('strength_model', 0.8)),
            },
        }
        model_ref = [nid, 0]
    return model_ref, next_id
OUTFIT_CHANGE_RE = re.compile(
    r'\b(?:bikini|swimsuit|swimwear|bathing\s+suit|lingerie|nightgown|pajamas?|pyjamas?|saree|sari|kimono|yukata|hanfu|cheongsam|qipao|'
    r'hoodie|sweater|jeans|t-shirt|tee\s+shirt|tank\s+top|crop\s+top|miniskirt|sundress|evening\s+gown|ball\s+gown|wedding\s+dress|leather\s+jacket|trench\s+coat|blazer|suit\s+and\s+tie)\b|'
    r'\b(?:wearing|dressed in|in a|change(?:d)? into|put on|swap outfit|different outfit|modern outfit|new outfit)\s+(?:(?:a|an|the|her|his)\s+)?(?:[a-z-]+\s+){0,4}'
    r'(?:jacket|coat|hoodie|suit|dress|gown|skirt|jeans|pants|shorts|shirt|blouse|t-shirt|saree|sari|kimono|robe|uniform|sweater|bodysuit|bikini|swimsuit|armor|armour)\b|'
    r'\b(?:red|black|blue|white|green|yellow|pink|purple|gold|silver|dark|light|casual|modern|summer|winter|formal|office|school|streetwear)\s+(?:dress|gown|skirt|jacket|coat|hoodie|suit|outfit|uniform|shirt|top|bikini|swimsuit)\b',
    re.I,
)
WIDE_RE = re.compile(r'\b(wide shot|establishing|landscape|alley|street|city|forest|temple|palace courtyard|environment|panoramic|horizon|battlefield)\b', re.I)
CLOSE_RE = re.compile(r'\b(close[- ]?up|headshot|tight portrait|face shot)\b', re.I)
FULL_BODY_RE = re.compile(r'\b(full body|standing|sitting|seated|throne|walking|running|kneeling|pose|outfit|costume|armor|armour|boots)\b', re.I)
THRONE_RE = re.compile(r'\b(on a throne|on the throne|sitting on|seated on)\b', re.I)


def import_character_studio_profiles(source_dir: str | None = None) -> dict[str, Any]:
    """Read-only import of Character Studio's profiles.json into SQLite profiles."""
    base = Path(source_dir).expanduser().resolve() if source_dir else local_models.default_character_studio_dir()
    prof_file = base / 'profiles.json'
    if not prof_file.is_file():
        raise ValueError(f'No profiles.json found at {prof_file}')
    data = json.loads(prof_file.read_text(encoding='utf8'))
    profiles = data.get('profiles', data) if isinstance(data, dict) else {}
    imported: list[str] = []
    for pid, payload in profiles.items():
        if not isinstance(payload, dict):
            continue
        name = str(payload.get('name') or pid.replace('_', ' ').title())
        core.save_profile(pid, name, payload)
        imported.append(name)
    return {'imported': imported, 'count': len(imported), 'source': str(prof_file)}


def auto_import_if_empty() -> None:
    """Silently import Character Studio DNA profiles once on first run only.
    Never re-imports after the user deletes their characters."""
    with core.connect() as c:
        flag = c.execute("SELECT value FROM schema_meta WHERE key='character_auto_import_done'").fetchone()
    if flag and flag['value'] == '1':
        return
    if core.list_profiles():
        with core.connect() as c:
            c.execute("INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES ('character_auto_import_done', '1', ?)", (core.now(),))
        return
    cs_dir = local_models.default_character_studio_dir()
    if (cs_dir / 'profiles.json').is_file():
        try:
            import_character_studio_profiles(str(cs_dir))
        except Exception:
            pass
    with core.connect() as c:
        c.execute("INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES ('character_auto_import_done', '1', ?)", (core.now(),))


def index_outputs_folder(source_dir: str | None = None, limit: int = 500) -> dict[str, Any]:
    """Safely link existing generated media into Studio's library without duplicating files."""
    folder = Path(source_dir).expanduser().resolve() if source_dir else local_models.default_outputs_dir()
    if not folder.is_dir():
        raise ValueError(f'Outputs directory does not exist: {folder}')
    exts = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.mp4', '.webm', '.mov'}
    files = sorted(
        (f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in exts),
        key=lambda f: f.stat().st_mtime,
        reverse=True,
    )[:limit]
    added = 0
    skipped = 0
    for f in files:
        kind = 'video' if f.suffix.lower() in {'.mp4', '.webm', '.mov'} else 'concept'
        try:
            _, dup = core.register(
                str(f),
                name=f.name,
                kind=kind,
                license='Generated locally (review checkpoint terms)',
                source='character-studio-import',
                tags=['imported'],
                metadata={'origin_folder': str(folder), 'linked': True},
                link_only=True,
            )
            if dup:
                skipped += 1
            else:
                added += 1
        except (ValueError, OSError):
            skipped += 1
    return {'folder': str(folder), 'added': added, 'duplicates_skipped': skipped, 'scanned': len(files)}


def match_profile(text: str) -> dict[str, Any] | None:
    lower = text.lower()
    for prof in core.list_profiles():
        name = prof['name'].lower()
        pid = prof['id'].lower().replace('_', ' ')
        if prof.get('payload', {}).get('face_refs'):
            # Never attach a saved portrait on a partial name or substring match.
            if any(re.search(r'(?<!\w)' + re.escape(key) + r'(?!\w)', lower)
                   for key in (name, pid) if len(key) >= 3):
                return prof
            continue
        if name in lower or pid in lower:
            return prof
        parts = [w for w in name.split() if len(w) >= 3]
        if parts and parts[0] in re.findall(r'[a-z0-9]+', lower):
            return prof
    return None


def _is_negated(text: str, start: int) -> bool:
    prefix = text[max(0, start - 70):start]
    clause = re.split(r'[,;.!?]|\b(?:but|instead)\b', prefix, flags=re.I)[-1]
    return bool(re.search(r'\b(?:not|no|never|without|avoid|don\'t|do not)\b', clause, re.I))


def _explicit_outfit_change(instruction: str) -> bool:
    if re.search(r'\b(original|canonical|default)\s+(outfit|costume|armor|armour|clothes)\b', instruction, re.I):
        return False
    m = OUTFIT_CHANGE_RE.search(instruction)
    return bool(m and not _is_negated(instruction, m.start()))


def choose_resolution(user_prompt: str, is_character: bool = False) -> tuple[int, int]:
    if WIDE_RE.search(user_prompt) and not CLOSE_RE.search(user_prompt):
        return (1216, 832)
    if is_character or FULL_BODY_RE.search(user_prompt) or CLOSE_RE.search(user_prompt):
        return (896, 1152)
    return (1024, 1024)


def build_negative_prompt(user_prompt: str) -> str:
    terms = list(BASE_NEGATIVE)
    if not EXPLICIT_NSFW_RE.search(user_prompt):
        terms.extend(SFW_NEGATIVE)
    # Remove conflicting artistic terms if the user explicitly asked for them
    lower = user_prompt.lower()
    if any(w in lower for w in ('bokeh', 'blurred background', 'shallow depth', 'motion blur', 'soft focus')):
        terms = [t for t in terms if t not in ('blurry',)]
    if any(w in lower for w in ('crop', 'close-up', 'headshot')):
        terms = [t for t in terms if t != 'cropped head']
    return ', '.join(dict.fromkeys(terms))


def _maybe_enhance_with_ollama(user_prompt: str, is_character: bool) -> str | None:
    """Use local Ollama briefly to enrich plain-English scene details if online; safe fallback."""
    try:
        info = ollama.list_models(timeout=1.0)
        if not info.get('online') or not info.get('models'):
            return None
        names = [m.get('name') for m in info['models'] if m.get('name')]
        model = 'qwen3:8b' if 'qwen3:8b' in names else names[0]
        sys_prompt = (
            'Convert the user request into ONE concise comma-separated SDXL image prompt fragment '
            '(max 38 words). Describe ONLY the exact pose, framing, environment, lighting, and material '
            'details explicitly requested. NEVER invent new outfits, nudity, or extra characters. '
            'Return only the fragment, no quotes or commentary.'
        )
        res = ollama.chat(f'Request: {user_prompt}', model, keep_alive=0, timeout=20)
        text = (res.get('response') or '').strip().strip('"').strip("'")
        # Strip any accidental <think> blocks from qwen3
        text = re.sub(r'<think>.*?</think>', '', text, flags=re.S).strip()
        if not text or len(text) > 360:
            return None
        # Reject pose contradictions
        ul = user_prompt.lower()
        tl = text.lower()
        if 'throne' in ul and 'throne' not in tl:
            return None
        if 'standing' in ul and any(w in tl for w in ('sitting', 'seated', 'kneeling')):
            return None
        if any(w in ul for w in ('sitting', 'seated', 'throne')) and 'standing' in tl:
            return None
        return text
    except Exception:
        return None


def scene_change(prompt: str) -> bool:
    return not CLOSE_RE.search(prompt) and bool(
        WIDE_RE.search(prompt) or FULL_BODY_RE.search(prompt) or
        re.search(r'\b(ride|rides|riding|driving|dancing|jumping|playing|swimming|flying|holding|carrying|fighting|climbing|skating|cycling|surfing|hugging|on horseback|wide angle|full[- ]length)\b', prompt, re.I)
    )


def build_intelligent_prompt(
    user_prompt: str,
    profile: dict[str, Any] | None = None,
    *,
    enable_loras: bool = True,
    use_ollama_director: bool = True,
    wardrobe_override: bool = False,
    aspect: str = 'auto',
    negative_override: str = '',
) -> tuple[str, str, list[dict[str, Any]], tuple[int, int]]:
    """Return (positive_prompt, negative_prompt, balanced_loras, (width, height))."""
    raw = user_prompt.strip()
    is_char = profile is not None
    size = resolve_aspect_size(raw, aspect, video=False, is_character=is_char)
    negative = build_negative_prompt(raw)
    if negative_override and negative_override.strip():
        negative = f"{negative}, {negative_override.strip()}" if negative else negative_override.strip()

    # Clean natural framing — never wrap the entire sentence at 1.22–1.30 which blows out SDXL anatomy!
    framing = ''
    action = scene_change(raw)
    if action and not (THRONE_RE.search(raw) or FULL_BODY_RE.search(raw) or WIDE_RE.search(raw)):
        framing = 'wide full-body shot, entire scene in frame'
        if (aspect or 'auto').lower() == 'auto':
            size = resolve_aspect_size(raw, '3:2', is_character=is_char)
    elif WIDE_RE.search(raw) and not CLOSE_RE.search(raw):
        framing = 'wide establishing shot'
    elif CLOSE_RE.search(raw):
        framing = 'close-up portrait'
    elif THRONE_RE.search(raw):
        framing = 'full body shot, seated regally on a grand ornate throne'
    elif re.search(r'\b(head to toe|head-to-toe|full[- ]body|full[- ]length)\b', raw, re.I):
        framing = 'full body shot head to toe'
    elif FULL_BODY_RE.search(raw):
        framing = 'full body shot'

    outfit_override = bool(profile) and (wardrobe_override or _explicit_outfit_change(raw))
    scene = re.sub(r'\b(?:in|from|of)\s+(?:the |my )?(?:attached|uploaded|reference|provided) (?:photo|image|picture)\b\s*', ' ', raw, flags=re.I).strip() or raw
    scene = ' '.join(scene.split())
    director_extra = _maybe_enhance_with_ollama(raw, is_char) if use_ollama_director else None

    parts: list[str] = []
    if framing and framing.lower() not in scene.lower():
        parts.append(framing)
    parts.append(scene)
    if director_extra and not re.search(r'\b(please|cannot|unable|provide|upload|missing|required|attached|reference image|as an ai|need the|can.t see)\b', director_extra, re.I):
        parts.append(director_extra)

    loras_out: list[dict[str, Any]] = []
    if profile:
        payload = profile.get('payload', {})
        identity = str(payload.get('identity') or '').strip()
        costume = str(payload.get('costume') or '').strip()

        costume_safe = costume.replace('open midriff, ', '') if not EXPLICIT_NSFW_RE.search(raw) else costume

        if identity:
            parts.append(identity)
        if costume_safe and not outfit_override:
            parts.append(costume_safe)
        elif outfit_override and not wardrobe_override and costume_safe:
            # Push THIS profile's own default costume tokens (never another character's hardcoded armor!)
            costume_terms = [t.strip() for t in costume_safe.split(',') if len(t.strip()) >= 3][:6]
            if costume_terms:
                negative += ', ' + ', '.join(costume_terms)

        triggers: list[str] = []
        for l in payload.get('loras', []):
            entry = dict(l)
            role = str(entry.get('role') or '').lower()
            if not enable_loras or (role == 'costume' and outfit_override):
                entry['enabled'] = False
                loras_out.append(entry)
                continue
            user_id_str = payload.get('identity_strength')
            user_co_str = payload.get('costume_strength')
            sm = float(entry.get('strength_model', 0.72))
            sc = float(entry.get('strength_clip', 0.65))
            if role == 'identity':
                if user_id_str is not None:
                    cap = max(0.0, min(1.0, float(user_id_str)))
                    entry['strength_model'] = round(cap, 2)
                    entry['strength_clip'] = round(min(sc, cap, 0.68), 2)
                elif outfit_override:
                    entry['strength_model'] = round(min(sm, 0.58), 2)
                    entry['strength_clip'] = round(min(sc, 0.55), 2)
                else:
                    entry['strength_model'] = round(min(sm, 0.75), 2)
                    entry['strength_clip'] = round(min(sc, 0.68), 2)
            elif role == 'costume':
                cap = max(0.0, min(1.0, float(user_co_str))) if user_co_str is not None else 0.65
                entry['strength_model'] = round(min(sm, cap) if user_co_str is None else cap, 2)
                entry['strength_clip'] = round(min(sc, cap, 0.55), 2)
            else:
                entry['strength_model'] = round(min(sm, 0.75), 2)
                entry['strength_clip'] = round(min(sc, 0.65), 2)
            entry['enabled'] = True
            trig = str(entry.get('trigger') or '').strip()
            if trig and trig.lower() not in raw.lower():
                triggers.append(trig)
            loras_out.append(entry)
        if triggers:
            parts.insert(0, ', '.join(triggers))

    # Style-aware quality suffix (never force "game concept art" onto anime or candid photos!)
    if STYLE_ANIME_RE.search(raw):
        parts.append('clean lineart, crisp shading, vibrant colors, well-proportioned anatomy, high quality')
    elif STYLE_PHOTO_RE.search(raw):
        parts.append('natural skin texture, sharp focus, authentic lighting, realistic proportions, high detail')
    elif STYLE_ART_RE.search(raw):
        parts.append('crisp detail, cohesive lighting, balanced realistic proportions')
    else:
        parts.append('sharp focus, natural proportions, detailed textures')
    positive = ', '.join(p.strip().rstrip(',') for p in parts if p and p.strip())
    return positive, negative, loras_out, size


def build_prompt_for_profile(profile: dict[str, Any], user_prompt: str, enable_loras: bool = True) -> tuple[str, list[dict[str, Any]]]:
    """Backwards-compatible helper returning (positive_prompt, balanced_loras)."""
    pos, _, loras, _ = build_intelligent_prompt(user_prompt, profile, enable_loras=enable_loras, use_ollama_director=False)
    return pos, loras


def build_sdxl_workflow(
    *,
    prompt: str,
    negative_prompt: str | None = None,
    checkpoint: str | None = None,
    loras: list[dict[str, Any]] | None = None,
    width: int = 896,
    height: int = 1152,
    steps: int = 28,
    cfg: float = 5.5,
    sampler_name: str = 'dpmpp_2m_sde',
    scheduler: str = 'karras',
    seed: int = 42,
    use_ipadapter: bool = False,
    ipadapter_weight: float = 0.8,
    ipadapter_start: float = 0.0,
    adapter_file: str = 'ip-adapter-plus_sdxl_vit-h.safetensors',
    use_pose: bool = False,
    pose_strength: float = 0.7,
    hires_fix: bool = False,
    face_detailer: bool = False,
    upscale: bool = False,
    filename_prefix: str = 'IbrahimsStudio',
) -> dict[str, Any]:
    """Dynamically construct a clean ComfyUI API graph from simple options (zero node editing)."""
    scan = local_models.scan()['models']
    ckpt = local_models.pick_best_checkpoint(scan, checkpoint, prompt=prompt)
    if not ckpt:
        raise ValueError('No SDXL/image checkpoint found in your Models folder. Download one or set model_dir in Settings.')

    neg = negative_prompt if negative_prompt else build_negative_prompt(prompt)
    wf: dict[str, Any] = {
        '1': {'class_type': 'CheckpointLoaderSimple', 'inputs': {'ckpt_name': ckpt}},
    }
    model_ref: list[Any] = ['1', 0]
    clip_ref: list[Any] = ['1', 1]
    vae_ref: list[Any] = ['1', 2]
    next_id = 16

    available_loras = {item['name'].lower(): item['name'] for item in scan.get('loras', [])}
    available_lora_basenames = {Path(item['name']).name.lower(): item['name'] for item in scan.get('loras', [])}
    for lora in (loras or []):
        if not lora.get('enabled', True):
            continue
        fname = str(lora.get('filename') or '').strip()
        if not fname:
            continue
        resolved = available_loras.get(fname.lower(), available_lora_basenames.get(Path(fname).name.lower(), fname))
        nid = str(next_id)
        next_id += 1
        wf[nid] = {
            'class_type': 'LoraLoader',
            'inputs': {
                'lora_name': resolved,
                'strength_model': float(lora.get('strength_model', 0.72)),
                'strength_clip': float(lora.get('strength_clip', 0.65)),
                'model': model_ref,
                'clip': clip_ref,
            },
        }
        model_ref = [nid, 0]
        clip_ref = [nid, 1]

    wf['2'] = {'class_type': 'CLIPTextEncode', 'inputs': {'text': prompt, 'clip': clip_ref}}
    wf['3'] = {'class_type': 'CLIPTextEncode', 'inputs': {'text': neg, 'clip': clip_ref}}
    pos_ref: list[Any] = ['2', 0]
    neg_ref: list[Any] = ['3', 0]

    if use_ipadapter:
        wf['4'] = {'class_type': 'LoadImage', 'inputs': {'image': '{{image}}'}}
        wf['6'] = {'class_type': 'CLIPVisionLoader', 'inputs': {'clip_name': 'CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors'}}
        wf['7'] = {'class_type': 'IPAdapterModelLoader', 'inputs': {'ipadapter_file': adapter_file}}
        wf['8'] = {
            'class_type': 'IPAdapterAdvanced',
            'inputs': {
                'weight': float(ipadapter_weight),
                'weight_type': 'linear',
                'combine_embeds': 'concat',
                'start_at': ipadapter_start,
                'end_at': 1.0,
                'embeds_scaling': 'V only',
                'model': model_ref,
                'ipadapter': ['7', 0],
                'image': ['4', 0],
                'clip_vision': ['6', 0],
            },
        }
        model_ref = ['8', 0]

    if use_pose:
        wf['5'] = {'class_type': 'LoadImage', 'inputs': {'image': '{{pose_image}}'}}
        wf['9'] = {
            'class_type': 'OpenposePreprocessor',
            'inputs': {
                'detect_hand': 'enable',
                'detect_body': 'enable',
                'detect_face': 'enable',
                'resolution': 512,
                'image': ['5', 0],
            },
        }
        wf['10'] = {'class_type': 'ControlNetLoader', 'inputs': {'control_net_name': 'OpenPoseXL2.safetensors'}}
        wf['11'] = {
            'class_type': 'ControlNetApplyAdvanced',
            'inputs': {
                'strength': float(pose_strength),
                'start_percent': 0.0,
                'end_percent': 0.85,
                'positive': pos_ref,
                'negative': neg_ref,
                'control_net': ['10', 0],
                'image': ['9', 0],
                'vae': vae_ref,
            },
        }
        pos_ref = ['11', 0]
        neg_ref = ['11', 1]

    wf['12'] = {'class_type': 'EmptyLatentImage', 'inputs': {'width': int(width), 'height': int(height), 'batch_size': 1}}
    wf['13'] = {
        'class_type': 'KSampler',
        'inputs': {
            'seed': int(seed),
            'steps': int(steps),
            'cfg': float(cfg),
            'sampler_name': sampler_name,
            'scheduler': scheduler,
            'denoise': 1.0,
            'model': model_ref,
            'positive': pos_ref,
            'negative': neg_ref,
            'latent_image': ['12', 0],
        },
    }
    latent_out: list[Any] = ['13', 0]

    # Optional 2nd-pass latent HiresFix for crisp full-body detail & cleaner anatomy!
    if hires_fix:
        up_lat = str(next_id)
        hi_samp = str(next_id + 1)
        next_id += 2
        wf[up_lat] = {
            'class_type': 'LatentUpscaleBy',
            'inputs': {'samples': latent_out, 'upscale_method': 'bislerp', 'scale_by': 1.35},
        }
        wf[hi_samp] = {
            'class_type': 'KSampler',
            'inputs': {
                'seed': int(seed) + 1,
                'steps': max(14, int(steps) // 2),
                'cfg': float(cfg),
                'sampler_name': sampler_name,
                'scheduler': scheduler,
                'denoise': 0.42,
                'model': model_ref,
                'positive': pos_ref,
                'negative': neg_ref,
                'latent_image': [up_lat, 0],
            },
        }
        latent_out = [hi_samp, 0]

    wf['14'] = {'class_type': 'VAEDecode', 'inputs': {'samples': latent_out, 'vae': vae_ref}}
    image_out: list[Any] = ['14', 0]

    # Optional FaceDetailer using installed comfyui-impact-pack + face_yolov8m.pt!
    ultra_faces = [
        u['name'] for u in scan.get('ultralytics', [])
        if 'face' in u['name'].lower() and u['name'].lower().endswith('.pt')
    ]
    if face_detailer and ultra_faces:
        det_name = ultra_faces[0].replace('\\', '/')
        if not det_name.startswith(('bbox/', 'segm/')):
            det_name = f'bbox/{det_name}'
        det_id = str(next_id)
        fd_id = str(next_id + 1)
        next_id += 2
        wf[det_id] = {
            'class_type': 'UltralyticsDetectorProvider',
            'inputs': {'model_name': det_name},
        }
        wf[fd_id] = {
            'class_type': 'FaceDetailer',
            'inputs': {
                'image': image_out,
                'model': model_ref,
                'clip': clip_ref,
                'vae': vae_ref,
                'positive': pos_ref,
                'negative': neg_ref,
                'bbox_detector': [det_id, 0],
                'guide_size': 512,
                'guide_size_for': True,
                'max_size': 1024,
                'seed': int(seed) + 7,
                'steps': max(16, int(steps) // 2 + 4),
                'cfg': float(cfg),
                'sampler_name': sampler_name,
                'scheduler': scheduler,
                'denoise': 0.42,
                'feather': 5,
                'noise_mask': True,
                'force_inpaint': True,
                'bbox_threshold': 0.5,
                'bbox_dilation': 10,
                'bbox_crop_factor': 3.0,
                'sam_detection_hint': 'center-1',
                'sam_dilation': 0,
                'sam_threshold': 0.93,
                'sam_bbox_expansion': 0,
                'sam_mask_hint_threshold': 0.7,
                'sam_mask_hint_use_negative': 'False',
                'drop_size': 10,
                'wildcard': '',
                'cycle': 1,
            },
        }
        image_out = [fd_id, 0]

    if upscale and scan.get('upscale_models'):
        up_name = scan['upscale_models'][0]['name']
        up_loader = str(next_id)
        up_apply = str(next_id + 1)
        wf[up_loader] = {'class_type': 'UpscaleModelLoader', 'inputs': {'model_name': up_name}}
        wf[up_apply] = {'class_type': 'ImageUpscaleWithModel', 'inputs': {'upscale_model': [up_loader, 0], 'image': image_out}}
        image_out = [up_apply, 0]

    wf['15'] = {'class_type': 'SaveImage', 'inputs': {'filename_prefix': filename_prefix, 'images': image_out}}
    return wf


def build_zimage_workflow(
    *,
    prompt: str,
    unet_name: str = 'z_image_turbo_bf16.safetensors',
    width: int = 1024,
    height: int = 1024,
    steps: int = 8,
    cfg: float = 1.0,
    seed: int = 42,
    extra_loras: list[dict[str, Any]] | None = None,
    available_loras: dict[str, str] | None = None,
    filename_prefix: str = 'Ibrahims_ZImage',
) -> dict[str, Any]:
    """Zero-node ComfyUI API graph for Z-Image Turbo (uses qwen_3_4b + ae.safetensors)."""
    wf: dict[str, Any] = {
        '1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': unet_name, 'weight_dtype': 'default'}},
        '2': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'qwen_3_4b.safetensors', 'type': 'lumina2', 'device': 'default'}},
        '3': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'ae.safetensors'}},
        '4': {'class_type': 'CLIPTextEncode', 'inputs': {'text': prompt, 'clip': ['2', 0]}},
        '5': {'class_type': 'CLIPTextEncode', 'inputs': {'text': '', 'clip': ['2', 0]}},
        '6': {'class_type': 'EmptySD3LatentImage', 'inputs': {'width': int(width), 'height': int(height), 'batch_size': 1}},
        '7': {'class_type': 'ModelSamplingAuraFlow', 'inputs': {'model': ['1', 0], 'shift': 3.0}},
    }
    model_ref: list[Any] = ['7', 0]
    if extra_loras:
        model_ref, _ = _apply_extra_loras_model_only(wf, extra_loras, available_loras or {}, model_ref, next_id=50)
    wf['8'] = {
        'class_type': 'KSampler',
        'inputs': {
            'seed': int(seed), 'steps': int(steps), 'cfg': float(cfg),
            'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0,
            'model': model_ref, 'positive': ['4', 0], 'negative': ['5', 0], 'latent_image': ['6', 0],
        },
    }
    wf['9'] = {'class_type': 'VAEDecode', 'inputs': {'samples': ['8', 0], 'vae': ['3', 0]}}
    wf['10'] = {'class_type': 'SaveImage', 'inputs': {'filename_prefix': filename_prefix, 'images': ['9', 0]}}
    return wf


def build_krea2_workflow(
    *,
    prompt: str,
    unet_name: str = 'lustify-v10-krea-turbo-fp8.safetensors',
    clip_name: str = 'model.safetensors',
    width: int = 1024,
    height: int = 1024,
    steps: int = 8,
    cfg: float = 1.0,
    seed: int = 42,
    extra_loras: list[dict[str, Any]] | None = None,
    available_loras: dict[str, str] | None = None,
    filename_prefix: str = 'Ibrahims_Krea2',
) -> dict[str, Any]:
    """Zero-node ComfyUI API graph for Krea 2 Turbo / Lustify Krea Turbo FP8."""
    wf: dict[str, Any] = {
        '1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': unet_name, 'weight_dtype': 'default'}},
        '2': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': clip_name, 'type': 'krea2', 'device': 'default'}},
        '3': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'wan_2.1_vae.safetensors'}},
        '4': {'class_type': 'CLIPTextEncode', 'inputs': {'text': prompt, 'clip': ['2', 0]}},
        '5': {'class_type': 'ConditioningZeroOut', 'inputs': {'conditioning': ['4', 0]}},
        '6': {'class_type': 'EmptyLatentImage', 'inputs': {'width': int(width), 'height': int(height), 'batch_size': 1}},
    }
    model_ref: list[Any] = ['1', 0]
    if extra_loras:
        model_ref, _ = _apply_extra_loras_model_only(wf, extra_loras, available_loras or {}, model_ref, next_id=50)
    wf['7'] = {
        'class_type': 'KSampler',
        'inputs': {
            'seed': int(seed), 'steps': int(steps), 'cfg': float(cfg),
            'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0,
            'model': model_ref, 'positive': ['4', 0], 'negative': ['5', 0], 'latent_image': ['6', 0],
        },
    }
    wf['8'] = {'class_type': 'VAEDecode', 'inputs': {'samples': ['7', 0], 'vae': ['3', 0]}}
    wf['9'] = {'class_type': 'SaveImage', 'inputs': {'filename_prefix': filename_prefix, 'images': ['8', 0]}}
    return wf


def build_wan_ti2v_workflow(
    *,
    prompt: str,
    unet_name: str = 'wan2.2_ti2v_5B_fp16.safetensors',
    width: int = 832,
    height: int = 480,
    length: int = 49,
    steps: int = 20,
    cfg: float = 5.0,
    seed: int = 42,
    filename_prefix: str = 'Ibrahims_Wan22',
) -> dict[str, Any]:
    """Zero-node ComfyUI API graph for Wan 2.2 TI2V 5B (text-to-video)."""
    return {
        '1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': unet_name, 'weight_dtype': 'default'}},
        '2': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'umt5_xxl_fp8_e4m3fn_scaled.safetensors', 'type': 'wan', 'device': 'default'}},
        '3': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'wan2.2_vae.safetensors'}},
        '4': {'class_type': 'CLIPTextEncode', 'inputs': {'text': prompt, 'clip': ['2', 0]}},
        '5': {'class_type': 'CLIPTextEncode', 'inputs': {'text': 'blurry, distorted, low quality, static, watermark, text', 'clip': ['2', 0]}},
        '6': {'class_type': 'Wan22ImageToVideoLatent', 'inputs': {'vae': ['3', 0], 'width': int(width), 'height': int(height), 'length': int(length), 'batch_size': 1}},
        '7': {
            'class_type': 'KSampler',
            'inputs': {
                'seed': int(seed), 'steps': int(steps), 'cfg': float(cfg),
                'sampler_name': 'uni_pc', 'scheduler': 'simple', 'denoise': 1.0,
                'model': ['1', 0], 'positive': ['4', 0], 'negative': ['5', 0], 'latent_image': ['6', 0],
            },
        },
        '8': {'class_type': 'VAEDecode', 'inputs': {'samples': ['7', 0], 'vae': ['3', 0]}},
        '9': {'class_type': 'CreateVideo', 'inputs': {'images': ['8', 0], 'fps': 24}},
        '10': {'class_type': 'SaveVideo', 'inputs': {'video': ['9', 0], 'filename_prefix': filename_prefix, 'format': 'auto', 'codec': 'auto'}},
    }


def build_wan_i2v_workflow(
    *,
    prompt: str,
    width: int = 832,
    height: int = 480,
    length: int = 49,
    seed: int = 42,
    use_lightx2v_4step: bool = True,
    filename_prefix: str = 'Ibrahims_Wan22_I2V',
) -> dict[str, Any]:
    """Zero-node ComfyUI API graph for Wan 2.2 I2V 14B high+low noise with optional 4-step LoRAs."""
    high_model: list[Any] = ['1', 0]
    low_model: list[Any] = ['2', 0]
    wf: dict[str, Any] = {
        '1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors', 'weight_dtype': 'default'}},
        '2': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors', 'weight_dtype': 'default'}},
        '3': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'umt5_xxl_fp8_e4m3fn_scaled.safetensors', 'type': 'wan', 'device': 'default'}},
        '4': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'wan_2.1_vae.safetensors'}},
        '5': {'class_type': 'LoadImage', 'inputs': {'image': '{{image}}'}},
        '6': {'class_type': 'CLIPTextEncode', 'inputs': {'text': prompt, 'clip': ['3', 0]}},
        '7': {'class_type': 'CLIPTextEncode', 'inputs': {'text': 'blurry, static, distorted, deformed, low quality, watermark, text', 'clip': ['3', 0]}},
        '8': {
            'class_type': 'WanImageToVideo',
            'inputs': {
                'positive': ['6', 0], 'negative': ['7', 0], 'vae': ['4', 0], 'start_image': ['5', 0],
                'width': int(width), 'height': int(height), 'length': int(length), 'batch_size': 1,
            },
        },
    }
    if use_lightx2v_4step:
        wf['15'] = {'class_type': 'LoraLoaderModelOnly', 'inputs': {'model': ['1', 0], 'lora_name': 'wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors', 'strength_model': 1.0}}
        wf['16'] = {'class_type': 'LoraLoaderModelOnly', 'inputs': {'model': ['2', 0], 'lora_name': 'wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors', 'strength_model': 1.0}}
        high_model = ['15', 0]
        low_model = ['16', 0]
        steps, split, cfg = 4, 2, 1.0
    else:
        steps, split, cfg = 20, 10, 3.5

    wf['9'] = {
        'class_type': 'KSamplerAdvanced',
        'inputs': {
            'add_noise': 'enable', 'noise_seed': int(seed), 'steps': steps, 'cfg': cfg,
            'sampler_name': 'euler', 'scheduler': 'simple', 'start_at_step': 0, 'end_at_step': split,
            'return_with_leftover_noise': 'enable',
            'model': high_model, 'positive': ['8', 0], 'negative': ['8', 1], 'latent_image': ['8', 2],
        },
    }
    wf['10'] = {
        'class_type': 'KSamplerAdvanced',
        'inputs': {
            'add_noise': 'disable', 'noise_seed': int(seed), 'steps': steps, 'cfg': cfg,
            'sampler_name': 'euler', 'scheduler': 'simple', 'start_at_step': split, 'end_at_step': steps,
            'return_with_leftover_noise': 'disable',
            'model': low_model, 'positive': ['8', 0], 'negative': ['8', 1], 'latent_image': ['9', 0],
        },
    }
    wf['11'] = {'class_type': 'VAEDecode', 'inputs': {'samples': ['10', 0], 'vae': ['4', 0]}}
    wf['12'] = {'class_type': 'CreateVideo', 'inputs': {'images': ['11', 0], 'fps': 16}}
    wf['13'] = {'class_type': 'SaveVideo', 'inputs': {'video': ['12', 0], 'filename_prefix': filename_prefix, 'format': 'auto', 'codec': 'auto'}}
    return wf


def snap_minimax_h3_frames(length: int) -> int:
    """Snap frame count up to MiniMax H3's 17k+5 grid at 24 fps (124 = ~5.2s)."""
    n = max(5, int(length))
    while n % 17 != 5:
        n += 1
    return n


def build_minimax_h3_workflow(
    *,
    prompt: str,
    unet_name: str = 'minimax_h3_fl2va_pruned_w6a8.safetensors',
    clip_name: str = 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors',
    video_vae_name: str = 'minimax_h3_video_vae_int8_convrot.safetensors',
    audio_vae_name: str = 'minimax_h3_audio_vae_fp32.safetensors',
    turbo_lora_name: str | None = 'minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors',
    facial_realism_lora_name: str | None = None,
    use_turbo_8step: bool = True,
    use_first_frame: bool = False,
    silent: bool = False,
    width: int = 960,
    height: int = 544,
    length: int = 124,
    steps: int | None = None,
    seed: int = 42,
    filename_prefix: str = 'Ibrahims_MiniMaxH3',
) -> dict[str, Any]:
    """Zero-node native ComfyUI API graph for MiniMax H3 (T2V/I2V with stereo audio)."""
    w = max(32, round(int(width) / 32) * 32)
    h = max(32, round(int(height) / 32) * 32)
    frames = snap_minimax_h3_frames(length)
    use_lora = bool(use_turbo_8step and turbo_lora_name)
    num_steps = int(steps) if steps is not None else (8 if use_lora else 20)

    wf: dict[str, Any] = {
        '1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': unet_name, 'weight_dtype': 'default'}},
        '2': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': clip_name, 'type': 'minimax', 'device': 'default'}},
        '3': {'class_type': 'VAELoader', 'inputs': {'vae_name': video_vae_name}},
        '4': {'class_type': 'VAELoader', 'inputs': {'vae_name': audio_vae_name}},
    }
    model_ref: list[Any] = ['1', 0]
    if use_lora:
        wf['5'] = {
            'class_type': 'LoraLoaderModelOnly',
            'inputs': {'model': model_ref, 'lora_name': turbo_lora_name, 'strength_model': 1.0},
        }
        model_ref = ['5', 0]
    if facial_realism_lora_name:
        wf['17'] = {
            'class_type': 'LoraLoaderModelOnly',
            'inputs': {'model': model_ref, 'lora_name': facial_realism_lora_name, 'strength_model': 0.85},
        }
        model_ref = ['17', 0]

    h3_inputs: dict[str, Any] = {
        'clip': ['2', 0],
        'vae': ['3', 0],
        'prompt': prompt,
        'width': w,
        'height': h,
        'length': frames,
    }
    if use_first_frame:
        wf['6'] = {'class_type': 'LoadImage', 'inputs': {'image': '{{image}}'}}
        h3_inputs['first_frame'] = ['6', 0]

    wf['7'] = {'class_type': 'MiniMaxH3ImageToVideo', 'inputs': h3_inputs}
    wf['8'] = {'class_type': 'RandomNoise', 'inputs': {'noise_seed': int(seed)}}
    wf['9'] = {'class_type': 'BasicGuider', 'inputs': {'model': model_ref, 'conditioning': ['7', 0]}}
    wf['10'] = {'class_type': 'KSamplerSelect', 'inputs': {'sampler_name': 'res_multistep'}}
    wf['11'] = {'class_type': 'BasicScheduler', 'inputs': {'model': model_ref, 'scheduler': 'simple', 'steps': num_steps, 'denoise': 1.0}}
    wf['12'] = {
        'class_type': 'SamplerCustomAdvanced',
        'inputs': {
            'noise': ['8', 0],
            'guider': ['9', 0],
            'sampler': ['10', 0],
            'sigmas': ['11', 0],
            'latent_image': ['7', 1],
        },
    }
    wf['13'] = {'class_type': 'VAEDecode', 'inputs': {'samples': ['12', 0], 'vae': ['3', 0]}}
    create_inputs: dict[str, Any] = {'images': ['13', 0], 'fps': 24}
    if not silent and not re.search(r'\b(silent|no audio|without audio)\b', prompt, re.I):
        wf['14'] = {'class_type': 'VAEDecodeAudio', 'inputs': {'samples': ['12', 0], 'vae': ['4', 0]}}
        create_inputs['audio'] = ['14', 0]
    wf['15'] = {'class_type': 'CreateVideo', 'inputs': create_inputs}
    wf['16'] = {'class_type': 'SaveVideo', 'inputs': {'video': ['15', 0], 'filename_prefix': filename_prefix, 'format': 'auto', 'codec': 'auto'}}
    return wf


def build_flux_workflow(
    *,
    prompt: str,
    unet_name: str = 'flux1-dev-fp8.safetensors',
    width: int = 1024,
    height: int = 1024,
    steps: int = 20,
    guidance: float = 3.5,
    seed: int = 42,
    extra_loras: list[dict[str, Any]] | None = None,
    available_loras: dict[str, str] | None = None,
    filename_prefix: str = 'Ibrahims_Flux',
) -> dict[str, Any]:
    """ComfyUI API graph for FLUX.2 Klein 4B (live-verified!) or FLUX.1 [dev] FP8."""
    if 'flux-2-klein' in unet_name.lower() or 'flux2' in unet_name.lower():
        wf: dict[str, Any] = {
            '1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': unet_name, 'weight_dtype': 'default'}},
            '2': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'qwen_3_4b.safetensors', 'type': 'flux2'}},
            '3': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'flux2-vae.safetensors'}},
            '4': {'class_type': 'CLIPTextEncode', 'inputs': {'text': prompt, 'clip': ['2', 0]}},
            '5': {'class_type': 'CLIPTextEncode', 'inputs': {'text': '', 'clip': ['2', 0]}},
            '6': {'class_type': 'EmptyFlux2LatentImage', 'inputs': {'width': int(width), 'height': int(height), 'batch_size': 1}},
        }
        model_ref: list[Any] = ['1', 0]
        if extra_loras:
            model_ref, _ = _apply_extra_loras_model_only(wf, extra_loras, available_loras or {}, model_ref, next_id=50)
        wf['7'] = {
            'class_type': 'KSampler',
            'inputs': {
                'seed': int(seed), 'steps': min(int(steps), 8) if steps <= 8 else int(steps), 'cfg': 1.0,
                'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0,
                'model': model_ref, 'positive': ['4', 0], 'negative': ['5', 0], 'latent_image': ['6', 0],
            },
        }
        wf['8'] = {'class_type': 'VAEDecode', 'inputs': {'samples': ['7', 0], 'vae': ['3', 0]}}
        wf['9'] = {'class_type': 'SaveImage', 'inputs': {'filename_prefix': filename_prefix, 'images': ['8', 0]}}
        return wf
    wf = {
        '1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': unet_name, 'weight_dtype': 'default'}},
        '2': {'class_type': 'DualCLIPLoader', 'inputs': {'clip_name1': 't5xxl_fp8_e4m3fn.safetensors', 'clip_name2': 'clip_l.safetensors', 'type': 'flux', 'device': 'default'}},
        '3': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'ae.safetensors'}},
        '4': {'class_type': 'CLIPTextEncode', 'inputs': {'text': prompt, 'clip': ['2', 0]}},
        '5': {'class_type': 'FluxGuidance', 'inputs': {'conditioning': ['4', 0], 'guidance': float(guidance)}},
        '6': {'class_type': 'ConditioningZeroOut', 'inputs': {'conditioning': ['4', 0]}},
        '7': {'class_type': 'EmptySD3LatentImage', 'inputs': {'width': int(width), 'height': int(height), 'batch_size': 1}},
    }
    model_ref = ['1', 0]
    if extra_loras:
        model_ref, _ = _apply_extra_loras_model_only(wf, extra_loras, available_loras or {}, model_ref, next_id=50)
    wf['8'] = {
        'class_type': 'KSampler',
        'inputs': {
            'seed': int(seed), 'steps': int(steps), 'cfg': 1.0,
            'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0,
            'model': model_ref, 'positive': ['5', 0], 'negative': ['6', 0], 'latent_image': ['7', 0],
        },
    }
    wf['9'] = {'class_type': 'VAEDecode', 'inputs': {'samples': ['8', 0], 'vae': ['3', 0]}}
    wf['10'] = {'class_type': 'SaveImage', 'inputs': {'filename_prefix': filename_prefix, 'images': ['9', 0]}}
    return wf


def build_qwen_image_edit_workflow(
    *,
    prompt: str,
    use_reference: bool = False,
    illustration: bool = False,
    unet_name: str = 'qwen_image_edit_fp8_e4m3fn.safetensors',
    clip_name: str = 'qwen_2.5_vl_7b_fp8_scaled.safetensors',
    vae_name: str = 'wan_2.1_vae.safetensors',
    width: int = 1024,
    height: int = 1024,
    steps: int = 8,
    cfg: float = 1.0,
    seed: int = 42,
    filename_prefix: str = 'Ibrahims_QwenEdit',
) -> dict[str, Any]:
    """Live-verified ComfyUI API graph for Qwen Image Edit FP8 (16-ch VAE)."""
    wf = {
        '1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': unet_name, 'weight_dtype': 'default'}},
        '2': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': clip_name, 'type': 'qwen_image'}},
        '3': {'class_type': 'VAELoader', 'inputs': {'vae_name': vae_name}},
        '4': {'class_type': 'CLIPTextEncode', 'inputs': {'text': prompt, 'clip': ['2', 0]}},
        '5': {'class_type': 'CLIPTextEncode', 'inputs': {'text': '', 'clip': ['2', 0]}},
        '6': {'class_type': 'EmptySD3LatentImage', 'inputs': {'width': int(width), 'height': int(height), 'batch_size': 1}},
        '7': {
            'class_type': 'KSampler',
            'inputs': {
                'seed': int(seed), 'steps': int(steps), 'cfg': float(cfg),
                'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0,
                'model': ['1', 0], 'positive': ['4', 0], 'negative': ['5', 0], 'latent_image': ['6', 0],
            },
        },
        '8': {'class_type': 'VAEDecode', 'inputs': {'samples': ['7', 0], 'vae': ['3', 0]}},
        '9': {'class_type': 'SaveImage', 'inputs': {'filename_prefix': filename_prefix, 'images': ['8', 0]}},
    }


    if use_reference:
        wf['10'] = {'class_type': 'LoadImage', 'inputs': {'image': '{{image}}'}}
        for key, text in [('4', prompt), ('5', '')]:
            wf[key] = {'class_type': 'TextEncodeQwenImageEdit', 'inputs': {
                'clip': ['2', 0], 'vae': ['3', 0], 'image': ['10', 0], 'prompt': text}}
        wf['11'] = {'class_type': 'ImageScaleToTotalPixels', 'inputs': {
            'image': ['10', 0], 'upscale_method': 'lanczos', 'megapixels': 1.0, 'resolution_steps': 16}}
        for key in ('4', '5'):
            wf[key]['inputs']['image'] = ['11', 0]
        wf['6'] = {'class_type': 'VAEEncode', 'inputs': {'pixels': ['11', 0], 'vae': ['3', 0]}}
        wf['12'] = {'class_type': 'ModelSamplingAuraFlow', 'inputs': {'model': ['1', 0], 'shift': 3.0}}
        wf['13'] = {'class_type': 'CFGNorm', 'inputs': {'model': ['12', 0], 'strength': 1.0}}
        wf['7']['inputs'].update(model=['13', 0], steps=24, cfg=3.5)
        if illustration:
            # Match reference and output latent dimensions at the lower VRAM budget.
            wf['11']['inputs']['megapixels'] = 0.6
            wf['7']['inputs']['steps'] = 14
            for key, ref, field in [('4', '14', 'positive'), ('5', '15', 'negative')]:
                wf[key]['inputs'].pop('vae')
                wf[ref] = {'class_type': 'ReferenceLatent', 'inputs': {
                    'conditioning': [key, 0], 'latent': ['6', 0]}}
                wf['7']['inputs'][field] = [ref, 0]
    return wf


def wan_clip(family, prompt, seed, seconds, reference, scan, preferred=None, fast=True):
    models = scan['models']
    names = [d['name'] for d in models['diffusion_models'] if d.get('family') == family]
    if preferred and preferred in names:
        names.sort(key=lambda name:name!=preferred)
    fps = 24 if family == 'wan_ti2v' else 16
    length = max(5, round(seconds * fps / 4) * 4 + 1) if seconds else 49
    if family == 'wan_ti2v':
        wf = build_wan_ti2v_workflow(prompt=prompt, seed=seed, length=length, unet_name=names[0])
        if reference:
            wf['11'] = {'class_type': 'LoadImage', 'inputs': {'image': '{{image}}'}}
            wf['6']['inputs']['start_image'] = ['11', 0]
        return wf
    camera = family == 'wan_camera'
    loras = {d['name'] for d in models.get('loras', [])}
    turbo = fast and not camera and all(f'wan2.2_i2v_lightx2v_4steps_lora_v1_{part}_noise.safetensors' in loras for part in ('high', 'low'))
    wf = build_wan_i2v_workflow(prompt=prompt, seed=seed, length=length, use_lightx2v_4step=turbo)
    for key, part in [('1', 'high_noise'), ('2', 'low_noise')]:
        name = next((n for n in names if part in n.lower().replace('-','_')), None)
        if not name:
            raise ValueError(f'Wan requires both noise models. Missing {part}.')
        wf[key]['inputs']['unet_name'] = name
    if camera:
        pose = next((p for p in ('Pan Up','Pan Down','Pan Left','Pan Right','Zoom In','Zoom Out') if p.lower() in prompt.lower()), 'Static')
        wf['8']['class_type'] = 'WanCameraImageToVideo'
        wf['8']['inputs']['camera_conditions'] = ['17', 0]
        wf['17'] = {'class_type': 'WanCameraEmbedding', 'inputs': {
            'camera_pose': pose, 'width': 832, 'height': 480, 'length': length}}
    return wf


def build_upscale_workflow(upscaler_name: str = 'RealESRGAN_x4plus.pth', filename_prefix: str = 'Ibrahims_Upscale') -> dict[str, Any]:
    """Stand-alone ComfyUI upscale graph for keepers only (zero VRAM waste on drafts)."""
    return {
        '1': {'class_type': 'LoadImage', 'inputs': {'image': '{{image}}'}},
        '2': {'class_type': 'UpscaleModelLoader', 'inputs': {'model_name': upscaler_name}},
        '3': {'class_type': 'ImageUpscaleWithModel', 'inputs': {'upscale_model': ['2', 0], 'image': ['1', 0]}},
        '4': {'class_type': 'SaveImage', 'inputs': {'filename_prefix': filename_prefix, 'images': ['3', 0]}},
    }


def seedvr_image(name: str, seed: int) -> dict[str, Any]:
    def node(kind, **inputs):
        return {'class_type': kind, 'inputs': inputs}

    tiled = dict(tile_size=512, overlap=128, temporal_size=4096, temporal_overlap=8)
    return {
        '1': node('LoadImage', image='{{image}}'),
        '2': node('ImageScaleBy', image=['1', 0], upscale_method='lanczos', scale_by=2.0),
        '3': node('UNETLoader', unet_name=name, weight_dtype='default'),
        '4': node('VAELoader', vae_name='seedvr2_ema_vae_fp16.safetensors'),
        '5': node('SeedVR2Preprocess', resized_images=['2', 0]),
        '6': node('VAEEncodeTiled', pixels=['5', 0], vae=['4', 0], **tiled),
        '7': node('SeedVR2Conditioning', model=['3', 0], vae_conditioning=['6', 0]),
        '8': node('KSampler', model=['3', 0], positive=['7', 0], negative=['7', 1],
                  latent_image=['6', 0], steps=1, cfg=1.0, seed=seed,
                  sampler_name='euler', scheduler='simple', denoise=1.0),
        '9': node('VAEDecodeTiled', samples=['8', 0], vae=['4', 0], **tiled),
        '10': node('SeedVR2PostProcessing', images=['9', 0], original_resized_images=['2', 0],
                   color_correction_method='none'),
        '11': node('SaveImage', images=['10', 0], filename_prefix='Ibrahims_SeedVR2'),
    }


def reference_plan(prompt, models, pose=False):
    """Select SDXL conditioning separately from the requested framing."""
    subject = re.sub(r'^(?:please )?(?:show|give|make|generate|draw) me (?:a |an |the )', '', prompt.strip(), flags=re.I)
    person = bool(re.search(r'\b(she|he|him|her|me|myself|guy|man|woman|girl|boy|lady|person|face|selfie|portrait|rider|character|identity)\b', subject, re.I))
    action = pose or scene_change(prompt) or (not CLOSE_RE.search(prompt) and bool(re.search(r'\b(new (?:scene|location|pose)|(?:put|place|show) (?:him|her|me|them) (?:in|on|at)|(?:him|her|me|person|woman|man|girl|boy) (?:at|on|inside|near|beside))\b', prompt, re.I)))
    face = identity_adapter(models)
    if person and face and not re.search(r'\b(style only|ignore (?:the )?face|different person)\b', prompt, re.I):
        return face, (0.68 if action else 0.8), (0.2 if action else 0.0), 'Face reference'
    return 'ip-adapter-plus_sdxl_vit-h.safetensors', (0.45 if action else 0.8), (0.3 if action else 0.0), 'Image reference'


def mask_qwen_edit(wf):
    """White edits, black keeps the original. Composite at original resolution."""
    def node(key, kind, **inputs):
        wf[key] = {'class_type': kind, 'inputs': inputs}
    node('20', 'LoadImage', image='{{mask_image}}')
    for size, scaled, mask, image in [('21','22','23','11'), ('25','26','27','10')]:
        node(size, 'GetImageSize', image=[image, 0])
        node(scaled, 'ImageScale', image=['20', 0], width=[size, 0], height=[size, 1],
             upscale_method='bilinear', crop='disabled')
        node(mask, 'ImageToMask', image=[scaled, 0], channel='red')
    node('24', 'SetLatentNoiseMask', samples=['6', 0], mask=['23', 0])
    wf['7']['inputs']['latent_image'] = ['24', 0]
    node('28', 'ImageCompositeMasked', destination=['10', 0], source=['8', 0],
         x=0, y=0, resize_source=True, mask=['27', 0])
    wf['9']['inputs']['images'] = ['28', 0]


def identity_refs(payload):
    refs = payload.get('face_refs', [])
    if not isinstance(refs, list) or len(refs) > 3 or not all(isinstance(i, str) and i for i in refs):
        raise ValueError('Choose up to three photos of one person.')
    if len(set(refs)) != len(refs):
        raise ValueError('Choose different photos for each view.')
    for aid in refs:
        a = core.find_asset(aid)
        if not a or not Path(a['stored_path']).is_file() or Path(a['stored_path']).suffix.lower() not in {'.png','.jpg','.jpeg','.webp','.bmp'}:
            raise ValueError('A face photo is missing or unsupported. Update the identity in Characters.')
    strength = payload.get('face_strength', 0.72)
    if not isinstance(strength, (float, int)) or not 0.3 <= strength <= 1:
        raise ValueError('Face strength must be between 0.3 and 1.')
    return refs


def apply_identity(wf, count):
    # IPAdapter Plus averages the per-photo embeddings. The output batch stays unchanged.
    if not 1 <= count <= 3:
        raise ValueError('One to three identity photos required.')
    if count == 1:
        return
    first = max(100, 1 + max(int(key) for key in wf if key.isdigit()))
    for index in range(count):
        node = str(first + index * 3)
        scaled = str(int(node) + 1)
        if index:
            wf[node] = dict(class_type='LoadImage', inputs=dict(image='{{face_' + str(index) + '}}'))
        wf[scaled] = dict(class_type='ImageScale', inputs=dict(
            image=[node if index else '4', 0], width=512, height=512, crop='center', upscale_method='lanczos'))
        if index:
            joined = str(int(node) + 2)
            wf[joined] = dict(class_type='ImageBatch', inputs=dict(image1=batch, image2=[scaled, 0]))
            batch = [joined, 0]
        else:
            batch = [scaled, 0]
    wf['8']['inputs'].update(image=batch, combine_embeds='average')


def wardrobe_models(models):
    adapter = next((m['name'] for m in models.get('ipadapter', [])
                    if Path(m['name']).name.lower() == 'ip-adapter-plus_sdxl_vit-h.safetensors'), None)
    vision = next((m['name'] for m in models.get('clip_vision', [])
                   if 'vit-h' in m['name'].lower() or 'vit_h' in m['name'].lower()), None)
    if not adapter or not vision:
        raise ValueError('Clothing needs IP-Adapter Plus SDXL ViT-H and CLIP Vision ViT-H under the configured models folder.')
    return adapter, vision


def apply_wardrobe(wf, wardrobe, adapter, vision):
    """Chain independent garment and material conditioning after any identity adapter."""
    wf['6'] = {'class_type':'CLIPVisionLoader','inputs':{'clip_name':vision}}
    wf['701'] = {'class_type':'IPAdapterModelLoader','inputs':{'ipadapter_file':adapter}}
    sampler = wf['13']['inputs']
    for role, node, weight in [('garment', 702, .55), ('fabric', 704, .30)]:
        if not wardrobe.get(role):
            continue
        wf[str(node)] = {'class_type':'LoadImage','inputs':{'image':'{{'+role+'}}'}}
        wf[str(node+1)] = {'class_type':'IPAdapterAdvanced','inputs':{
            'model':sampler['model'], 'image':[str(node),0], 'clip_vision':['6',0],
            'ipadapter':['701',0], 'weight':weight, 'weight_type':'linear',
            'combine_embeds':'concat','start_at':.15, 'end_at':.85, 'embeds_scaling':'V only'}}
        sampler['model'] = [str(node+1),0]


def h3_reference_graph(prompt, entry, models, seconds, seed, quality='balanced', use_loras=True, aspect='auto', workflow_profile=None):
    def component(group, token):
        name = next((m['name'] for m in models[group] if token in m['name'].lower()), None)
        if not name:
            raise ValueError('H3 reference needs '+token)
        return name
    if '@[Image 1]' not in prompt:
        prompt = ('Use @[Image 1] as the subject identity reference. Preserve distinctive features '
                  'through motion unless the direction explicitly changes them. '+prompt)
    singularity = 'singularity' in entry['name'].lower()
    tuning = (workflow_profile or {}).get('tuning') or {}
    w, h = resolve_aspect_size(prompt, aspect, video=True, fast=(singularity and quality == 'fast'))
    graph = build_minimax_h3_workflow(prompt=prompt,unet_name=entry['name'],
        clip_name=component('text_encoders','qwen3vl_32b_minimax_h3'),
        video_vae_name=component('vae','minimax_h3_video_vae'),
        audio_vae_name=component('vae','minimax_h3_audio_vae'),
        use_turbo_8step=False,use_first_frame=True,width=w,height=h,
        length=round((seconds or 5)*24),seed=seed,steps=int(tuning.get('steps') or 20))
    node=graph['7']
    node['class_type']='MiniMaxH3ReferenceToVideo'
    inputs=node['inputs']
    inputs['ref_images.ref_image_0']=inputs.pop('first_frame')
    ref_size = tuning.get('ref_image_size') or ('max' if (singularity and quality != 'fast') else 'match')
    inputs.update(audio_vae=['4',0],ref_image_size=ref_size)
    if singularity or tuning:
        graph['10']['inputs']['sampler_name'] = tuning.get('sampler_name') or 'euler'
        schedule=graph['11']['inputs']
        schedule['scheduler'] = tuning.get('scheduler') or 'beta'
        available={m['name'].replace(chr(92),'/').split('/')[-1].lower():m['name']
                   for m in models.get('loras',[]) if m.get('ready',True)}
        def attach(key, filename, strength=1.0):
            if not use_loras or filename not in available:
                return False
            graph[key]={'class_type':'LoraLoaderModelOnly','inputs':{
                'model':schedule['model'],'lora_name':available[filename],'strength_model':float(strength)}}
            schedule['model']=graph['9']['inputs']['model']=[key,0]
            return True
        if singularity:
            profile_loras = {
                str(l.get('name') or '').replace(chr(92), '/').split('/')[-1].lower(): float(l.get('strength_model', 1.0))
                for l in (tuning.get('loras') or [])
            }
            turbo_file = 'minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors'
            face_file = 'minimax-h3-facial-realism-closeup-cp2000.safetensors'
            if quality != 'quality' and attach('5', turbo_file, profile_loras.get(turbo_file, 1.0)):
                schedule['steps'] = 4 if quality == 'fast' else int(tuning.get('steps') or 10)
            else:
                schedule['steps'] = 20
            if re.search(r'\b(portrait|facial|face|woman|man|person|actress|actor|girl|boy)\b', prompt, re.I):
                attach('17', face_file, profile_loras.get(face_file, 1.0))
        elif tuning.get('loras'):
            # Apply LoRAs + strengths straight from a custom matched Workflow Profile
            for idx, lspec in enumerate(tuning['loras'][:4]):
                lname = str(lspec.get('name') or '').replace(chr(92), '/').split('/')[-1].lower()
                if quality == 'quality' and 'turbo' in lname:
                    continue
                attach(f'p_{idx}', lname, lspec.get('strength_model', 1.0))
            schedule['steps'] = int(tuning.get('steps') or 10)
    if re.search(r'\b(silent|no audio|without audio)\b',prompt,re.I):
        graph.pop('14', None)
        graph['15']['inputs'].pop('audio', None)
    return graph


def identity_adapter(models):
    names=[m['name'] for m in models.get('ipadapter',[])]
    return next((n for n in names if Path(n).name.lower()=='ip-adapter-plus-face_sdxl_vit-h.safetensors'),None) or next(
        (n for n in names if re.search(r'ip.adapter.plus.face.*sdxl.*vit.h.*[.]safetensors$',Path(n).name,re.I)),None)
