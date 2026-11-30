# Third-party tools and references

KOTR Engine Open is an independent clean-room project. It does not distribute
the original game, its data files, or any extracted game asset.

## Three.js

- **Project:** Three.js r160
- **License:** MIT
- **Copyright:** 2010-2023 Three.js Authors
- **Vendored files:** `web_viewer/vendor/three.module.js` and
  `web_viewer/vendor/addons/`
- **Why it is vendored:** the viewer must work offline and without a CDN.

The full MIT notice is reproduced in [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md).

## Hard Truck 1-2 Blender plugins (b3d_tools)

- **Project:** Hard Truck 1-2 Blender plugins, version 2.4.0
- **Authors:** Yuri Gladyshenko and Andrey Prozhoga; maintenance and updates by
  LabVaKars
- **License:** MIT
- **Copyright:** 2021 Andrey Prozhoga
- **Upstream:** <https://github.com/LabVaKars/Hard-Truck-1-2-Blender-plugins>

This project used the plugin as a **format reference** for the B3D block
structures (`t8`, `t18`, `t20`, `t23`, `t24`, `t33`, `t35`, `t36`, `t37`,
`t40`) and for the `t18`/`t24` placement semantics.

The plugin archive itself is **not bundled** in this repository. Its example
`.blend` scenes contain imported geometry and textures from the original game,
so redistributing the archive would violate the "no game assets" rule of this
project. Install it from its upstream repository if you want to use it.

The full MIT notice is reproduced in [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md).

## Pillow

- **Project:** Pillow
- **License:** HPND (Historical Permission Notice and Disclaimer)
- **Use:** decoding RGB565 `.txr` textures and writing WebP images.
- **Distribution:** declared in `requirements.txt`; not vendored.

## Game intellectual property

*King of the Road* / *Hard Truck 2* and all related names, data files, models,
textures, sounds and binaries are the property of their respective
rightsholders (SoftLab-NSK and successors). This repository is not affiliated
with or endorsed by them.

The four screenshots in `docs/screenshots/` are renders produced by this
viewer from the author's own legally obtained copy of the game. They are
included only as documentation of the viewer. If a rightsholder requests their
removal, they will be removed.
