"""Lightweight ComfyUI / Ollama health watchdog & CUDA OOM fallback planner."""
from __future__ import annotations

import re
from typing import Any

from . import comfyui, ollama

_OOM_RE = re.compile(r'(cuda out of memory|out of memory|oom|allocation on device|cublas_status_alloc_failed)', re.I)


def is_oom_error(text: str) -> bool:
    return bool(_OOM_RE.search(str(text or '')))


def suggest_oom_fallback(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a safer downgraded copy of image/video params after a CUDA OOM."""
    out = dict(payload or {})
    params = dict(out.get('params') or {})
    w = int(params.get('width') or 1024)
    h = int(params.get('height') or 1024)
    steps = int(params.get('steps') or 24)
    if max(w, h) > 768:
        scale = 768 / max(w, h)
        params['width'] = max(512, (int(w * scale) // 64) * 64)
        params['height'] = max(512, (int(h * scale) // 64) * 64)
    elif max(w, h) > 512:
        params['width'] = 512
        params['height'] = 512
    params['steps'] = max(12, steps - 6)
    params['oom_fallback'] = True
    out['params'] = params
    return out


def check_and_recover(restart_comfy: bool = False, restart_ollama: bool = False) -> dict[str, Any]:
    cf = comfyui.status(timeout=1.5)
    ol = ollama.list_models(timeout=1.5)
    actions: list[str] = []
    if not cf.get('online') and restart_comfy:
        comfyui.start_server()
        actions.append('Restarted ComfyUI')
    if not ol.get('online') and restart_ollama:
        ollama.start_server()
        actions.append('Restarted Ollama')
    return {
        'comfyui_online': bool(cf.get('online')),
        'ollama_online': bool(ol.get('online')),
        'actions': actions,
    }
