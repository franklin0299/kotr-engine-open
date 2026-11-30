# Historia del proyecto — King of the Road Web

Registro cronológico de cómo evolucionó el proyecto: qué se intentó, qué se
descubrió, qué se descartó y en qué estado está hoy.

> Los recursos originales (`.b3d`, `.res`, `.way`, `.sch`, etc.) siguen siendo
> propiedad de SoftLab-NSK. Este proyecto documenta formatos y construye un
> runtime propio; no redistribuye el juego.
>
> Las rutas `preview/...` que aparecen en este documento son capturas locales
> del autor y no forman parte del repositorio público.

---

## Resumen ejecutivo

El objetivo inicial era **ver y extraer el mapa de King of the Road / Hard Truck 2
en el navegador**. Con el tiempo el alcance creció hasta un **runtime WebGL**
capaz de cargar los 39 sectores, ensamblar el mundo, mostrar terreno y árboles y
conducir un camión.

Estado actual:

| Área | Estado |
|---|---|
| Parser B3D / WAY / RES | Funcional |
| Mundo global de 39 sectores | Funcional |
| Assets empaquetados | Funcional |
| Minimapa y streaming | Funcional |
| Modo conducir | Funcional (arcade) |
| Terreno de relleno | Aproximado |
| Árboles `t40` | 4.371 instancias |
| Farolas / vallas (`t33`, `t20`, `t23`) | Pendiente |
| Colisiones con edificios | Pendiente |
| Tráfico AI | Pendiente |
| Economía / misiones (`SDTE`) | Pendiente |

---

## Línea de tiempo

| Fase | Hito |
|---|---|
| 0 | Extracción del ISO y exploración de `King.exe`, `ENV/`, `COMMON/` |
| 1 | Primer visor B3D con Three.js y parser propio |
| 2 | Corrección de formatos de vértice y caras; texturas RES |
| 3 | Parser WAY, selector de sectores y exportadores |
| 4 | Diagnóstico de huecos: son del B3D original, no del parser |
| 5 | Evaluación: emular el `.exe` vs reimplementar en WebGL |
| 6 | Planes 1–3 y descubrimiento del mundo global |
| 7 | Pipeline de assets, modo mundo y streaming |
| 8 | Primer corte de conducción con camión real |
| 9 | Reparación visual: terreno de cobertura y árboles `t40` |

---

## Fase 0 — Extracción y exploración

Se partió del ISO del juego extraído en `iso_extracted/`:

- `King.exe`: **PE32 Win32**, importa `DDRAW.dll`, `DINPUT.dll`, `DSOUND.dll`,
  `WINMM.dll`; `truck.ini` trae `d3d=off`.
- `ENV/`: 39 sectores, cada uno con `.b3d`, `.way` y variantes `.res`.
- `COMMON/`: `trucks.b3d`, `cabines.b3d`, `COMMON.B3D`, texturas y sonidos.
- `MUSIC/`: 10 MP3.
- `vehicle.tech`: contenedor de físicas `.tch` (`truck2.tch`, `cars.tch`…).
- `.sch` y `GAME.CNF`: contenedor **`SDTE`** sin decodificar.

Primeras conclusiones:

- El juego es de 2001, con render por software sobre DirectDraw.
- No hay código fuente ni posibilidad razonable de ejecutar el `.exe` en un
  navegador moderno.
- Los datos están muy estructurados y son reutilizables.

---

## Fase 1 — Primer visor B3D

Se creó `web_viewer/` con Three.js vendorizado (sin CDN) y un parser B3D propio.

Primeras metas:

- Leer la cabecera `b3d\0`.
- Recorrer el árbol de nodos con marcadores `111/333/444/555/222`.
- Renderizar bloques de vértices `t37` y caras `t35`.
- Cargar un sector y orbitar con `OrbitControls`.

Problemas iniciales:

- Triángulos gigantes por usar mal el stride de `vFormat=258`.
- Caras desplazadas por leer mal el offset de `t35`.
- Materiales sin textura y colores planos.

