import {inspectMaterial} from './inspectMaterial.mjs';
// Run from the tools checkout with Node 20+ and Python on PATH.
// Compare the declared subset only. Full quickcheck also runs anatomy checks.
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,writeFileSync,mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {execFileSync,spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {inspect,report} from './inspect.mjs';

const cwd = fileURLToPath(new URL('../',import.meta.url));
const raw = readFileSync(join(cwd,'fixtures/demo/demo_bad_rig.glb'));
const bytes = b => Uint8Array.from(b).buffer;
const python = process.env.PYTHON || 'python';
const opts = {cwd,env:{...process.env,PYTHONUTF8:'1'},encoding:'utf8'};
const rules = JSON.parse(execFileSync(python,['-c',
  'import json; from rigcheck_util import BUDGET_TIERS,BIND_BLOCK_TRI,BONES_MIN; from tools.rig.rig_families import TOO_DOMINANT_PCT; print(json.dumps(dict(tiers=BUDGET_TIERS,block=BIND_BLOCK_TRI,minBones=BONES_MIN,dominant=TOO_DOMINANT_PCT)))'],opts));

function change(fn) {
  const end=20+raw.readUInt32LE(12);
  const json=JSON.parse(raw.subarray(20,end));
  const bin=Buffer.from(raw.subarray(end));
  const extra=fn(json,bin);
  const text=Buffer.from(JSON.stringify(json));
  const padded=Buffer.concat([text,Buffer.alloc((4-text.length%4)%4,32)]);
  const result=Buffer.concat([raw.subarray(0,20),padded,bin,Buffer.isBuffer(extra)?extra:Buffer.alloc(0)]);
  result.writeUInt32LE(json.buffers[0].byteLength,20+padded.length);
  result.writeUInt32LE(result.length,8);
  result.writeUInt32LE(padded.length,12);
  return result;
}
function packGlb(json, bin) {
  const text = Buffer.from(JSON.stringify({asset:{version:'2.0'}, buffers:[{byteLength:bin.length}], ...json}));
  const textPad = Buffer.alloc((4 - text.length % 4) % 4, 32);
  const binPad = Buffer.alloc((4 - bin.length % 4) % 4);
  const jsonLen = text.length + textPad.length;
  const binLen = bin.length + binPad.length;
  const out = Buffer.alloc(12 + 8 + jsonLen + 8 + binLen);
  out.writeUInt32LE(0x46546c67, 0);
  out.writeUInt32LE(2, 4);
  out.writeUInt32LE(out.length, 8);
  out.writeUInt32LE(jsonLen, 12);
  out.writeUInt32LE(0x4e4f534a, 16);
  text.copy(out, 20);
  textPad.copy(out, 20 + text.length);
  const binStart = 20 + jsonLen;
  out.writeUInt32LE(binLen, binStart);
  out.writeUInt32LE(0x004e4942, binStart + 4);
  bin.copy(out, binStart + 8);
  return bytes(out);
}
function triGlb(positions, indices, uvs = null, extra = {}) {
  const chunks = [];
  const bufferViews = [], accessors = [];
  let offset = 0;
  const add = (typed, componentType, type, count, target) => {
    const b = Buffer.from(typed.buffer, typed.byteOffset, typed.byteLength);
    const pad = (4 - offset % 4) % 4;
    if (pad) { chunks.push(Buffer.alloc(pad)); offset += pad; }
    bufferViews.push({buffer:0, byteOffset:offset, byteLength:b.length, ...(target ? {target} : {})});
    chunks.push(b); offset += b.length;
    accessors.push({bufferView:bufferViews.length - 1, componentType, count, type});
    return accessors.length - 1;
  };
  const pos = add(Float32Array.from(positions), 5126, 'VEC3', positions.length / 3, 34962);
  const idx = add(Uint32Array.from(indices), 5125, 'SCALAR', indices.length, 34963);
  const attrs = {POSITION:pos};
  if (uvs) attrs.TEXCOORD_0 = add(Float32Array.from(uvs), 5126, 'VEC2', uvs.length / 2, 34962);
  return packGlb({bufferViews, accessors,
    meshes:[{primitives:[{attributes:attrs, indices:idx, material:0}]}], nodes:[{mesh:0}], ...extra},
    Buffer.concat(chunks));
}
const cases = [
  ['demo',raw,'quest'],
  ['two primitives',change(j=>j.meshes[0].primitives.push(j.meshes[0].primitives[0])),'pc'],
  ['second weights',change((j,bin)=>{
    const a=j.meshes[0].primitives[0].attributes;
    // Second group assigns its mass to joint 1. CLI dominance uses group 0 only.
    const start = j.buffers[0].byteLength;
    const extra = Buffer.alloc(j.accessors[3].count*4,1);
    j.buffers[0].byteLength += extra.length;
    const bv = j.bufferViews.push({buffer:0,byteOffset:start,byteLength:extra.length})-1;
    a.JOINTS_1=j.accessors.push({...j.accessors[3],bufferView:bv})-1;
    a.WEIGHTS_1=a.WEIGHTS_0;
    return extra;
  }),'mobile'],
  ['static',change(j=>{
    delete j.skins;
    const a=j.meshes[0].primitives[0].attributes;
    delete a.WEIGHTS_0; delete a.JOINTS_0;
  }),'prop'],
];
for (const [name,buf,target] of cases) test(name+' vs CLI',()=>{
  const dir=mkdtempSync(join(tmpdir(),'rigcheck-web-'));
  try {
    const file=join(dir,'fixture.glb');
    writeFileSync(file,buf);
    const child=spawnSync(python,['run.py','quickcheck',file,'--target',target,'--out',dir],opts);
    assert.ok([0,1].includes(child.status),child.stderr);
    const cli=JSON.parse(readFileSync(join(dir,'quickcheck.json')));
    const web=report(inspect(bytes(buf)),target,rules,'fixture.glb');
    for (const k of Object.keys(web.budget)) assert.equal(web.budget[k],cli.budget[k],k);
    for (const code of ['UNWEIGHTED_VERTS','WEIGHT_SUM','TOO_DOMINANT']) {
      const filter=fs=>fs.filter(f=>f.code===code).map(({level,where})=>({level,where}));
      assert.deepEqual(filter(web.findings),filter(cli.structure.findings),code);
    }
    if(name==='static') assert.equal(web.weighted,0);
    if(name==='demo') assert.deepEqual(web.findings[0].where.verts,[0,1,2,3,4,5,6,7]);
  } finally { rmSync(dir,{recursive:true,force:true}); }
});
test('rejects truncated, external, sparse and out-of-range inputs',()=>{
  for(const file of [raw.subarray(0,30), change(j=>j.buffers[0].uri='external.bin'),
    change(j=>j.accessors[0].sparse={}),change(j=>j.accessors[0].count=99999999),
    change((j,b)=>b.writeUInt32LE(999999,8+j.bufferViews[2].byteOffset))])
    assert.throws(()=>inspect(bytes(file)));
});

const VRM_BONES = ['hips','spine','head','leftUpperLeg','leftLowerLeg','leftFoot',
  'rightUpperLeg','rightLowerLeg','rightFoot','leftUpperArm','leftLowerArm','leftHand',
  'rightUpperArm','rightLowerArm','rightHand'];
const VRM0_BONES = [...VRM_BONES.slice(0,2),'chest','neck',...VRM_BONES.slice(2)];
const addBones = (j,names=VRM_BONES) => {
  const base = j.nodes.length;
  for (const name of names) j.nodes.push({name});
  return base;
};

test('summarizes VRM 1.0 humanoid, expressions and spring chains',()=>{
  const buf = change(j=>{
    const base = addBones(j);
    const humanBones = Object.fromEntries(VRM_BONES.map((name,i)=>[name,{node:base+i}]));
    j.extensions = {
      VRMC_vrm:{specVersion:'1.0', humanoid:{humanBones},
        expressions:{preset:{happy:{},angry:{}}, custom:{blink:{}}}},
      VRMC_springBone:{springs:[{},{}]},
    };
  });
  const model = inspect(bytes(buf), true);
  assert.equal(model.vrm.version, '1.0');
  assert.equal(model.vrm.humanoid.mapped, 15);
  assert.deepEqual(model.vrm.humanoid.missing, []);
  assert.deepEqual(model.vrm.humanoid.invalid, []);
  assert.equal(model.vrm.expressions, 3);
  assert.equal(model.vrm.springs, 2);
  assert.equal(model.findings.some(f=>f.code.startsWith('VRM_')), false);
  const out = report(model,'quest',rules,'fixture.vrm');
  assert.deepEqual(out.vrm, model.vrm);
  assert.ok(out.skipped.includes('VRM expressions and spring physics'));
});

test('flags missing and out-of-range VRM humanoid bones',()=>{
  const buf = change(j=>{
    j.extensions = {VRMC_vrm:{humanoid:{humanBones:{hips:{node:0},spine:{node:99999}}}}};
  });
  const model = inspect(bytes(buf), true);
  assert.equal(model.vrm.humanoid.mapped, 1);
  assert.equal(model.vrm.humanoid.missing.length, 13);
  assert.deepEqual(model.vrm.humanoid.invalid, ['spine']);
  const missing = model.findings.find(f=>f.code==='VRM_HUMANOID_MISSING');
  const invalid = model.findings.find(f=>f.code==='VRM_HUMANOID_OOR');
  assert.equal(missing.where.count, 13);
  assert.ok(missing.where.bones.includes('head'));
  assert.deepEqual(invalid.where.bones, ['spine']);
});

test('reads VRM 0.x humanoid array, blend shapes and spring groups',()=>{
  const buf = change(j=>{
    const base = addBones(j,VRM0_BONES);
    j.extensions = {VRM:{
      humanoid:{humanBones:VRM0_BONES.map((bone,i)=>({bone,node:base+i}))},
      blendShapeMaster:{blendShapeGroups:[{},{}]},
      secondaryAnimation:{boneGroups:[{}]},
    }};
  });
  const model = inspect(bytes(buf), true);
  assert.equal(model.vrm.version, '0.x');
  assert.equal(model.vrm.humanoid.mapped, 17);
  assert.equal(model.vrm.humanoid.required, 17);
  assert.equal(model.vrm.expressions, 2);
  assert.equal(model.vrm.springs, 1);
  assert.equal(model.findings.some(f=>f.code.startsWith('VRM_')), false);
});

test('requires chest and neck for VRM 0.x humanoid mapping',()=>{
  const buf = change(j=>{
    const base = addBones(j);
    j.extensions = {VRM:{humanoid:{humanBones:VRM_BONES.map((bone,i)=>({bone,node:base+i}))}}};
  });
  const model = inspect(bytes(buf), true);
  assert.equal(model.vrm.humanoid.required, 17);
  assert.deepEqual(model.vrm.humanoid.missing, ['chest','neck']);
  assert.equal(model.findings.find(f=>f.code==='VRM_HUMANOID_MISSING').where.count, 2);
});

test('flags a VRM filename with no VRM extension',()=>{
  const model = inspect(bytes(raw), true);
  assert.equal(model.vrm, undefined);
  assert.ok(model.findings.some(f=>f.code==='VRM_EXT_MISSING'));
});

test('ignores material-only required extensions but rejects geometry compression',()=>{
  const material = change(j=>{ j.extensionsRequired = ['KHR_materials_specular','KHR_texture_basisu']; });
  assert.doesNotThrow(()=>inspect(bytes(material)));
  for (const ext of ['KHR_mesh_quantization','KHR_draco_mesh_compression']) {
    const bad = change(j=>{ j.extensionsRequired = [ext]; });
    assert.throws(()=>inspect(bytes(bad)), /format/);
  }
});

test('checks GLB topology and UV islands without overlap warnings',()=>{
  const buf = triGlb(
    [0,0,0, 1,0,0, 1,1,0, 0,1,0],
    [0,1,2, 0,2,3],
    [0,0, 1,0, 1,1, 0,1]);
  const m = inspect(buf);
  assert.equal(m.topology.boundaryEdges, 4);
  assert.equal(m.topology.nonmanifoldEdges, 0);
  assert.equal(m.topology.degenerate, 0);
  assert.equal(m.uv.present, true);
  assert.equal(m.uv.triangles, 2);
  assert.equal(m.uv.islands, 1);
  assert.equal(m.uv.degenerate, 0);
  assert.equal(m.uv.overlap.verdict, 'NO_OVERLAP');
  assert.equal(m.findings.some(f=>['UV_ABSENT','UV_OVERLAP','UV_DEGENERATE'].includes(f.code)), false);
});

test('flags overlapping GLB UVs, degenerate UVs and degenerate faces',()=>{
  const overlap = inspect(triGlb(
    [0,0,0, 1,0,0, 0,1,0, 2,0,0, 3,0,0, 2,1,0],
    [0,1,2, 3,4,5],
    [0,0, 1,0, 0,1, 0,0, 1,0, 0,1]));
  assert.equal(overlap.uv.overlap.verdict, 'OVERLAP');
  assert.ok(overlap.findings.find(f=>f.code==='UV_OVERLAP').pct > 99);

  const degUv = inspect(triGlb(
    [0,0,0, 1,0,0, 0,1,0], [0,1,2], [0,0, 0,0, 0,0]));
  assert.equal(degUv.uv.degenerate, 1);
  assert.ok(degUv.findings.some(f=>f.code==='UV_DEGENERATE'));

  const degFace = inspect(triGlb(
    [0,0,0, 1,0,0, 2,0,0, 0,1,0], [0,1,2, 0,1,3]));
  assert.equal(degFace.topology.degenerate, 1);
  assert.ok(degFace.findings.some(f=>f.code==='DEGENERATE_FACES'));
});

test('flags non-manifold GLB edges and constant animations',()=>{
  const fan = triGlb(
    [0,0,0, 1,0,0, 0,1,0, 0,-1,0, 0,0,1],
    [0,1,2, 0,1,3, 0,1,4],
    [0,0, 1,0, 0,0.5, 1,0.5, 0.5,1]);
  const fm = inspect(fan);
  assert.equal(fm.topology.nonmanifoldEdges, 1);
  assert.ok(fm.findings.some(f=>f.code==='NONMANIFOLD_EDGES'));

  const anim = change(j=>{
    const times = Buffer.alloc(16);
    [0, 1, 2, 3].forEach((value, i) => times.writeFloatLE(value, i * 4));
    const start = j.buffers[0].byteLength;
    j.buffers[0].byteLength += times.length;
    const bv = j.bufferViews.push({buffer:0, byteOffset:start, byteLength:times.length}) - 1;
    const input = j.accessors.push({bufferView:bv, byteOffset:0, componentType:5126, count:2, type:'SCALAR'}) - 1;
    const inputAlive = j.accessors.push({bufferView:bv, byteOffset:0, componentType:5126, count:4, type:'SCALAR'}) - 1;
    const single = j.accessors.push({...j.accessors[input],count:1}) - 1;
    j.animations = [
      {name:'two', samplers:[{input,output:0}],channels:[{sampler:0,target:{node:0,path:'translation'}}]},
      {name:'dead', samplers:[{input:single, output:0}], channels:[{sampler:0, target:{node:0, path:'rotation'}}]},
      {name:'alive', samplers:[{input:inputAlive, output:0}], channels:[{sampler:0, target:{node:0, path:'rotation'}}]},
    ];
    return times;
  });
  const am = inspect(bytes(anim));
  assert.equal(am.animations.count, 3);
  assert.equal(am.animations.channels, 3);
  assert.equal(am.animations.maxKeys, 4);
  assert.equal(am.animations.duration, 3);
  assert.ok(am.findings.some(f=>f.code==='ANIM_OUTPUT_COUNT'));
  const f = am.findings.find(x=>x.code==='ANIM_CONSTANT');
  assert.equal(f.level, 'FAIL');
  assert.deepEqual(f.where.anims, ['dead']);
});

test('flags extra influences, second weight set, multiple skins and joint palette',()=>{
  const more = change((j,bin)=>{
    const start = j.buffers[0].byteLength;
    const extra = Buffer.alloc(j.accessors[3].count * 16, 0);
    for (let i = 0; i < extra.length; i += 4) extra.writeFloatLE(1.0, i);
    j.buffers[0].byteLength += extra.length;
    const bv = j.bufferViews.push({buffer:0, byteOffset:start, byteLength:extra.length}) - 1;
    const a = j.meshes[0].primitives[0].attributes;
    a.WEIGHTS_1 = j.accessors.push({bufferView:bv, componentType:5126, count:j.accessors[3].count, type:'VEC4'}) - 1;
    a.JOINTS_1 = a.JOINTS_0;
    return extra;
  });
  const mm = inspect(bytes(more));
  assert.ok(mm.maxInfluences > 4);
  assert.ok(mm.findings.some(f=>f.code==='JOINTS_1'));
  const maxInfl = mm.findings.find(f=>f.code==='MAX_INFLUENCES');
  assert.ok(maxInfl && maxInfl.where.count > 0);

  const multi = change(j=>{ j.skins.push({...j.skins[0]}); });
  assert.ok(inspect(bytes(multi)).findings.some(f=>f.code==='MULTI_SKIN_ANATOMY'));

  const palette = change(j=>{
    const base = j.nodes.length;
    for (let i = 0; i < 260; i++) j.nodes.push({name:'j' + i});
    j.skins[0].joints = Array.from({length:260}, (_,i)=>base + i);
  });
  const pm = inspect(bytes(palette));
  assert.equal(pm.joints, 260);
  assert.ok(pm.findings.some(f=>f.code==='JOINT_PALETTE'));
});

function pngBytes(w, h) {
  const out = Buffer.alloc(24);
  Buffer.from([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a]).copy(out, 0);
  out.writeUInt32BE(13, 8);
  out.write('IHDR', 12, 'binary');
  out.writeUInt32BE(w, 16);
  out.writeUInt32BE(h, 20);
  return out;
}
function texturedGlb(image, material, texture = {source: 0}) {
  return change((j, bin) => {
    const start = j.buffers[0].byteLength;
    j.buffers[0].byteLength += image.length;
    const bv = j.bufferViews.push({buffer:0, byteOffset:start, byteLength:image.length}) - 1;
    j.images = [{bufferView:bv}];
    j.textures = [texture];
    j.materials = [material];
    j.meshes[0].primitives[0].material = 0;
    return image;
  });
}

test('reads embedded texture dimensions and PBR slots', () => {
  const image = pngBytes(2, 2);
  const buf = texturedGlb(image, {
    name:'body',
    pbrMetallicRoughness:{
      baseColorTexture:{index:0},
      metallicRoughnessTexture:{index:0},
    },
    normalTexture:{index:0},
    emissiveTexture:{index:0},
    occlusionTexture:{index:0},
  });
  const model = inspect(bytes(buf));
  assert.equal(model.material.images, 1);
  assert.equal(model.material.totalTexels, 4);
  assert.deepEqual(Buffer.from(model.baseColors.get(0)), image);
  assert.ok(!('baseColors' in model.material));
  assert.equal(model.material.potOk, true);
  assert.deepEqual(model.material.slotMissing, {baseColor:0, metalRough:0, normal:0, emissive:0, occlusion:0});
  assert.equal(model.findings.some(f=>f.code.startsWith('TEXTURE_')), false);
});

test('UV0 overlay excludes alternate UV sets and transformed textures', () => {
  for (const ref of [{texCoord:1},{extensions:{KHR_texture_transform:{offset:[0.2,0]}}}]) {
    const glb = texturedGlb(pngBytes(2,2),{pbrMetallicRoughness:{baseColorTexture:{index:0,...ref}}});
    assert.equal(inspect(bytes(glb)).baseColors.size,0);
    const end = 20 + glb.readUInt32LE(12);
    const json = JSON.parse(glb.subarray(20,end));
    const material = inspectMaterial(json,new DataView(bytes(glb)),end+8,json.buffers[0].byteLength);
    assert.equal(material.materialTextureSizes.get(0),null);
  }
});

test('flags external, broken, unknown-size and non-POT textures', () => {
  const external = change(j=>{
    j.images = [{uri:'body.png'}];
    j.textures = [{source:0}];
    j.materials = [{pbrMetallicRoughness:{baseColorTexture:{index:0}, metallicRoughnessTexture:{index:0}}}];
    j.meshes[0].primitives[0].material = 0;
  });
  const em = inspect(bytes(external));
  assert.equal(em.material.externalImages, 1);
  assert.ok(em.findings.some(f=>f.code==='TEXTURE_EXTERNAL'));

  const broken = change(j=>{
    j.images = [{bufferView:999}];
    j.textures = [{source:0}];
    j.materials = [{pbrMetallicRoughness:{baseColorTexture:{index:0}, metallicRoughnessTexture:{index:0}}}];
    j.meshes[0].primitives[0].material = 0;
  });
  const bm = inspect(bytes(broken));
  assert.ok(bm.findings.some(f=>f.code==='IMAGE_SIZE_UNKNOWN'));

  const badRef = change(j=>{
    j.images = [{bufferView:0}];
    j.textures = [{source:99}];
    j.materials = [{pbrMetallicRoughness:{baseColorTexture:{index:0}, metallicRoughnessTexture:{index:0}}}];
    j.meshes[0].primitives[0].material = 0;
  });
  const rm = inspect(bytes(badRef));
  assert.ok(rm.findings.some(f=>f.code==='TEXTURE_REF_BROKEN'));

  const nonPot = texturedGlb(pngBytes(3, 2), {
    pbrMetallicRoughness:{baseColorTexture:{index:0}, metallicRoughnessTexture:{index:0}},
  });
  assert.ok(inspect(bytes(nonPot)).findings.some(f=>f.code==='TEXTURE_NON_POT'));
});
