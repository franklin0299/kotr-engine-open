#!/usr/bin/env python3
"""Empaqueta los assets de ENV/ para el visor WebGL.

Genera en web_viewer/assets/:

    world.json                 índice de sectores, bounds y estadísticas
    sectors/<sector>.json      metadatos de materiales y rangos
    sectors/<sector>.bin       vértices (32 B) + índices (u32)
    textures/<key>.webp        texturas usadas por los materiales
    textures.json              índice de texturas
    way_graph.json             grafo global de carreteras

Formato del .bin de sector:

    vertexCount * 32 bytes: [px,py,pz, nx,ny,nz, u,v] float32 LE
    indexCount  *  4 bytes: uint32 LE

Cada material tiene un rango contiguo de índices.  Los vértices son
compartidos dentro del sector.

Uso:
    python3 tools/build_assets.py --env iso_extracted/ENV --out web_viewer/assets
"""
from __future__ import annotations

import argparse
import json
import math
import re
import struct
import sys
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

from b3d import B3D
import way_graph

# ---------------------------------------------------------------------------
# Heurísticas de material/textura (mismas que web_viewer/b3d.js)
# ---------------------------------------------------------------------------

ROAD_RE = re.compile(r"road|asf|dor|way|trassa|highway")
FOLIAGE_RE = re.compile(r"forest|tree|leaf|derev|les|kust", re.I)
# Billboards con fondo negro (aviones aparcados en el aeropuerto).
PLANE_RE = re.compile(r"plane", re.I)
# Color clave del fondo de los billboards de árboles (verde oliva).
FOLIAGE_KEY = (49, 56, 15)
BLACK_KEY = (0, 0, 0)

# Vértices que el B3D coloca muy por debajo del terreno para ocultar recortes
# de bosques/ríos.  Se excluyen de bounds y triángulos.
HIDDEN_Y = -1000.0
# Algunos recortes de bosque usan +1.000.000 como vértice centinela.  No es
# altura real: si entra en los bounds, el mundo salta a 1.000 km de altura.
HIDDEN_Y_MAX = 10000.0

# Colocaciones manuales de emergencia.  El aeropuerto de `ap` ya no las usa:
# sus posiciones se resuelven desde los conectores t18 y espacios t24 del
# propio B3D (ver B3D.resolve_instances).
# Formato: nodo -> (x, z, altura_base, giro en grados).
PROTO_PLACEMENTS: dict[str, dict[str, tuple[float, float, float, float]]] = {}

# El terminal se coloca con giro 180.  Estos materiales son carteles o
# sprites y necesitan compensar ese espejo en U/V.
# material -> (voltear U, voltear V)
UV_FLIP: dict[str, tuple[bool, bool]] = {
    "_Airport_name": (True, False),
    "Airport_planes": (False, True),
}

# Materiales t8 que son una segunda pasada/LOD del mismo objeto (la tienda).
# Si se dibujan junto con el t35 producen paneles blancos y z-fighting.
POLY8_SKIP = re.compile(r"^mat_store_(h1|h3|b[01]|r[012])$", re.I)


def poly8_mesh_visible(b3d: B3D, mesh, poly8_ids: set[int]) -> bool:
    if id(mesh) not in poly8_ids:
        return True
    mat = mesh.material_name or (
        b3d.materials[mesh.material] if mesh.material < len(b3d.materials) else ""
    )
    return not bool(POLY8_SKIP.match(mat))


# Props estáticos de COMMON.B3D que los sectores colocan con t18.
# Se excluyen a propósito:
#   - AnmObj0001: minas/explosiones (estados alternativos, gameplay).
#   - AnmObj0201..0209: furgones/cisternas de tráfico (vehículos móviles).
#   - benzo_hit / benzo_bottom_hit: colisión sin geometría visible.
STATIC_COMMON_ROOTS = ("AnmObj0002", "AnmObj0003", "AnmObj0004")

# Alias manuales para materiales genéricos cuyo nombre no coincide con la
# textura correcta (el heurístico de sufijos elegiría otra variante).
TEXTURE_OVERRIDES = {
    "tile": "plitka",              # mat_tile es pavimento, no un póster
    "poster_tile": "post_tile",    # cartel, no el suelo
    "poster_ugol": "post_tile",    # variante de esquina del mismo cartel
    "church_roof": "churchb_roof",  # tejado de iglesia
}


def common_props(common: B3D) -> tuple[dict[str, list], set[int]]:
    """Construye el registro de props estáticos de COMMON.B3D.

    Devuelve ``(external, skip_ids)``:
      - ``external``: nombre -> nodos alcanzables desde las raíces permitidas.
      - ``skip_ids``: ramas de estados alternativos que no deben dibujarse.
    """
    by_name: dict[str, list] = {}

    def index(node) -> None:
        by_name.setdefault(node.name, []).append(node)
        for child in node.children:
            index(child)

    index(common.root)

    roots = []
    for name in STATIC_COMMON_ROOTS:
        roots.extend(by_name.get(name, ()))

    reachable: set[int] = set()
    stack = list(roots)
    while stack:
        node = stack.pop()
        if id(node) in reachable:
            continue
        reachable.add(id(node))
        for child in node.children:
            stack.append(child)
            if child.type == 18:
                space_name, add_name = common._connector_names(child)
                for name in (space_name, add_name):
                    if name and name != "~":
                        stack.extend(by_name.get(name, ()))

    external: dict[str, list] = {}
    for name, nodes in by_name.items():
        kept = [node for node in nodes if id(node) in reachable]
        if kept:
            external[name] = kept

    # Estados alternativos: Benzo0/1/2Key son tres variantes del mismo poste
    # y RadarKey contiene las mallas de radar apagado/encendido.
    skip_ids: set[int] = set()

    def prune_states(node) -> None:
        seen_keys: set[str] = set()
        for child in node.children:
            if child.type == 21:
                prefix = re.sub(r"\d+$", "", child.name)
                if prefix in seen_keys:
                    skip_ids.add(id(child))
                    continue
                seen_keys.add(prefix)
                if child.name == "RadarKey" and len(child.children) > 1:
                    for state in child.children[1:]:
                        skip_ids.add(id(state))
            prune_states(child)

    for root in roots:
        prune_states(root)
    return external, skip_ids


