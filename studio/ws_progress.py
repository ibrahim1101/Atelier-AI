"""Zero-dependency RFC-6455 WebSocket listener for live ComfyUI step progress (Step X/Y)."""
from __future__ import annotations

import base64
import json
import os
import socket
import struct
import threading
import urllib.parse
from typing import Any

_lock = threading.Lock()
_progress: dict[str, dict[str, Any]] = {}


def set_progress(prompt_id: str, value: int, max_value: int, node: str = '', state: str = 'running') -> None:
    with _lock:
        _progress[prompt_id] = {
            'value': int(value),
            'max': int(max_value),
            'node': str(node or ''),
            'state': state,
            'pct': round(100.0 * value / max_value, 1) if max_value > 0 else 0.0,
        }


def get_progress(prompt_id: str) -> dict[str, Any] | None:
    with _lock:
        item = _progress.get(prompt_id)
        return dict(item) if item else None


def clear_progress(prompt_id: str) -> None:
    with _lock:
        _progress.pop(prompt_id, None)


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError('WebSocket closed')
        buf.extend(chunk)
    return bytes(buf)


def listen_comfy_progress(http_url: str, client_id: str, prompt_id_ref: dict[str, str], stop_event: threading.Event) -> None:
    """Connect to ComfyUI /ws using stdlib sockets and record real sampling steps."""
    parsed = urllib.parse.urlparse(http_url)
    host = parsed.hostname or '127.0.0.1'
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    if parsed.scheme == 'https':
        return  # ComfyUI local runs plain HTTP/WS on loopback
    path = f'/ws?clientId={urllib.parse.quote(client_id)}'
    key = base64.b64encode(os.urandom(16)).decode('ascii')
    sock = None
    try:
        sock = socket.create_connection((host, port), timeout=5)
        sock.settimeout(2.0)
        handshake = (
            f'GET {path} HTTP/1.1\r\n'
            f'Host: {host}:{port}\r\n'
            f'Upgrade: websocket\r\n'
            f'Connection: Upgrade\r\n'
            f'Sec-WebSocket-Key: {key}\r\n'
            f'Sec-WebSocket-Version: 13\r\n\r\n'
        ).encode('ascii')
        sock.sendall(handshake)
        resp = bytearray()
        while b'\r\n\r\n' not in resp:
            chunk = sock.recv(1024)
            if not chunk:
                return
            resp.extend(chunk)
        if b' 101 ' not in resp.split(b'\r\n', 1)[0]:
            return

        while not stop_event.is_set():
            try:
                head = _recv_exact(sock, 2)
            except socket.timeout:
                continue
            opcode = head[0] & 0x0F
            masked = bool(head[1] & 0x80)
            length = head[1] & 0x7F
            if length == 126:
                length = struct.unpack('>H', _recv_exact(sock, 2))[0]
            elif length == 127:
                length = struct.unpack('>Q', _recv_exact(sock, 8))[0]
            mask = _recv_exact(sock, 4) if masked else b''
            payload = _recv_exact(sock, length) if length else b''
            if masked:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 8:  # close
                break
            if opcode == 1:  # text frame
                try:
                    msg = json.loads(payload.decode('utf8', 'replace'))
                except json.JSONDecodeError:
                    continue
                mtype = msg.get('type')
                data = msg.get('data') or {}
                pid = data.get('prompt_id') or prompt_id_ref.get('id') or ''
                if mtype == 'progress' and pid:
                    set_progress(pid, int(data.get('value', 0)), int(data.get('max', 0)), str(data.get('node', '')), 'running')
                elif mtype == 'executing' and pid:
                    node = data.get('node')
                    cur = get_progress(pid) or {'value': 0, 'max': 0}
                    if node is None:
                        set_progress(pid, cur['max'] or 1, cur['max'] or 1, '', 'done')
                    else:
                        set_progress(pid, cur['value'], cur['max'], str(node), 'running')
    except Exception:
        return
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