---

## Fase 2 — Correcciones de formato

Se corrigieron los puntos que rompían la geometría:

| Elemento | Corrección |
|---|---|
| `vFormat=258` | stride **40 B**, no 24 |
| `vFormat=514` | stride **48 B** |
| `vFormat=2` | stride **32 B** |
| `vFormat=3` | stride **24 B** |
| Tipo `7` | stride **20 B**, count en `+48` |
| Tipo `35` | material en `+20`, caras desde `+28` |
| Caras `t35` | tamaño por `vFormat & 0x7F`; primer DWORD = índice |
| Tipo `10` | LOD; se atraviesa como contenedor |

También se documentó la cabecera:

- `0x04`: tamaño en DWORDs.
- `0x08`: offset de materiales.
- `0x10`: offset de nodos.
- `0x14`: tamaño de la sección de nodos.

Se añadió el **árbol de nodos** al visor (`?tree=1`) para depurar la jerarquía
real: `t5`, `t10`, `t33`, `t37`, `t35`, etc.

---

## Fase 3 — Texturas, WAY y exportadores

- `parseRes()`: decodifica texturas **RGB565** de los `.res`.
- Heurística material → textura (`mat_water` → `water.txr`, etc.).
- `parseWay()`: recorre `WTWR → GDAT → GROM → RSEG/VDAT`.
- Selector de sector y botón **Mostrar todos**.
- Exportador OBJ (`tools/export_sector.py`).
- Exportador GLB con texturas embebidas desde el visor.
- Inspector de estructura B3D.

En esta fase se creía que los sectores eran “salas locales” y que el grafo WAY
no se alineaba. Esa hipótesis se corrigió más adelante.

---

## Fase 4 — Diagnóstico de los huecos

Se investigó por qué faltaban trozos de carretera y terreno.

Resultado:

- `dc` tiene **49 mallas de carretera** y **1.496 triángulos**.
- Los huecos existen también renderizando **solo** las mallas de carretera.
- No era una pérdida del parser: el B3D guarda parches separados.
- El grafo `.way` es una capa de navegación, no la geometría de la carretera.

Se añadieron herramientas de diagnóstico:

- **Solo carretera (B3D)**.
- **Centrar carretera**.
- **Grafo WAY** (oculto por defecto).

---

## Fase 5 — Decisión: reimplementar en WebGL

Se evaluaron tres caminos:

| Camino | Viabilidad | Decisión |
|---|---|---|
| Traducir el `.exe` | No hay fuente | Descartado |
| Emular Windows/DirectDraw (v86, Wine-WASM) | Muy baja, pesado y legalmente problemático | Descartado |
| Reescribir el motor en TypeScript/WebGL | Alta, datos reutilizables | **Elegido** |

El `.exe` se usa solo para **entender formatos**, no para ejecutar el juego.

---

## Fase 6 — Planes y descubrimiento del mundo global

Se crearon tres planes:

- `plans/01-mundo-global/plan.md`
- `plans/02-conduccion/plan.md`
- `plans/03-juego-completo/plan.md`

Descubrimientos clave:

1. **Los `.way` forman un grafo global**: los extremos de sectores vecinos
   coinciden (`ab/da`, `ad/ae`, `ca/cb`, `cb/cc`…).
2. **Los B3D ya están en un marco global**: comparten vértices exactos en las
   fronteras (`ac/ad` en `z=1500`, `ah/aj` en `y=-150`, `ap/aq` en `x=-3250`).
3. Por tanto, **el transform por sector es la identidad**.
4. El grafo WAY sigue en **otro marco**; no se usa aún para tráfico.

---

## Fase 7 — Plan 1: pipeline y mundo global

Se construyó el pipeline offline:

| Herramienta | Función |
|---|---|
| `tools/way.py` | Parser compartido de `.way` |
| `tools/way_graph.py` | Grafo global, adyacencia y componentes |
| `tools/build_assets.py` | Packs de geometría, texturas, heightfields, árboles |
| `tools/place_sectors.py` | Valida colocación global y vecinos |
| `tools/verify_world.py` | Comprueba bins, índices, texturas y coberturas |
| `tools/extract_audio.py` | Extrae 151 sonidos a OGG |

