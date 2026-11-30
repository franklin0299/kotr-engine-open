# Plan 4 — Motor original: análisis dinámico con Wine y paridad

## Objetivo

Dejar de aproximar el motor y **extraer su comportamiento real** ejecutando
`King.exe` bajo Wine con instrumentación (r2, gdb/winedbg, strace, capstone).

El primer objetivo concreto es el **generador de terreno** (camino C): localizar
la función que rellena las muestras 257×257, volcar las alturas reales y portar
el algoritmo. Después se aplica el mismo método a colisiones (`t20`/`t23`),
props (`t33`/`t18`), tráfico (WAY), física (`.tch`) y `SDTE`.

Este plan no sustituye al Plan 1 (mundo) ni al Plan 2 (conducción): los usa como
base y sustituye sus aproximaciones por datos del motor original.

## Depende de

- Plan 1: mundo global, packs y streaming.
- Plan 2: camión, física arcade y modo `?mode=drive`.
- `docs/terrain-engine.md`: hallazgos estáticos del terreno.
- `tools/terrain_raw.py`: decodificador de máscaras.

## Entorno verificado

| Elemento | Estado |
|---|---|
| Wine 11.0 + prefijo `./wine_env` (1,8 GB) | listo |
| radare2 6.2.7, `rabin2`, `rasm2` | listo |
| `python3-pefile`, `python3-capstone` 5.0.7 | listo |
| `strace`, `import`, `xwd`, `ffmpeg` | listo |
| X11 `:0.0` 1600×900, `xdotool`, `wmctrl` | listo |
| GL software (`swrast`, `zink`) | listo |
| `ptrace_scope = 0` | listo (gdb puede attach) |
| `gdb` | **falta** (`sudo apt install gdb`) |
| `xvfb` | **falta** (`sudo apt install xvfb`) |
| `r2ghidra` (decompilador) | **falta** (`r2pm -ci r2ghidra`) |

`King.exe` es PE32 con `baddr 0x400000`, `pic false`, `nx false` y `relocs
true`: **sin ASLR ni DEP**, así que las direcciones estáticas valen en runtime.

### Direcciones de partida

| Dirección | Función |
|---|---|
| `0x571d43` | carga de nivel: abre `terrain0/1/2.raw`, registra las clases de script |
| `0x619f60` | constructor `CTerrain` (3×3 teselas de 1 km) |
| `0x61b400` | constructor de tesela: 3 matrices de 257×257×16 B |
| `0x61b350` | lectura de muestra con selección de capa |
| `0x614a10` | `GetHeight(x, z)` |
| `0x60cc20` | triangulación voraz (`marine/Greed.cpp`) |
| `0x6522dc`, `0x65237c`, `0x651f2c` | vtables de terreno, tesela y fuente de datos |

## Reglas de trabajo

1. **Aislamiento**: siempre `WINEPREFIX=$PWD/wine_env`; nunca `~/.wine`.
2. **Primero estático, después dinámico**: `file`, `rabin2`, `pefile`, r2 antes
   de ejecutar.
3. **Todo dentro de `./analysis/`**: logs, volcados, notas y scripts.
4. **Documentar en `analysis/NOTES.md`** direcciones, funciones y hallazgos.
5. **Ejecuciones cortas** con `WINEDEBUG=+relay` (los logs crecen muy rápido).

Estructura:

```text
analysis/
  info.txt            rabin2 -I
  imports.txt         rabin2 -i
  strings.txt         rabin2 -z
  trace.log           WINEDEBUG=+file,+reg
  relay.log           WINEDEBUG=+relay (tramos cortos)
  NOTES.md            diario de hallazgos
  scripts/            scripts .r2, .gdb y Python (pefile/capstone)
  dumps/              volcados de memoria y matrices
  shots/              capturas del juego original
```

## Alcance

Incluye:

- Puesta en marcha del juego original bajo Wine con capturas reproducibles.
- Instrumentación: trazas de ficheros, API y memoria.
- Volcado y port del generador de terreno.
- Decodificación de colisión (`t20`/`t23`) y props (`t33`/`t18`).
- Alineación WAY → B3D y validación de física con `.tch`.

No incluye:

- Multijugador.
- Cinemáticas Indeo/AVI (solo se resuelven si bloquean el arranque).
- Redistribución de datos originales.

## Fases

### F0 — Entorno y arranque

- [ ] `sudo apt install gdb xvfb` y, opcional, `r2pm -ci r2ghidra`.
      *No hay sudo en este equipo: se usa `winedbg` + `tmux` y `xwd`.*
