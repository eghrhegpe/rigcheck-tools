import {selfIntersectionStats} from './inspectSelfint.mjs';
import {topologyStats, createUvAnalyzer, UV_DEGENERATE_WARN, MAX_UV_OVERLAP,
  markCrossings, VERT_WARN, INFLUENCE_WARN, JOINT_PALETTE_WARN} from './inspectMesh.mjs';
import {inspectMaterial, materialFindings} from './inspectMaterial.mjs';

// Read the original accessors. A renderer may normalize skin weights on import.
export const maxBytes = 96 * 1024 * 1024;
function check(ok, code = 'invalid') {
  if (!ok) throw new Error(code);
}
const uint = n => Number.isSafeInteger(n) && n >= 0;
const formats = {
  5121: ['getUint8', 1, 255], 5123: ['getUint16', 2, 65535],
  5125: ['getUint32', 4, 4294967295], 5126: ['getFloat32', 4, 1],
};
// 只影响材质、贴图或灯光，不改变网格 accessor 布局；压缩几何仍拒绝。
const passExtensions = new Set([
  'KHR_materials_unlit', 'KHR_materials_specular', 'KHR_materials_ior',
  'KHR_materials_emissive_strength', 'KHR_materials_clearcoat', 'KHR_materials_sheen',
  'KHR_materials_transmission', 'KHR_materials_volume', 'KHR_materials_iridescence',
  'KHR_materials_anisotropy', 'KHR_materials_dispersion', 'KHR_materials_variants',
  'KHR_materials_pbrSpecularGlossiness', 'KHR_materials_mtoon',
  'KHR_texture_transform', 'KHR_texture_basisu', 'EXT_texture_webp',
  'KHR_lights_punctual', 'KHR_xmp_json_ld',
  'VRM', 'VRMC_vrm', 'VRMC_vrm_animation', 'VRMC_springBone',
  'VRMC_node_constraint', 'VRMC_materials_mtoon',
]);
// 与 vrm/vrm_inject.py REQUIRED_BONES 同源：1.0 必需 15 根，0.x 另需 chest / neck。
const VRM1_REQUIRED = [
  'hips', 'spine', 'head',
  'leftUpperLeg', 'leftLowerLeg', 'leftFoot',
  'rightUpperLeg', 'rightLowerLeg', 'rightFoot',
  'leftUpperArm', 'leftLowerArm', 'leftHand',
  'rightUpperArm', 'rightLowerArm', 'rightHand',
];
const VRM0_REQUIRED = [
  'hips', 'spine', 'chest', 'neck', 'head',
  'leftUpperLeg', 'leftLowerLeg', 'leftFoot',
  'rightUpperLeg', 'rightLowerLeg', 'rightFoot',
  'leftUpperArm', 'leftLowerArm', 'leftHand',
  'rightUpperArm', 'rightLowerArm', 'rightHand',
];
const objectSize = x => x && typeof x === 'object' ? Object.keys(x).length : 0;
const arraySize = x => Array.isArray(x) ? x.length : 0;
const IDENTITY = [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1];

function matMul(a, b) {
  const out = new Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
    let s = 0;
    for (let k = 0; k < 4; k++) s += a[k * 4 + r] * b[c * 4 + k];
    out[c * 4 + r] = s;
  }
  return out;
}

function localMatrix(n) {
  if (n.matrix) {
    check(Array.isArray(n.matrix) && n.matrix.length === 16 && n.matrix.every(Number.isFinite), 'format');
    return n.matrix.slice();
  }
  const t = n.translation || [0,0,0], r = n.rotation || [0,0,0,1], s = n.scale || [1,1,1];
  check(t.length === 3 && t.every(Number.isFinite) && r.length === 4 && r.every(Number.isFinite) &&
    s.length === 3 && s.every(Number.isFinite), 'format');
  const [x,y,z,w] = r, [sx,sy,sz] = s, [tx,ty,tz] = t;
  const xx = x*x, yy = y*y, zz = z*z, xy = x*y, xz = x*z, yz = y*z, wx = w*x, wy = w*y, wz = w*z;
  return [
    (1-2*(yy+zz))*sx, 2*(xy+wz)*sx, 2*(xz-wy)*sx, 0,
    2*(xy-wz)*sy, (1-2*(xx+zz))*sy, 2*(yz+wx)*sy, 0,
    2*(xz+wy)*sz, 2*(yz-wx)*sz, (1-2*(xx+yy))*sz, 0,
    tx, ty, tz, 1,
  ];
}

