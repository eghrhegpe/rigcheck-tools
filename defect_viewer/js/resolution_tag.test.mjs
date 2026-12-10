import test from 'node:test';
import assert from 'node:assert/strict';
import { resBadge } from './resolution_tag.js';

test('封顶 → 黄字带细节占比', () => {
  const r = resBadge({ gen: 'remesh-capped', capped: true, detail_rel_pct: 1.36, detail_mm: 12.7, tris: 59832, rule: '面数 59832（顶带 57000–62000）' });
  assert.equal(r.hidden, false);
  assert.ok(r.html.includes('分辨率封顶'));
  assert.ok(r.html.includes('1.36%'));
});

test('自适应 → 绿字，不写"封顶"', () => {
  const r = resBadge({ gen: 'adaptive', capped: false, detail_rel_pct: 0.66, detail_mm: 6.6, tris: 49757, rule: '面数 49757 不在顶带 57000–62000' });
  assert.equal(r.hidden, false);
  assert.ok(r.html.includes('自适应'));
  assert.ok(!r.html.includes('封顶 ·'));
});

test('高密度源 → 蓝字带面数，不说封顶', () => {
  const r = resBadge({ gen: 'high-density', capped: false, detail_rel_pct: 0.15, tris: 1431104, rule: '高密度源：1431104 面' });
  assert.equal(r.hidden, false);
  assert.ok(r.html.includes('高密度源'));
  assert.ok(r.html.includes('1,431,104'));
  assert.ok(!r.html.includes('封顶 ·'));
});

test('缺字段 / unknown → 整行不显示，不冒充读数', () => {
  assert.equal(resBadge(null).hidden, true);
  assert.equal(resBadge({}).hidden, true);
  assert.equal(resBadge({ gen: 'unknown', capped: false }).hidden, true);
});

test('规则文本转义，不吃 HTML', () => {
  const r = resBadge({ gen: 'adaptive', capped: false, detail_mm: 4, rule: '<b>x</b>' });
  assert.ok(r.html.includes('&lt;b&gt;'));
  assert.ok(!r.html.includes('<b>'));
});

test('尺度出带 → 红字说尺度，且不再谈分辨率档位（§二十.57）', () => {
  const r = resBadge({ gen: 'adaptive', capped: false, scale: 'unit-suspect', bbox_mm: 100000, detail_rel_pct: 0.55, tris: 90213 });
  assert.equal(r.hidden, false);
  assert.ok(r.html.includes('尺度异常'));
  assert.ok(r.html.includes('100000mm'));
  assert.ok(!r.html.includes('自适应'));
});

test('scale=ok 时不改原有档位措辞', () => {
  const r = resBadge({ gen: 'adaptive', capped: false, scale: 'ok', bbox_mm: 1000, detail_rel_pct: 0.55 });
  assert.ok(r.html.includes('自适应'));
});
