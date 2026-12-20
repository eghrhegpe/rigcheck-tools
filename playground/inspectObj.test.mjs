import test from 'node:test';
import assert from 'node:assert/strict';
import {inspectObjText} from './inspectObj.mjs';
import {createUvAnalyzer as islandAnalyzer, pickUvFace, uvProjection as fitIsland} from './inspectMesh.mjs';

test('parses triangle and quad faces with 1-based indices', () => {
  const m = inspectObjText('v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1 2 3 4\n');
  assert.equal(m.vertices, 4);
  assert.equal(m.tri, 2);
  assert.deepEqual([...m.parts[0].indices], [0, 1, 2, 0, 2, 3]);
  assert.equal(m.joints, 0);
});

test('supports negative indices within the face', () => {
  const m = inspectObjText('v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\nf -1 -2 -3\n');
  assert.equal(m.tri, 2);
  assert.deepEqual([...m.parts[0].indices], [0, 1, 2, 2, 1, 0]);
});

test('rejects empty or malformed OBJ', () => {
  assert.throws(() => inspectObjText('# only a comment\n'), /format/);
  assert.throws(() => inspectObjText('v 0 0 0\nf 1 2 3\n'), /format/);
  assert.throws(() => inspectObjText('v 0 0 0\nv 1 0 0\nv 0 1 0\nv 9 9 0\nf 1 2 99\n'), /format/);
});

test('accepts slashed face corners and counts vt/vn', () => {
  const src = 'v 0 0 0\r\nv 1 0 0\r\nv 0 1 0\r\nvt 0 0\r\nvt 1 0\r\nvt 0 1\r\nvn 0 0 1\r\n' +
    'f 1/1/1 2/2/1 3/3/1\r\nf 1/1 2/2 3/3\r\nf 1//1 2//1 3//1\r\n';
  const m = inspectObjText(src);
  assert.equal(m.tri, 3);
  assert.equal(m.uvs, 3);
  assert.equal(m.normals, 1);
  assert.deepEqual([...m.parts[0].indices], [0, 1, 2, 0, 1, 2, 0, 1, 2]);
});

test('counts vertex data lines even without faces using them', () => {
  const m = inspectObjText('v 0 0 0\nvt 0 0\nvt 1 0\nvn 0 0 1\nv 1 0 0\nv 0 1 0\nf 1 2 3\n');
  assert.equal(m.uvs, 2);
  assert.equal(m.normals, 1);
  assert.equal(m.tri, 1);
});

test('accepts tab-separated records and rejects non-integer face indices', () => {
  const m = inspectObjText('v\t0\t0\t0\nv\t1\t0\t0\nv\t0\t1\t0\nvt\t0\t0\nvn\t0\t0\t1\nf\t1/1/1\t2/1/1\t3/1/1\n');
  assert.equal(m.tri, 1);
  assert.equal(m.uvs, 1);
  assert.equal(m.normals, 1);
  assert.throws(() => inspectObjText('v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1.5 2 3\n'), /format/);
  assert.throws(() => inspectObjText('v 0 0 0\nv 1 0 0\nv 0 1 0\nvt\nf 1 2 3\n'), /format/);
  assert.throws(() => inspectObjText('v 0 0 0\nv 1 0 0\nv 0 1 0\nvn 0 1\nf 1 2 3\n'), /format/);
});

test('checks OBJ topology and vt UV islands', () => {
  const m = inspectObjText(
    'v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n' +
    'vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n' +
    'f 1/1 2/2 3/3\nf 1/1 3/3 4/4\n');
  assert.equal(m.topology.boundaryEdges, 4);
  assert.equal(m.topology.nonmanifoldEdges, 0);
  assert.equal(m.topology.degenerate, 0);
  assert.equal(m.uv.present, true);
  assert.equal(m.uv.triangles, 2);
  assert.equal(m.uv.islands, 1);
  assert.deepEqual([...m.uvLayers[0].faceIds],[0,1]);
  assert.equal(m.uv.overlap.verdict, 'NO_OVERLAP');
  assert.equal(m.findings.some(f => ['UV_ABSENT','UV_OVERLAP','UV_DEGENERATE'].includes(f.code)), false);
});

