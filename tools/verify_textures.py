#!/usr/bin/env python3
"""Verifica que cada material empaquetado use la textura correcta.

Comprueba:
  - que la textura asignada exista en ``textures.json`` y en disco,
  - que coincida con la que produce ``texture_match`` (assets no obsoletos),
  - alias difusos (sufijos, guiones bajos, carreteras de túnel...),
  - materiales con nombre semántico que se quedaron sin textura,
  - texturas magenta (reflejos) aplicadas a superficies difusas,
  - texturas con alfa usadas por materiales opacos,
  - ficheros de textura compartidos por varias claves.

Uso:
    python3 tools/verify_textures.py
    python3 tools/verify_textures.py --strict --json /tmp/opencode/textures.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

from build_assets import material_key, texture_match

CATEGORIES = {
    "road": r"road|asf|dor|trassa|troad|highway|zebra|stos_asphalt",
    "water": r"water|river|voda|sea|lake|pond|refl_|bump_|waterfall|fontan",
    "forest": r"forest|tree|derev|les|kust|leaf",
    "grass": r"grass|trava|ter\d|ter000|zem|field|gazon|green|ground|sand|pesok|dirt|slope|bank",
    "build": r"house|dom|build|zavod|brick|sten|store|stos|roof|krish|krov|wall|door|gate|window|glass|shop|warehouse|depos|benzo",
    "fence": r"fence|zabor|confence",
    "tunnel": r"tun|tunnel",
}

# Materiales que pueden usar una textura magenta sin ser un error: reflejos,
# luces, lentes, radares y señalización.
MAGENTA_OK = re.compile(r"refl|bump|sky|lens|light|radar|glow|zebra|flare", re.I)
# Materiales que pueden usar alfa aunque el flag `alpha` sea falso.
ALPHA_OK = re.compile(r"tree|forest|leaf|derev|les|kust|fence|wire|grid|glass|window|lamp|light", re.I)
# Materiales sin textura revisados: no hay una textura difusa adecuada.
REVIEWED_UNTEXTURED = (
    (re.compile(r"^mat_river", re.I),
     "mapa de reflejo; river1 es rosa y no sirve como difusa"),
    (re.compile(r"^mat_fence04", re.I),
     "no existe la variante fence4 en los RES"),
    (re.compile(r"^mat_wall_s22_bridge$", re.I),
     "no hay textura específica para el muro del puente"),
    (re.compile(r"^mat_waterfall_", re.I),
     "solo existe waterfall5; es otra variante"),
)


def categories(name: str) -> set[str]:
    text = (name or "").lower()
    return {cat for cat, pattern in CATEGORIES.items() if re.search(pattern, text)}


def image_stats(path: Path) -> dict:
    with Image.open(path) as img:
        img = img.convert("RGBA").resize((32, 32))
        pixels = list(img.getdata())
    n = len(pixels) or 1
    magenta = sum(1 for r, g, b, _a in pixels if r > 180 and b > 180 and g < 100)
    alpha = sum(1 for _r, _g, _b, a in pixels if a < 16)
    avg = tuple(round(sum(p[i] for p in pixels) / n) for i in range(3))
    return {
        "avg": avg,
        "magenta": magenta / n,
        "alpha": alpha / n,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--assets", default="web_viewer/assets")
    parser.add_argument("--strict", action="store_true",
                        help="sale con error si hay asignaciones rotas o sospechosas")
    parser.add_argument("--all", action="store_true",
                        help="muestra también todos los alias y materiales sin textura")
    parser.add_argument("--json", default="",
                        help="guarda el informe completo en este fichero")
    args = parser.parse_args()

    root = Path(args.assets)
    index_path = root / "textures.json"
    if not index_path.exists():
        print(f"ERROR: falta {index_path}", file=sys.stderr)
        sys.exit(1)

    textures = json.loads(index_path.read_text(encoding="utf-8")).get("textures", {})
    keys = set(textures)

    materials: dict[str, dict] = {}
    errors: list[str] = []
    warnings: list[str] = []

    for pack_path in sorted((root / "sectors").glob("*.json")):
        pack = json.loads(pack_path.read_text(encoding="utf-8"))
        sector = pack.get("name", pack_path.stem)
        for mat in pack.get("materials", []):
            name = mat.get("name", "")
            rec = materials.setdefault(name, {
                "textures": Counter(),
                "tris": 0,
                "alphaFlag": False,
                "sectors": set(),
            })
            rec["textures"][mat.get("texture")] += 1
            rec["tris"] += mat.get("indexCount", 0) // 3
            rec["alphaFlag"] = rec["alphaFlag"] or bool(mat.get("alpha"))
            rec["sectors"].add(sector)

    image_cache: dict[str, dict] = {}
    methods: Counter[str] = Counter()
    textured = 0
    untextured = 0
    alias_rows: list[tuple[str, str | None, str, int]] = []
    untextured_rows: list[tuple[str, int]] = []
    reviewed_rows: list[tuple[str, int, str]] = []

    for name, rec in sorted(materials.items()):
        actual_set = {tex for tex in rec["textures"] if tex}
        if len(actual_set) > 1:
            errors.append(
                f"{name}: texturas distintas en distintos sectores: "
                f"{sorted(actual_set)}"
            )
        actual = next(iter(actual_set), None)
        expected, method = texture_match(name, keys)
        methods[method] += 1

        if actual:
            textured += 1
            if actual not in textures:
                errors.append(f"{name}: textura '{actual}' no está en textures.json")
            elif not (root / textures[actual]["file"]).exists():
                errors.append(
                    f"{name}: falta el fichero {textures[actual]['file']}"
                )
            if expected != actual:
                errors.append(
                    f"{name}: empaquetado='{actual}', esperado='{expected}' "
                    f"({method}); reconstruye los assets"
                )
            if method not in ("exact",):
                alias_rows.append((name, actual, method, rec["tris"]))
        else:
            untextured += 1
            if expected:
                errors.append(
                    f"{name}: sin textura en el pack, esperado='{expected}' ({method})"
                )

        if actual:
            if actual not in image_cache:
                file_path = root / textures.get(actual, {}).get("file", "")
                try:
                    image_cache[actual] = image_stats(file_path) if file_path else {}
                except Exception as exc:
                    image_cache[actual] = {"error": str(exc)}
            stats = image_cache[actual]
            if "error" in stats:
                errors.append(f"{name}: no se pudo leer '{actual}': {stats['error']}")
            else:
                if stats["magenta"] > 0.15 and not MAGENTA_OK.search(name):
                    warnings.append(
                        f"{name} -> {actual}: {stats['magenta']:.0%} de píxeles magenta "
                        f"(¿textura de reflejo aplicada como difusa?)"
                    )
                if stats["alpha"] > 0.5 and not rec["alphaFlag"] and not ALPHA_OK.search(name):
                    warnings.append(
                        f"{name} -> {actual}: textura con {stats['alpha']:.0%} de alfa "
                        f"pero el material está marcado como opaco"
                    )

        # Coherencia semántica básica.
        mat_cats = categories(name)
        tex_cats = categories(actual or "")
        compatible = bool(mat_cats & tex_cats)
        # El suelo de un túnel usa asfalto: tunnel + road es válido.
        if "tunnel" in mat_cats and "road" in tex_cats:
            compatible = True
        if actual and mat_cats and tex_cats and not compatible:
            warnings.append(
                f"{name} -> {actual}: categorías incompatibles "
                f"material={sorted(mat_cats)} textura={sorted(tex_cats)}"
            )
        if "fence" in mat_cats and actual and "fence" not in tex_cats:
            warnings.append(
                f"{name} -> {actual}: el material parece una valla pero la textura no"
            )

        # Materiales con nombre claramente texturizable que quedaron sin textura.
        if not actual and rec["tris"] >= 100:
            if re.search(r"road|fence|water|river|forest|tree|house|roof|wall|brick|window|tunnel|grass|poster", name, re.I):
                reason = next(
                    (why for pattern, why in REVIEWED_UNTEXTURED if pattern.match(name)),
                    None,
                )
                if reason:
                    reviewed_rows.append((name, rec["tris"], reason))
                else:
                    untextured_rows.append((name, rec["tris"]))

    # Ficheros de textura compartidos por varias claves.
    files: dict[str, list[str]] = defaultdict(list)
    for key, meta in textures.items():
        files[meta.get("file", "")].append(key)
    for file_name, file_keys in files.items():
        if len(file_keys) > 1:
            warnings.append(
                f"fichero compartido {file_name}: {', '.join(sorted(file_keys))}"
            )

    print(f"Materiales únicos: {len(materials)} (texturizados {textured}, sin textura {untextured})")
    print(f"Texturas en índice: {len(textures)}")
    print("Métodos:", ", ".join(f"{k}={v}" for k, v in sorted(methods.items())))
    if alias_rows:
        print(f"Alias no exactos: {len(alias_rows)}")
        if args.all:
            for name, tex, method, tris in alias_rows:
                print(f"  {name:28} -> {tex:18} [{method}] {tris} tris")
    if untextured_rows:
        print(f"Sin textura con nombre texturizable: {len(untextured_rows)}")
        for name, tris in sorted(untextured_rows, key=lambda row: -row[1]):
            print(f"  {name:28} {tris} tris")
    if reviewed_rows:
        print(f"Sin textura revisados: {len(reviewed_rows)}")
        for name, tris, reason in sorted(reviewed_rows, key=lambda row: -row[1]):
            print(f"  {name:28} {tris:5} tris  ({reason})")
    if warnings:
        print(f"\nAVISOS ({len(warnings)}):")
        for message in warnings[:60]:
            print(f"  - {message}")
        if len(warnings) > 60:
            print(f"  ... y {len(warnings) - 60} más")
    if errors:
        print(f"\nERRORES ({len(errors)}):")
        for message in errors[:60]:
            print(f"  - {message}")
        if len(errors) > 60:
            print(f"  ... y {len(errors) - 60} más")

    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({
            "materials": len(materials),
            "textured": textured,
            "untextured": untextured,
            "textures": len(textures),
            "methods": dict(methods),
            "aliases": [
                {"name": name, "texture": tex, "method": method, "triangles": tris}
                for name, tex, method, tris in alias_rows
            ],
            "untexturedCandidates": [
                {"name": name, "triangles": tris}
                for name, tris in untextured_rows
            ],
            "untexturedReviewed": [
                {"name": name, "triangles": tris, "reason": reason}
                for name, tris, reason in reviewed_rows
            ],
            "warnings": warnings,
            "errors": errors,
        }, indent=1), encoding="utf-8")
        print(f"Informe: {out}")

    if errors or (args.strict and warnings):
        sys.exit(1)


if __name__ == "__main__":
    main()