function nodeWorld(json) {
  const nodes = json.nodes || [];
  const parent = new Int16Array(nodes.length).fill(-1);
  for (let i = 0; i < nodes.length; i++) for (const c of nodes[i].children || [])
    if (uint(c) && c < nodes.length) parent[c] = i;
  const cache = new Map();
  function world(i, depth = 0) {
    check(depth <= 128, 'format');
    if (cache.has(i)) return cache.get(i);
    const m = parent[i] >= 0 ? matMul(world(parent[i], depth + 1), localMatrix(nodes[i])) : localMatrix(nodes[i]);
    cache.set(i, m);
    return m;
  }
  return i => i >= 0 && i < nodes.length ? world(i) : IDENTITY;
}

function inspectVrm(json, nodes) {
  const ext = json.extensions || {};
  const v1 = ext.VRMC_vrm, v0 = ext.VRM;
  if (!v1 && !v0) return null;
  const raw = v1 || v0, bones = new Map();
  if (v1) {
    for (const [name, slot] of Object.entries(v1.humanoid?.humanBones || {})) bones.set(name, slot?.node);
  } else {
    for (const slot of Array.isArray(v0.humanoid?.humanBones) ? v0.humanoid.humanBones : [])
      if (slot && typeof slot.bone === 'string') bones.set(slot.bone, slot.node);
  }
  const invalid = [];
  let mapped = 0;
  for (const [name, node] of bones) {
    if (uint(node) && node < nodes.length) mapped++;
    else invalid.push(name);
  }
  const required = v1 ? VRM1_REQUIRED : VRM0_REQUIRED;
  const missing = required.filter(name => !bones.has(name));
  return {
    version: v1 ? String(v1.specVersion || '1.0') : '0.x',
    humanoid: {mapped, required: required.length, missing, invalid},
    expressions: v1 ? objectSize(v1.expressions?.preset) + objectSize(v1.expressions?.custom)
      : arraySize(v0.blendShapeMaster?.blendShapeGroups),
    springs: v1 ? arraySize(ext.VRMC_springBone?.springs) : arraySize(v0.secondaryAnimation?.boneGroups),
  };
}