test('flags overlapping OBJ UVs, non-manifold edges and missing UVs', () => {
  const overlap = inspectObjText(
    'v 0 0 0\nv 1 0 0\nv 0 1 0\nv 2 0 0\nv 3 0 0\nv 2 1 0\n' +
    'vt 0 0\nvt 1 0\nvt 0 1\n' +
    'f 1/1 2/2 3/3\nf 4/1 5/2 6/3\n');
  assert.equal(overlap.uv.overlap.verdict, 'OVERLAP');
  assert.deepEqual([...overlap.uvHeat.values()], [3,3]);
  const [pair] = overlap.uvSamples.UV_OVERLAP;
  assert.deepEqual(pair.map(f=>f.id).sort(),[0,1]);
  assert.deepEqual(pair[0].uv,pair[1].uv);
  for (const face of pair) assert.deepEqual(overlap.uvScales.islandOf.get(face),[face]);
  assert.notDeepEqual(pair[0].verts,pair[1].verts);
  assert.ok(overlap.findings.some(f => f.code === 'UV_OVERLAP'));

  const fan = inspectObjText(
    'v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 -1 0\nv 0 0 1\n' +
    'vt 0 0\nvt 1 0\nvt 0 0.5\nvt 1 0.5\nvt 0.5 1\n' +
    'f 1/1 2/2 3/3\nf 1/1 2/2 4/4\nf 1/1 2/2 5/5\n');
  assert.equal(fan.topology.nonmanifoldEdges, 1);
  assert.ok(fan.findings.some(f => f.code === 'NONMANIFOLD_EDGES'));

  const noUv = inspectObjText('v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n');
  assert.equal(noUv.uv.triangles, 0);
  assert.ok(noUv.findings.some(f => f.code === 'UV_ABSENT' && f.level === 'INFO'));
});

test('supports negative vt indices and rejects out-of-range vt references', () => {
  const ok = inspectObjText(
    'vt 0 0\nvt 1 0\nvt 0 1\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1/-3 2/-2 3/-1\n');
  assert.equal(ok.uv.triangles, 1);
  assert.equal(ok.uv.islands, 1);
  assert.throws(() => inspectObjText('v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1/1 2/1 3/1\n'), /format/);
  assert.throws(() => inspectObjText('v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nf 1/-2 2/-2 3/-2\n'), /format/);
});


test('UV sample IDs preserve untextured faces and independent corner indices', () => {
  const m = inspectObjText('v 0 0 0\nv 1 0 0\nv 0 1 0\n' +
    'vt 0 0\nvt 2 0\nvt 0 1\nf 1 2 3\nf 3/2 1/3 2/1\n');
  assert.deepEqual(m.uvSamples.UV_OUT_OF_CANVAS, [[{
    id:1, verts:[2,0,1], uv:[2,0,0,1,0,0]
  }]]);
});
test('UV island context follows final connectivity, separates seams and handles large charts',()=>{
  const a=islandAnalyzer();
  const faces=[0,1,2,3].map(id=>({id,verts:[0,1,2]}));
  for(const [i,x,u] of [[0,0,2],[1,2,4],[2,1,3],[3,0,6]])
    a.add(u,0,u+1,0,u,1,x,0,0,x+1,0,0,x,1,0,0,faces[i]);
  assert.equal(a.finish().islands,2);
  assert.deepEqual(a.scales.islandOf.get(faces[0]),faces.slice(0,3));
  assert.deepEqual(a.scales.islandOf.get(faces[3]),[faces[3]]);
  assert.deepEqual(a.scales.islandStats.get(a.scales.islandOf.get(faces[0])),{
    id:1,faces:3,uvArea:1.5,worldArea:1.5,stretch:1,density:null,
  });
  assert.deepEqual(pickUvFace([{uv:[0,0,1,0,0,1],indices:[0,1,2],faceIds:[7]}],
    .25,.25,(u,v)=>[u,v]),7);
  assert.equal(pickUvFace([{uv:[0,0,1,0,0,1],indices:[0,1,2],faceIds:[7]}],
    .8,.8,(u,v)=>[u,v]),null);
  assert.deepEqual(fitIsland(Array(100000).fill(faces[0]),320,false,false)(2.5,.5),[480,160]);
});
test('self-intersection findings project onto UV faces, heat and island stats', () => {
  const cross = inspectObjText(
    'v 0 0 0\nv 2 0 0\nv 0 2 0\n' +
    'v 0.5 0.5 -1\nv 0.5 0.5 1\nv 3 3 1\n' +
    'vt 0 0\nvt 1 0\nvt 0 1\n' +
    'vt 0.5 0.5\nvt 0.5 0.9\nvt 0.9 0.5\n' +
    'f 1/1 2/2 3/3\nf 4/4 5/5 6/6\n');
  assert.ok(cross.selfIntersection.pairs);
  const pairs = cross.uvSamples.SELFINT_CROSSING;
  assert.deepEqual(pairs.map(pair => pair.map(f => f.id)), [[0,1]]);
  assert.deepEqual([...cross.uvHeat.values()], [3,3]);
  const stat = cross.uvScales.islandStats.get(cross.uvScales.islandOf.get(pairs[0][0]));
  assert.equal(stat.crossings, 1);
  assert.equal(cross.findings.some(f => f.code === 'SELFINT_CROSSING'), true);
});
