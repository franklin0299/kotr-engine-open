import * as THREE from 'three';

export const MARK_START = 111;
export const MARK_NODE = 333;
export const MARK_SIBLING = 444;
export const MARK_CLOSE = 555;
export const MARK_EOF = 222;

const VERTEX_STRIDE = { 0: 24, 2: 32, 3: 24, 258: 40, 514: 48 };
// The first DWORD of a type-35 vertex record is the index.  The high bit
// (0x80) marks a second texture layer; the record size is in the low 7 bits.
const VERTEX_ITEM = { 0: 4, 1: 4, 2: 12, 3: 12, 16: 4, 17: 4, 48: 16, 49: 8, 50: 24, 51: 16 };
const FIXED_PAYLOAD = {
  0: 44, 1: 64, 2: 36, 4: 84, 5: 52, 9: 36, 10: 36, 12: 44, 14: 44,
  18: 80, 19: 4, 21: 28, 24: 56, 25: 88, 30: 72, 33: 92, 36: 220, 40: 132
};

const decoder = new TextDecoder('windows-1252');

function tagAt(view, off) {
  let s = '';
  for (let i = 0; i < 4; i++) s += String.fromCharCode(view.getUint8(off + i));
  return s;
}

export function parseChunks(view, start, end) {
  const chunks = [];
  let p = start;
  let guard = 0;
  while (p + 8 <= end && guard++ < 100000) {
    const tag = tagAt(view, p);
    const size = view.getUint32(p + 4, true);
    const data = p + 8;
    if (data + size > end || size < 0) break;
    chunks.push({ tag, data, size });
    p = (data + size + 3) & ~3;
  }
  return chunks;
}

export function materialColor(name, index) {
  const n = (name || '').toLowerCase();
  if (/road|asf|dor|way|trassa|highway/.test(n)) return 0x2b3038;
  if (/grass|trava|ter|zem|field|gazon|green/.test(n)) return 0x3f7443;
  if (/water|voda|river|sea|lake|pond/.test(n)) return 0x2a5f86;
  if (/sand|pesok|rock|gor|ground|dirt/.test(n)) return 0x8b6d45;
  if (/wall|house|dom|build|zavod|brick|sten/.test(n)) return 0xa9b4c2;
  if (/roof|krish|krov/.test(n)) return 0x7d3f35;
  if (/tree|derev|les|forest|leaf/.test(n)) return 0x2f5d3a;
  if (/bridge|most|beton|concrete/.test(n)) return 0x77808c;
  if (/window|stekl|glass/.test(n)) return 0x6c9fc4;
  if (/combinat|zavod|factory|industrial|tower|chimney|pipe/.test(n)) return 0x8f959d;
  if (/stos|store|shop|warehouse|depos|brick|dbrick/.test(n)) return 0xb3a58d;
  if (/door|gate|vorota/.test(n)) return 0x6b5b4a;
  if (/sphere|tarelka|dish|antenna/.test(n)) return 0xb9c0c8;
  if (/power|energ|electric/.test(n)) return 0x7d8a99;
  const neutral = [0x9aa0a6, 0xb0a58f, 0x8c9199, 0xa89f91, 0xc0b8a8, 0x7f8a94, 0xb8b0a2];
  return neutral[index % neutral.length];
}

function makeVertexBlock(fmt, positions, uvs, normals) {
  return { fmt, positions, uvs, normals };
}

export function materialKey(name) {
  return (name || '').toLowerCase().replace(/^mat_/, '').replace(/_even_lit$/, '');
}

export function textureKey(name) {
  let s = (name || '').split('\\').pop().toLowerCase();
  s = s.replace(/\.txr.*$/, '');
  return s.trim();
}

function findTexture(name, textures) {
  if (!textures) return null;
  const key = materialKey(name);
  if (textures.has(key)) return textures.get(key);
  if (key === 'grass' && textures.has('ter000')) return textures.get('ter000');
  if (key.startsWith('road') && textures.has('stos_asphalt')) return textures.get('stos_asphalt');
  if (key === 'refl_water' && textures.has('refl_w')) return textures.get('refl_w');
  if (key === 'bump_water' && textures.has('bump_w')) return textures.get('bump_w');
  for (const [k, v] of textures) {
    if (k === key || k.endsWith('_' + key) || key.endsWith('_' + k)) return v;
  }
  if (key.startsWith('forest')) {
    const base = key.replace(/[fpat]+$/, '');
    if (textures.has(base)) return textures.get(base);
  }
  return null;
}