Resultados:

- 39 sectores.
- **277.268 triángulos** empaquetados.
- **1.064 mallas** fusionadas por material.
- **380 texturas** usadas.
- **57 MB** de assets.
- Grafo WAY: **3.748 nodos**, **2.006 tramos**, **2 componentes**.
- **14 pares** de sectores vecinos detectados.
- Minimapa 2D generado desde la geometría real.

Se añadió `web_viewer/world.js`:

- Carga de packs.
- Streaming por radio.
- Minimapa.
- Etiquetas.
- Estadísticas.
- Modo `?mode=world`.

---

## Fase 8 — Plan 2: primer corte de conducción

Se exportó un camión real:

- `tools/build_vehicle.py`.
- Grupo `LNKTRK207_0` (Freightliner).
- **775 triángulos**, 11 materiales, 33 KB.
- Texturas extraídas de `COMMON/*.res`.

Se añadieron:

- **Heightfields** por sector (`Uint16`, hasta 513×513, celdas de 2–11,7 m).
- Prioridad de carretera sobre terreno.
- `web_viewer/drive.js`: física arcade, cámara persecución, HUD, ruedas y chasis
  procedurales.
- Modo `?mode=drive&sector=cf`.
- Prueba automática `?auto=1&steps=N`.

La física usa:

- Aceleración 7,5 m/s².
- Freno 16 m/s².
- Velocidad máxima 32 m/s.
- Marcha atrás 8 m/s.
- Muestreo de altura delante/detrás para pendientes.
- Reinicio con `R`.

---

## Fase 9 — Reparación visual del mapa

El mapa seguía mostrando parches flotantes. Se añadió una reparación aproximada:

### Terreno de cobertura

- Heightfield por sector.
- Máscara de **cobertura** de 1 byte por celda.
- Relleno de huecos con el vecino válido más cercano.
- Malla global de hierba solo donde hay cobertura o a menos de **4 celdas**.
- Paso de malla ≈ **3 m**.
- Altura interpolada bilinealmente.
- Malla bajada **1 m** para quedar bajo carreteras.
- El centro vacío del mapa no se rellena.

### Árboles `t40`

- 6.586 nodos `t40`; **4.371** con nombre `Tree*`.
- Payload: `f32 x, y, z, escala` + `TreeGenerator1`.
- Billboards cruzados con textura de árbol y `alphaTest`.
- Un `InstancedMesh` por sector con árboles.

### Camión

- Se corrigió el frontal (miraba a −Z; ahora se rota 180°).
- Spawn en el centro de la carretera usando centros de triángulos y PCA.
- Cámara con corrección para no quedar bajo el terreno.

---

## Fase 10 — Ingeniería inversa del generador de terreno

Se eligió el **camino C**: reproducir el generador original en lugar de
aproximarlo. Primeras conclusiones (detalle en `docs/terrain-engine.md`):

- `ENV/terrain0..2.raw` son **257 × 257 muestras de 2 B (132.098 B exactos)**,
  con precisión real de 8 bits (byte alto == byte bajo).
- **Son heightmaps**: el motor los convierte con
  `h = (v16/65535 - 0.5) * 100 + 474.9` (rango 424,9…524,9 m). La correlación
  inicial con los árboles dio R² ≈ 0 porque aún no se conocía la región ni la
  escala; un volcado de memoria lo confirmó con error < 0,0001 m.
- Región generada: **X 2050…5050, Z 3000…6000**, rejilla de 3 × 3 km con celdas
  de 3,90625 m.
- El motor crea el terreno en `0x619f60`: una región de **3 × 3 teselas de 1 km**
  centrada en (3550, −4500) B3D.
- Cada tesela reserva **3 matrices de 257 × 257 muestras de 16 B**
  `(altura, nx, ny, nz)`; `GetHeight` (`0x614a10`) devuelve la altura.
