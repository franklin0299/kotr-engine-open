# KOTR Engine Open

**A WebGL map viewer and reverse-engineering toolkit for _King of the Road_ / _Hard Truck 2_ (SoftLab-NSK).**

KOTR Engine Open reconstructs the original 39-sector world from a user-supplied,
legally obtained copy of the game: B3D geometry, WAY road graphs, RES textures,
heightfields, object placement, and a drivable arcade mode. It is an independent
clean-room project and is **not** a distribution of the game.

> **No game files are included in this repository.**
> You must provide your own legal copy of *King of the Road* / *Hard Truck 2*.

---

## Screenshots

| Start area and store | Airport terminal |
|---|---|
| ![Start area](docs/screenshots/01-start-store.png) | ![Airport terminal](docs/screenshots/02-airport-terminal.png) |

| Driving on a reconstructed road | Global 39-sector world |
|---|---|
| ![Road](docs/screenshots/03-road-drive.png) | ![World overview](docs/screenshots/04-world-overview.png) |

---

## What it does

- **Full world viewer** — all 39 `ENV/` sectors in one global coordinate frame,
  with streaming, labels, a 2D minimap and a sector selector.
- **B3D parser** — handles containers, rooms, spaces, connectors, vertex blocks,
  polygon blocks and materials. Block types implemented include `t7`, `t8`,
  `t10`, `t18`, `t19`, `t20`, `t23`, `t24`, `t35`, `t36`, `t37` and `t40`.
- **Exact object placement** — resolves the game's `t18` "apply to" connectors
  and `t24` spaces instead of guessing coordinates. This is how the airport
  terminal, tower, hangars, fuel stations, light masts and store are placed.
- **WAY road graph** — parses `RSEG/VDAT` segments and `RNOD` nodes, builds a
  global graph and draws the road network in the viewer.
- **RES textures** — decodes RGB565 `.txr` data from `ENV/*.res` and
  `COMMON/*.res`, converts it to WebP and applies it to the B3D materials.
- **Heightfields** — decodes the original `terrain0..2.raw` heightmaps. The
  terrain formula was verified against a runtime memory dump with a maximum
  error of `0.000034 m`.
- **Drive mode** — arcade truck physics, height sampling, camera and HUD, using
  the real `trucks.b3d` model.
- **GLB / OBJ export** — export a sector from the viewer or with
  `tools/export_sector.py`, including textures, for Blender or other DCC tools.
- **Experimental placement editor** — `?mode=edit&sector=ap`; useful for
  diagnostics, not required for the normal viewer.

### Current status

| Metric | Value |
|---|---:|
| Sectors parsed | **39 / 39** |
| Triangles (packed world) | **511,539** |
| Materials | **2,045** |
| Textures | **397** |
| Tree instances | **5,514** |
| WAY segments | **2,006** |
| WAY points | **3,748** |

The `t8` polygon blocks (roads, fences, forest edges, tunnel surfaces and
windows) are parsed in all 39 sectors, not only in `ap`. Connector/space
placement (`t18`/`t24`) is also resolved globally, so the airport keeps its
terminal, control tower, two hangars, two fuel points, nine light masts and
access posts, while the other sectors recover their placed buildings, stands
and road furniture. Static props stored in `COMMON.B3D` are resolved as well:
gas stations, radars and road pins. Animated mines, trailers and collision-only
helpers are deliberately excluded. Material aliases also resolve underscore
variants such as `mat_grass_1` → `grass1` and `mat_troad4` → `road4`, without
applying the pink reflection texture used by `river1` to diffuse river
surfaces.

---

## Repository layout

```text
.
├── README.md
├── LICENSE
├── THIRD_PARTY_NOTICES.md
├── requirements.txt
├── docs/
│   ├── terrain-engine.md          # terrain formula and runtime evidence (ES)
│   ├── third-party.md             # third-party citations
│   └── screenshots/               # the only images in the repository
├── history.md                     # project history (ES)
├── plans/                         # reverse-engineering plans (ES)
├── tools/                         # Python parsers, builders and exporters
├── web_viewer/                    # browser viewer (HTML/JS + vendored Three.js)
└── analysis/
    ├── NOTES.md                   # dynamic analysis notes (ES)
    ├── ap_props_placed.json       # placement data
    └── scripts/                   # Wine/debug helper scripts
```

