#!/usr/bin/env python3
"""Render dial.png — a cosmetic 466x466 watchface background for the CMF Watch Pro 3.

    python watchface/make_dial.py [out.png]

Stdlib only. Custom watchfaces on the CMF Watch Pro 3 are static images: this dial
is decoration, not a live readout (live data goes to the music card, see README).
Design: dark charcoal dial, faint tritium-green outer tick ring, low-contrast
radiation trefoil watermark behind the centre, blank centre for time and two data
lines, hazard-stripe accent at the bottom. No text, no numbers.
"""
from __future__ import annotations

import math
import struct
import sys
import zlib

SIZE = 466
SS = 2  # supersampling factor for cheap anti-aliasing

BG = (0x16, 0x18, 0x1A)
GREEN = (0x9D, 0xFF, 0x6A)
GREEN_DIM = (0x5E, 0x8F, 0x4A)
WATERMARK = (0x1F, 0x25, 0x22)
YELLOW = (0xF2, 0xC2, 0x00)
STRIPE_DARK = (0x0D, 0x0D, 0x0D)


def blend(dst, src, alpha):
    return tuple(int(round(d + (s - d) * alpha)) for d, s in zip(dst, src))


def render_hi(size: int) -> list[list[tuple[int, int, int]]]:
    n = size * SS
    c = (n - 1) / 2.0
    rows = []
    for py in range(n):
        row = []
        dy = py - c
        for px in range(n):
            dx = px - c
            r = math.hypot(dx, dy)
            col = BG

            # Radiation trefoil watermark: centre dot + three blades.
            if r < 140 * SS:
                blade = 42 * SS
                d_center = r
                wm = max(0.0, 1.0 - d_center / (16 * SS)) if d_center < 16 * SS else 0.0
                for deg in (90.0, 210.0, 330.0):
                    a = math.radians(deg)
                    bx, by = 72 * SS * math.cos(a), -72 * SS * math.sin(a)
                    d = math.hypot(dx - bx, dy - by)
                    if d < blade:
                        wm = max(wm, 1.0 - max(0.0, (d - (blade - 3 * SS)) / (3 * SS)))
                if wm > 0:
                    col = blend(col, WATERMARK, wm)

            # Outer tick ring (60 minute ticks, every 5th longer and thicker).
            if 200 * SS <= r <= 224 * SS:
                step = 2 * math.pi / 60.0
                ang = math.atan2(dy, dx) % (2 * math.pi)
                idx = round(ang / step) % 60
                major = idx % 5 == 0
                inner = (202 if major else 212) * SS
                outer = 224 * SS
                half_w = (1.6 if major else 0.9) * SS
                da = abs((ang - idx * step + math.pi) % (2 * math.pi) - math.pi)
                off = da * r
                if inner <= r <= outer and off <= half_w:
                    col = blend(col, GREEN if major else GREEN_DIM, 0.95)

            # Hazard stripe accent along the bottom of the dial.
            band_top = 416 * SS
            band_bot = 438 * SS
            if band_top <= py <= band_bot and r <= 222 * SS:
                stripe = ((px + py) // (11 * SS)) % 2 == 0
                col = YELLOW if stripe else STRIPE_DARK

            row.append(col)
        rows.append(row)
    return rows


def downsample(hi, size: int) -> list[list[tuple[int, int, int]]]:
    out = []
    n = len(hi)
    for y in range(size):
        row = []
        for x in range(size):
            rs = gs = bs = 0
            for yy in range(SS):
                src = hi[y * SS + yy]
                for xx in range(SS):
                    p = src[x * SS + xx]
                    rs += p[0]
                    gs += p[1]
                    bs += p[2]
            k = SS * SS
            row.append((rs // k, gs // k, bs // k))
        out.append(row)
    return out


def write_png(path: str, pixels: list[list[tuple[int, int, int]]]) -> None:
    size = len(pixels)
    raw = bytearray()
    for row in pixels:
        raw.append(0)
        for r, g, b in row:
            raw += bytes((r, g, b))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as fh:
        fh.write(png)


def main() -> int:
    out = sys.argv[1] if len(sys.argv) > 1 else __file__.replace("make_dial.py", "dial.png")
    pixels = downsample(render_hi(SIZE), SIZE)
    write_png(out, pixels)
    print(f"wrote {out} ({SIZE}x{SIZE})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
