import * as THREE from 'three';

/**
 * Editor de colocación de los prototipos del aeropuerto (`ap`).
 *
 * El motor original coloca estos modelos con los scripts de módulo (SDTE),
 * que todavía no están decodificados.  Aquí se cargan como objetos separados
 * para moverlos, girarlos y espejarlos a mano; el resultado se guarda en JSON
 * y sirve para fijar la tabla PROTO_PLACEMENTS de tools/build_assets.py.
 */
export class PropEditor {
  constructor({ scene, camera, controls, renderer, container }) {
    this.scene = scene;
    this.camera = camera;
    this.controls = controls;
    this.renderer = renderer;
    this.container = container;
    this.base = new URL('./assets/', import.meta.url);
    this.group = new THREE.Group();
    this.group.name = 'edit-props';
    scene.add(this.group);
    this.objects = [];
    this.selected = null;
    this.dragging = false;
    this.dragPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
    this.raycaster = new THREE.Raycaster();
    this.pointer = new THREE.Vector2();
    this._initial = new Map();
    this._onDown = this.onPointerDown.bind(this);
    this._onMove = this.onPointerMove.bind(this);
    this._onUp = this.onPointerUp.bind(this);
    this._onKey = this.onKeyDown.bind(this);
  }

  async init() {
    const data = await fetch(new URL('edit/ap_props.json', this.base)).then(r => {
      if (!r.ok) throw new Error(`ap_props.json: HTTP ${r.status}`);
      return r.json();
    });
    for (const obj of data.objects) this.addObject(obj);
    this.buildPanel();
    this.restore();
    this.camera.position.set(-3000, 110, 4350);
    this.controls.target.set(-3000, 22, 4720);
    this.controls.update();

    const el = this.renderer.domElement;
    window.addEventListener('pointerdown', this._onDown, true);
    window.addEventListener('pointermove', this._onMove);
    window.addEventListener('pointerup', this._onUp);
    window.addEventListener('keydown', this._onKey);
    this.select(this.objects[0] || null);
  }

  addObject(obj) {
    const group = new THREE.Group();
    group.name = obj.name;
    group.position.set(obj.initial.x, obj.initial.y, obj.initial.z);
    group.rotation.y = (obj.initial.rot || 0) * Math.PI / 180;
    group.scale.x = obj.initial.mirror === -1 ? -1 : 1;
    group.userData.edit = { name: obj.name, initial: { ...obj.initial } };

    for (const mesh of obj.meshes) {
      const geom = new THREE.BufferGeometry();
      geom.setAttribute('position', new THREE.Float32BufferAttribute(mesh.positions, 3));
      if (mesh.uvs && mesh.uvs.length) {
        geom.setAttribute('uv', new THREE.Float32BufferAttribute(mesh.uvs, 2));
      }
      geom.setIndex(mesh.indices);
      geom.computeVertexNormals();
      const mat = new THREE.MeshLambertMaterial({
        color: new THREE.Color(mesh.color || '#9aa0a6'),
        side: THREE.DoubleSide,
      });
      const m = new THREE.Mesh(geom, mat);
      m.userData.editRoot = group;
      group.add(m);
    }
    this._initial.set(obj.name, { ...obj.initial });
    this.group.add(group);
    this.objects.push(group);
  }

  buildPanel() {
    const panel = document.createElement('div');
    panel.id = 'editPanel';
    panel.style.cssText = [
      'position:fixed', 'right:14px', 'bottom:14px', 'width:270px',
      'max-height:70vh', 'overflow:auto', 'z-index:30',
      'background:rgba(12,16,22,0.92)', 'color:#e8eef6',
      'border:1px solid #3b5068', 'border-radius:6px', 'padding:10px',
      'font:12px/1.4 system-ui,sans-serif',
    ].join(';');
    panel.innerHTML = `
      <div style="font-weight:600;margin-bottom:6px">Colocación — aeropuerto ap</div>
      <div style="color:#9aa4b2;margin-bottom:6px">Clic: seleccionar · arrastrar: mover · Q/E: girar · M: espejo · PgUp/PgDn: altura</div>
      <div id="editList" style="display:flex;flex-wrap:wrap;gap:4px;margin-bottom:6px"></div>
      <div id="editInfo" style="color:#ffe9b0;white-space:pre;margin-bottom:6px"></div>
      <div style="display:flex;gap:4px;margin-bottom:6px">
        <button id="editReset" style="flex:1">Reiniciar</button>
        <button id="editSave" style="flex:1">Guardar JSON</button>
      </div>
      <textarea id="editJson" style="width:100%;height:90px;background:#0b1016;color:#b9d3ef;border:1px solid #2c3e52;font:11px monospace" readonly></textarea>
    `;
    document.body.appendChild(panel);
    this.panel = panel;
    this.list = panel.querySelector('#editList');
    this.info = panel.querySelector('#editInfo');
    this.json = panel.querySelector('#editJson');

    for (const obj of this.objects) {
      const b = document.createElement('button');
      b.textContent = obj.name;
      b.style.cssText = 'font-size:11px;padding:2px 5px';
      b.addEventListener('click', () => this.select(obj));
      this.list.appendChild(b);
    }
    panel.querySelector('#editReset').addEventListener('click', () => this.reset());
    panel.querySelector('#editSave').addEventListener('click', () => this.save());
  }

