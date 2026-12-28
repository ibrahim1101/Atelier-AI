#!/usr/bin/env python3
"""Zero-dependency Wake-on-LAN HTTP relay for your always-on Raspberry Pi 5.

Because UDP Wake-on-LAN broadcasts do not cross WireGuard Layer-3 tunnels, run this
tiny script on your Raspberry Pi 5 (inside your WireGuard/LAN network). When you tap
"Send Wake-on-LAN" in Atelier AI Android app, it calls:

    POST http://<PI5-IP>:8767/wake
    Header: X-Studio-Pin: <YOUR_STUDIO_PIN>

and your Pi 5 broadcasts the real Layer-2 magic packet on your home LAN.

Usage on Pi 5:
    STUDIO_WOL_MAC="34:5A:60:DD:E6:08" STUDIO_PIN="your-pin" python3 pi5_wol_relay.py
"""
from __future__ import annotations

import hmac
import json
import os
import re
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

LISTEN_HOST = os.environ.get('WOL_RELAY_HOST', '0.0.0.0')
LISTEN_PORT = int(os.environ.get('WOL_RELAY_PORT', '8767'))
TARGET_MAC = os.environ.get('STUDIO_WOL_MAC', '').strip()
BROADCAST_IP = os.environ.get('STUDIO_WOL_BROADCAST', '192.168.1.255').strip()
WOL_PORT = int(os.environ.get('STUDIO_WOL_PORT', '9'))
PIN = os.environ.get('STUDIO_PIN', '').strip()

_AUTH_LOCK = threading.Lock()
_AUTH_FAILURES: dict[str, list[float]] = {}
_AUTH_WINDOW_SEC = 300.0
_AUTH_LOCKOUT_SEC = 60.0
_AUTH_MAX_FAILURES = 5


def _is_rate_limited(client_ip: str) -> bool:
    now = time.monotonic()
    with _AUTH_LOCK:
        hits = [t for t in _AUTH_FAILURES.get(client_ip, []) if now - t < _AUTH_WINDOW_SEC]
        if hits:
            _AUTH_FAILURES[client_ip] = hits
        else:
            _AUTH_FAILURES.pop(client_ip, None)
        return len(hits) >= _AUTH_MAX_FAILURES and (now - hits[-1]) < _AUTH_LOCKOUT_SEC


def _record_failure(client_ip: str) -> None:
    now = time.monotonic()
    with _AUTH_LOCK:
        hits = [t for t in _AUTH_FAILURES.get(client_ip, []) if now - t < _AUTH_WINDOW_SEC]
        hits.append(now)
        _AUTH_FAILURES[client_ip] = hits[-20:]


def _clear_failures(client_ip: str) -> None:
    with _AUTH_LOCK:
        _AUTH_FAILURES.pop(client_ip, None)


def send_magic_packet(mac: str, broadcast: str = '255.255.255.255', port: int = 9) -> None:
    cleaned = re.sub(r'[^0-9a-fA-F]', '', mac)
    if len(cleaned) != 12:
        raise ValueError(f'Invalid MAC address: {mac!r}')
    mac_bytes = bytes.fromhex(cleaned)
    packet = b'\xff' * 6 + mac_bytes * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (broadcast, port))


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        if self.path.rstrip('/') == '/health':
            self._send(200, {'status': 'ok', 'service': 'pi5-wol-relay', 'pin_required': bool(PIN)})
            return
        self._send(404, {'detail': 'Not found'})

    def do_POST(self) -> None:
        if self.path.rstrip('/') != '/wake':
            self._send(404, {'detail': 'Not found'})
            return
        client_ip = self.client_address[0]
        if PIN:
            if _is_rate_limited(client_ip):
                self._send(429, {'detail': 'Too many failed PIN attempts. Wait 60 seconds.'})
                return
            supplied = (self.headers.get('X-Studio-Pin') or '').strip()
            if not supplied or not hmac.compare_digest(supplied, PIN):
                _record_failure(client_ip)
                self._send(401, {'detail': 'Invalid or missing X-Studio-Pin'})
                return
            _clear_failures(client_ip)
        if not TARGET_MAC:
            self._send(400, {'detail': 'STUDIO_WOL_MAC is not set on Pi 5'})
            return
        try:
            length = int(self.headers.get('Content-Length', '0') or '0')
            body = json.loads(self.rfile.read(min(length, 4096)).decode('utf-8')) if length > 0 else {}
        except Exception:
            body = {}
        mac = str(body.get('mac') or TARGET_MAC).strip()
        bcast = str(body.get('broadcast') or BROADCAST_IP).strip()
        try:
            send_magic_packet(mac, bcast, WOL_PORT)
        except ValueError as exc:
            self._send(400, {'detail': str(exc)})
            return
        except Exception as exc:
            self._send(500, {'detail': str(exc)})
            return
        self._send(200, {'ok': True, 'sent_to': bcast, 'mac': mac})

    def log_message(self, fmt: str, *args) -> None:
        print(f'[wol-relay] {self.address_string()} {fmt % args}', flush=True)


if __name__ == '__main__':
    print(f'Pi 5 WoL relay listening on http://{LISTEN_HOST}:{LISTEN_PORT} -> {BROADCAST_IP}:{WOL_PORT}', flush=True)
    HTTPServer((LISTEN_HOST, LISTEN_PORT), Handler).serve_forever()
