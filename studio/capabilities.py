"""Capability-Based Router for Atelier AI (M1).

Routes user requests by **capability** (not hardcoded model names), merging:
  - Built-in adapters from `studio/adapters.py`
  - Enabled third-party/example plugins from `studio/plugins.py`

Ranks compatible providers using:
  - Readiness & live hardware headroom (VRAM + system RAM!)
  - Profile (`draft` / `balanced` / `production` / `max`)
  - Project preferences
  - Measured historical success / execution metrics
  - License suitability
"""
from __future__ import annotations

import json
from typing import Any

from . import adapters, core, local_models, plugins

CAPABILITY_MAP = {
    'text_reasoning': ('reasoning',),
    'vision_understanding': ('vision', 'reasoning'),
    'image_generation': ('image',),
    'image_editing': ('image_edit', 'image'),
    'character_consistency': ('image',),
    'video_generation': ('video',),
    'video_editing': ('video_post',),
    'camera_control': ('camera_control', 'video'),
    'text_to_speech': ('voice',),
    'music_generation': ('music',),
    'sound_effects': ('sfx', 'music'),
    'transcription': ('transcription',),
    'image_to_3d': ('3d',),
    'procedural_3d': ('procedural_3d',),
    'rigging': ('rigging', 'animation'),
    'animation': ('animation',),
    'video_post': ('video_post',),
    'document_extraction': ('document',),
    'browser_automation': ('browser',),
    'software_development': ('code', 'reasoning'),
}


def ensure_tables() -> None:
    with core.connect() as c:
        c.execute('''
        CREATE TABLE IF NOT EXISTS execution_stats(
            provider_id TEXT NOT NULL,
            capability TEXT NOT NULL,
            success_count INTEGER NOT NULL DEFAULT 0,
            failure_count INTEGER NOT NULL DEFAULT 0,
            avg_elapsed_s REAL NOT NULL DEFAULT 0.0,
            peak_vram_mb INTEGER NOT NULL DEFAULT 0,
            peak_ram_gb REAL NOT NULL DEFAULT 0.0,
            updated TEXT NOT NULL,
            PRIMARY KEY (provider_id, capability)
        )
        ''')


def record_outcome(
    provider_id: str,
    capability: str,
    *,
    ok: bool,
    elapsed_s: float = 0.0,
    peak_vram_mb: int = 0,
    peak_ram_gb: float = 0.0,
) -> None:
    """Persist real measured execution stats to improve future capability scheduling."""
    ensure_tables()
    with core.connect() as c:
        r = c.execute(
            'SELECT success_count, failure_count, avg_elapsed_s, peak_vram_mb, peak_ram_gb FROM execution_stats WHERE provider_id=? AND capability=?',
            (provider_id, capability),
        ).fetchone()
        if r:
            sc = r['success_count'] + (1 if ok else 0)
            fc = r['failure_count'] + (0 if ok else 1)
            n = sc + fc
            avg = ((r['avg_elapsed_s'] * (n - 1)) + float(elapsed_s)) / max(1, n)
            pv = max(int(r['peak_vram_mb']), int(peak_vram_mb))
            pr = max(float(r['peak_ram_gb']), float(peak_ram_gb))
            c.execute(
                'UPDATE execution_stats SET success_count=?, failure_count=?, avg_elapsed_s=?, peak_vram_mb=?, peak_ram_gb=?, updated=? WHERE provider_id=? AND capability=?',
                (sc, fc, round(avg, 2), pv, round(pr, 2), core.now(), provider_id, capability),
            )
        else:
            c.execute(
                'INSERT INTO execution_stats(provider_id, capability, success_count, failure_count, avg_elapsed_s, peak_vram_mb, peak_ram_gb, updated) VALUES (?,?,?,?,?,?,?,?)',
                (provider_id, capability, 1 if ok else 0, 0 if ok else 1, round(float(elapsed_s), 2), int(peak_vram_mb), round(float(peak_ram_gb), 2), core.now()),
            )


def _stats_map() -> dict[tuple[str, str], dict[str, Any]]:
    ensure_tables()
    with core.connect() as c:
        rows = c.execute('SELECT * FROM execution_stats').fetchall()
    return {(r['provider_id'], r['capability']): dict(r) for r in rows}