- [x] Crear `analysis/` y `analysis/{scripts,dumps,shots}`.
- [ ] Volcados estáticos con `rabin2` a `analysis/`.
- [x] Copiar el juego a `wine_env/drive_c/target_app/` (597 MB) para que pueda
      escribir ajustes y guardados sin tocar `iso_extracted/`.
- [x] Script `analysis/scripts/run_game.sh`:

```bash
export WINEPREFIX="$PWD/wine_env"
export WINEDEBUG="${WINEDEBUG:--all}"
wine explorer /desktop=king,1024x768 "C:\\target_app\\King.exe"
```

- [x] Primera ejecución y captura (`xwd`): `analysis/shots/game_depot.png`.
- [x] Resolver bloqueos de arranque:
  - [x] “Installation is required”: rellenar `[INSTALL] home/base` en `truck.ini`.
  - [ ] Versión de Windows a 98/2000 (no hizo falta).
  - [ ] DirectDraw: `LIBGL_ALWAYS_SOFTWARE=1`, `WINEDLLOVERRIDES="ddraw=b"`.
  - [ ] Ventana de 16 bits con Xvfb si el juego lo exige.
  - [ ] Vídeos de intro (`kotr.avi`): `winetricks quartz` o renombrar.

**Hecho cuando:** el juego llega al menú y se puede capturar una pantalla.

### F1 — Línea base y trazas de ficheros

- [ ] `strace -f -e trace=openat,pread64,lseek` durante la carga de nivel.
- [x] Confirmar **cuándo y cómo** se leen `terrain0/1/2.raw`: se leen enteros
      con `fread` de 2 B × 66.049 en `0x613140`.
- [x] `WINEDEBUG=+file` en una ejecución corta (`analysis/file_trace.log`).
- [ ] `WINEDEBUG=+ddraw`: superficies/texturas de la malla de terreno.
- [x] Guardar capturas de referencia en `analysis/shots/` (menú y meseta del
      combinat).

**Hecho cuando:** sabemos qué ficheros lee el motor al generar terreno y con qué
patrón de acceso.

### F2 — Instrumentación de memoria

- [x] Arrancar con `winedbg` en tmux (gdb no disponible).
- [x] Breakpoints de confirmación en `0x619f60` y `0x61b400`.
- [x] Tras `0x61b400`, leer `[tile+0x9d00]` y localizar las 3 matrices.
- [x] La función que escribe es `0x613140` (lectura del `.raw`) y `0x613210`
      (normales); no hizo falta watchpoint.
- [x] Script `analysis/scripts/dump_mem.py` para volcar:

```gdb
dump binary memory analysis/dumps/tile0.bin <ptr0> <ptr0+0x102010>
dump binary memory analysis/dumps/tile1.bin <ptr1> <ptr1+0x102010>
dump binary memory analysis/dumps/tile2.bin <ptr2> <ptr2+0x102010>
```

- [x] Documentar en `analysis/NOTES.md` la función de relleno y su firma.

**Hecho cuando:** tenemos la función que rellena las muestras y un volcado
válido de las 3 matrices.

### F3 — Generador de terreno (núcleo del plan)

- [x] Comparar los volcados con `terrain0/1/2.raw`: coincidencia exacta 1:1
      (error máximo 0,000034 m).
- [x] Alturas: fórmula `h = (v16/65535 - 0.5) * 100 + 474.9` (constantes en
      `.rdata`).
- [x] Escala y región: 424,9…524,9 m; X 2050…5050, Z 3000…6000; celda 3,90625 m.
- [x] Documentar el algoritmo en `docs/terrain-engine.md`.
- [x] Portar el muestreo a `tools/build_combinat_terrain.py`: tesela de 1 km
      repetida en 3 × 3 km, exportación a bin + JSON (384 × 384).
- [ ] Triangulación voraz (`Greed`) y pesos de textura desde las máscaras.
- [x] Integrar en `web_viewer/world.js` como capa `combinat_terrain` y
      respaldo de altura para el camión.
- [x] Validar la meseta del combinat: capa 452,4 m / camión del juego 452,1 m.
- [ ] Validar `db` y confirmar si el motor genera terreno en otras regiones.

**Hecho cuando:** el visor muestra el mismo relieve que el juego en las zonas
capturadas y `verify_world.py` sigue en `OK`.

### F4 — Colisiones reales (`t20` / `t23`)

- [ ] Localizar el lector de `t20`/`t23` en runtime (breakpoint en la carga de
      `hit_road_*` / `hit_obj_*`).
- [ ] Volcar su estructura y deducir el formato (vértices, planos, radios).
- [ ] Exportar mallas de colisión simplificadas por sector.
- [ ] Sustituir la ausencia actual de colisiones por Rapier o un resolvedor
      propio contra esas mallas.