/**
 * Parse a .res container and decode its RGB565 textures.  If wantedKeys is
 * provided, only textures whose normalized name is in the set are decoded.
 */
export function parseRes(buffer, fileName, wantedKeys = null) {
  const view = new DataView(buffer);
  const bytes = new Uint8Array(buffer);
  const len = buffer.byteLength;
  const u16 = off => view.getUint16(off, true);
  const u32 = off => view.getUint32(off, true);
  const result = { textures: new Map(), count: 0, decoded: 0, warnings: [] };
  result.groupName = fileName;

  const readCStr = (pos) => {
    let z = bytes.indexOf(0, pos);
    if (z < 0) z = len;
    return { text: decoder.decode(bytes.subarray(pos, z)), next: z + 1 };
  };

  let pos = 0;
  let texCount = null;
  while (pos < len) {
    const r = readCStr(pos);
    pos = r.next;
    if (r.text.startsWith('TEXTUREFILES')) {
      texCount = parseInt(r.text.split(/\s+/)[1], 10);
      break;
    }
  }
  if (!isFinite(texCount)) {
    result.warnings.push('TEXTUREFILES no encontrado');
    return result;
  }
  result.count = texCount;

  const toRGBA = (pixels, pixelCount) => {
    const rgba = new Uint8Array(pixelCount * 4);
    let j = 0;
    for (let i = 0; i < pixelCount; i++) {
      const v = pixels[i * 2] | (pixels[i * 2 + 1] << 8);
      rgba[j++] = ((v >> 11) & 0x1f) * 255 / 31;
      rgba[j++] = ((v >> 5) & 0x3f) * 255 / 63;
      rgba[j++] = (v & 0x1f) * 255 / 31;
      rgba[j++] = 255;
    }
    return rgba;
  };

  for (let i = 0; i < texCount && pos < len; i++) {
    const r = readCStr(pos);
    pos = r.next;
    if (pos + 4 > len) break;
    const entrySize = u32(pos);
    const header = pos + 4;
    if (header + 30 > len || entrySize < 62) break;
    const width = u16(header + 12);
    const height = u16(header + 14);
    const expected = width * height * 2;
    const loff = u32(header + 26);
    const pixelBytes = loff - 30;
    const pixelsOff = header + 30;
    const dataLen = Math.min(pixelBytes, expected);
    const key = textureKey(r.text);
    const want = !wantedKeys || wantedKeys.has(key);
    if (want && width > 0 && height > 0 && dataLen === expected && pixelsOff + dataLen <= len) {
      const pixels = new Uint8Array(buffer, pixelsOff, dataLen);
      const tex = new THREE.DataTexture(toRGBA(pixels, width * height), width, height, THREE.RGBAFormat);
      tex.flipY = true;
      tex.colorSpace = THREE.SRGBColorSpace;
      tex.magFilter = THREE.LinearFilter;
      tex.minFilter = THREE.LinearFilter;
      tex.generateMipmaps = false;
      tex.wrapS = THREE.RepeatWrapping;
      tex.wrapT = THREE.RepeatWrapping;
      tex.needsUpdate = true;
      result.textures.set(key, tex);
      result.decoded++;
    }
    pos = header + entrySize;
  }
  return result;
}

export function applyTextures(b3d, textures) {
  if (!textures) return 0;
  let applied = 0;
  b3d.group.traverse(obj => {
    if (!obj.isMesh || !obj.material || !obj.userData.materialName) return;
    const tex = findTexture(obj.userData.materialName, textures);
    if (!tex) return;
    obj.material.map = tex;
    obj.material.color.set(0xffffff);
    obj.material.needsUpdate = true;
    applied++;
  });
  return applied;
}

/**
 * Parse a B3D scene.  Returns { group, meshes, triangles, materials, warnings, nodes }.
 * The returned group contains one THREE.Group per B3D node and one mesh per
 * type-35 face block.
 */
