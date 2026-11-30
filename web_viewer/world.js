import * as THREE from 'three';

/**
 * Visor del mundo global empaquetado desde ENV/.
 *
 * Los sectores B3D ya vienen colocados en un marco global (comparten vértices
 * exactos en las fronteras), así que aquí no hay transforms por sector: se
 * cargan, se descargan y se dibujan tal cual.
 *
 * Formato de cada sector (generado por tools/build_assets.py):
 *   - JSON con materiales y rangos de índices.
 *   - BIN con vertexCount * 32 B (pos, normal, uv) + indexCount * 4 B.
 */
export class WorldViewer {
  constructor({ scene, camera, controls, renderer, container, out }) {
    this.scene = scene;
    this.camera = camera;
    this.controls = controls;
    this.renderer = renderer;
    this.container = container;
    this.out = out;

    this.group = new THREE.Group();
    this.group.name = 'world-global';
    this.group.visible = false;
    scene.add(this.group);

    this.labelsGroup = new THREE.Group();
    this.labelsGroup.visible = false;
    this.group.add(this.labelsGroup);

    this.wayGroup = new THREE.Group();
    this.wayGroup.visible = false;
    this.group.add(this.wayGroup);

    this.sectors = new Map(); // name -> { meta, group, state, lastUse }
    this.textures = {};
    this.textureCache = new Map();
    this.loadRadius = 2600;
    this.unloadRadius = 4200;
    this.maxLoadsPerTick = 3;
    this.loaded = false;
    this.active = false;
    this.terrainEnabled = true;
    this.treesEnabled = true;
    this.sectorTerrainEnabled = false;
    this._globalTerrain = null;
    this._combinatMeta = null;
    this._combinatHeights = null;
    this._combinatTerrain = null;
    this._combinatMode = 'tile';
    this.stats = { loaded: 0, meshes: 0, triangles: 0, textures: 0, draws: 0 };
    this._lastStream = 0;
    this._lastMap = 0;
    this._wayGraph = null;
    this._world = null;
    this._vehiclesManifest = null;
  }

  get base() {
    return new URL('./assets/', import.meta.url);
  }

  async init() {
    if (this.loaded) return;
    const params = new URLSearchParams(location.search);
    this.terrainEnabled = params.get('terrain') !== '0';
    this.treesEnabled = params.get('trees') !== '0';
    this._combinatMode = params.get('combinat') || 'tile';
    const [world, textures] = await Promise.all([
      fetch(new URL('world.json', this.base)).then(r => {
        if (!r.ok) throw new Error(`world.json: HTTP ${r.status}`);
        return r.json();
      }),
      fetch(new URL('textures.json', this.base))
        .then(r => (r.ok ? r.json() : { textures: {} }))
        .catch(() => ({ textures: {} })),
    ]);
    this._world = world;
    this.textures = textures.textures || {};
    if (world.minimap && world.minimap.file) {
      this._minimapImage = new Image();
      this._minimapImage.src = new URL(world.minimap.file, this.base).href;
    }
    for (const [name, meta] of Object.entries(world.sectors)) {
      meta.name = name;
      const group = new THREE.Group();
      group.name = `sector_${name}`;
      group.visible = false;
      this.group.add(group);
      this.sectors.set(name, { meta, group, state: 'unloaded', lastUse: 0 });
    }
    this.loaded = true;

    try {
      this._wayGraph = await fetch(new URL('way_graph.json', this.base)).then(r => (r.ok ? r.json() : null));
    } catch {
      this._wayGraph = null;
    }
    this.buildWayGroup();
    this.buildLabels();
    await this.addCombinatTerrain(this._combinatMode);
  }

  setActive(active) {
    this.active = active;
    this.group.visible = active;
    if (active) this.stream(true);
  }

  setRadius(radius) {
    this.loadRadius = radius;
    this.unloadRadius = Math.max(radius * 1.6, radius + 800);
    this.stream(true);
  }

  setLabels(visible) {
    this.labelsGroup.visible = visible;
  }

  setWay(visible) {
    this.wayGroup.visible = visible;
  }

  counts() {
    return this._world ? this._world.counts : null;
  }

  // ------------------------------------------------------------- streaming --
  distanceToSector(name) {
    const s = this.sectors.get(name);
    const b = s.meta.streamBounds || s.meta.bounds;
    const p = this.camera.position;
    const dx = Math.max(b.min[0] - p.x, 0, p.x - b.max[0]);
    const dz = Math.max(b.min[2] - p.z, 0, p.z - b.max[2]);
    return Math.hypot(dx, dz);
  }

  stream(force = false) {
    if (!this.active || !this.loaded) return;
    const now = performance.now();
    if (!force && now - this._lastStream < 350) return;
    this._lastStream = now;

    let queue = [];
    for (const [name, s] of this.sectors) {
      const d = this.distanceToSector(name);
      s.distance = d;
      if (d <= this.loadRadius && s.state === 'unloaded') {
        queue.push({ name, d });
      } else if (d > this.unloadRadius && s.state === 'loaded') {
        this.unloadSector(name);
      }
    }
    queue.sort((a, b) => a.d - b.d);
    for (const item of queue.slice(0, this.maxLoadsPerTick)) {
      this.loadSector(item.name).catch(err => {
        const s = this.sectors.get(item.name);
        if (s) s.state = 'unloaded';
        console.warn('sector', item.name, err);
      });
    }
    this.updateStats();
  }

