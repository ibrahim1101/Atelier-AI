"""LifeOS-Inspired Personal Intelligence: Goals, Tasks & Reusable Agent Skills (Phase B).

Kept general-purpose (never hardcoded to Slumdawg) and zero-dependency on SQLite.
"""
from __future__ import annotations

import json
import uuid
from typing import Any

from . import core


def ensure_tables() -> None:
    with core.connect() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS goals(
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL DEFAULT 'general',
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            priority INTEGER NOT NULL DEFAULT 2,
            created TEXT NOT NULL,
            updated TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tasks(
            id TEXT PRIMARY KEY,
            goal_id TEXT,
            project_id TEXT NOT NULL DEFAULT 'general',
            title TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'todo',
            verification_note TEXT NOT NULL DEFAULT '',
            created TEXT NOT NULL,
            updated TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS agent_skills(
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            version TEXT NOT NULL DEFAULT '1.0.0',
            capability TEXT NOT NULL DEFAULT 'general',
            instructions TEXT NOT NULL,
            schema TEXT NOT NULL DEFAULT '{}',
            enabled INTEGER NOT NULL DEFAULT 1,
            created TEXT NOT NULL,
            updated TEXT NOT NULL
        );
        ''')


def add_goal(title: str, *, project_id: str = 'general', description: str = '', priority: int = 2) -> dict[str, Any]:
    ensure_tables()
    gid = f'goal_{uuid.uuid4().hex[:10]}'
    ts = core.now()
    with core.connect() as c:
        c.execute(
            'INSERT INTO goals(id, project_id, title, description, status, priority, created, updated) VALUES (?,?,?,?,?,?,?,?)',
            (gid, project_id, title.strip()[:160], description[:1000], 'active', max(1, min(5, int(priority))), ts, ts),
        )
        return dict(c.execute('SELECT * FROM goals WHERE id=?', (gid,)).fetchone())


def list_goals(project_id: str | None = None) -> list[dict[str, Any]]:
    ensure_tables()
    with core.connect() as c:
        if project_id:
            rows = c.execute('SELECT * FROM goals WHERE project_id=? ORDER BY priority ASC, updated DESC', (project_id,)).fetchall()
        else:
            rows = c.execute('SELECT * FROM goals ORDER BY priority ASC, updated DESC').fetchall()
    return [dict(r) for r in rows]


def add_task(title: str, *, project_id: str = 'general', goal_id: str | None = None) -> dict[str, Any]:
    ensure_tables()
    tid = f'task_{uuid.uuid4().hex[:10]}'
    ts = core.now()
    with core.connect() as c:
        c.execute(
            'INSERT INTO tasks(id, goal_id, project_id, title, status, created, updated) VALUES (?,?,?,?,?,?,?)',
            (tid, goal_id, project_id, title.strip()[:200], 'todo', ts, ts),
        )
        return dict(c.execute('SELECT * FROM tasks WHERE id=?', (tid,)).fetchone())


def list_tasks(project_id: str | None = None, goal_id: str | None = None) -> list[dict[str, Any]]:
    ensure_tables()
    clauses, args = [], []
    if project_id:
        clauses.append('project_id=?')
        args.append(project_id)
    if goal_id:
        clauses.append('goal_id=?')
        args.append(goal_id)
    where = ('WHERE ' + ' AND '.join(clauses)) if clauses else ''
    with core.connect() as c:
        rows = c.execute(f'SELECT * FROM tasks {where} ORDER BY updated DESC', args).fetchall()
    return [dict(r) for r in rows]


def register_skill(name: str, instructions: str, *, version: str = '1.0.0', capability: str = 'general', schema: dict[str, Any] | None = None) -> dict[str, Any]:
    ensure_tables()
    sid = f'skill_{uuid.uuid4().hex[:10]}'
    ts = core.now()
    with core.connect() as c:
        c.execute(
            'INSERT INTO agent_skills(id, name, version, capability, instructions, schema, enabled, created, updated) VALUES (?,?,?,?,?,?,1,?,?)',
            (sid, name.strip()[:120], version, capability, instructions[:8000], json.dumps(schema or {}), ts, ts),
        )
        d = dict(c.execute('SELECT * FROM agent_skills WHERE id=?', (sid,)).fetchone())
    d['schema'] = json.loads(d['schema'])
    d['enabled'] = bool(d['enabled'])
    return d


def list_skills(capability: str | None = None) -> list[dict[str, Any]]:
    ensure_tables()
    with core.connect() as c:
        if capability:
            rows = c.execute('SELECT * FROM agent_skills WHERE capability=? AND enabled=1 ORDER BY name', (capability,)).fetchall()
        else:
            rows = c.execute('SELECT * FROM agent_skills ORDER BY name').fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d['schema'] = json.loads(d['schema'])
        except Exception:
            d['schema'] = {}
        d['enabled'] = bool(d['enabled'])
        out.append(d)
    return out
