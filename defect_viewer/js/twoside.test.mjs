import test from 'node:test';
import assert from 'node:assert/strict';
import { injectTwoSidedNormal, TWOSIDE_GLSL, TWOSIDE_TAG } from './twoside.js';

test('翻转语句紧跟在 normal_fragment_begin 之后', () => {
  const out = injectTwoSidedNormal('void main(){\n#include <normal_fragment_begin>\n  #include <lights>\n}');
  assert.ok(out.includes('#include <normal_fragment_begin>\n\t' + TWOSIDE_GLSL));
  assert.ok(out.indexOf(TWOSIDE_GLSL) < out.indexOf('#include <lights>'), '必须插在求光之前');
});

test('关掉时原样返回，不留半截改动', () => {
  const src = 'x #include <normal_fragment_begin> y';
  assert.equal(injectTwoSidedNormal(src, false), src);
});

test('没有锚点不假装成功', () => {
  assert.equal(injectTwoSidedNormal('void main(){}'), 'void main(){}');
  assert.equal(injectTwoSidedNormal(null), null);
});

test('重复注入只插一次（幂等）', () => {
  const once = injectTwoSidedNormal('#include <normal_fragment_begin>');
  const twice = injectTwoSidedNormal(once);
  assert.equal(twice.split(TWOSIDE_TAG).length, 2);
});
