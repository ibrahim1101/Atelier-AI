"""Replaceable Scoped Memory & Personal Intelligence Layer (M1).

Default backend: lightweight local SQLite + FTS5 (zero extra daemons, zero VRAM).
Inspired by LifeOS (goals, preferences, reusable skills, task tracking) and
Mem0 (scoped memory, relevance scoring, inspect/edit/export/delete).

Swap or extend with a semantic/embedding backend later via `register_provider()`.
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any, Protocol

from . import core

MEMORY_SCOPES = {
    'personal',
    'conversation',
    'project',
    'character',
    'style',
    'config',
    'workflow',
    'feedback',
    'goal',
    'skill',
    'task',
}

_SECRET_HINT_RE = re.compile(r'(hf_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9]{16,}|password\s*[:=]|api[_-]?key\s*[:=])', re.I)


class MemoryProvider(Protocol):
    name: str
    def add(self, content: str, **kwargs: Any) -> dict[str, Any]: ...
    def search(self, query: str, **kwargs: Any) -> list[dict[str, Any]]: ...
    def list_items(self, **kwargs: Any) -> list[dict[str, Any]]: ...
    def update(self, mid: str, patch: dict[str, Any]) -> dict[str, Any] | None: ...
    def delete(self, mid: str) -> bool: ...


class SQLiteFTSMemoryProvider:
    name = 'sqlite-fts5'

    def __init__(self) -> None:
        self._fts_available: bool | None = None

    def ensure_tables(self) -> None:
        with core.connect() as c:
            c.execute('''
                CREATE TABLE IF NOT EXISTS memories(
                    id TEXT PRIMARY KEY,
                    scope TEXT NOT NULL,
                    scope_id TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    content TEXT NOT NULL,
                    tags TEXT NOT NULL DEFAULT '[]',
                    importance REAL NOT NULL DEFAULT 0.5,
                    feedback_score REAL NOT NULL DEFAULT 0.0,
                    metadata TEXT NOT NULL DEFAULT '{}',
                    created TEXT NOT NULL,
                    updated TEXT NOT NULL
                )
            ''')
            c.execute('CREATE INDEX IF NOT EXISTS idx_mem_scope ON memories(scope, scope_id)')
            try:
                c.execute('''
                    CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts
                    USING fts5(id UNINDEXED, title, content, tags)
                ''')
                self._fts_available = True
            except Exception:
                self._fts_available = False

    def _sync_fts(self, c: Any, mid: str, title: str, content: str, tags_json: str) -> None:
        if not self._fts_available:
            return
        try:
            c.execute('DELETE FROM memories_fts WHERE id=?', (mid,))
            c.execute('INSERT INTO memories_fts(id, title, content, tags) VALUES (?,?,?,?)', (mid, title, content, tags_json))
        except Exception:
            pass

    def _row(self, r: Any) -> dict[str, Any]:
        d = dict(r)
        for k in ('tags', 'metadata'):
            try:
                d[k] = json.loads(d[k])
            except Exception:
                d[k] = [] if k == 'tags' else {}
        return d

    def add(
        self,
        content: str,
        *,
        scope: str = 'personal',
        scope_id: str = '',
        title: str = '',
        tags: list[str] | None = None,
        importance: float = 0.5,
        metadata: dict[str, Any] | None = None,
        allow_sensitive: bool = False,
    ) -> dict[str, Any]:
        self.ensure_tables()
        clean = (content or '').strip()
        if not clean:
            raise ValueError('Memory content is required')
        if not allow_sensitive and _SECRET_HINT_RE.search(clean):
            raise ValueError('Refusing to store potential secret/credential in memory')
        sc = scope if scope in MEMORY_SCOPES else 'personal'
        mid = f'mem_{uuid.uuid4().hex[:12]}'
        ts = core.now()
        t_json = json.dumps(tags or [])
        m_json = json.dumps(metadata or {})
        imp = max(0.0, min(1.0, float(importance)))
        ttl = (title or clean[:60]).strip()
        with core.connect() as c:
            c.execute(
                'INSERT INTO memories(id, scope, scope_id, title, content, tags, importance, feedback_score, metadata, created, updated) VALUES (?,?,?,?,?,?,?,0.0,?,?,?)',
                (mid, sc, scope_id or '', ttl, clean[:8000], t_json, imp, m_json, ts, ts),
            )
            self._sync_fts(c, mid, ttl, clean[:8000], t_json)
            r = c.execute('SELECT * FROM memories WHERE id=?', (mid,)).fetchone()
        return self._row(r)

    def list_items(self, *, scope: str | None = None, scope_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        self.ensure_tables()
        clauses: list[str] = []
        args: list[Any] = []
        if scope:
            clauses.append('scope=?')
            args.append(scope)
        if scope_id is not None and scope_id != '':
            clauses.append('scope_id=?')
            args.append(scope_id)
        where = ('WHERE ' + ' AND '.join(clauses)) if clauses else ''
        args.append(min(limit, 500))
        with core.connect() as c:
            rows = c.execute(f'SELECT * FROM memories {where} ORDER BY importance DESC, updated DESC LIMIT ?', args).fetchall()
        return [self._row(r) for r in rows]

    def search(
        self,
        query: str,
        *,
        scope: str | None = None,
        scope_id: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        self.ensure_tables()
        q = (query or '').strip()
        if not q:
            return self.list_items(scope=scope, scope_id=scope_id, limit=limit)
        toks = [t for t in re.findall(r'[A-Za-z0-9_]+', q) if len(t) >= 2]
        if not toks:
            return self.list_items(scope=scope, scope_id=scope_id, limit=limit)

        results: list[dict[str, Any]] = []
        with core.connect() as c:
            if self._fts_available:
                fts_q = ' OR '.join(f'{t}*' for t in toks[:10])
                try:
                    rows = c.execute(
                        '''SELECT m.*, bm25(memories_fts) AS rank
                           FROM memories_fts f JOIN memories m ON m.id = f.id
                           WHERE memories_fts MATCH ? LIMIT 100''',
                        (fts_q,),
                    ).fetchall()
                    for r in rows:
                        if scope and r['scope'] != scope:
                            continue
                        if scope_id and r['scope_id'] != scope_id:
                            continue
                        d = self._row(r)
                        d['relevance'] = round(max(0.0, (-float(r['rank']) + d['importance'] + d['feedback_score'] * 0.3)), 3)
                        results.append(d)
                except Exception:
                    pass
            if not results:
                like = f'%{toks[0].lower()}%'
                rows = c.execute(
                    'SELECT * FROM memories WHERE lower(title) LIKE ? OR lower(content) LIKE ? OR lower(tags) LIKE ? LIMIT 100',
                    (like, like, like),
                ).fetchall()
                for r in rows:
                    if scope and r['scope'] != scope:
                        continue
                    if scope_id and r['scope_id'] != scope_id:
                        continue
                    d = self._row(r)
                    d['relevance'] = round(d['importance'] + d['feedback_score'] * 0.3, 3)
                    results.append(d)

        results.sort(key=lambda x: x.get('relevance', 0.0), reverse=True)
        return results[:limit]

    def update(self, mid: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        self.ensure_tables()
        allowed = {'title', 'content', 'tags', 'importance', 'feedback_score', 'metadata'}
        clean: dict[str, Any] = {}
        for k, v in patch.items():
            if k not in allowed:
                continue
            if k == 'content' and _SECRET_HINT_RE.search(str(v)):
                raise ValueError('Refusing to store potential secret/credential in memory')
            clean[k] = json.dumps(v) if k in {'tags', 'metadata'} else v
        if not clean:
            return None
        clean['updated'] = core.now()
        with core.connect() as c:
            c.execute('UPDATE memories SET ' + ','.join(f'{k}=?' for k in clean) + ' WHERE id=?', (*clean.values(), mid))
            r = c.execute('SELECT * FROM memories WHERE id=?', (mid,)).fetchone()
            if r:
                self._sync_fts(c, mid, r['title'], r['content'], r['tags'])
                return self._row(r)
        return None

    def delete(self, mid: str) -> bool:
        self.ensure_tables()
        with core.connect() as c:
            if self._fts_available:
                try:
                    c.execute('DELETE FROM memories_fts WHERE id=?', (mid,))
                except Exception:
                    pass
            cur = c.execute('DELETE FROM memories WHERE id=?', (mid,))
            return cur.rowcount > 0

    def export_all(self, *, scope: str | None = None, scope_id: str | None = None) -> dict[str, Any]:
        return {'provider': self.name, 'exported_at': core.now(), 'items': self.list_items(scope=scope, scope_id=scope_id, limit=500)}


_DEFAULT_PROVIDER = SQLiteFTSMemoryProvider()
_PROVIDERS: dict[str, MemoryProvider] = {'sqlite-fts5': _DEFAULT_PROVIDER}
_ACTIVE_NAME = 'sqlite-fts5'


def register_provider(name: str, provider: MemoryProvider, *, activate: bool = False) -> None:
    global _ACTIVE_NAME
    _PROVIDERS[name] = provider
    if activate:
        _ACTIVE_NAME = name


def get_provider(name: str | None = None) -> MemoryProvider:
    return _PROVIDERS.get(name or _ACTIVE_NAME) or _DEFAULT_PROVIDER


def list_providers() -> list[str]:
    return sorted(_PROVIDERS.keys())


# Convenience wrappers
add = lambda content, **kw: get_provider().add(content, **kw)
search = lambda query, **kw: get_provider().search(query, **kw)
list_memories = lambda **kw: get_provider().list_items(**kw)
update = lambda mid, patch: get_provider().update(mid, patch)
delete = lambda mid: get_provider().delete(mid)
export_all = lambda **kw: _DEFAULT_PROVIDER.export_all(**kw)
