"""Asset storage audit & safe maintenance cleaner.

Detects broken/missing file records and duplicate SHA-256 hashes without ever
deleting user files outside the app's control.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from . import core


def audit_assets() -> dict[str, Any]:
    items = core.asset_list('', None, None)
    missing: list[dict[str, Any]] = []
    by_hash: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for a in items:
        p = Path(str(a.get('stored_path') or ''))
        if not p.is_file():
            missing.append({'id': a['id'], 'name': a['name'], 'path': str(p)})
            continue
        sha = str(a.get('sha256') or '').strip()
        if sha:
            by_hash[sha].append({'id': a['id'], 'name': a['name'], 'bytes': int(a.get('bytes') or 0)})

    duplicates: list[dict[str, Any]] = []
    reclaim_bytes = 0
    for sha, group in by_hash.items():
        if len(group) > 1:
            sz = group[0]['bytes']
            reclaim_bytes += sz * (len(group) - 1)
            duplicates.append({
                'sha256': sha[:16],
                'count': len(group),
                'bytes_each': sz,
                'items': group,
            })

    return {
        'total': len(items),
        'missing_count': len(missing),
        'missing': missing[:100],
        'duplicate_groups': len(duplicates),
        'reclaim_mb': round(reclaim_bytes / (1024 ** 2), 2),
        'duplicates': duplicates[:50],
    }


def clean_missing() -> dict[str, Any]:
    report = audit_assets()
    removed: list[str] = []
    for m in report['missing']:
        if core.delete_asset(m['id']):
            removed.append(m['id'])
    return {'ok': True, 'removed_count': len(removed), 'removed': removed}


def purge_stale_handoffs(max_age_days: int = 14) -> dict[str, Any]:
    """Delete handoff folders older than max_age_days safely inside data/handoffs/."""
    import shutil, time
    from . import app_bridge
    root = app_bridge.HANDOFF_DIR.resolve()
    if not root.is_dir():
        return {'ok': True, 'removed_count': 0}
    cutoff = time.time() - max(1, int(max_age_days)) * 86400
    removed = 0
    for d in list(root.iterdir()):
        try:
            rd = d.resolve()
            if rd.is_dir() and rd.is_relative_to(root) and rd.stat().st_mtime < cutoff:
                shutil.rmtree(rd)
                removed += 1
        except Exception:
            continue
    return {'ok': True, 'removed_count': removed}


def describe_and_tag_asset(aid: str) -> dict[str, Any]:
    """Auto-caption and generate searchable tags for an image using local Ollama VL model."""
    import base64, json, re, urllib.request
    from . import ollama
    a = core.find_asset(aid)
    if not a:
        raise KeyError('Asset not found')
    p = Path(str(a.get('stored_path') or ''))
    if not p.is_file() or p.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp'}:
        raise ValueError('Auto-tagging supports existing PNG/JPG/WEBP images only.')
    ol = ollama.list_models(timeout=2.0)
    names = [str(m.get('name') or '') for m in (ol.get('models') or [])]
    vl_model = next((n for n in names if 'vl' in n.lower() or 'vision' in n.lower() or 'llava' in n.lower() or 'gemma3' in n.lower()), '')
    if not vl_model:
        raise RuntimeError('No local vision model found in Ollama (install qwen3-vl:8b-instruct).')
    b64 = base64.b64encode(p.read_bytes()).decode('ascii')
    base = str(core.settings().get('ollama_url') or 'http://127.0.0.1:11434').rstrip('/')
    payload = json.dumps({
        'model': vl_model,
        'stream': False,
        'messages': [{
            'role': 'user',
            'content': 'Describe this image in 1 concise sentence, then list 6 short lowercase tags separated by commas. Format strictly as:\nCAPTION: ...\nTAGS: tag1, tag2, tag3, tag4, tag5, tag6',
            'images': [b64],
        }],
        'options': {'temperature': 0.2},
    }).encode('utf-8')
    req = urllib.request.Request(f'{base}/api/chat', data=payload, headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(req, timeout=90.0) as resp:
        raw = json.loads(resp.read().decode('utf-8')).get('message', {}).get('content', '')
    cap_m = re.search(r'CAPTION:\s*(.+)', raw, re.I)
    tag_m = re.search(r'TAGS:\s*(.+)', raw, re.I)
    caption = cap_m.group(1).strip()[:280] if cap_m else raw.strip().splitlines()[0][:280]
    new_tags = [t.strip().lower()[:28] for t in (tag_m.group(1).split(',') if tag_m else []) if t.strip()][:8]
    existing_tags = []
    try:
        existing_tags = json.loads(a.get('tags') or '[]')
    except Exception:
        pass
    merged_tags = list(dict.fromkeys([*existing_tags, *new_tags]))[:16]
    meta = {}
    try:
        meta = json.loads(a.get('metadata') or '{}')
    except Exception:
        pass
    meta['ai_caption'] = caption
    meta['ai_caption_model'] = vl_model
    updated = core.amend_asset(aid, {'tags': merged_tags, 'metadata': meta})
    return {'ok': True, 'model': vl_model, 'caption': caption, 'tags': merged_tags, 'asset': updated}