The Python and JavaScript source, documentation and the four screenshots are
tracked. The original game, extracted assets, generated packs and test captures
are excluded by `.gitignore`.

---

## Requirements

### Viewer and asset pipeline

- **Linux** (tested on Debian GNU/Linux 13, `trixie`).
- **Python 3.10+**.
- **Pillow** (`python3 -m pip install -r requirements.txt`).
- A modern browser with **WebGL 2** (Firefox or Chromium).
- A static HTTP server; `python3 -m http.server` is enough.
- Node.js is **not** required: Three.js is vendored in `web_viewer/vendor/`.

### Original game data (not included)

You need a legal installation or copy of *King of the Road* / *Hard Truck 2*.
The tools expect two directories:

```text
iso_extracted/
├── ENV/       # aa.b3d, aa.way, aa.res, terrain*.raw, ...
└── COMMON/    # COMMON.RES, trucks.b3d, cabines.b3d, ...
```

You can put them anywhere and pass `--env` / `--common` explicitly.

### Optional reverse-engineering environment

The original analysis was performed on Linux with an isolated Wine prefix:

| Component | Version / role |
|---|---|
| Debian GNU/Linux | 13 (`trixie`), X11 |
| Wine | 11.0, isolated `WINEPREFIX=$PWD/wine_env` |
| `winedbg`, `tmux` | runtime debugging |
| radare2 / `rabin2` / `rasm2` | 6.2.7, static analysis |
| `python3-pefile`, `python3-capstone` | PE parsing and disassembly |
| `strace` | syscall tracing |
| `xwd`, ImageMagick (`import`, `convert`), `ffmpeg` | screenshots and capture |
| `xdotool`, `wmctrl` | window control |
| X11 + software OpenGL (`swrast`, `zink`) | headless/software rendering |
| `gdb`, `xvfb` | optional, depending on the distribution |

`King.exe` is a PE32 executable. The game was run under Wine with software
rendering; the viewer itself does **not** need Wine. Wine is only used to run
and analyze the original executable.

---

## Quick start

### 1. Clone the repository

```bash
git clone https://github.com/<your-user>/kotr-engine-open.git
cd kotr-engine-open
```

### 2. Install the Python dependency

```bash
python3 -m pip install -r requirements.txt
```

### 3. Provide your own game data

Copy the game's `ENV/` and `COMMON/` directories into `iso_extracted/`:

```text
iso_extracted/ENV/
iso_extracted/COMMON/
```

Do not commit these files. They are ignored by `.gitignore`.

### 4. Build the packed world assets

```bash
python3 tools/build_assets.py \
  --env iso_extracted/ENV \
  --common iso_extracted/COMMON \
  --out web_viewer/assets
```

This creates `web_viewer/assets/` with sector binaries, textures, minimap,
heightfields, WAY graph and `world.json`. The directory is generated and is not
tracked by Git.

Useful options:

```bash
# Rebuild only one sector (fast iteration)
python3 tools/build_assets.py --only ap \
  --env iso_extracted/ENV --common iso_extracted/COMMON \
  --out web_viewer/assets

# Reuse existing textures.json and skip texture extraction
python3 tools/build_assets.py --no-textures \
  --env iso_extracted/ENV --common iso_extracted/COMMON \
  --out web_viewer/assets
```

After building, verify the assets:

```bash
python3 tools/verify_world.py --assets web_viewer/assets
python3 tools/verify_textures.py --strict
python3 tools/audit_map.py --stage 2 --check
```

### 5. Start a local server

```bash
python3 -m http.server 8000
```

Open:

```text
http://localhost:8000/web_viewer/
```

### Viewer modes

```text
# Global world with all sectors and minimap
http://localhost:8000/web_viewer/?mode=world

# Drive mode, starting at the airport
http://localhost:8000/web_viewer/?mode=drive&sector=ap

# Drive mode at explicit coordinates
http://localhost:8000/web_viewer/?mode=drive&sector=ap&x=-3053.3&z=4617.4&h=1.5&y=20.1

# Experimental placement editor
http://localhost:8000/web_viewer/?mode=edit&sector=ap
```

You can also use the **Folder** buttons in the viewer to load an `ENV/` or
`COMMON/` directory directly from disk, without pre-building the packs.

---

## Asset pipeline

