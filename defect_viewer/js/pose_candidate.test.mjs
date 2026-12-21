import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { evidenceIdentity } from './pose_evidence.js';
import { matchEvidencePose } from './pose_rows.js';

const app = readFileSync(new URL('../app.js', import.meta.url), 'utf8');
const SHA = 'e'.repeat(64);
const source = {asset: {dir: 'A', version: {source_file: 'source.blend', source_sha256: SHA}}};
const row = {bone: 'arm', deg: 45, part: 'sleeve'};
const doc = {outfit: 'casual', poses: [{bone: 'arm', deg: 45}]};

function setup() {
  const effects = [];
  const ctx = {
    _poseLocateSeq: 0, evidenceLocateState: null,
    curAsset: {dir: 'A', files: {blend: {freeze_sha: SHA}}}, curOutfit: 'casual', curTab: 'overview',
    D: {}, DATA: '', metas: [], $: () => null, evidenceIdentity, matchEvidencePose,
    matchAssetDefect: () => ({meta: {asset: 'A', outfit: 'casual', file: '/a.json'}}),
    showPane: k => effects.push(k), setDefectTab: k => effects.push(k),
    selectPose: i => effects.push(i), toast: () => {},
  };
  const start = app.indexOf('function clearPoseCandidate(');
  assert.ok(start >= 0);
  runInNewContext(app.slice(start, app.indexOf('/* 开关只注册一次', start)), ctx);
  ctx.switchData = async (_, {preview}) => {
    if (!preview.current() || !preview.accept(doc)) return false;
    ctx.D = doc;
    return true;
  };
  return {ctx, effects};
}

test('wrong or missing registered source stays on the report; a GLB hash cannot stand in for its BLEND', async () => {
  for (const files of [{blend: {freeze_sha: 'f'.repeat(64)}}, {}, {glb: {freeze_sha: SHA}}]) {
    const {ctx, effects} = setup();
    ctx.curAsset.files = files;
    ctx.switchData = async () => assert.fail('must refuse before reading a model');
    assert.equal((await ctx.locatePoseEvidence(source, row)).reason, 'unverified_identity');
    assert.deepEqual(effects, []);
  }
});

test('same registration and one signed bone pose yield only a candidate', async () => {
  const {ctx, effects} = setup();
  const result = await ctx.locatePoseEvidence(source, row);
  assert.deepEqual(effects, ['defect', '3d', 0]);
  assert.equal(result.candidate_found, true);
  assert.equal(result.matched, false);
  assert.equal(result.matched_pose, -1);
  assert.equal(result.focus, false);
});

test('a normal page action invalidates an old request even when returning to the same asset', async () => {
  const {ctx, effects} = setup();
  let release;
  ctx.switchData = (_, {preview}) => new Promise(resolve => {
    release = () => {
      assert.equal(preview.current(), false);
      resolve(false);
    };
  });
  const pending = ctx.locatePoseEvidence(source, row);
  ctx.clearPoseCandidate();
  release();
  assert.equal((await pending).reason, 'stale_intent');
  assert.equal(ctx.evidenceLocateState, null);
  assert.deepEqual(effects, []);
});

test('an unmatched request does not jump or claim a highlight', async () => {
  const {ctx, effects} = setup();
  assert.equal((await ctx.locatePoseEvidence(source, {...row, deg: -45})).reason, 'candidate_unavailable');
  assert.deepEqual(effects, []);
});
