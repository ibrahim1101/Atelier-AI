"""Versioned Plugin Manifest & Failure-Isolated Adapter System (M1).

Guarantees:
  - Broken, missing, or incompatible optional plugins NEVER prevent Studio from starting.
  - Explicit permission scopes (default-deny for shell, network, filesystem_write, external_account).
  - Manifest validation, API compatibility range checks, health checks, and rollback snapshots.
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Any

from . import core

PLUGIN_API_VERSION = '1.0'
PLUGIN_ID_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{1,62}$')
SEMVER_RE = re.compile(r'^(\d+)\.(\d+)(?:\.(\d+))?')

PERMISSION_SCOPES = {
    'none',
    'filesystem_read',
    'filesystem_write',
    'network',
    'shell',
    'gpu',
    'external_account',
    'unreal_project_modify',
}
HIGH_RISK_PERMISSIONS = {'shell', 'filesystem_write', 'network', 'external_account', 'unreal_project_modify'}
VALID_RUNTIMES = {'python', 'cli', 'rest', 'local_server', 'mcp', 'node', 'rust', 'docker', 'remote'}

REQUIRED_FIELDS = ('id', 'name', 'version', 'api_version', 'capabilities', 'runtime')


def plugins_root() -> Path:
    p = core.ROOT / 'plugins'
    p.mkdir(parents=True, exist_ok=True)
    return p


def ensure_tables() -> None:
    with core.connect() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS plugins(
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            version TEXT NOT NULL,
            api_version TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 0,
            approved_permissions TEXT NOT NULL DEFAULT '[]',
            manifest TEXT NOT NULL,
            previous_manifest TEXT,
            status TEXT NOT NULL DEFAULT 'discovered',
            last_error TEXT,
            updated TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS plugin_history(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plugin_id TEXT NOT NULL,
            version TEXT NOT NULL,
            manifest TEXT NOT NULL,
            reason TEXT NOT NULL,
            created TEXT NOT NULL
        );
        ''')


def _parse_major(ver: str) -> tuple[int, int] | None:
    m = SEMVER_RE.match(str(ver or '').strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def validate_manifest(manifest: Any) -> dict[str, Any]:
    """Validate plugin manifest schema, API compatibility, and permission scopes."""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(manifest, dict):
        return {'valid': False, 'errors': ['Manifest must be a JSON object'], 'warnings': []}

    for field in REQUIRED_FIELDS:
        if field not in manifest or manifest[field] in (None, '', []):
            errors.append(f'Missing required field: {field}')

    pid = str(manifest.get('id') or '')
    if pid and not PLUGIN_ID_RE.match(pid):
        errors.append('id must be lowercase alphanumeric/hyphen/underscore (2–63 chars)')

    runtime = str(manifest.get('runtime') or '')
    if runtime and runtime not in VALID_RUNTIMES:
        errors.append(f'Unsupported runtime "{runtime}". Allowed: {sorted(VALID_RUNTIMES)}')

    host_ver = _parse_major(PLUGIN_API_VERSION)
    plug_api = _parse_major(str(manifest.get('api_version') or ''))
    if not plug_api:
        errors.append(f'Invalid api_version "{manifest.get("api_version")}"')
    elif host_ver and plug_api[0] != host_ver[0]:
        errors.append(f'Incompatible plugin api_version {manifest.get("api_version")} (Studio supports {PLUGIN_API_VERSION})')

    caps = manifest.get('capabilities')
    if not isinstance(caps, list) or not all(isinstance(x, str) and x.strip() for x in caps):
        errors.append('capabilities must be a non-empty list of strings')

    perms = manifest.get('permissions', [])
    if not isinstance(perms, list):
        errors.append('permissions must be a list of scope strings')
    else:
        unknown = [p for p in perms if p not in PERMISSION_SCOPES]
        if unknown:
            errors.append(f'Unknown permission scopes: {unknown}')
        risky = [p for p in perms if p in HIGH_RISK_PERMISSIONS]
        if risky:
            warnings.append(f'Requires explicit user permission approval for: {risky}')

    return {'valid': len(errors) == 0, 'errors': errors, 'warnings': warnings}


def check_permission(plugin_id: str, scope: str) -> bool:
    """Default-deny permission check for plugins before executing privileged actions."""
    ensure_tables()
    if scope not in PERMISSION_SCOPES:
        return False
    with core.connect() as c:
        r = c.execute('SELECT enabled, approved_permissions, manifest FROM plugins WHERE id=?', (plugin_id,)).fetchone()
    if not r or not r['enabled']:
        return False
    try:
        manifest = json.loads(r['manifest'])
        approved = set(json.loads(r['approved_permissions'] or '[]'))
    except Exception:
        return False
    declared = set(manifest.get('permissions') or [])
    if scope not in declared:
        return False
    if scope in HIGH_RISK_PERMISSIONS:
        return scope in approved
    return True


def discover_and_sync(root: Path | None = None) -> list[dict[str, Any]]:
    """Safely scan plugins/ directory; malformed plugins are isolated and never crash Studio."""
    ensure_tables()
    base = root if root is not None else plugins_root()
    if not base.is_dir():
        return list_plugins()

    for sub in sorted(base.iterdir()):
        if not sub.is_dir():
            continue
        mf_path = sub / 'manifest.json'
        if not mf_path.is_file():
            continue
        pid_fallback = sub.name.lower()[:60]
        try:
            manifest = json.loads(mf_path.read_text(encoding='utf8'))
        except Exception as exc:
            _upsert_plugin(pid_fallback, pid_fallback, '0.0.0', '0.0', {}, 'error', f'Invalid manifest.json: {exc}', preserve_prev=True)
            continue

        chk = validate_manifest(manifest)
        pid = str(manifest.get('id') or pid_fallback)
        name = str(manifest.get('name') or pid)
        ver = str(manifest.get('version') or '0.0.0')
        api_ver = str(manifest.get('api_version') or '0.0')
        if not chk['valid']:
            _upsert_plugin(pid, name, ver, api_ver, manifest, 'error', '; '.join(chk['errors']), preserve_prev=True)
            continue
        _upsert_plugin(pid, name, ver, api_ver, manifest, 'discovered', None, preserve_prev=True)

    return list_plugins()


def _upsert_plugin(
    pid: str,
    name: str,
    version: str,
    api_version: str,
    manifest: dict[str, Any],
    status: str,
    error: str | None,
    *,
    preserve_prev: bool = True,
) -> None:
    ts = core.now()
    mjson = json.dumps(manifest)
    with core.connect() as c:
        existing = c.execute('SELECT manifest, version, enabled, approved_permissions, status FROM plugins WHERE id=?', (pid,)).fetchone()
        if existing:
            prev_manifest = existing['manifest'] if (preserve_prev and existing['manifest'] != mjson) else None
            if prev_manifest:
                c.execute(
                    'INSERT INTO plugin_history(plugin_id, version, manifest, reason, created) VALUES (?,?,?,?,?)',
                    (pid, existing['version'], existing['manifest'], f'before_update_to_{version}', ts),
                )
            new_status = status if status == 'error' else ('enabled' if existing['enabled'] else 'disabled')
            c.execute(
                '''UPDATE plugins SET name=?, version=?, api_version=?, manifest=?,
                   previous_manifest=COALESCE(?, previous_manifest), status=?, last_error=?, updated=?
                   WHERE id=?''',
                (name, version, api_version, mjson, prev_manifest, new_status, error, ts, pid),
            )
        else:
            c.execute(
                '''INSERT INTO plugins(id, name, version, api_version, enabled, approved_permissions, manifest, status, last_error, updated)
                   VALUES (?,?,?,?,0,'[]',?,?,?,?)''',
                (pid, name, version, api_version, mjson, status, error, ts),
            )


def register_manifest(manifest: dict[str, Any], *, reason: str = 'manual_register') -> dict[str, Any]:
    """Validate and register/update a plugin manifest while keeping a rollback snapshot."""
    ensure_tables()
    chk = validate_manifest(manifest)
    if not chk['valid']:
        raise ValueError('Invalid plugin manifest: ' + '; '.join(chk['errors']))
    pid = manifest['id']
    _upsert_plugin(pid, manifest['name'], manifest['version'], manifest['api_version'], manifest, 'discovered', None, preserve_prev=True)
    with core.connect() as c:
        c.execute(
            'INSERT INTO plugin_history(plugin_id, version, manifest, reason, created) VALUES (?,?,?,?,?)',
            (pid, manifest['version'], json.dumps(manifest), reason, core.now()),
        )
    return get_plugin(pid)  # type: ignore[return-value]


def list_plugins() -> list[dict[str, Any]]:
    ensure_tables()
    with core.connect() as c:
        rows = c.execute('SELECT * FROM plugins ORDER BY name ASC').fetchall()
    return [_row_to_plugin(r) for r in rows]


def get_plugin(pid: str) -> dict[str, Any] | None:
    ensure_tables()
    with core.connect() as c:
        r = c.execute('SELECT * FROM plugins WHERE id=?', (pid,)).fetchone()
    return _row_to_plugin(r) if r else None


def _row_to_plugin(r: Any) -> dict[str, Any]:
    d = dict(r)
    d['enabled'] = bool(d['enabled'])
    for k in ('approved_permissions', 'manifest', 'previous_manifest'):
        if d.get(k):
            try:
                d[k] = json.loads(d[k])
            except Exception:
                pass
    d['has_rollback'] = bool(d.get('previous_manifest'))
    return d


def set_enabled(pid: str, enabled: bool, *, approved_permissions: list[str] | None = None) -> dict[str, Any]:
    ensure_tables()
    p = get_plugin(pid)
    if not p:
        raise LookupError(f'Plugin "{pid}" not found')
    if enabled:
        chk = validate_manifest(p['manifest'])
        if not chk['valid']:
            raise ValueError('Cannot enable invalid plugin: ' + '; '.join(chk['errors']))
        declared_risky = [x for x in (p['manifest'].get('permissions') or []) if x in HIGH_RISK_PERMISSIONS]
        approved = list(approved_permissions if approved_permissions is not None else p.get('approved_permissions') or [])
        unapproved = [x for x in declared_risky if x not in approved]
        if unapproved:
            raise PermissionError(f'Plugin "{pid}" requires explicit approval for permissions: {unapproved}')
        with core.connect() as c:
            c.execute(
                'UPDATE plugins SET enabled=1, approved_permissions=?, status=?, last_error=NULL, updated=? WHERE id=?',
                (json.dumps(approved), 'enabled', core.now(), pid),
            )
    else:
        with core.connect() as c:
            c.execute('UPDATE plugins SET enabled=0, status=?, updated=? WHERE id=?', ('disabled', core.now(), pid))
    return get_plugin(pid)  # type: ignore[return-value]


def rollback_plugin(pid: str) -> dict[str, Any]:
    """Restore a plugin's previous validated manifest version."""
    ensure_tables()
    with core.connect() as c:
        r = c.execute('SELECT previous_manifest, manifest FROM plugins WHERE id=?', (pid,)).fetchone()
        if not r or not r['previous_manifest']:
            raise ValueError(f'No rollback snapshot available for plugin "{pid}"')
        prev = json.loads(r['previous_manifest'])
        c.execute(
            'UPDATE plugins SET name=?, version=?, api_version=?, manifest=?, previous_manifest=?, status=?, last_error=NULL, updated=? WHERE id=?',
            (prev['name'], prev['version'], prev['api_version'], json.dumps(prev), r['manifest'], 'disabled', core.now(), pid),
        )
        c.execute(
            'INSERT INTO plugin_history(plugin_id, version, manifest, reason, created) VALUES (?,?,?,?,?)',
            (pid, prev['version'], json.dumps(prev), 'rollback', core.now()),
        )
    return get_plugin(pid)  # type: ignore[return-value]