def material_key(name: str) -> str:
    n = (name or "").lower()
    n = re.sub(r"^mat_", "", n)
    n = re.sub(r"_even_lit$", "", n)
    return n


def texture_key(name: str) -> str:
    s = (name or "").split("\\")[-1].split("/")[-1].lower()
    s = re.sub(r"\.txr.*$", "", s)
    return s.strip()


def material_color(name: str, index: int) -> str:
    n = (name or "").lower()

    def c(v: int) -> str:
        return "#%06x" % v

    if ROAD_RE.search(n):
        return c(0x2B3038)
    if re.search(r"grass|trava|ter|zem|field|gazon|green", n):
        return c(0x3F7443)
    if re.search(r"water|voda|river|sea|lake|pond", n):
        return c(0x2A5F86)
    if re.search(r"sand|pesok|rock|gor|ground|dirt", n):
        return c(0x8B6D45)
    if re.search(r"wall|house|dom|build|zavod|brick|sten", n):
        return c(0xA9B4C2)
    if re.search(r"roof|krish|krov", n):
        return c(0x7D3F35)
    if re.search(r"tree|derev|les|forest|leaf", n):
        return c(0x2F5D3A)
    if re.search(r"bridge|most|beton|concrete", n):
        return c(0x77808C)
    if re.search(r"window|stekl|glass", n):
        return c(0x6C9FC4)
    if re.search(r"combinat|zavod|factory|industrial|tower|chimney|pipe", n):
        return c(0x8F959D)
    if re.search(r"stos|store|shop|warehouse|depos|brick|dbrick", n):
        return c(0xB3A58D)
    if re.search(r"door|gate|vorota", n):
        return c(0x6B5B4A)
    if re.search(r"sphere|tarelka|dish|antenna", n):
        return c(0xB9C0C8)
    if re.search(r"power|energ|electric", n):
        return c(0x7D8A99)
    neutral = [0x9AA0A6, 0xB0A58F, 0x8C9199, 0xA89F91, 0xC0B8A8, 0x7F8A94, 0xB8B0A2]
    return c(neutral[index % len(neutral)])


def texture_match(name: str, keys: set[str]) -> tuple[str | None, str]:
    """Devuelve (clave de textura, método) para un nombre de material.

    El método se usa en ``tools/verify_textures.py`` para auditar los alias
    difusos (sufijos, guiones bajos, carreteras de túnel...).
    """
    key = material_key(name)
    if key in keys:
        return key, "exact"
    override = TEXTURE_OVERRIDES.get(key)
    if override and override in keys:
        return override, "override"
    # `river1` es una textura de reflejo rosa, no agua difusa: si no hay una
    # clave exacta, es mejor dejar el color del material que aplicar ese alias.
    if key.startswith("river"):
        return None, "river-guard"
    # Variantes con guion bajo: grass_1 -> grass1, house1 -> house_1.
    compact = key.replace("_", "")
    if compact in keys:
        return compact, "compact"
    # Carreteras de túnel: troad4 -> road4.
    if key.startswith("troad"):
        alt = key[1:]
        if alt in keys:
            return alt, "troad"
        compact_alt = alt.replace("_", "")
        if compact_alt in keys:
            return compact_alt, "troad-compact"
    # Suelo de túnel sin textura propia: usa el asfalto base.
    if key in ("tun_rd", "tun_road") and "road" in keys:
        return "road", "tunnel-road"
    # Variantes numéricas de valla: fence02 -> fence2.
    if key.startswith("fence") and key[5:].isdigit():
        alt = "fence" + str(int(key[5:]))
        if alt in keys:
            return alt, "fence-number"
    if key == "grass" and "ter000" in keys:
        return "ter000", "grass-fallback"
    if key == "refl_water" and "refl_w" in keys:
        return "refl_w", "reflection"
    if key == "bump_water" and "bump_w" in keys:
        return "bump_w", "reflection"
    # Los sufijos van antes del fallback de asfalto: `road_fence` debe usar
    # la valla, no el asfalto.
    for k in sorted(keys):
        if k == key or k.endswith("_" + key) or key.endswith("_" + k):
            return k, "suffix"
        if k.replace("_", "") == compact:
            return k, "compact-key"
    if key.startswith("road") and "stos_asphalt" in keys:
        return "stos_asphalt", "road-asphalt"
    # Variantes de bosque: forest0f/forest1p -> forest0/forest1.
    if key.startswith("forest"):
        base = key.rstrip("fpat")
        if base in keys:
            return base, "forest-strip"
    return None, "none"


