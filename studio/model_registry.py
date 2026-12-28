"""Generic Future-Ready Model Registration & Discovery System (Phase B).

Supports:
  - Configurable multi-directory model search paths
  - Safe architecture & runtime compatibility classification (unknown -> 'unsupported')
  - Version tracking, health status, duplicate byte-size/hash detection
  - Custom model registration persisted in SQLite (no core rewrite for new models!)
"""
from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

from . import core, local_models

KNOWN_ARCHITECTURES = {
    'sdxl': {'runtime': 'comfyui', 'capabilities': ['image_generation', 'character_consistency']},
    'krea2': {'runtime': 'comfyui', 'capabilities': ['image_generation']},
    'z_image': {'runtime': 'comfyui', 'capabilities': ['image_generation']},
    'flux': {'runtime': 'comfyui', 'capabilities': ['image_generation']},
    'qwen_image_edit': {'runtime': 'comfyui', 'capabilities': ['image_editing']},
    'qwen_image': {'runtime': 'comfyui', 'capabilities': ['image_generation']},
    'minimax_h3_fl2va': {'runtime': 'comfyui', 'capabilities': ['video_generation']},
    'minimax_h3_ref2va': {'runtime': 'comfyui', 'capabilities': ['video_generation']},
    'wan_i2v': {'runtime': 'comfyui', 'capabilities': ['video_generation']},
    'wan_ti2v': {'runtime': 'comfyui', 'capabilities': ['video_generation']},
    'wan_camera': {'runtime': 'comfyui', 'capabilities': ['video_generation', 'camera_control']},
    'ltx': {'runtime': 'comfyui', 'capabilities': ['video_generation']},
    'audio_cpp': {'runtime': 'ace', 'capabilities': ['music_generation', 'sound_effects', 'text_to_speech']},
    'trellis2': {'runtime': 'comfyui', 'capabilities': ['image_to_3d']},
    'kimodo': {'runtime': 'kimodo', 'capabilities': ['animation']},
    'whisper': {'runtime': 'whisper', 'capabilities': ['transcription']},
    'ollama_llm': {'runtime': 'ollama', 'capabilities': ['text_reasoning']},
}


