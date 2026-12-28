"""Creative power tools for Atelier AI:
  1. Dominant 5-color palette extractor (Pillow quantize, 0 VRAM)
  2. Chat export (.md / .html / .json)
  3. Image-to-Prompt reverse engineering via local Ollama VL model
  4. Overnight sequential batch prompt queue
"""
from __future__ import annotations

import base64
import html as html_mod
import itertools
import json
import re
import shutil
import subprocess
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from . import core, ollama

_WILDCARD_RE = re.compile(r'\{([^{}]+)\}')
_VAULT_META_KEY = 'prompt_vault_v1'


def expand_wildcards(template: str, limit: int = 40) -> list[str]:
    """Expand {optionA|optionB|optionC} prompt wildcards into concrete variations."""
    raw = str(template or '').strip()
    if not raw:
        return []
    cap = max(1, min(60, int(limit)))
    results: list[str] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        matches = list(_WILDCARD_RE.finditer(line))
        if not matches:
            results.append(line)
            if len(results) >= cap:
                break
            continue
        option_lists: list[list[str]] = []
        for m in matches:
            opts = [o.strip() for o in m.group(1).split('|') if o.strip()]
            option_lists.append(opts[:20] if opts else [m.group(0)])
        parts = _WILDCARD_RE.split(line)
        # parts alternates literal text and captured group text
        literals = parts[0::2]
        for combo in itertools.product(*option_lists):
            built = []
            for idx, lit in enumerate(literals):
                built.append(lit)
                if idx < len(combo):
                    built.append(combo[idx])
            results.append(''.join(built).strip())
            if len(results) >= cap:
                return results
    return results[:cap]


def extract_palette(aid: str, count: int = 5) -> dict[str, Any]:
    """Extract dominant hex colors from an image (Pillow if available, else returns asset URL for instant Canvas extraction)."""
    a = core.find_asset(aid)
    if not a:
        raise KeyError('Asset not found')
    p = Path(str(a.get('stored_path') or ''))
    if not p.is_file() or p.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp'}:
        raise ValueError('Palette extraction supports image assets only.')
    try:
        from PIL import Image
    except ImportError:
        return {'ok': True, 'asset_id': aid, 'name': a['name'], 'colors': [], 'use_client_canvas': True, 'url': f'/api/assets/{aid}/file'}
    n = max(3, min(8, int(count)))
    with Image.open(p) as im:
        rgb = im.convert('RGB')
        rgb.thumbnail((160, 160))
        q = rgb.quantize(colors=n, method=Image.Quantize.MEDIANCUT)
        pal = q.getpalette() or []
        hist = q.getcolors() or []
    total = sum(cnt for cnt, _ in hist) or 1
    colors = []
    for cnt, idx in sorted(hist, key=lambda x: -x[0])[:n]:
        base = idx * 3
        if base + 2 < len(pal):
            r, g, b = pal[base], pal[base + 1], pal[base + 2]
            colors.append({
                'hex': f'#{r:02x}{g:02x}{b:02x}',
                'pct': round((cnt / total) * 100, 1),
            })
    return {'ok': True, 'asset_id': aid, 'name': a['name'], 'colors': colors}


