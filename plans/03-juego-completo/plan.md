# Plan 3 — Juego completo: SDTE, economía, UI y audio

## Objetivo

Convertir el sandbox del Plan 2 en un juego con **trabajos, carga, tiendas,
combustible, dinero, mapa, menús y guardado**, usando los datos originales
siempre que sea posible.

El punto crítico es decodificar el contenedor `SDTE` de los `.sch` y
`GAME.CNF`, donde vive la lógica del juego.

## Depende de

- Plan 1: mundo global y streaming.
- Plan 2: camión, física, tráfico y props.

## Alcance

Incluye:

- Decodificador `SDTE`.
- Lectura de `mod_*.sch`, `GAME.CNF` y tablas de economía.
- Lógica de trabajos, carga, precios, combustible y dinero.
- Menús, mapa, HUD completo y mensajes.
- Audio posicional, guardado y pulido.

No incluye:

- Multijugador (`net.c`, `WSOCK32`).
- Cinemáticas AVI/Indeo (se pueden transcodificar aparte).

## Pasos

### 1. Decodificador SDTE

- [ ] Localizar en `King.exe` las rutinas que leen `SDTE`
      (referencia en `0x4b5595`, fuentes `sch_stio.cpp` / `sch_strg.cpp`).
- [ ] Determinar si es compresión, cifrado o ambos.
- [ ] Descartar zlib estándar (ya probado sin éxito en cabecera).
- [ ] Implementar el decodificador en Python y en JS.
- [ ] Validar con `ENV/mod_dc.sch`, `MENV/GAME.CNF` y `evehicles.sch`.
- [ ] Documentar el formato en `README.md`.

**Hecho cuando:** se obtiene contenido legible/estructurado de los `.sch`.

### 2. Datos del juego

- [ ] `mod_*.sch`: colocación de módulos, tiendas, objetos y eventos.
- [ ] `ENV/GAME.CNF`: configuración global del mundo.
- [ ] `merchandise.sch`: mercancías y precios.
- [ ] `evehicles.sch`: vehículos y parámetros.
- [ ] `names.sch`, `vd.sch`, `Ms.sch`, `RESTABLE.SCH`: nombres, tablas y
      restricciones.
- [ ] `mess.txt`: textos de interfaz y mensajes.
- [ ] Exportar todo a JSON para el navegador.

**Hecho cuando:** el runtime dispone de mercancías, precios, tiendas y textos.

### 3. Lógica de juego

Elegir una de las dos rutas:

- [ ] **Ruta A — Port fiel:** implementar el intérprete del lenguaje `sch_*`
      (variables, macros, vectores, condiciones, eventos).
- [ ] **Ruta B — Remake:** reimplementar la economía y las misiones en JS.

Tareas comunes:

- [ ] Aceptar y completar trabajos.
- [ ] Cargar/descargar mercancía.
- [ ] Precios por ciudad y variación.
- [ ] Combustible, repostaje y averías básicas.
- [ ] Dinero, multas y progreso.
- [ ] Eventos aleatorios (accidentes, controles, obras).

**Hecho cuando:** se puede aceptar un trabajo, cargar, conducir y cobrar.

### 4. Interfaz

- [ ] Menú principal y pausa.
- [ ] HUD completo: velocidad, marcha, combustible, carga, destino.
- [ ] Mapa del mundo con el grafo WAY y la posición del jugador.
- [ ] Pantallas de tienda, taller y agencia de trabajos.
- [ ] Mensajes y notificaciones desde `mess.txt`.
- [ ] Estilo visual basado en las máscaras `.msk` y fuentes `.fon`.

**Hecho cuando:** todo el bucle de juego se puede hacer con ratón/teclado.

### 5. Audio

- [ ] Extraer los 151 WAV de `COMMON.RES`.
- [ ] Motor con pitch/volumen según RPM.
- [ ] Sonidos posicionales (tráfico, obras, claxon).
- [ ] Ambiente y música MP3.
- [ ] Mezcla y límites de volumen.

**Hecho cuando:** el juego tiene motor, ambiente y música sin cortes.

### 6. Guardado y opciones

- [ ] Guardado en `localStorage` o IndexedDB.
- [ ] Posición, camión, dinero, carga y trabajos.
- [ ] Opciones de gráficos, audio y controles.
- [ ] Reinicio seguro sin corromper datos.

### 7. Pulido y rendimiento

- [ ] Perfilado con las herramientas del navegador.
- [ ] Reducir draw calls y memoria de texturas.
- [ ] Carga inicial rápida y progreso visible.
- [ ] Pruebas en Chrome/Firefox y en equipos modestos.
- [ ] Empaquetado final de assets y documentación.

## Entregables

- Decodificador `SDTE` y datos exportados.
- Bucle de juego con trabajos y economía.
- UI completa, audio, guardado y opciones.
- Documentación actualizada.

## Criterios de aceptación

1. Se puede jugar una sesión completa: aceptar trabajo, cargar, conducir,
   entregar y cobrar.
2. El mapa y las tiendas usan datos reales del juego.
3. El guardado y la carga funcionan.
4. Audio y UI están integrados.
5. Rendimiento estable en el hardware objetivo.

## Riesgos y mitigación

| Riesgo | Mitigación |
|---|---|
| `SDTE` no se decodifica | Continuar con Ruta B (remake) y dejar el decoder como investigación |
| El lenguaje de script es complejo | Implementar solo los opcodes usados por los `.sch` reales |
| Datos incompletos | Fallback a tablas propias inspiradas en el juego |
| Cinemáticas Indeo | Transcodificar a WebM aparte, fuera del runtime |
| Alcance excesivo | Cerrar primero el bucle mínimo de trabajo → carga → entrega |

## Archivos previstos

- `tools/sdte.py` (nuevo)
- `tools/export_game_data.py` (nuevo)
- `web_viewer/sdte.js` (nuevo)
- `web_viewer/game.js` (nuevo)
- `web_viewer/ui.js` (nuevo)
- `web_viewer/audio.js` (nuevo)
- `README.md` (documentación)
