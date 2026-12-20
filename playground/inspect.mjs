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
  let allocated = 0;
  function array(id, kind, allowed, count) {
    const a = json.accessors[id];
    check(uint(id) && a && !a.sparse && uint(a.bufferView) && a.type === kind &&
      allowed.includes(a.componentType), 'format');
    if (a.normalized) check(kind === 'VEC4' && [5121,5123].includes(a.componentType));
    const v = json.bufferViews[a.bufferView];
    check(v.buffer === 0 && !v.extensions?.EXT_meshopt_compression, 'format');
    const [get, bytes, scale] = formats[a.componentType];
    const width = {SCALAR:1, VEC3:3, VEC4:4}[kind];
    const step = v.byteStride ?? width * bytes;
    const base = v.byteOffset ?? 0, offset = a.byteOffset ?? 0;
    check(uint(base) && uint(offset) && uint(step) && step >= width * bytes &&
      uint(v.byteLength) && base + v.byteLength <= json.buffers[0].byteLength &&
      uint(a.count) && a.count > 0 && (count === undefined || a.count === count) &&
      offset + (a.count - 1) * step + width * bytes <= v.byteLength);
    allocated += a.count * width;
    check(allocated <= 26000000, 'size');
    const out = kind === 'SCALAR' ? new Uint32Array(a.count) : new Float32Array(a.count * width);
    for (let i = 0, k = 0; i < a.count; i++) {
      for (let j = 0; j < width; j++) {
        const n = data[get](start + base + offset + i * step + j * bytes, true);
        check(Number.isFinite(n));
        out[k++] = a.normalized ? n / scale : n;
      }
    }
    return out;
  }

  const parts = [], findings = [], mass = new Map();
  let vertices = 0, tri = 0, weighted = 0, maxJoint = -1;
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
    parts.push({mesh, position, indices, base:vertices});
    tri += corners / 3;
    const has = key => Object.hasOwn(attr, key);
    check(!Object.keys(attr).some(k => /^(WEIGHTS|JOINTS)_/.test(k) && !/_[01]$/.test(k)), 'format');
    if (has('WEIGHTS_0') || has('JOINTS_0')) {
      if (!skins.length) flags.add('RIG_NO_SKIN');
      if (!has('WEIGHTS_0')) flags.add('RIG_NO_WEIGHTS');
      if (!has('JOINTS_0')) flags.add('RIG_NO_JOINTS');
    }
    check(has('WEIGHTS_1') === has('JOINTS_1') && (!has('WEIGHTS_1') || has('WEIGHTS_0')));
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
        let sum = 0;
        for (const {weights, ids, primary} of sets) for (let j = i*4; j < i*4+4; j++) {
          const w = weights[j];
          check(w >= 0);
          sum += w;
          if (!ids) continue;
          maxJoint = Math.max(maxJoint, ids[j]);
          if (primary && w > 1e-5 && skins.length === 1 && ids[j] < joints) {
            const name = nodes[skins[0].joints[ids[j]]].name ?? '#' + ids[j];
            check(typeof name === 'string');
            mass.set(name, (mass.get(name) || 0) + w);
          }
        }
        if (sum < 1e-6) zero.push(vertices+i);
        if (Math.abs(sum-1) > 0.01) sums.push(vertices+i);
      }
    }
    vertices += count;
  }
  check(vertices > 0);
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
  const total = [...mass.values()].reduce((a,b)=>a+b,0);
  const shares = [...mass].map(([name,w]) => ({name,pct:100*w/total})).sort((a,b)=>b.pct-a.pct);
  return {parts, nodes, vertices, tri, joints, findings, weighted, shares,
    multiple:skins.length > 1, unindexed:parts.some(p=>!p.indices), ...(vrm ? {vrm} : {})};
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
  const skipped = ['deformation', 'animation', 'UV', 'anatomy', 'materials'];
  if (weighted < vertices) skipped.push('weights on ' + (vertices-weighted) + ' vertices without WEIGHTS_0');
  if (multiple) skipped.push('per-skin mapping and dominance');
  if (multiple) skipped.push('joint index checks per skin');
  if (unindexed) skipped.push('CLI triangle parity for non-indexed geometry');
  if (model.vrm) skipped.push('VRM expressions and spring physics');
  return {tool:'rigcheck-playground', scope:'partial', model:name, target, vertices, weighted, budget, findings, skipped,
    ...(model.vrm ? {vrm:model.vrm} : {})};
}