- La decodificación de fichero está en `0x613140`; las normales en `0x613210`.
- La malla se construye con una **triangulación voraz** (`marine/Greed.cpp`,
  `terrain/tgreed.cpp`), no con una rejilla regular.
- El motor registra `$$GeneratorOfTerrain` y `$$CollisionOfTerrain` como clases
  de script.

Herramienta: `tools/terrain_raw.py` (decodifica alturas y verifica contra el
volcado del juego).

Pendiente: colocación exacta de las 3 teselas, texturizado y si el motor
regenera la rejilla al moverse.

---

## Estado actual

### Lo que funciona

- Carga de los 39 sectores en un mundo global.
- Streaming y modo “todo el mundo”.
- Minimapa con carreteras, agua y edificios.
- Heightfields 39/39.
- Terreno de cobertura.
- 4.371 árboles instanciados.
- Camión real con física arcade.
- HUD y reinicio.
- Exportación OBJ/GLB (sector individual).
- 151 sonidos extraídos a OGG.

### Cifras actuales

| Métrica | Valor |
|---|---:|
| Sectores | 39 |
| Triángulos | 277.268 |
| Mallas empaquetadas | 1.064 |
| Texturas | 380 |
| Árboles | 4.371 |
| Heightfields | 39 |
| Draw calls (todo cargado) | ~1.094 |
| Assets | 57 MB |

### Limitaciones

- El terreno es **inferido**; los bordes de cobertura pueden verse escalonados.
- No se ha decodificado el generador original (`GeneratorOfTerrain`, `Greed.cpp`).
- Faltan farolas `t33`, barandillas `t20/t23` y objetos animados `t18`.
- No hay colisiones con edificios, vallas ni tráfico.
- La física no usa los `.tch` originales.
- El grafo WAY no está alineado con el B3D; no se usa para tráfico.
- `SDTE` (`.sch`, `GAME.CNF`) sigue pendiente: economía, misiones y módulos.
- `cabines.b3d` falla en un `t35` sin vértices previos.

---

## Decisiones que se mantienen

- **No** ejecutar el `.exe`; reimplementar el runtime.
- Three.js + WebGL2, sin CDN.
- Assets preprocesados (packs binarios, WebP, OGG, JSON).
- B3D como marco global canónico.
- El grafo WAY queda como capa separada hasta resolver su transform.
- Documentación y UI en español.

---

## Próximos pasos

1. **Props visuales**: `t33` farolas/postes y `t18` objetos animados.
2. **Colisiones**: decodificar `t20/t23`, construir mallas de colisión y usar
   Rapier o similar; añadir colisión de edificios.
3. **Terreno**: suavizar bordes de cobertura o acercarse al generador original.
4. **Tráfico AI**: alinear WAY con B3D o generar rutas desde las carreteras B3D.
5. **Juego**: decodificar `SDTE`, economía, trabajos, tiendas y UI.
6. **Audio y física fina**: motor, ambiente, `.tch`.

---

## Archivos clave

```text
web_viewer/
  index.html        UI, modos world/drive, carga de archivos
  b3d.js            parser B3D/WAY/RES y texturas
  world.js          mundo empaquetado, streaming, terreno y árboles
  drive.js          física arcade y cámara del camión
  vendor/           Three.js, OrbitControls, GLTFExporter

tools/
  b3d.py            parser B3D en Python
  way.py            parser WAY compartido
  way_graph.py      grafo global y adyacencia
  build_assets.py   pipeline de packs, heightfields, cobertura y árboles
  build_vehicle.py  exporta un camión de trucks.b3d
  place_sectors.py  valida el marco global
  verify_world.py   verificación de assets
  extract_audio.py  WAV → OGG
  export_sector.py  B3D + WAY → OBJ
  res_textures.py   extracción de texturas RES

plans/
  01-mundo-global/plan.md
  02-conduccion/plan.md
  03-juego-completo/plan.md

web_viewer/assets/
  world.json
  sectors/*.json, *.bin
  heights/*.bin, *_cov.bin
  textures/*.webp, textures.json
  vehicles/*, vehicles.json
  way_graph.json
  minimap.webp
  audio/*.ogg, audio.json

preview/            capturas del mundo, conducción y minimapa
README.md           documentación de formatos y uso
```

