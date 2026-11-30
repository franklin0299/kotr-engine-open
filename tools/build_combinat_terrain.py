"""Genera la capa de terreno del combinat a partir de terrain0..2.raw.

El motor crea una región de 3 x 3 km (X 2050..5050, Z 3000..6000).  Cada
muestra de 8 bits decodifica a metros con:

    h = (v / 255 - 0.5) * 100 + 474.9

Modos:

  tile     Repite la tesela base (terrain2.raw) 3x3. Es lo que hace el motor.
  mapped   Usa la selección de las 3 capas por bloques (768 x 768) y la
           reduce a la rejilla de salida.  Más variado pero con costuras.
  stretch  Reproduce el primer prototipo (escala 3x): el patrón se ve más
           grande y continuo, pero no es fiel.

Uso:

    python3 tools/build_combinat_terrain.py --mode all \
        --raw iso_extracted/ENV --out web_viewer/assets/terrain
"""

from __future__ import annotations

import argparse
import json
import math
import struct
from pathlib import Path

from PIL import Image

TILE = 257
TILE_CELLS = 256
TILE_SIZE = 1000.0  # metros que cubre una tesela
REGION = {
    "minX": 2050.0,
    "minZ": 3000.0,
    "size": 3000.0,
}
OUT_SIZE = 384
FILES = {"tile": "combinat", "mapped": "combinat_mapped", "stretch": "combinat_stretch"}


def decode(path: Path) -> list[int]:
    data = path.read_bytes()
    if len(data) != TILE * TILE * 2:
        raise ValueError(f"{path.name}: {len(data)} B")
    return [data[i * 2] for i in range(TILE * TILE)]


def height(value: int) -> float:
    return (value / 255.0 - 0.5) * 100.0 + 474.9


def select(u: int, v: int) -> int:
    """Selección de capa del motor (0x614960)."""
    t = u // TILE
    w = v // TILE
    if t == 3 or w == 3:
        return 1
    if 2 - t == w:
        if t == 0 and w == 2:
            return 1 if (0x303 - v) <= (0x101 - u) else 0
        if t == 2 and w == 0:
            return 1 if (0x303 - u) <= (0x101 - v) else 0
        return 0
    return 2


def sample(mode: str, raws: list[list[int]], u: float, v: float) -> float:
    iu = int(u)
    iv = int(v)
    if mode == "tile":
        return height(raws[2][(iu % TILE_CELLS) * TILE + (iv % TILE_CELLS)])
    if mode == "mapped":
        a = select(iu, iv)
        return height(raws[a][(iu % TILE) * TILE + (iv % TILE)])
    if mode == "stretch":
        return height(raws[2][(iu % TILE_CELLS) * TILE + (iv % TILE_CELLS)])
    raise ValueError(mode)


def build(mode: str, raws: list[list[int]], n: int) -> tuple[list[float], float, float, float]:
    cell = REGION["size"] / n
    if mode == "mapped":
        # La rejilla real del motor es de 768 muestras (celda 3,90625 m).
        step = REGION["size"] / 768.0
    elif mode == "stretch":
        # Prototipo antiguo: dividía por el tamaño de región en vez de la tesela.
        step = REGION["size"] / TILE_CELLS
    else:
        step = TILE_SIZE / TILE_CELLS

    us = [i * cell / step for i in range(n)]
    # El motor indexa en coordenadas B3D (y = -z del mundo), así que la
    # fila 0 (z = minZ) se muestrea en el extremo opuesto de la tesela.
    vs = [(REGION["size"] - j * cell) / step for j in range(n)]

    heights = [0.0] * (n * n)
    lo = 1e9
    hi = -1e9
    for j, v in enumerate(vs):
        for i, u in enumerate(us):
            h = sample(mode, raws, u, v)
            heights[j * n + i] = h
            lo = min(lo, h)
            hi = max(hi, h)
    return heights, cell, lo, hi


def hillshade(heights: list[float], n: int, lo: float, hi: float) -> Image.Image:
    img = Image.new("RGB", (n, n))
    px = img.load()
    for j in range(n):
        for i in range(n):
            h = heights[j * n + i]
            hx = heights[j * n + min(n - 1, i + 1)] - heights[j * n + max(0, i - 1)]
            hz = heights[min(n - 1, j + 1) * n + i] - heights[max(0, j - 1) * n + i]
            nx, ny, nz = -hx * 0.5, 1.0, -hz * 0.5
            length = math.sqrt(nx * nx + ny * ny + nz * nz)
            nx, ny, nz = nx / length, ny / length, nz / length
            light = max(0.0, nx * 0.45 + ny * 0.8 + nz * 0.35)
            t = (h - lo) / ((hi - lo) or 1)
            base = (int(96 + 70 * t), int(112 + 46 * t), int(74 + 26 * t))
            px[i, j] = tuple(min(255, int(c * (0.35 + 0.8 * light))) for c in base)
    return img


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--raw", default="iso_extracted/ENV")
    ap.add_argument("--out", default="web_viewer/assets/terrain")
    ap.add_argument("--size", type=int, default=OUT_SIZE)
    ap.add_argument("--mode", choices=("tile", "mapped", "stretch", "all"), default="all")
    args = ap.parse_args()

    modes = ("tile", "mapped", "stretch") if args.mode == "all" else (args.mode,)
    raw_dir = Path(args.raw)
    raws = [decode(raw_dir / f"terrain{k}.raw") for k in range(3)]
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    preview_dir = Path("preview")
    preview_dir.mkdir(parents=True, exist_ok=True)

    for mode in modes:
        n = args.size
        heights, cell, lo, hi = build(mode, raws, n)
        name = FILES[mode]
        bin_path = out_dir / f"{name}.bin"
        bin_path.write_bytes(struct.pack(f"<{n * n}f", *heights))
        meta = {
            "name": "combinat",
            "mode": mode,
            "file": f"terrain/{name}.bin",
            "source": "ENV/terrain2.raw" if mode != "mapped" else "ENV/terrain0..2.raw",
            "decode": "h = (v/255 - 0.5) * 100 + 474.9",
            "minX": REGION["minX"],
            "minZ": REGION["minZ"],
            "maxX": REGION["minX"] + REGION["size"],
            "maxZ": REGION["minZ"] + REGION["size"],
            "width": n,
            "height": n,
            "cell": cell,
            "minY": round(lo, 2),
            "maxY": round(hi, 2),
        }
        (out_dir / f"{name}.json").write_text(json.dumps(meta, indent=2) + "\n")

        img = hillshade(heights, n, lo, hi)
        preview = preview_dir / ("combinat_terrain.png" if mode == "tile" else f"combinat_terrain_{mode}.png")
        img.save(preview)
        print(f"{mode:8} {n}x{n} celda {cell:.4f} alturas {lo:.1f}..{hi:.1f} -> {bin_path.name} / {preview.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