  async loadSector(name) {
    const s = this.sectors.get(name);
    if (!s || s.state !== 'unloaded') return;
    s.state = 'loading';
    s.lastUse = performance.now();

    const meta = await fetch(new URL(s.meta.json, this.base)).then(r => {
      if (!r.ok) throw new Error(`${s.meta.json}: HTTP ${r.status}`);
      return r.json();
    });
    const [buffer, heightBuffer, coverageBuffer] = await Promise.all([
      fetch(new URL(meta.bin, this.base)).then(r => {
        if (!r.ok) throw new Error(`${meta.bin}: HTTP ${r.status}`);
        return r.arrayBuffer();
      }),
      meta.heightField
        ? fetch(new URL(meta.heightField.file, this.base)).then(r => (r.ok ? r.arrayBuffer() : null))
        : Promise.resolve(null),
      meta.heightField && meta.heightField.coverageFile
        ? fetch(new URL(meta.heightField.coverageFile, this.base)).then(r => (r.ok ? r.arrayBuffer() : null))
        : Promise.resolve(null),
    ]);
    if (heightBuffer) {
      s.height = { data: new Uint16Array(heightBuffer), meta: meta.heightField };
    } else if (meta.heightField) {
      console.warn('heightField no cargado', name);
    }
    if (coverageBuffer) {
      s.coverage = new Uint8Array(coverageBuffer);
    }

    const count = meta.vertexCount;
    const stride = meta.vertexStride / 4; // floats
    const interleaved = new THREE.InterleavedBuffer(new Float32Array(buffer, 0, count * stride), stride);
    const position = new THREE.InterleavedBufferAttribute(interleaved, 3, 0);
    const normal = new THREE.InterleavedBufferAttribute(interleaved, 3, 3);
    const uv = new THREE.InterleavedBufferAttribute(interleaved, 2, 6);
    const allIndices = new Uint32Array(buffer, count * meta.vertexStride, meta.indexCount);

    const sphere = this.sectorSphere(meta.bounds);
    const textures = new Map();
    await Promise.all(meta.materials.map(async m => {
      if (m.texture && !textures.has(m.texture)) {
        textures.set(m.texture, await this.getTexture(m.texture).catch(() => null));
      }
    }));

    const group = s.group;
    group.clear();
    group.visible = true;
    for (const m of meta.materials) {
      if (!m.indexCount) continue;
      const geom = new THREE.BufferGeometry();
      geom.setAttribute('position', position);
      geom.setAttribute('normal', normal);
      geom.setAttribute('uv', uv);
      const idx = allIndices.subarray(m.firstIndex, m.firstIndex + m.indexCount);
      geom.setIndex(new THREE.BufferAttribute(idx, 1));
      geom.boundingSphere = sphere.clone();
      geom.boundingBox = new THREE.Box3(
        new THREE.Vector3(...meta.bounds.min),
        new THREE.Vector3(...meta.bounds.max)
      );

      const mat = new THREE.MeshLambertMaterial({
        color: new THREE.Color(m.color || '#9aa0a6'),
        map: m.texture ? textures.get(m.texture) || null : null,
        side: THREE.DoubleSide,
        alphaTest: m.alpha ? 0.4 : 0,
        transparent: false,
        polygonOffset: !!m.road,
        polygonOffsetFactor: m.road ? -2 : 0,
        polygonOffsetUnits: m.road ? -2 : 0,
      });
      if (mat.map) mat.color.set(0xffffff);
      mat.name = m.name;
      const mesh = new THREE.Mesh(geom, mat);
      mesh.name = `${name}_${m.name}`;
      mesh.userData.materialName = m.name;
      mesh.userData.road = !!m.road;
      if (m.road) mesh.renderOrder = 2;
      group.add(mesh);
    }
    if (s.height && this.sectorTerrainEnabled) await this.addTerrain(s);
    if (this.treesEnabled) await this.addTrees(s, meta);
    s.state = 'loaded';
    s.meta.parsed = meta;
    this.updateStats();
  }

  async loadTerrainTexture() {
    if (this._terrainTexture !== undefined) return this._terrainTexture;
    this._terrainTexture = null;
    for (const key of ['grass', 'ter000', 'forest1']) {
      if (!this.textures[key]) continue;
      try {
        this._terrainTexture = await this.getTexture(key);
        if (this._terrainTexture) break;
      } catch {
        // siguiente
      }
    }
    return this._terrainTexture;
  }