def extract_prompt_from_image(aid: str) -> dict[str, Any]:
    """Reverse-engineer a vivid reusable image prompt using the local Ollama vision model."""
    a = core.find_asset(aid)
    if not a:
        raise KeyError('Asset not found')
    p = Path(str(a.get('stored_path') or ''))
    if not p.is_file() or p.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp'}:
        raise ValueError('Extract Prompt supports existing PNG/JPG/WEBP images only.')
    ol = ollama.list_models(timeout=2.0)
    names = [str(m.get('name') or '') for m in (ol.get('models') or [])]
    vl_model = next((n for n in names if 'vl' in n.lower() or 'vision' in n.lower() or 'llava' in n.lower() or 'gemma3' in n.lower()), '')
    if not vl_model:
        raise RuntimeError('No local vision model found (install qwen3-vl:8b-instruct).')
    b64 = base64.b64encode(p.read_bytes()).decode('ascii')
    base = str(core.settings().get('ollama_url') or 'http://127.0.0.1:11434').rstrip('/')
    payload = json.dumps({
        'model': vl_model,
        'stream': False,
        'messages': [{
            'role': 'user',
            'content': (
                'Reverse-engineer this image into one crisp, reusable AI image generation prompt. '
                'Include subject, clothing/details, pose, background, camera lens/angle, lighting, color palette, and art style. '
                'Return ONLY the prompt text with no intro or markdown.'
            ),
            'images': [b64],
        }],
        'options': {'temperature': 0.25},
    }).encode('utf-8')
    req = urllib.request.Request(f'{base}/api/chat', data=payload, headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(req, timeout=90.0) as resp:
        raw = json.loads(resp.read().decode('utf-8')).get('message', {}).get('content', '')
    cleaned = re.sub(r'<think>.*?</think>', '', str(raw or ''), flags=re.S | re.I).strip().strip('"')
    return {'ok': True, 'asset_id': aid, 'model': vl_model, 'prompt': cleaned}


def export_chat(cid: str, fmt: str = 'md') -> tuple[str, str, str]:
    """Export a conversation as (filename, content_type, body)."""
    chats = core.list_chats() if hasattr(core, 'list_chats') else []
    chat = next((c for c in chats if c.get('id') == cid), None)
    if not chat:
        raise KeyError('Chat not found')
    msgs = core.chat_messages(cid) or []
    title = str(chat.get('title') or 'Atelier Chat')
    slug = re.sub(r'[^a-zA-Z0-9_-]+', '-', title).strip('-').lower() or 'atelier-chat'
    f = (fmt or 'md').lower()

    if f == 'json':
        body = json.dumps({'chat': chat, 'messages': msgs, 'exported_at': core.now()}, indent=2)
        return f'{slug}.json', 'application/json', body

    if f == 'html':
        blocks = []
        for m in msgs:
            role = html_mod.escape(str(m.get('role') or 'user').title())
            cls = 'u' if m.get('role') == 'user' else 'a'
            txt = html_mod.escape(str(m.get('content') or ''))
            blocks.append(f'<div class="m {cls}"><b>{role}</b><pre>{txt}</pre></div>')
        body = (
            '<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<title>{html_mod.escape(title)}</title>'
            '<style>body{margin:0;padding:32px;background:#0a0b0e;color:#f5f4f0;font-family:system-ui,sans-serif;max-width:820px;margin:0 auto}'
            '.m{margin:12px 0;padding:14px 16px;border-radius:14px;border:1px solid rgba(255,255,255,.1)}'
            '.u{background:#1b1f29}.a{background:#13161e}.m b{display:block;font-size:11px;text-transform:uppercase;letter-spacing:.08em;color:#e59164;margin-bottom:6px}'
            'pre{margin:0;white-space:pre-wrap;font-family:inherit;line-height:1.5}</style></head>'
            f'<body><h1>{html_mod.escape(title)}</h1><p style="opacity:.6;font-size:12px">Exported from Atelier AI · {core.now()}</p>{"".join(blocks)}</body></html>'
        )
        return f'{slug}.html', 'text/html; charset=utf-8', body

    # Default: Markdown
    lines = [f'# {title}', '', f'*Exported from Atelier AI · {core.now()}*', '']
    for m in msgs:
        role = str(m.get('role') or 'user').title()
        lines.append(f'## {role}')
        lines.append(str(m.get('content') or '').strip())
        lines.append('')
    return f'{slug}.md', 'text/markdown; charset=utf-8', '\n'.join(lines)


def queue_overnight_batch(prompts: list[str], mode: str = 'image', auto_free_vram: bool = True, expand: bool = True) -> dict[str, Any]:
    """Queue multiple prompts (with optional {a|b|c} wildcard expansion) sequentially into Studio's persistent runner."""
    expanded: list[str] = []
    for raw_p in (prompts or []):
        s = str(raw_p or '').strip()
        if not s:
            continue
        if expand and '{' in s and '|' in s and '}' in s:
            expanded.extend(expand_wildcards(s, limit=40))
        else:
            expanded.append(s)
        if len(expanded) >= 40:
            break
    clean = expanded[:40]
    if not clean:
        raise ValueError('Enter at least one prompt (one per line).')
    m = (mode or 'image').strip().lower()
    if m not in {'image', 'music', 'sfx'}:
        raise ValueError("Batch mode must be 'image', 'music', or 'sfx'.")
    chat = core.create_chat(f'Overnight Batch ({m} · {len(clean)})')
    from . import router as studio_router
    queued_jobs: list[str] = []
    for p in clean:
        final_p = f'sound effect: {p}' if (m == 'sfx' and 'sfx' not in p.lower() and 'sound effect' not in p.lower()) else p
        try:
            res = studio_router.handle_chat_turn(chat['id'], final_p, mode='music' if m == 'sfx' else m)
            jid = ((res.get('job') or {}).get('id')) or ((res.get('assistant_message') or {}).get('meta') or {}).get('job_id')
            if jid:
                queued_jobs.append(jid)
        except Exception:
            continue
    return {
        'ok': True,
        'chat_id': chat['id'],
        'requested': len(clean),
        'queued': len(queued_jobs),
        'job_ids': queued_jobs,
        'auto_free_vram': bool(auto_free_vram),
        'expanded_prompts': clean,
    }


def _find_ffmpeg() -> str:
    hit = shutil.which('ffmpeg')
    if hit and Path(hit).is_file():
        return hit
    import glob
    for pat in (
        str(Path.home() / 'AppData/Local/Microsoft/WinGet/Packages/*FFmpeg*/**/ffmpeg.exe'),
        r'C:\ffmpeg\bin\ffmpeg.exe',
    ):
        for match in glob.glob(pat, recursive=True):
            if Path(match).is_file():
                return match
    raise RuntimeError('FFmpeg not found. Install FFmpeg (winget install Gyan.FFmpeg) to trim/convert audio.')


AUDIO_FORMATS = ('mp3', 'ogg', 'wav', 'flac', 'm4a', 'aac', 'opus', 'aiff')
VIDEO_FORMATS = ('mp4', 'webm', 'mkv', 'mov', 'avi', 'gif')
IMAGE_FORMATS = ('png', 'jpg', 'webp', 'bmp', 'tiff', 'avif', 'gif', 'ico')
AUDIO_EXTS = {'.wav', '.mp3', '.ogg', '.flac', '.m4a', '.aac', '.opus', '.wma', '.aiff'}
VIDEO_EXTS = {'.mp4', '.mov', '.mkv', '.webm', '.avi', '.ts'}
IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.avif', '.tiff', '.tif', '.ico'}


def list_convert_formats() -> dict[str, list[str]]:
    return {
        'audio': list(AUDIO_FORMATS),
        'video': list(VIDEO_FORMATS),
        'image': list(IMAGE_FORMATS),
    }


def _audio_codec_args(out_fmt: str) -> list[str]:
    return {
        'mp3': ['-codec:a', 'libmp3lame', '-q:a', '2'],
        'ogg': ['-codec:a', 'libvorbis', '-q:a', '5'],
        'wav': ['-codec:a', 'pcm_s16le'],
        'flac': ['-codec:a', 'flac'],
        'm4a': ['-codec:a', 'aac', '-b:a', '192k'],
        'aac': ['-codec:a', 'aac', '-b:a', '192k'],
        'opus': ['-codec:a', 'libopus', '-b:a', '128k'],
        'aiff': ['-codec:a', 'pcm_s16be'],
    }.get(out_fmt, ['-codec:a', 'libmp3lame', '-q:a', '2'])


def process_audio(
    aid: str,
    *,
    start_sec: float = 0.0,
    duration_sec: float = 0.0,
    fade_in: float = 0.0,
    fade_out: float = 0.0,
    fmt: str = 'mp3',
) -> dict[str, Any]:
    """Trim, fade, and convert an audio asset via FFmpeg (0 VRAM), linking it in the asset version chain."""
    a = core.find_asset(aid)
    if not a:
        raise KeyError('Asset not found')
    src = Path(str(a.get('stored_path') or ''))
    if not src.is_file() or src.suffix.lower() not in AUDIO_EXTS:
        raise ValueError('Select an existing audio file.')
    out_fmt = (fmt or 'mp3').strip().lower().lstrip('.')
    if out_fmt not in AUDIO_FORMATS:
        raise ValueError(f"Unsupported audio format '{out_fmt}'. Choose: {', '.join(AUDIO_FORMATS)}")
    start = max(0.0, min(3600.0, float(start_sec or 0.0)))
    dur = max(0.0, min(600.0, float(duration_sec or 0.0)))
    fi = max(0.0, min(30.0, float(fade_in or 0.0)))
    fo = max(0.0, min(30.0, float(fade_out or 0.0)))

    ffmpeg = _find_ffmpeg()
    out_dir = core.DATA / 'staging'
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r'[^a-zA-Z0-9_-]+', '-', src.stem).strip('-')[:48] or 'audio'
    out_name = f'{stem}-edit-{uuid.uuid4().hex[:6]}.{out_fmt}'
    out_path = out_dir / out_name

    cmd = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error']
    if start > 0:
        cmd += ['-ss', f'{start:.3f}']
    cmd += ['-i', str(src)]
    if dur > 0:
        cmd += ['-t', f'{dur:.3f}']
    filters: list[str] = []
    if fi > 0:
        filters.append(f'afade=t=in:st=0:d={fi:.3f}')
    if fo > 0 and dur > fo:
        filters.append(f'afade=t=out:st={dur - fo:.3f}:d={fo:.3f}')
    elif fo > 0:
        filters.append(f'areverse,afade=t=in:st=0:d={fo:.3f},areverse')
    if filters:
        cmd += ['-af', ','.join(filters)]
    cmd += _audio_codec_args(out_fmt)
    cmd.append(str(out_path))

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, shell=False)
    if proc.returncode != 0 or not out_path.is_file():
        raise RuntimeError(f'FFmpeg failed: {(proc.stderr or "").strip()[:240]}')

    try:
        asset, _ = core.register(
            str(out_path),
            name=out_name,
            kind='music',
            source='audio-edit',
            metadata={
                'parent_asset_id': aid,
                'chain_step': f'{out_fmt.upper()} Edit',
                'trim_start': start,
                'trim_duration': dur,
                'fade_in': fi,
                'fade_out': fo,
            },
        )
    finally:
        out_path.unlink(missing_ok=True)
    return {'ok': True, 'asset': asset}


