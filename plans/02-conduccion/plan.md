# Plan 2 — Sandbox de conducción y mundo vivo

## Estado de ejecución (primer corte)

Completado:

- [x] `tools/build_vehicle.py`: exporta `LNKTRK207_0` (Freightliner) con texturas.
- [x] Heightfields por sector (`assets/heights/*.bin`, Uint16) con prioridad de
      carretera sobre terreno.
- [x] Física arcade: aceleración, freno, marcha atrás, dirección, pendientes.
- [x] Cámara persecución con corrección de terreno.
- [x] HUD de velocidad, marcha, sector, posición y rumbo.
- [x] Modo `?mode=drive&sector=cf` y arranque automático de prueba (`auto=1`).
- [x] Terreno de cobertura a partir de heightfields (rellena huecos cercanos).
- [x] 4.371 árboles `t40` como billboards instanciados.

Pendiente:

- [ ] Colisiones con edificios, vallas y tráfico.
- [ ] Props `t33/t20/t23/t18` y LOD `t10` (`t40` ya implementado).
- [ ] Tráfico AI sobre WAY.
- [ ] Día/noche y audio.
- [ ] Ajuste fino con `.tch`.

## Objetivo

Poder **conducir un camión** por el mundo global del Plan 1, con colisiones,
cámara, HUD, árboles, farolas, vallas, tráfico AI y ciclo día/noche.

Es el primer hito en el que el proyecto se siente como un juego en el navegador.

## Depende de

- Plan 1 terminado: mundo global colocado, streaming y packs de assets.

## Alcance

Incluye:

- Selección y montaje de un camión.
- Física arcade y colisiones.
- Cámara, input y HUD.
- Render de props que hoy faltan (`t40`, `t33`, `t20`, `t23`, `t18`, `t10`).
- Tráfico AI sobre el grafo WAY.
- Día/noche, niebla y sonido básico.

No incluye:

- Economía, misiones, tiendas ni carga (Plan 3).
- Daños complejos, remolques articulados ni multijugador.

## Pasos

### 1. Vehículo

- [ ] Elegir un camión de `COMMON/trucks.b3d` (2.135 piezas modulares).
- [ ] Definir el conjunto mínimo: chasis, cabina, ruedas, faros.
- [ ] Corregir el parser de `cabines.b3d` (falla en un `t35` sin vértices
      previos).
- [ ] Rotar ruedas y dirección por código.
- [ ] Cargar texturas del camión desde `trucks*.res` / `cabines*.res`.

**Hecho cuando:** se ve un camión completo y las ruedas giran al avanzar.

### 2. Física y colisiones

- [ ] Implementar vehículo por raycast (4 ruedas, suspensión, motor, frenos).
- [ ] Colisiones de mundo con Rapier o equivalente.
- [ ] Generar colisión desde `t23`, `t20` y terreno.
- [ ] Ajustar masa, potencia, agarre y frenada.
- [ ] Importar parámetros de `vehicle.tech` / `*.tch` cuando estén parseados.
- [ ] Evitar caídas a través del terreno en pendientes.

**Hecho cuando:** el camión acelera, frena, gira y choca de forma estable a
60 fps.

### 3. Cámara, input y HUD

- [ ] Cámara persecución con suavizado y colisión.
- [ ] Teclado y gamepad (reutilizar mapeos de `kmjin.ini`).
- [ ] HUD: velocidad, marcha, brújula, sector actual.
- [ ] Reset del vehículo si vuelca o cae del mapa.

**Hecho cuando:** se puede conducir sin tocar la consola y el HUD responde.

### 4. Props que faltan

- [ ] `t40`: árboles/billboards con `InstancedMesh` y alpha test.
- [ ] `t33`: cadenas de instancias (farolas, postes).
- [ ] `t20/t23`: barandillas, vallas y geometría de colisión.
- [ ] `t8/t9/t18`: objetos y animaciones simples (puertas, banderas, grúas).
- [ ] `t10`: selección de LOD por distancia.
- [ ] Verificar que no se duplican ni desaparecen props al cambiar de sector.

**Hecho cuando:** un sector con bosque se ve poblado y estable al recorrerlo.

### 5. Tráfico AI

- [ ] Rutas sobre el grafo WAY (carriles y sentido).
- [ ] Coches y camiones simples con movimiento por spline.
- [ ] Cruces: ceder, girar y evitar solapamientos.
- [ ] Aparcados y vehículos estáticos.
- [ ] Colisión jugador ↔ tráfico.

**Hecho cuando:** hay tráfico circulando de forma creíble en varias zonas.

### 6. Ambiente

- [ ] Cielo, sol y niebla según `weather.ini`.
- [ ] Ciclo día/noche.
- [ ] Iluminación coherente con los materiales del B3D.
- [ ] Sonido de motor, viento y ambiente desde `COMMON.RES`.
- [ ] Música desde `MUSIC/*.mp3`.

**Hecho cuando:** el mundo cambia de aspecto entre día y noche sin errores.

## Entregables

- Modo `?mode=drive`.
- Camión jugable con física y colisiones.
- Props y tráfico visibles.
- HUD y audio básico.

## Criterios de aceptación

1. Se puede cruzar de un sector a otro conduciendo.
2. 60 fps con varios sectores y tráfico visible.
3. El camión no atraviesa edificios, vallas ni terreno.
4. Árboles, farolas y vallas aparecen en su sitio.
5. Día/noche y audio funcionan.

## Riesgos y mitigación

| Riesgo | Mitigación |
|---|---|
| Física poco creíble | Empezar arcade, ajustar con `.tch` después |
| Colisiones caras | Colisión simplificada (cajas/trimesh reducida) |
| `cabines.b3d` roto | Aislar el bloque problemático y permitir saltarlo |
| Demasiadas draw calls | Instancing, fusión y LOD |
| Props duplicados entre sectores | Deduplicar por posición/nombre al cargar vecinos |

## Archivos previstos

- `web_viewer/index.html` (modo conducción)
- `web_viewer/drive.js` (implementado)
- `web_viewer/traffic.js` (pendiente)
- `web_viewer/props.js` (pendiente)
- `tools/build_vehicle.py` (implementado)
- `tools/build_assets.py` (heightfields implementados; props pendientes)
