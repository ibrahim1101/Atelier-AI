from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

job_origin = ContextVar('job_origin', default=None)
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[1]
PORTABLE = (ROOT / 'portable.flag').is_file()
DATA = Path(os.environ.get('SLUMDAWG_DATA', str(Path.home() / 'SlumdawgStudio'))).expanduser().resolve()
MEDIA = {
    '.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.avif', '.tiff', '.tif', '.ico',
    '.mp4', '.mov', '.mkv', '.webm', '.avi', '.ts',
    '.wav', '.mp3', '.flac', '.ogg', '.m4a', '.aac', '.opus', '.wma', '.aiff',
    '.glb', '.gltf', '.obj', '.fbx', '.bvh', '.npz', '.blend',
    '.exr', '.hdr', '.pdf', '.json', '.safetensors', '.ckpt', '.pth',
    '.srt', '.pt', '.abc', '.mid', '.musicxml',
}
HEAVY = {'kimodo', 'flowhmr', 'gemx', 'ltx', 'comfyui', 'ace', 'train', 'trellis', 'external'}
EXECUTABLE_ENGINES = {'kimodo', 'flowhmr', 'gemx', 'ace', 'whisper', 'kokoro', 'demucs', 'comfyui', 'range_edit', 'music_edit', 'train', 'trellis', 'blender_fbx', 'external', 'model_download', 'engine_setup'}
LOOPBACK_HOSTS = {'127.0.0.1', 'localhost', '::1'}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection that commits/rolls back and ALWAYS closes (fixes WinError 32)."""
    DATA.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DATA / 'studio.sqlite3', timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA busy_timeout=30000')
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def init() -> None:
    for folder in ['assets', 'exports', 'jobs', 'models', 'backups', 'staging']:
        (DATA / folder).mkdir(parents=True, exist_ok=True)
    with connect() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript('''
        CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, stored_path TEXT NOT NULL, sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, source_path TEXT, source TEXT, license TEXT NOT NULL DEFAULT 'unreviewed', commercial_status TEXT NOT NULL DEFAULT 'unknown', tags TEXT NOT NULL DEFAULT '[]', metadata TEXT NOT NULL DEFAULT '{}', created TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS idx_asset_hash ON assets(sha256);
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, engine TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL, output TEXT, error TEXT, logs TEXT NOT NULL DEFAULT '', pid INTEGER, created TEXT NOT NULL, updated TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY, name TEXT NOT NULL, payload TEXT NOT NULL, updated TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY, title TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL, pinned INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, meta TEXT NOT NULL DEFAULT '{}', created TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS idx_msg_chat ON messages(chat_id, created);
        CREATE TABLE IF NOT EXISTS presets(id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL DEFAULT 'general', prompt TEXT NOT NULL, mode TEXT NOT NULL DEFAULT 'auto', checkpoint TEXT NOT NULL DEFAULT '', use_loras INTEGER NOT NULL DEFAULT 1, upscale INTEGER NOT NULL DEFAULT 0, batch INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS schema_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL, updated TEXT NOT NULL);
        ''')
        ts_meta = now()
        c.execute("INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES ('db_schema_version', '2', ?)", (ts_meta,))
        c.execute("INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES ('config_schema_version', '2', ?)", (ts_meta,))
        c.execute("INSERT OR REPLACE INTO schema_meta(key, value, updated) VALUES ('workflow_schema_version', '1', ?)", (ts_meta,))
        cols = {r['name'] for r in c.execute('PRAGMA table_info(chats)').fetchall()}
        if 'pinned' not in cols:
            c.execute('ALTER TABLE chats ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0')
        if c.execute('SELECT COUNT(*) AS n FROM presets').fetchone()['n'] == 0:
            ts = now()
            seed_presets = [
                ('cinematic-rain', 'Cinematic Rain', 'image', 'cinematic night street in heavy rain, moody neon reflections on wet asphalt, volumetric mist, 35mm lens, shallow depth of field', 'image', '', 1, 0, 1),
                ('anime-action', 'Anime Action', 'image', 'dynamic anime action pose, sharp clean linework, dramatic rim lighting, expressive face, crisp shading, motion energy lines', 'image', '', 1, 0, 1),
                ('concept-turnaround', 'Concept Sheet', 'image', 'game asset concept art, neutral studio grey backdrop, clean silhouette, front and three-quarter turnaround feel, PBR materials, sharp detail', 'image', '', 1, 0, 2),
                ('char-portrait', 'Character Portrait', 'character', 'Character portrait, warm golden lantern lighting, shallow depth of field, soft film grain, natural skin texture, sharp eyes', 'character', '', 1, 0, 1),
                ('cinematic-video', 'Cinematic Video + Audio', 'video', 'slow cinematic camera push-in, subtle natural motion, moody atmospheric lighting, crisp ambient stereo audio', 'video', '', 1, 0, 1),
                ('product-studio', 'Product Studio Shot', 'image', 'minimalist luxury studio product photography, softbox key lighting, clean dark obsidian backdrop, crisp specular highlights, macro sharpness', 'image', '', 0, 0, 1),
            ]
            c.executemany(
                'INSERT OR IGNORE INTO presets(id, name, category, prompt, mode, checkpoint, use_loras, upscale, batch, created) VALUES (?,?,?,?,?,?,?,?,?,?)',
                [(*row, ts) for row in seed_presets],
            )
        else:
            # Remove personal/model-specific labels from previously seeded built-in presets
            c.execute("UPDATE presets SET name='Character Portrait' WHERE id='bai-portrait' AND name IN ('Bai Chilian Portrait','Character portrait')")
            c.execute("UPDATE presets SET name='Cinematic Video + Audio' WHERE id='h3-cinematic' AND name='MiniMax H3 Video + Audio'")
            c.execute("UPDATE presets SET name='Concept Sheet' WHERE id='ue5-concept' AND name='UE5 Concept Sheet'")
        c.execute("UPDATE jobs SET status='interrupted',error='Studio restarted during execution',updated=? WHERE status IN ('running','cancel_requested')", (now(),))


def settings() -> dict[str, Any]:
    with connect() as c:
        return {r['key']: json.loads(r['value']) for r in c.execute('SELECT * FROM settings')}


def _validate_local_url(key: str, value: str) -> str:
    cleaned = value.strip().rstrip('/')
    if not cleaned:
        return ''
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in {'http', 'https'} or parsed.hostname not in LOOPBACK_HOSTS:
        raise ValueError(f'{key} must be a local loopback URL (http://127.0.0.1:<port> or http://localhost:<port>)')
    return cleaned


def save_settings(patch: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        'kimodo_dir', 'kimodo_python', 'flowhmr_dir', 'flowhmr_python',
        'gemx_dir', 'gemx_python', 'ltx_dir', 'ltx_python',
        'ollama_url', 'comfyui_url', 'comfyui_dir', 'comfyui_python', 'comfyui_workflow_dir',
        'external_dir', 'external_python', 'character_studio_dir', 'unreal_editor', 'unreal_project', 'onetrainer_dir',
        'default_checkpoint', 'default_chat_model', 'setup_complete', 'model_dir', 'output_dir', 'download_dir', 'vram_budget_gb',
        'adaptive_images', 'auto_unload_ollama', 'auto_free_comfyui',
        'remote_mode', 'remote_pin', 'wol_mac', 'wol_broadcast', 'wol_port',
        'llm_backend', 'openai_base_url', 'civitai_api_key',
        'custom_paths', 'custom_endpoints',
        'engine_root', 'hub_cache_dir', 'ace_exe', 'whisper_model', 'kokoro_model',
    }
    allowed.update({k + '_' + suffix for k in ('whisper', 'kokoro', 'demucs', 'trellis', 'unirig', 'indicf5', 'ace') for suffix in ('dir', 'python')})
    unknown = set(patch) - allowed
    if unknown:
        raise ValueError(f'Unknown settings: {sorted(unknown)}')
    normalized: dict[str, Any] = {}
    for key, value in patch.items():
        if value is None:
            normalized[key] = ''
            continue
        if key in {'custom_paths', 'custom_endpoints'}:
            if not isinstance(value, list):
                raise ValueError(f'{key} must be a list')
            normalized[key] = value[:50]
            continue
        if key in {'adaptive_images', 'auto_unload_ollama', 'auto_free_comfyui', 'remote_mode'}:
            if not isinstance(value, bool):
                raise ValueError(f'{key} must be a boolean')
            normalized[key] = value
            continue
        if key == 'wol_port':
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 1 <= int(value) <= 65535:
                raise ValueError('wol_port must be 1–65535')
            normalized[key] = int(value)
            continue
        if key == 'vram_budget_gb':
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 1 <= value <= 128:
                raise ValueError('vram_budget_gb must be a number between 1 and 128')
            normalized[key] = float(value)
            continue
        if not isinstance(value, (str, int, float)) or isinstance(value, bool):
            raise ValueError(f'{key} must be a string or number')
        if key in {'default_checkpoint','default_chat_model','setup_complete'} and (not isinstance(value,str) or len(value)>512):
            raise ValueError('Invalid setup preference')
        if key == 'download_dir' and value:
            if not isinstance(value, str) or not Path(value.strip()).is_absolute() or not Path(value.strip()).is_dir():
                raise ValueError('Choose an existing download folder on this PC.')
        if key in {'ollama_url', 'comfyui_url'}:
            if not isinstance(value, str):
                raise ValueError(f'{key} must be a URL string')
            normalized[key] = _validate_local_url(key, value)
        else:
            normalized[key] = value.strip() if isinstance(value, str) else value
    with connect() as c:
        for key, value in normalized.items():
            if value == '':
                c.execute('DELETE FROM settings WHERE key=?', (key,))
            else:
                c.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', (key, json.dumps(value)))
    return settings()


def safe_path(path: str, *, chat_upload=False) -> Path:
    p = Path(path).expanduser().resolve(strict=True)
    if not p.is_file():
        raise ValueError('Expected an existing regular file')
    if p.suffix.lower() not in MEDIA and not (chat_upload and p.parent == (DATA / 'staging').resolve()):
        raise ValueError('File type not in supported asset list')
    if p.stat().st_size > 8 * 1024**3:
        raise ValueError('Files above 8 GiB need external storage registration')
    return p


def register(path, name=None, kind='reference', license='unreviewed', source='user-import', tags=None, metadata=None, link_only: bool = False, *, chat_upload=False):
    p = safe_path(path, chat_upload=chat_upload)
    digest = hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b''):
            digest.update(chunk)
    hashvalue = digest.hexdigest()
    with connect() as c:
        existing = c.execute('SELECT * FROM assets WHERE sha256=?', (hashvalue,)).fetchone()
    if existing:
        return dict(existing), True
    aid = str(uuid.uuid4())
    if link_only:
        dest = p
    else:
        dest = DATA / 'assets' / f'{aid}{p.suffix.lower()}'
        shutil.copy2(p, dest)
    record = (
        aid, (name or p.name)[:240], kind, str(dest), hashvalue, p.stat().st_size,
        str(p), source, license, 'unknown', json.dumps(tags or []), json.dumps(metadata or {}), now(),
    )
    with connect() as c:
        c.execute('INSERT INTO assets VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', record)
    return find_asset(aid), False


# ---------- Character DNA profiles ----------
def list_profiles() -> list[dict[str, Any]]:
    with connect() as c:
        rows = c.execute('SELECT * FROM profiles ORDER BY updated DESC').fetchall()
    out = []
    for r in rows:
        item = dict(r)
        try:
            item['payload'] = json.loads(item['payload'])
        except Exception:
            item['payload'] = {}
        out.append(item)
    return out


def get_profile(pid: str) -> dict[str, Any] | None:
    with connect() as c:
        r = c.execute('SELECT * FROM profiles WHERE id=?', (pid,)).fetchone()
    if not r:
        return None
    item = dict(r)
    item['payload'] = json.loads(item['payload'])
    return item


def save_profile(pid: str, name: str, payload: dict[str, Any]) -> dict[str, Any]:
    clean_id = ''.join(ch if ch.isalnum() or ch in '_-' else '_' for ch in pid.strip().lower()).strip('_')
    if not clean_id:
        raise ValueError('Profile id is required')
    if not isinstance(name, str) or not name.strip():
        raise ValueError('Profile name is required')
    if not isinstance(payload, dict):
        raise ValueError('Profile payload must be an object')
    with connect() as c:
        c.execute(
            'INSERT OR REPLACE INTO profiles(id, name, payload, updated) VALUES (?,?,?,?)',
            (clean_id, name.strip()[:120], json.dumps(payload), now()),
        )
    return get_profile(clean_id)


def delete_profile(pid: str) -> bool:
    with connect() as c:
        cur = c.execute('DELETE FROM profiles WHERE id=?', (pid,))
        return cur.rowcount > 0


# ---------- Persistent studio chats ----------
def list_chats(limit: int = 80, q: str = '') -> list[dict[str, Any]]:
    needle = (q or '').strip().lower()
    with connect() as c:
        if needle:
            like = f'%{needle}%'
            rows = c.execute(
                '''SELECT DISTINCT ch.* FROM chats ch
                   LEFT JOIN messages m ON m.chat_id = ch.id
                   WHERE lower(ch.title) LIKE ? OR lower(COALESCE(m.content, '')) LIKE ?
                   ORDER BY ch.pinned DESC, ch.updated DESC LIMIT ?''',
                (like, like, min(limit, 200)),
            ).fetchall()
        else:
            rows = c.execute('SELECT * FROM chats ORDER BY pinned DESC, updated DESC LIMIT ?', (min(limit, 200),)).fetchall()
    return [dict(r) for r in rows]


def create_chat(title: str = 'New Chat') -> dict[str, Any]:
    cid = str(uuid.uuid4())
    ts = now()
    clean = (title or 'New Chat').strip()[:120] or 'New Chat'
    with connect() as c:
        c.execute('INSERT INTO chats(id, title, created, updated, pinned) VALUES (?,?,?,?,0)', (cid, clean, ts, ts))
    return {'id': cid, 'title': clean, 'created': ts, 'updated': ts, 'pinned': 0}


def update_chat(cid: str, title: str | None = None, pinned: bool | None = None) -> dict[str, Any] | None:
    with connect() as c:
        row = c.execute('SELECT * FROM chats WHERE id=?', (cid,)).fetchone()
        if not row:
            return None
        new_title = (title.strip()[:120] or 'New Chat') if isinstance(title, str) else row['title']
        new_pinned = int(bool(pinned)) if pinned is not None else int(row['pinned'] or 0)
        c.execute('UPDATE chats SET title=?, pinned=?, updated=? WHERE id=?', (new_title, new_pinned, now(), cid))
        updated = c.execute('SELECT * FROM chats WHERE id=?', (cid,)).fetchone()
    return dict(updated) if updated else None


# ---------- Prompt & Style Presets ----------
def list_presets() -> list[dict[str, Any]]:
    with connect() as c:
        rows = c.execute('SELECT * FROM presets ORDER BY category ASC, name ASC').fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item['use_loras'] = bool(item['use_loras'])
        item['upscale'] = bool(item['upscale'])
        out.append(item)
    return out


def save_preset(
    name: str,
    prompt: str,
    *,
    pid: str | None = None,
    category: str = 'general',
    mode: str = 'auto',
    checkpoint: str = '',
    use_loras: bool = True,
    upscale: bool = False,
    batch: int = 1,
) -> dict[str, Any]:
    if not isinstance(name, str) or not name.strip():
        raise ValueError('Preset name is required')
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError('Preset prompt is required')
    clean_id = (pid or ''.join(ch if ch.isalnum() or ch in '-_' else '-' for ch in name.strip().lower())).strip('-_')[:64]
    if not clean_id:
        clean_id = uuid.uuid4().hex[:12]
    clean_batch = max(1, min(4, int(batch or 1)))
    ts = now()
    with connect() as c:
        c.execute(
            'INSERT OR REPLACE INTO presets(id, name, category, prompt, mode, checkpoint, use_loras, upscale, batch, created) VALUES (?,?,?,?,?,?,?,?,?,?)',
            (clean_id, name.strip()[:64], (category or 'general').strip()[:32], prompt.strip()[:2000], (mode or 'auto').strip()[:24], (checkpoint or '').strip()[:200], int(bool(use_loras)), int(bool(upscale)), clean_batch, ts),
        )
    return {
        'id': clean_id, 'name': name.strip()[:64], 'category': (category or 'general').strip()[:32],
        'prompt': prompt.strip()[:2000], 'mode': (mode or 'auto').strip()[:24],
        'checkpoint': (checkpoint or '').strip()[:200], 'use_loras': bool(use_loras),
        'upscale': bool(upscale), 'batch': clean_batch, 'created': ts,
    }


def delete_preset(pid: str) -> bool:
    with connect() as c:
        cur = c.execute('DELETE FROM presets WHERE id=?', (pid,))
        return cur.rowcount > 0


def get_chat_messages(cid: str) -> list[dict[str, Any]]:
    with connect() as c:
        rows = c.execute('SELECT * FROM messages WHERE chat_id=? ORDER BY created ASC, rowid ASC', (cid,)).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        try:
            item['meta'] = json.loads(item['meta'])
        except Exception:
            item['meta'] = {}
        out.append(item)
    return out


def add_message(cid: str, role: str, content: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    if role not in {'user', 'assistant'}:
        raise ValueError('Role must be user or assistant')
    mid = str(uuid.uuid4())
    ts = now()
    with connect() as c:
        if not c.execute('SELECT 1 FROM chats WHERE id=?', (cid,)).fetchone():
            raise ValueError('Chat not found')
        c.execute(
            'INSERT INTO messages(id, chat_id, role, content, meta, created) VALUES (?,?,?,?,?,?)',
            (mid, cid, role, content, json.dumps(meta or {}), ts),
        )
        c.execute('UPDATE chats SET updated=? WHERE id=?', (ts, cid))
    return {'id': mid, 'chat_id': cid, 'role': role, 'content': content, 'meta': meta or {}, 'created': ts}


def rename_chat(cid: str, title: str) -> None:
    with connect() as c:
        c.execute('UPDATE chats SET title=?, updated=? WHERE id=?', (title.strip()[:120] or 'New Chat', now(), cid))


def delete_chat(cid: str) -> bool:
    with connect() as c:
        c.execute('DELETE FROM messages WHERE chat_id=?', (cid,))
        cur = c.execute('DELETE FROM chats WHERE id=?', (cid,))
        return cur.rowcount > 0


def find_asset(aid: str | None):
    if not aid:
        return None
    with connect() as c:
        r = c.execute('SELECT * FROM assets WHERE id=?', (aid,)).fetchone()
    return dict(r) if r else None


def asset_list(q: str = '', kind: str | None = None, commercial_status: str | None = None, limit: int = 200):
    with connect() as c:
        sql = 'SELECT * FROM assets WHERE (name LIKE ? OR tags LIKE ? OR source LIKE ? OR metadata LIKE ?)'
        args: list[Any] = [f'%{q}%', f'%{q}%', f'%{q}%', f'%{q}%']
        if kind:
            sql += ' AND kind=?'
            args.append(kind)
        if commercial_status:
            sql += ' AND commercial_status=?'
            args.append(commercial_status)
        return [dict(r) for r in c.execute(sql + ' ORDER BY created DESC LIMIT ?', (*args, min(limit, 500)))]


def amend_asset(aid: str, patch: dict[str, Any]):
    allowed = {'name', 'kind', 'license', 'commercial_status', 'tags', 'metadata'}
    if set(patch) - allowed:
        raise ValueError('Unsupported asset metadata update')
    if 'commercial_status' in patch and patch['commercial_status'] not in {'unknown', 'review_required', 'approved', 'restricted'}:
        raise ValueError('Invalid commercial status')
    for k in ('name', 'kind', 'license'):
        if k in patch and (not isinstance(patch[k], str) or not patch[k].strip()):
            raise ValueError(f'{k} must be a non-empty string')
    if 'tags' in patch and (not isinstance(patch['tags'], list) or not all(isinstance(t, str) for t in patch['tags'])):
        raise ValueError('tags must be a list of strings')
    if 'metadata' in patch and not isinstance(patch['metadata'], dict):
        raise ValueError('metadata must be an object')
    with connect() as c:
        if not c.execute('SELECT 1 FROM assets WHERE id=?', (aid,)).fetchone():
            return None
        for k, v in patch.items():
            c.execute(f'UPDATE assets SET {k}=? WHERE id=?', (json.dumps(v) if k in {'tags', 'metadata'} else v, aid))
    return find_asset(aid)


def delete_asset(aid: str) -> bool:
    a = find_asset(aid)
    if not a:
        return False
    with connect() as c:
        c.execute('DELETE FROM assets WHERE id=?', (aid,))
    stored = Path(a['stored_path'])
    try:
        assets_dir = (DATA / 'assets').resolve()
        if stored.is_file() and stored.resolve().is_relative_to(assets_dir):
            stored.unlink(missing_ok=True)
    except OSError:
        pass
    return True


def delete_job(jid: str) -> bool:
    j = job(jid)
    if not j:
        return False
    if j['status'] in {'queued', 'running', 'cancel_requested'}:
        raise ValueError('Cancel active or queued jobs before deleting them')
    with connect() as c:
        c.execute('DELETE FROM jobs WHERE id=?', (jid,))
    jdir = (DATA / 'jobs' / jid).resolve()
    jobs_root = (DATA / 'jobs').resolve()
    try:
        if jdir.is_dir() and jdir.is_relative_to(jobs_root):
            shutil.rmtree(jdir, ignore_errors=True)
    except OSError:
        pass
    return True


CATALOG = [
    ('kimodo', 'Animation', 'Text-to-motion', 'https://github.com/nv-tlabs/kimodo', 'NVIDIA Open Model weights; verify exact checkpoint', 'adapter'),
    ('flowhmr', 'Animation', 'Video-to-motion', 'https://github.com/flowhmr/flowhmr', 'Non-commercial FlowHMR weights; research only (upstream cu118 incompatible with RTX 5080 Blackwell)', 'adapter'),
    ('gemx', 'Animation', 'Video pose & motion', 'https://github.com/NVlabs/GEM-X', 'Check SOMA asset and weights licensing', 'adapter'),
    ('ardy', 'Animation', 'Interactive motion', 'https://github.com/nv-tlabs/ardy', 'NVIDIA weights, review individually', 'planned'),
    ('motionbricks', 'Animation', 'Motion in-betweening', 'https://github.com/NVlabs/motionbricks', 'NVIDIA Open Model weights; review', 'planned'),
    ('hymotion', 'Animation', 'Text-to-motion', 'https://huggingface.co/tencent/HY-Motion-1.0', 'Check weights, resource requirements', 'planned'),
    ('comfyui', 'Cinematic', 'Workflow graph image/video generation', 'https://github.com/comfyanonymous/ComfyUI', 'Review individual checkpoint/LoRA licenses', 'working-adapter'),
    ('ltx', 'Cinematic', 'Video generation', 'https://github.com/Lightricks/LTX-Desktop', 'LTX model weights gated; review separately', 'planned'),
    ('triposr', '3D', 'Image-to-3D', 'https://github.com/VAST-AI-Research/TripoSR', 'Review weights license', 'planned'),
    ('spar3d', '3D', '3D reconstruction', 'https://github.com/Stability-AI/stable-point-aware-3d', 'Review weights license', 'planned'),
    ('sf3d', '3D', 'Single-image 3D', 'https://github.com/Stability-AI/stable-fast-3d', 'Review license', 'planned'),
    ('hunyuan3d', '3D', 'Image-to-3D', 'https://github.com/Tencent-Hunyuan/Hunyuan3D-2', 'Review checkpoint terms', 'planned'),
    ('trellis', '3D', '3D generation', 'https://github.com/microsoft/TRELLIS', 'Review dependencies/weights', 'planned'),
    ('unirig', '3D', 'Automatic rigging', 'https://github.com/VAST-AI-Research/UniRig', 'Review license', 'planned'),
    ('indicf5', 'Audio', 'Indic speech', 'https://github.com/AI4Bharat/IndicF5', 'Review model/data license', 'planned'),
    ('kokoro', 'Audio', 'Speech generation', 'https://huggingface.co/hexgrad/Kokoro-82M', 'Review voice and checkpoint licenses', 'adapter'),
    ('whisper', 'Audio', 'Speech transcription', 'https://github.com/SYSTRAN/faster-whisper', 'Review model license', 'adapter'),
    ('ace', 'Music', 'Music generation', 'https://github.com/ACE-Music/ACE-Music-V1-Flash', 'Review model and output terms', 'adapter'),
    ('demucs', 'Music', 'Stem separation', 'https://github.com/facebookresearch/demucs', 'Review model and input license', 'adapter'),
    ('ollama', 'Assistant', 'Local LLM', 'https://ollama.com', 'Model terms vary', 'working-adapter'),
]


def catalog():
    from . import engine_manager as em
    cfg = settings()
    result = []
    for key, group, desc, url, license_note, status in CATALOG:
        if key in {'ollama', 'comfyui'}:
            configured = True
        elif key == 'ace':
            try:
                em.ace_executable()
                configured = True
            except ValueError:
                configured = False
        else:
            directory = cfg.get(f'{key}_dir')
            configured = bool(directory and Path(directory).is_dir())
        result.append(dict(
            id=key, group=group, description=desc, url=url,
            license_note=license_note, status=status, configured=configured,
        ))
    return result


def find_blender() -> str | None:
    found = shutil.which('blender')
    if found:
        return found
    if os.name == 'nt':
        root = Path(r'C:\Program Files\Blender Foundation')
        if root.is_dir():
            exes = sorted(root.glob('Blender */blender.exe'), reverse=True)
            if exes:
                return str(exes[0])
    return None


def _find_cli(python_exe: Path, name: str) -> Path | None:
    """Locate console script CLI across venv (Scripts/bin) and Conda layouts."""
    suffix = '.exe' if os.name == 'nt' else ''
    candidates = [
        python_exe.parent / (name + suffix),
        python_exe.parent / 'Scripts' / (name + suffix),
        python_exe.parent / 'bin' / name,
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


def _kind_for_output(engine: str, path: Path) -> str:
    ext = path.suffix.lower()
    if engine in {'kimodo', 'flowhmr', 'gemx', 'blender_fbx'}:
        return 'animation'
    if engine == 'trellis':
        return '3d'
    if engine in {'ace', 'demucs', 'music_edit'}:
        return 'music'
    if engine == 'whisper':
        return 'subtitle'
    if engine == 'kokoro':
        return 'audio'
    if engine in {'comfyui','range_edit'}:
        if ext in {'.mp4', '.webm', '.mov', '.mkv', '.gif'}:
            return 'video'
        if ext in {'.wav', '.mp3', '.flac', '.ogg'}:
            return 'audio'
        if ext in {'.glb', '.gltf', '.obj', '.fbx'}:
            return '3d'
        return 'concept'
    return 'reference'


class Runner:
    def __init__(self):
        self.lock = threading.Lock()
        self.thread = None
        self.running = None
        self.process = None
        self._paused = False

    def is_paused(self) -> bool:
        with self.lock:
            return self._paused

    def pause_queue(self) -> bool:
        with self.lock:
            self._paused = True
        return True

    def resume_queue(self) -> bool:
        with self.lock:
            self._paused = False
        self.kick()
        return True

    def pause(self, jid: str):
        with connect() as c:
            c.execute("UPDATE jobs SET status='paused',updated=? WHERE id=? AND status='queued'", (now(), jid))
        return job(jid)

    def resume(self, jid: str):
        with connect() as c:
            c.execute("UPDATE jobs SET status='queued',updated=? WHERE id=? AND status='paused'", (now(), jid))
        self.kick()
        return job(jid)

    def enqueue(self, engine: str, payload: dict[str, Any], internal: bool = False):
        if engine not in EXECUTABLE_ENGINES:
            raise ValueError('This engine has no executable adapter')
        if engine in {'model_download', 'engine_setup'} and not internal:
            raise ValueError('Use Engine Manager confirmation endpoints')
        if not isinstance(payload, dict):
            raise ValueError('Job settings must be an object')
        if engine in {'kimodo', 'ace'} and (not isinstance(payload.get('prompt'), str) or not payload['prompt'].strip() or len(payload['prompt']) > 4000):
            raise ValueError('A prompt (1–4000 characters) is required')
        if engine in {'flowhmr', 'gemx', 'whisper', 'demucs', 'music_edit', 'trellis', 'blender_fbx'} and not isinstance(payload.get('asset_id'), str):
            raise ValueError('A registered source asset_id is required')
        if engine == 'external' and (not isinstance(payload.get('args'), list) or not all(isinstance(v, str) for v in payload['args'])):
            raise ValueError('External args must be a string list')
        if engine in {'flowhmr', 'gemx', 'demucs'} and payload.get('acknowledge_dependencies') is not True:
            raise ValueError('Acknowledge backend-specific model/license requirements first')
        if engine == 'ace' and payload.get('acknowledge_dependencies') is not True:
            raise ValueError('Confirm the ACE native service and models are ready first')
        if engine == 'kokoro' and (not isinstance(payload.get('text'), str) or not payload['text'].strip() or len(payload['text']) > 4000):
            raise ValueError('Speech text (1–4000 characters) required')
        if engine == 'comfyui':
            wf = payload.get('workflow')
            if wf is not None:
                from . import comfyui as cui
                parsed = json.loads(wf) if isinstance(wf, str) else wf
                cui.validate_workflow(parsed)
        jid = str(uuid.uuid4())
        with connect() as c:
            c.execute(
                'INSERT INTO jobs(id,engine,payload,status,created,updated) VALUES (?,?,?,?,?,?)',
                (jid, engine, json.dumps(payload), 'queued', now(), now()),
            )
            origin = job_origin.get()
            if origin:
                cid, action = origin
                if c.execute('SELECT 1 FROM chats WHERE id=?',(cid,)).fetchone():
                    meta={'job_id':jid,'status':'queued','chips':[engine,action],
                          'source_id':payload.get('asset_id')}
                    if action=='Animate':
                        direction=payload.get('direction')
                        if direction:
                            meta.update(intent='video', user_prompt=direction, seed=payload.get('params',{}).get('seed'),
                                        recipe={'prompt':direction,'mode':'video','asset_id':payload.get('asset_id')})
                    ts=now()
                    c.execute('INSERT INTO messages(id,chat_id,role,content,meta,created) VALUES (?,?,?,?,?,?)',
                              (str(uuid.uuid4()),cid,'assistant',action+' job',json.dumps(meta),ts))
                    c.execute('UPDATE chats SET updated=? WHERE id=?',(ts,cid))
        self.kick()
        return job(jid)

    def retry(self, jid: str):
        old = job(jid)
        if not old:
            return None
        if old['engine'] in {'model_download', 'engine_setup'}:
            raise ValueError('Re-run model downloads and engine setup from Engine Manager to confirm fresh tokens')
        return self.enqueue(old['engine'], json.loads(old['payload']))

    def kick(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self.thread = threading.Thread(target=self.loop, daemon=True)
            self.thread.start()

    def loop(self):
        while True:
            with self.lock:
                if self._paused:
                    self.thread = None
                    return
                with connect() as c:
                    c.execute('BEGIN IMMEDIATE')
                    r = c.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
                    if r:
                        c.execute("UPDATE jobs SET status='running',updated=? WHERE id=?", (now(), r['id']))
                if not r:
                    self.thread = None
                    return
            self.execute(dict(r))

    def update(self, jid: str, **fields):
        fields['updated'] = now()
        with connect() as c:
            c.execute('UPDATE jobs SET ' + ','.join(f'{k}=?' for k in fields) + ' WHERE id=?', (*fields.values(), jid))

    def terminate(self, p):
        try:
            import psutil
            parent = psutil.Process(p.pid)
            children = parent.children(recursive=True)
            for child in children:
                try:
                    child.terminate()
                except psutil.Error:
                    pass
            parent.terminate()
            _, alive = psutil.wait_procs([parent, *children], timeout=5)
            for proc in alive:
                try:
                    proc.kill()
                except psutil.Error:
                    pass
        except Exception:
            try:
                p.kill()
            except OSError:
                pass

    def _preflight_vram(self, engine: str, log_fn) -> None:
        if engine not in HEAVY:
            return
        from . import resource_manager
        resource_manager.prepare_for_engine(engine, log_fn)

    def _run_inprocess(self, j, dest: Path, log_path: Path) -> None:
        jid = j['id']
        engine = j['engine']
        payload = json.loads(j['payload'])
        from . import resource_manager
        with log_path.open('a', encoding='utf8') as lf:
            def log_fn(msg: str) -> None:
                lf.write(f'[{now()}] {msg}\n')
                lf.flush()

            def cancel_check() -> bool:
                cur = job(jid)
                return bool(cur and cur['status'] == 'cancel_requested')

            self._preflight_vram(engine, log_fn)
            if cancel_check():
                self.update(jid, status='cancelled', output=str(log_path))
                return

            resource_manager.acquire_lease(engine, engine)
            try:
                if engine == 'comfyui':
                    from . import comfyui
                    comfyui.execute_job(payload, dest, cancel_check, log_fn)
                elif engine == 'music_edit':
                    from .music import edit
                    log_fn(f'Running FFmpeg music edit on asset {payload.get("asset_id")}')
                    res = edit(
                        asset_id=payload['asset_id'],
                        start=float(payload.get('start', 0)),
                        duration=float(payload.get('duration', 30)),
                        gain=float(payload.get('gain', 0)),
                        fade_in=float(payload.get('fade_in', 0)),
                        fade_out=float(payload.get('fade_out', 0)),
                        format=str(payload.get('format', 'wav')),
                    )
                    (dest / 'results.json').write_text(json.dumps([res['id']], indent=2), encoding='utf8')
                    log_fn(f'Created edited asset {res["id"]} ({res["name"]})')
                    self.update(jid, status='completed', output=str(log_path), error=None)
                    return
            except Exception as exc:
                if resource_manager.is_oom_error(exc) and not payload.get('_oom_retried') and not payload.get('review') and not payload.get('h3_mode'):
                    log_fn(f'Detected CUDA OOM: {exc}')
                    resource_manager.release_lease(engine)
                    resource_manager.recover_from_oom(engine, log_fn)
                    payload['_oom_retried'] = True
                    self.update(jid, payload=json.dumps(payload), error='Retrying after CUDA OOM recovery')
                    resource_manager.acquire_lease(engine, engine)
                    if engine == 'comfyui':
                        from . import comfyui
                        comfyui.execute_job(payload, dest, cancel_check, log_fn)
                    else:
                        raise
                else:
                    raise
            finally:
                resource_manager.release_lease(engine)

        if job(jid)['status'] == 'cancel_requested':
            self.update(jid, status='cancelled', output=str(log_path))
            return
        results = self.collect(j, dest)
        (dest / 'results.json').write_text(json.dumps(results, indent=2), encoding='utf8')
        self.update(jid, status='completed', output=str(log_path), error=None)

    def execute(self, j):
        jid = j['id']
        self.running = jid
        dest = DATA / 'jobs' / jid
        dest.mkdir(parents=True, exist_ok=True)
        log_path = dest / 'output.log'
        try:
            if j['engine'] in {'comfyui', 'music_edit'}:
                (dest / 'command.json').write_text(
                    json.dumps({'engine': j['engine'], 'mode': 'in-process', 'created': now()}, indent=2),
                    encoding='utf8',
                )
                self._run_inprocess(j, dest, log_path)
                return

            cmd, cwd, env = self.command(j)
            (dest / 'command.json').write_text(
                json.dumps({'engine': j['engine'], 'args': cmd, 'cwd': cwd, 'created': now()}, indent=2),
                encoding='utf8',
            )
            if job(jid)['status'] == 'cancel_requested':
                self.update(jid, status='cancelled', output=str(log_path))
                return
            with log_path.open('wb') as logfile:
                def log_fn(msg: str) -> None:
                    logfile.write(f'[{now()}] {msg}\n'.encode('utf8'))
                    logfile.flush()

                self._preflight_vram(j['engine'], log_fn)
                if job(jid)['status'] == 'cancel_requested':
                    self.update(jid, status='cancelled', output=str(log_path))
                    return
                with subprocess.Popen(
                    cmd, cwd=cwd, env=env, stdout=logfile, stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                ) as p:
                    self.process = p
                    self.update(jid, pid=p.pid)
                    while p.poll() is None:
                        if job(jid)['status'] == 'cancel_requested':
                            self.terminate(p)
                            break
                        time.sleep(0.25)
                    code = p.wait()
            worker_log = dest/'setup-worker.log'
            if worker_log.is_file() and j['engine'] in {'engine_setup','model_download'}:
                with worker_log.open('rb') as src, log_path.open('ab') as dst:
                    shutil.copyfileobj(src,dst)
            current = job(jid)['status']
            output = str(log_path)
            if current == 'cancel_requested':
                self.update(jid, status='cancelled', output=output)
                return
            if code != 0:
                raise RuntimeError(f'Process returned {code}; see job log')
            results = self.collect(j, dest)
            (dest / 'results.json').write_text(json.dumps(results, indent=2), encoding='utf8')
            self.update(jid, status='completed', output=output, error=None)
        except InterruptedError:
            self.update(jid, status='cancelled', output=str(log_path), error=None)
        except Exception as e:
            cur = job(jid)
            state = 'cancelled' if cur and cur['status'] == 'cancel_requested' else 'failed'
            self.update(jid, status=state, error=str(e), output=str(log_path))
        finally:
            self.process = None
            self.running = None

    def collect(self, j, dest: Path):
        engine = j['engine']
        payload = json.loads(j['payload'])
        if engine not in {'range_edit','kimodo', 'flowhmr', 'gemx', 'ace', 'whisper', 'kokoro', 'demucs', 'comfyui', 'train', 'trellis', 'blender_fbx'}:
            return []
        if engine == 'train':
            from . import local_models, trainer
            name = trainer._safe_slug(str(payload.get('name') or 'character_lora'))
            out_file = local_models.default_model_dir() / 'loras' / f'{name}.safetensors'
            if out_file.is_file() and out_file.stat().st_size > 0:
                a, _ = register(str(out_file), name=out_file.name, kind='lora', source='onetrainer', license='Self-trained local LoRA', metadata={'job_id': j['id'], 'settings': payload}, link_only=True)
                return [a['id']]
            raise RuntimeError(f'Training finished but expected LoRA not found: {out_file}')
        suffixes = {
            'kimodo': {'.npz', '.bvh', '.fbx'},
            'flowhmr': {'.npz', '.fbx'},
            'gemx': {'.pt'},
            'ace': {'.wav', '.flac', '.mp3'},
            'whisper': {'.srt'},
            'kokoro': {'.wav'},
            'demucs': {'.wav'},
            'trellis': {'.glb', '.obj', '.ply'},
            'blender_fbx': {'.fbx'},
            'range_edit': {'.mp4','.wav'},
            'comfyui': {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.mp4', '.webm', '.mov', '.mkv', '.wav', '.flac', '.mp3', '.ogg', '.glb', '.gltf', '.obj', '.fbx'},
        }[engine]
        if payload.get('review') and (dest/'review.json').exists():
            payload['review_result'] = json.loads((dest/'review.json').read_text('utf8'))[-1]
        files = [f for f in (dest / 'generated').rglob('*') if f.is_file() and f.suffix.lower() in suffixes and f.stat().st_size > 0]
        if engine == 'flowhmr':
            from .engine_manager import engine_path
            base, _ = engine_path('flowhmr')
            source = base / 'output' / ('studio_' + j['id'])
            if source.is_dir():
                files += [f for f in source.rglob('*') if f.is_file() and f.suffix.lower() in suffixes and f.stat().st_size > 0]
        if not files:
            raise RuntimeError('Backend exited without a recognized output file')
        result = []
        for f in files:
            kind = _kind_for_output(engine, f)
            lic = (
                'FlowHMR weights: non-commercial research only'
                if engine == 'flowhmr'
                else 'Unreviewed; check model, source and output terms'
            )
            a, dup = register(
                str(f),
                name=f'{engine}-{j["id"][:8]}-{f.name}',
                kind=kind,
                license=lic,
                source=engine,
                metadata={'job_id': j['id'], 'settings': payload, 'source_asset': payload.get('asset_id')},
            )
            if engine == 'flowhmr' and not dup:
                amend_asset(a['id'], {'commercial_status': 'restricted'})
            result.append(a['id'])
        return result

    def command(self, j):
        from . import engine_manager as em
        engine = j['engine']
        p = json.loads(j['payload'])
        dest = DATA / 'jobs' / j['id']
        out = dest / 'generated'
        dest.mkdir(parents=True, exist_ok=True)
        out.mkdir(parents=True, exist_ok=True)
        env = em.environment()
        env['SLUMDAWG_DATA'] = str(DATA)
        env['HF_HUB_OFFLINE'] = '1'
        if engine == 'range_edit':
            from .range_edit import command
            return command(p, out), str(dest), env
        if engine in {'model_download', 'engine_setup'}:
            env.pop('HF_HUB_OFFLINE', None)
            request = dest / 'request.json'
            request.write_text(json.dumps(p), encoding='utf8')
            worker_py = sys.executable
            worker_cwd = ROOT
            if getattr(sys, 'frozen', False):
                env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
                return [sys.executable, '--studio-worker', engine, str(request)], str(dest), env
            return [worker_py, '-m', 'studio.engine_worker', 'download' if engine == 'model_download' else 'setup', str(request)], str(worker_cwd), env

        def integer(key, default, lo, hi):
            v = p.get(key, default)
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                raise ValueError(f'Invalid {key}; expected {lo}–{hi}')
            return v

        def number(key, default, lo, hi):
            v = p.get(key, default)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                raise ValueError(f'Invalid {key}')
            return v

        def source(extensions):
            a = find_asset(p.get('asset_id'))
            if not a or Path(a['stored_path']).suffix.lower() not in extensions or not Path(a['stored_path']).is_file():
                raise ValueError('Select an existing compatible registered input file')
            return a['stored_path']

        if engine == 'ace':
            exe = em.ace_executable()
            prompt_txt = p['prompt']
            # audio.cpp GGUF models (e.g. flash-q4, moss-sfx, stable-audio-3) reject --duration!
            # Also, ACE Music desktop app may leave a TTS model (e.g. chatterbox) saved in its settings.json,
            # so start the right music/SFX recipe explicitly right before calling `acemusic.exe run`.
            from . import local_models as paths
            cfg_model_dir = paths.default_model_dir()
            audio_cpp_dir = cfg_model_dir / 'audio.cpp'
            is_audiocpp = audio_cpp_dir.is_dir() and any(audio_cpp_dir.rglob('*.gguf'))
            recipe = str(p.get('audiocpp_recipe') or '').strip()
            has_lyrics = bool(str(p.get('lyrics') or '').strip())
            if not recipe and is_audiocpp:
                low_p = prompt_txt.lower()
                if 'controlfoley' in low_p and (audio_cpp_dir / 'cpp-sfx-controlfoley_large_44k_q8_0.json').is_file():
                    recipe = 'cpp-sfx-controlfoley_large_44k_q8_0'
                elif any(k in low_p for k in ('sfx', 'sound effect', 'foley', 'footstep', 'explosion', 'gunshot', 'thunder', 'door creak', 'roar', 'splash', 'whoosh', 'crash', 'impact')):
                    if (audio_cpp_dir / 'moss-sfx.json').is_file():
                        recipe = 'moss-sfx'
                    elif (audio_cpp_dir / 'cpp-sfx-controlfoley_large_44k_q8_0.json').is_file():
                        recipe = 'cpp-sfx-controlfoley_large_44k_q8_0'
                elif 'heartmula' in low_p and (audio_cpp_dir / 'cpp-music-heartmula_q8_0.json').is_file():
                    recipe = 'cpp-music-heartmula_q8_0'
                elif ('yue2' in low_p or 'yue 2' in low_p) and (audio_cpp_dir / 'cpp-music-yue2_main_q8_0.json').is_file():
                    recipe = 'cpp-music-yue2_main_q8_0'
                elif ('minimax music' in low_p or 'music 3' in low_p) and (audio_cpp_dir / 'cpp-music-minimax_music3_q4_0.json').is_file():
                    recipe = 'cpp-music-minimax_music3_q4_0'
                elif 'stable audio' in low_p and (audio_cpp_dir / 'cpp-music-stable_audio_3_medium_q8_0.json').is_file():
                    recipe = 'cpp-music-stable_audio_3_medium_q8_0'
                elif ('ace step' in low_p or 'ace-step' in low_p) and (audio_cpp_dir / 'cpp-music-ace_step_turbo_bf16.json').is_file():
                    recipe = 'cpp-music-ace_step_turbo_bf16'
                elif has_lyrics:
                    for cand in ('cpp-music-heartmula_q8_0', 'cpp-music-yue2_main_q8_0', 'cpp-music-ace_step_turbo_bf16', 'cpp-music-minimax_music3_q4_0'):
                        if (audio_cpp_dir / f'{cand}.json').is_file():
                            recipe = cand
                            break
                elif (audio_cpp_dir / 'flash-q4.json').is_file():
                    recipe = 'flash-q4'
            if recipe and not all(ch.isalnum() or ch in '_-' for ch in recipe):
                raise ValueError('Invalid audiocpp_recipe name')
            lyrics = p.get('lyrics', '')
            if not isinstance(lyrics, str) or len(lyrics) > 12000:
                raise ValueError('Lyrics too long')
            recipe_file = audio_cpp_dir / f'{recipe}.json' if recipe else None
            vulkan_cli = exe.parent / 'audiocpp-vulkan' / 'audiocpp_cli.exe'
            if vulkan_cli.is_file() and recipe_file and recipe_file.is_file():
                try:
                    rec_data = json.loads(recipe_file.read_text(encoding='utf-8-sig'))
                    rec_family = str(rec_data.get('family') or '').strip()
                    rec_kind = str(rec_data.get('kind') or 'music').strip().lower()
                    rec_rel = str(rec_data.get('path') or '').strip()
                    rec_model = (audio_cpp_dir / rec_rel).resolve() if rec_rel else None
                    model_in_root = bool(rec_model and rec_model.is_file() and rec_model.is_relative_to(audio_cpp_dir.resolve()))
                    if rec_family and rec_kind in ('music', 'sfx') and model_in_root:
                        vk_args = [
                            str(vulkan_cli),
                            '--task', 'gen',
                            '--family', rec_family,
                            '--model', str(rec_model),
                            '--backend', 'vulkan',
                            '--device', '0',
                            '--text', prompt_txt,
                            '--out', str(out / 'track.wav'),
                            '--metrics',
                        ]
                        if p.get('duration') is not None:
                            vk_args += ['--duration-seconds', str(integer('duration', 10 if rec_kind == 'sfx' else 30, 1, 600))]
                        if p.get('seed') is not None:
                            vk_args += ['--seed', str(integer('seed', 0, 0, 2147483647))]
                        if lyrics.strip():
                            vk_args += ['--lyrics', lyrics.strip()]
                        return vk_args, str(vulkan_cli.parent), env
                except ValueError:
                    raise
                except Exception:
                    pass
            if recipe_file and recipe_file.is_file():
                try:
                    no_win = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
                    subprocess.run([str(exe), 'service', 'stop'], cwd=str(exe.parent), env=env, capture_output=True, timeout=20, creationflags=no_win)
                    subprocess.run([str(exe), 'service', 'start', '--audiocpp', recipe], cwd=str(exe.parent), env=env, capture_output=True, timeout=90, creationflags=no_win)
                except Exception:
                    pass
            args = [str(exe), 'run', prompt_txt, '-o', str(out / 'track.wav')]
            if p.get('force_duration') is True or (p.get('duration') is not None and not is_audiocpp):
                args += ['--duration', str(integer('duration', 30, 10, 600))]
            if p.get('seed') is not None:
                args += ['--seed', str(integer('seed', 0, 0, 2147483647))]
            if lyrics.strip():
                lyricfile = dest / 'lyrics.txt'
                lyricfile.write_text(lyrics, encoding='utf8')
                args += ['--lyrics-file', str(lyricfile)]
            if p.get('acknowledge_dependencies') is True:
                env.pop('HF_HUB_OFFLINE', None)
            return args, str(exe.parent), env

        if engine == 'blender_fbx':
            blender = find_blender()
            if not blender:
                raise RuntimeError('Blender is not installed. Install Blender to export Unreal-ready FBX animations.')
            src_path = source({'.bvh', '.fbx', '.npz'})
            out_fbx = out / (Path(src_path).stem + '_ue.fbx')
            script = ROOT / 'tools' / 'blender_retarget.py'
            if Path(src_path).suffix.lower()=='.npz':
                base, py = em.engine_path('kimodo')
                if not py.is_file() or not base.is_dir():
                    raise RuntimeError('Set the Kimodo repo and Python paths in Settings for NPZ conversion.')
                return [str(py), str(ROOT/'tools'/'kimodo_fbx.py'), str(base), blender,
                        str(script), src_path, str(out_fbx)], str(dest), env
            return [blender, '--background', '--factory-startup', '--python-exit-code', '1',
                    '--python', str(script), '--', src_path, str(out_fbx)], str(dest), env

        if engine == 'train':
            from . import trainer
            st_ot = trainer.onetrainer_status()
            if not st_ot['script_exists'] or not st_ot['python_exists']:
                raise RuntimeError(f'OneTrainer not ready at {st_ot["dir"]}')
            cfg_path, out_file, lora_name = trainer.build_training_config(p, dest)
            env['PYTORCH_CUDA_ALLOC_CONF'] = 'expandable_segments:True'
            return [st_ot['python'], st_ot['script'], '--config-path', str(cfg_path)], st_ot['dir'], env

        base, python = em.engine_path(engine)
        if not base.is_dir() or not python.is_file():
            raise RuntimeError(f'Configure {engine}_dir and {engine}_python in Settings first')

        if engine == 'kimodo':
            cli = _find_cli(python, 'kimodo_gen')
            if not cli:
                raise RuntimeError(f'Kimodo CLI (kimodo_gen) not found next to {python}')
            args = [
                str(cli), p['prompt'],
                '--model', 'Kimodo-SOMA-RP-v1.2',
                '--duration', str(number('duration', 5, 1, 30)),
                '--num_samples', str(integer('variations', 1, 1, 8)),
                '--output', str(out / 'motion'),
            ]
            if p.get('seed') is not None:
                args += ['--seed', str(integer('seed', 0, 0, 2147483647))]
            env['TEXT_ENCODER_DEVICE'] = 'cpu'
            env['LOCAL_CACHE'] = 'true'
            if p.get('acknowledge_dependencies') is True:
                env.pop('HF_HUB_OFFLINE', None)
        elif engine == 'flowhmr':
            src = Path(source({'.mp4', '.mov', '.mkv', '.webm'}))
            unique = dest / ('studio_' + j['id'] + src.suffix)
            shutil.copy2(src, unique)
            args = [str(python), str(base / 'run_v2m_demo_generation.py'), str(unique)]
            if p.get('low_vram', True):
                args += ['--camera', 'simplevo']
        elif engine == 'gemx':
            cli = _find_cli(python, 'gem-infer')
            config = base / 'weights' / 'body_video_native77.yaml'
            if not cli or not config.is_file():
                raise RuntimeError('GEM-X CLI (gem-infer) and weights/body_video_native77.yaml required')
            args = [str(cli), 'motion-video', '--task', 'body', '--input', source({'.mp4', '.mov', '.mkv', '.webm'}), '--config', str(config), '--device', 'cuda', '--output', str(out / 'motion.pt')]
        elif engine in {'whisper', 'kokoro'}:
            req: dict[str, Any] = {'output': str(out / ('dialogue.srt' if engine == 'whisper' else 'dialogue.wav')), 'model': str(em.model_snapshot(engine))}
            if engine == 'whisper':
                req['input'] = source({'.wav', '.mp3', '.mp4', '.mov', '.mkv', '.flac', '.ogg', '.webm', '.m4a'})
                lang = p.get('language', '')
                if lang not in {'', 'te', 'hi', 'en'}:
                    raise ValueError('Unsupported language selection')
                req['language'] = lang
                device = p.get('device', 'cpu')
                if device not in {'cpu', 'cuda'}:
                    raise ValueError('Whisper device must be cpu or cuda')
                req['device'] = device
            else:
                req.update(text=p['text'], speed=number('speed', 1, 0.5, 2))
            request = dest / 'request.json'
            request.write_text(json.dumps(req), encoding='utf8')
            args = [str(python), str(ROOT / 'tools' / 'audio_infer.py'), engine, str(request)]
        elif engine == 'demucs':
            if p.get('acknowledge_dependencies') is True:
                env.pop('HF_HUB_OFFLINE', None)
            args = [str(python), '-m', 'demucs', '-d', 'cpu', '-n', 'htdemucs', '-o', str(out), source({'.wav', '.mp3', '.flac', '.ogg', '.m4a'})]
        elif engine == 'trellis':
            src_img = source({'.png', '.jpg', '.jpeg', '.webp'})
            out_glb = out / 'model_3d.glb'
            req = {'input': src_img, 'output': str(out_glb), 'seed': int(p.get('seed', 42))}
            req_path = dest / 'request.json'
            req_path.write_text(json.dumps(req), encoding='utf8')
            args = [str(python), str(ROOT / 'tools' / 'trellis_infer.py'), str(req_path)]
        else:
            args = [str(python), *p['args']]
            if any(x in {'-c', '-m'} for x in p['args']):
                raise ValueError('Inline code and modules are not allowed')
            if not p['args'] or not Path(p['args'][0]).expanduser().resolve().is_relative_to(base.resolve()):
                raise ValueError('External script must reside in configured backend directory')
        return args, str(base), env

    def cancel(self, jid: str):
        with connect() as c:
            c.execute(
                "UPDATE jobs SET status=CASE status WHEN 'queued' THEN 'cancelled' WHEN 'running' THEN 'cancel_requested' ELSE status END,updated=? WHERE id=?",
                (now(), jid),
            )
        return job(jid)


runner = Runner()


def job(jid: str):
    with connect() as c:
        r = c.execute('SELECT * FROM jobs WHERE id=?', (jid,)).fetchone()
    return dict(r) if r else None


def jobs():
    with connect() as c:
        return [dict(r) for r in c.execute('SELECT * FROM jobs ORDER BY created DESC LIMIT 250')]


def query_gpu() -> list[dict[str, str]] | None:
    try:
        r = subprocess.run(
            ['nvidia-smi', '--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,driver_version,compute_cap', '--format=csv,noheader,nounits'],
            capture_output=True, text=True, timeout=3,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        if r.returncode == 0:
            rows = r.stdout.strip().splitlines()
            keys = ['name', 'total_mb', 'used_mb', 'free_mb', 'utilization_pct', 'driver_version', 'compute_cap']
            return [dict(zip(keys, [v.strip() for v in row.split(',')])) for row in rows if row.strip()]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def machine():
    import psutil
    m = psutil.virtual_memory()
    return dict(
        ram_total_gb=round(m.total / 1024**3, 2),
        ram_used_gb=round(m.used / 1024**3, 2),
        cpu_pct=psutil.cpu_percent(interval=0.1),
        gpu=query_gpu(),
        storage=str(DATA),
    )


def inspect_motion(a):
    import numpy as np
    p = Path(a['stored_path'])
    if p.suffix.lower() == '.npz':
        with np.load(p, allow_pickle=False) as d:
            ret = {'format': 'npz', 'arrays': {k: list(d[k].shape) for k in d.files}}
            pts = next((d[k] for k in ['posed_joints', 'joints', 'joints3d', 'positions'] if k in d and d[k].ndim == 3 and d[k].shape[-1] == 3), None)
            if pts is not None:
                if pts.shape[1]==77 and 'local_rot_mats' in d.files:
                    # SOMA 77 joint indices from Kimodo skeleton/definitions.py.
                    ret.update(fps=30,parents=[-1, 0, 1, 2, 3, 4, 5, 6, 6, 6, 6, 3, 11, 12, 13, 14, 15, 16, 17, 14, 19, 20, 21, 22, 14, 24, 25, 26, 27, 14, 29, 30, 31, 32, 14, 34, 35, 36, 37, 3, 39, 40, 41, 42, 43, 44, 45, 42, 47, 48, 49, 50, 42, 52, 53, 54, 55, 42, 57, 58, 59, 60, 42, 62, 63, 64, 65, 0, 67, 68, 69, 70, 0, 72, 73, 74, 75])
                step = max(1, (len(pts)+239) // 240)
                ret['points'] = pts[::step].astype(float).round(4).tolist()
                ret['frame_stride'] = step
            return ret
    if p.suffix.lower() == '.bvh':
        lines = p.read_text(encoding='utf-8', errors='replace').splitlines()
        joints = []
        frames = 0
        frame_time = None
        for line in lines:
            v = line.strip()
            if v.startswith('ROOT ') or v.startswith('JOINT '):
                joints.append(v.split(' ', 1)[1])
            if v.startswith('Frames:'):
                frames = int(v.split(':', 1)[1].strip())
            if v.startswith('Frame Time:'):
                frame_time = float(v.split(':', 1)[1].strip())
        return dict(format='bvh', joints=joints, frames=frames, frame_time=frame_time)
    return {'format': p.suffix.lower()[1:], 'note': 'Metadata-only support for this file type'}