def convert_media(aid: str, target_fmt: str, *, quality: int = 90, max_width: int = 0) -> dict[str, Any]:
    """Universal FFmpeg converter for Audio, Video & Image assets (0 VRAM), auto-linked in Version Chain."""
    a = core.find_asset(aid)
    if not a:
        raise KeyError('Asset not found')
    src = Path(str(a.get('stored_path') or ''))
    if not src.is_file():
        raise ValueError('Source asset file does not exist on disk.')
    ext = src.suffix.lower()
    fmt = (target_fmt or '').strip().lower().lstrip('.')
    if fmt == 'jpeg':
        fmt = 'jpg'

    if ext in AUDIO_EXTS:
        if fmt not in AUDIO_FORMATS:
            raise ValueError(f'Choose an audio format: {", ".join(AUDIO_FORMATS)}')
        return process_audio(aid, fmt=fmt)

    ffmpeg = _find_ffmpeg()
    out_dir = core.DATA / 'staging'
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r'[^a-zA-Z0-9_-]+', '-', src.stem).strip('-')[:48] or 'asset'
    out_name = f'{stem}-{uuid.uuid4().hex[:5]}.{fmt}'
    out_path = out_dir / out_name
    q = max(30, min(100, int(quality or 90)))
    mw = max(0, min(4096, int(max_width or 0)))

    cmd = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', str(src)]
    if ext in VIDEO_EXTS:
        if fmt not in VIDEO_FORMATS:
            raise ValueError(f'Choose a video format: {", ".join(VIDEO_FORMATS)}')
        out_kind = 'concept' if fmt == 'gif' else 'video'
        vf_parts: list[str] = []
        if mw > 0:
            vf_parts.append(f'scale=min({mw}\\,iw):-2')
        if fmt == 'gif':
            vf_parts.insert(0, 'fps=12')
            if not mw:
                vf_parts.append('scale=min(640\\,iw):-2')
            vf_parts.append('split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse')
            cmd += ['-vf', ','.join(vf_parts)]
        elif fmt == 'mp4':
            if vf_parts:
                cmd += ['-vf', ','.join(vf_parts)]
            cmd += ['-c:v', 'libx264', '-crf', '20', '-preset', 'medium', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart']
        elif fmt == 'webm':
            if vf_parts:
                cmd += ['-vf', ','.join(vf_parts)]
            cmd += ['-c:v', 'libvpx-vp9', '-crf', '30', '-b:v', '0', '-c:a', 'libopus', '-b:a', '128k']
        elif fmt == 'mkv':
            if vf_parts:
                cmd += ['-vf', ','.join(vf_parts)]
            cmd += ['-c:v', 'libx264', '-crf', '20', '-c:a', 'aac', '-b:a', '160k']
        elif fmt == 'mov':
            if vf_parts:
                cmd += ['-vf', ','.join(vf_parts)]
            cmd += ['-c:v', 'libx264', '-crf', '20', '-pix_fmt', 'yuv420p', '-c:a', 'aac']
        else:  # avi
            if vf_parts:
                cmd += ['-vf', ','.join(vf_parts)]
            cmd += ['-c:v', 'mpeg4', '-qscale:v', '4', '-c:a', 'libmp3lame', '-q:a', '3']
    elif ext in IMAGE_EXTS:
        if fmt not in IMAGE_FORMATS:
            raise ValueError(f'Choose an image format: {", ".join(IMAGE_FORMATS)}')
        out_kind = 'concept'
        if fmt == 'ico':
            cmd += ['-vf', 'scale=256:256:force_original_aspect_ratio=decrease,pad=256:256:(ow-iw)/2:(oh-ih)/2:color=0x00000000']
        elif mw > 0:
            cmd += ['-vf', f'scale=min({mw}\\,iw):-2']
        if fmt == 'jpg':
            qval = max(2, min(31, int(round((100 - q) * 0.29 + 2))))
            cmd += ['-q:v', str(qval)]
        elif fmt == 'webp':
            cmd += ['-quality', str(q)]
        elif fmt == 'avif':
            crf = max(12, min(48, int(round((100 - q) * 0.45 + 12))))
            cmd += ['-c:v', 'libaom-av1', '-still-picture', '1', '-crf', str(crf), '-cpu-used', '6']
        cmd += ['-frames:v', '1']
    else:
        raise ValueError(f'Unsupported source file type: {ext}')

    cmd.append(str(out_path))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, shell=False)
    if proc.returncode != 0 or not out_path.is_file():
        raise RuntimeError(f'FFmpeg convert failed: {(proc.stderr or "").strip()[:240]}')

    try:
        asset, _ = core.register(
            str(out_path),
            name=out_name,
            kind=out_kind,
            source='convert',
            metadata={'parent_asset_id': aid, 'chain_step': f'→ {fmt.upper()}', 'converted_from': ext.lstrip('.')},
        )
    finally:
        out_path.unlink(missing_ok=True)
    return {'ok': True, 'asset': asset}


# ---------- Live Asset Stats & Storage Breakdown ----------
def storage_stats() -> dict[str, Any]:
    """Calculate exact disk footprint across Gallery asset categories and staging temp files."""
    buckets: dict[str, dict[str, Any]] = {
        'images': {'label': 'Images', 'bytes': 0, 'count': 0},
        'videos': {'label': 'Videos', 'bytes': 0, 'count': 0},
        'audio': {'label': 'Audio / Music', 'bytes': 0, 'count': 0},
        'models3d': {'label': '3D & Motion', 'bytes': 0, 'count': 0},
        'other': {'label': 'Other Assets', 'bytes': 0, 'count': 0},
    }
    for a in core.asset_list('', None, None, limit=500):
        sz = int(a.get('bytes') or 0)
        ext = Path(str(a.get('stored_path') or '')).suffix.lower()
        if ext in IMAGE_EXTS:
            b = 'images'
        elif ext in VIDEO_EXTS:
            b = 'videos'
        elif ext in AUDIO_EXTS:
            b = 'audio'
        elif ext in {'.glb', '.gltf', '.fbx', '.obj', '.npz', '.bvh', '.blend'}:
            b = 'models3d'
        else:
            b = 'other'
        buckets[b]['bytes'] += sz
        buckets[b]['count'] += 1

    staging_dir = core.DATA / 'staging'
    staging_bytes = 0
    staging_files = 0
    if staging_dir.is_dir():
        for fp in staging_dir.rglob('*'):
            if fp.is_file():
                try:
                    staging_bytes += fp.stat().st_size
                    staging_files += 1
                except OSError:
                    pass

    backups_dir = core.DATA / 'backups'
    backup_bytes = sum(fp.stat().st_size for fp in backups_dir.rglob('*') if fp.is_file()) if backups_dir.is_dir() else 0

    try:
        disk = shutil.disk_usage(str(core.DATA))
        disk_free = disk.free
        disk_total = disk.total
    except OSError:
        disk_free = disk_total = 0

    total_assets_bytes = sum(v['bytes'] for v in buckets.values())
    return {
        'ok': True,
        'categories': list(buckets.values()),
        'total_assets_bytes': total_assets_bytes,
        'staging_bytes': staging_bytes,
        'staging_files': staging_files,
        'backup_bytes': backup_bytes,
        'disk_free_bytes': disk_free,
        'disk_total_bytes': disk_total,
    }


