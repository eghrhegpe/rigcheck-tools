import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {matchUvFaces} from './selection.js';

const app = readFileSync(new URL('../app.js', import.meta.url), 'utf8');
function body(name) {
  const start = app.search(new RegExp('^(?:async )?function ' + name + '[(]', 'm'));
  assert.ok(start >= 0);
  return app.slice(start, app.indexOf('\n}', start) + 2);
}

// Exercise the real async switch and teardown, stopping before mesh construction.
function setup() {
  const noop = () => {};
  const ctx = {
    _previewSeq:0, _switchSeq:0, _dataCtrl:null, AbortController, clearPoseCandidate:noop,
    curAsset:{dir:'asset'}, curOutfit:'a', curTab:'uv', DATA:'source', D:{},
    uvFaceSelection:{dir:'asset', obj:'original.obj', faces:[1], sha:'a'.repeat(16),
      indices:[0,1,2,2,3,0], vertices:4},
    partmap:async()=>({}), variantPool:()=>({healthy:[]}),
    pickUvPreviewVariant:()=>({pool:[1],uvObj:{name:'uv.obj'}}),
    setPageTab:noop, loadJson:async()=>true, vlog:noop, recomputeGate:noop,
    loadMappingGate:noop, renderStats:noop, renderSourcesHook:noop, syncUrl:noop,
    emitState:noop, detachPoseBar:noop, $:()=>null, borrowViewport:()=>true,
    setStageLayers:noop, setVMode:noop, setVariantView:noop, requestAnimationFrame:noop,
    resize:noop, toast:noop, mesh:null, wire:null, posed:null, defLines:null,
    seamLines:null, seamPoints:null, edgeLines:null, hlPts:null
  };
  const apply = body('applyData').split('uvDrawnKey =')[0] + '}';
  runInNewContext([...['openUVDensityPreview','switchData','dropDataObjects'].map(body), apply].join('\n'), ctx);
  return ctx;
}

test('UV preview preserves the exact pending G1 source across OBJ replacement only', async () => {
  const c = setup(), source = c.uvFaceSelection;
  await c.openUVDensityPreview();
  assert.match(c.DATA, /uv.obj/);
  assert.equal(c.uvFaceSelection, source);
  const mesh = {src_sha:'b'.repeat(16), truncated:false, vertices:4, triangles:2,
    indices:[2,3,0,0,1,2]};
  const proof = {dir:source.dir, obj:source.obj, src_sha:source.sha, face_count:2,
    face_mapping_safe:true, verdict:'SAFE', uv_match:{target_sha:mesh.src_sha, mapping:[1,0]}};
  const locate = evidence => matchUvFaces(c.uvFaceSelection, mesh, [0,1], 2, evidence);
  assert.equal(locate().ok, false);
  assert.deepEqual(locate(proof).islands, [0]);
  await c.openUVDensityPreview();
  assert.equal(c.uvFaceSelection, source);
  assert.equal(await c.switchData('other'), true);
  assert.equal(c.uvFaceSelection, null);
});

test('failed UV load discards the source', async () => {
  const c = setup();
  c.loadJson = async () => { c.D.load_error = 'failed'; return true; };
  await c.openUVDensityPreview();
  assert.equal(c.uvFaceSelection, null);
});

test('late preview cannot resurrect a cleared G1 selection', async () => {
  const c = setup();
  c.loadJson = async () => { c.curAsset = {dir:'other'}; c.uvFaceSelection = null; return true; };
  await c.openUVDensityPreview();
  assert.equal(c.uvFaceSelection, null);
});