  async addTerrain(s) {
    const hf = s.height.meta;
    const data = s.height.data;
    if (!(hf.maxY > hf.minY || hf.minY !== 0)) return;
    await this.loadTerrainTexture();
    const step = Math.max(1, Math.ceil(Math.max(hf.width, hf.height) / 64));
    const nx = Math.floor((hf.width - 1) / step) + 1;
    const nz = Math.floor((hf.height - 1) / step) + 1;
    if (nx < 2 || nz < 2) return;
    const positions = new Float32Array(nx * nz * 3);
    const uvs = new Float32Array(nx * nz * 2);
    const indices = [];
    const range = hf.maxY - hf.minY;
    let k = 0, u = 0;
    for (let j = 0; j < nz; j++) {
      for (let i = 0; i < nx; i++) {
        const gx = Math.min(hf.width - 1, i * step);
        const gz = Math.min(hf.height - 1, j * step);
        const q = data[gz * hf.width + gx];
        const h = hf.minY + (range ? q / 65535 * range : 0);
        const x = hf.minX + gx * hf.cell;
        const z = hf.minZ + gz * hf.cell;
        positions[k++] = x;
        positions[k++] = h - 0.3;
        positions[k++] = z;
        uvs[u++] = x / 18;
        uvs[u++] = z / 18;
      }
    }
    for (let j = 0; j < nz - 1; j++) {
      for (let i = 0; i < nx - 1; i++) {
        const a = j * nx + i;
        const b = a + 1;
        const c = a + nx;
        const d = c + 1;
        indices.push(a, c, b, b, c, d);
      }
    }
    const geom = new THREE.BufferGeometry();
    geom.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    geom.setAttribute('uv', new THREE.BufferAttribute(uvs, 2));
    geom.setIndex(indices);
    geom.computeVertexNormals();
    geom.computeBoundingSphere();
    const mat = new THREE.MeshLambertMaterial({
      color: 0x9aa17a,
      map: this._terrainTexture || null,
      side: THREE.DoubleSide,
      polygonOffset: true,
      polygonOffsetFactor: 1,
      polygonOffsetUnits: 1,
    });
    if (mat.map) mat.color.set(0xffffff);
    const mesh = new THREE.Mesh(geom, mat);
    mesh.name = `terrain_${s.meta.name}`;
    mesh.renderOrder = -1;
    mesh.userData.terrain = true;
    s.group.add(mesh);
  }

  async buildGlobalTerrain() {
    if (!this.terrainEnabled || this._globalTerrain) return;
    await this.loadTerrainTexture();
    const positions = [];
    const uvs = [];
    const indices = [];
    let vbase = 0;
    for (const [, s] of this.sectors) {
      if (!s.height || !s.coverage) continue;
      const hf = s.height.meta;
      const data = s.height.data;
      const cov = s.coverage;
      const w = hf.width, h = hf.height;
      const range = hf.maxY - hf.minY;
      const step = Math.max(1, Math.ceil(3 / hf.cell));
      const covered = (i, j) => {
        for (let dz = -4; dz <= 4; dz++) {
          const jj = j + dz;
          if (jj < 0 || jj >= h) continue;
          for (let dx = -4; dx <= 4; dx++) {
            const ii = i + dx;
            if (ii < 0 || ii >= w) continue;
            if (cov[jj * w + ii]) return true;
          }
        }
        return false;
      };
      const heightAt = (x, z) => {
        const gx = (x - hf.minX) / hf.cell - 0.5;
        const gz = (z - hf.minZ) / hf.cell - 0.5;
        const x0 = Math.max(0, Math.min(w - 1, Math.floor(gx)));
        const z0 = Math.max(0, Math.min(h - 1, Math.floor(gz)));
        const x1 = Math.max(0, Math.min(w - 1, x0 + 1));
        const z1 = Math.max(0, Math.min(h - 1, z0 + 1));
        const tx = Math.max(0, Math.min(1, gx - x0));
        const tz = Math.max(0, Math.min(1, gz - z0));
        const q = (i, j) => data[j * w + i] / 65535 * range;
        const h00 = q(x0, z0), h10 = q(x1, z0);
        const h01 = q(x0, z1), h11 = q(x1, z1);
        return hf.minY + (h00 * (1 - tx) + h10 * tx) * (1 - tz) +
               (h01 * (1 - tx) + h11 * tx) * tz - 1.0;
      };
      for (let j = 0; j + step < h; j += step) {
        for (let i = 0; i + step < w; i += step) {
          if (!covered(i, j) && !covered(i + step, j) &&
              !covered(i, j + step) && !covered(i + step, j + step)) continue;
          const x0 = hf.minX + i * hf.cell;
          const x1 = hf.minX + (i + step) * hf.cell;
          const z0 = hf.minZ + j * hf.cell;
          const z1 = hf.minZ + (j + step) * hf.cell;
          const y00 = heightAt(x0, z0);
          const y10 = heightAt(x1, z0);
          const y01 = heightAt(x0, z1);
          const y11 = heightAt(x1, z1);
          positions.push(
            x0, y00, z0, x1, y10, z0, x0, y01, z1, x1, y11, z1
          );
          uvs.push(
            x0 / 18, z0 / 18, x1 / 18, z0 / 18,
            x0 / 18, z1 / 18, x1 / 18, z1 / 18
          );
          indices.push(vbase, vbase + 2, vbase + 1, vbase + 1, vbase + 2, vbase + 3);
          vbase += 4;
        }
      }
    }
    if (!positions.length) return;
    const geom = new THREE.BufferGeometry();
    geom.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    geom.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
    geom.setIndex(indices);
    geom.computeVertexNormals();
    geom.computeBoundingSphere();
    const mat = new THREE.MeshLambertMaterial({
      color: 0x9aa17a,
      map: this._terrainTexture || null,
      side: THREE.DoubleSide,
      polygonOffset: true,
      polygonOffsetFactor: 1,
      polygonOffsetUnits: 1,
    });
    if (mat.map) mat.color.set(0xffffff);
    const mesh = new THREE.Mesh(geom, mat);
    mesh.name = 'global_terrain';
    mesh.renderOrder = -1;
    mesh.userData.terrain = true;
    this._globalTerrain = mesh;
    this.group.add(mesh);
  }


