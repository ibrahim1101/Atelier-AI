"""General-Purpose Project Workspaces for Atelier AI (M1).

Keeps Project Slumdawg as just ONE workspace inside a platform designed for any
creative, software, research, cinematic, or personal AI project.
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any

from . import core

PROJECT_KINDS = {'general', 'game', 'film', 'software', 'research', 'content'}


def ensure_tables() -> None:
    with core.connect() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS projects(
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'general',
            description TEXT NOT NULL DEFAULT '',
            settings TEXT NOT NULL DEFAULT '{}',
            workflow_ids TEXT NOT NULL DEFAULT '[]',
            reference_asset_ids TEXT NOT NULL DEFAULT '[]',
            created TEXT NOT NULL,
            updated TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS project_assets(
            project_id TEXT NOT NULL,
            asset_id TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'generated',
            added TEXT NOT NULL,
            PRIMARY KEY (project_id, asset_id)
        );
        ''')
        if c.execute('SELECT COUNT(*) AS n FROM projects').fetchone()['n'] == 0:
            ts = core.now()
            c.executemany(
                'INSERT OR IGNORE INTO projects(id, name, kind, description, settings, workflow_ids, reference_asset_ids, created, updated) VALUES (?,?,?,?,?,?,?,?,?)',
                [
                    ('general', 'General Workspace', 'general', 'Default personal AI workspace for everyday chat, images, audio, and experiments.', json.dumps({'profile': 'production'}), '[]', '[]', ts, ts),
                    ('slumdawg', 'Project Slumdawg', 'game', 'Unreal Engine 5 game development workspace (concept art, reference video, motion, OST/SFX).', json.dumps({'profile': 'production', 'unreal_destination': '/Game/Slumdawg'}), '[]', '[]', ts, ts),
                ],
            )


def _row_to_project(r: Any) -> dict[str, Any]:
    d = dict(r)
    for k in ('settings', 'workflow_ids', 'reference_asset_ids'):
        try:
            d[k] = json.loads(d[k])
        except Exception:
            d[k] = {} if k == 'settings' else []
    return d


def list_projects() -> list[dict[str, Any]]:
    ensure_tables()
    with core.connect() as c:
        rows = c.execute('SELECT * FROM projects ORDER BY updated DESC').fetchall()
    return [_row_to_project(r) for r in rows]


def get_project(pid: str) -> dict[str, Any] | None:
    ensure_tables()
    with core.connect() as c:
        r = c.execute('SELECT * FROM projects WHERE id=?', (pid,)).fetchone()
        if not r:
            return None
        assets = c.execute('SELECT asset_id, role, added FROM project_assets WHERE project_id=? ORDER BY added DESC', (pid,)).fetchall()
    p = _row_to_project(r)
    p['assets'] = [dict(a) for a in assets]
    return p


def create_project(
    name: str,
    *,
    kind: str = 'general',
    description: str = '',
    settings: dict[str, Any] | None = None,
    workflow_ids: list[str] | None = None,
    reference_asset_ids: list[str] | None = None,
    project_id: str | None = None,
) -> dict[str, Any]:
    ensure_tables()
    clean_name = (name or '').strip()[:120]
    if not clean_name:
        raise ValueError('Project name is required')
    pid = re.sub(r'[^a-z0-9_-]+', '_', (project_id or clean_name).lower()).strip('_')[:48] or f'proj_{uuid.uuid4().hex[:8]}'
    pkind = kind if kind in PROJECT_KINDS else 'general'
    ts = core.now()
    with core.connect() as c:
        if c.execute('SELECT 1 FROM projects WHERE id=?', (pid,)).fetchone():
            pid = f'{pid}_{uuid.uuid4().hex[:4]}'
        c.execute(
            'INSERT INTO projects(id, name, kind, description, settings, workflow_ids, reference_asset_ids, created, updated) VALUES (?,?,?,?,?,?,?,?,?)',
            (pid, clean_name, pkind, description[:1000], json.dumps(settings or {}), json.dumps(workflow_ids or []), json.dumps(reference_asset_ids or []), ts, ts),
        )
    return get_project(pid)  # type: ignore[return-value]


def update_project(pid: str, patch: dict[str, Any]) -> dict[str, Any] | None:
    ensure_tables()
    fields: dict[str, Any] = {}
    if 'name' in patch and str(patch['name']).strip():
        fields['name'] = str(patch['name']).strip()[:120]
    if 'kind' in patch and patch['kind'] in PROJECT_KINDS:
        fields['kind'] = patch['kind']
    if 'description' in patch:
        fields['description'] = str(patch['description'] or '')[:1000]
    for k in ('settings', 'workflow_ids', 'reference_asset_ids'):
        if k in patch and isinstance(patch[k], (dict, list)):
            fields[k] = json.dumps(patch[k])
    if not fields:
        return get_project(pid)
    fields['updated'] = core.now()
    with core.connect() as c:
        c.execute('UPDATE projects SET ' + ','.join(f'{k}=?' for k in fields) + ' WHERE id=?', (*fields.values(), pid))
    return get_project(pid)


def link_asset(pid: str, asset_id: str, role: str = 'generated') -> dict[str, Any]:
    ensure_tables()
    if not get_project(pid):
        raise LookupError('Project not found')
    with core.connect() as c:
        c.execute(
            'INSERT OR REPLACE INTO project_assets(project_id, asset_id, role, added) VALUES (?,?,?,?)',
            (pid, asset_id, role[:40], core.now()),
        )
        c.execute('UPDATE projects SET updated=? WHERE id=?', (core.now(), pid))
    return get_project(pid)  # type: ignore[return-value]


def delete_project(pid: str) -> bool:
    if pid == 'general':
        raise ValueError('Cannot delete the default General Workspace')
    ensure_tables()
    with core.connect() as c:
        c.execute('DELETE FROM project_assets WHERE project_id=?', (pid,))
        cur = c.execute('DELETE FROM projects WHERE id=?', (pid,))
        return cur.rowcount > 0