def cleanup_staging(min_age_sec: int = 3600) -> dict[str, Any]:
    """Safely remove stale temporary files in DATA/staging (never touches registered Gallery assets)."""
    import time as _time
    staging_dir = (core.DATA / 'staging').resolve()
    if not staging_dir.is_dir():
        return {'ok': True, 'removed': 0, 'freed_bytes': 0}
    cutoff = _time.time() - max(0, int(min_age_sec))
    removed = 0
    freed = 0
    for fp in list(staging_dir.iterdir()):
        if not fp.is_file() or not fp.resolve().is_relative_to(staging_dir):
            continue
        try:
            st = fp.stat()
            if st.st_mtime <= cutoff:
                fp.unlink(missing_ok=True)
                removed += 1
                freed += st.st_size
        except OSError:
            pass
    return {'ok': True, 'removed': removed, 'freed_bytes': freed}


# ---------- Interactive Prompt A/B Matrix ----------
def queue_ab_matrix(prompt: str, models: list[str] | None = None, cfgs: list[float] | None = None, seed: int | None = None) -> dict[str, Any]:
    """Queue a structured Model x CFG A/B comparison matrix (up to 12 cells) sharing one fixed seed."""
    text = str(prompt or '').strip()
    if not text:
        raise ValueError('Enter a prompt to compare.')
    clean_models = [str(m).strip() for m in (models or []) if str(m).strip()][:4] or ['']
    clean_cfgs = [max(1.0, min(15.0, float(x))) for x in (cfgs or [])[:4]] or [5.5]
    import random
    fixed_seed = int(seed) if seed not in (None, '') else random.randint(1, 2147483646)
    chat = core.create_chat(f'A/B Matrix · {text[:28]}')
    from . import router as studio_router
    cells: list[dict[str, Any]] = []
    for m in clean_models:
        for cfg in clean_cfgs:
            if len(cells) >= 12:
                break
            try:
                res = studio_router.handle_chat_turn(
                    chat['id'],
                    text,
                    mode='image',
                    checkpoint=m or None,
                    seed=fixed_seed,
                )
                jid = ((res.get('job') or {}).get('id')) or ((res.get('assistant_message') or {}).get('meta') or {}).get('job_id')
                cells.append({'model': m or 'Auto', 'cfg': cfg, 'seed': fixed_seed, 'job_id': jid or ''})
            except Exception as e:
                cells.append({'model': m or 'Auto', 'cfg': cfg, 'seed': fixed_seed, 'job_id': '', 'error': str(e)[:120]})
    return {'ok': True, 'chat_id': chat['id'], 'seed': fixed_seed, 'cells': cells}


# ---------- Asset Version Chains ----------
def _parse_meta(a: dict[str, Any]) -> dict[str, Any]:
    raw = a.get('metadata')
    if isinstance(raw, dict):
        return dict(raw)
    try:
        val = json.loads(raw or '{}')
        return val if isinstance(val, dict) else {}
    except Exception:
        return {}


def asset_chain(aid: str) -> dict[str, Any]:
    """Return the visual lineage tree (Original -> Upscaled -> Retouched -> Animated -> 3D GLB)."""
    all_assets = core.asset_list('', None, None, limit=500)
    by_id = {x['id']: x for x in all_assets}
    if aid not in by_id:
        raise KeyError('Asset not found')

    # Walk up to root with cycle protection
    root_id = aid
    seen: set[str] = set()
    while root_id not in seen:
        seen.add(root_id)
        parent = _parse_meta(by_id[root_id]).get('parent_asset_id')
        if parent and parent in by_id and parent not in seen:
            root_id = parent
        else:
            break

    children_map: dict[str, list[str]] = {}
    for x in all_assets:
        p = _parse_meta(x).get('parent_asset_id')
        if p and p in by_id and p != x['id']:
            children_map.setdefault(p, []).append(x['id'])

    nodes: list[dict[str, Any]] = []
    visited: set[str] = set()

    def walk(cur: str, depth: int) -> None:
        if cur in visited or depth > 12:
            return
        visited.add(cur)
        a = by_id[cur]
        meta = _parse_meta(a)
        nodes.append({
            'id': a['id'],
            'name': a['name'],
            'kind': a['kind'],
            'step': str(meta.get('chain_step') or ('Original' if depth == 0 else a['kind'].title())),
            'parent_id': meta.get('parent_asset_id') or '',
            'depth': depth,
            'is_current': a['id'] == aid,
            'url': f'/api/assets/{a["id"]}/file',
        })
        for ch in sorted(children_map.get(cur, []), key=lambda cid: by_id[cid].get('created', '')):
            walk(ch, depth + 1)

    walk(root_id, 0)
    return {'ok': True, 'root_id': root_id, 'current_id': aid, 'nodes': nodes}


def link_asset_parent(aid: str, parent_id: str, step: str = 'Variant') -> dict[str, Any]:
    """Manually link an asset to its parent in the version chain (cycle-safe)."""
    a = core.find_asset(aid)
    if not a:
        raise KeyError('Asset not found')
    clean_parent = str(parent_id or '').strip()
    if clean_parent == aid:
        raise ValueError('An asset cannot be its own parent.')
    if clean_parent:
        parent = core.find_asset(clean_parent)
        if not parent:
            raise KeyError('Parent asset not found')
        # Check for cycle
        all_assets = {x['id']: x for x in core.asset_list('', None, None, limit=500)}
        cur = clean_parent
        hops = 0
        while cur and cur in all_assets and hops < 30:
            if cur == aid:
                raise ValueError('Linking this parent would create a cycle.')
            cur = str(_parse_meta(all_assets[cur]).get('parent_asset_id') or '')
            hops += 1
    meta = _parse_meta(a)
    if clean_parent:
        meta['parent_asset_id'] = clean_parent
        meta['chain_step'] = (str(step or 'Variant').strip()[:32]) or 'Variant'
    else:
        meta.pop('parent_asset_id', None)
        meta.pop('chain_step', None)
    core.amend_asset(aid, {'metadata': meta})
    return asset_chain(aid)


