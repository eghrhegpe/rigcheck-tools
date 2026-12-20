import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {inspectObjText} from './inspectObj.mjs';
import {uvBoundaries, runJoinLoop} from './inspectMesh.mjs';
import {exportObjText, applyJoinModel} from './joinExport.mjs';

const fixture = () => fs.readFileSync(new URL('../fixtures/uv/weld_reference/ref.obj', import.meta.url), 'utf8');

function solve(model, {strategy = 'lowRisk', mode = 'auto', maxRotateDeg = 180} = {}) {
  const xyz = model.parts[0].position, scales = model.uvScales;
  const charts = [...scales.islandStats.keys()];
  const idOf = chart => scales.islandStats.get(chart).id;
  const index = uvBoundaries(scales, xyz, true);
  return runJoinLoop(charts, index, scales.stretch, xyz,
    {strategy, obj: true, idOf, trial: {mode, limits: {maxRotateDeg}}});
}

test('join export writes welded UVs without mutating the source model', () => {
  const model = inspectObjText(fixture());
  const loop = solve(model, {strategy: 'longest', mode: 'snap', maxRotateDeg: 15});
  assert.equal(loop.summary.accepted, 4);
  assert.equal(loop.uv.size > 0, true);
  const edited = [...loop.uv.keys()];
  const before = edited.map(face => [...face.uv]);

  const exported = exportObjText(model, loop.uv);
  assert.equal(exported.faces, 2233);
  assert.equal(exported.vt, 2233 * 3);
  assert.equal(model.uvScales.islandStats.size, 22, 'source model keeps 22 islands');
  assert.deepEqual(edited.map(face => face.uv), before, 'source face UV arrays are untouched');

  const after = inspectObjText(exported.text);
  assert.equal(after.tri, model.tri);
  assert.equal(after.vertices, model.vertices);
  assert.deepEqual(Array.from(after.parts[0].position), Array.from(model.parts[0].position));
  assert.equal(after.uvScales.islandStats.size, 18);
  assert.equal(after.uv.overlap?.areaFrac ?? 0, 0);
  assert.equal(after.uv.quality?.flipped ?? 0, 0);
  for (const face of edited) {
    const written = after.uvScales.faceById[face.id].uv;
    const expected = loop.uv.get(face);
    for (let i = 0; i < 6; i++) assert.ok(Math.abs(written[i] - expected[i]) < 1e-7);
  }
});

test('join export applies the full auto plan and is idempotent on re-inspection', () => {
  const model = inspectObjText(fixture());
  const loop = solve(model, {strategy: 'lowRisk', mode: 'auto', maxRotateDeg: 180});
  assert.equal(loop.summary.accepted, 11);
  const exported = exportObjText(model, loop.uv);
  const after = inspectObjText(exported.text);
  assert.equal(after.tri, 2233);
  assert.equal(after.uvScales.islandStats.size, 11);
  assert.equal(after.uv.overlap?.areaFrac ?? 0, 0);
  assert.equal(after.uv.quality?.flipped ?? 0, 0);
  assert.equal(after.uv.quality?.needle ?? 0, 0);
  assert.equal(after.uv.degenerate ?? 0, 0);
  const again = solve(after, {strategy: 'lowRisk', mode: 'auto', maxRotateDeg: 180});
  assert.equal(again.summary.accepted, 0);
  assert.equal(again.summary.islandsAfter, 11);
  assert.equal(again.summary.unresolvedOverlap, 0);
});

test('join export preserves corner topology and rejects models without UV layers', () => {
  const text = [
    'v 0 0 0', 'v 1 0 0', 'v 0 1 0', 'v 1 1 0',
    'vt 0 0', 'vt 1 0', 'vt 0 1', 'vt 1.05 0', 'vt 0 1.05', 'vt 1.2 1.2',
    'f 1/1 2/2 3/3', 'f 2/4 4/5 3/6',
  ].join('\n') + '\n';
  const model = inspectObjText(text);
  assert.equal(model.tri, 2);
  const out = exportObjText(model, null);
  assert.equal(out.faces, 2);
  const round = inspectObjText(out.text);
  assert.equal(round.tri, 2);
  assert.equal(round.vertices, 4);
  assert.deepEqual(Array.from(round.parts[0].position), Array.from(model.parts[0].position));
  assert.throws(() => exportObjText({parts: [{position: new Float32Array(9)}]}), /no-uv/);
});


test('applyJoinModel rebuilds a model with accepted updates and leaves the input intact', () => {
  const model = inspectObjText(fixture());
  const loop = solve(model, {strategy: 'lowRisk', mode: 'auto', maxRotateDeg: 180});
  const updates = [...loop.uv].map(([face, uv]) => ({face, uv}));
  const result = applyJoinModel(model, updates);
  assert.equal(model.uvScales.islandStats.size, 22);
  assert.equal(result.model.uvScales.islandStats.size, 11);
  assert.equal(result.model.uv.overlap?.areaFrac ?? 0, 0);
  assert.equal(result.model.uv.quality?.flipped ?? 0, 0);
  assert.equal(result.exported.faces, 2233);
  // The exact update list a single accepted trial hands the UI also applies.
  const single = applyJoinModel(model, loop.accepted[0].trial.updates).model;
  assert.equal(single.uvScales.islandStats.size, 21);
  assert.equal(single.uv.quality?.flipped ?? 0, 0);
  // Stale or unknown face references are rejected instead of silently skipped.
  assert.throws(() => applyJoinModel(model, [{face: {id: 999999, verts: [0, 0, 0]}, uv: [0,0,0,0,0,0]}]), /stale-face|format/);
  assert.throws(() => applyJoinModel(model, [{face: null, uv: [0,0,0,0,0,0]}]), /stale-face/);
});