export function inspect(buffer, expectVrm = false) {
  check(buffer.byteLength <= maxBytes, 'size');
  const data = new DataView(buffer);
  const u32 = offset => data.getUint32(offset, true);
  check(data.byteLength >= 28 && u32(0) === 0x46546c67 && u32(4) === 2 &&
    u32(8) === data.byteLength && u32(16) === 0x4e4f534a);
  const end = 20 + u32(12);
  check(end + 8 <= data.byteLength && end % 4 === 0 && u32(end + 4) === 0x004e4942);
  const json = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 20, end - 20)));
  const start = end + 8;
  check(json.asset.version === '2.0' && json.buffers.length === 1 && !json.buffers[0].uri, 'format');
  check(start + u32(end) === data.byteLength && json.buffers[0].byteLength <= u32(end));
  // VRM 0/1 扩展只描述元数据/材质/弹簧骨，不改网格 accessor 布局，按 GLB 容器同样读取。
  check(!json.extensionsRequired?.some(x => !passExtensions.has(x)), 'format');
  const {nodes = [], skins = [], meshes = []} = json;
  check(meshes.length > 0, 'format');
  check(meshes.length <= 2048 && nodes.length <= 20000, 'size');
  const vrm = inspectVrm(json, nodes);
  const validNode = n => uint(n) && n < nodes.length;
  for (const skin of skins) check(skin.joints.every(validNode));
  const joints = skins.reduce((n, s) => n + s.joints.length, 0);
  let allocated = 0, animationValues = 0;
  function array(id, kind, allowed, count, opts = {}) {
    const a = json.accessors[id];
    check(uint(id) && a && !a.sparse && uint(a.bufferView) && a.type === kind &&
      allowed.includes(a.componentType), 'format');
    if (a.normalized) check((kind === 'VEC4' || kind === 'VEC2') && [5121,5123].includes(a.componentType));
    const v = json.bufferViews[a.bufferView];
    check(v.buffer === 0 && !v.extensions?.EXT_meshopt_compression, 'format');
    const [get, bytes, scale] = formats[a.componentType];
    const width = {SCALAR:1, VEC2:2, VEC3:3, VEC4:4}[kind];
    const step = v.byteStride ?? width * bytes;
    const base = v.byteOffset ?? 0, offset = a.byteOffset ?? 0;
    check(uint(base) && uint(offset) && uint(step) && step >= width * bytes &&
      uint(v.byteLength) && base + v.byteLength <= json.buffers[0].byteLength &&
      uint(a.count) && a.count > 0 && (count === undefined || a.count === count) &&
      offset + (a.count - 1) * step + width * bytes <= v.byteLength);
    if (opts.countAlloc === false) {
      animationValues += a.count * width;
      check(animationValues <= 26000000, "size");
    } else {
      allocated += a.count * width;
      check(allocated <= 26000000, 'size');
    }
    const out = kind === 'SCALAR' && !opts.float ? new Uint32Array(a.count) : new Float32Array(a.count * width);
    for (let i = 0, k = 0; i < a.count; i++) {
      for (let j = 0; j < width; j++) {
        const n = data[get](start + base + offset + i * step + j * bytes, true);
        check(Number.isFinite(n));
        out[k++] = a.normalized ? n / scale : n;
      }
    }
    return out;
  }

  function inspectAnimations() {
    const anims = json.animations || [];
    if (!anims.length) return {summary:null, findings:[]};
    const invalidTargets = [], badTimes = [], badOutputs = [], badQuats = [], warnQuats = [], dead = [];
    let count = 0, channels = 0, maxKeys = 0, minTime = Infinity, maxTime = -Infinity;
    const pushUnique = (list, x) => { if (!list.includes(x)) list.push(x); };
    for (const [ai, a] of anims.entries()) {
      const name = typeof a.name === 'string' && a.name ? a.name : '#' + ai;
      let localMax = 0;
      for (const [ci, ch] of (a.channels || []).entries()) {
        channels++;
        const target = ch.target || {}, path = target.path;
        const label = `${name}#${ci}`;
        if (path === 'pointer') continue;
        if (!['translation', 'rotation', 'scale', 'weights'].includes(path) ||
          !uint(target.node) || target.node >= nodes.length ||
          !uint(ch.sampler) || !a.samplers?.[ch.sampler]) {
          invalidTargets.push(label);
          continue;
        }
        const sampler = a.samplers[ch.sampler];
        let times = null, values = null;
        try { times = array(sampler.input, 'SCALAR', [5126], undefined, {float:true, countAlloc:false}); }
        catch { invalidTargets.push(label); continue; }
        for (let i = 1; i < times.length; i++) if (!(times[i] > times[i - 1])) { pushUnique(badTimes, label); break; }
        if (times.length) {
          localMax = Math.max(localMax, times.length);
          minTime = Math.min(minTime, times[0]);
          maxTime = Math.max(maxTime, times[times.length - 1]);
        }
        if (path === 'weights') continue;
        const width = path === 'rotation' ? 4 : 3;
        const kind = path === 'rotation' ? 'VEC4' : 'VEC3';
        const rows = sampler.interpolation === 'CUBICSPLINE' ? 3 : 1;
        try { values = array(sampler.output, kind, [5126], times.length * rows, {countAlloc:false}); }
        catch { pushUnique(badOutputs, label); continue; }
        if (path === 'rotation') {
          for (let key = 0; key < times.length; key++) {
            const offset = ((sampler.interpolation === 'CUBICSPLINE' ? 1 : 0) + key * rows) * width;
            const norm = Math.hypot(values[offset], values[offset + 1], values[offset + 2], values[offset + 3]);
            if (!(norm > 1e-6)) { pushUnique(badQuats, label); break; }
            if (Math.abs(norm - 1) > 0.01) { pushUnique(warnQuats, label); break; }
          }
        }
      }
      count++;
      if (localMax > maxKeys) maxKeys = localMax;
      if (localMax && localMax === 1) dead.push(name);
    }
    const findings = [];
    const add = (code, level, list) => {
      if (list.length) findings.push({code, level, where:{count:list.length, anims:list.slice(0,64)}});
    };
    add('ANIM_TARGET_INVALID', 'FAIL', invalidTargets);
    add('ANIM_TIMES', 'FAIL', badTimes);
    add('ANIM_OUTPUT_COUNT', 'FAIL', badOutputs);
    add('ANIM_QUAT_ZERO', 'FAIL', badQuats);
    add('ANIM_QUAT_NORM', 'WARN', warnQuats);
    add('ANIM_CONSTANT', 'FAIL', dead);
    return {
      summary: {count, channels, maxKeys,
        duration: Number.isFinite(minTime) && Number.isFinite(maxTime) ? maxTime - minTime : 0,
        invalidTargets: invalidTargets.length, badTimes: badTimes.length,
        badOutputs: badOutputs.length, badQuats: badQuats.length, warnQuats: warnQuats.length},
      findings,
    };
  }

  const parts = [], findings = [], mass = new Map();
  let vertices = 0, tri = 0, weighted = 0, maxJoint = -1;
  let maxInfluences = 0, overInflCount = 0, hasWeights1 = false;
  const overInflVerts = [];
  const worldOf = nodeWorld(json);
  const meshNode = new Map();
  for (let i = 0; i < nodes.length; i++) {
    const mi = nodes[i].mesh;
    if (uint(mi) && mi < meshes.length && !meshNode.has(mi)) meshNode.set(mi, i);
  }
  const materialInfo = inspectMaterial(json, data, start, json.buffers[0].byteLength);
  const uvAnalyzer = createUvAnalyzer({maxOverlap:MAX_UV_OVERLAP, texSizes:materialInfo.materialTextureSizes});
  const {baseColors, materialTextureSizes, ...material} = materialInfo;
  const uvLayers = [];
  const zero = [], sums = [];
  const fail = (code, where) => findings.push({code, level:'FAIL', where});
  const flags = new Set();
  for (const [mesh, m] of meshes.entries()) for (const p of m.primitives) {
    check(parts.length < 2048, 'size');
    check((p.mode ?? 4) === 4 && !p.extensions?.KHR_draco_mesh_compression, 'format');
    const attr = p.attributes;
    const position = array(attr.POSITION, 'VEC3', [5126]);
    const count = position.length / 3;
    const indices = p.indices === undefined ? null : array(p.indices, 'SCALAR', [5121,5123,5125]);
    const corners = indices?.length ?? count;
    check(corners % 3 === 0 && !indices?.some(i => i >= count));
    const wm = worldOf(meshNode.has(mesh) ? meshNode.get(mesh) : -1);
    parts.push({mesh, position, indices, base:vertices, matrix:wm});
    tri += corners / 3;
    const has = key => Object.hasOwn(attr, key);
    let uv = null;
    if (has('TEXCOORD_0')) {
      uv = array(attr.TEXCOORD_0, 'VEC2', [5126,5121,5123], count);
      const acc = json.accessors[attr.TEXCOORD_0];
      if (acc.componentType !== 5126) check(acc.normalized === true, 'format');
    }
    if (uv) {
      const m0=wm[0], m1=wm[1], m2=wm[2], m4=wm[4], m5=wm[5], m6=wm[6],
            m8=wm[8], m9=wm[9], m10=wm[10], m12=wm[12], m13=wm[13], m14=wm[14];
      const material = uint(p.material) ? p.material : -1;
      parts.at(-1).uvLayer = {material,uv,indices,faceIds:[]};
      uvLayers.push(parts.at(-1).uvLayer);
      for (let t = 0; t < corners / 3; t++) {
        const a = indices ? indices[t*3] : t*3;
        const b = indices ? indices[t*3+1] : t*3+1;
        const c = indices ? indices[t*3+2] : t*3+2;
        const ax = position[a*3], ay = position[a*3+1], az = position[a*3+2];
        const bx = position[b*3], by = position[b*3+1], bz = position[b*3+2];
        const cx = position[c*3], cy = position[c*3+1], cz = position[c*3+2];
        const face = {material, id:tri - corners/3 + t, verts:[vertices+a, vertices+b, vertices+c]};
        parts.at(-1).uvLayer.faceIds.push(face.id);
        uvAnalyzer.add(
          uv[a*2], uv[a*2+1], uv[b*2], uv[b*2+1], uv[c*2], uv[c*2+1],
          m0*ax+m4*ay+m8*az+m12, m1*ax+m5*ay+m9*az+m13, m2*ax+m6*ay+m10*az+m14,
          m0*bx+m4*by+m8*bz+m12, m1*bx+m5*by+m9*bz+m13, m2*bx+m6*by+m10*bz+m14,
          m0*cx+m4*cy+m8*cz+m12, m1*cx+m5*cy+m9*cz+m13, m2*cx+m6*cy+m10*cz+m14,
          material, face);
      }
    }
    check(!Object.keys(attr).some(k => /^(WEIGHTS|JOINTS)_/.test(k) && !/_[01]$/.test(k)), 'format');
    if (has('WEIGHTS_0') || has('JOINTS_0')) {
      if (!skins.length) flags.add('RIG_NO_SKIN');
      if (!has('WEIGHTS_0')) flags.add('RIG_NO_WEIGHTS');
      if (!has('JOINTS_0')) flags.add('RIG_NO_JOINTS');
    }
    check(has('WEIGHTS_1') === has('JOINTS_1') && (!has('WEIGHTS_1') || has('WEIGHTS_0')));
    if (has('WEIGHTS_1')) hasWeights1 = true;
    if (has('WEIGHTS_0')) {
      const sets = [];
      for (const n of [0, 1]) if (has('WEIGHTS_' + n)) {
        const wId = attr['WEIGHTS_' + n], jId = attr['JOINTS_' + n];
        const weights = array(wId, 'VEC4', [5126,5121,5123], count);
        const ids = jId === undefined ? null : array(jId, 'VEC4', [5121,5123], count);
        check(json.accessors[wId].componentType === 5126 || json.accessors[wId].normalized);
        if (ids) check(!json.accessors[jId].normalized);
        sets.push({weights, ids, primary:n === 0});
      }
      weighted += count;
      for (let i = 0; i < count; i++) {
        let sum = 0, influences = 0;
        for (const {weights, ids, primary} of sets) for (let j = i*4; j < i*4+4; j++) {
          const w = weights[j];
          check(w >= 0);
          sum += w;
          if (w > 1e-6) influences++;
          if (!ids) continue;
          maxJoint = Math.max(maxJoint, ids[j]);
          if (primary && w > 1e-5 && skins.length === 1 && ids[j] < joints) {
            const name = nodes[skins[0].joints[ids[j]]].name ?? '#' + ids[j];
            check(typeof name === 'string');
            mass.set(name, (mass.get(name) || 0) + w);
          }
        }
        if (influences > maxInfluences) maxInfluences = influences;
        if (influences > INFLUENCE_WARN) {
          overInflCount++;
          if (overInflVerts.length < 64) overInflVerts.push(vertices + i);
        }
        if (sum < 1e-6) zero.push(vertices+i);
        if (Math.abs(sum-1) > 0.01) sums.push(vertices+i);
      }
    }
    vertices += count;
  }
  check(vertices > 0);
  const topology = topologyStats(parts);
  const uv = uvAnalyzer.finish(tri);
  const anim = inspectAnimations();
  const animations = anim.summary;
  if (skins.length && !joints) flags.add('RIG_EMPTY_SKIN');
  for (const code of flags) fail(code);
  if (expectVrm && !vrm) fail('VRM_EXT_MISSING');
  if (vrm?.humanoid.missing.length)
    fail('VRM_HUMANOID_MISSING', {count:vrm.humanoid.missing.length, bones:vrm.humanoid.missing});
  if (vrm?.humanoid.invalid.length)
    fail('VRM_HUMANOID_OOR', {count:vrm.humanoid.invalid.length, bones:vrm.humanoid.invalid});
  if (skins.length && maxJoint >= joints) fail('JOINT_INDEX_OOR', {joint:maxJoint});
  if (zero.length) fail('UNWEIGHTED_VERTS', {count:zero.length, verts:zero.slice(0,64)});
  if (sums.length) fail('WEIGHT_SUM', {count:sums.length, rows:sums.slice(0,64)});
  const warn = (code, extra = {}) => findings.push({code, level:'WARN', ...extra});
  if (hasWeights1) warn('JOINTS_1');
  if (overInflCount) warn('MAX_INFLUENCES', {where:{count:overInflCount, verts:overInflVerts}});
  if (skins.length > 1) warn('MULTI_SKIN_ANATOMY', {where:{count:skins.length}});
  if (joints > JOINT_PALETTE_WARN) warn('JOINT_PALETTE', {where:{count:joints}});
  findings.push(...anim.findings);
  findings.push(...materialFindings(material, {hasTextures:material.textures > 0}));
  if (topology.degenerate) warn('DEGENERATE_FACES', {where:{count:topology.degenerate, verts:topology.degenerateVerts}});
  if (topology.nonmanifoldEdges) warn('NONMANIFOLD_EDGES', {where:{count:topology.nonmanifoldEdges, verts:topology.nonmanifoldVerts}});
  if (!uv.triangles) findings.push({code:'UV_ABSENT', level:'INFO'});
  else {
    if (uv.degenerate && uv.degenerateRatio > UV_DEGENERATE_WARN)
      warn('UV_DEGENERATE', {where:{count:uv.degenerate}});
    if (uv.overlap?.verdict === 'OVERLAP')
      warn('UV_OVERLAP', {pct:uv.overlap.areaFrac * 100, where:{tris:uv.overlap.overlappedTris}});
    const q = uv.quality;
    if (q?.outCanvas) warn('UV_OUT_OF_CANVAS', {where:{count:q.outCanvas}});
    if (q?.needle) {
      const major = q.areaFrac.needle > 0.001 || q.needle > 100;
      findings.push({code:'UV_NEEDLE', level:major ? 'WARN' : 'INFO', where:{count:q.needle}});
    }
    if (q?.distorted && q.areaFrac.distorted > 0.001) {
      const major = q.areaFrac.distorted > 0.01;
      findings.push({code:'UV_DISTORTED', level:major ? 'WARN' : 'INFO',
        pct:q.areaFrac.distorted * 100, where:{count:q.distorted}});
    }
    if (q?.flipped) findings.push({code:'UV_FLIPPED', level:'INFO', where:{count:q.flipped}});
    const texel = uv.texel;
    if (texel?.islands?.blurred) {
      const major = texel.islands.blurAreaPct >= 0.5 || (texel.islands.worstMajor ?? 0) < 500;
      if (major) warn('UV_TEXEL_BLUR_MAJOR', {where:{count:texel.islands.blurred}});
      else findings.push({code:'UV_TEXEL_BLUR_MINOR', level:'INFO', where:{count:texel.islands.blurred}});
    }
    if (texel?.spreadX > 3) findings.push({code:'UV_TEXEL_SPREAD', level:'INFO', where:{count:texel.spreadX}});
  }
  if (vertices > VERT_WARN) findings.push({code:'VERT_BUDGET', level:'INFO', where:{count:vertices}});
  const total = [...mass.values()].reduce((a,b)=>a+b,0);
  const shares = [...mass].map(([name,w]) => ({name,pct:100*w/total})).sort((a,b)=>b.pct-a.pct);
  const selfIntersection = selfIntersectionStats(parts);
  markCrossings(uvAnalyzer, selfIntersection.samples);
  if (selfIntersection.pairs) findings.push({code:'SELFINT_CROSSING',level:'INFO',where:{count:selfIntersection.pairs}});
  return {baseColors, uvLayers, uvScales:uvAnalyzer.scales, uvHeat:uvAnalyzer.heat, uvSamples:uvAnalyzer.samples, selfIntersection, parts, nodes, vertices, tri, joints, findings, weighted, shares,
    multiple:skins.length > 1, unindexed:parts.some(p=>!p.indices), topology, uv, maxInfluences,
    material, ...(animations ? {animations} : {}), ...(vrm ? {vrm} : {})};
}