| Tool | Purpose |
|---|---|
| `tools/b3d.py` | B3D reader, block parser, connector/space resolution and placement |
| `tools/build_assets.py` | builds the per-sector packs, textures, heightfields, minimap and `world.json` |
| `tools/audit_map.py` | per-sector geometry coverage report (t35, t8, instances, built triangles) |
| `tools/verify_textures.py` | material → texture audit: aliases, magenta/alpha textures, missing maps |
| `tools/way.py` | WAY reader (`RSEG`, `VDAT`, `RNOD`) |
| `tools/way_graph.py` | global WAY graph and sector adjacency |
| `tools/res_textures.py` | RGB565 `.txr` extraction to PNG/WebP |
| `tools/terrain_raw.py` | heightmap decoder and verification against memory dumps |
| `tools/build_combinat_terrain.py` | combinat terrain layer (`tile`, `mapped`, `stretch`) |
| `tools/export_sector.py` | OBJ export for Blender |
| `tools/build_vehicle.py` | truck model export |
| `tools/extract_audio.py` | audio extraction from RES |
| `tools/build_edit_props.py` | exports airport prototypes for the experimental editor |

The viewer itself is in `web_viewer/`:

| File | Purpose |
|---|---|
| `index.html` | UI, world/drive/edit modes, GLB export |
| `world.js` | world loading, streaming, terrain, textures, minimap |
| `drive.js` | arcade physics, camera and HUD |
| `b3d.js` | runtime B3D viewer for the Folder loader |
| `edit.js` | experimental placement editor |
| `vendor/` | Three.js r160 and addons (MIT) |

---

## Reverse-engineering documentation

The detailed notes are intentionally kept close to the code:

- [`docs/terrain-engine.md`](docs/terrain-engine.md) — terrain heightmap formula,
  memory addresses, runtime evidence and the 3 × 3 km region.
- [`analysis/NOTES.md`](analysis/NOTES.md) — Wine/`winedbg` session, breakpoints
  and memory dumps.
- [`plans/01-mundo-global/plan.md`](plans/01-mundo-global/plan.md) — world viewer.
- [`plans/02-conduccion/plan.md`](plans/02-conduccion/plan.md) — drive mode.
- [`plans/03-juego-completo/plan.md`](plans/03-juego-completo/plan.md) — full game.
- [`plans/04-motor-original/plan.md`](plans/04-motor-original/plan.md) — dynamic
  analysis of the original engine.
- [`history.md`](history.md) — chronological project history.

Most of these notes are in Spanish; the code and this README are in English.
Translations and corrections are welcome.

### Third-party reference

The B3D block formats and the `t18`/`t24` placement semantics were cross-checked
against the MIT-licensed **Hard Truck 1-2 Blender plugins (b3d_tools)** by Yuri
Gladyshenko, Andrey Prozhoga and LabVaKars. The plugin archive is **not bundled**
because its example `.blend` scenes contain game-derived geometry and textures.
See [`docs/third-party.md`](docs/third-party.md) and
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

---

## Legal disclaimer

This is an independent, non-commercial reverse-engineering and preservation
project. It is **not affiliated with, endorsed by, or sponsored by** SoftLab-NSK
or the current rightsholders of *King of the Road* / *Hard Truck 2*.

- This repository contains **no** original game binaries, models, textures,
  sounds, maps or extracted assets.
- You must supply your own legally obtained copy of the game.
- The four screenshots are renders produced by this viewer from the author's own
  legally obtained copy and are included only as documentation.
- All trademarks and copyrights remain the property of their respective owners.

If you are a rightsholder and believe something in this repository should be
removed, please open an issue and it will be addressed promptly.

---

## Contributing

Contributions, corrections and forks are welcome. Useful areas:

- Generalize the `t8` polygon parser to all sectors.
- Decode `t20`/`t23` collisions and surface types.
- Implement `t33` lights and `t40` generators.
- Decode SDTE module scripts and the economy/mission data.
- Build traffic AI on top of the WAY graph.
- Improve the UI, documentation and English/Spanish translations.

Please do not commit game files or extracted assets. Keep the repository
source-only.

---

## License

The original code in this repository is released under the **MIT License**.
See [`LICENSE`](LICENSE). Third-party components keep their own licenses; see
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

---

## Nota del autor

Hablo español. Si prefieres escribir en español para preguntar, reportar un
problema o proponer una mejora, puedes hacerlo con total confianza: los issues y
pull requests en español son bienvenidos.
