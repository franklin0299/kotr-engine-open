#!/usr/bin/env python3
"""Audita la cobertura geométrica de los B3D frente a los assets generados.

Para cada sector informa de:

    t35    triángulos de bloques 35 (geometría base)
    t8     triángulos de bloques 8 visibles (carreteras, vallas, bosque...)
    inst   triángulos de copias t18/t24 ya colocadas
    full   lo que debería generar la fase 2 (t35 + t8 + instancias)
    built  triángulos del JSON que está usando el visor
    delta  built - esperado según la fase

La fase 1 solo activa el parseo de t8 en todos los sectores; la fase 2 añade
la resolución global de conectores t18/espacios t24.

Uso:
    python3 tools/audit_map.py --stage 1 --check
    python3 tools/audit_map.py --stage 2 --check --json /tmp/opencode/map.json
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from b3d import B3D
from build_assets import (
    HIDDEN_Y,
    HIDDEN_Y_MAX,
    common_props,
    poly8_mesh_visible,
)


def triangles(mesh) -> int:
    """Triángulos que build_assets.py conserva (índices válidos y sin y oculta)."""
    positions = mesh.world_positions()
    count = 0
    for i in range(0, len(mesh.indices) - 2, 3):
        a, b, c = mesh.indices[i], mesh.indices[i + 1], mesh.indices[i + 2]
        if a >= len(positions) or b >= len(positions) or c >= len(positions):
            continue
        if any(
            not HIDDEN_Y <= positions[k][1] <= HIDDEN_Y_MAX
            for k in (a, b, c)
        ):
            continue
        count += 1
    return count


def near_origin(mesh) -> bool:
    """Prototipo que el motor no dibuja en el origen."""
    positions = mesh.world_positions()
    return bool(positions) and all(
        abs(x) < 300 and abs(z) < 300 and y < 100
        for x, y, z in positions
    )


def sector_audit(
    b3d: B3D,
    external: dict[str, list] | None = None,
    skip_ids: set[int] | None = None,
) -> dict:
    poly8_ids = {id(mesh) for mesh in b3d.meshes8}
    visible = lambda mesh: poly8_mesh_visible(b3d, mesh, poly8_ids)  # noqa: E731

    t35 = sum(triangles(mesh) for mesh in b3d.meshes if not near_origin(mesh))
    t8 = sum(
        triangles(mesh)
        for mesh in b3d.meshes8
        if visible(mesh) and not near_origin(mesh)
    )

    instances = [
        (mesh, matrix)
        for mesh, matrix in b3d.resolve_instances(
            external=external, skip_ids=skip_ids
        )
        if visible(mesh)
    ]
    placed_ids = {id(mesh) for mesh, _ in instances}
    base = [
        mesh for mesh in list(b3d.meshes) + list(b3d.meshes8)
        if visible(mesh)
    ]
    result = [mesh for mesh in base if id(mesh) not in placed_ids]
    result += [replace(mesh, instance=matrix, placed=True) for mesh, matrix in instances]
    full = sum(triangles(mesh) for mesh in result)

    # Conectores que apuntan a otro fichero (COMMON.B3D) o a un espacio ausente.
    names = set()
    stack = [b3d.root]
    while stack:
        node = stack.pop()
        names.add(node.name)
        stack.extend(node.children)
    missing_dest = 0
    missing_space = 0
    connectors = 0
    stack = [b3d.root]
    while stack:
        node = stack.pop()
        if node.type == 18:
            connectors += 1
            space_name, dest_name = b3d._connector_names(node)
            if dest_name and dest_name not in names:
                missing_dest += 1
            elif space_name and space_name != "~" and space_name not in names:
                missing_space += 1
        stack.extend(node.children)

    return {
        "t35": t35,
        "t8": t8,
        "inst": sum(triangles(mesh) for mesh, _ in instances),
        "full": full,
        "connectors": connectors,
        "missingDest": missing_dest,
        "missingSpace": missing_space,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env", default="iso_extracted/ENV")
    parser.add_argument("--common", default="iso_extracted/COMMON")
    parser.add_argument("--assets", default="web_viewer/assets")
    parser.add_argument("--stage", type=int, choices=(1, 2), default=2,
                        help="1: legado t35+t8; 2: completo con instancias y props")
    parser.add_argument("--check", action="store_true",
                        help="sale con error si algún sector no cuadra")
    parser.add_argument("--json", default="",
                        help="guarda el informe completo en este fichero")
    args = parser.parse_args()

    env = Path(args.env)
    common = Path(args.common)
    assets = Path(args.assets)
    external: dict[str, list] = {}
    skip_ids: set[int] = set()
    rows: list[dict] = []
    errors: list[str] = []
    for candidate in (common / "COMMON.B3D", common / "common.b3d"):
        if candidate.exists():
            try:
                external, skip_ids = common_props(B3D(candidate, parse_poly8=True))
            except Exception as exc:
                errors.append(f"COMMON: {exc}")
            break

    for path in sorted(env.glob("*.b3d")):
        sector = path.stem.lower()
        try:
            b3d = B3D(path, parse_poly8=True)
        except Exception as exc:
            errors.append(f"{sector}: {exc}")
            rows.append({"sector": sector, "error": str(exc)})
            continue

        audit = sector_audit(b3d, external, skip_ids)
        # `ap` ya usa instancias desde antes de la fase 2; el resto todavía no.
        instances_active = args.stage == 2 or sector == "ap"
        expected = audit["full"] if instances_active else audit["t35"] + audit["t8"]
        json_path = assets / "sectors" / f"{sector}.json"
        built = None
        if json_path.exists():
            try:
                built = json.loads(json_path.read_text(encoding="utf-8")).get("triangles")
            except Exception as exc:
                errors.append(f"{sector}: no se pudo leer {json_path}: {exc}")

        delta = built - expected if built is not None else None
        rows.append({
            "sector": sector,
            **audit,
            "expected": expected,
            "built": built,
            "delta": delta,
        })
        if built is None:
            errors.append(f"{sector}: falta {json_path}")
        elif delta:
            errors.append(
                f"{sector}: built={built}, esperado={expected}, delta={delta:+d}"
            )

    print(f"{'sector':6} {'t35':>8} {'t8':>7} {'inst':>7} {'full':>8} "
          f"{'esperado':>9} {'built':>8} {'delta':>8} {'sinDest':>8}")
    for row in rows:
        if "error" in row:
            print(f"{row['sector']:6}  ERROR: {row['error']}")
            continue
        built = "-" if row["built"] is None else str(row["built"])
        delta = "-" if row["delta"] is None else f"{row['delta']:+d}"
        print(f"{row['sector']:6} {row['t35']:8d} {row['t8']:7d} "
              f"{row['inst']:7d} {row['full']:8d} {row['expected']:9d} "
              f"{built:>8} {delta:>8} {row['missingDest']:8d}")

    valid = [row for row in rows if "error" not in row]
    if valid:
        print("-" * 88)
        print(f"{'TOTAL':6} {sum(r['t35'] for r in valid):8d} "
              f"{sum(r['t8'] for r in valid):7d} {sum(r['inst'] for r in valid):7d} "
              f"{sum(r['full'] for r in valid):8d} "
              f"{sum(r['expected'] for r in valid):9d} "
              f"{sum((r['built'] or 0) for r in valid):8d} "
              f"{sum((r['delta'] or 0) for r in valid):+8d} "
              f"{sum(r['missingDest'] for r in valid):8d}")

    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps({"stage": args.stage, "sectors": rows}, indent=1),
            encoding="utf-8",
        )
        print(f"Informe: {out}")

    if errors:
        print(f"\n{len(errors)} incidencia(s):", file=sys.stderr)
        for message in errors[:20]:
            print(f"  - {message}", file=sys.stderr)
        if len(errors) > 20:
            print(f"  ... y {len(errors) - 20} más", file=sys.stderr)
        if args.check:
            sys.exit(1)


if __name__ == "__main__":
    main()
