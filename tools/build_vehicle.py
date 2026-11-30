#!/usr/bin/env python3
"""Exporta un grupo de trucks.b3d a un pack de vehículo para el visor.

Los camiones están en COMMON/trucks.b3d como grupos LNKTRKxxx_y (cabina +
piezas de daño).  Este script elige un grupo, fusiona su geometría por
material y extrae las texturas necesarias de los .res de COMMON.

Salida:
    web_viewer/assets/vehicles/<grupo>.json
    web_viewer/assets/vehicles/<grupo>.bin
    web_viewer/assets/vehicles.json

Uso:
    python3 tools/build_vehicle.py --group LNKTRK207_0
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import struct
import sys
from collections import defaultdict
from pathlib import Path

import build_assets as ba
from b3d import B3D


def collect_meshes(node) -> list:
    out = []
    out.extend(node.meshes)
    for child in node.children:
        out.extend(collect_meshes(child))
    return out


def find_group(b3d: B3D, name: str):
    for node in b3d.root.children:
        if node.name == name:
            return node
    raise SystemExit(f"no se encontró el grupo {name}")


def build_pack(b3d: B3D, meshes: list, name: str, out_dir: Path,
               texture_keys: set[str]) -> dict:
    by_mat: dict[int, list] = defaultdict(list)
    for mesh in meshes:
        by_mat[mesh.material].append(mesh)

    vertices = bytearray()
    indices = bytearray()
    vertex_count = 0
    index_count = 0
    bounds_min = [math.inf, math.inf, math.inf]
    bounds_max = [-math.inf, -math.inf, -math.inf]
    materials = []

    for mat_index in sorted(by_mat):
        mat_name = b3d.materials[mat_index] if mat_index < len(b3d.materials) else f"mat_{mat_index}"
        first_index = index_count
        mat_vertices = []
        mat_indices = []
        has_normals = True

        for mesh in by_mat[mat_index]:
            block = mesh.vertices
            wpos = mesh.world_positions()
            base = len(mat_vertices)
            for i, (x, y, z) in enumerate(block.positions):
                wx, wy, wz = wpos[i]
                if wy < ba.HIDDEN_Y:
                    continue
                if block.normals is not None:
                    nx, ny, nz = ba.transform_normal(mesh, *block.normals[i])
                else:
                    has_normals = False
                    nx, ny, nz = 0.0, 1.0, 0.0
                u, v = block.uvs[i] if block.uvs is not None else (0.0, 0.0)
                mat_vertices.append((wx, wy, wz, nx, ny, nz, u, v))
                bounds_min[0] = min(bounds_min[0], wx)
                bounds_min[1] = min(bounds_min[1], wy)
                bounds_min[2] = min(bounds_min[2], wz)
                bounds_max[0] = max(bounds_max[0], wx)
                bounds_max[1] = max(bounds_max[1], wy)
                bounds_max[2] = max(bounds_max[2], wz)
            for i in range(0, len(mesh.indices) - 2, 3):
                a, b, c = mesh.indices[i], mesh.indices[i + 1], mesh.indices[i + 2]
                if a >= len(block.positions) or b >= len(block.positions) or c >= len(block.positions):
                    continue
                if wpos[a][1] < ba.HIDDEN_Y or wpos[b][1] < ba.HIDDEN_Y or wpos[c][1] < ba.HIDDEN_Y:
                    continue
                mat_indices.extend((base + a, base + b, base + c))

        if not mat_indices:
            continue
        if not has_normals:
            acc = [[0.0, 0.0, 0.0] for _ in mat_vertices]
            for i in range(0, len(mat_indices) - 2, 3):
                ia, ib, ic = mat_indices[i], mat_indices[i + 1], mat_indices[i + 2]
                ax, ay, az = mat_vertices[ia][0:3]
                bx, by, bz = mat_vertices[ib][0:3]
                cx, cy, cz = mat_vertices[ic][0:3]
                ux, uy, uz = bx - ax, by - ay, bz - az
                vx, vy, vz = cx - ax, cy - ay, cz - az
                nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
                for idx in (ia, ib, ic):
                    acc[idx][0] += nx
                    acc[idx][1] += ny
                    acc[idx][2] += nz
            mat_vertices = [
                (x, y, z,
                 *(lambda l: (a[0] / l, a[1] / l, a[2] / l))(math.sqrt(sum(v * v for v in a)) or 1.0),
                 u, v)
                for (x, y, z, _nx, _ny, _nz, u, v), a in zip(mat_vertices, acc)
            ]

        for x, y, z, nx, ny, nz, u, v in mat_vertices:
            vertices.extend(struct.pack("<8f", x, y, z, nx, ny, nz, u, v))
        for idx in mat_indices:
            indices.extend(struct.pack("<I", vertex_count + idx))
        vertex_count += len(mat_vertices)
        index_count += len(mat_indices)

        materials.append({
            "name": mat_name,
            "color": ba.material_color(mat_name, mat_index),
            "texture": ba.find_texture(mat_name, texture_keys),
            "road": False,
            "alpha": False,
            "firstIndex": first_index,
            "indexCount": len(mat_indices),
        })

    bin_path = out_dir / "vehicles" / f"{name}.bin"
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    bin_path.write_bytes(bytes(vertices) + bytes(indices))
    return {
        "name": name,
        "bin": f"vehicles/{name}.bin",
        "bytes": len(vertices) + len(indices),
        "vertexStride": 32,
        "vertexCount": vertex_count,
        "indexCount": index_count,
        "triangles": index_count // 3,
        "bounds": {"min": bounds_min, "max": bounds_max},
        "materials": materials,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--b3d", default="iso_extracted/COMMON/trucks.b3d")
    ap.add_argument("--group", default="LNKTRK207_0")
    ap.add_argument("--common", default="iso_extracted/COMMON")
    ap.add_argument("--out", default="web_viewer/assets")
    ap.add_argument("--max-texture", type=int, default=512)
    args = ap.parse_args()

    out = Path(args.out)
    b3d = B3D(args.b3d)
    node = find_group(b3d, args.group)
    meshes = collect_meshes(node)
    print(f"{args.group}: {len(meshes)} mallas, "
          f"{sum(len(m.indices) // 3 for m in meshes)} triángulos")

    # Texturas de COMMON.
    res_entries: dict[str, dict] = {}
    for res in sorted(glob.glob(str(Path(args.common) / "*.res"))):
        for key, meta in ba.scan_res(Path(res)).items():
            res_entries.setdefault(key, meta)
    texture_keys = set(res_entries)
    materials = {b3d.materials[m.material] for m in meshes if m.material < len(b3d.materials)}
    needed = {ba.find_texture(m, texture_keys) for m in materials}
    needed.discard(None)
    print(f"texturas necesarias: {len(needed)}")

    # Índice de texturas existente + nuevas.
    tex_index_path = out / "textures.json"
    tex_index = {"version": 1, "textures": {}}
    if tex_index_path.exists():
        tex_index = json.loads(tex_index_path.read_text(encoding="utf-8"))
    tex_index.setdefault("textures", {})
    used_names = {Path(v["file"]).stem for v in tex_index["textures"].values()}
    tex_dir = out / "textures"
    for key in sorted(needed):
        if key in tex_index["textures"]:
            continue
        meta = res_entries.get(key)
        if not meta:
            print(f"  aviso: falta la textura {key}", file=sys.stderr)
            continue
        name = ba.safe_name(key)
        while name in used_names:
            name += "_"
        used_names.add(name)
        file_name = f"{name}.webp"
        try:
            w, h = ba.extract_texture(meta, tex_dir / file_name, args.max_texture,
                                      color_key=ba.FOLIAGE_KEY if ba.FOLIAGE_RE.search(key) else None)
        except Exception as exc:
            print(f"  aviso: {key}: {exc}", file=sys.stderr)
            continue
        tex_index["textures"][key] = {"file": f"textures/{file_name}", "width": w, "height": h}
    tex_index_path.write_text(json.dumps(tex_index, separators=(",", ":")), encoding="utf-8")

    pack = build_pack(b3d, meshes, args.group, out, texture_keys)
    (out / "vehicles" / f"{args.group}.json").write_text(
        json.dumps(pack, separators=(",", ":")), encoding="utf-8"
    )

    manifest_path = out / "vehicles.json"
    manifest = {"version": 1, "vehicles": {}}
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.setdefault("vehicles", {})
    manifest["vehicles"][args.group] = {
        "json": f"vehicles/{args.group}.json",
        "bin": pack["bin"],
        "triangles": pack["triangles"],
        "materials": len(pack["materials"]),
        "bounds": pack["bounds"],
    }
    manifest_path.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(f"vehículo {args.group}: {pack['triangles']} tris, "
          f"{len(pack['materials'])} materiales, {pack['bytes'] / 1024:.0f} KB")


if __name__ == "__main__":
    main()