---

## Comandos de referencia

```bash
# Servidor local
python3 -m http.server 8000

# Pipeline completo
python3 tools/build_assets.py \
  --env iso_extracted/ENV \
  --common iso_extracted/COMMON \
  --out web_viewer/assets

# Camión
python3 tools/build_vehicle.py --group LNKTRK207_0

# Verificación
python3 tools/verify_world.py --assets web_viewer/assets

# Sonidos
python3 tools/extract_audio.py \
  --res iso_extracted/COMMON/COMMON.RES \
  --out web_viewer/assets/audio
```

URLs:

```text
http://localhost:8000/web_viewer/?mode=world
http://localhost:8000/web_viewer/?mode=world&sector=cf&dist=0.35
http://localhost:8000/web_viewer/?mode=world&terrain=0&trees=0
http://localhost:8000/web_viewer/?mode=drive&sector=cf
http://localhost:8000/web_viewer/?mode=drive&sector=cf&auto=1&steps=120
```

---

## Lecciones aprendidas

- Los huecos del mapa no eran un bug del parser: eran datos ausentes.
- Los B3D ya están colocados; el problema era el marco del WAY.
- El motor original generaba terreno; el visor solo tiene parches.
- Los `.sch` no son texto plano: usan un contenedor `SDTE` propio.
- Los camiones se ensamblan por piezas (`LNKTRK*`), no son un único modelo.
- Los `t40` son instancias con posición/escala, no geometría embebida.
- Para el navegador conviene empaquetar offline: B3D → bin, RES → WebP,
  WAV → OGG.

---

# Addendum — 29 nov 2026: entorno dinámico y Plan 4

Se montó un entorno para **ejecutar el juego original bajo Wine** y dejar de
depender solo del análisis estático. Objetivo inmediato: extraer el generador de
terreno (camino C) y, después, colisiones, props y tráfico.

## Entorno

| Elemento | Estado |
|---|---|
| Wine 11.0 + prefijo aislado `./wine_env` (1,8 GB) | listo |
| radare2 6.2.7 (`r2`, `rabin2`, `rasm2`) | listo |
| `python3-pefile`, `python3-capstone` 5.0.7 | listo |
| `strace`, `import`, `xwd`, `ffmpeg` | listo |
| X11 `:0.0`, `xdotool`, `wmctrl`, `xrandr` | listo |
| GL software (`swrast`, `zink`) | listo |
| `ptrace_scope = 0` | listo |
| `gdb` | pendiente |
| `xvfb` | pendiente |
| `r2ghidra` (decompilador) | opcional |

Reglas: usar siempre `WINEPREFIX=$PWD/wine_env`, inspección estática antes de
ejecutar, y guardar logs, volcados y scripts en `./analysis/`.

## Hechos del binario

`King.exe` es PE32 con:

```text
baddr 0x400000   pic false   nx false   relocs true   subsys Windows GUI
```

Sin ASLR ni DEP: **las direcciones del análisis estático valen en runtime**, así
que los breakpoints se pueden poner en direcciones absolutas.

## Terreno: resumen de lo verificado

- `ENV/terrain0..2.raw` son **257 × 257 muestras de 2 B** (132.098 B exactos),
  con 8 bits reales (byte alto == byte bajo).
- **Son heightmaps**: el motor aplica
  `h = (v16/65535 - 0.5) * 100 + 474.9`, es decir, rango 424,9…524,9 m.
- La hipótesis anterior de "máscaras de textura" era errónea: la correlación
  falló por no conocer la región ni la escala. Un volcado de memoria del juego
  dio error máximo 0,000034 m.
- Región generada: **X 2050…5050, Z 3000…6000**, 3 × 3 km, celdas de 3,90625 m.
- Cada muestra son 16 B: `(altura, nx, ny, nz)`; las normales se calculan por
  diferencias centrales.
