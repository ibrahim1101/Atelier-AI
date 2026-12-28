"""Minimal documented Atelier AI plugin adapter template (zero dependencies)."""
from __future__ import annotations

from typing import Any


def health_check() -> dict[str, Any]:
    return {'ok': True, 'adapter': 'example_echo', 'detail': 'Healthy CPU-only template plugin'}


def execute(prompt: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
    prefix = str((config or {}).get('prefix') or 'Echo:')
    return {'ok': True, 'output': f'{prefix} {prompt}'}
