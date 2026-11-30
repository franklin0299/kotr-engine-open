#!/usr/bin/env python3
"""Parser compartido de archivos .way de King of the Road.

Formato verificado:

    WTWR (contenedor)
      MNAM  nombre del módulo
      GDAT (grafo)
        GROM* (una sala/grupo)
          RNAM  nombre de sala ("room_dc_003")
          RNOD* nodos de sala (NNAM / POSN / FLAG)
          RSEG* tramos
            ATTR / WDTH
            VDAT  u32 count + count * 24 bytes

Cada vértice VDAT son 24 bytes con la forma:

    u32 flags | f32 x | u32 flags | f32 y | u32 flags | f32 z

x/y son kilómetros (se multiplican por 1000 para metros) y z es la altura
del tramo en el marco del .way.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class WaySegment:
    points: list[tuple[float, float, float]] = field(default_factory=list)
    room: str = ""
    attrs: tuple[int, ...] = ()
    kind: int = 0
    width: float = 0.0


@dataclass
class WayRoom:
    name: str
    segments: list[WaySegment] = field(default_factory=list)
    nodes: list[tuple[float, float, float]] = field(default_factory=list)


def chunks(data: bytes, start: int, end: int):
    """Itera chunks alineados a 4 bytes dentro de [start, end)."""
    p = start
    while p + 8 <= end:
        tag = data[p:p + 4]
        size = struct.unpack_from("<I", data, p + 4)[0]
        payload = p + 8
        if payload + size > end:
            break
        yield tag, payload, size
        p = (payload + size + 3) & ~3


def _f32(data: bytes, off: int) -> float:
    return struct.unpack_from("<f", data, off)[0]


def _u32(data: bytes, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


def _read_vertex(data: bytes, off: int) -> tuple[float, float, float]:
    # Los dos primeros floats son el plano horizontal en km; el tercero es
    # la altura del .way (se conserva sin convertir).
    x = _f32(data, off + 4) * 1000.0
    y = _f32(data, off + 12) * 1000.0
    z = _f32(data, off + 20)
    return x, y, z


def parse_way(path: str | Path) -> list[WayRoom]:
    data = Path(path).read_bytes()
    rooms: list[WayRoom] = []

    for tag, payload, size in chunks(data, 0, len(data)):
        if tag != b"WTWR":
            continue
        for t2, p2, s2 in chunks(data, payload, payload + size):
            if t2 != b"GDAT":
                continue
            for t3, p3, s3 in chunks(data, p2, p2 + s2):
                if t3 != b"GROM":
                    continue
                room = WayRoom(name="")
                for t4, p4, s4 in chunks(data, p3, p3 + s3):
                    if t4 == b"RNAM":
                        room.name = data[p4:p4 + s4].split(b"\0", 1)[0].decode("latin1")
                    elif t4 == b"RNOD":
                        for t5, p5, s5 in chunks(data, p4, p4 + s4):
                            if t5 == b"POSN" and s5 >= 24:
                                room.nodes.append(_read_vertex(data, p5))
                    elif t4 == b"RSEG":
                        seg = WaySegment(room=room.name)
                        for t5, p5, s5 in chunks(data, p4, p4 + s4):
                            if t5 == b"VDAT":
                                count = _u32(data, p5)
                                for i in range(count):
                                    off = p5 + 4 + i * 24
                                    if off + 24 > p5 + s5:
                                        break
                                    seg.points.append(_read_vertex(data, off))
                            elif t5 == b"ATTR" and s5 >= 16:
                                seg.attrs = tuple(_u32(data, p5 + 4 * i) for i in range(4))
                                seg.kind = seg.attrs[0]
                            elif t5 == b"WDTH" and s5 >= 16:
                                # Dos mitades de anchura; se toma la mayor.
                                seg.width = max(_f32(data, p5 + 4), _f32(data, p5 + 12))
                        if len(seg.points) > 1:
                            room.segments.append(seg)
                if room.name:
                    rooms.append(room)
    return rooms


def load_all(env_dir: str | Path) -> dict[str, list[WayRoom]]:
    env = Path(env_dir)
    out: dict[str, list[WayRoom]] = {}
    for path in sorted(env.glob("*.way")):
        out[path.stem.lower()] = parse_way(path)
    return out


if __name__ == "__main__":
    import sys

    for name, rooms in load_all(sys.argv[1] if len(sys.argv) > 1 else "iso_extracted/ENV").items():
        segs = sum(len(r.segments) for r in rooms)
        pts = sum(len(s.points) for r in rooms for s in r.segments)
        print(f"{name}: {len(rooms)} rooms, {segs} segments, {pts} points")
