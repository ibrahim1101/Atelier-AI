"""Generate a clean 64x64 Windows .ico (PNG-in-ICO) for Atelier AI ('I·')."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', crc)


def _draw_icon(size: int = 64) -> bytes:
    bg = (0x16, 0x18, 0x1E, 0xFF)
    border = (0xE5, 0x91, 0x64, 0xFF)
    glyph = (0xF3, 0xC1, 0xA2, 0xFF)
    dot = (0xE5, 0x91, 0x64, 0xFF)
    clear = (0, 0, 0, 0)

    i_glyph = [
        '11111',
        '00100',
        '00100',
        '00100',
        '00100',
        '00100',
        '11111',
    ]
    rows = []
    radius = 15
    for y in range(size):
        row = bytearray()
        for x in range(size):
            dx = max(0, radius - x, x - (size - 1 - radius))
            dy = max(0, radius - y, y - (size - 1 - radius))
            dist2 = dx * dx + dy * dy
            if dist2 > radius * radius:
                row.extend(clear)
                continue
            if dist2 > (radius - 2.5) ** 2 or x < 2 or x >= size - 2 or y < 2 or y >= size - 2:
                row.extend(border)
                continue
            color = bg
            gx = (x - 14) // 5
            gy = (y - 14) // 5
            if 0 <= gx < 5 and 0 <= gy < 7 and i_glyph[gy][gx] == '1' and 14 <= x < 39 and 14 <= y < 49:
                color = glyph
            if (x - 46) ** 2 + (y - 44) ** 2 <= 18:
                color = dot
            row.extend(color)
        rows.append(b'\x00' + bytes(row))

    raw = b''.join(rows)
    ihdr = struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0)
    png = b'\x89PNG\r\n\x1a\n' + _png_chunk(b'IHDR', ihdr) + _png_chunk(b'IDAT', zlib.compress(raw, 9)) + _png_chunk(b'IEND', b'')
    header = struct.pack('<HHH', 0, 1, 1)
    entry = struct.pack('<BBBBHHII', size, size, 0, 0, 1, 32, len(png), 6 + 16)
    return header + entry + png


if __name__ == '__main__':
    out = Path(__file__).resolve().parents[1] / 'web' / 'slumdawg.ico'
    out.write_bytes(_draw_icon(64))
    print(f'Wrote {out} ({out.stat().st_size} bytes)')
