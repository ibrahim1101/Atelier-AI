"""Isolated subprocess adapter for Microsoft MarkItDown (MIT, CPU-only, 0 GB VRAM)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

SUPPORTED_EXT = {'.pdf', '.docx', '.pptx', '.xlsx', '.xls', '.html', '.htm', '.md', '.txt', '.csv', '.json', '.xml'}
_ROOT = Path(__file__).resolve().parents[2]
_VENV_PY = _ROOT / 'data' / 'engines' / 'markitdown' / '.venv' / 'Scripts' / 'python.exe'


def health_check() -> dict[str, Any]:
    from studio import core
    python = core.DATA / 'engines' / 'markitdown' / '.venv' / 'Scripts' / 'python.exe'
    if not python.is_file():
        python = _VENV_PY
    if not python.is_file():
        return {'ok': False, 'error': f'Isolated venv missing: {_VENV_PY}'}
    r = subprocess.run(
        [str(python), '-c', 'import markitdown; print(getattr(markitdown, "__version__", "ok"))'],
        capture_output=True, text=True, timeout=15,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    if r.returncode != 0:
        return {'ok': False, 'error': (r.stderr or r.stdout).strip()}
    return {'ok': True, 'version': r.stdout.strip(), 'venv': str(python)}


def extract(file_path: str, *, max_chars: int = 50000) -> dict[str, Any]:
    p = Path(file_path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f'Document not found: {p}')
    if p.suffix.lower() not in SUPPORTED_EXT:
        raise ValueError(f'Unsupported document format: {p.suffix}')
    from studio import core
    python = core.DATA / 'engines' / 'markitdown' / '.venv' / 'Scripts' / 'python.exe'
    if not python.is_file():
        python = _VENV_PY
    if not python.is_file():
        raise RuntimeError('MarkItDown isolated venv is not installed')
    code = (
        'import json, sys; from markitdown import MarkItDown; '
        'res = MarkItDown().convert(sys.argv[1]); '
        'print(json.dumps({"title": getattr(res, "title", "") or "", "text": getattr(res, "text_content", "") or ""}))'
    )
    r = subprocess.run(
        [str(python), '-c', code, str(p)],
        capture_output=True, text=True, timeout=90,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or 'MarkItDown conversion failed').strip()[-500:])
    data = json.loads(r.stdout.strip().splitlines()[-1])
    text = str(data.get('text') or '')[:max_chars]
    return {
        'ok': True,
        'source_file': p.name,
        'format': p.suffix.lower(),
        'bytes': p.stat().st_size,
        'title': data.get('title') or p.stem,
        'chars': len(text),
        'untrusted_data': True,
        'markdown': text,
    }
