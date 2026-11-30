# Plan 1 — Base técnica y mundo global

## Estado de ejecución

Completado:

- [x] `tools/build_assets.py`: packs por sector, texturas WebP, WAY, minimapa.
- [x] `tools/way_graph.py`: 3.748 nodos, 2.006 tramos unidos, 2 componentes.
- [x] `tools/place_sectors.py`: valida que los B3D ya están en un marco global
      (transform identidad) y detecta 14 pares de sectores vecinos.
- [x] `tools/verify_world.py`: comprueba bins, rangos de índices y texturas.
- [x] `web_viewer/world.js`: carga, streaming, minimapa, etiquetas y estadísticas.
- [x] Modo `?mode=world` con selector de sector, radio y “Ver todo”.
- [x] `tools/extract_audio.py`: 151 sonidos WAV → OGG.

Hallazgo que simplifica el plan: los 39 B3D de `ENV/` **ya comparten un marco
global** y vértices exactos en las fronteras, así que no hace falta calcular un
transform por sector. El grafo `.way` sigue en otro marco y queda como capa de
navegación separada.

Resultado medido:

| Métrica | Valor |
|---|---:|
| Sectores | 39 |
| Triángulos empaquetados | 277.268 |
| Mallas (fusión por material) | 1.064 |
| Texturas usadas | 369 |
| Geometría | 31,93 MB |
| Assets totales | ~37 MB |
| Grafo WAY | 3.748 nodos / 2.006 tramos / 2 componentes |
| Sonidos | 151 (OGG) |

## Objetivo

Pasar del visor actual (sectores sueltos superpuestos) a un **runtime WebGL** que
carga los 39 sectores de `ENV/` como un único mundo continuo, con assets
optimizados y streaming por distancia.

Este plan no incluye conducción ni gameplay: solo deja el mundo listo y
verificable.

## Punto de partida

- `web_viewer/b3d.js` ya parsea B3D, WAY y RES.
- `tools/b3d.py` reproduce el parser en Python y sirve para diagnóstico.
- El grafo `.way` es global: 39 archivos, 2.259 tramos, ~11 × 11 km, con
  extremos compartidos entre sectores vecinos.
- ~~Cada B3D usa coordenadas locales; falta el transform por sector.~~
  **Corregido al ejecutar:** los B3D ya comparten un marco global y vértices de
  frontera; el transform es la identidad.
- ~~El modo "Mostrar todos" superpone sectores.~~ Al usar el marco global, los
  sectores se colocan correctamente.

## Alcance

Incluye:

- Pipeline offline de assets.
- Grafo global de carreteras y adyacencia entre sectores.
- Transform B3D → mundo por sector.
- Streaming y modo "Mundo global" en el visor.

No incluye:

- Camión, física, tráfico, economía, sonido de juego.
- Decodificación de `SDTE` (queda para el Plan 3).

## Pasos

### 1. Pipeline offline de assets

- [ ] Crear `tools/build_assets.py`.
- [ ] Definir un pack por sector: geometría fusionada por material, materiales,
      texturas y metadatos.
- [ ] Convertir B3D a un formato binario compacto o GLB por sector.
- [ ] Convertir texturas RES (RGB565/RGB4444) a WebP o KTX2.
- [ ] Convertir WAV de `COMMON.RES` a OGG/Opus (aunque se use en el Plan 2/3).
- [ ] Convertir WAY a JSON/binario con nodos, tramos, carriles y alturas.
- [ ] Generar un índice global: sectores, materiales, texturas y bounds.
- [ ] Cachear el resultado en `web_viewer/assets/` o carpeta equivalente.

**Hecho cuando:** el navegador carga un pack sin parsear B3D/RES en runtime y el
peso de texturas queda acotado.

### 2. Grafo global y adyacencia

- [ ] Cargar los 39 `.way` y unificar puntos con tolerancia (p. ej. 1 m).
- [ ] Construir nodos de cruce y aristas (tramos) con longitud y altura.
- [ ] Detectar componentes conexas y huecos.
- [ ] Guardar la adyacencia sector ↔ sector para precarga.
- [ ] Validar los empalmes ya detectados: `ab/da`, `ad/ae`, `ae/cb`,
      `ca/cb`, `cb/cc`, etc.

**Hecho cuando:** existe un grafo único con todos los sectores conectados
(salvo islas justificadas) y un JSON de adyacencia.

### 3. Transform por sector

- [ ] Extraer la nube de puntos de carretera de cada B3D (materiales
      `road/asf/dor/trassa`).
- [ ] Muestrear el `.way` del mismo sector.
- [ ] Probar 4 rotaciones (0/90/180/270), traslación, escala y altura base.
- [ ] Refinar con ICP 2D y calcular error medio.
- [ ] Guardar `{sector: {rot, scale, tx, tz, ty}}` en un JSON de placement.
- [ ] Validación visual: renderizar dos sectores vecinos y comprobar que la
      carretera y los edificios son continuos en la frontera.
- [ ] Respaldo si ICP falla: decodificar `ENV/mod_*.sch` para obtener la
      colocación explícita.

**Hecho cuando:** el error medio de alineación es < 5 m y no hay saltos visibles
entre sectores.

### 4. Streaming

- [ ] Cargar/descargar sectores según distancia a cámara.
- [ ] Precargar vecinos usando el grafo de adyacencia.
- [ ] Presupuesto de memoria para geometría y texturas.
- [ ] `InstancedMesh` para props repetidos cuando aplique.
- [ ] Fusión de mallas estáticas por material para bajar draw calls.
- [ ] Medir: draw calls, triángulos, memoria y tiempo de carga por sector.

**Hecho cuando:** recorrer el mapa en cámara libre mantiene 60 fps y memoria
estable.

### 5. Modo "Mundo global" en el visor

- [ ] Botón/URL `?mode=world`.
- [ ] Cámara libre con vuelo y teletransporte por sector.
- [ ] Etiquetas de sector y minimapa del grafo WAY.
- [ ] Estadísticas: sectores cargados, draw calls, triángulos, texturas.
- [ ] Mantener el modo sector individual para depuración.

**Hecho cuando:** se puede sobrevolar el mundo completo y aterrizar en cualquier
sector sin recargas manuales.

## Entregables

- `tools/build_assets.py` y packs generados.
- JSON de grafo global y adyacencia.
- JSON de transforms por sector.
- Visor con modo "Mundo global" y streaming.

## Criterios de aceptación

1. Los 39 sectores aparecen en su posición real, sin superponerse.
2. Las fronteras entre sectores vecinos son continuas.
3. El mundo se puede recorrer en cámara libre a 60 fps.
4. No se parsean B3D ni RES completos en cada carga.

## Riesgos y mitigación

| Riesgo | Mitigación |
|---|---|
| ICP no converge | Probar por room names, por extremos de WAY y, si hace falta, `mod_*.sch` |
| Transform inconsistente entre sectores | Validar pares vecinos y corregir manualmente los casos dudosos |
| Texturas usadas mal asignadas | Revisar heurística material → textura y permitir override |
| Memoria de texturas | KTX2 + carga por sector + límite de resolución |
| Geometría muy fragmentada | Fusión por material y sector; medir draw calls |

## Archivos previstos

- `tools/build_assets.py` (nuevo)
- `tools/way_graph.py` (nuevo)
- `tools/place_sectors.py` (nuevo)
- `web_viewer/b3d.js` (adaptar)
- `web_viewer/index.html` (modo mundo)
- `web_viewer/assets/` (generado)
