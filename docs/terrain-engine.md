# Motor de terreno original — notas de ingeniería inversa

> Las rutas `preview/...` que aparecen en este documento son capturas locales
> del autor y no forman parte del repositorio público.

Estado: **generador de alturas decodificado y verificado en runtime**. Quedan
abiertos la colocación exacta de las teselas y el texturizado.

Este documento sustituye a la hipótesis anterior (que consideraba las máscaras
como texturas): un volcado de memoria del juego demuestra que son **heightmaps**
y que el motor los convierte con una fórmula fija.

---

## 1. Resumen

- `ENV/terrain0.raw`, `terrain1.raw` y `terrain2.raw` son **heightmaps de
  257 × 257** con 8 bits reales (guardados en 16).
- El motor los convierte a metros con:

```text
h = (v16 / 65535 - 0.5) * 100 + 474.9
```

donde `v16` es la muestra de 16 bits (`byte * 257`). Equivalente:

```text
h = (byte / 255 - 0.5) * 100 + 474.9
```

- Rango resultante: **424,9 m … 524,9 m**.
- Región generada: **X 2050…5050, Z 3000…6000** (mundo), 3 × 3 km.
- Resolución: **3,90625 m** (`3000 / 768`).
- Comprobado contra un volcado de memoria del juego: **error máximo
  0,000034 m** (solo precisión float).

---

## 2. Formato del fichero

| Campo | Valor |
|---|---|
| Muestras | 257 × 257 = 66.049 |
| Bytes por muestra | 2 (16 bits) |
| Tamaño | 66.049 × 2 = **132.098 B** exactos |
| Precisión real | 8 bits (byte alto == byte bajo: `0x8888`, `0x9b9b`…) |
| Rango | 17..254 |

El motor lee 66.049 `WORD` y para cada uno calcula el float:

```asm
fild   value          ; WORD leído
fmul   [0x652220]     ; 1 / 65535
fsub   [0x64b248]     ; 0.5
fmul   [0x64b2e8]     ; 100.0
fadd   [0x652218]     ; 474.9
fstp   [array + i*16]
```

Constantes verificadas en `.rdata` y en memoria:

| Dirección | Valor | Significado |
|---|---|---|
| `0x652220` | 1,5259022e-05 | 1 / 65535 |
| `0x64b248` | 0,5 | centrado |
| `0x64b2e8` | 100,0 | amplitud |
| `0x652218` | 474,9 | altura base |
| `0x65221c` | −0,4 | umbral de una comprobación |

---

## 3. Funciones localizadas

| Dirección | Función |
|---|---|
| `0x6139b0` | constructor `CTerrain`: crea la fuente de datos y llama a `Generate` |
| `0x619f60` | `Generate(centro, ancho, alto)`: crea la rejilla y la carga |
| `0x61b400` | carga de una capa: reserva 3 matrices y calcula normales |
| `0x613140` | **lectura y decodificación** de un `terrainN.raw` |
| `0x613210` | cálculo de normales a partir de las alturas |
| `0x614a10` | `GetHeight(x, z)` |
| `0x61b350` | lectura de muestra con selección de capa |
| `0x60cc20` | triangulación voraz (`marine/Greed.cpp`) |

### Evidencia en runtime

Puesto un breakpoint en `0x61b400` (primera capa) y otro en su retorno:

```text
tile0 = 0x0c5c0020   tile1 = 0x0c6d0020   tile2 = 0x0c7e0020
tile0[0] = 478.233   tile1[0] = 461.763   tile2[0] = 473.920
```

`terrain0.raw[0] = 0x88 (136)` → `474.9 + (136/255 - 0.5) * 100 = 478.235`.
La comparación completa de las 66.049 muestras da error 0,000034 m.

---

## 4. Región y rejilla

Campos leídos del objeto de terreno (`this = 0x0b644e08`):