  /**
   * Terreno generado por el motor para la meseta del combinat.
   *
   * Región: X 2050..5050, Z 3000..6000 (3 x 3 km).  Altura:
   *   h = (v / 255 - 0.5) * 100 + 474.9
   * La tesela base es `terrain2.raw`; ver docs/terrain-engine.md.
   */
  async addCombinatTerrain(mode = 'tile') {
    if (!this.terrainEnabled) return;
    if (this._combinatTerrain && this._combinatMode === mode) return;
    if (this._combinatTerrain) {
      this.group.remove(this._combinatTerrain);
      this._combinatTerrain.geometry.dispose();
      this._combinatTerrain.material.dispose();
      this._combinatTerrain = null;
    }
    this._combinatMeta = null;
    this._combinatHeights = null;
    this._combinatMode = mode;
    const metaFile = mode === 'tile' ? 'terrain/combinat.json' : `terrain/combinat_${mode}.json`;
    try {
      const res = await fetch(new URL(metaFile, this.base));
      if (!res.ok) return;
      this._combinatMeta = await res.json();
      const buf = await fetch(new URL(this._combinatMeta.file, this.base)).then(r => r.arrayBuffer());
      this._combinatHeights = new Float32Array(buf);
    } catch {
      this._combinatMeta = null;
      return;
    }
    const meta = this._combinatMeta;
    const data = this._combinatHeights;
    if (!meta || !data) return;
    await this.loadTerrainTexture();

    const w = meta.width;
    const h = meta.height;
    const positions = new Float32Array(w * h * 3);
    const uvs = new Float32Array(w * h * 2);
    let k = 0;
    let u = 0;
    for (let j = 0; j < h; j++) {
      const z = meta.minZ + j * meta.cell;
      for (let i = 0; i < w; i++) {
        const x = meta.minX + i * meta.cell;
        positions[k++] = x;
        positions[k++] = data[j * w + i] - 0.35;
        positions[k++] = z;
        uvs[u++] = x / 18;
        uvs[u++] = z / 18;
      }
    }
    const indices = [];
    for (let j = 0; j < h - 1; j++) {
      for (let i = 0; i < w - 1; i++) {
        const a = j * w + i;
        indices.push(a, a + w, a + 1, a + 1, a + w, a + w + 1);
      }
    }
    const geom = new THREE.BufferGeometry();
    geom.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    geom.setAttribute('uv', new THREE.BufferAttribute(uvs, 2));
    geom.setIndex(indices);
    geom.computeVertexNormals();
    geom.computeBoundingSphere();

    const mat = new THREE.MeshLambertMaterial({
      color: this._terrainTexture ? 0xffffff : 0x8f9a72,
      map: this._terrainTexture || null,
      side: THREE.DoubleSide,
      polygonOffset: true,
      polygonOffsetFactor: 1,
      polygonOffsetUnits: 1,
    });
    const mesh = new THREE.Mesh(geom, mat);
    mesh.name = 'combinat_terrain';
    mesh.renderOrder = -2;
    mesh.userData.terrain = true;
    this._combinatTerrain = mesh;
    this.group.add(mesh);
  }

  /** Cambia entre las variantes tile / mapped / stretch. */
  async setCombinatMode(mode) {
    await this.addCombinatTerrain(mode || 'tile');
  }

  /** Altura del terreno del combinat, o null si (x, z) está fuera. */
  _combinatHeight(x, z) {
    const m = this._combinatMeta;
    const d = this._combinatHeights;
    if (!m || !d) return null;
    if (x < m.minX || x > m.maxX || z < m.minZ || z > m.maxZ) return null;
    const gx = (x - m.minX) / m.cell;
    const gz = (z - m.minZ) / m.cell;
    const x0 = Math.max(0, Math.min(m.width - 1, Math.floor(gx)));
    const z0 = Math.max(0, Math.min(m.height - 1, Math.floor(gz)));
    const x1 = Math.max(0, Math.min(m.width - 1, x0 + 1));
    const z1 = Math.max(0, Math.min(m.height - 1, z0 + 1));
    const tx = Math.max(0, Math.min(1, gx - x0));
    const tz = Math.max(0, Math.min(1, gz - z0));
    const h00 = d[z0 * m.width + x0];
    const h10 = d[z0 * m.width + x1];
    const h01 = d[z1 * m.width + x0];
    const h11 = d[z1 * m.width + x1];
    return (h00 * (1 - tx) + h10 * tx) * (1 - tz) +
           (h01 * (1 - tx) + h11 * tx) * tz;
  }

