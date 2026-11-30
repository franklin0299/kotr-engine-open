"""Exporta los prototipos del aeropuerto de `ap` para el editor de colocación.

El motor coloca estos modelos con los scripts de módulo (SDTE).  Como aún no
están decodificados, el editor permite moverlos a mano y guardar un JSON con
las transformaciones; con ese JSON ajustamos la tabla `PROTO_PLACEMENTS` de
`tools/build_assets.py`.

Uso:

    python3 tools/build_edit_props.py --env iso_extracted/ENV \
        --out web_viewer/assets/edit
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from b3d import B3D  # noqa: E402
from build_assets import PROTO_PLACEMENTS, material_color, transform_normal  # noqa: E402

NAMES = (
    "AirportTerminal",
    "AirportAngar",
    "AirportTower",
    "AirportFuel",
    "AirportVyshka",
    "store_ap",
    "APZ001",
    "APZ002",
    "APTR0",
    "APTR2",
    "APRAD1",
)


def collect(b3d: B3D, names: tuple[str, ...]) -> dict:
    by_name: dict[str, list] = {n: [] for n in names}
    for mesh in b3d.meshes:
        if mesh.node_name in by_name:
            by_name[mesh.node_name].append(mesh)

    objects = []
    for name in names:
        meshes = by_name.get(name) or []
        if not meshes:
            continue
        xs: list[float] = []
        ys: list[float] = []
        zs: list[float] = []
        for mesh in meshes:
            for x, y, z in mesh.world_positions():
                xs.append(x)
                ys.append(y)
                zs.append(z)
        pivot = ((min(xs) + max(xs)) / 2, min(ys), (min(zs) + max(zs)) / 2)

        groups = []
        for mesh in meshes:
            mat = b3d.materials[mesh.material] if mesh.material < len(b3d.materials) else "?"
            wpos = mesh.world_positions()
            positions = []
            for x, y, z in wpos:
                positions.extend((x - pivot[0], y - pivot[1], z - pivot[2]))
            uvs = []
            if mesh.vertices.uvs is not None:
                for u, v in mesh.vertices.uvs:
                    uvs.extend((u, v))
            groups.append({
                "material": mat,
                "color": material_color(mat, mesh.material),
                "positions": [round(v, 4) for v in positions],
                "uvs": [round(v, 5) for v in uvs],
                "indices": list(mesh.indices),
            })

        tx, tz, ty, deg = PROTO_PLACEMENTS.get("ap", {}).get(name, (0.0, 0.0, 0.0, 0.0))
        a = math.radians(deg)
        ca, sa = math.cos(a), math.sin(a)
        x = pivot[0] * ca + pivot[2] * sa + tx
        z = -pivot[0] * sa + pivot[2] * ca + tz
        y = pivot[1] + ty
        objects.append({
            "name": name,
            "pivot": [round(v, 3) for v in pivot],
            "initial": {"x": round(x, 3), "y": round(y, 3), "z": round(z, 3), "rot": deg, "mirror": 1},
            "meshes": groups,
        })

    return {
        "sector": "ap",
        "note": "Prototipos del aeropuerto. Ajustar y guardar; luego se pasan a PROTO_PLACEMENTS.",
        "objects": objects,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--env", default="iso_extracted/ENV")
    ap.add_argument("--out", default="web_viewer/assets/edit")
    args = ap.parse_args()

    b3d = B3D(Path(args.env) / "ap.b3d")
    data = collect(b3d, NAMES)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "ap_props.json"
    path.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(f"{path}: {len(data['objects'])} objetos, {path.stat().st_size} B")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
