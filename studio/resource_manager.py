"""Centralized GPU / CPU / RAM / VRAM / storage resource manager.

Guarantees:
  - Active model lease ref-counting: NEVER unloads a model actively serving another job.
  - Sequential eviction of idle models when combined VRAM would exceed budget.
  - CUDA out-of-memory error detection and fallback classification.
  - Honest disk storage estimation for productions & queued workflows.
"""
from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path
from typing import Any

from . import comfyui, core, ollama, compatibility

_LOCK = threading.Lock()
_ACTIVE_LEASES: dict[str, dict[str, Any]] = {}  # key -> {'count': int, 'engine': str, 'since': float}
_OOM_MARKERS = (
    'cuda out of memory',
    'out of memory',
    'torch.cuda.outofmemoryerror',
    'cublas_status_alloc_failed',
    'cudnn_status_alloc_failed',
    'failed to allocate',
    'insufficient vram',
    'vram exhausted',
)


def is_oom_error(message: str | BaseException | None) -> bool:
    txt = str(message or '').lower()
    return any(m in txt for m in _OOM_MARKERS)


def acquire_lease(model_key: str, engine: str) -> None:
    with _LOCK:
        entry = _ACTIVE_LEASES.get(model_key)
        if entry:
            entry['count'] += 1
        else:
            _ACTIVE_LEASES[model_key] = {'count': 1, 'engine': engine, 'since': time.time()}


def release_lease(model_key: str) -> None:
    with _LOCK:
        entry = _ACTIVE_LEASES.get(model_key)
        if not entry:
            return
        entry['count'] -= 1
        if entry['count'] <= 0:
            _ACTIVE_LEASES.pop(model_key, None)


def active_leases() -> dict[str, dict[str, Any]]:
    with _LOCK:
        return {k: dict(v) for k, v in _ACTIVE_LEASES.items()}


def is_model_busy(model_key: str) -> bool:
    with _LOCK:
        entry = _ACTIVE_LEASES.get(model_key)
        return bool(entry and entry['count'] > 0)


def snapshot() -> dict[str, Any]:
    """Full live telemetry for GPU, VRAM, CPU, RAM, disk, and active model leases."""
    import psutil

    mem = psutil.virtual_memory()
    cpu_pct = psutil.cpu_percent(interval=0.05)
    gpus = core.query_gpu() or []
    try:
        disk = shutil.disk_usage(str(core.DATA if core.DATA.exists() else Path.cwd()))
        disk_info = {
            'total_gb': round(disk.total / 1024**3, 1),
            'used_gb': round(disk.used / 1024**3, 1),
            'free_gb': round(disk.free / 1024**3, 1),
        }
    except OSError:
        disk_info = {'total_gb': 0.0, 'used_gb': 0.0, 'free_gb': 0.0}

    ol = ollama.list_models(timeout=1.0)
    cf = comfyui.status(timeout=1.2)
    cfg = core.settings()
    return {
        'gpu': gpus,
        'cpu_pct': round(cpu_pct, 1),
        'ram_total_gb': round(mem.total / 1024**3, 2),
        'ram_used_gb': round(mem.used / 1024**3, 2),
        'ram_free_gb': round(mem.available / 1024**3, 2),
        'ram_pct': round(mem.percent, 1),
        'ram_pressure': mem.available < (8.0 * 1024**3),
        'disk': disk_info,
        'vram_budget_gb': float(cfg.get('vram_budget_gb') or compatibility.hardware(gpus)['budget'] or 0),
        'ollama_online': bool(ol.get('online')),
        'ollama_running': ol.get('running', []),
        'comfyui': cf,
        'active_leases': active_leases(),
        'queue_paused': core.runner.is_paused() if hasattr(core.runner, 'is_paused') else False,
    }


def check_fit(vram_gb: float = 0.0, ram_gb: float = 0.0, *, min_free_ram_gb: float = 3.0) -> dict[str, Any]:
    """Check whether a job fits within BOTH available VRAM and system RAM headroom."""
    import psutil

    mem = psutil.virtual_memory()
    free_ram_gb = round(mem.available / 1024**3, 2)
    gpus = core.query_gpu() or []
    free_vram_gb = round(int(gpus[0].get('free_mb', 0)) / 1024, 2) if gpus else 0.0
    vram_ok = (vram_gb <= 0) or (free_vram_gb >= max(0.0, vram_gb - 1.5))
    ram_ok = (free_ram_gb - max(0.0, ram_gb)) >= min_free_ram_gb
    warnings: list[str] = []
    if not vram_ok:
        warnings.append(f'Tight VRAM: needs ~{vram_gb:.1f} GB, {free_vram_gb:.1f} GB free.')
    if not ram_ok:
        warnings.append(f'Tight system RAM: {free_ram_gb:.1f} GB free (needs ~{ram_gb:.1f} GB + {min_free_ram_gb:.1f} GB buffer). Avoid heavy CPU offloading.')
    return {
        'fits': vram_ok and ram_ok,
        'vram_ok': vram_ok,
        'ram_ok': ram_ok,
        'free_vram_gb': free_vram_gb,
        'free_ram_gb': free_ram_gb,
        'warnings': warnings,
    }