def find_texture(name: str, keys: set[str]) -> str | None:
    return texture_match(name, keys)[0]


# ---------------------------------------------------------------------------
# .res: escaneo y extracción de texturas
# ---------------------------------------------------------------------------

def read_cstr(data: bytes, off: int) -> tuple[str, int]:
    end = data.find(b"\0", off)
    if end < 0:
        raise ValueError("string sin terminar")
    return data[off:end].decode("latin1"), end + 1


def scan_res(path: Path) -> dict[str, dict]:
    """Devuelve key -> metadatos de la textura, sin decodificar píxeles."""
    data = path.read_bytes()
    pos = 0
    tex_count = None
    while pos < len(data):
        line, pos = read_cstr(data, pos)
        if line.startswith("TEXTUREFILES"):
            tex_count = int(line.split()[1])
            break
    if tex_count is None:
        return {}
    out: dict[str, dict] = {}
    for _ in range(tex_count):
        if pos >= len(data):
            break
        name, pos = read_cstr(data, pos)
        if pos + 4 > len(data):
            break
        entry_size = struct.unpack_from("<I", data, pos)[0]
        header = pos + 4
        if header + 30 > len(data) or entry_size < 74:
            break
        width = struct.unpack_from("<H", data, header + 12)[0]
        height = struct.unpack_from("<H", data, header + 14)[0]
        loff = struct.unpack_from("<I", data, header + 26)[0]
        pixel_bytes = loff - 30
        if width > 0 and height > 0 and pixel_bytes > 0:
            key = texture_key(name)
            out.setdefault(key, {
                "file": str(path),
                "name": name,
                "width": width,
                "height": height,
                "pixelOffset": header + 30,
                "pixelBytes": pixel_bytes,
            })
        pos = header + entry_size
    return out


def rgb565_to_rgb(pixels: bytes, count: int) -> bytes:
    out = bytearray(count * 3)
    j = 0
    for i in range(count):
        v = pixels[i * 2] | (pixels[i * 2 + 1] << 8)
        out[j] = ((v >> 11) & 0x1F) * 255 // 31
        out[j + 1] = ((v >> 5) & 0x3F) * 255 // 63
        out[j + 2] = (v & 0x1F) * 255 // 31
        j += 3
    return bytes(out)


def extract_texture(meta: dict, out_path: Path, max_size: int = 1024,
                    color_key: tuple[int, int, int] | None = None,
                    tolerance: int = 12) -> tuple[int, int]:
    from PIL import Image

    data = Path(meta["file"]).read_bytes()
    width, height = meta["width"], meta["height"]
    count = width * height
    expected = count * 2
    pixels = data[meta["pixelOffset"]:meta["pixelOffset"] + min(meta["pixelBytes"], expected)]
    if len(pixels) < expected:
        raise ValueError("píxeles incompletos")
    img = Image.frombytes("RGB", (width, height), rgb565_to_rgb(pixels, count))
    if max(width, height) > max_size:
        scale = max_size / max(width, height)
        img = img.resize((max(1, int(width * scale)), max(1, int(height * scale))), Image.LANCZOS)
    if color_key is not None:
        # Convierte el fondo verde de los billboards de árboles en alfa.
        rgba = img.convert("RGBA")
        px = rgba.load()
        kr, kg, kb = color_key
        for y in range(rgba.height):
            for x in range(rgba.width):
                r, g, b, a = px[x, y]
                if abs(r - kr) <= tolerance and abs(g - kg) <= tolerance and abs(b - kb) <= tolerance:
                    px[x, y] = (r, g, b, 0)
        img = rgba
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "WEBP", quality=88, method=4)
    return img.width, img.height


def safe_name(key: str) -> str:
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", key).strip("_")
    return (name or "texture")[:80]


# ---------------------------------------------------------------------------
# Paquetes de sector
# ---------------------------------------------------------------------------

def transform_normal(mesh, nx: float, ny: float, nz: float) -> tuple[float, float, float]:
    m = mesh.transform
    x = m[0] * nx + m[1] * ny + m[2] * nz
    y = m[4] * nx + m[5] * ny + m[6] * nz
    z = m[8] * nx + m[9] * ny + m[10] * nz
    length = math.sqrt(x * x + y * y + z * z) or 1.0
    return x / length, y / length, z / length


def transform_instance_normal(m, nx: float, ny: float, nz: float) -> tuple[float, float, float]:
    x = m[0] * nx + m[1] * ny + m[2] * nz
    y = m[4] * nx + m[5] * ny + m[6] * nz
    z = m[8] * nx + m[9] * ny + m[10] * nz
    length = math.sqrt(x * x + y * y + z * z) or 1.0
    return x / length, y / length, z / length