# ---------- Local Prompt Vault / Recipe Cards ----------
def list_vault() -> list[dict[str, Any]]:
    with core.connect() as c:
        row = c.execute('SELECT value FROM schema_meta WHERE key=?', (_VAULT_META_KEY,)).fetchone()
    if not row:
        return []
    try:
        items = json.loads(row['value'])
        return items if isinstance(items, list) else []
    except Exception:
        return []


def _write_vault(items: list[dict[str, Any]]) -> None:
    with core.connect() as c:
        c.execute(
            'INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES (?,?,?)',
            (_VAULT_META_KEY, json.dumps(items[:200]), core.now()),
        )


def save_vault_card(card: dict[str, Any]) -> dict[str, Any]:
    prompt = str(card.get('prompt') or '').strip()
    if not prompt:
        raise ValueError('Recipe prompt cannot be empty.')
    entry = {
        'id': str(card.get('id') or ('rcp-' + uuid.uuid4().hex[:8]))[:40],
        'name': (str(card.get('name') or prompt[:36]).strip()[:80]) or 'Recipe',
        'prompt': prompt[:4000],
        'negative': str(card.get('negative') or '').strip()[:1500],
        'seed': str(card.get('seed') or '').strip()[:32],
        'model': str(card.get('model') or '').strip()[:160],
        'palette': str(card.get('palette') or '').strip()[:160],
        'mode': str(card.get('mode') or 'image').strip()[:20],
        'created': core.now(),
    }
    items = [x for x in list_vault() if x.get('id') != entry['id']]
    items.insert(0, entry)
    _write_vault(items)
    return entry


def delete_vault_card(vid: str) -> bool:
    items = list_vault()
    kept = [x for x in items if x.get('id') != vid]
    if len(kept) == len(items):
        return False
    _write_vault(kept)
    return True




