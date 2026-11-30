#!/usr/bin/env python3
"""Construye el grafo global de carreteras a partir de los .way de ENV/.

Salida: web_viewer/assets/way_graph.json

El grafo une los extremos de tramos que coinciden en el espacio (tolerancia
configurable).  Sirve para el minimapa y, en la siguiente fase, para el
tráfico AI.

Uso:
    python3 tools/way_graph.py --env iso_extracted/ENV --out web_viewer/assets/way_graph.json
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

from way import load_all


class UnionFind:
    def __init__(self):
        self.parent: list[int] = []

    def add(self) -> int:
        self.parent.append(len(self.parent))
        return len(self.parent) - 1

    def find(self, a: int) -> int:
        while self.parent[a] != a:
            self.parent[a] = self.parent[self.parent[a]]
            a = self.parent[a]
        return a

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def build(env_dir: Path, tolerance: float = 5.0) -> dict:
    sectors = load_all(env_dir)

    points: list[list[float]] = []
    point_cells: dict[tuple[int, int], list[int]] = defaultdict(list)
    point_sectors: list[set[str]] = []

    def cluster_id(x: float, y: float) -> int:
        cx, cy = int(math.floor(x / tolerance)), int(math.floor(y / tolerance))
        best = None
        best_d = tolerance * tolerance
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for idx in point_cells.get((cx + dx, cy + dy), ()):
                    px, py = points[idx][0], points[idx][1]
                    d = (px - x) ** 2 + (py - y) ** 2
                    if d <= best_d:
                        best_d = d
                        best = idx
        if best is not None:
            return best
        idx = len(points)
        points.append([x, y, 0.0])
        point_cells[(cx, cy)].append(idx)
        point_sectors.append(set())
        return idx

    segments: list[dict] = []
    sector_segments: dict[str, list[int]] = {}
    sector_names: dict[str, list[str]] = {}
    room_points: list[dict] = []

    for sector, rooms in sectors.items():
        seg_ids: list[int] = []
        room_names: list[str] = []
        for room in rooms:
            room_names.append(room.name)
            for seg in room.segments:
                ids: list[int] = []
                for x, y, z in seg.points:
                    idx = cluster_id(x, y)
                    # altura: media de los puntos que caen en el mismo nodo
                    if points[idx][2] == 0.0:
                        points[idx][2] = z
                    point_sectors[idx].add(sector)
                    if not ids or ids[-1] != idx:
                        ids.append(idx)
                if len(ids) < 2:
                    continue
                seg_id = len(segments)
                segments.append({
                    "sector": sector,
                    "room": room.name,
                    "points": ids,
                    "attrs": list(seg.attrs),
                    "kind": seg.kind,
                    "width": seg.width,
                })
                seg_ids.append(seg_id)
        sector_segments[sector] = seg_ids
        sector_names[sector] = room_names
        room_points.append({"sector": sector, "rooms": len(rooms)})

    # Adyacencia sector <-> sector a través de nodos compartidos.
    node_sectors: dict[int, set[str]] = defaultdict(set)
    for idx in range(len(points)):
        for sector in point_sectors[idx]:
            node_sectors[idx].add(sector)
    adjacency: dict[str, set[str]] = defaultdict(set)
    for idx, secs in node_sectors.items():
        if len(secs) < 2:
            continue
        ordered = sorted(secs)
        for i in range(len(ordered)):
            for j in range(i + 1, len(ordered)):
                adjacency[ordered[i]].add(ordered[j])
                adjacency[ordered[j]].add(ordered[i])

    # Componentes conexas.
    uf = UnionFind()
    for _ in range(len(points)):
        uf.add()
    for seg in segments:
        first = seg["points"][0]
        for other in seg["points"][1:]:
            uf.union(first, other)
    comp_count: dict[int, int] = defaultdict(int)
    for idx in range(len(points)):
        comp_count[uf.find(idx)] += 1
    components = sorted(comp_count.values(), reverse=True)

    bounds = {
        "min": [min(p[0] for p in points), 0.0, min(p[1] for p in points)],
        "max": [max(p[0] for p in points), 0.0, max(p[1] for p in points)],
    }

    out = {
        "version": 1,
        "units": "meters",
        "note": "Coordenadas del .way (x,y en metros; z = altura del .way).",
        "tolerance": tolerance,
        "bounds": bounds,
        "counts": {
            "sectors": len(sectors),
            "points": len(points),
            "segments": len(segments),
            "components": len(components),
        },
        "points": points,
        "segments": [seg["points"] for seg in segments],
        "segmentMeta": [
            {"sector": seg["sector"], "room": seg["room"], "attrs": seg["attrs"],
             "kind": seg["kind"], "width": seg["width"]}
            for seg in segments
        ],
        "sectors": {
            sector: {
                "segments": sector_segments[sector],
                "rooms": sector_names[sector],
                "neighbors": sorted(adjacency.get(sector, ())),
            }
            for sector in sorted(sectors)
        },
        "adjacency": {sector: sorted(v) for sector, v in sorted(adjacency.items())},
        "components": components,
    }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", default="iso_extracted/ENV")
    ap.add_argument("--out", default="web_viewer/assets/way_graph.json")
    ap.add_argument("--tolerance", type=float, default=5.0,
                    help="distancia en metros para unir extremos (por defecto 5)")
    args = ap.parse_args()

    graph = build(Path(args.env), args.tolerance)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(graph, separators=(",", ":")), encoding="utf-8")
    c = graph["counts"]
    print(f"way_graph: {c['sectors']} sectores, {c['points']} puntos, "
          f"{c['segments']} tramos, {c['components']} componentes -> {out}")
    print("adyacencia:")
    for sector, neighbors in graph["adjacency"].items():
        if neighbors:
            print(f"  {sector}: {', '.join(neighbors)}")


if __name__ == "__main__":
    main()
