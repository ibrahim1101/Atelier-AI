"""Security, Secret & Plugin Hygiene Scanner (M6).

Runs lightweight built-in static checks on plugins and configs, and integrates
standalone `trivy` CLI (`Apache-2.0`) when installed on PATH.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import core, plugins

_SECRET_PATTERNS = [
    ('hf_token', re.compile(r'\bhf_[A-Za-z0-9]{16,}\b')),
    ('openai_key', re.compile(r'\bsk-[A-Za-z0-9]{20,}\b')),
    ('aws_key', re.compile(r'\bAKIA[0-9A-Z]{16}\b')),
    ('private_key', re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----')),
]
_DANGEROUS_CODE = [
    ('shell_true', re.compile(r'shell\s*=\s*True')),
    ('python_eval', re.compile(r'(?<!\.)\beval\s*\(')),
    ('python_exec', re.compile(r'(?<!\.)\bexec\s*\(')),
    ('pickle_load', re.compile(r'\bpickle\.load\s*\(')),
]


def scan_plugins() -> dict[str, Any]:
    """Static security review of all plugins under plugins/."""
    base = plugins.plugins_root()
    findings: list[dict[str, Any]] = []
    scanned = 0
    for py_file in sorted(base.rglob('*.py')):
        scanned += 1
        txt = py_file.read_text(encoding='utf8', errors='replace')
        rel = str(py_file.relative_to(core.ROOT))
        for label, rx in _SECRET_PATTERNS:
            if rx.search(txt):
                findings.append({'severity': 'high', 'kind': f'secret:{label}', 'file': rel})
        for label, rx in _DANGEROUS_CODE:
            if rx.search(txt):
                findings.append({'severity': 'medium', 'kind': f'unsafe:{label}', 'file': rel})
    return {'files_scanned': scanned, 'findings': findings, 'clean': len(findings) == 0}


def trivy_status() -> dict[str, Any]:
    exe = shutil.which('trivy')
    if not exe:
        return {'installed': False, 'path': '', 'note': 'Install standalone Trivy (Apache-2.0) via `winget install AquaSecurity.Trivy` for CVE scanning.'}
    r = subprocess.run([exe, '--version'], capture_output=True, text=True, timeout=10, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return {'installed': True, 'path': exe, 'version': (r.stdout or '').splitlines()[0] if r.stdout else 'unknown'}


def run_trivy_fs(target_dir: str | None = None) -> dict[str, Any]:
    exe = shutil.which('trivy')
    if not exe:
        return {'ok': False, 'error': 'Trivy CLI not installed on PATH'}
    target = str(Path(target_dir or core.ROOT).resolve())
    r = subprocess.run(
        [exe, 'fs', '--quiet', '--scanners', 'vuln,secret', '--severity', 'HIGH,CRITICAL', target],
        capture_output=True, text=True, timeout=180,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    return {'ok': r.returncode == 0, 'output': (r.stdout or r.stderr)[-8000:]}