  async addTrees(s, meta) {
    const trees = meta.trees;
    if (!trees || !trees.length) return;
    if (this._treeTexture === undefined) {
      this._treeTexture = null;
      for (const key of ['tree23', 'tree67', 'forest0p', 'forest0', 'tree01', 'grass']) {
        if (!this.textures[key]) continue;
        try {
          this._treeTexture = await this.getTexture(key);
          if (this._treeTexture) break;
        } catch {
          // siguiente textura
        }
      }
    }
    const geom = new THREE.BufferGeometry();
    geom.setAttribute('position', new THREE.Float32BufferAttribute([
      -0.5, 0, 0, 0.5, 0, 0, 0.5, 1, 0, -0.5, 1, 0,
      0, 0, -0.5, 0, 0, 0.5, 0, 1, 0.5, 0, 1, -0.5,
    ], 3));
    geom.setAttribute('uv', new THREE.Float32BufferAttribute([
      0, 0, 1, 0, 1, 1, 0, 1,
      0, 0, 1, 0, 1, 1, 0, 1,
    ], 2));
    geom.setIndex([0, 1, 2, 0, 2, 3, 4, 5, 6, 4, 6, 7]);
    geom.computeVertexNormals();

    const mat = new THREE.MeshLambertMaterial({
      color: 0xffffff,
      map: this._treeTexture,
      side: THREE.DoubleSide,
      alphaTest: this._treeTexture ? 0.42 : 0,
    });
    if (!this._treeTexture) mat.color.set(0x2f5d3a);
    const mesh = new THREE.InstancedMesh(geom, mat, trees.length);
    mesh.name = `trees_${s.meta.name}`;
    mesh.frustumCulled = false;
    mesh.userData.trees = true;
    const m = new THREE.Matrix4();
    const q = new THREE.Quaternion();
    const scale = new THREE.Vector3();
    const pos = new THREE.Vector3();
    const up = new THREE.Vector3(0, 1, 0);
    for (let i = 0; i < trees.length; i++) {
      const t = trees[i];
      let h = 0;
      for (let c = 0; c < t.n.length; c++) h = (h * 31 + t.n.charCodeAt(c)) % 6283;
      q.setFromAxisAngle(up, h / 1000);
      const size = Math.max(2, t.s || 8);
      scale.set(size * 0.8, size, size * 0.8);
      // B3D (x, y, z) -> viewer (x, z, -y)
      pos.set(t.x, t.z + 0.15, -t.y);
      m.compose(pos, q, scale);
      mesh.setMatrixAt(i, m);
    }
    mesh.instanceMatrix.needsUpdate = true;
    s.group.add(mesh);
  }

  async loadAll(concurrency = 4) {
    const names = Array.from(this.sectors.keys());
    let next = 0;
    const worker = async () => {
      while (next < names.length) {
        const name = names[next++];
        const s = this.sectors.get(name);
        if (s && s.state === 'unloaded') {
          await this.loadSector(name).catch(err => {
            s.state = 'unloaded';
            console.warn('sector', name, err);
          });
        }
      }
    };
    await Promise.all(Array.from({ length: Math.max(1, concurrency) }, worker));
    await this.buildGlobalTerrain();
    this.updateStats();
  }

  unloadSector(name) {
    const s = this.sectors.get(name);
    if (!s || s.state !== 'loaded') return;
    s.group.traverse(obj => {
      if (obj.isMesh) {
        obj.geometry.dispose();
        if (obj.material) obj.material.dispose();
      }
    });
    s.group.clear();
    s.group.visible = false;
    s.state = 'unloaded';
    this.updateStats();
  }

  sectorSphere(b) {
    const center = new THREE.Vector3(
      (b.min[0] + b.max[0]) / 2,
      (b.min[1] + b.max[1]) / 2,
      (b.min[2] + b.max[2]) / 2
    );
    const radius = 0.5 * Math.hypot(
      b.max[0] - b.min[0],
      b.max[1] - b.min[1],
      b.max[2] - b.min[2]
    );
    return new THREE.Sphere(center, Math.max(radius, 10));
  }

  async getTexture(key) {
    if (!key) return null;
    if (this.textureCache.has(key)) return this.textureCache.get(key);
    const rec = this.textures[key];
    if (!rec) return null;
    const url = new URL(rec.file, this.base).href;
    const tex = await new THREE.TextureLoader().loadAsync(url);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    tex.anisotropy = 4;
    tex.name = key;
    this.textureCache.set(key, tex);
    this.stats.textures = this.textureCache.size;
    return tex;
  }

