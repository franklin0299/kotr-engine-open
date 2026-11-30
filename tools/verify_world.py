#!/usr/bin/env python3
"""Verifica la integridad de los assets generados por build_assets.py.

Uso:
    python3 tools/verify_world.py --assets web_viewer/assets
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets", default="web_viewer/assets")
    args = ap.parse_args()
    root = Path(args.assets)

    errors: list[str] = []
    warnings: list[str] = []

    world_path = root / "world.json"
    if not world_path.exists():
        print(f"ERROR: falta {world_path}")
        sys.exit(1)
    world = json.loads(world_path.read_text(encoding="utf-8"))
    sectors = world.get("sectors", {})
    if len(sectors) != 39:
        errors.append(f"se esperaban 39 sectores, hay {len(sectors)}")

    textures_path = root / "textures.json"
    textures = {}
    if textures_path.exists():
        textures = json.loads(textures_path.read_text(encoding="utf-8")).get("textures", {})
    else:
        warnings.append("no hay textures.json")

    total_tris = 0
    total_mats = 0
    total_bytes = 0
    for name, meta in sorted(sectors.items()):
        jpath = root / meta["json"]
        bpath = root / meta["bin"]
        if not jpath.exists():
            errors.append(f"{name}: falta {jpath}")
            continue
        if not bpath.exists():
            errors.append(f"{name}: falta {bpath}")
            continue
        pack = json.loads(jpath.read_text(encoding="utf-8"))
        expected = pack["vertexCount"] * pack["vertexStride"] + pack["indexCount"] * 4
        actual = bpath.stat().st_size
        if expected != actual:
            errors.append(f"{name}: bin {actual} B, esperado {expected} B")
        total_bytes += actual
        total_tris += pack["triangles"]
        total_mats += len(pack["materials"])

        cursor = 0
        for mat in pack["materials"]:
            if mat["firstIndex"] != cursor:
                errors.append(f"{name}/{mat['name']}: firstIndex {mat['firstIndex']} != {cursor}")
            cursor += mat["indexCount"]
            tex = mat.get("texture")
            if tex and tex not in textures:
                warnings.append(f"{name}/{mat['name']}: textura {tex} sin índice")
        if cursor != pack["indexCount"]:
            errors.append(f"{name}: índices de materiales {cursor} != {pack['indexCount']}")

        for key in ("min", "max"):
            if len(pack["bounds"][key]) != 3:
                errors.append(f"{name}: bounds.{key} inválido")

        hf = pack.get("heightField")
        if hf:
            hpath = root / hf["file"]
            if not hpath.exists():
                errors.append(f"{name}: falta {hpath}")
            else:
                expected_h = hf["width"] * hf["height"] * 2
                if hpath.stat().st_size != expected_h:
                    errors.append(f"{name}: heightfield {hpath.stat().st_size} B, esperado {expected_h} B")
            cov = hf.get("coverageFile")
            if cov:
                cpath = root / cov
                if not cpath.exists():
                    errors.append(f"{name}: falta {cpath}")
                elif cpath.stat().st_size != hf["width"] * hf["height"]:
                    errors.append(f"{name}: coverage {cpath.stat().st_size} B, esperado {hf['width'] * hf['height']} B")

    missing_textures = 0
    for key, tex in textures.items():
        if not (root / tex["file"]).exists():
            missing_textures += 1
    if missing_textures:
        errors.append(f"{missing_textures} texturas del índice no existen en disco")

    vehicles = {}
    vpath = root / "vehicles.json"
    if vpath.exists():
        vehicles = json.loads(vpath.read_text(encoding="utf-8")).get("vehicles", {})
        for name, rec in vehicles.items():
            jpath = root / rec["json"]
            bpath = root / rec["bin"]
            if not jpath.exists():
                errors.append(f"vehículo {name}: falta {jpath}")
                continue
            if not bpath.exists():
                errors.append(f"vehículo {name}: falta {bpath}")
                continue
            vpack = json.loads(jpath.read_text(encoding="utf-8"))
            expected_v = vpack["vertexCount"] * vpack["vertexStride"] + vpack["indexCount"] * 4
            if bpath.stat().st_size != expected_v:
                errors.append(f"vehículo {name}: bin {bpath.stat().st_size} B, esperado {expected_v} B")
            for mat in vpack["materials"]:
                tex = mat.get("texture")
                if tex and tex not in textures:
                    warnings.append(f"vehículo {name}/{mat['name']}: textura {tex} sin índice")

    way_path = root / "way_graph.json"
    way = json.loads(way_path.read_text(encoding="utf-8")) if way_path.exists() else {}
    if not way:
        warnings.append("no hay way_graph.json")
    else:
        if way.get("counts", {}).get("sectors") != 39:
            errors.append("way_graph: no cubre 39 sectores")

    minimap = world.get("minimap")
    if not minimap or not (root / minimap["file"]).exists():
        warnings.append("no hay minimapa")

    print(f"sectores: {len(sectors)}")
    print(f"triángulos: {total_tris}")
    print(f"materiales (por sector): {total_mats}")
    print(f"árboles t40: {world.get('counts', {}).get('trees', 0)}")
    print(f"geometría: {total_bytes / 1048576:.2f} MB")
    print(f"texturas: {len(textures)} ({missing_textures} ausentes)")
    if vehicles:
        print(f"vehículos: {len(vehicles)} ({', '.join(sorted(vehicles))})")
    if way:
        print(f"way: {way['counts']['segments']} tramos, {way['counts']['points']} puntos, "
              f"{way['counts']['components']} componentes")
    for w in warnings:
        print(f"AVISO: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    if errors:
        sys.exit(1)
    print("OK")


if __name__ == "__main__":
    main()