def health_check(pid: str) -> dict[str, Any]:
    """Execute a plugin's declared health check inside a safe try/except boundary."""
    p = get_plugin(pid)
    if not p:
        raise LookupError(f'Plugin "{pid}" not found')
    hc = p['manifest'].get('health_check') or {}
    entry = hc.get('entry') or p['manifest'].get('entry')
    if not entry:
        return {'ok': True, 'plugin_id': pid, 'status': p['status'], 'detail': 'Manifest valid (no executable health hook).'}
    adapter_file = plugins_root() / pid / entry
    if not adapter_file.resolve().is_relative_to((plugins_root() / pid).resolve()) or not adapter_file.is_file():
        return {'ok': False, 'plugin_id': pid, 'error': f'Entry script missing or outside plugin directory: {entry}'}
    try:
        spec = importlib.util.spec_from_file_location(f'studio_plugin_{pid}', adapter_file)
        if not spec or not spec.loader:
            raise RuntimeError('Unable to load Python module spec')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        fn = getattr(mod, 'health_check', None)
        res = fn() if callable(fn) else {'ok': True, 'detail': 'Loaded OK'}
        return {'ok': bool(res.get('ok', True)), 'plugin_id': pid, 'result': res}
    except Exception as exc:
        with core.connect() as c:
            c.execute('UPDATE plugins SET status=?, last_error=?, updated=? WHERE id=?', ('error', str(exc), core.now(), pid))
        return {'ok': False, 'plugin_id': pid, 'error': str(exc)}


