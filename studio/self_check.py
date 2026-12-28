"""One-click System Self-Check for Atelier AI.

Verifies GPU/VRAM, free disk space, Ollama, ComfyUI, audio.cpp Vulkan GPU,
FFmpeg, Blender, and dev app bridges with honest status and actionable fixes.
"""
from __future__ import annotations

import shutil
import subprocess
import os
from pathlib import Path
from typing import Any

from . import app_bridge, comfyui, core, engine_manager as em, local_models, ollama


def _check_disk(path: Path, label: str) -> dict[str, Any]:
    try:
        usage = shutil.disk_usage(path)
        free_gb = round(usage.free / (1024 ** 3), 1)
        total_gb = round(usage.total / (1024 ** 3), 1)
        ok = free_gb >= 15
        return {
            'name': f'Disk ({label})',
            'status': 'ok' if ok else 'warn',
            'detail': f'{free_gb} GB free / {total_gb} GB total',
            'fix': '' if ok else 'Free up space (models & video renders need 15+ GB headroom).',
        }
    except Exception as e:
        return {'name': f'Disk ({label})', 'status': 'warn', 'detail': str(e)[:80], 'fix': ''}


def run_self_check() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    # 1. GPU / VRAM
    gpus = core.query_gpu()
    if gpus:
        g = gpus[0]
        total = round(float(g.get('total_mb', 0)) / 1024, 1)
        free = round(float(g.get('free_mb', 0)) / 1024, 1)
        checks.append({
            'name': 'GPU / VRAM',
            'status': 'ok' if free >= 2 else 'warn',
            'detail': f'{g.get("name", "GPU")} · {free} GB free / {total} GB total',
            'fix': '' if free >= 2 else 'Click Free VRAM to unload idle models before generating.',
        })
    else:
        checks.append({'name': 'GPU / VRAM', 'status': 'fail', 'detail': 'nvidia-smi did not detect a GPU.', 'fix': 'Check NVIDIA drivers.'})

    # 2. Disk Space
    checks.append(_check_disk(core.ROOT, str(core.ROOT.drive or 'Workspace')))
    mdir = local_models.default_model_dir()
    if mdir and mdir.exists() and str(mdir.drive).lower() != str(core.ROOT.drive).lower():
        checks.append(_check_disk(mdir, str(mdir.drive or 'Models')))

    # 3. Ollama
    ol = ollama.list_models(timeout=1.5)
    ol_models = [m.get('name', '') for m in (ol.get('models') or [])]
    if ol.get('online'):
        coder_ok = any(k in ' '.join(ol_models).lower() for k in ('coder', 'devstral', 'qwen3:14b', 'qwen3:32b'))
        checks.append({
            'name': 'Ollama LLM',
            'status': 'ok' if ol_models else 'warn',
            'detail': f'Online · {len(ol_models)} model(s)' + (' · Coding ready' if coder_ok else ''),
            'fix': '' if coder_ok else 'Optional: ollama pull qwen2.5-coder:14b for sharper Web Builder sites.',
        })
    else:
        checks.append({'name': 'Ollama LLM', 'status': 'warn', 'detail': 'Offline', 'fix': 'Click Start on the Ollama pill in the top bar.'})

    # 4. ComfyUI
    cf = comfyui.status(timeout=1.5)
    cdir = local_models.default_comfyui_dir()
    cn_count = 0
    if cdir and (cdir / 'ComfyUI' / 'custom_nodes').is_dir():
        cn_count = sum(1 for d in (cdir / 'ComfyUI' / 'custom_nodes').iterdir() if d.is_dir() and not d.name.startswith('__'))
    checks.append({
        'name': 'ComfyUI',
        'status': 'ok' if cf.get('online') else 'warn',
        'detail': f'{"Online" if cf.get("online") else "Offline"} · {cn_count} custom nodes installed',
        'fix': '' if cf.get('online') else 'Click Start on the ComfyUI pill in the top bar.',
    })

    # 5. audio.cpp Vulkan GPU
    try:
        exe = em.ace_executable()
        vk_cli = exe.parent / 'audiocpp-vulkan' / 'audiocpp_cli.exe'
        if vk_cli.is_file():
            flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
            out = subprocess.check_output([str(vk_cli), '--version'], timeout=4, stderr=subprocess.STDOUT, creationflags=flags).decode('utf-8', 'replace')
            ver = next((l.strip() for l in out.splitlines() if l.lower().startswith('audio.cpp')), 'audio.cpp')
            has_vk = 'vulkan' in out.lower()
            checks.append({
                'name': 'Audio Engine (GPU)',
                'status': 'ok' if has_vk else 'warn',
                'detail': f'{ver} ({"Vulkan GPU" if has_vk else "CPU"})',
                'fix': '' if has_vk else 'Install audio.cpp Vulkan build for fast SFX & music.',
            })
        else:
            checks.append({'name': 'Audio Engine (GPU)', 'status': 'warn', 'detail': 'Standalone audiocpp-vulkan not found (CPU fallback).', 'fix': 'Check Tools → Updates for GPU audio.cpp build.'})
    except Exception as e:
        checks.append({'name': 'Audio Engine (GPU)', 'status': 'warn', 'detail': str(e)[:70], 'fix': 'Verify ACE Music path in Settings.'})

    # 6. FFmpeg
    ff = shutil.which('ffmpeg')
    checks.append({
        'name': 'FFmpeg',
        'status': 'ok' if ff else 'warn',
        'detail': f'Installed ({Path(ff).name})' if ff else 'Not found on PATH',
        'fix': '' if ff else 'Install FFmpeg (winget install Gyan.FFmpeg) for video assembly & RIFE.',
    })

    # 7. PC App Bridge summary
    apps = app_bridge.discover_apps()
    ready_names = [a['name'] for a in apps if a.get('installed') and a['id'] in {'antigravity', 'vscode', 'blender', 'android_studio', 'unreal'}]
    checks.append({
        'name': 'PC App Bridge',
        'status': 'ok' if ready_names else 'warn',
        'detail': f'{len(ready_names)} app(s) ready: {", ".join(ready_names)}' if ready_names else 'No dev/3D apps detected',
        'fix': '' if ready_names else 'Add custom app paths in Workspace → PC Apps.',
    })

    ok_n = sum(1 for c in checks if c['status'] == 'ok')
    warn_n = sum(1 for c in checks if c['status'] == 'warn')
    fail_n = sum(1 for c in checks if c['status'] == 'fail')
    return {'checked_at': core.now(), 'summary': {'ok': ok_n, 'warn': warn_n, 'fail': fail_n}, 'checks': checks}
