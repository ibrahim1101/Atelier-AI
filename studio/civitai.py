"""LU-inspired Civitai model & LoRA browser with safe local downloader (localhost-only)."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import compatibility, core, local_models

CIVITAI_API = 'https://civitai.com/api/v1'
ALLOWED_HOSTS = {'civitai.com', 'www.civitai.com', 'cdn.civitai.com', 'b2.civitai.com'}
ALLOWED_EXTS = {'.safetensors', '.ckpt', '.pt', '.pth', '.bin', '.gguf'}
_SAFE_NAME_RE = re.compile(r'[^A-Za-z0-9._-]+')

_LOCK = threading.Lock()
_DOWNLOADS: dict[str, dict[str, Any]] = {}


def _api_key() -> str:
    return str(core.settings().get('civitai_api_key') or '').strip()


def _headers() -> dict[str, str]:
    h = {'User-Agent': "IbrahimsStudio/0.4 (local desktop client)"}
    key = _api_key()
    if key:
        h['Authorization'] = f'Bearer {key}'
    return h


def search_models(
    query: str = '',
    *,
    kind: str = 'all',
    base_model: str = '',
    sort: str = 'Most Downloaded',
    nsfw: bool = False,
    limit: int = 16,
) -> dict[str, Any]:
    """Query Civitai public REST API and annotate files with GPU VRAM fit badges."""
    params: dict[str, Any] = {
        'limit': max(1, min(30, int(limit))),
        'sort': sort if sort in {'Most Downloaded', 'Highest Rated', 'Newest'} else 'Most Downloaded',
        'nsfw': 'true' if nsfw else 'false',
    }
    if query.strip():
        params['query'] = query.strip()
    kind_low = (kind or 'all').lower()
    if kind_low in {'checkpoint', 'checkpoints'}:
        params['types'] = 'Checkpoint'
    elif kind_low in {'lora', 'loras'}:
        params['types'] = 'LORA'
    if base_model.strip():
        params['baseModels'] = base_model.strip()

    url = f'{CIVITAI_API}/models?{urllib.parse.urlencode(params)}'
    req = urllib.request.Request(url, headers=_headers(), method='GET')
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = json.loads(resp.read().decode('utf8'))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f'Civitai HTTP {e.code}: {e.reason}') from e
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as e:
        raise ConnectionError(f'Could not reach Civitai: {e}') from e

    gpus = core.query_gpu() or []
    try:
        total_vram_mb = int((gpus[0] if gpus else {}).get('total_mb', 0))
    except (ValueError, TypeError):
        total_vram_mb = 0

    items: list[dict[str, Any]] = []
    for m in raw.get('items', []):
        versions = m.get('modelVersions') or []
        if not versions:
            continue
        ver = versions[0]
        files = [f for f in (ver.get('files') or []) if Path(str(f.get('name') or '')).suffix.lower() in ALLOWED_EXTS]
        if not files:
            continue
        primary = next((f for f in files if f.get('primary')), files[0])
        size_bytes = int(float(primary.get('sizeKB') or 0) * 1024)
        imgs = ver.get('images') or []
        thumb = ''
        for im in imgs:
            if im.get('type', 'image') == 'image' and im.get('url'):
                if nsfw or str(im.get('nsfwLevel', 1)) in {'1', 'None', ''}:
                    thumb = str(im['url'])
                    break
        if not thumb and imgs and imgs[0].get('url'):
            thumb = str(imgs[0]['url'])

        m_type = str(m.get('type') or 'Checkpoint')
        target_cat = 'loras' if m_type.upper() == 'LORA' else 'checkpoints'
        sha256 = str((primary.get('hashes') or {}).get('SHA256') or '').lower()
        stats = m.get('stats') or {}
        items.append({
            'id': m.get('id'),
            'name': str(m.get('name') or 'Untitled'),
            'type': m_type,
            'target_category': target_cat,
            'base_model': str(ver.get('baseModel') or ''),
            'version_name': str(ver.get('name') or ''),
            'filename': str(primary.get('name') or ''),
            'download_url': str(primary.get('downloadUrl') or ver.get('downloadUrl') or ''),
            'size_bytes': size_bytes,
            'size_gb': round(size_bytes / (1024 ** 3), 2),
            'sha256': sha256,
            'thumbnail': thumb,
            'trained_words': list(ver.get('trainedWords') or [])[:8],
            'downloads': int(stats.get('downloadCount') or 0),
            'rating': round(float(stats.get('rating') or 0), 1),
            'nsfw': bool(m.get('nsfw')),
            'vram_tier': compatibility.vram_tier(size_bytes, total_vram_mb),
            'page_url': f"https://civitai.com/models/{m.get('id')}",
        })
    return {'items': items, 'count': len(items), 'query': query}


def _safe_filename(raw_name: str) -> str:
    base = Path(str(raw_name or '')).name
    ext = Path(base).suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise ValueError(f'Unsupported model file extension: {ext or "(none)"}')
    stem = _SAFE_NAME_RE.sub('_', Path(base).stem).strip('._-') or 'civitai_model'
    return f'{stem}{ext}'


def list_downloads() -> list[dict[str, Any]]:
    with _LOCK:
        return [dict(v) for v in sorted(_DOWNLOADS.values(), key=lambda x: x['started'], reverse=True)]


def start_download(
    download_url: str,
    filename: str,
    target_category: str = 'loras',
    expected_sha256: str = '',
) -> dict[str, Any]:
    """Download a verified Civitai model file in a background thread into Models/<category>."""
    cat = 'loras' if target_category == 'loras' else 'checkpoints'
    parsed = urllib.parse.urlparse((download_url or '').strip())
    if parsed.scheme != 'https' or not parsed.hostname or not (
        parsed.hostname in ALLOWED_HOSTS or parsed.hostname.endswith('.civitai.com')
    ):
        raise ValueError('Only HTTPS downloads from civitai.com are allowed.')

    safe_name = _safe_filename(filename)
    dest_dir = local_models.default_model_dir() / cat
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / safe_name
    part = dest_dir / f'{safe_name}.part'

    dl_id = f'{cat}:{safe_name}'
    with _LOCK:
        cur = _DOWNLOADS.get(dl_id)
        if cur and cur.get('status') == 'downloading':
            return dict(cur)
        entry: dict[str, Any] = {
            'id': dl_id,
            'filename': safe_name,
            'category': cat,
            'status': 'downloading',
            'bytes_done': 0,
            'bytes_total': 0,
            'pct': 0,
            'error': '',
            'path': str(dest),
            'started': time.time(),
        }
        _DOWNLOADS[dl_id] = entry

    def worker() -> None:
        try:
            url = download_url.strip()
            key = _api_key()
            if key and 'token=' not in url:
                sep = '&' if '?' in url else '?'
                url = f'{url}{sep}token={urllib.parse.quote(key)}'
            req = urllib.request.Request(url, headers=_headers(), method='GET')
            hasher = hashlib.sha256()
            with urllib.request.urlopen(req, timeout=60) as resp:
                total = int(resp.headers.get('Content-Length') or 0)
                with _LOCK:
                    _DOWNLOADS[dl_id]['bytes_total'] = total
                done = 0
                with part.open('wb') as out:
                    while True:
                        chunk = resp.read(1024 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                        hasher.update(chunk)
                        done += len(chunk)
                        pct = int(min(100, round(done * 100 / total))) if total > 0 else 0
                        with _LOCK:
                            _DOWNLOADS[dl_id]['bytes_done'] = done
                            _DOWNLOADS[dl_id]['pct'] = pct
            actual_sha = hasher.hexdigest().lower()
            exp = (expected_sha256 or '').strip().lower()
            if exp and actual_sha != exp:
                part.unlink(missing_ok=True)
                raise ValueError(f'SHA-256 mismatch (expected {exp[:12]}…, got {actual_sha[:12]}…)')
            part.replace(dest)
            with _LOCK:
                _DOWNLOADS[dl_id].update({'status': 'completed', 'pct': 100, 'sha256': actual_sha})
        except Exception as exc:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
            with _LOCK:
                _DOWNLOADS[dl_id].update({'status': 'failed', 'error': str(exc)[:300]})

    threading.Thread(target=worker, daemon=True, name=f'civitai-{safe_name[:24]}').start()
    return dict(entry)