def estimate_production_storage_mb(shot_count: int, profile: str = 'production', include_audio: bool = True) -> dict[str, Any]:
    """Estimate disk footprint (MB) for a multi-shot production before rendering."""
    per_shot_img = {'draft': 1.2, 'production': 2.5, 'max': 6.0}.get(profile, 2.5)
    per_shot_vid = {'draft': 4.0, 'production': 10.0, 'max': 24.0}.get(profile, 10.0)
    audio_mb = 18.0 if include_audio else 0.0
    final_mb = per_shot_vid * shot_count * 1.15
    total = round(shot_count * (per_shot_img + per_shot_vid) + audio_mb + final_mb, 1)
    free_gb = 0.0
    try:
        free_gb = round(shutil.disk_usage(str(core.DATA if core.DATA.exists() else Path.cwd())).free / 1024**3, 1)
    except OSError:
        pass
    return {
        'estimated_mb': total,
        'estimated_gb': round(total / 1024, 3),
        'free_gb': free_gb,
        'enough_space': (free_gb * 1024) > (total + 512),
    }


def prepare_for_engine(engine: str, log_fn, *, min_free_mb: int = 5632) -> dict[str, Any]:
    """Safely free idle competing models without touching any model holding an active lease."""
    cfg = core.settings()
    reclaimed_actions: list[str] = []

    if cfg.get('auto_unload_ollama', True):
        if is_model_busy('ollama'):
            log_fn('Resource manager: Ollama holds an active lease — skipping unload.')
        else:
            try:
                running = ollama.list_running(timeout=2)
                if running:
                    names = [m['name'] for m in running]
                    log_fn(f'Resource manager: unloading idle Ollama model(s): {", ".join(names)}')
                    res = ollama.unload()
                    reclaimed_actions.append('unloaded_ollama')
                    if res.get('errors'):
                        log_fn(f'Resource manager Ollama warning: {res["errors"]}')
            except Exception as e:
                log_fn(f'Resource manager Ollama check skipped: {e}')

    def _free_comfy_if_idle(reason: str) -> None:
        if is_model_busy('comfyui'):
            log_fn('Resource manager: ComfyUI holds an active lease — skipping unload.')
            return
        try:
            st = comfyui.status(timeout=2)
            if st.get('online') and st.get('queue_running', 0) == 0:
                log_fn(f'Resource manager: {reason} — freeing idle ComfyUI cache…')
                comfyui.free_memory(timeout=6)
                reclaimed_actions.append('freed_comfyui')
                # Large 16-32B video models (e.g. MiniMax H3) take ~2s to fully release VRAM after /free
                time.sleep(2.5)
        except Exception as e:
            log_fn(f'Resource manager ComfyUI free skipped: {e}')

    if engine != 'comfyui' and cfg.get('auto_free_comfyui', False):
        _free_comfy_if_idle(f'switching to {engine}')

    gpus = core.query_gpu() or []
    gpu = gpus[0] if gpus else None
    before_free_mb = int(gpu.get('free_mb', max(0, int(gpu['total_mb']) - int(gpu['used_mb'])))) if gpu else None

    if gpu and before_free_mb is not None and before_free_mb < min_free_mb:
        _free_comfy_if_idle(f'only {before_free_mb} MiB free (< {min_free_mb} MiB target)')
        gpus = core.query_gpu() or []
        gpu = gpus[0] if gpus else gpu

    after_free_mb = int(gpu.get('free_mb', max(0, int(gpu['total_mb']) - int(gpu['used_mb'])))) if gpu else None
    if gpu:
        total_mb = int(gpu['total_mb'])
        used_mb = int(gpu['used_mb'])
        budget_gb = float(cfg.get('vram_budget_gb') or compatibility.hardware(gpus)['budget'] or 0)
        delta = (after_free_mb - before_free_mb) if (before_free_mb is not None and after_free_mb is not None) else 0
        delta_txt = f' (reclaimed +{delta} MiB)' if delta > 64 else ''
        log_fn(f'GPU preflight: {gpu["name"]} | used={used_mb} MiB free={after_free_mb} MiB / {total_mb} MiB{delta_txt} (budget {budget_gb:.1f} GB)')
        if after_free_mb is not None and after_free_mb < 4096:
            log_fn('WARNING: Less than 4 GiB VRAM free before starting heavy job. Close external GPU apps if OOM occurs.')
    return {'before_free_mb': before_free_mb, 'after_free_mb': after_free_mb, 'actions': reclaimed_actions}


def recover_from_oom(engine: str, log_fn) -> dict[str, Any]:
    """Attempt deterministic OOM recovery: unload idle caches and return readiness."""
    log_fn(f'OOM recovery triggered for engine "{engine}" — flushing idle GPU caches…')
    actions: list[str] = []
    if not is_model_busy('ollama'):
        try:
            ollama.unload()
            actions.append('unloaded_ollama')
        except Exception:
            pass
    if not is_model_busy('comfyui'):
        try:
            if comfyui.status(timeout=2).get('online'):
                comfyui.free_memory(unload_models=True, free_mem=True, timeout=8)
                actions.append('freed_comfyui')
        except Exception:
            pass
    time.sleep(1.5)
    gpus = core.query_gpu() or []
    free_mb = int(gpus[0].get('free_mb', 0)) if gpus else 0
    log_fn(f'OOM recovery complete: free VRAM={free_mb} MiB actions={actions}')
    return {'free_mb': free_mb, 'actions': actions}
