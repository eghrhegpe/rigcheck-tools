// node --test _rigcheck/defect_viewer/js/outfit_scope.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { scopeRows, outfitTag, scopeNote } from './outfit_scope.js';

const rows = [
  { file: 'a', outfit: '私服', outfit_inferred: false },
  { file: 'b', outfit: '校服', outfit_inferred: true },
  { file: 'c', outfit: '居家服', outfit_inferred: false },
  { file: 'd' },                       // 旧缓存无水印 → 不算任何服装
];

test('无当前服装时不过滤', () => {
  const r = scopeRows(rows, '');
  assert.equal(r.rows.length, 4);
  assert.equal(r.hidden, 0);
});

test('按服装收窄且计数隐藏项', () => {
  const r = scopeRows(rows, '私服');
  assert.deepEqual(r.rows.map(x => x.file), ['a']);
  assert.equal(r.hidden, 3);
  assert.equal(r.total, 4);
});

test('推定归属也参与过滤', () => {
  const r = scopeRows(rows, '校服');
  assert.deepEqual(r.rows.map(x => x.file), ['b']);
  assert.equal(outfitTag(r.rows[0]), '校服（推定）');
});

test('归属标签不把无水印行说成当前服装', () => {
  assert.equal(outfitTag(rows[3]), '归属未登记');
  assert.equal(outfitTag(rows[0]), '私服');
});

test('隐藏说明只留数量和去处', () => {
  const s = scopeNote(2, '面积预算', '私服');
  assert.match(s, /data-testid="vw-outfit-hidden"/);
  assert.match(s, /另有 2 份其他服装的面积预算/);
  assert.match(s, /切顶栏服装可看/);
  assert.doesNotMatch(s, /未归属|避免挂错图|已隐藏/);
});
