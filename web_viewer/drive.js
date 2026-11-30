import * as THREE from 'three';

/**
 * Modo conducción arcade sobre el mundo empaquetado.
 *
 * - El camión es un grupo LNKTRK de trucks.b3d exportado por
 *   tools/build_vehicle.py.
 * - La altura del suelo sale del heightfield por sector generado por
 *   tools/build_assets.py (Uint16, muestreo bilineal).
 * - Física sencilla: aceleración, freno, dirección tipo bicicleta, gravedad
 *   al suelo y pérdida de velocidad en pendientes fuertes.
 */
export class DriveMode {
  constructor({ scene, camera, controls, renderer, worldViewer, keys, hud }) {
    this.scene = scene;
    this.camera = camera;
    this.controls = controls;
    this.renderer = renderer;
    this.world = worldViewer;
    this.keys = keys;
    this.hud = hud;

    this.active = false;
    this.truck = null;
    this.model = null;
    this.wheels = [];
    this.vehicleName = null;
    this.speed = 0;
    this.heading = 0;
    this.steer = 0;
    this.sector = null;
    this.pos = new THREE.Vector3();
    this.wheelbase = 3.4;
    this.wheelRadius = 0.55;
    this.maxSpeed = 32;      // m/s (~115 km/h)
    this.accel = 7.5;
    this.brake = 16;
    this.reverse = 8;
    this._lastHud = 0;
    this._tilt = new THREE.Group();
  }

  async start(sectorName = 'cf') {
    if (this.active) this.stop();
    const loaded = await this.world.loadVehicle(this.vehicleName);
    this.vehicleName = loaded.name;
    this.model = loaded.group;
    this.modelMeta = loaded.meta;

    const b = loaded.meta.bounds;
    // El frontal del modelo mira a -Z; lo giramos para que mire a +Z.
    const cx = (b.min[0] + b.max[0]) / 2;
    const cz = (b.min[2] + b.max[2]) / 2;
    this.model.rotation.y = Math.PI;
    this.model.position.set(cx, 0.5 - b.min[1], cz);

    this.truck = new THREE.Group();
    this.truck.name = 'player_truck';
    this.truck.add(this.model);

    // chasis y ruedas procedurales (el pack LNKTRK es la cabina)
    const chassis = new THREE.Mesh(
      new THREE.BoxGeometry(2.2, 0.35, 4.9),
      new THREE.MeshLambertMaterial({ color: 0x2a2d31 })
    );
    chassis.position.y = 0.3;
    this.truck.add(chassis);

    const wheelGeom = new THREE.CylinderGeometry(this.wheelRadius, this.wheelRadius, 0.34, 18);
    const wheelMat = new THREE.MeshLambertMaterial({ color: 0x101214 });
    const rimMat = new THREE.MeshLambertMaterial({ color: 0x8a8f96 });
    this.wheels = [];
    for (const [x, z, front] of [
      [-1.45, 1.65, true], [1.45, 1.65, true],
      [-1.45, -1.65, false], [1.45, -1.65, false],
      [-1.45, -2.65, false], [1.45, -2.65, false],
    ]) {
      const wheel = new THREE.Mesh(wheelGeom, wheelMat);
      wheel.rotation.z = Math.PI / 2;
      wheel.position.set(x, this.wheelRadius, z);
      const rim = new THREE.Mesh(
        new THREE.CylinderGeometry(this.wheelRadius * 0.55, this.wheelRadius * 0.55, 0.36, 12),
        rimMat
      );
      rim.rotation.z = Math.PI / 2;
      wheel.add(rim);
      wheel.userData.front = front;
      this.wheels.push(wheel);
      this.truck.add(wheel);
    }

    this._tilt.rotation.set(0, 0, 0);
    this._tilt.add(this.truck);
    this.scene.add(this._tilt);
    this.controls.enabled = false;
    this.active = true;
    this.spawn(sectorName);
    this.updateCamera(1);
    this.updateHud(true);
  }