export function parseB3D(buffer, fileName, textures = null) {
  const view = new DataView(buffer);
  const len = buffer.byteLength;
  const u32 = off => view.getUint32(off, true);
  const f32 = off => view.getFloat32(off, true);
  const result = { group: new THREE.Group(), meshes: 0, triangles: 0, materials: [], warnings: [], nodes: 0 };
  result.group.name = fileName;

  if (len < 24 || u32(0) !== 0x00643362) {
    result.warnings.push('firma B3D no válida');
    return result;
  }

  const matOffset = u32(8) * 4;
  const matCount = u32(matOffset);
  let m = matOffset + 4;
  for (let i = 0; i < matCount && m + 32 <= len; i++, m += 32) {
    const raw = new Uint8Array(buffer, m, 32);
    const z = raw.indexOf(0);
    result.materials.push(decoder.decode(raw.subarray(0, z >= 0 ? z : 32)));
  }

  const nodeOffset = u32(16) * 4;
  if (nodeOffset + 4 > len || u32(nodeOffset) !== MARK_START) {
    result.warnings.push('sección de nodos no encontrada');
    return result;
  }

  const identity = new THREE.Matrix4();
  const root = { group: result.group, lastVertices: null, transform: identity, name: '<root>', type: -1, children: [] };
  const stack = [root];
  result.tree = root;
  let p = nodeOffset + 4;
  let guard = 0;

  while (p + 4 <= len && guard++ < 2500000) {
    const marker = u32(p);
    if (marker === MARK_EOF) break;
    if (marker === MARK_CLOSE) {
      if (stack.length > 1) stack.pop();
      p += 4;
      continue;
    }
    if (marker === MARK_SIBLING) {
      p += 4;
      continue;
    }
    if (marker !== MARK_NODE || p + 40 > len) {
      p += 4;
      continue;
    }

    const rawName = new Uint8Array(buffer, p + 4, 32);
    const z = rawName.indexOf(0);
    const name = decoder.decode(rawName.subarray(0, z >= 0 ? z : 32)).trim();
    const type = u32(p + 36);
    const d = p + 40;
    const parent = stack[stack.length - 1];

    const nodeGroup = new THREE.Group();
    nodeGroup.name = name || `type_${type}_${p.toString(16)}`;
    parent.group.add(nodeGroup);
    const node = { group: nodeGroup, lastVertices: parent.lastVertices, transform: identity, name, type, children: [] };
    parent.children.push(node);
    stack.push(node);
    result.nodes++;

    // Space node: 3x3 rotation + translation, 56-byte payload.
    if (type === 24 && d + 52 <= len) {
      const m11 = f32(d), m12 = f32(d + 4), m13 = f32(d + 8);
      const m21 = f32(d + 12), m22 = f32(d + 16), m23 = f32(d + 20);
      const m31 = f32(d + 24), m32 = f32(d + 28), m33 = f32(d + 32);
      const tx = f32(d + 36), ty = f32(d + 40), tz = f32(d + 44);
      const mat = new THREE.Matrix4();
      mat.set(
        m11, m13, -m12, tx,
        m31, m33, -m32, tz,
        -m21, -m23, m22, -ty,
        0, 0, 0, 1
      );
      nodeGroup.applyMatrix4(mat);
      node.pos = [tx, ty, tz];
      p = d + 56;
      continue;
    }

    // Type 7: bbox + count at +48, 20-byte XYZ+UV vertices.
    if (type === 7 && d + 52 <= len) {
      const count = u32(d + 48);
      const start = d + 52;
      const end = start + count * 20;
      if (count > 0 && count < 200000 && end <= len) {
        const pos = new Float32Array(count * 3);
        const uv = new Float32Array(count * 2);
        for (let i = 0; i < count; i++) {
          const o = start + i * 20;
          pos[i * 3] = f32(o);
          pos[i * 3 + 1] = f32(o + 8);
          pos[i * 3 + 2] = -f32(o + 4);
          uv[i * 2] = f32(o + 12);
          uv[i * 2 + 1] = f32(o + 16);
        }
        const block = makeVertexBlock(7, pos, uv, null);
        node.format = 7;
        node.verts = count;
        node.lastVertices = block;
        parent.lastVertices = block;
        p = end;
      } else {
        p = d + 4;
      }
      continue;
    }

    // Type 37: bbox + vFormat at +48, count at +52, data at +56.
    if (type === 37 && d + 56 <= len) {
      const fmt = u32(d + 48);
      const count = u32(d + 52);
      const stride = VERTEX_STRIDE[fmt];
      const start = d + 56;
      const end = start + count * (stride || 0);
      if (stride && count > 0 && count < 300000 && end <= len) {
        const pos = new Float32Array(count * 3);
        const uv = (fmt === 2 || fmt === 258) ? new Float32Array(count * 2) : null;
        const nrm = (fmt === 2 || fmt === 3) ? new Float32Array(count * 3) : null;
        for (let i = 0; i < count; i++) {
          const o = start + i * stride;
          pos[i * 3] = f32(o);
          pos[i * 3 + 1] = f32(o + 8);
          pos[i * 3 + 2] = -f32(o + 4);
          if (fmt === 2 || fmt === 258) {
            uv[i * 2] = f32(o + 12);
            uv[i * 2 + 1] = f32(o + 16);
            if (fmt === 2) {
              nrm[i * 3] = f32(o + 20);
              nrm[i * 3 + 1] = f32(o + 28);
              nrm[i * 3 + 2] = -f32(o + 24);
            }
          } else if (fmt === 3) {
            nrm[i * 3] = f32(o + 12);
            nrm[i * 3 + 1] = f32(o + 20);
            nrm[i * 3 + 2] = -f32(o + 16);
          }
        }
        const block = makeVertexBlock(fmt, pos, uv, nrm);
        node.format = fmt;
        node.verts = count;
        node.lastVertices = block;
        parent.lastVertices = block;
        p = end;
      } else {
        p = d + 4;
      }
      continue;
    }

    // Type 35: face list.  Header: bbox[4], material at +20, faces at +28.
    // Face: 16-byte header, polyVerts at +16, then per-vertex records whose
    // first DWORD is the vertex index.
    if (type === 35 && d + 28 <= len) {
      const block = parent.lastVertices;
      const material = u32(d + 20);
      let f = d + 28;
      const polys = [];
      let faces = 0;
      while (f + 20 <= len && faces < 200000) {
        const vfmt = u32(f);
        if (vfmt === MARK_NODE || vfmt === MARK_SIBLING || vfmt === MARK_CLOSE || vfmt === MARK_EOF) break;
        const mat = u32(f + 12);
        const pv = u32(f + 16);
        const item = VERTEX_ITEM[vfmt & 0x7f];
        if (mat !== material || !item || pv < 1 || pv > 64 || f + 20 + pv * item > len) break;
        const poly = new Array(pv);
        for (let i = 0; i < pv; i++) poly[i] = u32(f + 20 + i * item);
        polys.push(poly);
        f += 20 + pv * item;
        faces++;
      }

      if (block && polys.length) {
        const vertCount = block.positions.length / 3;
        const indices = [];
        for (const poly of polys) {
          if (poly.some(i => i >= vertCount)) continue;
          for (let t = 1; t < poly.length - 1; t++) indices.push(poly[0], poly[t], poly[t + 1]);
        }
        if (indices.length >= 3) {
          const geom = new THREE.BufferGeometry();
          geom.setAttribute('position', new THREE.BufferAttribute(block.positions, 3));
          if (block.normals) geom.setAttribute('normal', new THREE.BufferAttribute(block.normals, 3));
          if (block.uvs) geom.setAttribute('uv', new THREE.BufferAttribute(block.uvs, 2));
          geom.setIndex(indices);
          if (!block.normals) geom.computeVertexNormals();
          const matName = result.materials[material] || `mat_${material}`;
          const isRoad = /road|asf|dor|way|trassa|highway/.test(matName.toLowerCase());
          const material3 = new THREE.MeshLambertMaterial({
            color: materialColor(matName, material),
            side: THREE.DoubleSide,
            polygonOffset: isRoad,
            polygonOffsetFactor: isRoad ? -2 : 0,
            polygonOffsetUnits: isRoad ? -2 : 0
          });
          material3.name = matName;
          const mesh = new THREE.Mesh(geom, material3);
          mesh.name = `${name || 'faces'}_${result.meshes}`;
          if (isRoad) mesh.renderOrder = 2;
          mesh.userData.materialName = matName;
          nodeGroup.add(mesh);
          node.meshes = (node.meshes || 0) + 1;
          node.tris = (node.tris || 0) + indices.length / 3;
          result.meshes++;
          result.triangles += indices.length / 3;
        }
      } else if (polys.length) {
        result.warnings.push(`Tipo 35 sin vértices en 0x${p.toString(16)}`);
      }
      p = f;
      continue;
    }

    // LOD selector: 8 floats + one DWORD, then children.
    if (type === 10) {
      p = d + 36;
      continue;
    }

    const skip = FIXED_PAYLOAD[type];
    if (skip !== undefined) {
      p = d + skip;
      continue;
    }

    // Unknown payload: scan to the next structural marker, accepting a 333
    // only when it is followed by a plausible node name.
    p = d;
    while (p + 40 <= len) {
      const w = u32(p);
      if (w === MARK_CLOSE || w === MARK_SIBLING || w === MARK_EOF) break;
      if (w === MARK_NODE) {
        const rn = new Uint8Array(buffer, p + 4, 32);
        const zi = rn.indexOf(0);
        if (zi > 0 && zi <= 32) break;
      }
      p += 4;
    }
  }

  return result;
}