- El motor crea la rejilla en `0x619f60`, carga en `0x613140` y calcula
  normales en `0x613210`.

### Direcciones de partida

| Dirección | Función |
|---|---|
| `0x571d43` | carga de nivel; abre las máscaras y registra las clases de script |
| `0x619f60` | constructor `CTerrain` |
| `0x61b400` | constructor de tesela (3 matrices de 257×257×16 B) |
| `0x61b350` | lectura de muestra con selección de capa |
| `0x614a10` | `GetHeight(x, z)` |
| `0x60cc20` | triangulación voraz |
| `0x6522dc`, `0x65237c`, `0x651f2c` | vtables de terreno, tesela y fuente |

## Hallazgo colateral: el combinat duplicado

En `aa` el combinat aparece **dos veces**: una en el origen del mapa (y≈0) y otra
en la meseta (y≈450). La copia del origen es la que se ve flotando en el centro
del mapa; parece un prototipo/instancia que el motor no renderiza. Habrá que
filtrarla por nodo al reparar el mapa.

## Archivos nuevos

| Archivo | Contenido |
|---|---|
| `docs/terrain-engine.md` | notas de RE del generador: formatos, clases, direcciones y plan |
| `tools/terrain_raw.py` | decodifica `terrain0..2.raw` a PNG + JSON |
| `preview/terrain_heights.png` | sombreado de las tres capas de altura |
| `preview/terrain_heights.json` | fórmula, región y estadísticas |
| `tools/build_combinat_terrain.py` | exporta la capa del combinat al visor |
| `web_viewer/assets/terrain/*` | `combinat.json` + `combinat.bin` |
| `plans/04-motor-original/plan.md` | Plan 4: análisis dinámico con Wine y paridad (F0–F8) |

También se añadió al `README.md` la tabla de **Planes** con enlaces a los cuatro.

## Siguiente paso

Fase **F0** del Plan 4: instalar `gdb` y `xvfb`, crear `analysis/`, copiar el
juego a `wine_env/drive_c/target_app/`, primer arranque con
`wine explorer /desktop=king,1024x768` y captura de pantalla.

Después, F2: breakpoint en `0x61b400`, watchpoint en `[tile+0x9d00]` y volcado de
las tres matrices para encontrar la función que rellena las alturas.

## Integración del terreno del combinat

- Se confirmó en runtime que `terrain0..2.raw` son **heightmaps**:
  `h = (v/255 - 0.5) * 100 + 474.9` (error máximo 0,000034 m frente al volcado
  de memoria del juego).
- Región generada: **X 2050…5050, Z 3000…6000**, 3 × 3 km, celda 3,90625 m.
- La tesela base (`terrain2.raw`) es repetible: sus bordes casan con ~1 m de
  error, así que el motor repite 3 × 3 una tesela de 1 km.
- Nuevo `tools/build_combinat_terrain.py`: exporta la capa a
  `assets/terrain/combinat.bin` (384 × 384, celda 7,8125 m).
- `world.js` incorpora `combinat_terrain` y lo usa como respaldo de altura en
  `sampleHeight`; el camión ya no cae al vacío en `aa`.
- Validación: depósito del combinat (3230, 4244) → capa 452,4 m; camión del
  juego 452,1 m.
- Nuevos parámetros de URL: `?mode=drive&sector=aa&x=3230&z=4244`.

Capturas: `preview/combinat_drive3.png`, `preview/combinat_world2.png`.

### Orientación del terreno

- El motor indexa la rejilla con `v = (maxZ - z) / cell` (coordenadas B3D,
  `y = -z`): la capa va espejada verticalmente.
- Referencias del juego guardadas en `analysis/refs/` (`Greystone.png`,
  `Map_all.jpg`); comparativa en `preview/combinat_vs_greystone.png`.
- Se conserva la versión previa al flip en
  `preview/combinat_terrain_mapped_sin_flip.png`.
