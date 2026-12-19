import test from 'node:test';
import assert from 'node:assert/strict';
import {selectionKey, locateVertices, members} from './selection.js';
import {buildHighlightFaces, buildHighlightPoints} from './finding_highlight.js';

test('same message with a different vertex must switch selection', () => {
  const f = {code:'WEIGHT_SUM', msg:'same'};
  assert.notEqual(selectionKey(f,'vertex',[1]), selectionKey(f,'vertex',[2]));
  assert.notEqual(selectionKey(f,'vertex',[1]), selectionKey(f,'face',[1]));
});
test('global vertex ids retain order across primitives and reject partial matches', () => {
  const spans = [{base:0,count:3},{base:3,count:2}];
  assert.deepEqual(locateVertices([4,0,3], spans,5), [[1,1],[0,0],[1,0]]);
  for (const ids of [[0,5],[-1],[1.2],['1']]) assert.equal(locateVertices(ids,spans,5),null);
  assert.equal(locateVertices([1],spans,6),null);
  assert.equal(locateVertices([1],spans.toReversed(),5),null);
});
test('group membership requires the exact source table length', () => {
  const map = new Int32Array([1,0,1]);
  assert.deepEqual(members(map,3,2,1),[0,2]);
  assert.equal(members(map,4,2,1),null);
  assert.equal(members(map,3,2,2),null);
});
test('incomplete xyz or triangle records cannot be highlighted', () => {
  assert.equal(buildHighlightPoints([1,2,3,4],undefined,[1],true).ok,false);
  assert.equal(buildHighlightFaces([1,2,3],[0,0,0,0],[1],true).ok,false);
});

import {matchUvFaces} from './selection.js';
import {computeUvIslands} from './uv_islands.js';

test('G1 faces link only to complete, same-source, same-order UV meshes', () => {
  const sha = '0123456789abcdef';
  const source = {sha, faces:[1,0,1], vertices:6, indices:[0,1,2,3,4,5]};
  const mesh = {src_sha:sha, truncated:false, indices:new Uint32Array(source.indices),
    vertices:6, triangles:2, positions:[0,0,0,1,0,0,0,1,0, 2,0,0,3,0,0,2,1,0],
    uvs:[0,0,1,0,0,1, 0,0,1,0,0,1]};
  const {tri,count} = computeUvIslands(mesh);
  const run = (m={},s={}) => matchUvFaces({...source,...s},{...mesh,...m},tri,count);
  assert.deepEqual(run(), {ok:true,islands:[1,0]});
  for (const m of [{src_sha:undefined},{src_sha:'9876543210abcdef'},{truncated:true},
    {indices:[3,4,5,0,1,2]},{vertices:5},{triangles:1},{indices:[0,1,2]}])
    assert.equal(run(m).ok,false);
  assert.equal(run({}, {faces:[1,2]}).ok,false);
  assert.equal(run({src_sha:undefined},{sha:undefined}).ok,false);
});
test('cross-version selection binds both files and requires every selected face', () => {
  const source = {sha:'0123456789abcdef', obj:'a.obj', dir:'a', faces:[0],
    vertices:4, indices:[0,1,2,0,2,3]};
  const mesh = {src_sha:'abcdef0123456789', truncated:false, triangles:2,
    vertices:6, indices:[0,1,2,3,4,5]};
  const proof = {src_sha:source.sha, dir:'a', obj:'a.obj', face_count:2,
    verdict:'SAFE', face_mapping_safe:true, uv_match:{target_sha:mesh.src_sha,mapping:{0:1}}};
  const run = delta => matchUvFaces(source,mesh,[0,1],2,{...proof,...delta});
  assert.deepEqual(run({}),{ok:true,islands:[1]});
  for (const delta of [{dir:'b'}, {src_sha:mesh.src_sha}, {verdict:'UNKNOWN'},
    {uv_match:{...proof.uv_match,target_sha:source.sha}}, {uv_match:null}])
    assert.equal(run(delta).ok,false);
  source.faces.push(1);
  assert.equal(run({}).ok,false);
});
