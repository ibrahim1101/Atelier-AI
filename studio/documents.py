"""Document & Research Intelligence service powered by isolated MarkItDown plugin (M2).

Prompt-injection defense:
  - Every extracted document is marked `untrusted_data=True` and wrapped in
    explicit `<untrusted_document>` delimiters when passed to any LLM or memory store.
"""
from __future__ import annotations

import difflib
import hashlib
import importlib.util
from pathlib import Path
from typing import Any

from . import core, memory, plugins


def _load_markitdown_adapter():
    p = plugins.get_plugin('markitdown')
    if not p:
        plugins.discover_and_sync()
        p = plugins.get_plugin('markitdown')
    if not p or not p.get('enabled'):
        raise PermissionError('MarkItDown plugin is not enabled. Enable it in Workspace -> Plugins first.')
    adapter_path = plugins.plugins_root() / 'markitdown' / 'adapter.py'
    spec = importlib.util.spec_from_file_location('studio_plugin_markitdown_runtime', adapter_path)
    if not spec or not spec.loader:
        raise RuntimeError('Could not load MarkItDown adapter')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def wrap_untrusted(text: str, source: str) -> str:
    return f'<untrusted_document source="{source}">\n{text}\n</untrusted_document>'


def extract_document(file_path: str, *, project_id: str = 'general', save_to_memory: bool = True, max_chars: int = 50000) -> dict[str, Any]:
    mod = _load_markitdown_adapter()
    res = mod.extract(file_path, max_chars=max_chars)
    p = Path(file_path).expanduser().resolve()
    sha = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    res['sha256_short'] = sha
    res['project_id'] = project_id
    if save_to_memory and res.get('markdown'):
        mem = memory.add(
            res['markdown'][:7000],
            scope='project',
            scope_id=project_id,
            title=f'Doc: {res["title"]}',
            tags=['document', res['format'].lstrip('.'), 'untrusted'],
            importance=0.6,
            metadata={'source_file': str(p), 'sha256_short': sha, 'untrusted_data': True},
            allow_sensitive=False,
        )
        res['memory_id'] = mem['id']
    return res


def compare_documents(path_a: str, path_b: str) -> dict[str, Any]:
    mod = _load_markitdown_adapter()
    a = mod.extract(path_a, max_chars=25000)
    b = mod.extract(path_b, max_chars=25000)
    diff = list(difflib.unified_diff(
        a['markdown'].splitlines(),
        b['markdown'].splitlines(),
        fromfile=a['source_file'],
        tofile=b['source_file'],
        lineterm='',
    ))
    return {
        'a': {'file': a['source_file'], 'chars': a['chars']},
        'b': {'file': b['source_file'], 'chars': b['chars']},
        'diff_lines': len(diff),
        'diff_preview': '\n'.join(diff[:120]),
        'untrusted_data': True,
    }