export function report(model, target, rules, name) {
  const {tri, joints, vertices, weighted, shares, multiple, unindexed} = model;
  const {tri:limit, bones} = rules.tiers[target];
  const findings = model.findings.slice();
  for (const {name:bone, pct} of shares) if (pct > rules.dominant)
    findings.push({code:'TOO_DOMINANT', level:'WARN', where:{bones:[bone]}, pct});
  const budget = {tri, tri_limit:limit, bones:joints, bones_limit:bones,
    verdict:tri > rules.block ? 'BLOCKED' : tri > limit ? 'WARN' : 'OK',
    bones_verdict:bones && joints > bones ? 'WARN' : joints && joints < rules.minBones ? 'INFO' : 'OK'};
  const skipped = ['deformation', 'poses', 'anatomy', 'material appearance', 'clearance', 'coplanar intersections', 'animation playback'];
  if (!model.uv?.texel) skipped.push('UV texel density');
  if (!model.material) skipped.push('material structure');
  if (model.selfIntersection?.skipped) skipped.push('self-intersection: ' + model.selfIntersection.reason);
  if (!model.uv?.triangles) skipped.push('UV structure (no UV coordinates)');
  if (model.uv?.overlapSkipped) skipped.push('UV overlap above ' + MAX_UV_OVERLAP + ' triangles');
  if (model.material?.externalImages) skipped.push('external texture bytes');
  if (model.material?.unknownSizeImages) skipped.push('unknown image sizes');
  if (model.animations?.invalidTargets || model.animations?.badOutputs) skipped.push('unparseable animation channels');
  if (weighted < vertices) skipped.push('weights on ' + (vertices-weighted) + ' vertices without WEIGHTS_0');
  if (multiple) skipped.push('per-skin mapping and dominance');
  if (multiple) skipped.push('joint index checks per skin');
  if (unindexed) skipped.push('CLI triangle parity for non-indexed geometry');
  if (model.vrm) skipped.push('VRM expressions and spring physics');
  return {tool:'rigcheck-playground', scope:'partial', model:name, target, vertices, weighted, budget, findings, skipped, selfIntersection:model.selfIntersection,
    ...(model.topology ? {topology:model.topology} : {}), ...(model.uv ? {uv:model.uv} : {}),
    ...(model.material ? {material:model.material} : {}),
    ...(model.animations ? {animations:model.animations} : {}), ...(model.vrm ? {vrm:model.vrm} : {})};
}
