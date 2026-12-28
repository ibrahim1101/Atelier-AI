"""Programmatic Content & Showcase Video Studio (M4).

CPU-only, zero GPU VRAM, zero paid API dependencies.
Uses FFmpeg (`lavfi` + `drawtext` / `scale` / `concat`) to render crisp launch,
demo, portfolio, and social-media showcase videos directly from authorized project
metadata/README facts in 16:9, 9:16, or 1:1 formats.

Designed to accept optional `heygen-com/hyperframes` (Apache-2.0) / `latent-spaces/brag` (MIT)
HTML/CSS renderers when installed under `data/engines/showcase/`.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

from . import core

FORMATS = {
    'landscape': (1280, 720),   # 16:9 YouTube / Steam / Desktop
    'portrait': (720, 1280),    # 9:16 Shorts / Reels / TikTok
    'square': (720, 720),       # 1:1 Feed / Social
}


def _escape_drawtext(text: str) -> str:
    s = re.sub(r'[\r\n\t]+', ' ', str(text or '')).strip()
    return s.replace('\\', '\\\\').replace(':', '\\:').replace("'", "\\'").replace('%', '\\%')


def hyperframes_status() -> dict[str, Any]:
    node = shutil.which('node')
    hf_dir = core.DATA / 'engines' / 'showcase' / 'hyperframes'
    return {
        'node_installed': bool(node),
        'node_path': node or '',
        'hyperframes_installed': hf_dir.is_dir(),
        'ffmpeg_available': bool(shutil.which('ffmpeg')),
        'builtin_cpu_renderer': bool(shutil.which('ffmpeg')),
    }


def analyze_project_dir(project_dir: str) -> dict[str, Any]:
    """Read-only extraction of real project name & headline from README (zero invented features)."""
    p = Path(project_dir).expanduser().resolve()
    if not p.is_dir():
        raise FileNotFoundError(f'Project directory not found: {p}')
    readme = next((p / n for n in ('README.md', 'readme.md', 'README.txt') if (p / n).is_file()), None)
    title = p.name
    bullets: list[str] = []
    if readme:
        lines = readme.read_text(encoding='utf8', errors='replace').splitlines()
        for line in lines[:80]:
            st = line.strip()
            if st.startswith('# ') and title == p.name:
                title = st.lstrip('# ').strip()[:64]
            elif (st.startswith('- ') or st.startswith('* ')) and len(st) > 6 and len(bullets) < 5:
                clean = re.sub(r'[`*_]+', '', st[2:]).strip()[:90]
                if not re.search(r'(password|token|secret|api[_-]?key)', clean, re.I):
                    bullets.append(clean)
    return {
        'project_dir': str(p),
        'title': title,
        'readme_found': bool(readme),
        'highlights': bullets,
        'untrusted_data': True,
    }


def render_showcase_video(
    title: str,
    slides: list[str],
    *,
    aspect: str = 'landscape',
    seconds_per_slide: float = 3.0,
    music_asset_id: str | None = None,
    bg_hex: str = '0x0f121a',
    accent_hex: str = '0xe59164',
) -> dict[str, Any]:
    """Render a real playable MP4 showcase video purely on CPU via FFmpeg."""
    ff = shutil.which('ffmpeg')
    if not ff:
        raise RuntimeError('FFmpeg not found on PATH — required for showcase rendering.')
    w, h = FORMATS.get(aspect, FORMATS['landscape'])
    clean_slides = [str(s).strip() for s in slides if str(s).strip()][:8]
    if not clean_slides:
        clean_slides = [title]

    sid = f'show_{uuid.uuid4().hex[:10]}'
    work = core.DATA / 'exports' / sid
    work.mkdir(parents=True, exist_ok=True)
    no_win = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    dur = max(1.5, min(10.0, float(seconds_per_slide)))

    clip_paths: list[Path] = []
    # Pick a guaranteed Windows/system font for drawtext reliability
    font_candidates = [
        Path(r'C:\Windows\Fonts\segoeui.ttf'),
        Path(r'C:\Windows\Fonts\arial.ttf'),
    ]
    font_arg = ''
    for fc in font_candidates:
        if fc.is_file():
            fstr = fc.as_posix().replace(':', r'\:')
            font_arg = f"fontfile='{fstr}':"
            break

    # Header + slide cards (use UTF-8 textfiles so apostrophes/colons/unicode never break FFmpeg)
    cards = [(title, "Atelier AI - Showcase")] + [(s, f'{idx + 1} / {len(clean_slides)}') for idx, s in enumerate(clean_slides)]
    for idx, (main_txt, sub_txt) in enumerate(cards):
        out_clip = work / f'card_{idx:02d}.mp4'
        main_tf = work / f'card_{idx:02d}_main.txt'
        sub_tf = work / f'card_{idx:02d}_sub.txt'
        main_tf.write_text(str(main_txt)[:68], encoding='utf8')
        sub_tf.write_text(str(sub_txt)[:60], encoding='utf8')
        mf = main_tf.as_posix().replace(':', r'\:')
        sf = sub_tf.as_posix().replace(':', r'\:')
        vf = (
            f"drawbox=x=0:y=0:w=iw:h=8:color={accent_hex}@1.0:t=fill,"
            f"drawtext={font_arg}textfile='{mf}':fontcolor=white:fontsize={max(24, w // 22)}:x=(w-text_w)/2:y=(h-text_h)/2-18,"
            f"drawtext={font_arg}textfile='{sf}':fontcolor={accent_hex}:fontsize={max(14, w // 48)}:x=(w-text_w)/2:y=(h/2)+34,"
            "fade=t=in:st=0:d=0.35,format=yuv420p"
        )
        cmd = [
            ff, '-y', '-nostdin', '-v', 'error',
            '-f', 'lavfi', '-i', f'color=c={bg_hex}:s={w}x{h}:d={dur:.2f}:r=30',
            '-vf', vf,
            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21', '-an',
            str(out_clip),
        ]
        subprocess.run(cmd, check=True, timeout=90, capture_output=True, creationflags=no_win)
        clip_paths.append(out_clip)

    concat_txt = work / 'concat.txt'
    concat_txt.write_text('\n'.join(f"file '{p.as_posix()}'" for p in clip_paths), encoding='utf8')
    joined = work / 'joined.mp4'
    subprocess.run(
        [ff, '-y', '-nostdin', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', str(concat_txt), '-c', 'copy', str(joined)],
        check=True, timeout=90, capture_output=True, creationflags=no_win,
    )

    final_mp4 = work / f'{sid}_{aspect}.mp4'
    music_a = core.find_asset(music_asset_id) if music_asset_id else None
    if music_a and Path(music_a['stored_path']).is_file():
        subprocess.run(
            [ff, '-y', '-nostdin', '-v', 'error', '-i', str(joined), '-i', music_a['stored_path'],
             '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-shortest', str(final_mp4)],
            check=True, timeout=90, capture_output=True, creationflags=no_win,
        )
    else:
        shutil.copy2(joined, final_mp4)

    asset, _ = core.register(
        str(final_mp4),
        name=f'{re.sub(r"[^A-Za-z0-9_-]+", "_", title).strip("_")[:36] or sid}_{aspect}.mp4',
        kind='video',
        source='showcase-studio',
        metadata={'showcase_id': sid, 'aspect': aspect, 'width': w, 'height': h, 'cards': len(cards), 'renderer': 'ffmpeg-cpu'},
    )
    return {
        'id': sid,
        'aspect': aspect,
        'resolution': f'{w}x{h}',
        'duration_sec': round(len(cards) * dur, 1),
        'asset': asset,
    }