def ensure_tables() -> None:
    with core.connect() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS registered_models(
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            path TEXT NOT NULL,
            architecture TEXT NOT NULL DEFAULT 'unsupported',
            runtime TEXT NOT NULL DEFAULT 'unknown',
            version TEXT NOT NULL DEFAULT '1.0',
            format TEXT NOT NULL DEFAULT '',
            size_bytes INTEGER NOT NULL DEFAULT 0,
            sha256_sig TEXT NOT NULL DEFAULT '',
            capabilities TEXT NOT NULL DEFAULT '[]',
            workflow_id TEXT NOT NULL DEFAULT '',
            vram_est_gb REAL NOT NULL DEFAULT 0.0,
            health_status TEXT NOT NULL DEFAULT 'untested',
            license TEXT NOT NULL DEFAULT 'unreviewed',
            metadata TEXT NOT NULL DEFAULT '{}',
            updated TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS model_search_paths(
            path TEXT PRIMARY KEY,
            label TEXT NOT NULL DEFAULT '',
            added TEXT NOT NULL
        );
        ''')


def add_search_path(path: str, label: str = '') -> dict[str, Any]:
    ensure_tables()
    p = str(Path(path).expanduser().resolve())
    with core.connect() as c:
        c.execute('INSERT OR REPLACE INTO model_search_paths(path, label, added) VALUES (?,?,?)', (p, label[:80], core.now()))
    return {'path': p, 'label': label[:80]}


def list_search_paths() -> list[dict[str, Any]]:
    ensure_tables()
    base = [{'path': str(local_models.default_model_dir()), 'label': 'Primary AI-Studio Models', 'builtin': True}]
    with core.connect() as c:
        for r in c.execute('SELECT path, label, added FROM model_search_paths ORDER BY added ASC').fetchall():
            base.append({'path': r['path'], 'label': r['label'], 'added': r['added'], 'builtin': False})
    return base


def _partial_sha256(path: Path) -> str:
    """Fast deterministic signature (first 2 MB + last 2 MB + size) without hashing 25 GB."""
    try:
        sz = path.stat().st_size
        h = hashlib.sha256()
        h.update(str(sz).encode('ascii'))
        with path.open('rb') as f:
            h.update(f.read(2 * 1024 * 1024))
            if sz > 4 * 1024 * 1024:
                f.seek(max(0, sz - 2 * 1024 * 1024))
                h.update(f.read(2 * 1024 * 1024))
        return h.hexdigest()[:32]
    except OSError:
        return ''


def detect_architecture(filename: str, category: str = '') -> tuple[str, str, list[str]]:
    low = filename.lower()
    if category == 'audio.cpp' or low.endswith('.gguf'):
        return 'audio_cpp', 'ace', ['music_generation', 'sound_effects', 'text_to_speech']
    if 'flux-2-klein' in low or 'flux' in low:
        return 'flux', 'comfyui', ['image_generation']
    if 'qwen' in low and 'edit' in low:
        return 'qwen_image_edit', 'comfyui', ['image_editing']
    if 'qwen' in low and 'image' in low:
        return 'qwen_image', 'comfyui', ['image_generation']
    if 'krea' in low or low == 'turbo.safetensors':
        return 'krea2', 'comfyui', ['image_generation']
    if 'z_image' in low:
        return 'z_image', 'comfyui', ['image_generation']
    if 'wan2.2_fun_camera' in low or ('wan' in low and 'camera' in low):
        return 'wan_camera', 'comfyui', ['video_generation', 'camera_control']
    if 'wan2.2_i2v' in low:
        return 'wan_i2v', 'comfyui', ['video_generation']
    if 'wan2.2_ti2v' in low:
        return 'wan_ti2v', 'comfyui', ['video_generation']
    if 'minimax_h3_fl2va' in low:
        return 'minimax_h3_fl2va', 'comfyui', ['video_generation']
    if 'minimax_h3_ref2va' in low:
        return 'minimax_h3_ref2va', 'comfyui', ['video_generation']
    if 'ltx' in low:
        return 'ltx', 'comfyui', ['video_generation']
    if category == 'checkpoints' and ('xl' in low or 'juggernaut' in low or 'realvis' in low or 'moss' in low):
        return 'sdxl', 'comfyui', ['image_generation', 'character_consistency']
    if 'trellis' in low:
        return 'trellis2', 'comfyui', ['image_to_3d']
    # Honestly flag unrecognized weights as unsupported!
    return 'unsupported', 'unknown', []


def sync_inventory(*, compute_hashes: bool = False) -> dict[str, Any]:
    """Scan local_models and sync into registered_models preserving user health_status/metadata."""
    ensure_tables()
    s = local_models.scan()
    ts = core.now()
    discovered = 0
    unsupported = 0
    by_size: dict[int, list[str]] = {}

    with core.connect() as c:
        for cat, items in s.get('models', {}).items():
            for item in items:
                p = Path(item['path'])
                arch, runtime, caps = detect_architecture(p.name, category=cat)
                if arch == 'unsupported':
                    unsupported += 1
                sz = int(item.get('bytes') or 0)
                if sz > 10_000_000:
                    by_size.setdefault(sz, []).append(f'{cat}/{item["name"]}')
                sig = _partial_sha256(p) if (compute_hashes and sz > 0) else ''
                mid = hashlib.sha256(str(p).lower().encode('utf8')).hexdigest()[:16]
                existing = c.execute('SELECT id, health_status, license, workflow_id FROM registered_models WHERE id=?', (mid,)).fetchone()
                if existing:
                    c.execute(
                        'UPDATE registered_models SET size_bytes=?, architecture=?, runtime=?, capabilities=?, updated=? WHERE id=?',
                        (sz, arch, runtime, json.dumps(caps), ts, mid),
                    )
                else:
                    c.execute(
                        '''INSERT INTO registered_models(
                            id, name, path, architecture, runtime, version, format, size_bytes,
                            sha256_sig, capabilities, workflow_id, vram_est_gb, health_status, license, metadata, updated
                        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (
                            mid, item['name'], str(p), arch, runtime, '1.0', p.suffix.lower().lstrip('.'),
                            sz, sig, json.dumps(caps), '', round(sz / 1e9 * 1.1, 1), 'untested',
                            'unreviewed', json.dumps({'category': cat, 'ready': bool(item.get('ready'))}), ts,
                        ),
                    )
                discovered += 1

    same_size = [v for v in by_size.values() if len(v) > 1]
    return {'synced': discovered, 'unsupported': unsupported, 'same_size_candidates': same_size}


def register_custom_model(
    name: str,
    path: str,
    *,
    architecture: str = 'unsupported',
    runtime: str = 'unknown',
    capabilities: list[str] | None = None,
    workflow_id: str = '',
    license_name: str = 'unreviewed',
    version: str = '1.0',
) -> dict[str, Any]:
    ensure_tables()
    p = Path(path).expanduser().resolve()
    mid = hashlib.sha256(f'{name}:{p}'.lower().encode('utf8')).hexdigest()[:16]
    sz = p.stat().st_size if p.is_file() else 0
    ts = core.now()
    with core.connect() as c:
        c.execute(
            '''INSERT OR REPLACE INTO registered_models(
                id, name, path, architecture, runtime, version, format, size_bytes,
                sha256_sig, capabilities, workflow_id, vram_est_gb, health_status, license, metadata, updated
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (
                mid, name[:160], str(p), architecture, runtime, version, p.suffix.lower().lstrip('.'),
                sz, _partial_sha256(p) if p.is_file() else '', json.dumps(capabilities or []),
                workflow_id, round(sz / 1e9 * 1.1, 1), 'untested', license_name, '{}', ts,
            ),
        )
    return get_model(mid)  # type: ignore[return-value]


def get_model(mid: str) -> dict[str, Any] | None:
    ensure_tables()
    with core.connect() as c:
        r = c.execute('SELECT * FROM registered_models WHERE id=?', (mid,)).fetchone()
    return _row(r) if r else None


def list_models(*, architecture: str | None = None, health_status: str | None = None) -> list[dict[str, Any]]:
    ensure_tables()
    clauses, args = [], []
    if architecture:
        clauses.append('architecture=?')
        args.append(architecture)
    if health_status:
        clauses.append('health_status=?')
        args.append(health_status)
    where = ('WHERE ' + ' AND '.join(clauses)) if clauses else ''
    with core.connect() as c:
        rows = c.execute(f'SELECT * FROM registered_models {where} ORDER BY architecture, name', args).fetchall()
    return [_row(r) for r in rows]


def set_health(mid: str, status: str, notes: str = '') -> dict[str, Any] | None:
    ensure_tables()
    if status not in {'untested', 'verified', 'failed', 'unsupported'}:
        raise ValueError('Invalid health status')
    with core.connect() as c:
        r = c.execute('SELECT metadata FROM registered_models WHERE id=?', (mid,)).fetchone()
        if not r:
            return None
        try:
            meta = json.loads(r['metadata'])
        except Exception:
            meta = {}
        if notes:
            meta['health_notes'] = notes
        c.execute('UPDATE registered_models SET health_status=?, metadata=?, updated=? WHERE id=?', (status, json.dumps(meta), core.now(), mid))
    return get_model(mid)


def _row(r: Any) -> dict[str, Any]:
    d = dict(r)
    for k in ('capabilities', 'metadata'):
        try:
            d[k] = json.loads(d[k])
        except Exception:
            d[k] = [] if k == 'capabilities' else {}
    return d