def quarantine_plugin(pid: str, reason: str) -> dict[str, Any]:
    """Isolate a failing/untrusted plugin so it cannot execute or affect Studio."""
    ensure_tables()
    with core.connect() as c:
        c.execute('UPDATE plugins SET enabled=0, status=?, last_error=?, updated=? WHERE id=?', ('quarantined', reason[:500], core.now(), pid))
        r = c.execute('SELECT * FROM plugins WHERE id=?', (pid,)).fetchone()
        if not r:
            raise LookupError(f'Plugin "{pid}" not found')
        c.execute(
            'INSERT INTO plugin_history(plugin_id, version, manifest, reason, created) VALUES (?,?,?,?,?)',
            (pid, r['version'], r['manifest'], f'quarantined:{reason[:80]}', core.now()),
        )
    return get_plugin(pid)  # type: ignore[return-value]


def plugin_history(pid: str) -> list[dict[str, Any]]:
    ensure_tables()
    with core.connect() as c:
        rows = c.execute('SELECT id, plugin_id, version, reason, created FROM plugin_history WHERE plugin_id=? ORDER BY id DESC LIMIT 30', (pid,)).fetchall()
    return [dict(r) for r in rows]


def remove_plugin(pid: str) -> bool:
    """Safely unregister a plugin record without deleting user-generated assets."""
    if pid == 'example_echo':
        raise ValueError('Cannot remove bundled example_echo template plugin')
    ensure_tables()
    with core.connect() as c:
        c.execute('DELETE FROM plugin_history WHERE plugin_id=?', (pid,))
        cur = c.execute('DELETE FROM plugins WHERE id=?', (pid,))
        return cur.rowcount > 0


def plan_install(manifest: dict[str, Any]) -> dict[str, Any]:
    """Preview compatibility, isolation, permissions & storage before activating a plugin."""
    chk = validate_manifest(manifest)
    res = manifest.get('resource_estimates') or {}
    perms = manifest.get('permissions') or []
    risky = [p for p in perms if p in HIGH_RISK_PERMISSIONS]
    return {
        'valid': chk['valid'],
        'errors': chk['errors'],
        'warnings': chk['warnings'],
        'plugin_id': manifest.get('id'),
        'version': manifest.get('version'),
        'runtime': manifest.get('runtime'),
        'isolation': manifest.get('isolation') or 'isolated-process-recommended',
        'requires_approval': bool(risky),
        'high_risk_permissions': risky,
        'dependencies': manifest.get('dependencies') or [],
        'storage_mb_est': res.get('disk_mb', 0),
        'vram_gb_est': res.get('vram_gb', 0),
        'ram_gb_est': res.get('ram_gb', 0),
    }
