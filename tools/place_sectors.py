#!/usr/bin/env python3
"""Valida la colocación de los sectores y genera sector_placement.json.

Hallazgo: los B3D de ENV ya están en un marco global (no son salas locales).
Los sectores comparten vértices exactos en las fronteras, así que el
transform de cada sector es la identidad.  Este script lo comprueba y deja
un JSON con bounds, vecinos y el método usado.

Uso:
    python3 tools/place_sectors.py --env iso_extracted/ENV \
        --out web_viewer/assets/sector_placement.json
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from b3d import B3D

# Redondeo en metros para comparar vértices de frontera.
ROUND = 1.0


def road_points(b3d: B3D) -> set[tuple[float, float, float]]:
    pts: set[tuple[float, float, float]] = set()
    for mesh in b3d.meshes:
        mat = b3d.materials[mesh.material].lower() if mesh.material < len(b3d.materials) else ""
        if not any(k in mat for k in ("road", "asf", "dor", "trassa")):
            continue
        for x, y, z in mesh.world_positions():
            if y < -1000:
                continue
            pts.add((round(x / ROUND) * ROUND, round(y / ROUND) * ROUND, round(z / ROUND) * ROUND))
    return pts


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", default="iso_extracted/ENV")
    ap.add_argument("--out", default="web_viewer/assets/sector_placement.json")
    args = ap.parse_args()

    env = Path(args.env)
    sectors: dict[str, B3D] = {}
    points: dict[str, set[tuple[float, float, float]]] = {}
    for path in sorted(env.glob("*.b3d")):
        name = path.stem.lower()
        b3d = B3D(path)
        sectors[name] = b3d
        points[name] = road_points(b3d)

    shared: dict[tuple[str, str], int] = {}
    neighbors: dict[str, set[str]] = defaultdict(set)
    for a, b in combinations(sorted(points), 2):
        n = len(points[a] & points[b])
        if n >= 2:
            shared[(a, b)] = n
            neighbors[a].add(b)
            neighbors[b].add(a)

    out_sectors = {}
    for name, b3d in sectors.items():
        xs = []
        ys = []
        zs = []
        for mesh in b3d.meshes:
            for x, y, z in mesh.world_positions():
                if y < -1000:
                    continue
                xs.append(x)
                ys.append(y)
                zs.append(z)
        if not xs:
            continue
        out_sectors[name] = {
            "transform": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
            "bounds": {
                "min": [min(xs), min(ys), min(zs)],
                "max": [max(xs), max(ys), max(zs)],
            },
            "neighbors": sorted(neighbors.get(name, ())),
            "sharedRoadPoints": {
                other: shared.get(tuple(sorted((name, other))), 0)
                for other in sorted(neighbors.get(name, ()))
            },
        }

    result = {
        "version": 1,
        "method": "identity",
        "explanation": (
            "Los B3D de ENV ya están en un marco global y comparten vértices de "
            "frontera; no requieren transform por sector. El grafo .way usa otro "
            "marco y se trata como capa de navegación separada."
        ),
        "roundingMeters": ROUND,
        "counts": {
            "sectors": len(out_sectors),
            "neighborPairs": len(shared),
        },
        "pairs": [
            {"a": a, "b": b, "sharedPoints": n}
            for (a, b), n in sorted(shared.items(), key=lambda kv: -kv[1])
        ],
        "sectors": out_sectors,
    }

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(f"sector_placement: {len(out_sectors)} sectores, {len(shared)} pares vecinos -> {out}")
    for pair in result["pairs"][:12]:
        print(f"  {pair['a']} <-> {pair['b']}: {pair['sharedPoints']} vértices")


if __name__ == "__main__":
    main()
