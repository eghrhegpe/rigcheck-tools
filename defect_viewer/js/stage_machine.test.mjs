import test from 'node:test';
import assert from 'node:assert/strict';
import { STAGE_STATES, STAGE_TRANSITIONS, stageTransitionAllowed, createStageMachine } from './stage_machine.mjs';

const path = ['IDENTITY_RESERVED', 'FULL_GEOMETRY_PREPARING', 'FULL_GEOMETRY_READY', 'ATOMIC_COMMIT', 'READY'];

test('完整迁移路径合法且逐条写入历史', () => {
  let t = 100;
  const m = createStageMachine({ now: () => (t += 1.25) });
  for (const [i, s] of path.entries()) {
    assert.equal(m.move(s, { seq: 7, asset_id: 'a', version_id: 'v.obj' }), true, s);
    assert.equal(m.snapshot().state, s);
    const h = m.snapshot().history.at(-1);
    assert.equal(h.state, s);
    assert.equal(h.seq, 7);
    assert.equal(h.asset_id, 'a');
    assert.equal(h.version_id, 'v.obj');
    assert.equal(typeof h.t, 'number');
    assert.equal(m.snapshot().history.length, i + 1);
  }
  const snap = m.snapshot();
  assert.deepEqual(snap.history.map(h => h.state), path);
  assert.deepEqual(snap.violations, []);
});

test('非法迁移被拒绝：不改状态、不写历史、记入 violations', () => {
  const m = createStageMachine({ now: () => 1 });
  m.move('IDENTITY_RESERVED', { seq: 1, asset_id: 'a', version_id: 'v' });
  assert.equal(m.move('READY', { seq: 1 }), false);
  assert.equal(m.move('ATOMIC_COMMIT', { seq: 1 }), false);
  const snap = m.snapshot();
  assert.equal(snap.state, 'IDENTITY_RESERVED');
  assert.equal(snap.version_id, 'v');
  assert.equal(snap.history.length, 1);
  assert.deepEqual(snap.violations.map(v => [v.from, v.to, v.seq]), [
    ['IDENTITY_RESERVED', 'READY', 1],
    ['IDENTITY_RESERVED', 'ATOMIC_COMMIT', 1],
  ]);
});

test('ERROR 只能先回 IDENTITY_RESERVED 再重试', () => {
  const m = createStageMachine({ now: () => 1 });
  m.move('IDENTITY_RESERVED', { seq: 1, asset_id: 'a', version_id: 'v' });
  m.move('FULL_GEOMETRY_PREPARING', { seq: 1 });
  assert.equal(m.move('ERROR', { seq: 1, error: 'boom' }), true);
  assert.equal(m.snapshot().error, 'boom');
  assert.equal(m.move('READY', { seq: 1 }), false);
  assert.equal(m.move('IDENTITY_RESERVED', { seq: 2, asset_id: 'a', version_id: 'v', error: null }), true);
  assert.equal(m.snapshot().error, null);
});

test('同版复用：READY→READY 与 READY→ATOMIC_COMMIT→READY 合法', () => {
  const m = createStageMachine({ now: () => 1 });
  for (const s of path) m.move(s, { seq: 1 });
  assert.equal(m.move('READY', { seq: 1 }), true);
  assert.equal(m.move('ATOMIC_COMMIT', { seq: 1 }), true);
  assert.equal(m.move('READY', { seq: 1 }), true);
  assert.deepEqual(m.snapshot().violations, []);
});

test('低成本预览：仅准备中或保留身份可进，且不能跳过提交闸门', () => {
  const m = createStageMachine({ now: () => 1 });
  assert.equal(m.move('PREVIEW_VISIBLE', { seq: 1 }), false);
  m.move('IDENTITY_RESERVED', { seq: 1, asset_id: 'a', version_id: 'v' });
  assert.equal(m.move('PREVIEW_VISIBLE', { seq: 1 }), false);
  m.move('FULL_GEOMETRY_PREPARING', { seq: 1 });
  assert.equal(m.move('PREVIEW_VISIBLE', { seq: 1 }), true);
  assert.equal(m.move('ATOMIC_COMMIT', { seq: 1 }), false);
  assert.equal(m.move('FULL_GEOMETRY_PREPARING', { seq: 1 }), true);
  assert.equal(m.move('PREVIEW_VISIBLE', { seq: 1 }), true);
  assert.equal(m.snapshot().state, 'PREVIEW_VISIBLE');
  assert.equal(m.move('FULL_GEOMETRY_READY', { seq: 1 }), true);
  assert.equal(m.move('ATOMIC_COMMIT', { seq: 1 }), true);
  assert.equal(m.move('READY', { seq: 1 }), true);
  assert.deepEqual(m.snapshot().history.map(h => h.state), [
    'IDENTITY_RESERVED', 'FULL_GEOMETRY_PREPARING', 'PREVIEW_VISIBLE',
    'FULL_GEOMETRY_PREPARING', 'PREVIEW_VISIBLE',
    'FULL_GEOMETRY_READY', 'ATOMIC_COMMIT', 'READY']);
  assert.deepEqual(m.snapshot().violations.map(v => v.to), ['PREVIEW_VISIBLE', 'PREVIEW_VISIBLE', 'ATOMIC_COMMIT']);
});

test('历史最多保留 64 条且快照不可回写内部状态', () => {
  const m = createStageMachine({ now: () => 1 });
  m.move('IDENTITY_RESERVED', { seq: 1 });
  for (let i = 0; i < 80; i++) assert.equal(m.move('READY', { seq: 1 }) || m.move('IDENTITY_RESERVED', { seq: 1 }), true);
  const snap = m.snapshot();
  assert.equal(snap.history.length, 64);
  snap.history[0].state = 'HACK';
  snap.state = 'HACK';
  assert.notEqual(m.snapshot().history[0].state, 'HACK');
  assert.notEqual(m.snapshot().state, 'HACK');
});

test('自迁移只对 IDENTITY_RESERVED 与 READY 开放', () => {
  for (const s of STAGE_STATES) {
    const want = s === 'IDENTITY_RESERVED' || s === 'READY';
    assert.equal(STAGE_TRANSITIONS[s].includes(s), want, s);
  }
});

test('每个状态都在迁移表里有键，且目标都是合法状态', () => {
  for (const s of STAGE_STATES) {
    assert.ok(Array.isArray(STAGE_TRANSITIONS[s]), s);
    for (const to of STAGE_TRANSITIONS[s]) assert.ok(STAGE_STATES.includes(to), `${s}->${to}`);
  }
  assert.equal(stageTransitionAllowed('EMPTY', 'READY'), false);
  assert.equal(stageTransitionAllowed('EMPTY', 'IDENTITY_RESERVED'), true);
});