def sector_meshes(
    b3d: B3D,
    sector: str,
    external: dict[str, list] | None = None,
    skip_ids: set[int] | None = None,
) -> list:
    """Mallas que deben dibujarse en el mundo.

    Los polígonos t8 (carreteras, vallas, bosque, ventanas...) se añaden en
    todos los sectores.  Además se resuelven los conectores t18 y los espacios
    t24: los prototipos que el motor guarda en el origen se sustituyen por sus
    copias colocadas.  Los prototipos sin conector se descartan en el
    empaquetado porque quedan amontonados en (0, 0).

    ``external``/``skip_ids`` permiten resolver props estáticos de COMMON.B3D y
    omitir sus estados de animación alternativos.
    """
    del sector  # se conserva en la firma por compatibilidad con las llamadas
    poly8_ids = {id(mesh) for mesh in b3d.meshes8}
    instances = [
        (mesh, matrix)
        for mesh, matrix in b3d.resolve_instances(external=external, skip_ids=skip_ids)
        if poly8_mesh_visible(b3d, mesh, poly8_ids)
    ]
    placed_ids = {id(mesh) for mesh, _ in instances}
    base = [
        mesh for mesh in list(b3d.meshes) + list(b3d.meshes8)
        if poly8_mesh_visible(b3d, mesh, poly8_ids)
    ]
    result = [mesh for mesh in base if id(mesh) not in placed_ids]
    for mesh, matrix in instances:
        result.append(replace(mesh, instance=matrix, placed=True))
    return result


def build_sector_pack(
    b3d: B3D,
    sector: str,
    out_dir: Path,
    texture_keys: set[str],
    external: dict[str, list] | None = None,
    skip_ids: set[int] | None = None,
) -> dict:
    # material name -> list of meshes.  Se agrupa por nombre, no por índice,
    # porque las mallas externas de COMMON.B3D traen índices de otro fichero.
    by_mat: dict[str, list] = defaultdict(list)
    for mesh in sector_meshes(b3d, sector, external, skip_ids):
        name = mesh.material_name
        if not name:
            name = (
                b3d.materials[mesh.material]
                if mesh.material < len(b3d.materials) else f"mat_{mesh.material}"
            )
        by_mat[name].append(mesh)

    vertices = bytearray()
    indices = bytearray()
    vertex_count = 0
    index_count = 0
    bounds_min = [math.inf, math.inf, math.inf]
    bounds_max = [-math.inf, -math.inf, -math.inf]
    # Bounds "útiles" para streaming/minimapa: excluyen agua/ríos, que a veces
    # se extienden mucho más allá del núcleo del sector.
    stream_min = [math.inf, math.inf, math.inf]
    stream_max = [-math.inf, -math.inf, -math.inf]
    road_min = [math.inf, math.inf, math.inf]
    road_max = [-math.inf, -math.inf, -math.inf]
    materials = []

    for mat_index, mat_name in enumerate(sorted(by_mat)):
        is_water = bool(re.search(r"water|river|voda|sea|lake|pond|refl_|bump_", mat_name.lower()))
        is_road = bool(ROAD_RE.search(mat_name.lower()))
        meshes = by_mat[mat_name]
        first_index = index_count
        mat_vertices: list[tuple[float, float, float, float, float, float, float, float]] = []
        mat_indices: list[int] = []
        has_normals = True

        for mesh in meshes:
            block = mesh.vertices
            positions = block.positions
            uvs = block.uvs
            normals = block.normals
            wpos = mesh.world_positions()
            place = PROTO_PLACEMENTS.get(sector, {}).get(mesh.node_name)
            rot = 0.0
            ca, sa = 1.0, 0.0
            if place:
                tx, tz, ty, deg = place
                rot = math.radians(deg)
                ca, sa = math.cos(rot), math.sin(rot)
                wpos = [(px * ca + pz * sa + tx, py + ty, -px * sa + pz * ca + tz)
                        for px, py, pz in wpos]
            elif mesh.placed:
                # Ya viene transformada por resolve_instances: no es un
                # prototipo en el origen.
                pass
            elif wpos and all(abs(px) < 300 and abs(pz) < 300 and py < 100
                              for px, py, pz in wpos):
                # Prototipo en el origen sin colocación conocida: el motor no
                # lo dibuja ahí (aparecería amontonado y flotando).
                continue
            base = len(mat_vertices)
            for i, (x, y, z) in enumerate(positions):
                wx, wy, wz = wpos[i]
                if normals is not None:
                    nx, ny, nz = transform_normal(mesh, *normals[i])
                    if place and rot:
                        nx, ny, nz = nx * ca + nz * sa, ny, -nx * sa + nz * ca
                    if mesh.instance is not None:
                        nx, ny, nz = transform_instance_normal(
                            mesh.instance, nx, ny, nz
                        )
                else:
                    has_normals = False
                    nx, ny, nz = 0.0, 0.0, 1.0
                u, v = (uvs[i] if uvs is not None else (0.0, 0.0))
                flip_u, flip_v = UV_FLIP.get(mat_name, (False, False))
                if flip_u:
                    u = 1.0 - u
                if flip_v:
                    v = 1.0 - v
                mat_vertices.append((wx, wy, wz, nx, ny, nz, u, v))
                # Los B3D usan y=-10000 como "vértice oculto" en los recortes
                # de bosques y ríos.  No debe contaminar los bounds del mundo.
                if HIDDEN_Y <= wy <= HIDDEN_Y_MAX:
                    if wx < bounds_min[0]: bounds_min[0] = wx
                    if wy < bounds_min[1]: bounds_min[1] = wy
                    if wz < bounds_min[2]: bounds_min[2] = wz
                    if wx > bounds_max[0]: bounds_max[0] = wx
                    if wy > bounds_max[1]: bounds_max[1] = wy
                    if wz > bounds_max[2]: bounds_max[2] = wz
                    if is_road:
                        if wx < road_min[0]: road_min[0] = wx
                        if wy < road_min[1]: road_min[1] = wy
                        if wz < road_min[2]: road_min[2] = wz
                        if wx > road_max[0]: road_max[0] = wx
                        if wy > road_max[1]: road_max[1] = wy
                        if wz > road_max[2]: road_max[2] = wz
                    if not is_water:
                        if wx < stream_min[0]: stream_min[0] = wx
                        if wy < stream_min[1]: stream_min[1] = wy
                        if wz < stream_min[2]: stream_min[2] = wz
                        if wx > stream_max[0]: stream_max[0] = wx
                        if wy > stream_max[1]: stream_max[1] = wy
                        if wz > stream_max[2]: stream_max[2] = wz
            for i in range(0, len(mesh.indices) - 2, 3):
                a, b, c = mesh.indices[i], mesh.indices[i + 1], mesh.indices[i + 2]
                if a >= len(positions) or b >= len(positions) or c >= len(positions):
                    continue
                # Ignora triángulos que usen vértices centinela: los recortes
                # de bosque usan -10000 y +1000000, que no son alturas reales.
                if any(
                    not HIDDEN_Y <= wpos[k][1] <= HIDDEN_Y_MAX
                    for k in (a, b, c)
                ):
                    continue
                mat_indices.extend((base + a, base + b, base + c))

        if not mat_indices:
            continue

        if not has_normals:
            # Normales suaves calculadas por área para el material completo.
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
                (x, y, z, *(lambda l: (a[0] / l, a[1] / l, a[2] / l))(math.sqrt(sum(v * v for v in a)) or 1.0), u, v)
                for (x, y, z, _nx, _ny, _nz, u, v), a in zip(mat_vertices, acc)
            ]

        for x, y, z, nx, ny, nz, u, v in mat_vertices:
            vertices.extend(struct.pack("<8f", x, y, z, nx, ny, nz, u, v))
        for idx in mat_indices:
            indices.extend(struct.pack("<I", vertex_count + idx))
        vertex_count += len(mat_vertices)
        index_count += len(mat_indices)

        tex = find_texture(mat_name, texture_keys)
        materials.append({
            "name": mat_name,
            "color": material_color(mat_name, mat_index),
            "texture": tex,
            "road": bool(ROAD_RE.search(mat_name.lower())),
            "alpha": bool(FOLIAGE_RE.search(mat_name) or PLANE_RE.search(mat_name)),
            "firstIndex": first_index,
            "indexCount": len(mat_indices),
        })

    bin_name = f"{sector}.bin"
    bin_path = out_dir / "sectors" / bin_name
    bin_path.parent.mkdir(parents=True, exist_ok=True)
    with bin_path.open("wb") as f:
        f.write(vertices)
        f.write(indices)

    if not math.isfinite(stream_min[0]):
        stream_min = bounds_min
        stream_max = bounds_max
    if not math.isfinite(road_min[0]):
        road_min = bounds_min
        road_max = bounds_max

    return {
        "name": sector,
        "bin": f"sectors/{bin_name}",
        "bytes": len(vertices) + len(indices),
        "vertexStride": 32,
        "vertexCount": vertex_count,
        "indexCount": index_count,
        "triangles": index_count // 3,
        "bounds": {"min": bounds_min, "max": bounds_max},
        "streamBounds": {"min": stream_min, "max": stream_max},
        "roadBounds": {"min": road_min, "max": road_max},
        "materials": materials,
    }


