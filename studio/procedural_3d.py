"""General-Purpose Procedural 3D Adapter Registry (M3).

Wraps standalone pure-Rust CPU executables (`sculta`, `hullyeah`, `bonedry`,
`rootcause`, `clipen`) kept strictly isolated under `data/engines/bin/`.

Zero GPU VRAM required — safe to run concurrently alongside ComfyUI/Ollama!
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from . import core

RUST_3D_ENGINES = {
    'sculta': {'label': 'Sculta (B-rep CAD / Parametric 3D)', 'license': 'GPL-3.0-or-later', 'repo': 'https://github.com/wrong-nebula/sculta', 'caps': ['procedural_3d']},
    'hullyeah': {'label': 'Hullyeah (Decimate / UV / LOD / Hulls)', 'license': 'MIT OR Apache-2.0', 'repo': 'https://github.com/wrong-nebula/hullyeah', 'caps': ['mesh_conditioning']},
    'bonedry': {'label': 'BoneDry (Headless Rigging / IK / Cloth)', 'license': 'MIT', 'repo': 'https://github.com/wrong-nebula/bonedry', 'caps': ['rigging', 'animation']},
    'rootcause': {'label': 'RootCause (Procedural Terrain & Biomes)', 'license': 'Check repo LICENSE', 'repo': 'https://github.com/wrong-nebula/rootcause', 'caps': ['procedural_3d']},
    'clipen': {'label': 'Clipen (2D/SVG Vector CAD)', 'license': 'Check repo LICENSE', 'repo': 'https://github.com/wrong-nebula/clipen', 'caps': ['vector_2d']},
}


def bin_dir() -> Path:
    d = core.DATA / 'engines' / 'bin'
    d.mkdir(parents=True, exist_ok=True)
    return d


def status() -> dict[str, Any]:
    rust_ok = bool(shutil.which('cargo'))
    bd = bin_dir()
    engines = []
    for key, meta in RUST_3D_ENGINES.items():
        exe = bd / f'{key}.exe'
        engines.append({
            'id': key,
            'label': meta['label'],
            'license': meta['license'],
            'repo': meta['repo'],
            'capabilities': meta['caps'],
            'installed': exe.is_file(),
            'exe_path': str(exe) if exe.is_file() else '',
            'isolation': 'standalone-rust-cli',
            'vram_gb': 0.0,
        })
    return {
        'rust_available': rust_ok,
        'cargo_path': shutil.which('cargo') or '',
        'bin_dir': str(bd),
        'engines': engines,
    }
