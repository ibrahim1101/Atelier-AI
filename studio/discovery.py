"""Zero-dependency UDP LAN auto-discovery responder for Atelier AI mobile app."""
from __future__ import annotations

import ipaddress
import json
import os
import socket
import threading

from . import core

DISCOVERY_PORT = int(os.environ.get('SLUMDAWG_DISCOVERY_PORT', '8766'))
DISCOVERY_MAGIC = b'IBRAHIMS_STUDIO_DISCOVER'

_stop_event: threading.Event | None = None
_thread: threading.Thread | None = None


def _candidate_lan_ips(peer_ip: str | None = None) -> list[str]:
    """Return real LAN IPv4 addresses sorted with the peer's /24 subnet first."""
    ips: list[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0])
            if ip not in ips and not ip.startswith(('127.', '169.254.')):
                ips.append(ip)
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('8.8.8.8', 80))
            primary = s.getsockname()[0]
            if primary and primary not in ips and not primary.startswith(('127.', '169.254.')):
                ips.insert(0, primary)
    except OSError:
        pass

    # Prefer the exact /24 matching the requesting phone, then default-route IP,
    # and deprioritize common VirtualBox/VMware/WSL host-only subnets.
    peer_prefix = '.'.join(peer_ip.split('.')[:3]) + '.' if peer_ip and peer_ip.count('.') == 3 else ''

    def _score(ip: str) -> tuple[int, str]:
        if peer_prefix and ip.startswith(peer_prefix):
            return (0, ip)
        if ip.startswith(('192.168.56.', '192.168.210.', '192.168.226.', '172.17.', '172.18.', '172.19.', '172.2')):
            return (3, ip)
        try:
            addr = ipaddress.ip_address(ip)
            if addr.is_private:
                return (1, ip)
        except ValueError:
            pass
        return (2, ip)

    return sorted(ips, key=_score)


def _pick_lan_ip(target_ip: str | None = None) -> str:
    """Return the PC's LAN IP best suited for reaching target_ip."""
    candidates = _candidate_lan_ips(target_ip)
    return candidates[0] if candidates else ''


def _serve(stop_event: threading.Event) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(('0.0.0.0', DISCOVERY_PORT))
        sock.settimeout(0.8)
    except OSError:
        sock.close()
        return

    port = int(os.environ.get('SLUMDAWG_PORT', '8765'))
    try:
        while not stop_event.is_set():
            try:
                data, addr = sock.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data or not data.strip().startswith(DISCOVERY_MAGIC):
                continue
            cfg = core.settings()
            if not bool(cfg.get('remote_mode', False)):
                continue
            hosts = _candidate_lan_ips(addr[0])
            payload = {
                'app': 'ibrahims-studio',
                'name': "Atelier AI",
                'port': port,
                'host': hosts[0] if hosts else '',
                'hosts': hosts,
                'remote_mode': True,
                'pin_required': bool(str(cfg.get('remote_pin') or '').strip()),
            }
            try:
                sock.sendto(json.dumps(payload).encode('utf-8'), addr)
            except OSError:
                continue
    finally:
        sock.close()


def start() -> None:
    global _stop_event, _thread
    if _thread is not None and _thread.is_alive():
        return
    _stop_event = threading.Event()
    _thread = threading.Thread(target=_serve, args=(_stop_event,), name='studio-lan-discovery', daemon=True)
    _thread.start()


def stop() -> None:
    global _stop_event, _thread
    if _stop_event is not None:
        _stop_event.set()
    _thread = None
    _stop_event = None