  sampleHeight(x, z) {
    let best = null;
    let bestScore = Infinity;
    let containing = null;
    const distToBox = (b) => {
      const dx = Math.max(b.min[0] - x, 0, x - b.max[0]);
      const dz = Math.max(b.min[2] - z, 0, z - b.max[2]);
      return Math.hypot(dx, dz);
    };
    for (const [, s] of this.sectors) {
      if (!s.meta.streamBounds) continue;
      const usable = s.height && (
        s.height.meta.maxY > s.height.meta.minY ||
        s.height.meta.minY !== 0
      );
      if (!usable) {
        if (distToBox(s.meta.streamBounds) === 0 && !containing) containing = s;
        continue;
      }
      const dr = s.meta.roadBounds ? distToBox(s.meta.roadBounds) : Infinity;
      const ds = distToBox(s.meta.streamBounds);
      // Prioridad: carretera > terreno del sector > sector más cercano.
      const score = dr === 0 ? 0 : (ds === 0 ? 1e6 : 2e6 + ds);
      if (score < bestScore) {
        bestScore = score;
        best = s;
      }
    }
    if (!best) best = containing;
    // El terreno del combinat manda si el punto está en su región y ningún
    // heightfield de sector lo contiene (bestScore 0 = carretera, 1e6 = sector).
    const ch = this._combinatHeight(x, z);
    if (ch !== null && (!best || !best.height || bestScore > 1e6)) {
      return { height: ch, sector: 'combinat' };
    }
    if (!best || !best.height) return { height: 0, sector: best ? best.meta.name : null };
    const hf = best.height.meta;
    const data = best.height.data;
    const gx = (x - hf.minX) / hf.cell - 0.5;
    const gz = (z - hf.minZ) / hf.cell - 0.5;
    const x0 = Math.max(0, Math.min(hf.width - 1, Math.floor(gx)));
    const z0 = Math.max(0, Math.min(hf.height - 1, Math.floor(gz)));
    const x1 = Math.max(0, Math.min(hf.width - 1, x0 + 1));
    const z1 = Math.max(0, Math.min(hf.height - 1, z0 + 1));
    const tx = Math.max(0, Math.min(1, gx - x0));
    const tz = Math.max(0, Math.min(1, gz - z0));
    const range = hf.maxY - hf.minY;
    const q = (i, j) => data[j * hf.width + i];
    const h00 = hf.minY + (range ? q(x0, z0) / 65535 * range : 0);
    const h10 = hf.minY + (range ? q(x1, z0) / 65535 * range : 0);
    const h01 = hf.minY + (range ? q(x0, z1) / 65535 * range : 0);
    const h11 = hf.minY + (range ? q(x1, z1) / 65535 * range : 0);
    const height = (h00 * (1 - tx) + h10 * tx) * (1 - tz) + (h01 * (1 - tx) + h11 * tx) * tz;
    return { height, sector: best.meta.name, x0, z0 };
  }

  async loadVehiclesManifest() {
    if (this._vehiclesManifest) return this._vehiclesManifest;
    const rec = this._world && this._world.vehicles;
    if (!rec) return null;
    const manifest = await fetch(new URL(rec, this.base)).then(r => (r.ok ? r.json() : null));
    this._vehiclesManifest = manifest;
    return manifest;
  }

  async loadVehicle(name) {
    const manifest = await this.loadVehiclesManifest();
    if (!manifest || !manifest.vehicles) throw new Error('no hay vehicles.json');
    const names = Object.keys(manifest.vehicles);
    const key = name && manifest.vehicles[name] ? name : names[0];
    if (!key) throw new Error('no hay vehículos exportados');
    const meta = await fetch(new URL(manifest.vehicles[key].json, this.base)).then(r => {
      if (!r.ok) throw new Error(`vehículo ${key}: HTTP ${r.status}`);
      return r.json();
    });
    const buffer = await fetch(new URL(meta.bin, this.base)).then(r => r.arrayBuffer());
    const count = meta.vertexCount;
    const stride = meta.vertexStride / 4;
    const interleaved = new THREE.InterleavedBuffer(new Float32Array(buffer, 0, count * stride), stride);
    const position = new THREE.InterleavedBufferAttribute(interleaved, 3, 0);
    const normal = new THREE.InterleavedBufferAttribute(interleaved, 3, 3);
    const uv = new THREE.InterleavedBufferAttribute(interleaved, 2, 6);
    const allIndices = new Uint32Array(buffer, count * meta.vertexStride, meta.indexCount);

    const textures = new Map();
    await Promise.all(meta.materials.map(async m => {
      if (m.texture && !textures.has(m.texture)) {
        textures.set(m.texture, await this.getTexture(m.texture).catch(() => null));
      }
    }));

    const group = new THREE.Group();
    group.name = `vehicle_${key}`;
    for (const m of meta.materials) {
      if (!m.indexCount) continue;
      const geom = new THREE.BufferGeometry();
      geom.setAttribute('position', position);
      geom.setAttribute('normal', normal);
      geom.setAttribute('uv', uv);
      geom.setIndex(new THREE.BufferAttribute(
        allIndices.subarray(m.firstIndex, m.firstIndex + m.indexCount), 1
      ));
      geom.computeBoundingSphere();
      const mat = new THREE.MeshLambertMaterial({
        color: new THREE.Color(m.color || '#9aa0a6'),
        map: m.texture ? textures.get(m.texture) || null : null,
        side: THREE.DoubleSide,
      });
      if (mat.map) mat.color.set(0xffffff);
      mat.name = m.name;
      const mesh = new THREE.Mesh(geom, mat);
      mesh.name = `${key}_${m.name}`;
      group.add(mesh);
    }
    group.userData.bounds = meta.bounds;
    group.userData.vehicleName = key;
    return { group, meta, name: key };
  }

