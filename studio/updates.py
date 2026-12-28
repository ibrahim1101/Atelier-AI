"""Non-destructive Updates Center for Atelier AI.

Checks for updates across:
  - ACE Music / audio.cpp (detects newer GitHub release AND flags CPU-only binary on NVIDIA GPUs)
  - ComfyUI custom nodes (git HEAD vs remote HEAD, read-only)
  - Installed local models & tracked Civitai updates (never auto-downloads big weights!)
  - Configurable occasional/daily check interval ('off' | 'daily' | 'weekly')
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import core, engine_manager as em, local_models

STATE_KEY = 'updates_state'
INTERVAL_KEY = 'update_check_interval'  # 'off' | 'daily' | 'weekly'
_INTERVAL_SECONDS = {
    'daily': 86400,
    'weekly': 7 * 86400,
    'off': 0,
}


def _http_json(url: str, timeout: float = 6.0) -> Any:
    req = urllib.request.Request(url, headers={'User-Agent': 'AtelierAI-Updater/1.0'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _git_check(repo_dir: Path) -> dict[str, Any]:
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
    try:
        local = subprocess.check_output(
            ['git', '-C', str(repo_dir), 'rev-parse', '--short', 'HEAD'],
            timeout=5, stderr=subprocess.DEVNULL, creationflags=flags,
        ).decode('utf-8', 'replace').strip()
        remote_raw = subprocess.check_output(
            ['git', '-C', str(repo_dir), 'ls-remote', 'origin', 'HEAD'],
            timeout=8, stderr=subprocess.DEVNULL, creationflags=flags,
        ).decode('utf-8', 'replace').strip()
        remote = remote_raw.split()[0][:len(local)] if remote_raw else ''
        has_update = bool(local and remote and not remote_raw.startswith(local))
        return {
            'id': f'node:{repo_dir.name}',
            'name': repo_dir.name,
            'kind': 'ComfyUI Node',
            'installed': local or 'unknown',
            'latest': remote or 'unknown',
            'update_available': has_update,
            'can_auto_update': has_update,
            'manual_cmd': f'git -C "{repo_dir}" pull --ff-only',
            'note': 'Click Update to pull latest commit (restart ComfyUI afterward).' if has_update else 'Up to date',
        }
    except Exception as e:
        return {
            'id': f'node:{repo_dir.name}',
            'name': repo_dir.name,
            'kind': 'ComfyUI Node',
            'installed': 'local',
            'latest': '—',
            'update_available': False,
            'note': f'Skipped ({str(e)[:60]})',
        }


def _check_ace_music() -> dict[str, Any]:
    installed_ver = 'not installed'
    backend = 'unknown'
    standalone_vk = False
    try:
        exe = em.ace_executable()
        vk_cli = exe.parent / 'audiocpp-vulkan' / 'audiocpp_cli.exe'
        if vk_cli.is_file():
            flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
            try:
                ver_out = subprocess.check_output(
                    [str(vk_cli), '--version'],
                    timeout=5, stderr=subprocess.STDOUT, creationflags=flags,
                ).decode('utf-8', 'replace')
                for line in ver_out.splitlines():
                    if line.lower().startswith('audio.cpp '):
                        installed_ver = line.split(' ', 1)[1].strip()
                    if line.lower().startswith('backends:') and 'vulkan' in line.lower():
                        backend = 'vulkan'
                        standalone_vk = True
            except Exception:
                pass
        if not standalone_vk:
            # Check real runtime audiocpp build.json first, then bundled copy next to acemusic.exe
            real_audiocpp = Path.home() / '.local' / 'share' / 'acemusic' / 'audiocpp'
            build_candidates: list[Path] = []
            if real_audiocpp.is_dir():
                for sub in sorted(real_audiocpp.iterdir(), reverse=True):
                    if (sub / 'build.json').is_file():
                        build_candidates.append(sub / 'build.json')
                        break
            build_candidates.append(exe.parent / 'audiocpp' / 'build.json')
            for bj in build_candidates:
                if bj.is_file():
                    backend = str(json.loads(bj.read_text(encoding='utf-8')).get('backend') or 'unknown')
                    break
            dl_json = exe.parent / 'audiocpp' / 'download.json'
            if dl_json.is_file():
                url = str(json.loads(dl_json.read_text(encoding='utf-8')).get('url') or '')
                if '/download/' in url:
                    installed_ver = url.split('/download/')[1].split('/')[0]
    except Exception:
        pass

    latest_tag = ''
    note = ''
    update_available = False
    try:
        repo = '0xShug0/audio.cpp' if standalone_vk else 'ACE-Music/ACE-Music-V1-Flash'
        rel = _http_json(f'https://api.github.com/repos/{repo}/releases/latest', timeout=6.0)
        latest_tag = str(rel.get('tag_name') or '')
        norm_inst = installed_ver.lstrip('v')
        norm_lat = latest_tag.lstrip('v')
        if latest_tag and norm_inst and installed_ver != 'not installed' and norm_lat != norm_inst:
            update_available = True
            note = f'New release {latest_tag} available.'
        elif standalone_vk:
            note = 'GPU Vulkan backend active (RTX 5080) — up to date.'
    except Exception as e:
        note = f'Could not check GitHub ({str(e)[:50]})'

    if backend == 'cpu':
        update_available = True
        note = (note + ' ' if note else '') + (
            'CPU-only audiocpp_server.exe detected (used by HeartMuLa, YuE2, MOSS SFX, ControlFoley). '
            'Grab audio-v0.9.9-bin-windows-x64-vulkan.zip (92 MB, no cudart needed) or cuda13.3 from '
            'github.com/0xShug0/audio.cpp/releases for RTX 5080 GPU acceleration.'
        )

    return {
        'id': 'engine:ace_music',
        'name': 'audio.cpp (GPU Vulkan)' if standalone_vk else 'ACE Music / audio.cpp',
        'kind': 'Audio Engine',
        'installed': f'v{installed_ver.lstrip("v")} ({backend})' if installed_ver != 'not installed' else f'{installed_ver} ({backend})',
        'latest': latest_tag or '—',
        'update_available': update_available,
        'url': 'https://github.com/0xShug0/audio.cpp/releases/latest' if (standalone_vk or backend == 'cpu') else 'https://github.com/ACE-Music/ACE-Music-V1-Flash/releases/latest',
        'note': note or 'Up to date',
    }


def _check_comfy_nodes() -> list[dict[str, Any]]:
    comfy_dir = local_models.default_comfyui_dir()
    if not comfy_dir:
        return []
    cn_dir = comfy_dir / 'ComfyUI' / 'custom_nodes'
    if not cn_dir.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for child in sorted(cn_dir.iterdir()):
        if child.is_dir() and (child / '.git').is_dir():
            out.append(_git_check(child))
    return out


def _model_summary() -> list[dict[str, Any]]:
    scan = local_models.scan()
    items: list[dict[str, Any]] = []
    for cat in ('checkpoints', 'diffusion_models', 'loras', 'vae', 'audio.cpp'):
        for m in scan.get('models', {}).get(cat, []):
            sz = m.get('size_gb')
            if sz is None and m.get('bytes'):
                sz = round(float(m['bytes']) / (1024 ** 3), 2)
            sz_label = f'{sz} GB' if sz not in (None, '') else '—'
            items.append({
                'id': f'model:{cat}:{m.get("name")}',
                'name': str(m.get('stem') or m.get('name')),
                'kind': f'Model ({cat})',
                'installed': sz_label,
                'latest': 'Manual (Civitai / HF)',
                'update_available': False,
                'note': str(m.get('vram_tier', {}).get('label') or 'Installed locally'),
            })
    return items[:40]


def apply_update(item_id: str) -> dict[str, Any]:
    """Safely auto-update one or all ComfyUI custom nodes using git pull --ff-only.
    Never modifies model weights or runs shell commands."""
    comfy_dir = local_models.default_comfyui_dir()
    if not comfy_dir:
        raise ValueError('ComfyUI directory not configured.')
    cn_root = (comfy_dir / 'ComfyUI' / 'custom_nodes').resolve()
    if not cn_root.is_dir():
        raise ValueError('ComfyUI custom_nodes folder not found.')
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0

    def _pull_one(repo_dir: Path) -> dict[str, Any]:
        resolved = repo_dir.resolve()
        if not resolved.is_relative_to(cn_root) or not (resolved / '.git').is_dir():
            return {'id': f'node:{repo_dir.name}', 'ok': False, 'message': 'Invalid custom node repository.'}
        try:
            proc = subprocess.run(
                ['git', '-C', str(resolved), 'pull', '--ff-only'],
                capture_output=True, text=True, timeout=60, creationflags=flags,
            )
            out = (proc.stdout or proc.stderr or '').strip()[:240]
            return {'id': f'node:{repo_dir.name}', 'ok': proc.returncode == 0, 'message': out or ('Updated' if proc.returncode == 0 else 'Failed')}
        except Exception as e:
            return {'id': f'node:{repo_dir.name}', 'ok': False, 'message': str(e)[:180]}

    if item_id == 'all_nodes':
        st = get_state()
        targets = [
            x['id'].split(':', 1)[1]
            for x in st.get('items', [])
            if isinstance(x, dict) and str(x.get('id', '')).startswith('node:') and x.get('update_available')
        ]
        results = [_pull_one(cn_root / name) for name in targets if '/' not in name and '\\' not in name and '..' not in name]
        refreshed = run_check(include_models=True)
        return {'ok': all(r['ok'] for r in results) if results else True, 'results': results, 'state': refreshed}

    if item_id.startswith('node:'):
        name = item_id.split(':', 1)[1].strip()
        if not name or '/' in name or '\\' in name or '..' in name:
            raise ValueError('Invalid node name.')
        res = _pull_one(cn_root / name)
        refreshed = run_check(include_models=True)
        return {**res, 'state': refreshed}

    raise ValueError('Only ComfyUI custom nodes support one-click auto-update. Use the release link for engines/models.')


def get_interval() -> str:
    with core.connect() as c:
        row = c.execute('SELECT value FROM schema_meta WHERE key=?', (INTERVAL_KEY,)).fetchone()
    val = (row['value'] if row else 'daily').strip().lower()
    return val if val in _INTERVAL_SECONDS else 'daily'


def set_interval(interval: str) -> str:
    clean = str(interval or 'daily').strip().lower()
    if clean not in _INTERVAL_SECONDS:
        raise ValueError("Interval must be 'off', 'daily', or 'weekly'.")
    with core.connect() as c:
        c.execute(
            'INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES (?,?,?)',
            (INTERVAL_KEY, clean, core.now()),
        )
    return clean


def get_state() -> dict[str, Any]:
    with core.connect() as c:
        row = c.execute('SELECT value FROM schema_meta WHERE key=?', (STATE_KEY,)).fetchone()
    state = json.loads(row['value']) if row and row['value'] else {}
    state.setdefault('checked_at', 0)
    state.setdefault('items', [])
    state.setdefault('updates_count', 0)
    state['interval'] = get_interval()
    return state


def run_check(include_models: bool = True) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    items.append(_check_ace_music())
    items.extend(_check_comfy_nodes())
    if include_models:
        items.extend(_model_summary())
    updates_count = sum(1 for x in items if x.get('update_available'))
    payload = {
        'checked_at': int(time.time()),
        'checked_iso': core.now(),
        'updates_count': updates_count,
        'items': items,
    }
    with core.connect() as c:
        c.execute(
            'INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES (?,?,?)',
            (STATE_KEY, json.dumps(payload), core.now()),
        )
    payload['interval'] = get_interval()
    return payload


def maybe_check_due() -> dict[str, Any] | None:
    """Called quietly when the UI opens; only runs a real check if daily/weekly interval elapsed."""
    interval = get_interval()
    secs = _INTERVAL_SECONDS.get(interval, 0)
    if secs <= 0:
        return None
    st = get_state()
    if time.time() - float(st.get('checked_at') or 0) < secs:
        return None
    return run_check(include_models=True)