# ---------------------------------------------------------------------------
# instancias de árboles (tipo 40)
# ---------------------------------------------------------------------------

def collect_trees(b3d: B3D) -> list[dict]:
    """Los t40 de tipo TreeXXX contienen posición, altura y escala.

    Payload: f32 x, f32 y, f32 z, f32 scale, ... + nombre del generador
    ("TreeGenerator1").  y es -z del mundo, z es la altura (conversión B3D).
    """
    trees: list[dict] = []

    def walk(node) -> None:
        if node.type == 40 and node.name.lower().startswith("tree"):
            d = node.offset + 40
            if d + 16 <= len(b3d.data):
                x = struct.unpack_from("<f", b3d.data, d)[0]
                y = struct.unpack_from("<f", b3d.data, d + 4)[0]
                z = struct.unpack_from("<f", b3d.data, d + 8)[0]
                s = struct.unpack_from("<f", b3d.data, d + 12)[0]
                if abs(x) < 100000 and abs(y) < 100000 and abs(z) < 100000 and 0 < s < 500:
                    trees.append({"x": x, "y": y, "z": z, "s": s, "n": node.name})
        for child in node.children:
            walk(child)

    walk(b3d.root)
    return trees


# ---------------------------------------------------------------------------
# campo de altura (para conducir sobre el terreno)
# ---------------------------------------------------------------------------

GROUND_RE = re.compile(
    r"road|asf|dor|trassa|grass|trava|ter|zem|field|gazon|green|ground|sand|pesok|"
    r"concrete|beton|bridge|most|slope|gravel|plitka|tile",
    re.I,
)
NOT_GROUND_RE = re.compile(r"water|river|voda|sea|lake|pond|refl_|bump_|tree|forest|leaf|sky|sphere", re.I)


