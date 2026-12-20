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
  'import json; from rigcheck_util import BUDGET_TIERS,BIND_BLOCK_TRI,BONES_MIN; from rig.rig_families import TOO_DOMINANT_PCT; print(json.dumps(dict(tiers=BUDGET_TIERS,block=BIND_BLOCK_TRI,minBones=BONES_MIN,dominant=TOO_DOMINANT_PCT)))'],opts));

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