  spawn(sectorName) {
    const sectors = this.world.sectors;
    const s = sectors.get(sectorName) || sectors.get('cf') || sectors.values().next().value;
    if (!s) throw new Error('no hay sectores cargados');
    this.sector = s.meta.name;
    const b = s.meta.streamBounds || s.meta.bounds;
    const cx = (b.min[0] + b.max[0]) / 2;
    const cz = (b.min[2] + b.max[2]) / 2;

    // Busca un vértice de carretera cerca del centro y deduce la dirección.
    const mainPoints = [];
    const fallbackPoints = [];
    s.group.traverse(obj => {
      if (!obj.isMesh || !obj.userData.road) return;
      const mat = (obj.userData.materialName || '').toLowerCase();
      const isMain = /asf|asphalt|road/.test(mat) && !/side|bor|krai|grn|plitka|trotuar/.test(mat);
      const attr = obj.geometry.attributes.position;
      const index = obj.geometry.index;
      if (!attr || !attr.count || !index) return;
      const step = Math.max(3, Math.floor(index.count / 120) * 3);
      for (let k = 0; k + 2 < index.count; k += step) {
        const a = index.getX(k);
        const b = index.getX(k + 1);
        const c = index.getX(k + 2);
        const p = [
          (attr.getX(a) + attr.getX(b) + attr.getX(c)) / 3,
          (attr.getZ(a) + attr.getZ(b) + attr.getZ(c)) / 3,
        ];
        (isMain ? mainPoints : fallbackPoints).push(p);
      }
    });
    const points = mainPoints.length >= 4 ? mainPoints : (fallbackPoints.length ? fallbackPoints : [[cx, cz]]);
    let best = null;
    let bestD = Infinity;
    for (const p of points) {
      const d = (p[0] - cx) ** 2 + (p[1] - cz) ** 2;
      if (d < bestD) {
        bestD = d;
        best = p;
      }
    }
    if (!best) best = [cx, cz];
    this.heading = 0;
    // Centro y dirección local de la carretera: media y PCA de los centros
    // de triángulo cercanos (así el camión no nace en el arcén).
    const near = points.filter(p => Math.hypot(p[0] - best[0], p[1] - best[1]) < 45);
    let x = best[0];
    let z = best[1];
    if (near.length >= 4) {
      const mx = near.reduce((s, p) => s + p[0], 0) / near.length;
      const mz = near.reduce((s, p) => s + p[1], 0) / near.length;
      let sxx = 0, szz = 0, sxz = 0;
      for (const p of near) {
        const dx = p[0] - mx;
        const dz = p[1] - mz;
        sxx += dx * dx;
        szz += dz * dz;
        sxz += dx * dz;
      }
      // Ángulo del eje principal respecto a X -> rumbo respecto a +Z.
      this.heading = Math.PI / 2 - 0.5 * Math.atan2(2 * sxz, sxx - szz);
      x = mx;
      z = mz;
    }
    const ground = this.world.sampleHeight(x, z).height;
    this.pos.set(x, ground + 0.1, z);
    this.speed = 0;
    this.steer = 0;
    this.applyTransform();
  }

  /** Coloca el camión en unas coordenadas concretas (depuración). */
  spawnAt(x, z, heading = null, y = null) {
    const ground = this.world.sampleHeight(x, z);
    this.sector = ground.sector || this.sector;
    if (heading !== null) this.heading = heading;
    this.pos.set(x, (y === null ? ground.height : y) + 0.1, z);
    this.speed = 0;
    this.steer = 0;
    this.applyTransform();
  }

  applyTransform() {
    if (!this.truck) return;
    this._tilt.position.copy(this.pos);
    this.truck.rotation.y = this.heading;
  }

