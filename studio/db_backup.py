"""Crash-safe rolling SQLite backups for Atelier AI.

Uses sqlite3's online backup() API so backups are consistent even while the app
is actively writing jobs, chats, or web projects. Keeps the last 7 backups.
"""
from __future__ import annotations

import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

from . import core

BACKUP_DIR = core.DATA / 'backups' / 'db'
MAX_BACKUPS = 7


def _db_path() -> Path:
    return core.DATA / 'studio.sqlite3'


def create_backup(label: str = 'manual') -> dict[str, Any]:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    src = _db_path()
    if not src.is_file():
        raise FileNotFoundError('Database file not found.')
    stamp = time.strftime('%Y%m%d-%H%M%S')
    safe_lbl = ''.join(ch for ch in (label or 'backup') if ch.isalnum() or ch in '-_')[:24] or 'backup'
    dst = BACKUP_DIR / f'studio-{stamp}-{safe_lbl}.db'

    src_conn = sqlite3.connect(str(src))
    dst_conn = sqlite3.connect(str(dst))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    _prune_old()
    return {
        'ok': True,
        'name': dst.name,
        'path': str(dst),
        'bytes': dst.stat().st_size,
        'created': core.now(),
    }


def _prune_old() -> None:
    if not BACKUP_DIR.is_dir():
        return
    files = sorted(BACKUP_DIR.glob('studio-*.db'), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[MAX_BACKUPS:]:
        try:
            old.unlink()
        except OSError:
            pass


def list_backups() -> list[dict[str, Any]]:
    if not BACKUP_DIR.is_dir():
        return []
    out = []
    for p in sorted(BACKUP_DIR.glob('studio-*.db'), key=lambda x: x.stat().st_mtime, reverse=True):
        st = p.stat()
        out.append({
            'name': p.name,
            'bytes': st.st_size,
            'size_mb': round(st.st_size / (1024 ** 2), 2),
            'mtime': int(st.st_mtime),
        })
    return out


def maybe_daily_backup() -> dict[str, Any] | None:
    """Called quietly at startup — creates 1 rolling backup per 24 hours."""
    existing = list_backups()
    if existing and (time.time() - existing[0]['mtime']) < 86400:
        return None
    try:
        return create_backup('daily')
    except Exception:
        return None


def restore_backup(name: str) -> dict[str, Any]:
    clean = Path(str(name or '')).name
    if not clean or clean != name or not clean.endswith('.db'):
        raise ValueError('Invalid backup name.')
    src = (BACKUP_DIR / clean).resolve()
    if not src.is_relative_to(BACKUP_DIR.resolve()) or not src.is_file():
        raise FileNotFoundError('Backup not found.')
    # Save safety snapshot of current DB before restoring
    create_backup('pre-restore')
    dst = _db_path()
    shutil.copy2(src, dst)
    return {'ok': True, 'restored': clean, 'note': 'Restart Atelier AI to ensure all cached connections reload.'}