  // ------------------------------------------------------------------ view --
  sectorCenter(name) {
    const s = this.sectors.get(name);
    const b = s.meta.streamBounds || s.meta.bounds;
    return new THREE.Vector3(
      (b.min[0] + b.max[0]) / 2,
      (b.min[1] + b.max[1]) / 2,
      (b.min[2] + b.max[2]) / 2
    );
  }

  focusSector(name, distanceFactor = 1.0) {
    if (!this.sectors.has(name)) return;
    const center = this.sectorCenter(name);
    const b = this.sectors.get(name).meta.streamBounds || this.sectors.get(name).meta.bounds;
    const size = new THREE.Vector3(
      b.max[0] - b.min[0],
      b.max[1] - b.min[1],
      b.max[2] - b.min[2]
    );
    const maxDim = Math.max(size.x, size.y, size.z, 100);
    this.controls.target.copy(center);
    this.camera.position.copy(center).add(new THREE.Vector3(
      maxDim * 0.55 * distanceFactor,
      maxDim * 0.75 * distanceFactor,
      maxDim * 0.55 * distanceFactor
    ));
    this.camera.near = Math.max(0.2, maxDim / 20000);
    this.camera.far = 120000;
    this.camera.updateProjectionMatrix();
    this.controls.update();
    const s = this.sectors.get(name);
    if (s.state === 'unloaded') {
      this.loadSector(name).catch(err => {
        s.state = 'unloaded';
        console.warn('sector', name, err);
      });
    }
    this.stream(true);
  }

  fitAll() {
    const b = this._world.viewBounds || this._world.bounds;
    const center = new THREE.Vector3(
      (b.min[0] + b.max[0]) / 2,
      (b.min[1] + b.max[1]) / 2,
      (b.min[2] + b.max[2]) / 2
    );
    const maxDim = Math.max(
      b.max[0] - b.min[0],
      b.max[2] - b.min[2],
      500
    );
    this.controls.target.copy(center);
    this.camera.position.copy(center).add(new THREE.Vector3(maxDim * 0.45, maxDim * 0.72, maxDim * 0.45));
    this.camera.near = Math.max(0.5, maxDim / 20000);
    this.camera.far = 120000;
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.stream(true);
  }

  // --------------------------------------------------------------- overlays --
  buildWayGroup() {
    if (!this._wayGraph) return;
    const g = this._wayGraph;
    const bySector = new Map();
    const pos = [];
    for (let i = 0; i < g.segments.length; i++) {
      const meta = g.segmentMeta[i];
      const line = g.segments[i];
      if (!bySector.has(meta.sector)) bySector.set(meta.sector, []);
      for (let j = 0; j + 1 < line.length; j++) {
        const a = g.points[line[j]];
        const b = g.points[line[j + 1]];
        // Marco propio del .way: x,y horizontal; z se usa como altura.
        bySector.get(meta.sector).push(a[0], a[2] * 100, a[1], b[0], b[2] * 100, b[1]);
      }
    }
    for (const [sector, values] of bySector) {
      const geom = new THREE.BufferGeometry();
      geom.setAttribute('position', new THREE.Float32BufferAttribute(values, 3));
      const mat = new THREE.LineBasicMaterial({ color: 0x54d6ff, transparent: true, opacity: 0.55 });
      const lines = new THREE.LineSegments(geom, mat);
      lines.name = `way_${sector}`;
      this.wayGroup.add(lines);
    }
  }

