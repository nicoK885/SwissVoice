"""Generate the PWA / Home Screen PNG icons (stdlib only, no image libraries).

Run from the repository root:  python scripts/generate_icons.py
The design matches frontend/public/icons/icon.svg: a red rounded square with a
white microphone. Shapes are rendered with signed distance fields for anti-aliasing.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "frontend" / "public" / "icons"
TOP = (0xEF, 0x53, 0x50)
BOTTOM = (0xB3, 0x26, 0x1E)


def rounded_rect(px: float, py: float, cx: float, cy: float, hw: float, hh: float, r: float) -> float:
    qx = abs(px - cx) - (hw - r)
    qy = abs(py - cy) - (hh - r)
    outside = math.hypot(max(qx, 0.0), max(qy, 0.0))
    return outside + min(max(qx, qy), 0.0) - r


def mic(px: float, py: float) -> float:
    """Signed distance to the microphone glyph in 512x512 design space."""
    capsule = rounded_rect(px, py, 256, 202, 50, 98, 50)
    stem = rounded_rect(px, py, 256, 381, 15, 29, 15)
    cx, cy, radius, half = 256.0, 250.0, 106.0, 15.0
    if py >= cy:
        arc = abs(math.hypot(px - cx, py - cy) - radius) - half
    else:
        arc = min(math.hypot(px - (cx - radius), py - cy), math.hypot(px - (cx + radius), py - cy)) - half
    return min(capsule, stem, arc)


def coverage(distance: float) -> float:
    return min(1.0, max(0.0, 0.5 - distance))


def render(size: int, *, rounded: bool, glyph_scale: float) -> bytes:
    scale = 512 / size
    rows = []
    for y in range(size):
        row = bytearray([0])  # PNG filter type 0
        for x in range(size):
            px, py = (x + 0.5) * scale, (y + 0.5) * scale
            if rounded:
                bg = coverage(rounded_rect(px, py, 256, 256, 256, 256, 112) / scale)
            else:
                bg = 1.0
            t = (px + py) / 1024
            base = [round(a + (b - a) * t) for a, b in zip(TOP, BOTTOM, strict=True)]
            gx = 256 + (px - 256) / glyph_scale
            gy = 256 + (py - 256) / glyph_scale
            fg = coverage(mic(gx, gy) * glyph_scale / scale)
            color = [round(c + (255 - c) * fg) for c in base]
            row.extend([*color, round(255 * bg)])
        rows.append(bytes(row))
    return png(size, size, b"".join(rows))


def png(width: int, height: int, raw: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    targets = {
        "icon-192.png": render(192, rounded=True, glyph_scale=1.0),
        "icon-512.png": render(512, rounded=True, glyph_scale=1.0),
        # Maskable icons must keep content inside the central 80 % safe zone.
        "icon-maskable-512.png": render(512, rounded=False, glyph_scale=0.78),
        # iOS applies its own corner mask and needs an opaque square.
        "apple-touch-icon.png": render(180, rounded=False, glyph_scale=0.9),
    }
    for name, data in targets.items():
        (OUT / name).write_bytes(data)
        print(f"wrote {OUT / name} ({len(data)} bytes)")


if __name__ == "__main__":
    main()