/**
 * Parse a .way file: room nodes + road segments.  Way X/Y are kilometres;
 * Z is the road height.  The returned group contains THREE.Line objects and
 * room-node markers.
 */
export function parseWay(buffer, fileName) {
  const view = new DataView(buffer);
  const len = buffer.byteLength;
  const u32 = off => view.getUint32(off, true);
  const f32 = off => view.getFloat32(off, true);
  const result = { group: new THREE.Group(), segments: 0, points: 0, rooms: 0, warnings: [] };
  result.group.name = fileName + ' (way)';

  const top = parseChunks(view, 0, len);
  const wtwr = top.find(c => c.tag === 'WTWR');
  if (!wtwr) { result.warnings.push('WTWR no encontrado'); return result; }
  const gdat = parseChunks(view, wtwr.data, wtwr.data + wtwr.size).find(c => c.tag === 'GDAT');
  if (!gdat) { result.warnings.push('GDAT no encontrado'); return result; }
  // GDAT contains one GROM per room group; each GROM has its own
  // RNAM/RNOD/RSEG children.  Parse all of them.
  const groms = parseChunks(view, gdat.data, gdat.data + gdat.size).filter(c => c.tag === 'GROM');
  if (!groms.length) { result.warnings.push('GROM no encontrado'); return result; }

  const roadMat = new THREE.LineBasicMaterial({ color: 0xffc933 });
  const roomMat = new THREE.MeshBasicMaterial({ color: 0x49d6ff });

  for (const grom of groms) {
    const items = parseChunks(view, grom.data, grom.data + grom.size);
    for (const item of items) {
      if (item.tag === 'RSEG') {
        const sub = parseChunks(view, item.data, item.data + item.size);
        const vdat = sub.find(c => c.tag === 'VDAT');
        if (!vdat) continue;
        const count = u32(vdat.data);
        const pts = [];
        for (let i = 0; i < count; i++) {
          const o = vdat.data + 4 + i * 24;
          if (o + 24 > vdat.data + vdat.size) break;
          // 24-byte way vertex: packed normal/flag + 3 floats at +4,+12,+20.
          const x = f32(o + 4) * 1000;
          const y = f32(o + 20);
          const z = -f32(o + 12) * 1000;
          pts.push(new THREE.Vector3(x, y, z));
        }
        if (pts.length > 1) {
          // The VDAT points are alternating road-edge samples; connecting
          // consecutive samples gives the road surface strip.
          const verts = [];
          const idx = [];
          for (const p of pts) { verts.push(p.x, p.y + 0.35, p.z); }
          for (let i = 0; i + 2 < pts.length; i++) {
            idx.push(i, i + 1, i + 2);
          }
          const rgeom = new THREE.BufferGeometry();
          rgeom.setAttribute('position', new THREE.Float32BufferAttribute(verts, 3));
          rgeom.setIndex(idx);
          rgeom.computeVertexNormals();
          const road = new THREE.Mesh(rgeom, new THREE.MeshLambertMaterial({
            color: 0x353b43, side: THREE.DoubleSide
          }));
          road.name = 'road_surface';
          result.group.add(road);
          const lineGeom = new THREE.BufferGeometry().setFromPoints(pts);
          result.group.add(new THREE.Line(lineGeom, roadMat));
          result.segments++;
          result.points += pts.length;
        }
      } else if (item.tag === 'RNOD') {
        const sub = parseChunks(view, item.data, item.data + item.size);
        const posn = sub.find(c => c.tag === 'POSN');
        if (posn && posn.size >= 24) {
          const o = posn.data;
          const x = f32(o + 4) * 1000;
          const y = f32(o + 20);
          const z = -f32(o + 12) * 1000;
          const dot = new THREE.Mesh(new THREE.SphereGeometry(7, 8, 6), roomMat);
          dot.position.set(x, y, z);
          result.group.add(dot);
          result.rooms++;
        }
      }
    }
  }
  return result;
}
