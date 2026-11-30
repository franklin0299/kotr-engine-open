# Notas de análisis dinámico — King of the Road

Sesión: 2026-11-29. Objetivo: extraer el generador de terreno original.

## Entorno

- Prefijo aislado: `WINEPREFIX=$PWD/wine_env` (Wine 11.0).
- Juego copiado a `wine_env/drive_c/target_app/` (597 MB).
- Sin `gdb` ni `xvfb` (no hay sudo); se usó `winedbg` + `tmux`.
- `King.exe`: PE32, base `0x400000`, `pic false`, `nx false` → sin ASLR:
  las direcciones estáticas son válidas en runtime.

## Arranque

Al principio el juego salía con `warn.log`:

```text
warning : (29-11-26 09:33) Installation is required 0
```

Causa: `truck.ini` tenía `[INSTALL] home=__noinst` / `base=__noinst`.
Solución (la misma que haría el instalador):

```ini
[INSTALL]
home=C:\target_app
base=C:\target_app
movie=.
source=.
```

Arranque con ventana determinista:

```bash
cd wine_env/drive_c/target_app
WINEPREFIX="$PWD/wine_env" WINEDEBUG=-all \
  wine explorer /desktop=king,1024x768 'C:\target_app\King.exe'
```

Capturas: `xwd -id <ventana> | convert` → `analysis/shots/`.

## Depuración

`winedbg` en tmux:

```bash
tmux new-session -d -s wdbg \
  "WINEPREFIX=$PWD/wine_env winedbg 'C:\\target_app\\King.exe'"
tmux send-keys -t wdbg 'break *0x619f60' Enter
tmux send-keys -t wdbg 'c' Enter
```

Breakpoints usados:

- `0x619f60` — `Generate` del terreno (se dispara al empezar partida).
- `0x61b400` — carga de una capa (3 matrices de 257×257×16 B).
- `0x61a217` — retorno de la carga (para leer los punteros).

En el retorno:

```text
tile0 = 0x0c5c0020   tile1 = 0x0c6d0020   tile2 = 0x0c7e0020
```

Volcado con `/proc/<pid>/mem` (proceso parado):

```bash
# desde Python
f.seek(addr); data = f.read(0x102010)
```

Guardado en `analysis/dumps/tile0.bin` … `tile2.bin`.

## Hallazgo: fórmula de altura

```text
h = (v16 / 65535 - 0.5) * 100 + 474.9
```

Constantes en `.rdata`:

| Dirección | Valor |
|---|---|
| `0x652220` | 1/65535 |
| `0x64b248` | 0.5 |
| `0x64b2e8` | 100.0 |
| `0x652218` | 474.9 |
| `0x65221c` | -0.4 |

Verificación: 66.049 muestras comparadas, error máximo **0,000034 m**.

## Región

Leída del objeto de terreno:

```text
tamaño  3000 x 3000
centro  (3550, -4500)   [B3D]
bounds  X 2050..5050   Y -6000..-3000  (mundo Z 3000..6000)
celda   3.90625 m  (3000 / 768)
```

## Funciones

| Dirección | Función |
|---|---|
| `0x613140` | lee y decodifica `terrainN.raw` |
| `0x613210` | calcula normales `(nx, ny, nz)` |
| `0x619f60` | genera la rejilla del terreno |
| `0x61b400` | carga una capa (3 matrices de 257×257×16 B) |
| `0x614a10` | `GetHeight(x, z)` |

## Pendiente

- Colocación de las 3 capas/teselas dentro de la rejilla de 3×3 km.
- Texturizado de la malla.
- Si el motor regenera la rejilla al moverse por el mundo.