  update(dt) {
    if (!this.active) return;
    dt = Math.min(0.05, Math.max(0.001, dt));
    const keys = this.keys;
    const throttle = (keys['KeyW'] || keys['ArrowUp']) ? 1 : 0;
    const brake = (keys['KeyS'] || keys['ArrowDown']) ? 1 : 0;
    const handbrake = keys['Space'] ? 1 : 0;
    if (keys['KeyR']) {
      keys['KeyR'] = false;
      this.spawn(this.sector);
      return;
    }
    const steerInput = ((keys['KeyA'] || keys['ArrowLeft']) ? 1 : 0) -
                       ((keys['KeyD'] || keys['ArrowRight']) ? 1 : 0);

    const maxSteer = 0.55;
    const targetSteer = steerInput * maxSteer;
    this.steer += (targetSteer - this.steer) * Math.min(1, dt * 7);

    if (throttle) this.speed += this.accel * dt;
    if (brake) this.speed -= this.brake * dt;
    if (handbrake) this.speed *= Math.max(0, 1 - dt * 5);
    // rozamiento
    this.speed *= Math.max(0, 1 - dt * 0.35);
    this.speed = Math.max(-this.reverse, Math.min(this.maxSpeed, this.speed));
    if (Math.abs(this.speed) < 0.02) this.speed = 0;

    const yawRate = (this.speed / this.wheelbase) * Math.tan(this.steer);
    this.heading += yawRate * dt;

    const fx = Math.sin(this.heading);
    const fz = Math.cos(this.heading);
    const nx = this.pos.x + fx * this.speed * dt;
    const nz = this.pos.z + fz * this.speed * dt;

    const ground = this.world.sampleHeight(nx, nz);
    const ahead = this.world.sampleHeight(nx + fx * 2, nz + fz * 2).height;
    const behind = this.world.sampleHeight(nx - fx * 2, nz - fz * 2).height;
    const slope = Math.abs(ahead - behind) / 4;

    // Si la pendiente es muy fuerte, frena.
    if (slope > 0.35) this.speed *= Math.max(0, 1 - dt * (slope - 0.35) * 8);

    this.pos.x = nx;
    this.pos.z = nz;
    const targetY = ground.height + 0.1;
    this.pos.y += (targetY - this.pos.y) * Math.min(1, dt * 12);
    this.sector = ground.sector || this.sector;

    // Inclinación visual suave.
    const pitch = Math.atan2(ahead - behind, 4);
    this._tilt.rotation.x += (pitch - this._tilt.rotation.x) * Math.min(1, dt * 4);

    // Ruedas: giro y balanceo.
    for (const wheel of this.wheels) {
      wheel.rotation.x += (this.speed * dt) / this.wheelRadius;
      if (wheel.userData.front) {
        wheel.rotation.y = this.steer;
      }
    }

    this.applyTransform();
    this.updateCamera(dt);
    this.updateHud();
  }

  updateCamera(dt) {
    if (!this.truck) return;
    const fx = Math.sin(this.heading);
    const fz = Math.cos(this.heading);
    const back = 10.5;
    const height = 4.6;
    const target = new THREE.Vector3(
      this.pos.x - fx * back,
      this.pos.y + height,
      this.pos.z - fz * back
    );
    const camGround = this.world.sampleHeight(target.x, target.z).height;
    target.y = Math.max(target.y, camGround + 2.5);
    if (dt >= 1) this.camera.position.copy(target);
    else this.camera.position.lerp(target, Math.min(1, dt * 4));
    this.camera.lookAt(this.pos.x + fx * 3, this.pos.y + 1.9, this.pos.z + fz * 3);
    this.camera.near = 0.2;
    this.camera.far = 120000;
    this.camera.updateProjectionMatrix();
  }

  updateHud(force = false) {
    if (!this.hud) return;
    const now = performance.now();
    if (!force && now - this._lastHud < 120) return;
    this._lastHud = now;
    const kmh = Math.abs(this.speed) * 3.6;
    const gear = this.speed < -0.1 ? 'R' : (Math.abs(this.speed) < 0.1 ? 'N' : 'D');
    const hdg = ((this.heading * 180 / Math.PI) % 360 + 360) % 360;
    this.hud.textContent =
      `CAMION: ${this.vehicleName || '—'}  (${this.modelMeta ? this.modelMeta.triangles : 0} tris)\n` +
      `Velocidad: ${kmh.toFixed(0)} km/h   Marcha: ${gear}\n` +
      `Sector: ${this.sector || '—'}\n` +
      `Posición: ${this.pos.x.toFixed(1)}, ${this.pos.y.toFixed(1)}, ${this.pos.z.toFixed(1)}\n` +
      `Rumbo: ${hdg.toFixed(0)}°\n` +
      `W/S acelerar/frenar · A/D girar · Espacio freno · R reiniciar`;
  }

  stop() {
    if (this._tilt.parent) this._tilt.parent.remove(this._tilt);
    this.active = false;
    this.truck = null;
    this.model = null;
    this.wheels = [];
    this.controls.enabled = true;
    if (this.hud) this.hud.style.display = 'none';
  }
}