def build_heightfield(b3d: B3D, name: str, bounds: dict, out: Path,
                      max_cells: int = 512) -> dict:
    """Rasteriza carretera/terreno en una rejilla de alturas cuantizada.

    Se guarda como Uint16 con minY/maxY por sector.  Los huecos se rellenan
    con el vecino válido más cercano (BFS), porque el B3D trae parches.
    """
    from collections import deque

    minx, minz = bounds["min"][0], bounds["min"][2]
    maxx, maxz = bounds["max"][0], bounds["max"][2]
    span = max(maxx - minx, maxz - minz, 1.0)
    cell = max(2.0, span / max_cells)
    width = max(1, int(math.ceil((maxx - minx) / cell)) + 1)
    height = max(1, int(math.ceil((maxz - minz) / cell)) + 1)
    size = width * height
    values: list[float | None] = [None] * size
    priority: list[int] = [0] * size
    covered = bytearray(size)

    for mesh in b3d.meshes:
        mat = mesh.material_name or (
            b3d.materials[mesh.material] if mesh.material < len(b3d.materials) else ""
        )
        if not GROUND_RE.search(mat) or NOT_GROUND_RE.search(mat):
            continue
        # La carretera tiene prioridad sobre el terreno en la misma celda.
        road_priority = 2 if ROAD_RE.search(mat.lower()) else 1
        pts = mesh.world_positions()
        idx = mesh.indices
        for i in range(0, len(idx) - 2, 3):
            a, b, c = idx[i], idx[i + 1], idx[i + 2]
            if max(a, b, c) >= len(pts):
                continue
            ax, ay, az = pts[a]
            bx, by, bz = pts[b]
            cx, cy, cz = pts[c]
            if any(not HIDDEN_Y <= v <= HIDDEN_Y_MAX for v in (ay, by, cy)):
                continue
            den = (bz - cz) * (ax - cx) + (cx - bx) * (az - cz)
            if abs(den) < 1e-9:
                continue
            x0 = min(ax, bx, cx)
            x1 = max(ax, bx, cx)
            z0 = min(az, bz, cz)
            z1 = max(az, bz, cz)
            i0 = max(0, int((x0 - minx) / cell))
            i1 = min(width - 1, int((x1 - minx) / cell) + 1)
            j0 = max(0, int((z0 - minz) / cell))
            j1 = min(height - 1, int((z1 - minz) / cell) + 1)
            for j in range(j0, j1 + 1):
                pz = minz + (j + 0.5) * cell
                for ii in range(i0, i1 + 1):
                    px = minx + (ii + 0.5) * cell
                    w1 = ((bz - cz) * (px - cx) + (cx - bx) * (pz - cz)) / den
                    w2 = ((cz - az) * (px - cx) + (ax - cx) * (pz - cz)) / den
                    w3 = 1.0 - w1 - w2
                    if w1 < -0.001 or w2 < -0.001 or w3 < -0.001:
                        continue
                    hval = w1 * ay + w2 * by + w3 * cy
                    k = j * width + ii
                    covered[k] = 1
                    if values[k] is None or road_priority > priority[k] or (
                        road_priority == priority[k] and hval > values[k]
                    ):
                        values[k] = hval
                        priority[k] = road_priority

    # Rellenar huecos desde las celdas válidas.
    queue = deque(k for k, v in enumerate(values) if v is not None)
    if not queue:
        values = [0.0] * size
    else:
        while queue:
            k = queue.popleft()
            j, i = divmod(k, width)
            for ni, nj in ((i - 1, j), (i + 1, j), (i, j - 1), (i, j + 1)):
                if 0 <= ni < width and 0 <= nj < height:
                    nk = nj * width + ni
                    if values[nk] is None:
                        values[nk] = values[k]
                        queue.append(nk)

    valid = [v for v in values if v is not None]
    ymin = min(valid)
    ymax = max(valid)
    data = bytearray(size * 2)
    scale = 65535.0 / (ymax - ymin) if ymax > ymin else 0.0
    for k, v in enumerate(values):
        q = 0 if not scale else max(0, min(65535, int(round((v - ymin) * scale))))
        struct.pack_into("<H", data, k * 2, q)

    hdir = out / "heights"
    hdir.mkdir(parents=True, exist_ok=True)
    (hdir / f"{name}.bin").write_bytes(bytes(data))
    (hdir / f"{name}_cov.bin").write_bytes(bytes(covered))
    return {
        "file": f"heights/{name}.bin",
        "coverageFile": f"heights/{name}_cov.bin",
        "width": width,
        "height": height,
        "minX": minx,
        "minZ": minz,
        "cell": cell,
        "minY": ymin,
        "maxY": ymax,
        "bytes": len(data),
    }


# ---------------------------------------------------------------------------
# minimapa 2D
# ---------------------------------------------------------------------------

def minimap_color(mat: str) -> tuple[int, int, int]:
    n = (mat or "").lower()
    if ROAD_RE.search(n):
        return (255, 170, 60)
    if re.search(r"water|river|voda|sea|lake|pond|refl_|bump_", n):
        return (60, 120, 200)
    if re.search(r"tree|forest|leaf|derev|les|kust", n):
        return (30, 110, 60)
    if re.search(r"grass|trava|ter|zem|field|gazon|green", n):
        return (45, 95, 55)
    if re.search(r"roof|krish|krov", n):
        return (150, 90, 80)
    if re.search(r"wall|house|dom|build|zavod|brick|sten|stos|store", n):
        return (160, 160, 170)
    return (105, 110, 120)