  buildLabels() {
    for (const [name, s] of this.sectors) {
      const canvas = document.createElement('canvas');
      canvas.width = 128;
      canvas.height = 48;
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = 'rgba(0,0,0,0.55)';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = '#ffe082';
      ctx.font = 'bold 28px monospace';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(name, canvas.width / 2, canvas.height / 2);
      const tex = new THREE.CanvasTexture(canvas);
      tex.colorSpace = THREE.SRGBColorSpace;
      const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false }));
      const c = this.sectorCenter(name);
      sprite.position.set(c.x, s.meta.bounds.max[1] + 90, c.z);
      const scale = 110;
      sprite.scale.set(scale, scale * 0.375, 1);
      sprite.renderOrder = 10;
      this.labelsGroup.add(sprite);
    }
  }

  // ------------------------------------------------------------------ stats --
  updateStats() {
    let loaded = 0, meshes = 0, tris = 0;
    for (const [, s] of this.sectors) {
      if (s.state === 'loaded') {
        loaded++;
        meshes += s.group.children.length;
        tris += s.meta.parsed ? s.meta.parsed.triangles : 0;
      }
    }
    this.stats.loaded = loaded;
    this.stats.meshes = meshes;
    this.stats.triangles = tris;
    this.stats.draws = this.renderer.info.render.calls;
  }

  // ---------------------------------------------------------------- minimap --
  drawMinimap(canvas, selected = null) {
    if (!this._world) return;
    const ctx = canvas.getContext('2d');
    const W = canvas.width, H = canvas.height;
    ctx.fillStyle = '#0b0f14';
    ctx.fillRect(0, 0, W, H);

    const mm = this._world.minimap;
    const b = mm ? mm.bounds : (this._world.viewBounds || this._world.bounds);
    let scale, ox, oz;
    if (mm && this._minimapImage && this._minimapImage.complete && this._minimapImage.naturalWidth) {
      const imgSize = this._minimapImage.naturalWidth;
      const f = W / imgSize;
      const dx = Math.max(1, b.max[0] - b.min[0]);
      const dz = Math.max(1, b.max[2] - b.min[2]);
      scale = ((imgSize - 24) / Math.max(dx, dz)) * f;
      ox = (12 + ((imgSize - 24) - dx * (scale / f)) / 2) * f;
      oz = (12 + ((imgSize - 24) - dz * (scale / f)) / 2) * f;
      ctx.drawImage(this._minimapImage, 0, 0, W, H);
    } else {
      const pad = 18;
      const sx = (W - pad * 2) / Math.max(1, b.max[0] - b.min[0]);
      const sz = (H - pad * 2) / Math.max(1, b.max[2] - b.min[2]);
      scale = Math.min(sx, sz);
      ox = pad + ((W - pad * 2) - (b.max[0] - b.min[0]) * scale) / 2;
      oz = pad + ((H - pad * 2) - (b.max[2] - b.min[2]) * scale) / 2;
    }
    const px = x => ox + (x - b.min[0]) * scale;
    const pz = z => oz + (z - b.min[2]) * scale;

    for (const [name, s] of this.sectors) {
      const bb = s.meta.streamBounds || s.meta.bounds;
      const x = px(bb.min[0]), y = pz(bb.min[2]);
      const w = Math.max(2, (bb.max[0] - bb.min[0]) * scale);
      const h = Math.max(2, (bb.max[2] - bb.min[2]) * scale);
      const isLoaded = s.state === 'loaded';
      ctx.strokeStyle = name === selected
        ? 'rgba(255, 213, 79, 0.95)'
        : isLoaded ? 'rgba(84, 214, 255, 0.45)' : 'rgba(90, 100, 115, 0.35)';
      ctx.lineWidth = name === selected ? 2 : 1;
      ctx.strokeRect(x, y, w, h);
      if (isLoaded && w > 34) {
        ctx.fillStyle = 'rgba(219, 231, 243, 0.9)';
        ctx.font = '10px monospace';
        ctx.fillText(name, x + 3, y + 12);
      }
    }

    // cámara
    const cx = px(this.camera.position.x);
    const cz = pz(this.camera.position.z);
    const dir = new THREE.Vector3();
    this.camera.getWorldDirection(dir);
    ctx.fillStyle = '#ff7043';
    ctx.beginPath();
    ctx.arc(cx, cz, 4, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = '#ff7043';
    ctx.beginPath();
    ctx.moveTo(cx, cz);
    ctx.lineTo(cx + dir.x * 16, cz + dir.z * 16);
    ctx.stroke();
  }

  // --------------------------------------------------------------- summary --
  summary() {
    const c = this.counts();
    const lines = [];
    lines.push(`Mundo global: ${c ? c.sectors : 0} sectores`);
    lines.push(`Assets: ${c ? c.triangles : 0} triángulos, ${c ? c.materials : 0} materiales (por sector), ${c && c.trees ? c.trees : 0} árboles`);
    lines.push(`Cargados: ${this.stats.loaded} sectores, ${this.stats.meshes} mallas, ${this.stats.triangles} tris`);
    lines.push(`Draw calls: ${this.stats.draws}`);
    lines.push(`Texturas en caché: ${this.textureCache.size}`);
    let heights = 0;
    for (const [, s] of this.sectors) if (s.height) heights++;
    lines.push(`Heightfields: ${heights}/${this.sectors.size}`);
    lines.push(`Radio de carga: ${this.loadRadius >= 99999 ? 'todo' : Math.round(this.loadRadius) + ' m'}`);
    const active = [];
    for (const [name, s] of this.sectors) if (s.state === 'loaded') active.push(name);
    active.sort();
    const shown = active.slice(0, 8).join(', ') + (active.length > 8 ? ', …' : '');
    lines.push(`Sectores activos (${active.length}/${this.sectors.size}): ${shown || '—'}`);
    if (this._wayGraph) {
      const w = this._wayGraph.counts;
      lines.push(`Grafo WAY: ${w.segments} tramos, ${w.points} puntos, ${w.components} componentes`);
    }
    lines.push('Nota: los B3D ya están en un marco global; el grafo WAY usa otro marco y se muestra aparte.');
    return lines.join('\n');
  }
}
