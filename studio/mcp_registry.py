"""General-Purpose Studio-Managed MCP Server Registry (M5).

Manages independent MCP server definitions, permissions, health checks, start/stop
lifecycle, and tool schemas without coupling Studio core to any single DCC/engine.

Safety:
  - Read-only defaults for Unreal Engine (`unreal-mcp` — NEVER mutates Slumdawg prod project unapproved).
  - Blender MCP (`GPL-3.0-or-later`) runs strictly as an independent external process.
"""
from __future__ import annotations

import json
import subprocess
from typing import Any

from . import core

_RUNNING_PROCS: dict[str, subprocess.Popen] = {}


def ensure_tables() -> None:
    with core.connect() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS mcp_servers(
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            command TEXT NOT NULL,
            args TEXT NOT NULL DEFAULT '[]',
            cwd TEXT NOT NULL DEFAULT '',
            license TEXT NOT NULL DEFAULT 'unspecified',
            read_only_default INTEGER NOT NULL DEFAULT 1,
            permissions TEXT NOT NULL DEFAULT '[]',
            enabled INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'registered',
            version TEXT NOT NULL DEFAULT 'unknown',
            notes TEXT NOT NULL DEFAULT '',
            updated TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mcp_logs(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            server_id TEXT NOT NULL,
            event TEXT NOT NULL,
            detail TEXT NOT NULL,
            created TEXT NOT NULL
        );
        ''')
        if c.execute('SELECT COUNT(*) AS n FROM mcp_servers').fetchone()['n'] == 0:
            ts = core.now()
            defaults = [
                (
                    'blender-mcp', 'Blender MCP (Independent Process)', 'uvx', json.dumps(['mcp-for-blender']), '',
                    'GPL-3.0-or-later', 0, json.dumps(['filesystem_read', 'filesystem_write']), 0, 'not_started', '2.4+',
                    'Compatible with Blender 5.3. Runs independently over stdio MCP.', ts,
                ),
                (
                    'unreal-mcp', 'Unreal Engine 5.8 MCP (Read-Only Default)', 'python', json.dumps(['unreal_mcp_server.py']), '',
                    'MIT', 1, json.dumps(['filesystem_read']), 0, 'not_started', 'UE5.8',
                    'Read-only inspection default. Require explicit approval before modifying production Slumdawg UE project.', ts,
                ),
                (
                    'sculta-mcp', 'Sculta Procedural 3D CAD MCP', 'data/engines/bin/sculta-mcp.exe', json.dumps([]), '',
                    'GPL-3.0-or-later', 1, json.dumps(['filesystem_read', 'filesystem_write']), 0, 'installed', '0.4.8-dev',
                    'Standalone pure-Rust MCP binary (0 GB VRAM).', ts,
                ),
                (
                    'hullyeah-mcp', 'Hullyeah Mesh Conditioner MCP', 'data/engines/bin/hullyeah-mcp.exe', json.dumps([]), '',
                    'MIT OR Apache-2.0', 1, json.dumps(['filesystem_read', 'filesystem_write']), 0, 'installed', '0.4.0',
                    'Standalone pure-Rust QEM decimate/UV/LOD/hull MCP binary (0 GB VRAM).', ts,
                ),
            ]
            c.executemany(
                'INSERT OR IGNORE INTO mcp_servers(id, name, command, args, cwd, license, read_only_default, permissions, enabled, status, version, notes, updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                defaults,
            )


def _row(r: Any) -> dict[str, Any]:
    d = dict(r)
    for k in ('args', 'permissions'):
        try:
            d[k] = json.loads(d[k])
        except Exception:
            d[k] = []
    d['read_only_default'] = bool(d['read_only_default'])
    d['enabled'] = bool(d['enabled'])
    proc = _RUNNING_PROCS.get(d['id'])
    d['running'] = bool(proc and proc.poll() is None)
    return d


def list_servers() -> list[dict[str, Any]]:
    ensure_tables()
    with core.connect() as c:
        rows = c.execute('SELECT * FROM mcp_servers ORDER BY name ASC').fetchall()
    return [_row(r) for r in rows]


def register_server(
    sid: str,
    name: str,
    command: str,
    *,
    args: list[str] | None = None,
    cwd: str = '',
    license_name: str = 'unspecified',
    read_only_default: bool = True,
    permissions: list[str] | None = None,
    notes: str = '',
) -> dict[str, Any]:
    ensure_tables()
    clean_id = ''.join(ch if ch.isalnum() or ch in '_-' else '_' for ch in sid.lower()).strip('_')
    if not clean_id or not command.strip():
        raise ValueError('Server id and command are required')
    with core.connect() as c:
        c.execute(
            '''INSERT OR REPLACE INTO mcp_servers(id, name, command, args, cwd, license, read_only_default, permissions, enabled, status, version, notes, updated)
               VALUES (?,?,?,?,?,?,?,?,0,'registered','custom',?,?)''',
            (clean_id, name[:120], command.strip(), json.dumps(args or []), cwd, license_name, 1 if read_only_default else 0, json.dumps(permissions or ['filesystem_read']), notes[:500], core.now()),
        )
        c.execute('INSERT INTO mcp_logs(server_id, event, detail, created) VALUES (?,?,?,?)', (clean_id, 'register', command, core.now()))
        r = c.execute('SELECT * FROM mcp_servers WHERE id=?', (clean_id,)).fetchone()
    return _row(r)


def get_logs(sid: str, limit: int = 50) -> list[dict[str, Any]]:
    ensure_tables()
    with core.connect() as c:
        rows = c.execute('SELECT * FROM mcp_logs WHERE server_id=? ORDER BY id DESC LIMIT ?', (sid, min(limit, 200))).fetchall()
    return [dict(r) for r in rows]


def stop_server(sid: str) -> dict[str, Any]:
    proc = _RUNNING_PROCS.pop(sid, None)
    if proc and proc.poll() is None:
        proc.terminate()
        with core.connect() as c:
            c.execute('UPDATE mcp_servers SET status=?, updated=? WHERE id=?', ('stopped', core.now(), sid))
            c.execute('INSERT INTO mcp_logs(server_id, event, detail, created) VALUES (?,?,?,?)', (sid, 'stop', f'Terminated PID {proc.pid}', core.now()))
        return {'ok': True, 'stopped': True, 'pid': proc.pid}
    return {'ok': True, 'stopped': False, 'detail': 'Server was not running'}
