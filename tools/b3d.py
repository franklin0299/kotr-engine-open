#!/usr/bin/env python3
"""Minimal King of the Road / Hard Truck 2 B3D reader.

The format notes here come from the retail ENV/*.b3d and COMMON/*.b3d files.
All header offsets are 32-bit little-endian word offsets unless stated otherwise.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

MARK_START = 111
MARK_NODE = 333
MARK_SIBLING = 444
MARK_CLOSE = 555
MARK_EOF = 222

# Payload size in bytes for node types that have a fixed-size payload before
# their children.  Types 8, 20, 23, 35, 37 and some LOD nodes are handled
# separately because their payload is variable/self-describing.
FIXED_PAYLOAD = {
    0: 44,
    1: 64,
    2: 36,
    4: 84,
    5: 52,
    7: 216,
    9: 36,
    10: 36,
    12: 44,
    14: 44,
    18: 80,
    19: 4,
    21: 28,
    24: 56,
    25: 88,
    30: 72,
    33: 92,
    36: 220,
    40: 132,
}

# Type 35 per-vertex record sizes, keyed by the face's vertex-format word.
# The first DWORD of every vertex record is the vertex index.
VERTEX_ITEM_SIZE = {
    0: 4,    # index
    1: 4,    # index
    2: 12,   # index + 2 floats
    3: 12,   # index + UV
    49: 8,   # index + scalar
    16: 4,   # index
    17: 4,   # index
    48: 16,  # index + normal
    50: 24,  # index + UV + normal
    51: 16,  # index + UV + scalar
}

# Type 37 vertex strides.
VERTEX_STRIDE = {
    0: 24,
    2: 32,
    3: 24,
    258: 40,
    514: 48,
    # Formato 3 + 16 bytes extra (UV2/normal).  Aparece en `ch` y sin esta
    # entrada el sector entero se descartaba.
    515: 40,
}


def _f32(data: bytes, off: int) -> float:
    return struct.unpack_from("<f", data, off)[0]


def _u32(data: bytes, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


def _valid_name(raw: bytes) -> bool:
    s = raw.split(b"\0", 1)[0]
    return bool(s) and all(32 <= c < 127 or c in (9,) for c in s)


IDENTITY = (
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
)


def multiply_matrices(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, ...]:
    """Multiplica dos matrices 4x4 en orden de filas (row-major)."""
    return tuple(
        sum(a[row * 4 + k] * b[k * 4 + col] for k in range(4))
        for row in range(4)
        for col in range(4)
    )


@dataclass
class VertexBlock:
    positions: list[tuple[float, float, float]] = field(default_factory=list)
    uvs: list[tuple[float, float]] | None = None
    normals: list[tuple[float, float, float]] | None = None
    vformat: int = 0
    name: str = ""


@dataclass
class Mesh:
    material: int
    indices: list[int]
    vertices: VertexBlock
    transform: tuple[float, ...] = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)
    face_bbox: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    node_name: str = ""
    # Matriz de instancia en el marco del visor (Y arriba).  Se aplica
    # después de la conversión B3D -> visor, no antes.
    instance: tuple[float, ...] | None = None
    # True si la malla ya viene colocada por resolve_instances().
    placed: bool = False
    # Nombre de material resuelto en el B3D de origen.  Es imprescindible para
    # las mallas externas (COMMON.B3D), cuyos índices no coinciden con los del
    # sector que las coloca.
    material_name: str = ""

    def world_positions(self) -> list[tuple[float, float, float]]:
        m = self.transform
        out = []
        for x, y, z in self.vertices.positions:
            # B3D is Z-up; the viewer/OBJ use Y-up: (x, y, z) -> (x, z, -y).
            wx = m[0] * x + m[1] * y + m[2] * z + m[3]
            wy = m[4] * x + m[5] * y + m[6] * z + m[7]
            wz = m[8] * x + m[9] * y + m[10] * z + m[11]
            out.append((wx, wz, -wy))
        if self.instance is not None:
            n = self.instance
            out = [
                (
                    n[0] * x + n[1] * y + n[2] * z + n[3],
                    n[4] * x + n[5] * y + n[6] * z + n[7],
                    n[8] * x + n[9] * y + n[10] * z + n[11],
                )
                for x, y, z in out
            ]
        return out


@dataclass
class Node:
    name: str
    type: int
    offset: int
    children: list["Node"] = field(default_factory=list)
    last_vertices: VertexBlock | None = None
    meshes: list[Mesh] = field(default_factory=list)
    # Polígonos del bloque 8.  Se guardan aparte porque el exportador solo
    # los usa en los sectores donde se activan (de momento, `ap`).
    meshes8: list[Mesh] = field(default_factory=list)


class B3D:
    def __init__(self, path: str | Path, parse_poly8: bool = False):
        self.path = Path(path)
        self.parse_poly8 = parse_poly8
        self.data = self.path.read_bytes()
        self.size_words = _u32(self.data, 0x04)
        self.mat_offset = _u32(self.data, 0x08) * 4
        self.node_offset = _u32(self.data, 0x10) * 4
        self.node_words = _u32(self.data, 0x14)
        self.materials = self._read_materials()
        self.meshes: list[Mesh] = []
        self.meshes8: list[Mesh] = []
        self.root = Node("<root>", -1, self.node_offset)
        self._walk()

    def _read_materials(self) -> list[str]:
        count = _u32(self.data, self.mat_offset)
        out = []
        p = self.mat_offset + 4
        for _ in range(count):
            raw = self.data[p : p + 32]
            out.append(raw.split(b"\0", 1)[0].decode("latin1", "replace"))
            p += 32
        return out

    def _read_transform(self, d: int) -> tuple[float, ...]:
        # 3x3 row-major rotation followed by a translation.  The last two
        # DWORDs of the 56-byte payload are not part of the transform.
        m = [_f32(self.data, d + 4 * i) for i in range(12)]
        tx, ty, tz = m[9], m[10], m[11]
        # Convert B3D (x,y,z) to viewer (x,z,-y).  R' = A R A^-1.
        return (
            m[0], m[2], -m[1], tx,
            m[6], m[8], -m[7], tz,
            -m[3], -m[5], m[4], -ty,
            0.0, 0.0, 0.0, 1.0,
        )

    def _parse_vertices(self, d: int) -> tuple[VertexBlock, int]:
        fmt = _u32(self.data, d + 48)
        count = _u32(self.data, d + 52)
        stride = VERTEX_STRIDE.get(fmt, 0)
        if not stride:
            raise ValueError(f"unknown type-37 vertex format {fmt} at 0x{d:x}")
        start = d + 56
        end = start + count * stride
        if end > len(self.data):
            raise ValueError(f"vertex block overruns file at 0x{d:x}")
        block = VertexBlock(vformat=fmt)
        block.bbox = tuple(_f32(self.data, d + 4 * i) for i in range(4))
        block.positions = [
            (_f32(self.data, start + i * stride),
             _f32(self.data, start + i * stride + 4),
             _f32(self.data, start + i * stride + 8))
            for i in range(count)
        ]
        if fmt in (2, 258):
            block.uvs = [
                (_f32(self.data, start + i * stride + 12),
                 _f32(self.data, start + i * stride + 16))
                for i in range(count)
            ]
            block.normals = [
                (_f32(self.data, start + i * stride + 20),
                 _f32(self.data, start + i * stride + 24),
                 _f32(self.data, start + i * stride + 28))
                for i in range(count)
            ]
        elif fmt in (3, 515):
            # Formato 3: posición (12 B) + UV (8 B) + normal-off (4 B).
            # Antes se leían los UV como si fueran normales, por eso la
            # puerta y el cartel del terminal salían sin textura.
            # El formato 515 comparte el mismo comienzo y añade 16 bytes
            # (segundo juego de UV/normal); los UV principales están en +12.
            block.uvs = [
                (_f32(self.data, start + i * stride + 12),
                 _f32(self.data, start + i * stride + 16))
                for i in range(count)
            ]
        return block, end

    def _parse_faces8(self, d: int, parent: Node, transform: tuple[float, ...]) -> int:
        """Parsea un bloque 8 (polígonos con material por cara).

        Cabecera: bbox (4 floats) + número de polígonos.  Cada polígono:
        formato, float/int desconocidos, material, número de vértices y los
        índices.  Los UV/normales por cara se leen para avanzar, pero de
        momento se usan los UV del bloque de vértices anterior.
        """
        data = self.data
        bbox = tuple(_f32(data, d + 4 * i) for i in range(4))
        polygon_count = _u32(data, d + 16)
        p = d + 20
        vertices = parent.last_vertices or self._nearest_vertices(parent)
        groups: dict[int, list[int]] = {}

        for _ in range(polygon_count):
            if p + 20 > len(data):
                break
            format_raw = _u32(data, p)
            if format_raw in (MARK_NODE, MARK_SIBLING, MARK_CLOSE, MARK_EOF):
                break
            poly_format = format_raw ^ 1
            uv_count = (poly_format & 0xFF00) >> 8
            if poly_format & 0b10:
                uv_count += 1
            material = _u32(data, p + 12)
            vertex_count = _u32(data, p + 16)
            p += 20

            face: list[int] = []
            for _v in range(vertex_count):
                if p + 4 > len(data):
                    break
                face.append(_u32(data, p))
                p += 4
                if poly_format & 0b10:
                    p += uv_count * 8
                if (poly_format & 0b100000) and (poly_format & 0b10000):
                    p += 12 if (poly_format & 0b1) else 4

            if vertex_count < 3 or len(face) < 3:
                continue
            # Abanico: conserva el orden de la cara original.
            triangles = groups.setdefault(material, [])
            for k in range(1, len(face) - 1):
                triangles.extend((face[0], face[k], face[k + 1]))

        if vertices is not None:
            for material, indices in groups.items():
                if not indices:
                    continue
                mesh = Mesh(
                    material,
                    indices,
                    vertices,
                    transform,
                    bbox,
                    getattr(parent, "_top", parent.name),
                )
                mesh.material_name = (
                    self.materials[material]
                    if material < len(self.materials) else f"mat_{material}"
                )
                self.meshes8.append(mesh)
                parent.meshes8.append(mesh)
        return p

    def _nearest_vertices(self, parent: Node) -> VertexBlock | None:
        """Busca el último bloque de vértices en el padre o sus ancestros."""
        node: Node | None = parent
        while node is not None:
            if node.last_vertices is not None:
                return node.last_vertices
            node = getattr(node, "_parent", None)
        return None

    def _parse_faces(self, d: int, parent: Node, transform: tuple[float, ...]) -> int:
        """Parse a type-35 block.  Returns the offset of its closing marker."""
        material = _u32(self.data, d + 20)
        face_bbox = tuple(_f32(self.data, d + 4 * i) for i in range(4))
        p = d + 28
        indices: list[int] = []
        while p + 20 <= len(self.data) - 4:
            marker = _u32(self.data, p)
            if marker in (MARK_NODE, MARK_SIBLING, MARK_CLOSE, MARK_EOF):
                break
            vfmt = marker
            face_mat = _u32(self.data, p + 12)
            poly_verts = _u32(self.data, p + 16)
            if face_mat != material or not (1 <= poly_verts <= 64):
                raise ValueError(
                    f"bad type-35 face at 0x{p:x}: vfmt={vfmt} mat={face_mat} "
                    f"pv={poly_verts} (block mat={material})"
                )
            # The high bit (0x80) is a layer/second-texture flag; the
            # per-vertex record size is determined by the low 7 bits.
            item = VERTEX_ITEM_SIZE.get(vfmt & 0x7F)
            if item is None:
                raise ValueError(f"unknown type-35 vertex format {vfmt} at 0x{p:x}")
            for i in range(poly_verts):
                idx = _u32(self.data, p + 20 + i * item)
                indices.append(idx)
            p += 20 + poly_verts * item

        if parent.last_vertices is None:
            raise ValueError(f"type-35 block at 0x{d:x} has no preceding vertex block")
        if indices:
            mesh = Mesh(material, indices, parent.last_vertices, transform, face_bbox, getattr(parent, '_top', parent.name))
            mesh.material_name = (
                self.materials[material]
                if material < len(self.materials) else f"mat_{material}"
            )
            parent.meshes.append(mesh)
            self.meshes.append(mesh)
        return p

    def _walk(self) -> None:
        stack = [self.root]
        p = self.node_offset
        if _u32(self.data, p) != MARK_START:
            raise ValueError("node section does not start with 111")
        p += 4
        while p + 4 <= len(self.data):
            marker = _u32(self.data, p)
            if marker == MARK_EOF:
                break
            if marker == MARK_CLOSE:
                if len(stack) > 1:
                    stack.pop()
                p += 4
                continue
            if marker == MARK_SIBLING:
                p += 4
                continue
            if marker != MARK_NODE or p + 40 > len(self.data):
                p += 4
                continue

            raw_name = self.data[p + 4 : p + 36]
            name = raw_name.split(b"\0", 1)[0].decode("latin1", "replace")
            ntype = _u32(self.data, p + 36)
            d = p + 40
            node = Node(name, ntype, p)
            parent = stack[-1]
            node._top = node.name if parent is self.root else getattr(parent, '_top', parent.name)  # type: ignore[attr-defined]
            node._parent = parent  # type: ignore[attr-defined]
            # A face block may be nested below a container, so inherit the
            # nearest preceding vertex block until this node defines its own.
            node.last_vertices = parent.last_vertices
            node_transform = parent_transform = self._node_transform(parent)
            parent.children.append(node)

            if ntype == 24:
                node_transform = self._compose(parent_transform, self._read_transform(d))
                node._transform = node_transform  # type: ignore[attr-defined]
                stack.append(node)
                p = d + 56
                continue
            if ntype == 7:
                # Type 7: bbox (4 floats), count at +48, then 20-byte
                # vertices (XYZ + UV), followed by a 4-byte child field.
                count = _u32(self.data, d + 48)
                start = d + 52
                stride = 20
                end = start + count * stride
                if end > len(self.data):
                    raise ValueError(f"type-7 vertex block overruns file at 0x{d:x}")
                block = VertexBlock(vformat=7)
                block.bbox = tuple(_f32(self.data, d + 4 * i) for i in range(4))
                block.positions = [
                    (_f32(self.data, start + i * stride),
                     _f32(self.data, start + i * stride + 4),
                     _f32(self.data, start + i * stride + 8))
                    for i in range(count)
                ]
                block.uvs = [
                    (_f32(self.data, start + i * stride + 12),
                     _f32(self.data, start + i * stride + 16))
                    for i in range(count)
                ]
                node.last_vertices = block
                parent.last_vertices = block
                stack.append(node)
                p = end + 4
                continue
            if ntype == 8 and self.parse_poly8:
                p = self._parse_faces8(d, parent, parent_transform)
                stack.append(node)
                continue
            if ntype == 37:
                block, p = self._parse_vertices(d)
                block.name = name
                node.last_vertices = block
                parent.last_vertices = block
                stack.append(node)
                # A type-37 node is a leaf; the next marker is 555.
                continue
            if ntype == 35:
                p = self._parse_faces(d, parent, parent_transform)
                stack.append(node)
                continue
            if ntype == 10:
                stack.append(node)
                p = d + 36
                continue

            skip = FIXED_PAYLOAD.get(ntype)
            if skip is not None:
                stack.append(node)
                p = d + skip
                continue

            # Unknown/variable payload: scan for the next structural marker,
            # but only accept 333 when the name looks like a node name.
            stack.append(node)
            p = d
            while p + 40 <= len(self.data):
                w = _u32(self.data, p)
                if w == MARK_CLOSE or w == MARK_SIBLING or w == MARK_EOF:
                    break
                if w == MARK_NODE and _valid_name(self.data[p + 4 : p + 36]):
                    break
                p += 4

    def _connector_names(self, node: Node) -> tuple[str, str]:
        """Nombres de espacio y objeto de un bloque 18 (80 bytes)."""
        data = self.data
        start = node.offset + 40
        space = data[start + 16 : start + 48].split(b"\0", 1)[0]
        add = data[start + 48 : start + 80].split(b"\0", 1)[0]
        return (
            space.decode("latin1", "replace"),
            add.decode("latin1", "replace"),
        )

    def resolve_instances(
        self,
        external: dict[str, list[Node]] | None = None,
        skip_ids: set[int] | None = None,
    ) -> list[tuple[Mesh, tuple[float, ...]]]:
        """Resuelve los conectores t18 y los espacios t24 del B3D.

        El motor guarda los objetos grandes (terminal, hangar, tienda,
        postes...) una sola vez en el origen y los coloca con un bloque 18
        que apunta a un bloque 24 (matriz + posición).  El plugin de Blender
        lo resuelve en ``scripts.py:apply_transform``; aquí se replica para
        obtener la lista de copias ya transformadas.

        ``external`` permite resolver destinos que viven en otro B3D (por
        ejemplo los props estáticos de ``COMMON.B3D``).  ``skip_ids`` excluye
        ramas completas, como los estados alternativos de un objeto animado.

        Devuelve ``(malla, matriz)``.  La matriz está en el marco de vértices
        del visor (row-major, Y arriba).  Las mallas que no aparecen son
        prototipos sin conector.
        """
        by_name: dict[str, list[Node]] = {}
        referenced: set[str] = set()
        skipped = skip_ids or set()

        def index(node: Node) -> None:
            by_name.setdefault(node.name, []).append(node)
            if node.type == 18:
                _, add_name = self._connector_names(node)
                if add_name:
                    referenced.add(add_name)
            for child in node.children:
                index(child)

        index(self.root)

        def first(node_name: str, types: tuple[int, ...]) -> Node | None:
            for candidate in by_name.get(node_name, ()):
                if candidate.type in types:
                    return candidate
            if external:
                for candidate in external.get(node_name, ()):
                    if candidate.type in types:
                        return candidate
            return None

        # Solo los contenedores raíz no referenciados son puntos de partida;
        # los prototipos referenciados se alcanzan por su conector.
        roots = [
            child for child in self.root.children
            if child.type in (4, 5, 19) and child.name not in referenced
        ]

        result: list[tuple[Mesh, tuple[float, ...]]] = []
        seen: set[tuple[int, tuple[float, ...]]] = set()

        def emit(node: Node, matrix: tuple[float, ...], depth: int) -> None:
            if depth > 16:
                return
            for mesh in node.meshes + node.meshes8:
                key = (id(mesh), tuple(round(v, 4) for v in matrix))
                if key in seen:
                    continue
                seen.add(key)
                result.append((mesh, matrix))

            for child in node.children:
                if id(child) in skipped:
                    continue
                if child.type == 18:
                    space_name, add_name = self._connector_names(child)
                    dest = first(add_name, (4, 5, 19))
                    if dest is None or id(dest) in skipped:
                        continue
                    if space_name and space_name != "~":
                        space = first(space_name, (24,))
                        if space is None:
                            continue
                        child_matrix = multiply_matrices(
                            matrix, getattr(space, "_transform", IDENTITY)
                        )
                    else:
                        child_matrix = matrix
                    emit(dest, child_matrix, depth + 1)
                    continue
                if child.type in (4, 5, 19) and child.name in referenced:
                    # Su conector lo coloca; no se dibuja en el origen.
                    continue
                emit(child, matrix, depth)

        for root in roots:
            emit(root, IDENTITY, 0)
        return result

    def _node_transform(self, node: Node) -> tuple[float, ...]:
        return getattr(node, "_transform", (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0))

    @staticmethod
    def _compose(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, ...]:
        # Column-major 4x4 multiplication: result = a * b.
        out = [0.0] * 16
        for col in range(4):
            for row in range(4):
                out[col * 4 + row] = sum(a[k * 4 + row] * b[col * 4 + k] for k in range(4))
        return tuple(out)

    def stats(self) -> dict:
        tris = sum(len(m.indices) // 3 for m in self.meshes)
        verts = sum(len(m.vertices.positions) for m in self.meshes)
        return {
            "file": str(self.path),
            "materials": len(self.materials),
            "meshes": len(self.meshes),
            "triangles": tris,
            "vertices": verts,
            "nodes": len(self.root.children),
        }


def export_obj(b3d: B3D, out_path: str | Path) -> None:
    """Write one OBJ per material, using world-space coordinates."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    by_mat: dict[int, list[Mesh]] = {}
    for mesh in b3d.meshes:
        by_mat.setdefault(mesh.material, []).append(mesh)
    with out_path.open("w", encoding="utf-8") as f:
        f.write(f"# {b3d.path.name}: {len(b3d.meshes)} meshes\n")
        f.write(f"mtllib {out_path.stem}.mtl\n")
        vbase = 0
        for mat, meshes in sorted(by_mat.items()):
            name = b3d.materials[mat] if mat < len(b3d.materials) else f"mat_{mat}"
            f.write(f"o {out_path.stem}_{mat}_{name}\n")
            f.write(f"usemtl {name}\n")
            for mesh in meshes:
                for x, y, z in mesh.world_positions():
                    f.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
                # OBJ is 1-based.
                for i in range(0, len(mesh.indices), 3):
                    a, b, c = mesh.indices[i : i + 3]
                    f.write(f"f {vbase + a + 1} {vbase + b + 1} {vbase + c + 1}\n")
                vbase += len(mesh.vertices.positions)
    with out_path.with_suffix(".mtl").open("w", encoding="utf-8") as f:
        for mat, name in enumerate(b3d.materials):
            f.write(f"newmtl {name}\nKd 0.7 0.7 0.7\n\n")


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--obj", help="write OBJ next to this path")
    args = ap.parse_args()
    for name in args.files:
        b = B3D(name)
        print(b.stats())
        if args.obj:
            export_obj(b, args.obj)