def list_capabilities(*, check_live: bool = False) -> dict[str, list[dict[str, Any]]]:
    """Return every registered capability mapped to its compatible built-in & plugin providers."""
    scan = local_models.scan()
    built_ins = adapters.audit_engines(scan=scan, check_live=check_live)
    plugs = [p for p in plugins.list_plugins() if p.get('enabled')]
    stats = _stats_map()

    out: dict[str, list[dict[str, Any]]] = {k: [] for k in CAPABILITY_MAP}

    for ad in built_ins:
        cat = ad['category']
        for cap, cats in CAPABILITY_MAP.items():
            if cat in cats:
                st = stats.get((ad['id'], cap), {})
                out[cap].append({
                    'provider_id': ad['id'],
                    'source': 'builtin',
                    'name': ad['name'],
                    'ready': bool(ad['ready']),
                    'vram_gb': float(ad['vram_gb']),
                    'ram_gb_est': float(st.get('peak_ram_gb') or max(1.0, ad['vram_gb'] * 0.4)),
                    'commercial_ok': ad['commercial_ok'],
                    'license': ad['license'],
                    'fallbacks': ad['fallbacks'],
                    'measured_avg_s': st.get('avg_elapsed_s'),
                    'success_rate': (st['success_count'] / (st['success_count'] + st['failure_count'])) if st and (st['success_count'] + st['failure_count']) else None,
                })

    for pl in plugs:
        mf = pl['manifest']
        res = mf.get('resource_estimates') or {}
        for cap in (mf.get('capabilities') or []):
            out.setdefault(cap, []).append({
                'provider_id': f"plugin:{pl['id']}",
                'source': 'plugin',
                'name': mf['name'],
                'ready': pl['status'] == 'enabled',
                'vram_gb': float(res.get('vram_gb', 0.0)),
                'ram_gb_est': float(res.get('ram_gb', 0.5)),
                'commercial_ok': str(mf.get('commercial_ok', 'review')),
                'license': str(mf.get('license', 'unspecified')),
                'fallbacks': [],
                'measured_avg_s': None,
                'success_rate': None,
            })
    return out


def validate_params(capability: str, params: dict[str, Any], schema: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate parameters against a provider's declared JSON-like schema (rejects invented flags)."""
    if not isinstance(params, dict):
        raise ValueError('Capability params must be a JSON object')
    if not schema:
        return params
    allowed = set(schema.keys())
    unknown = sorted(k for k in params if k not in allowed)
    if unknown:
        raise ValueError(f'Unsupported parameter(s) for {capability}: {unknown}')
    for key, spec in schema.items():
        if key not in params:
            if spec.get('required'):
                raise ValueError(f'Missing required parameter "{key}" for {capability}')
            continue
        val = params[key]
        typ = spec.get('type')
        if typ == 'int' and not isinstance(val, int):
            raise ValueError(f'Parameter "{key}" must be int')
        if typ == 'float' and not isinstance(val, (int, float)):
            raise ValueError(f'Parameter "{key}" must be float')
        if typ == 'string' and not isinstance(val, str):
            raise ValueError(f'Parameter "{key}" must be string')
        if typ == 'bool' and not isinstance(val, bool):
            raise ValueError(f'Parameter "{key}" must be bool')
        if 'min' in spec and isinstance(val, (int, float)) and val < spec['min']:
            raise ValueError(f'Parameter "{key}" must be >= {spec["min"]}')
        if 'max' in spec and isinstance(val, (int, float)) and val > spec['max']:
            raise ValueError(f'Parameter "{key}" must be <= {spec["max"]}')
    return params


def route(
    capability: str,
    *,
    profile: str = 'production',
    preferred_provider: str | None = None,
    free_vram_gb: float | None = None,
    free_ram_gb: float | None = None,
    commercial_only: bool = False,
) -> dict[str, Any] | None:
    """Select the highest-ranked ready provider matching hardware, RAM, license, and preference."""
    caps = list_capabilities(check_live=False)
    candidates = caps.get(capability, [])
    if not candidates:
        return None

    prof = adapters.normalize_profile(profile)
    scored: list[tuple[float, dict[str, Any]]] = []
    for c in candidates:
        if not c['ready']:
            continue
        if commercial_only and c['commercial_ok'] == 'no':
            continue
        score = 100.0
        if preferred_provider and c['provider_id'] == preferred_provider:
            score += 50.0
        if free_vram_gb is not None and c['vram_gb'] > free_vram_gb:
            score -= 40.0
        if free_ram_gb is not None and c['ram_gb_est'] > free_ram_gb:
            score -= 30.0
        if prof == 'draft':
            score += max(0.0, 16.0 - c['vram_gb']) * 1.5
        elif prof == 'max':
            score += c['vram_gb'] * 0.6
        if c['commercial_ok'] == 'yes':
            score += 8.0
        if c['success_rate'] is not None:
            score += (c['success_rate'] - 0.5) * 20.0
        scored.append((score, c))

    if not scored:
        return None
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[0][1]