def import_vault_cards(cards: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge imported JSON recipe cards into the local Prompt Vault (deduped by id or prompt+model+seed)."""
    existing = list_vault()
    seen_keys = {(str(x.get('prompt', '')).strip(), str(x.get('model', '')), str(x.get('seed', ''))) for x in existing}
    added = 0
    for c in (cards or [])[:200]:
        if not isinstance(c, dict) or not str(c.get('prompt') or '').strip():
            continue
        key = (str(c.get('prompt') or '').strip(), str(c.get('model') or ''), str(c.get('seed') or ''))
        if key in seen_keys:
            continue
        seen_keys.add(key)
        save_vault_card(c)
        added += 1
    return {'ok': True, 'added': added, 'total': len(list_vault())}


# ---------- Batch Convert Selected Assets -> ZIP ----------
def batch_convert_zip_bytes(ids: list[str], target_fmt: str, *, quality: int = 88, max_width: int = 0) -> tuple[bytes, int, list[str]]:
    """Convert multiple selected Gallery assets via FFmpeg into one in-memory ZIP without cluttering Gallery."""
    import io
    import zipfile

    fmt = (target_fmt or '').strip().lower().lstrip('.')
    if fmt == 'jpeg':
        fmt = 'jpg'
    all_fmts = set(AUDIO_FORMATS) | set(VIDEO_FORMATS) | set(IMAGE_FORMATS)
    if fmt not in all_fmts:
        raise ValueError(f'Unsupported target format: {fmt}')
    ffmpeg = _find_ffmpeg()
    q = max(30, min(100, int(quality or 88)))
    mw = max(0, min(4096, int(max_width or 0)))

    work_dir = core.DATA / 'staging' / ('bconv-' + uuid.uuid4().hex[:8])
    work_dir.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    converted = 0
    skipped: list[str] = []
    try:
        with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            for aid in (ids or [])[:40]:
                a = core.find_asset(str(aid))
                if not a:
                    skipped.append(str(aid))
                    continue
                src = Path(str(a.get('stored_path') or ''))
                if not src.is_file():
                    skipped.append(a.get('name', aid))
                    continue
                ext = src.suffix.lower()
                is_aud = ext in AUDIO_EXTS and fmt in AUDIO_FORMATS
                is_vid = ext in VIDEO_EXTS and fmt in VIDEO_FORMATS
                is_img = ext in IMAGE_EXTS and fmt in IMAGE_FORMATS
                if not (is_aud or is_vid or is_img):
                    skipped.append(a.get('name', aid))
                    continue
                stem = re.sub(r'[^a-zA-Z0-9_-]+', '-', src.stem).strip('-')[:48] or 'asset'
                out_name = f'{stem}-{aid[:5]}.{fmt}'
                out_path = work_dir / out_name
                cmd = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', str(src)]
                if is_aud:
                    cmd += _audio_codec_args(fmt)
                elif is_vid:
                    if fmt == 'gif':
                        cmd += ['-vf', 'fps=12,scale=min(640\\,iw):-2,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse']
                    elif fmt == 'webm':
                        cmd += ['-c:v', 'libvpx-vp9', '-crf', '32', '-b:v', '0', '-c:a', 'libopus', '-b:a', '128k']
                    else:
                        cmd += ['-c:v', 'libx264', '-crf', '22', '-pix_fmt', 'yuv420p', '-c:a', 'aac']
                else:
                    if fmt == 'ico':
                        cmd += ['-vf', 'scale=256:256:force_original_aspect_ratio=decrease,pad=256:256:(ow-iw)/2:(oh-ih)/2:color=0x00000000']
                    elif mw > 0:
                        cmd += ['-vf', f'scale=min({mw}\\,iw):-2']
                    if fmt == 'jpg':
                        cmd += ['-q:v', str(max(2, min(31, int(round((100 - q) * 0.29 + 2)))))]
                    elif fmt == 'webp':
                        cmd += ['-quality', str(q)]
                    cmd += ['-frames:v', '1']
                cmd.append(str(out_path))
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, shell=False)
                if proc.returncode == 0 and out_path.is_file():
                    zf.write(out_path, arcname=out_name)
                    converted += 1
                else:
                    skipped.append(a.get('name', aid))
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
    if converted == 0:
        raise ValueError(f'No selected assets were compatible with .{fmt.upper()}.')
    return buf.getvalue(), converted, skipped


# ---------- Image Crop / Resize / Aspect-Preset / Watermark ----------
CROP_PRESETS = {
    '16:9': (1920, 1080),
    '9:16': (1080, 1920),
    '1:1': (1024, 1024),
    'ue512': (512, 512),
    'ue1024': (1024, 1024),
    'ue2048': (2048, 2048),
    '4:3': (1440, 1080),
    'orig': (0, 0),
}


def transform_image(
    aid: str,
    *,
    preset: str = 'orig',
    watermark_text: str = '',
    watermark_pos: str = 'br',
    fmt: str = 'png',
) -> dict[str, Any]:
    """Crop/resize an image to a preset aspect ratio with optional corner text watermark (FFmpeg, 0 VRAM)."""
    a = core.find_asset(aid)
    if not a:
        raise KeyError('Asset not found')
    src = Path(str(a.get('stored_path') or ''))
    if not src.is_file() or src.suffix.lower() not in IMAGE_EXTS:
        raise ValueError('Select an existing image file.')
    out_fmt = (fmt or 'png').strip().lower().lstrip('.')
    if out_fmt == 'jpeg':
        out_fmt = 'jpg'
    if out_fmt not in IMAGE_FORMATS:
        raise ValueError(f'Unsupported image format: {out_fmt}')
    tw, th = CROP_PRESETS.get(preset, (0, 0))
    ffmpeg = _find_ffmpeg()
    out_dir = core.DATA / 'staging'
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r'[^a-zA-Z0-9_-]+', '-', src.stem).strip('-')[:48] or 'image'
    out_name = f'{stem}-{preset.replace(":", "x")}-{uuid.uuid4().hex[:5]}.{out_fmt}'
    out_path = out_dir / out_name

    vf: list[str] = []
    if tw > 0 and th > 0:
        vf.append(f'scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th}')
    wm = re.sub(r'[^A-Za-z0-9 _.,!@()/-]', '', str(watermark_text or '').strip())[:48]
    if wm:
        esc_wm = wm.replace(':', '\\:')
        font_opt = ''
        for fp in (r'C:\Windows\Fonts\segoeui.ttf', r'C:\Windows\Fonts\arial.ttf'):
            if Path(fp).is_file():
                font_opt = f"fontfile='{fp.replace(chr(92), '/').replace(':', chr(92) + ':')}':"
                break
        fs = max(16, int((th or 768) // 28))
        xy = {
            'tl': 'x=18:y=18',
            'tr': 'x=w-tw-18:y=18',
            'bl': 'x=18:y=h-th-18',
            'br': 'x=w-tw-18:y=h-th-18',
        }.get(watermark_pos, 'x=w-tw-18:y=h-th-18')
        vf.append(f"drawtext={font_opt}text='{esc_wm}':fontcolor=white@0.88:fontsize={fs}:box=1:boxcolor=black@0.48:boxborderw=8:{xy}")

    cmd = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', str(src)]
    if vf:
        cmd += ['-vf', ','.join(vf)]
    if out_fmt == 'jpg':
        cmd += ['-q:v', '3']
    elif out_fmt == 'webp':
        cmd += ['-quality', '92']
    cmd += ['-frames:v', '1', str(out_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90, shell=False)
    if proc.returncode != 0 or not out_path.is_file():
        raise RuntimeError(f'Image transform failed: {(proc.stderr or "").strip()[:240]}')
    try:
        asset, _ = core.register(
            str(out_path),
            name=out_name,
            kind='concept',
            source='image-transform',
            metadata={'parent_asset_id': aid, 'chain_step': f'Crop {preset}' if not wm else f'{preset} + WM'},
        )
    finally:
        out_path.unlink(missing_ok=True)
    return {'ok': True, 'asset': asset}


# ---------- Video Frame Grabber, Speed, Mute, Reverse & Lanczos Upscale ----------
def _has_audio_stream(src: Path) -> bool:
    ffprobe = shutil.which('ffprobe')
    if not ffprobe:
        return False
    p = subprocess.run(
        [ffprobe, '-v', 'error', '-select_streams', 'a', '-show_entries', 'stream=index', '-of', 'csv=p=0', str(src)],
        capture_output=True, text=True, timeout=15, shell=False,
    )
    return bool(p.stdout.strip())


def video_tool(
    aid: str,
    action: str,
    *,
    time_sec: float = 0.0,
    speed: float = 1.0,
    target_height: int = 1080,
) -> dict[str, Any]:
    """FFmpeg zero-VRAM video utilities: grab_frame, speed, mute, reverse, upscale (Lanczos)."""
    a = core.find_asset(aid)
    if not a:
        raise KeyError('Asset not found')
    src = Path(str(a.get('stored_path') or ''))
    if not src.is_file() or src.suffix.lower() not in VIDEO_EXTS:
        raise ValueError('Select an existing video file.')
    act = (action or '').strip().lower()
    ffmpeg = _find_ffmpeg()
    out_dir = core.DATA / 'staging'
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r'[^a-zA-Z0-9_-]+', '-', src.stem).strip('-')[:44] or 'video'

    if act == 'grab_frame':
        ts = max(0.0, min(7200.0, float(time_sec or 0.0)))
        out_name = f'{stem}-frame-{ts:.1f}s-{uuid.uuid4().hex[:5]}.png'
        out_path = out_dir / out_name
        cmd = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-ss', f'{ts:.3f}', '-i', str(src), '-frames:v', '1', str(out_path)]
        out_kind, step = 'concept', f'Frame {ts:.1f}s'
    elif act == 'mute':
        out_name = f'{stem}-muted-{uuid.uuid4().hex[:5]}.mp4'
        out_path = out_dir / out_name
        cmd = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', str(src), '-c:v', 'copy', '-an', '-movflags', '+faststart', str(out_path)]
        out_kind, step = 'video', 'Muted'
    elif act == 'speed':
        spd = max(0.25, min(4.0, float(speed or 1.0)))
        out_name = f'{stem}-{spd:g}x-{uuid.uuid4().hex[:5]}.mp4'
        out_path = out_dir / out_name
        v_pts = 1.0 / spd
        cmd = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', str(src)]
        if _has_audio_stream(src):
            # Chain atempo filters since each supports 0.5–2.0
            a_parts: list[str] = []
            rem = spd
            while rem > 2.0:
                a_parts.append('atempo=2.0'); rem /= 2.0
            while rem < 0.5:
                a_parts.append('atempo=0.5'); rem /= 0.5
            a_parts.append(f'atempo={rem:.4f}')
            cmd += ['-filter_complex', f'[0:v]setpts={v_pts:.4f}*PTS[v];[0:a]{",".join(a_parts)}[a]', '-map', '[v]', '-map', '[a]', '-c:a', 'aac']
        else:
            cmd += ['-vf', f'setpts={v_pts:.4f}*PTS', '-an']
        cmd += ['-c:v', 'libx264', '-crf', '20', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(out_path)]
        out_kind, step = 'video', f'Speed {spd:g}x'
    elif act == 'reverse':
        out_name = f'{stem}-rev-{uuid.uuid4().hex[:5]}.mp4'
        out_path = out_dir / out_name
        cmd = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', str(src), '-vf', 'reverse', '-an', '-c:v', 'libx264', '-crf', '20', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(out_path)]
        out_kind, step = 'video', 'Reversed'
    elif act == 'upscale':
        h = target_height if target_height in (720, 1080, 1440, 2160) else 1080
        out_name = f'{stem}-{h}p-{uuid.uuid4().hex[:5]}.mp4'
        out_path = out_dir / out_name
        cmd = [
            ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', str(src),
            '-vf', f'scale=-2:{h}:flags=lanczos,unsharp=5:5:0.45:3:3:0.0',
            '-c:v', 'libx264', '-crf', '18', '-preset', 'medium', '-pix_fmt', 'yuv420p',
            '-c:a', 'copy', '-movflags', '+faststart', str(out_path),
        ]
        out_kind, step = 'video', f'Upscaled {h}p'
    else:
        raise ValueError("Action must be 'grab_frame', 'mute', 'speed', 'reverse', or 'upscale'.")

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, shell=False)
    if proc.returncode != 0 or not out_path.is_file():
        raise RuntimeError(f'Video tool failed: {(proc.stderr or "").strip()[:240]}')
    try:
        asset, _ = core.register(
            str(out_path),
            name=out_name,
            kind=out_kind,
            source=f'video-{act}',
            metadata={'parent_asset_id': aid, 'chain_step': step},
        )
    finally:
        out_path.unlink(missing_ok=True)
    return {'ok': True, 'asset': asset}


# ---------- Smart Collections (Dynamic Gallery Filter Rules) ----------
_COLL_META_KEY = 'smart_collections_v1'


def list_collections() -> list[dict[str, Any]]:
    with core.connect() as c:
        row = c.execute('SELECT value FROM schema_meta WHERE key=?', (_COLL_META_KEY,)).fetchone()
    if not row:
        return []
    try:
        val = json.loads(row['value'])
        return val if isinstance(val, list) else []
    except Exception:
        return []


def save_collection(item: dict[str, Any]) -> dict[str, Any]:
    name = str(item.get('name') or '').strip()[:48]
    if not name:
        raise ValueError('Collection name is required.')
    entry = {
        'id': str(item.get('id') or ('col-' + uuid.uuid4().hex[:7]))[:32],
        'name': name,
        'kind': str(item.get('kind') or 'all').strip()[:16],
        'query': str(item.get('query') or '').strip()[:120],
        'created': core.now(),
    }
    items = [x for x in list_collections() if x.get('id') != entry['id']]
    items.append(entry)
    with core.connect() as c:
        c.execute(
            'INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES (?,?,?)',
            (_COLL_META_KEY, json.dumps(items[:30]), core.now()),
        )
    return entry


def delete_collection(cid: str) -> bool:
    items = list_collections()
    kept = [x for x in items if x.get('id') != cid]
    if len(kept) == len(items):
        return False
    with core.connect() as c:
        c.execute(
            'INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES (?,?,?)',
            (_COLL_META_KEY, json.dumps(kept), core.now()),
        )
    return True


# ---------- Reusable Workflow Action Macros ----------
_MACRO_META_KEY = 'action_macros_v1'
DEFAULT_MACROS = [
    {'id': 'mac-ue-tex', 'name': 'UE Texture 1024 + PNG', 'steps': ['crop:ue1024', 'fmt:png'], 'builtin': True},
    {'id': 'mac-yt-thumb', 'name': 'YouTube 16:9 + WebP', 'steps': ['crop:16:9', 'fmt:webp'], 'builtin': True},
    {'id': 'mac-reel-wm', 'name': 'Reels 9:16 + Watermark', 'steps': ['crop:9:16', 'wm:Atelier AI'], 'builtin': True},
    {'id': 'mac-game-audio', 'name': 'Game Audio OGG (-0.3s fade)', 'steps': ['fade_ogg'], 'builtin': True},
    {'id': 'mac-vid-1080', 'name': 'Video → 1080p Faststart', 'steps': ['vid_1080'], 'builtin': True},
]


def list_macros() -> list[dict[str, Any]]:
    with core.connect() as c:
        row = c.execute('SELECT value FROM schema_meta WHERE key=?', (_MACRO_META_KEY,)).fetchone()
    custom: list[dict[str, Any]] = []
    if row:
        try:
            val = json.loads(row['value'])
            if isinstance(val, list):
                custom = val
        except Exception:
            pass
    return [*DEFAULT_MACROS, *custom]


def save_macro(item: dict[str, Any]) -> dict[str, Any]:
    name = str(item.get('name') or '').strip()[:56]
    steps = [str(s).strip()[:64] for s in (item.get('steps') or []) if str(s).strip()][:8]
    if not name or not steps:
        raise ValueError('Macro needs a name and at least one step.')
    entry = {
        'id': str(item.get('id') or ('mac-' + uuid.uuid4().hex[:7]))[:36],
        'name': name,
        'steps': steps,
        'created': core.now(),
    }
    custom = [x for x in list_macros() if not x.get('builtin') and x.get('id') != entry['id']]
    custom.append(entry)
    with core.connect() as c:
        c.execute('INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES (?,?,?)', (_MACRO_META_KEY, json.dumps(custom[:40]), core.now()))
    return entry


def delete_macro(mid: str) -> bool:
    custom = [x for x in list_macros() if not x.get('builtin')]
    kept = [x for x in custom if x.get('id') != mid]
    if len(kept) == len(custom):
        return False
    with core.connect() as c:
        c.execute('INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES (?,?,?)', (_MACRO_META_KEY, json.dumps(kept), core.now()))
    return True


def run_macro(mid: str, aid: str) -> dict[str, Any]:
    """Execute a multi-step zero-VRAM FFmpeg macro on an asset, chaining outputs in Version Chain."""
    macro = next((m for m in list_macros() if m.get('id') == mid), None)
    if not macro:
        raise KeyError('Macro not found')
    cur_id = aid
    produced: list[dict[str, Any]] = []
    for step in macro.get('steps') or []:
        if step.startswith('crop:'):
            preset = step.split(':', 1)[1]
            r = transform_image(cur_id, preset=preset, fmt='png')
        elif step.startswith('wm:'):
            txt = step.split(':', 1)[1]
            r = transform_image(cur_id, preset='orig', watermark_text=txt, fmt='png')
        elif step.startswith('fmt:'):
            fmt = step.split(':', 1)[1]
            r = convert_media(cur_id, fmt)
        elif step == 'fade_ogg':
            r = process_audio(cur_id, fade_in=0.1, fade_out=0.3, fmt='ogg')
        elif step == 'vid_1080':
            r = video_tool(cur_id, 'upscale', target_height=1080)
        else:
            continue
        if r.get('asset'):
            cur_id = r['asset']['id']
            produced.append(r['asset'])
    if not produced:
        raise ValueError('No compatible macro steps ran on this asset.')
    return {'ok': True, 'macro': macro['name'], 'final_asset': produced[-1], 'steps_run': len(produced)}


# ---------- Multi-Speaker Dialogue Stitcher + Background Music Ducking ----------
def stitch_dialogue_audio(
    stem_ids: list[str],
    *,
    bg_music_id: str = '',
    gap_sec: float = 0.35,
    bg_volume: float = 0.22,
    fmt: str = 'mp3',
) -> dict[str, Any]:
    """Concatenate dialogue/voice stems with optional gap and ducked background music bed via FFmpeg."""
    ffmpeg = _find_ffmpeg()
    stems: list[Path] = []
    for sid in (stem_ids or [])[:16]:
        a = core.find_asset(str(sid))
        if a:
            p = Path(str(a.get('stored_path') or ''))
            if p.is_file() and p.suffix.lower() in AUDIO_EXTS:
                stems.append(p)
    if not stems:
        raise ValueError('Select at least one valid audio stem.')
    out_fmt = fmt if fmt in {'mp3', 'ogg', 'wav', 'flac'} else 'mp3'
    bg_path = None
    if bg_music_id:
        bg_a = core.find_asset(bg_music_id)
        if bg_a and Path(str(bg_a.get('stored_path') or '')).is_file():
            bg_path = Path(str(bg_a['stored_path']))

    out_dir = core.DATA / 'staging'
    out_dir.mkdir(parents=True, exist_ok=True)
    out_name = f'dialogue-mix-{uuid.uuid4().hex[:6]}.{out_fmt}'
    out_path = out_dir / out_name
    gap = max(0.0, min(5.0, float(gap_sec or 0.35)))
    vol = max(0.02, min(0.9, float(bg_volume or 0.22)))

    cmd = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error']
    for s in stems:
        cmd += ['-i', str(s)]
    fc_parts: list[str] = []
    concat_ins: list[str] = []
    for i in range(len(stems)):
        pad = f',apad=pad_dur={gap:.2f}' if (gap > 0 and i < len(stems) - 1) else ''
        fc_parts.append(f'[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo{pad}[a{i}]')
        concat_ins.append(f'[a{i}]')
    fc_parts.append(f'{"".join(concat_ins)}concat=n={len(stems)}:v=0:a=1[voice]')
    if bg_path:
        bg_idx = len(stems)
        cmd += ['-stream_loop', '-1', '-i', str(bg_path)]
        fc_parts.append(f'[{bg_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={vol:.2f}[bg]')
        fc_parts.append('[voice][bg]amix=inputs=2:duration=first:dropout_transition=2[out]')
        map_lbl = '[out]'
    else:
        map_lbl = '[voice]'
    cmd += ['-filter_complex', ';'.join(fc_parts), '-map', map_lbl] + _audio_codec_args(out_fmt) + [str(out_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, shell=False)
    if proc.returncode != 0 or not out_path.is_file():
        raise RuntimeError(f'Dialogue stitch failed: {(proc.stderr or "").strip()[:240]}')
    try:
        asset, _ = core.register(
            str(out_path),
            name=out_name,
            kind='music',
            source='dialogue-stitch',
            metadata={'parent_asset_id': stem_ids[0], 'chain_step': f'Mix ({len(stems)} stems)', 'bg_music': bool(bg_path)},
        )
    finally:
        out_path.unlink(missing_ok=True)
    return {'ok': True, 'asset': asset, 'stems_mixed': len(stems), 'bg_mixed': bool(bg_path)}


# ---------- Automated Health & Duplicate Digest ----------
def health_digest() -> dict[str, Any]:
    """Quick scan of broken Gallery links, temp staging bloat, and duplicate asset hashes."""
    all_assets = core.asset_list('', None, None, limit=500)
    missing = 0
    seen_hashes: dict[str, int] = {}
    for a in all_assets:
        p = Path(str(a.get('stored_path') or ''))
        if not p.is_file():
            missing += 1
        h = str(a.get('sha256') or '')
        if h:
            seen_hashes[h] = seen_hashes.get(h, 0) + 1
    dup_count = sum(v - 1 for v in seen_hashes.values() if v > 1)
    st = storage_stats()
    try:
        up = updates.get_state() if 'updates' in globals() else {}
    except Exception:
        up = {}
    return {
        'ok': True,
        'total_assets': len(all_assets),
        'missing_files': missing,
        'duplicate_assets': dup_count,
        'staging_mb': round(st.get('staging_bytes', 0) / (1024 ** 2), 1),
        'staging_files': st.get('staging_files', 0),
        'disk_free_gb': round(st.get('disk_free_bytes', 0) / (1024 ** 3), 1),
        'needs_attention': bool(missing > 0 or dup_count > 0 or st.get('staging_files', 0) > 20),
    }


# ---------- Batch Export Preset Packs (Unreal Engine / Web) ----------
def export_pack_zip(ids: list[str], pack: str = 'unreal') -> tuple[bytes, int, list[str]]:
    """Build a folder-structured Unreal Engine or Web asset pack ZIP via FFmpeg."""
    import io
    import zipfile

    kind = (pack or 'unreal').strip().lower()
    if kind not in {'unreal', 'web'}:
        raise ValueError("Pack must be 'unreal' or 'web'.")
    ffmpeg = _find_ffmpeg()
    work_dir = core.DATA / 'staging' / ('pack-' + uuid.uuid4().hex[:8])
    work_dir.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    count = 0
    skipped: list[str] = []
    try:
        with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            for aid in (ids or [])[:40]:
                a = core.find_asset(str(aid))
                if not a:
                    skipped.append(str(aid))
                    continue
                src = Path(str(a.get('stored_path') or ''))
                if not src.is_file():
                    skipped.append(a.get('name', aid))
                    continue
                ext = src.suffix.lower()
                stem = re.sub(r'[^a-zA-Z0-9_-]+', '-', src.stem).strip('-')[:48] or 'asset'
                if ext in IMAGE_EXTS:
                    fmt = 'png' if kind == 'unreal' else 'webp'
                    folder = 'textures' if kind == 'unreal' else 'images'
                    out_p = work_dir / f'{stem}-{aid[:5]}.{fmt}'
                    cmd = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', str(src)]
                    if fmt == 'webp':
                        cmd += ['-quality', '88']
                    cmd += ['-frames:v', '1', str(out_p)]
                elif ext in AUDIO_EXTS:
                    fmt = 'ogg' if kind == 'unreal' else 'mp3'
                    folder = 'audio'
                    out_p = work_dir / f'{stem}-{aid[:5]}.{fmt}'
                    cmd = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', str(src)] + _audio_codec_args(fmt) + [str(out_p)]
                elif ext in VIDEO_EXTS:
                    if kind == 'unreal':
                        zf.write(src, arcname=f'video/{stem}-{aid[:5]}{ext}')
                        count += 1
                        continue
                    folder = 'video'
                    out_p = work_dir / f'{stem}-{aid[:5]}.webm'
                    cmd = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', str(src), '-c:v', 'libvpx-vp9', '-crf', '30', '-b:v', '0', '-c:a', 'libopus', '-b:a', '128k', str(out_p)]
                elif ext in {'.glb', '.gltf', '.fbx', '.obj'}:
                    zf.write(src, arcname=f'meshes/{stem}-{aid[:5]}{ext}')
                    count += 1
                    continue
                else:
                    skipped.append(a.get('name', aid))
                    continue
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, shell=False)
                if proc.returncode == 0 and out_p.is_file():
                    zf.write(out_p, arcname=f'{folder}/{out_p.name}')
                    count += 1
                else:
                    skipped.append(a.get('name', aid))
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
    if count == 0:
        raise ValueError('No compatible assets selected for export pack.')
    return buf.getvalue(), count, skipped
