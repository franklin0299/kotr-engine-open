#!/usr/bin/env python3
"""Export one KOTR sector (B3D buildings + WAY roads) to Wavefront OBJ.

Usage:
    python3 tools/export_sector.py iso_extracted/ENV/aa.b3d --out export/aa.obj
"""
from __future__ import annotations

import argparse
import struct
from pathlib import Path

from b3d import B3D


def chunks(data: bytes, start: int, end: int):
    p = start
    while p + 8 <= end:
        tag = data[p:p + 4]
        size = struct.unpack_from("<I", data, p + 4)[0]
        payload = p + 8
        if payload + size > end:
            break
        yield tag, payload, size
        p = (payload + size + 3) & ~3


def parse_way(path: Path):
    """Return a list of road polylines in world (x, z, -y) metres.

    The .way container is WTWR -> GDAT -> many GROM room groups.  Each GROM
    has RNOD nodes and RSEG road segments; a RSEG contains a VDAT vertex
    list.  Way X/Y are kilometres and Z is the road height.
    """
    data = path.read_bytes()
    segments: list[list[tuple[float, float, float]]] = []
    rooms: list[tuple[float, float, float]] = []

    for tag, payload, size in chunks(data, 0, len(data)):
        if tag != b"WTWR":
            continue
        for t2, p2, s2 in chunks(data, payload, payload + size):
            if t2 != b"GDAT":
                continue
            for t3, p3, s3 in chunks(data, p2, p2 + s2):
                if t3 != b"GROM":
                    continue
                for t4, p4, s4 in chunks(data, p3, p3 + s3):
                    if t4 == b"RSEG":
                        for t5, p5, s5 in chunks(data, p4, p4 + s4):
                            if t5 != b"VDAT":
                                continue
                            count = struct.unpack_from("<I", data, p5)[0]
                            pts = []
                            for i in range(count):
                                o = p5 + 4 + i * 24
                                if o + 24 > p5 + s5:
                                    break
                                x, y, z = struct.unpack_from("<3f", data, o + 4)[0], struct.unpack_from("<f", data, o + 12)[0], struct.unpack_from("<f", data, o + 20)[0]
                                pts.append((x * 1000.0, z, -y * 1000.0))
                            if len(pts) > 1:
                                segments.append(pts)
                    elif t4 == b"RNOD":
                        for t5, p5, s5 in chunks(data, p4, p4 + s4):
                            if t5 == b"POSN" and s5 >= 24:
                                x = struct.unpack_from("<f", data, p5 + 4)[0]
                                y = struct.unpack_from("<f", data, p5 + 12)[0]
                                z = struct.unpack_from("<f", data, p5 + 20)[0]
                                rooms.append((x * 1000.0, z, -y * 1000.0))
    return segments, rooms


def export(sector: B3D, segments, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    mtl = out_path.with_suffix(".mtl")
    with out_path.open("w", encoding="utf-8") as f:
        f.write(f"# {sector.path.name}\nmtllib {mtl.name}\n")
        vbase = 1
        for mi, mesh in enumerate(sector.meshes):
            name = sector.materials[mesh.material] if mesh.material < len(sector.materials) else f"mat_{mesh.material}"
            f.write(f"o {out_path.stem}_{mi}_{name}\nusemtl {name}\n")
            for x, y, z in mesh.world_positions():
                f.write(f"v {x:.5f} {y:.5f} {z:.5f}\n")
            for i in range(0, len(mesh.indices), 3):
                a, b, c = mesh.indices[i:i + 3]
                f.write(f"f {vbase + a} {vbase + b} {vbase + c}\n")
            vbase += len(mesh.vertices.positions)

        f.write("o roads\nusemtl road\n")
        for pts in segments:
            for x, y, z in pts:
                f.write(f"v {x:.5f} {y + 0.35:.5f} {z:.5f}\n")
            for i in range(len(pts) - 2):
                f.write(f"f {vbase + i} {vbase + i + 1} {vbase + i + 2}\n")
            vbase += len(pts)

    with mtl.open("w", encoding="utf-8") as f:
        for name in sector.materials:
            f.write(f"newmtl {name}\nKd 0.72 0.72 0.72\n\n")
        f.write("newmtl road\nKd 0.18 0.19 0.21\n\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("sector", help="path to ENV/xx.b3d")
    ap.add_argument("--way", help="path to ENV/xx.way (default: next to the B3D)")
    ap.add_argument("--out", help="output OBJ (default: export/<name>.obj)")
    args = ap.parse_args()
    b3d_path = Path(args.sector)
    way_path = Path(args.way) if args.way else b3d_path.with_suffix(".way")
    out = Path(args.out) if args.out else Path("export") / (b3d_path.stem + ".obj")
    sector = B3D(b3d_path)
    segments, rooms = parse_way(way_path) if way_path.exists() else ([], [])
    export(sector, segments, out)
    print(f"{b3d_path.name}: {len(sector.meshes)} meshes, "
          f"{sum(len(m.indices) // 3 for m in sector.meshes)} tris, "
          f"{len(segments)} road segments, {len(rooms)} nodes -> {out}")


if __name__ == "__main__":
    main()