| Offset | Valor |
|---|---|
| `+0x9cb8` | 3000,0 (ancho) |
| `+0x9cbc` | 3000,0 (alto) |
| `+0x9cc0` | 3550,0 (centro X) |
| `+0x9cc4` | −4500,0 (centro Y B3D) |
| `+0x9cc8` / `+0x9ccc` | 2050,0 / 5050,0 |
| `+0x9cd0` / `+0x9cd4` | −3000,0 / −6000,0 |
| `+0x9cd8` / `+0x9cdc` | 3,90625 (celda) |
| `+0x9ce0` | 1,953125 (media celda) |

En coordenadas de mundo (B3D y → `-z`): **X 2050…5050, Z 3000…6000**.

Es la meseta del combinat (`aa`): los árboles de `aa` están a y≈450 y el agua a
y≈447, coherente con el rango 425…525.

### Muestras

Cada muestra ocupa **16 B**:

```text
float altura, float nx, float ny, float nz
```

La normal es unitaria y se calcula por diferencias centrales entre muestras
vecinas (`0x613210`).

---

## 5. Integración en el visor

- `tools/build_combinat_terrain.py` decodifica `terrain2.raw`, repite la tesela
  en la región 3 × 3 km y exporta:
  - `web_viewer/assets/terrain/combinat.json`
  - `web_viewer/assets/terrain/combinat.bin` (Float32, 384 × 384)
- `web_viewer/world.js`:
  - `addCombinatTerrain()` crea la malla `combinat_terrain`.
  - `_combinatHeight(x, z)` interpola la altura.
  - `sampleHeight()` la usa como respaldo cuando ningún heightfield de sector
    contiene el punto.
- El camión puede aparecer en coordenadas concretas con
  `?mode=drive&sector=aa&x=3230&z=4244`.
- Variantes de la capa (`?combinat=tile|mapped|stretch` y selector en el panel):
  - `tile`: tesela del motor repetida 3×3 (por defecto).
  - `mapped`: selección de las 3 capas por bloques de 257.
  - `stretch`: prototipo con la celda mal aplicada (escala 3×).

Validación: en el depósito del combinat (3230, 4244) la capa da **452,4 m**;
el camión del juego, colocado en ese punto, queda a **452,1 m**.

### Orientación

El motor indexa la rejilla en coordenadas B3D, donde el eje horizontal `y` es
`-z` del mundo.  Por eso la fila `j` (z = `minZ + j*cell`) se muestrea con:

```text
v = (maxZ - z) / cell
```

Es decir, la capa va **espejada verticalmente** respecto a una lectura directa
de `z`.  Las imágenes de referencia están en `analysis/refs/`:

- `Greystone.png`: mapa local del juego con la etiqueta “greystone”.
- `Map_all.jpg`: mapa completo de la isla.

Comparativa: `preview/combinat_vs_greystone.png`.

## 6. Abierto

- [ ] **Colocación de teselas**: hay 3 ficheros para una rejilla de 3 × 3 km.
      Falta determinar si cada uno es una fila, una capa o una clase de una
      retícula triangular (el código usa una selección por `x/255`, `y/255`).
- [ ] **Texturizado**: qué material/textura aplica el motor a esta malla.
- [ ] **Otras regiones**: si el motor regenera la rejilla al moverse o si el
      resto del mundo usa solo geometría B3D.
- [ ] **Triangulación**: cómo se relaciona la retícula de 768 × 768 con la
      triangulación voraz (`Greed`).

---

## 7. Herramientas

```bash
# Decodifica las alturas y compara con un volcado del juego
python3 tools/terrain_raw.py --raw iso_extracted/ENV --out preview --verify
```

Salida:

- `preview/terrain_heights.png` — sombreado de las tres capas.
- `preview/terrain_heights.json` — fórmula, constantes, región y estadísticas.
- `preview/terrain0.png` … `terrain2.png` — mapas de bits originales.

Los volcados de referencia están en `analysis/dumps/tile0.bin` …
`tile2.bin` (1.056.784 B cada uno).
