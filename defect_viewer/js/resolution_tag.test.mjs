import test from 'node:test';
import assert from 'node:assert/strict';
import { resBadge } from './resolution_tag.js';

test('封顶 → 黄字带毫米', () => {
  const r = resBadge({ gen: 'remesh-capped', capped: true, detail_mm: 12.7, rule: '面数 59832 ≥ 57000' });
  assert.equal(r.hidden, false);
  assert.ok(r.html.includes('分辨率封顶'));
  assert.ok(r.html.includes('12.7mm'));
});

test('自适应 → 绿字，不写"封顶"', () => {
  const r = resBadge({ gen: 'adaptive', capped: false, detail_mm: 6.6, rule: '未封顶（49757 面 / 6.6mm）' });
  assert.equal(r.hidden, false);
  assert.ok(r.html.includes('自适应'));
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
