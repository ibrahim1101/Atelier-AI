"""Local Ollama HTTP adapter with VRAM residency inspection and explicit unload."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from . import core

DEFAULT_OLLAMA_URL = 'http://127.0.0.1:11434'
LOOPBACK_HOSTS = {'127.0.0.1', 'localhost', '::1'}
_owned_proc = None


def start_server() -> dict[str, Any]:
    """Start local Ollama silently (no CMD popup window)."""
    global _owned_proc
    if list_models(timeout=1.2).get('online'):
        return {'ok': True, 'already_running': True, 'url': base_url()}
    exe = shutil.which('ollama')
    if not exe:
        local = os.environ.get('LOCALAPPDATA', '')
        cand = os.path.join(local, 'Programs', 'Ollama', 'ollama.exe')
        if os.path.isfile(cand):
            exe = cand
    if not exe:
        return {'ok': False, 'error': 'Ollama executable not found on PATH.'}
    env = os.environ.copy()
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
    _owned_proc = subprocess.Popen(
        [exe, 'serve'],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )
    return {'ok': True, 'started': True, 'pid': _owned_proc.pid}


def stop_server(force_all: bool = True) -> dict[str, Any]:
    """Unload resident models and stop Ollama server processes."""
    global _owned_proc
    unload()
    stopped = []
    if _owned_proc is not None and _owned_proc.poll() is None:
        core.runner.terminate(_owned_proc)
        stopped.append(_owned_proc.pid)
        _owned_proc = None
    if force_all:
        try:
            import psutil
            for proc in psutil.process_iter(['pid', 'name']):
                name = (proc.info.get('name') or '').lower()
                if name in {'ollama.exe', 'ollama', 'ollama app.exe'}:
                    try:
                        proc.terminate()
                        stopped.append(proc.pid)
                    except psutil.Error:
                        pass
        except Exception:
            pass
    return {'ok': True, 'stopped_pids': stopped}


def base_url(override: str | None = None) -> str:
    raw = (override if override is not None else core.settings().get('ollama_url') or DEFAULT_OLLAMA_URL).strip().rstrip('/')
    if not raw:
        raw = DEFAULT_OLLAMA_URL
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in {'http', 'https'} or parsed.hostname not in LOOPBACK_HOSTS:
        raise ValueError('Ollama address must be local (http://127.0.0.1:<port> or http://localhost:<port>)')
    return raw


def _request(path: str, method: str = 'GET', payload: dict[str, Any] | None = None, timeout: float = 10, url: str | None = None) -> dict[str, Any]:
    target = base_url(url) + path
    data = json.dumps(payload).encode('utf8') if payload is not None else None
    headers = {'Content-Type': 'application/json'} if data is not None else {}
    req = urllib.request.Request(target, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        return json.loads(raw.decode('utf8')) if raw else {}


import re


_THINK_RE = re.compile(r'<think>(.*?)</think>', re.S | re.I)


def split_thinking(text: str, explicit_thinking: str = '') -> tuple[str, str]:
    """Separate reasoning traces (<think>...</think> or Ollama thinking field) from final answer."""
    parts: list[str] = []
    if explicit_thinking and explicit_thinking.strip():
        parts.append(explicit_thinking.strip())
    raw = text or ''
    for m in _THINK_RE.finditer(raw):
        chunk = (m.group(1) or '').strip()
        if chunk:
            parts.append(chunk)
    clean = _THINK_RE.sub('', raw).strip()
    return clean, '\n\n'.join(parts)


def openai_compat_url(override: str | None = None) -> str:
    raw = (override if override is not None else core.settings().get('openai_base_url') or 'http://127.0.0.1:1234/v1').strip().rstrip('/')
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in {'http', 'https'} or parsed.hostname not in LOOPBACK_HOSTS:
        raise ValueError('OpenAI-compatible backend URL must be local (127.0.0.1 / localhost).')
    return raw


def _openai_list_models(timeout: float = 3.0) -> dict[str, Any]:
    try:
        url = openai_compat_url()
        req = urllib.request.Request(url + '/models', method='GET')
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode('utf8'))
        models = [{'name': m.get('id') or m.get('name') or 'local-model', 'size': 0} for m in data.get('data', []) if m.get('id') or m.get('name')]
        return {'online': True, 'url': url, 'backend': 'openai_compat', 'models': models, 'running': []}
    except (ValueError, OSError, TimeoutError, urllib.error.URLError, json.JSONDecodeError) as e:
        return {'online': False, 'url': '', 'backend': 'openai_compat', 'models': [], 'running': [], 'error': f'Local LLM server offline: {e}'}


def _openai_chat(
    prompt: str,
    model: str,
    *,
    history: list[dict[str, str]] | None = None,
    timeout: float = 180,
    images: list[str] | None = None,
) -> dict[str, Any]:
    url = openai_compat_url()
    system_msg = {
        'role': 'system',
        'content': (
            "You are the concise assistant inside Atelier AI (a local AI creation studio). "
            'Answer questions briefly and directly in plain English. NEVER imitate or output Studio job status lines '
            'such as "Composing audio with...", "Generating with...", "Auto-selected...", or pretend a job was queued.'
        ),
    }
    messages: list[dict[str, Any]] = [system_msg]
    if history:
        for item in history[-20:]:
            role = item.get('role')
            content = item.get('content')
            if role in {'user', 'assistant'} and isinstance(content, str) and content.strip():
                messages.append({'role': role, 'content': content[:10000]})
    if images:
        user_content: Any = [{'type': 'text', 'text': prompt}] + [
            {'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{b}'}} for b in images
        ]
        messages.append({'role': 'user', 'content': user_content})
    else:
        messages.append({'role': 'user', 'content': prompt})
    body = {'model': model, 'messages': messages, 'stream': False}
    req = urllib.request.Request(
        url + '/chat/completions',
        data=json.dumps(body).encode('utf8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode('utf8'))
        msg = (data.get('choices') or [{}])[0].get('message') or {}
        raw_content = str(msg.get('content') or '')
        reasoning = str(msg.get('reasoning_content') or msg.get('thinking') or '')
        clean, thinking = split_thinking(raw_content, reasoning)
        return {'response': clean, 'thinking': thinking, 'model': model, 'backend': 'openai_compat'}
    except urllib.error.HTTPError as e:
        raise RuntimeError(f'Local LLM HTTP {e.code}: {e.reason}') from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ConnectionError(f'Local LLM server unavailable: {e}') from e


def list_models(timeout: float = 4) -> dict[str, Any]:
    backend = str(core.settings().get('llm_backend') or 'ollama').lower()
    if backend == 'openai_compat':
        return _openai_list_models(timeout=timeout)
    try:
        data = _request('/api/tags', timeout=timeout)
        models = data.get('models', [])
        running = list_running(timeout=timeout)
        return {'online': True, 'url': base_url(), 'backend': 'ollama', 'models': models, 'running': running}
    except ValueError as e:
        return {'online': False, 'url': '', 'backend': 'ollama', 'models': [], 'running': [], 'error': str(e)}
    except (OSError, TimeoutError, urllib.error.URLError, json.JSONDecodeError) as e:
        return {'online': False, 'url': base_url(), 'backend': 'ollama', 'models': [], 'running': [], 'error': f'Ollama offline: {e}'}


def list_running(timeout: float = 3) -> list[dict[str, Any]]:
    try:
        data = _request('/api/ps', timeout=timeout)
        out = []
        for m in data.get('models', []):
            out.append({
                'name': m.get('name') or m.get('model') or 'unknown',
                'size_bytes': int(m.get('size') or 0),
                'size_vram_bytes': int(m.get('size_vram') or 0),
                'expires_at': m.get('expires_at'),
            })
        return out
    except (ValueError, OSError, TimeoutError, urllib.error.URLError, json.JSONDecodeError):
        return []


def unload(model: str | None = None, timeout: float = 10) -> dict[str, Any]:
    """Unload one or all resident Ollama models to reclaim GPU VRAM."""
    targets: list[str]
    if model and model.strip():
        targets = [model.strip()]
    else:
        targets = [m['name'] for m in list_running(timeout=3) if m.get('name')]
    unloaded: list[str] = []
    errors: list[str] = []
    for name in targets:
        try:
            _request('/api/generate', method='POST', payload={'model': name, 'keep_alive': 0, 'prompt': ''}, timeout=timeout)
            unloaded.append(name)
        except (ValueError, OSError, TimeoutError, urllib.error.URLError, json.JSONDecodeError) as e:
            errors.append(f'{name}: {e}')
    return {'unloaded': unloaded, 'errors': errors}


def chat(
    prompt: str,
    model: str,
    *,
    history: list[dict[str, str]] | None = None,
    keep_alive: str | int = '5m',
    num_ctx: int | None = None,
    timeout: float = 180,
    images: list[str] | None = None,
) -> dict[str, Any]:
    if str(core.settings().get('llm_backend') or 'ollama').lower() == 'openai_compat':
        return _openai_chat(prompt, model, history=history, timeout=timeout, images=images)
    system_msg = {
        'role': 'system',
        'content': (
            "You are the concise assistant inside Atelier AI (a local AI creation studio for images, video, audio, 3D, and Unreal Engine). "
            'Answer questions briefly and directly in plain English. Never claim the studio cannot generate images '
            'and never write huge filler templates unless asked. CRITICAL: NEVER imitate or output Studio job status messages '
            'such as "Composing audio with...", "Generating with...", "Auto-selected...", or pretend a generation job was queued.'
        ),
    }
    messages = [system_msg]
    if history:
        for item in history[-20:]:
            role = item.get('role')
            content = item.get('content')
            if role in {'user', 'assistant'} and isinstance(content, str) and content.strip():
                messages.append({'role': role, 'content': content[:10000]})
    messages.append({'role': 'user', 'content': prompt})
    if images:
        messages[-1]['images'] = images
    body: dict[str, Any] = {'model': model, 'stream': False, 'messages': messages, 'keep_alive': keep_alive}
    if isinstance(num_ctx, int) and 512 <= num_ctx <= 131072:
        body['options'] = {'num_ctx': num_ctx}
    try:
        data = _request('/api/chat', method='POST', payload=body, timeout=timeout)
        msg = data.get('message') or {}
        clean, thinking = split_thinking(str(msg.get('content') or ''), str(msg.get('thinking') or ''))
        return {'response': clean, 'thinking': thinking, 'model': model, 'backend': 'ollama'}
    except urllib.error.HTTPError as e:
        detail = ''
        try:
            err_body = json.loads(e.read().decode('utf8', 'replace'))
            detail = err_body.get('error', '')
        except Exception:
            detail = ''
        if e.code == 404:
            raise LookupError(f'Model "{model}" is not installed in Ollama. Pull it or select an installed model. {detail}'.strip()) from e
        raise RuntimeError(f'Ollama HTTP {e.code}: {detail or e.reason}') from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ConnectionError(f'Ollama unavailable: {e}') from e