- [ ] Validar choque con edificios, vallas y bordes de túnel.

**Hecho cuando:** el camión no atraviesa edificios ni vallas en `cf` y `db`.

### F5 — Props y objetos (`t33` / `t18`)

- [ ] Decodificar `t33` (posiciones absolutas, 92 B) y renderizar farolas/postes.
- [ ] Decodificar `t18` (objetos animados) y al menos su transform estático.
- [ ] Integrar en los packs de assets.
- [ ] Capturas comparativas antes/después.

**Hecho cuando:** farolas y objetos aparecen en su sitio en los sectores de
prueba.

### F6 — WAY → B3D y tráfico

- [ ] Usar el volcado de runtime para obtener la transformación exacta del grafo
      WAY al marco B3D.
- [ ] Validar con los 14 pares de frontera ya conocidos.
- [ ] Generar rutas y vehículos simples sobre el grafo alineado.
- [ ] Añadir tráfico AI básico en el visor.

**Hecho cuando:** hay vehículos circulando por la carretera en el modo conducir.

### F7 — Física y datos del juego

- [ ] Decodificar `vehicle.tech` / `*.tch` y comparar con la física arcade.
- [ ] Ajustar masa, potencia, frenada y suspensión con los valores reales.
- [ ] Enlazar con el Plan 3 para `SDTE`, economía y misiones.

**Hecho cuando:** la conducción usa parámetros del juego original.

### F8 — Paridad y cierre

- [ ] Tabla de paridad: terreno, colisiones, props, tráfico, física.
- [ ] Capturas lado a lado original vs visor.
- [ ] `tools/verify_world.py` en `OK` y documentación actualizada.
- [ ] `history.md` con la fase 11 y siguientes.

**Hecho cuando:** las diferencias visuales y de comportamiento están
documentadas y acotadas.

## Entregables

- `analysis/` con trazas, volcados, scripts y notas.
- Generador de terreno portado (`tools/build_terrain.py`).
- Mallas de colisión y props decodificados.
- Grafo WAY alineado y tráfico básico.
- Documentación: `docs/terrain-engine.md`, `README.md`, `history.md`.

## Riesgos y mitigaciones

| Riesgo | Mitigación |
|---|---|
| El juego no arranca en Wine (DDraw, CD, vídeo) | Xvfb 16 bits, `ddraw=b`, ISO montado, `quartz` |
| `winedbg` inestable | `gdb` attach con `ptrace_scope=0`; breakpoints mínimos |
| Logs de `+relay` gigantes | solo tramos cortos y `+file`/`strace` |
| Las alturas no salen de ningún fichero | puede ser generación procedural: portar el algoritmo, no los datos |
| El binario se reubica | ya verificado: `pic false`, base `0x400000` |
| Tiempo de análisis alto | fases independientes; cada una deja un entregable útil |

## Comandos de referencia

```bash
# Entorno
export WINEPREFIX=$PWD/wine_env
sudo apt install gdb xvfb
# r2pm -ci r2ghidra        # opcional

# Estático
rabin2 -I iso_extracted/King.exe > analysis/info.txt
rabin2 -i iso_extracted/King.exe > analysis/imports.txt
rabin2 -z iso_extracted/King.exe > analysis/strings.txt

# Ejecución con captura
wine explorer /desktop=king,1024x768 'C:\target_app\King.exe'
import -window root analysis/shots/boot.png

# Trazas
strace -f -e trace=openat,pread64,lseek \
  -o analysis/trace.log wine 'C:\target_app\King.exe'
WINEDEBUG=+file,+ddraw wine 'C:\target_app\King.exe' \
  > analysis/file_ddraw.log 2>&1

# Depuración
winedbg --gdb 'C:\target_app\King.exe'
# en otra terminal: gdb -ex 'target remote :1234'

# Xvfb 16 bits (si hace falta)
xvfb-run -s "-screen 0 1024x768x16" \
  wine explorer /desktop=king,1024x768 'C:\target_app\King.exe'
```

## Orden recomendado

| Fase | Prioridad | Sesiones estimadas |
|---|---|---|
| F0–F1 arranque y trazas | Alta | 1 |
| F2 instrumentación | Alta | 1 |
| F3 terreno | Alta | 2–4 |
| F4 colisiones | Media | 2 |
| F5 props | Media | 1–2 |
| F6 WAY/tráfico | Media | 2 |
| F7 física/SDTE | Baja | según Plan 3 |
| F8 paridad | Continua | — |

## Criterio de éxito global

El visor reproduce el **relieve, la textura y las colisiones** del juego original
en las zonas de prueba (`aa`/combinat, `cf`, `db`), con tráfico sobre el grafo
WAY real y física basada en los datos del juego.
