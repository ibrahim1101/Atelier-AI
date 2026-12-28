"""Safe, allowlisted PC App Bridge for Atelier AI.

Discovers installed development & creative applications (Antigravity, VS Code,
Android Studio, Blender, Unreal Engine, Terminal, File Explorer) plus user-added
custom apps. Creates structured handoff folders (`TASK.md` + optional HTML/logs/
assets) and launches ONLY allowlisted executables directly with no shell.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

from . import core

CUSTOM_APPS_KEY = 'custom_pc_apps'
HANDOFF_DIR = core.DATA / 'handoffs'

# Strictly strip obvious secrets before writing any handoff TASK.md
_SECRET_RE = re.compile(
    r'(hf_[A-Za-z0-9]{15,}|sk-[A-Za-z0-9]{15,}|AIza[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{20,}|'
    r'(?:remote_pin|civitai_api_key|api_key|token|password)\s*[:=]\s*["\']?[^\s"\']+)',
    re.I,
)


def _scrub(text: str) -> str:
    return _SECRET_RE.sub('[REDACTED]', str(text or ''))


def _find_first(patterns: list[str], which_name: str = '') -> str:
    if which_name:
        hit = shutil.which(which_name)
        if hit and Path(hit).is_file():
            return str(Path(hit).resolve())
    local = os.environ.get('LOCALAPPDATA', '')
    pf = os.environ.get('ProgramFiles', r'C:\Program Files')
    for pat in patterns:
        expanded = pat.replace('%LOCALAPPDATA%', local).replace('%ProgramFiles%', pf)
        for match in sorted(glob.glob(expanded), reverse=True):
            p = Path(match)
            if p.is_file():
                return str(p.resolve())
    return ''


def _builtin_specs() -> list[dict[str, Any]]:
    cfg = core.settings()
    return [
        {
            'id': 'antigravity',
            'name': 'Antigravity',
            'kind': 'AI IDE',
            'description': 'Open projects, websites, or error logs in Antigravity for deep debugging & agentic coding.',
            'exe': _find_first([
                r'%LOCALAPPDATA%\Programs\antigravity\Antigravity.exe',
                r'%LOCALAPPDATA%\Programs\antigravity\antigravity.exe',
                r'%ProgramFiles%\Antigravity\Antigravity.exe',
            ], 'agy'),
            'supports_folder': True,
        },
        {
            'id': 'vscode',
            'name': 'VS Code',
            'kind': 'Code Editor',
            'description': 'Open generated websites, plugins, or Studio source code in Visual Studio Code.',
            'exe': _find_first([
                r'%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe',
                r'%ProgramFiles%\Microsoft VS Code\Code.exe',
            ], 'code'),
            'supports_folder': True,
        },
        {
            'id': 'android_studio',
            'name': 'Android Studio',
            'kind': 'Mobile IDE',
            'description': 'Open Atelier AI mobile companion Android project for builds & debugging.',
            'exe': _find_first([
                r'%ProgramFiles%\Android\Android Studio\bin\studio64.exe',
            ]),
            'supports_folder': True,
        },
        {
            'id': 'blender',
            'name': 'Blender',
            'kind': '3D Studio',
            'description': 'Refine generated 3D assets (.glb / .fbx / .obj) or motion rigs.',
            'exe': _find_first([
                r'%ProgramFiles%\Blender Foundation\Blender*\blender.exe',
            ], 'blender'),
            'supports_folder': False,
        },
        {
            'id': 'unreal',
            'name': 'Unreal Engine',
            'kind': 'Game Engine',
            'description': 'Open configured Unreal Engine editor for game assets & scenes.',
            'exe': str(cfg.get('unreal_editor') or '') if str(cfg.get('unreal_editor') or '').strip() and Path(str(cfg.get('unreal_editor'))).is_file() else _find_first([
                r'%ProgramFiles%\Epic Games\UE_*\Engine\Binaries\Win64\UnrealEditor.exe',
                r'E:\Epic Games\UE_*\Engine\Binaries\Win64\UnrealEditor.exe',
            ]),
            'supports_folder': False,
        },
        {
            'id': 'terminal',
            'name': 'Windows Terminal',
            'kind': 'Terminal',
            'description': 'Open a terminal window at a project folder.',
            'exe': _find_first([r'%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe'], 'wt'),
            'supports_folder': True,
        },
        {
            'id': 'explorer',
            'name': 'File Explorer',
            'kind': 'System',
            'description': 'Reveal any project or handoff folder in File Explorer.',
            'exe': _find_first([r'C:\Windows\explorer.exe'], 'explorer'),
            'supports_folder': True,
        },
    ]


def _custom_apps() -> list[dict[str, Any]]:
    raw = core.settings().get(CUSTOM_APPS_KEY) or []
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        exe = str(item.get('exe') or '').strip()
        aid = str(item.get('id') or '').strip()
        if not aid or not exe:
            continue
        out.append({
            'id': aid,
            'name': str(item.get('name') or Path(exe).stem)[:48],
            'kind': str(item.get('kind') or 'Custom')[:24],
            'description': str(item.get('description') or 'User-registered local application.')[:140],
            'exe': exe if Path(exe).is_file() else '',
            'supports_folder': True,
            'custom': True,
        })
    return out


def discover_apps() -> list[dict[str, Any]]:
    out = []
    for spec in _builtin_specs() + _custom_apps():
        out.append({**spec, 'installed': bool(spec.get('exe'))})
    return out


def add_custom_app(name: str, exe_path: str, kind: str = 'Custom', description: str = '') -> dict[str, Any]:
    clean_name = (name or '').strip()[:48]
    p = Path((exe_path or '').strip()).expanduser()
    if not clean_name:
        raise ValueError('Enter an application name.')
    if not p.is_file() or p.suffix.lower() not in {'.exe', '.cmd', '.bat'}:
        raise ValueError('Enter a valid path to an existing executable (.exe).')
    items = list(core.settings().get(CUSTOM_APPS_KEY) or [])
    entry = {
        'id': 'custom-' + uuid.uuid4().hex[:8],
        'name': clean_name,
        'exe': str(p.resolve()),
        'kind': (kind or 'Custom').strip()[:24],
        'description': (description or '').strip()[:140],
    }
    items.append(entry)
    core.save_settings({CUSTOM_APPS_KEY: items})
    return {**entry, 'installed': True}


def remove_custom_app(app_id: str) -> bool:
    items = list(core.settings().get(CUSTOM_APPS_KEY) or [])
    kept = [x for x in items if isinstance(x, dict) and x.get('id') != app_id]
    if len(kept) == len(items):
        return False
    core.save_settings({CUSTOM_APPS_KEY: kept})
    return True


def _launch_exe(app_spec: dict[str, Any], target_path: str | None = None) -> dict[str, Any]:
    exe = str(app_spec.get('exe') or '').strip()
    if not exe or not Path(exe).is_file():
        raise FileNotFoundError(f'{app_spec.get("name", "App")} is not installed or path is missing.')
    cmd = [exe]
    if target_path:
        if '\x00' in target_path:
            raise ValueError('Invalid target path.')
        tp = Path(target_path).expanduser().resolve()
        if not tp.exists():
            raise ValueError(f'Target not found: {tp}')
        if app_spec['id'] == 'terminal' and tp.is_dir():
            cmd += ['-d', str(tp)]
        else:
            cmd.append(str(tp))
    flags = 0
    if os.name == 'nt':
        flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=flags,
    )
    return {'ok': True, 'app': app_spec['name'], 'target': target_path or ''}


def launch_app(app_id: str, target_path: str | None = None) -> dict[str, Any]:
    spec = next((a for a in discover_apps() if a['id'] == app_id), None)
    if not spec:
        raise KeyError(f'Unknown app: {app_id}')
    if target_path == '@studio':
        target_path = str(core.ROOT)
    elif target_path == '@android':
        target_path = str(core.ROOT / 'mobile' / 'android')
    elif target_path == '@models':
        from . import local_models
        target_path = str(local_models.default_model_dir())
    return _launch_exe(spec, target_path)


def create_handoff(
    app_id: str,
    title: str,
    summary: str,
    files: dict[str, str] | None = None,
    open_now: bool = True,
) -> dict[str, Any]:
    """Create a clean, secret-scrubbed handoff folder with TASK.md + optional files,
    and optionally open it directly in Antigravity / VS Code / Explorer."""
    spec = next((a for a in discover_apps() if a['id'] == app_id), None)
    if not spec:
        raise KeyError(f'Unknown app: {app_id}')
    HANDOFF_DIR.mkdir(parents=True, exist_ok=True)
    hid = 'handoff-' + uuid.uuid4().hex[:8]
    folder = HANDOFF_DIR / hid
    folder.mkdir(parents=True, exist_ok=True)

    safe_title = _scrub((title or 'Atelier AI Task').strip()[:90])
    safe_summary = _scrub((summary or '').strip()[:12000])
    task_md = (
        f'# {safe_title}\n\n'
        f'Handed off from **Atelier AI** (`{core.now()}`).\n\n'
        f'## Context & Goal\n\n{safe_summary}\n'
    )
    (folder / 'TASK.md').write_text(task_md, encoding='utf-8')
    saved_files = ['TASK.md']
    for fname, content in (files or {}).items():
        safe_name = re.sub(r'[^a-zA-Z0-9._-]+', '_', Path(str(fname)).name)
        if not safe_name or safe_name.startswith('.'):
            continue
        (folder / safe_name).write_text(_scrub(str(content))[:300000], encoding='utf-8')
        saved_files.append(safe_name)

    meta = {'id': hid, 'title': safe_title, 'app_id': app_id, 'files': saved_files, 'created': core.now()}
    (folder / 'meta.json').write_text(json.dumps(meta, indent=2), encoding='utf-8')

    launched = False
    if open_now and spec.get('installed'):
        _launch_exe(spec, str(folder))
        launched = True

    return {
        'ok': True,
        'id': hid,
        'folder': str(folder),
        'files': saved_files,
        'launched': launched,
        'app': spec['name'],
        'clipboard_prompt': f'Read TASK.md in {folder} and help me complete/debug this.',
    }


def list_handoffs(limit: int = 12) -> list[dict[str, Any]]:
    if not HANDOFF_DIR.is_dir():
        return []
    out = []
    for d in sorted(HANDOFF_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        mf = d / 'meta.json'
        if d.is_dir() and mf.is_file():
            try:
                m = json.loads(mf.read_text(encoding='utf-8'))
                m['folder'] = str(d)
                out.append(m)
            except Exception:
                continue
        if len(out) >= limit:
            break
    return out
