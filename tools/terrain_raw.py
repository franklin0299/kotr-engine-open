"""Decodifica las capas de terreno del motor: ENV/terrain0..2.raw.

Formato verificado en runtime (2001, DirectDraw + MSVC):

- Fichero de 132.098 B = 257 x 257 muestras de 2 B.
- El byte alto repite al bajo (0x8888, 0x9b9b...): el dato real son 8 bits
  guardados en una superficie de 16.
- **Son heightmaps**, no mascaras.  El motor los convierte con:

      h = (v16 / 65535 - 0.5) * 100 + 474.9

  donde ``v16`` es la muestra de 16 bits (byte * 257).  Equivalente:

      h = (byte / 255 - 0.5) * 100 + 474.9

  Las constantes estan en `King.exe` en .rdata:
  `0x652220` = 1/65535, `0x64b248` = 0.5, `0x64b2e8` = 100.0,
  `0x652218` = 474.9.  Ver `docs/terrain-engine.md`.

- Region generada: X 2050..5050, Z 3000..6000 (mundo), teselas de 1 km,
  celda 3,90625 m (3000 / 768).

Comprobado contra un volcado de memoria del juego: error maximo 0,0000 m.

Uso:

    python3 tools/terrain_raw.py --raw iso_extracted/ENV --out preview
    python3 tools/terrain_raw.py --raw iso_extracted/ENV --out preview --verify
"""

from __future__ import annotations

import argparse
import json
import math
import struct
from pathlib import Path

from PIL import Image

WIDTH = 257
HEIGHT = 257
SAMPLES = ("terrain0", "terrain1", "terrain2")

# Constantes del decodificador original.
HEIGHT_SCALE = 100.0
HEIGHT_OFFSET = 474.9
NORMALIZE = 65535.0
CENTER = 0.5

# Region que genera el motor (mundo).
REGION = {
    "minX": 2050.0,
    "maxX": 5050.0,
    "minZ": 3000.0,
    "maxZ": 6000.0,
    "cell": 3000.0 / 768.0,
    "tileSamples": WIDTH,
}


def height(value: int) -> float:
    # value es la muestra de 8 bits; el motor usa v16 = value * 257.
    return (value / 255.0 - CENTER) * HEIGHT_SCALE + HEIGHT_OFFSET


def decode(path: Path) -> list[list[int]]:
    """Devuelve la matriz 257x257 de muestras de 8 bits."""
    data = path.read_bytes()
    expected = WIDTH * HEIGHT * 2
    if len(data) != expected:
        raise ValueError(f"{path.name}: {len(data)} B, esperado {expected} B")
    values = bytearray(WIDTH * HEIGHT)
    for i in range(WIDTH * HEIGHT):
        hi = data[i * 2 + 1]
        lo = data[i * 2]
        if hi != lo:
            raise ValueError(f"{path.name}: muestra {i} no es 8 bits ({hi:#x} != {lo:#x})")
        values[i] = lo
    return [list(values[j * WIDTH:(j + 1) * WIDTH]) for j in range(HEIGHT)]


def stats(rows: list[list[int]]) -> dict:
    flat = [v for row in rows for v in row]
    hs = [height(v) for v in flat]
    mean = sum(flat) / len(flat)
    var = sum((v - mean) ** 2 for v in flat) / len(flat)
    h = sum(abs(row[i] - row[i - 1]) for row in rows for i in range(1, WIDTH))
    v = sum(abs(rows[j][i] - rows[j - 1][i]) for j in range(1, HEIGHT) for i in range(WIDTH))
    return {
        "min": min(flat),
        "max": max(flat),
        "mean": round(mean, 2),
        "std": round(var ** 0.5, 2),
        "unique": len(set(flat)),
        "diff_h": round(h / (HEIGHT * (WIDTH - 1)), 2),
        "diff_v": round(v / ((HEIGHT - 1) * WIDTH), 2),
        "heightMin": round(min(hs), 2),
        "heightMax": round(max(hs), 2),
    }


def hillshade(rows: list[list[int]], scale: int = 2) -> Image.Image:
    """Sombreado del heightmap con una rampa de color tierra."""
    lo = min(min(r) for r in rows)
    hi = max(max(r) for r in rows)
    span = (hi - lo) or 1
    img = Image.new("RGB", (WIDTH, HEIGHT))
    px = img.load()
    for j in range(HEIGHT):
        for i in range(WIDTH):
            h = rows[j][i]
            hx = rows[j][min(WIDTH - 1, i + 1)] - rows[j][max(0, i - 1)]
            hz = rows[min(HEIGHT - 1, j + 1)][i] - rows[max(0, j - 1)][i]
            # Normal aproximada (el eje Y del heightmap es la profundidad).
            nx, ny, nz = -hx * 0.5, 1.0, -hz * 0.5
            length = math.sqrt(nx * nx + ny * ny + nz * nz)
            nx, ny, nz = nx / length, ny / length, nz / length
            light = max(0.0, nx * 0.45 + ny * 0.8 + nz * 0.35)
            t = (h - lo) / span
            base = (int(96 + 70 * t), int(112 + 46 * t), int(74 + 26 * t))
            px[i, j] = tuple(min(255, int(c * (0.35 + 0.8 * light))) for c in base)
    return img.resize((WIDTH * scale, HEIGHT * scale), Image.NEAREST)


def verify(dumps: Path, raw_dir: Path) -> None:
    """Compara cada capa con el volcado de memoria del juego."""
    for k in range(3):
        path = dumps / f"tile{k}.bin"
        if not path.exists():
            print(f"verify: falta {path}")
            continue
        data = path.read_bytes()
        raw = decode(raw_dir / f"{SAMPLES[k]}.raw")
        worst = 0.0
        for j in range(HEIGHT):
            for i in range(WIDTH):
                game = struct.unpack_from("<f", data, (j * WIDTH + i) * 16)[0]
                worst = max(worst, abs(game - height(raw[j][i])))
        print(f"verify tile{k}: error maximo {worst:.6f} m")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--raw", default="iso_extracted/ENV", help="carpeta con terrain*.raw")
    ap.add_argument("--out", default="preview", help="carpeta de salida")
    ap.add_argument("--dumps", default="analysis/dumps", help="volcados del juego")
    ap.add_argument("--verify", action="store_true", help="comparar con analysis/dumps")
    args = ap.parse_args()

    raw_dir = Path(args.raw)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    panels: list[Image.Image] = []
    heights: list[list[float]] = []
    report: dict = {}
    for name in SAMPLES:
        rows = decode(raw_dir / f"{name}.raw")
        report[name] = stats(rows)
        panels.append(hillshade(rows))
        heights.append([[height(v) for v in row] for row in rows])
        print(f"{name}: {report[name]}")

    sheet = Image.new("RGB", (WIDTH * 3 + 8, HEIGHT), (24, 24, 24))
    for i, img in enumerate(panels):
        sheet.paste(img, (i * (WIDTH + 4), 0))
    sheet.save(out_dir / "terrain_heights.png")

    meta = {
        "layout": {"width": WIDTH, "height": HEIGHT, "bits": 8},
        "decode": {
            "formula": "h = (v16/65535 - 0.5) * 100 + 474.9",
            "scale": HEIGHT_SCALE,
            "offset": HEIGHT_OFFSET,
        },
        "region": REGION,
        "layers": report,
    }
    (out_dir / "terrain_heights.json").write_text(json.dumps(meta, indent=2) + "\n")

    if args.verify:
        verify(Path(args.dumps), raw_dir)

    print(f"Escrito {out_dir/'terrain_heights.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