  select(obj) {
    this.selected = obj;
    this.updateInfo();
  }

  updateInfo() {
    if (!this.info) return;
    const o = this.selected;
    if (!o) { this.info.textContent = 'Sin selección'; return; }
    const deg = Math.round(o.rotation.y * 180 / Math.PI);
    this.info.textContent =
      `${o.name}\nX ${o.position.x.toFixed(1)}  Z ${o.position.z.toFixed(1)}\n` +
      `Y ${o.position.y.toFixed(1)}  giro ${deg}°  espejo ${o.scale.x < 0 ? 'sí' : 'no'}`;
  }

  setPointer(event) {
    const r = this.renderer.domElement.getBoundingClientRect();
    this.pointer.x = ((event.clientX - r.left) / r.width) * 2 - 1;
    this.pointer.y = -((event.clientY - r.top) / r.height) * 2 + 1;
  }

  pick(event) {
    this.setPointer(event);
    this.raycaster.setFromCamera(this.pointer, this.camera);
    const hits = this.raycaster.intersectObjects(this.group.children, true);
    return hits.length ? hits[0] : null;
  }

  onPointerDown(event) {
    if (event.button !== 0) return;
    if (event.target !== this.renderer.domElement) return;
    const hit = this.pick(event);
    if (!hit) return;
    event.stopPropagation();
    event.preventDefault();
    const obj = hit.object.userData.editRoot;
    this.select(obj);
    this.dragging = true;
    this.controls.enabled = false;
    this.dragPlane.set(new THREE.Vector3(0, 1, 0), -obj.position.y);
    const p = new THREE.Vector3();
    if (!this.raycaster.ray.intersectPlane(this.dragPlane, p)) return;
    this.dragOffset = obj.position.clone().sub(p);
  }

  onPointerMove(event) {
    if (!this.dragging || !this.selected) return;
    this.setPointer(event);
    this.raycaster.setFromCamera(this.pointer, this.camera);
    const p = new THREE.Vector3();
    if (this.raycaster.ray.intersectPlane(this.dragPlane, p)) {
      this.selected.position.x = p.x + this.dragOffset.x;
      this.selected.position.z = p.z + this.dragOffset.z;
      this.updateInfo();
    }
  }

  onPointerUp() {
    if (!this.dragging) return;
    this.dragging = false;
    this.controls.enabled = true;
    this.updateInfo();
  }

  onKeyDown(event) {
    const o = this.selected;
    if (!o) return;
    const k = event.key.toLowerCase();
    if (k === 'q') o.rotation.y -= Math.PI / 12;
    else if (k === 'e') o.rotation.y += Math.PI / 12;
    else if (k === 'm') o.scale.x *= -1;
    else if (event.key === 'PageUp') o.position.y += 1;
    else if (event.key === 'PageDown') o.position.y -= 1;
    else return;
    event.preventDefault();
    this.updateInfo();
  }

  restore() {
    try {
      const saved = JSON.parse(localStorage.getItem('kotr_ap_props') || 'null');
      if (!saved || !Array.isArray(saved.objects)) return;
      for (const item of saved.objects) {
        const o = this.objects.find(x => x.name === item.name);
        if (!o) continue;
        o.position.set(item.x, item.y, item.z);
        o.rotation.y = (item.rot || 0) * Math.PI / 180;
        o.scale.x = item.mirror === -1 ? -1 : 1;
      }
      this.updateInfo();
    } catch { /* sin datos guardados */ }
  }

  reset() {
    const o = this.selected;
    if (!o) return;
    const init = this._initial.get(o.name);
    if (!init) return;
    o.position.set(init.x, init.y, init.z);
    o.rotation.y = (init.rot || 0) * Math.PI / 180;
    o.scale.x = init.mirror === -1 ? -1 : 1;
    this.updateInfo();
  }

  payload() {
    return {
      sector: 'ap',
      note: 'Colocaciones guardadas desde el editor visual',
      objects: this.objects.map(o => ({
        name: o.name,
        x: Math.round(o.position.x * 100) / 100,
        y: Math.round(o.position.y * 100) / 100,
        z: Math.round(o.position.z * 100) / 100,
        rot: Math.round(o.rotation.y * 180 / Math.PI * 10) / 10,
        mirror: o.scale.x < 0 ? -1 : 1,
      })),
    };
  }

  save() {
    const text = JSON.stringify(this.payload(), null, 2);
    this.json.value = text;
    localStorage.setItem('kotr_ap_props', text);
    const blob = new Blob([text + '\n'], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'ap_props_placed.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }
}
