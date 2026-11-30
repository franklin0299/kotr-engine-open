#!/usr/bin/env python3
"""Extract RGB565 textures from a KOTR .res container.

The .res file starts with a small ASCII directory:

    PALETTEFILES 0
    SOUNDFILES 0
    BACKFILES 0
    MASKFILES 0
    TEXTUREFILES 73
    txr\\glow_r.txr ...

Each texture entry is:

    name\\0
    u32 entry_size
    18-byte header (width at +12, height at +14, both u16)
    'LOFF' u32 4  u32 pixel_bytes_plus_30
    pixel data (RGB565 little-endian)
    'PFRM' u32 28  palette/frame data
    'ENDR' u32 0

Usage:
    python3 tools/res_textures.py iso_extracted/ENV/aa.res --out export/aa_textures
"""
from __future__ import annotations

import argparse
import struct
from pathlib import Path

from PIL import Image


def read_cstr(data: bytes, off: int) -> tuple[str, int]:
    end = data.find(b"\0", off)
    if end < 0:
        raise ValueError("unterminated string")
    return data[off:end].decode("latin1"), end + 1


def rgb565_to_rgba(pixels: bytes) -> bytes:
    out = bytearray(len(pixels) // 2 * 4)
    j = 0
    for i in range(0, len(pixels) - 1, 2):
        v = pixels[i] | (pixels[i + 1] << 8)
        r = ((v >> 11) & 0x1F) * 255 // 31
        g = ((v >> 5) & 0x3F) * 255 // 63
        b = (v & 0x1F) * 255 // 31
        out[j:j + 4] = bytes((r, g, b, 255))
        j += 4
    return bytes(out)


def extract(res_path: Path, out_dir: Path, limit: int | None = None) -> int:
    data = res_path.read_bytes()
    out_dir.mkdir(parents=True, exist_ok=True)

    # Read the ASCII header lines until TEXTUREFILES.
    pos = 0
    tex_count = None
    while pos < len(data):
        line, next_pos = read_cstr(data, pos)
        if line.startswith("TEXTUREFILES"):
            tex_count = int(line.split()[1])
            pos = next_pos
            break
        pos = next_pos
    if tex_count is None:
        raise ValueError("TEXTUREFILES not found")

    written = 0
    for _ in range(tex_count):
        if pos >= len(data):
            break
        name, pos = read_cstr(data, pos)
        if pos + 4 > len(data):
            break
        entry_size = struct.unpack_from("<I", data, pos)[0]
        header = pos + 4
        if header + 18 > len(data) or entry_size < 74:
            break
        width = struct.unpack_from("<H", data, header + 12)[0]
        height = struct.unpack_from("<H", data, header + 14)[0]
        loff = struct.unpack_from("<I", data, header + 26)[0]
        pixel_bytes = loff - 30
        pixels_off = header + 30
        expected = width * height * 2
        if pixel_bytes <= 0 or pixels_off + min(pixel_bytes, expected) > len(data):
            pos = header + entry_size
            continue
        # ter000/ter100 carry mipmaps after the base level; use the base.
        pixels = data[pixels_off:pixels_off + min(pixel_bytes, expected)]
        if width * height * 2 != len(pixels):
            side = int((len(pixels) // 2) ** 0.5)
            if side * side * 2 == len(pixels):
                width = height = side
        if width * height * 2 == len(pixels):
            img = Image.frombytes("RGBA", (width, height), rgb565_to_rgba(pixels))
            safe = name.replace("\\", "_").replace("/", "_")
            if not safe.lower().endswith(".png"):
                safe += ".png"
            img.save(out_dir / safe)
            written += 1
            if limit and written >= limit:
                break
        pos = header + entry_size
    return written


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("res", help="path to .res")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--limit", type=int, help="only extract N textures")
    args = ap.parse_args()
    n = extract(Path(args.res), Path(args.out), args.limit)
    print(f"{args.res}: {n} textures -> {args.out}")


if __name__ == "__main__":
    main()