def build_minimap(sectors: dict[str, B3D], vmin: list[float], vmax: list[float],
                  out: Path, size: int = 1024,
                  external: dict[str, list] | None = None,
                  skip_ids: set[int] | None = None) -> dict:
    from PIL import Image, ImageDraw

    pad_x = max(1.0, (vmax[0] - vmin[0]) * 0.02)
    pad_z = max(1.0, (vmax[2] - vmin[2]) * 0.02)
    bounds = {
        "min": [vmin[0] - pad_x, 0.0, vmin[2] - pad_z],
        "max": [vmax[0] + pad_x, 0.0, vmax[2] + pad_z],
    }
    dx = max(1.0, bounds["max"][0] - bounds["min"][0])
    dz = max(1.0, bounds["max"][2] - bounds["min"][2])
    scale = (size - 24) / max(dx, dz)
    ox = 12 + ((size - 24) - dx * scale) / 2
    oz = 12 + ((size - 24) - dz * scale) / 2

    img = Image.new("RGB", (size, size), (10, 14, 18))
    draw = ImageDraw.Draw(img)
    for sector, b3d in sectors.items():
        for mesh in sector_meshes(b3d, sector, external, skip_ids):
            mat = mesh.material_name or (
                b3d.materials[mesh.material] if mesh.material < len(b3d.materials) else ""
            )
            col = minimap_color(mat)
            step = 1 if ROAD_RE.search(mat.lower()) or "water" in mat.lower() else 2
            for i, (x, y, z) in enumerate(mesh.world_positions()):
                if i % step or not HIDDEN_Y <= y <= HIDDEN_Y_MAX:
                    continue
                px = ox + (x - bounds["min"][0]) * scale
                pz = oz + (z - bounds["min"][2]) * scale
                if 0 <= px < size and 0 <= pz < size:
                    draw.point((px, pz), fill=col)
    file_name = "minimap.webp"
    img.save(out / file_name, "WEBP", quality=90)
    return {"file": file_name, "bounds": bounds}


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", default="iso_extracted/ENV")
    ap.add_argument("--common", default="iso_extracted/COMMON")
    ap.add_argument("--out", default="web_viewer/assets")
    ap.add_argument("--max-texture", type=int, default=1024)
    ap.add_argument("--no-textures", action="store_true")
    ap.add_argument("--only", default="", help="lista de sectores separada por comas")
    args = ap.parse_args()

    env = Path(args.env)
    common = Path(args.common)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    only = {s.strip().lower() for s in args.only.split(",") if s.strip()}

    # 1) Escanear .res sin decodificar.
    print("Escaneando texturas .res...")
    res_entries: dict[str, dict] = {}
    for res in sorted(env.glob("*.res")):
        res_entries.update(scan_res(res))
    for res in sorted(common.glob("*.res")):
        for key, meta in scan_res(res).items():
            res_entries.setdefault(key, meta)
    print(f"  {len(res_entries)} texturas encontradas")

    # 2) Parsear sectores y decidir texturas necesarias.
    print("Parseando B3D...")
    sectors: dict[str, B3D] = {}
    for path in sorted(env.glob("*.b3d")):
        sector = path.stem.lower()
        if only and sector not in only:
            continue
        try:
            # Los bloques t8 no son solo parches de carretera: también
            # contienen geometría que, si se saltan con el escáner genérico,
            # arrastra consigo los t35/t37 siguientes.  Se parsean en todos
            # los sectores (antes solo en `ap`).
            sectors[sector] = B3D(path, parse_poly8=True)
        except Exception as exc:  # pragma: no cover - diagnóstico
            print(f"  ERROR {sector}: {exc}", file=sys.stderr)

    print("Cargando props estáticos de COMMON...")
    common_b3d = None
    for candidate in (common / "COMMON.B3D", common / "common.b3d"):
        if candidate.exists():
            try:
                common_b3d = B3D(candidate, parse_poly8=True)
            except Exception as exc:  # pragma: no cover - diagnóstico
                print(f"  ERROR COMMON: {exc}", file=sys.stderr)
            break
    external: dict[str, list] = {}
    skip_ids: set[int] = set()
    if common_b3d is not None:
        external, skip_ids = common_props(common_b3d)
    print(f"  {len(external)} nombres, {len(skip_ids)} estados alternativos omitidos")

    texture_keys = set(res_entries)
    needed: set[str] = set()
    foliage: set[str] = set()
    for b3d in sectors.values():
        for mat in b3d.materials:
            tex = find_texture(mat, texture_keys)
            if tex:
                needed.add(tex)
                if FOLIAGE_RE.search(mat):
                    foliage.add(tex)
    if common_b3d is not None:
        for nodes in external.values():
            for node in nodes:
                for mesh in node.meshes + node.meshes8:
                    mat = (
                        common_b3d.materials[mesh.material]
                        if mesh.material < len(common_b3d.materials) else ""
                    )
                    tex = find_texture(mat, texture_keys)
                    if tex:
                        needed.add(tex)
                        if FOLIAGE_RE.search(mat):
                            foliage.add(tex)
    print(f"  {len(sectors)} sectores, {len(needed)} texturas usadas, {len(foliage)} de follaje")

    # 3) Extraer solo las texturas usadas.
    texture_index: dict[str, dict] = {}
    if args.no_textures:
        # Reutiliza el índice existente para no perder las texturas ya
        # extraídas ni dejar world.json sin referencia.
        existing_path = out / "textures.json"
        if existing_path.exists():
            try:
                texture_index = json.loads(
                    existing_path.read_text(encoding="utf-8")
                ).get("textures", {})
            except Exception:
                texture_index = {}
    if not args.no_textures:
        print("Extrayendo texturas a WebP...")
        tex_dir = out / "textures"
        used_names: set[str] = set()
        existing_textures: dict[str, dict] = {}
        existing_path = out / "textures.json"
        if existing_path.exists():
            try:
                existing_textures = json.loads(existing_path.read_text(encoding="utf-8")).get("textures", {})
                used_names = {Path(v["file"]).stem for v in existing_textures.values()}
            except Exception:
                existing_textures = {}
        for i, key in enumerate(sorted(needed)):
            meta = res_entries.get(key)
            if not meta:
                continue
            name = safe_name(key)
            while name in used_names:
                name += "_"
            used_names.add(name)
            file_name = f"{name}.webp"
            try:
                w, h = extract_texture(
                    meta, tex_dir / file_name, args.max_texture,
                    color_key=(
                        FOLIAGE_KEY if key in foliage
                        else BLACK_KEY if key.startswith("airport_planes")
                        else None
                    ),
                )
            except Exception as exc:
                print(f"  aviso: textura {key}: {exc}", file=sys.stderr)
                continue
            texture_index[key] = {"file": f"textures/{file_name}", "width": w, "height": h}
            if (i + 1) % 50 == 0:
                print(f"  {i + 1}/{len(needed)}")
        for key, rec in existing_textures.items():
            texture_index.setdefault(key, rec)
        (out / "textures.json").write_text(
            json.dumps({"version": 1, "textures": texture_index}, separators=(",", ":")),
            encoding="utf-8",
        )
        print(f"  {len(texture_index)} texturas -> {tex_dir}")

    # 4) Paquetes por sector.
    print("Empaquetando sectores...")
    world_sectors: dict[str, dict] = {}
    total_tris = 0
    total_mats = 0
    total_trees = 0
    for sector in sorted(sectors):
        pack = build_sector_pack(
            sectors[sector], sector, out, texture_keys, external, skip_ids
        )
        pack["heightField"] = build_heightfield(sectors[sector], sector, pack["streamBounds"], out)
        pack["trees"] = collect_trees(sectors[sector])
        (out / "sectors" / f"{sector}.json").write_text(
            json.dumps(pack, separators=(",", ":")), encoding="utf-8"
        )
        world_sectors[sector] = {
            "json": f"sectors/{sector}.json",
            "bin": pack["bin"],
            "bounds": pack["bounds"],
            "streamBounds": pack["streamBounds"],
            "roadBounds": pack["roadBounds"],
            "triangles": pack["triangles"],
            "materials": len(pack["materials"]),
            "bytes": pack["bytes"],
        }
        total_tris += pack["triangles"]
        total_mats += len(pack["materials"])
        total_trees += len(pack["trees"])
        print(f"  {sector}: {pack['triangles']} tris, {len(pack['materials'])} materiales, "
              f"{pack['bytes'] / 1048576:.2f} MB")

    all_min = [min(v["bounds"]["min"][i] for v in world_sectors.values()) for i in range(3)]
    all_max = [max(v["bounds"]["max"][i] for v in world_sectors.values()) for i in range(3)]
    view_min = [min(v["streamBounds"]["min"][i] for v in world_sectors.values()) for i in range(3)]
    view_max = [max(v["streamBounds"]["max"][i] for v in world_sectors.values()) for i in range(3)]

    # 5) Validación de colocación (los B3D ya están en un marco global).
    print("Validando colocación de sectores...")
    import subprocess
    place_script = Path(__file__).with_name("place_sectors.py")
    subprocess.run(
        [sys.executable, str(place_script), "--env", str(env),
         "--out", str(out / "sector_placement.json")],
        check=False,
    )

    # 6) Minimapa 2D con la geometría real (puntos coloreados por material).
    print("Generando minimapa...")
    minimap = build_minimap(
        sectors, view_min, view_max, out, external=external, skip_ids=skip_ids
    )

    # 6) Grafo WAY global.
    print("Construyendo grafo WAY global...")
    graph = way_graph.build(env)
    (out / "way_graph.json").write_text(json.dumps(graph, separators=(",", ":")), encoding="utf-8")

    # 7) Índice del mundo.
    world = {
        "version": 1,
        "coordinateSystem": "B3D world, Y up. Sectores ya colocados en el mismo marco.",
        "counts": {
            "sectors": len(world_sectors),
            "triangles": total_tris,
            "materials": total_mats,
            "trees": total_trees,
            "waySegments": graph["counts"]["segments"],
            "wayPoints": graph["counts"]["points"],
        },
        "bounds": {"min": all_min, "max": all_max},
        "viewBounds": {"min": view_min, "max": view_max},
        "minimap": minimap,
        "placement": "sector_placement.json",
        "sectors": world_sectors,
        "textures": "textures.json" if texture_index else None,
        "way": "way_graph.json",
    }
    if (out / "audio.json").exists():
        world["audio"] = "audio.json"
    if (out / "vehicles.json").exists():
        world["vehicles"] = "vehicles.json"
    (out / "world.json").write_text(json.dumps(world, indent=1), encoding="utf-8")
    print(f"Mundo: {len(world_sectors)} sectores, {total_tris} triángulos, "
          f"bounds {all_min} .. {all_max}")
    print(f"Salida: {out}")


if __name__ == "__main__":
    main()
