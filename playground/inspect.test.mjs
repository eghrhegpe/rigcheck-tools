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
