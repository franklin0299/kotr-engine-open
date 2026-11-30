#!/usr/bin/env python3
"""Extrae los sonidos WAV de los .res y los convierte a OGG.

Los .res tienen una sección:

    SOUNDFILES 151\0
      snd\\crash9.wav\0
      u32 total_bytes
      RIFF....WAVE....   (total_bytes)

Salida:
    web_viewer/assets/audio/<nombre>.ogg
    web_viewer/assets/audio.json

Uso:
    python3 tools/extract_audio.py --res iso_extracted/COMMON/COMMON.RES \
        --out web_viewer/assets/audio
"""
from __future__ import annotations

import argparse
import json
import shutil
import struct
import subprocess
from pathlib import Path


def read_cstr(data: bytes, off: int) -> tuple[str, int]:
    end = data.find(b"\0", off)
    if end < 0:
        raise ValueError("string sin terminar")
    return data[off:end].decode("latin1"), end + 1


def find_sounds(data: bytes) -> list[tuple[str, bytes]]:
    marker = b"SOUNDFILES "
    start = data.find(marker)
    if start < 0:
        return []
    line_end = data.find(b"\0", start)
    if line_end < 0:
        return []
    line = data[start:line_end].decode("latin1")
    try:
        count = int(line.split()[1])
    except (IndexError, ValueError):
        return []
    pos = line_end + 1
    out: list[tuple[str, bytes]] = []
    for _ in range(count):
        if pos >= len(data):
            break
        name, pos = read_cstr(data, pos)
        if pos + 4 > len(data):
            break
        size = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        if pos + size > len(data) or size < 12:
            break
        out.append((name, data[pos:pos + size]))
        pos += size
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--res", nargs="+",
                    default=["iso_extracted/COMMON/COMMON.RES"])
    ap.add_argument("--out", default="web_viewer/assets/audio")
    ap.add_argument("--keep-wav", action="store_true")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict] = {}
    ffmpeg = shutil.which("ffmpeg")

    for res_path in args.res:
        path = Path(res_path)
        if not path.exists():
            continue
        for name, wav in find_sounds(path.read_bytes()):
            key = Path(name.replace("\\", "/")).stem.lower()
            if key in manifest:
                continue
            wav_path = out / f"{key}.wav"
            wav_path.write_bytes(wav)
            file_name = wav_path.name
            if ffmpeg:
                ogg_path = out / f"{key}.ogg"
                proc = subprocess.run(
                    [ffmpeg, "-y", "-loglevel", "error", "-i", str(wav_path),
                     "-c:a", "libvorbis", "-q:a", "3", str(ogg_path)],
                    capture_output=True,
                )
                if proc.returncode == 0 and ogg_path.exists():
                    file_name = ogg_path.name
                    wav_path.unlink()
            manifest[key] = {"file": f"audio/{file_name}", "bytes": len(wav)}
        print(f"{path.name}: {len(manifest)} sonidos acumulados")

    # Elimina WAV sobrantes si se convirtieron a OGG.
    if ffmpeg and not args.keep_wav:
        for wav in out.glob("*.wav"):
            if (out / (wav.stem + ".ogg")).exists():
                wav.unlink()

    (out.parent / "audio.json").write_text(
        json.dumps({"version": 1, "sounds": manifest}, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"{len(manifest)} sonidos -> {out}")
    print(f"índice -> {out.parent / 'audio.json'}")


if __name__ == "__main__":
    main()
