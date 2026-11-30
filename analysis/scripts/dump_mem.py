"""Volca memoria de un proceso Wine (parado con winedbg).

Ejemplo:

    python3 analysis/scripts/dump_mem.py --pid 2955 \
        --addr 0x0c5c0020 --size 0x102010 --out analysis/dumps/tile0.bin
"""

from __future__ import annotations

import argparse
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pid", type=int, required=True)
    ap.add_argument("--addr", type=lambda v: int(v, 0), required=True)
    ap.add_argument("--size", type=lambda v: int(v, 0), required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    with open(f"/proc/{args.pid}/mem", "rb", 0) as mem:
        mem.seek(args.addr)
        data = mem.read(args.size)
    if len(data) != args.size:
        raise SystemExit(f"leídos {len(data)} B de {args.size}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(data)
    print(f"{args.out}: {len(data)} B desde {args.addr:#x}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
