// multipart_join 纯函数回归（2026-12-04）：件号 join 的顶点数守卫、chip 渲染、汇总头。
// 跑法：node defect_viewer/js/multipart_join.test.mjs（run.py selftest 的 viewer JS 闸自动跑）。
import assert from 'node:assert';
import { multipartRow, flagChipsHtml, multipartSummaryHtml, semTargetIndex } from './multipart_join.js';

// —— 件号 join 三口径：对齐 / 顶点数不等 / 单侧缺件 ——
const pm = [{ verts: 100 }, { verts: 200 }];
const mp = [{ verts: 100, islands: 3, uv_layers: ['TEXCOORD_0'], material_name: 'matA',
  slots: { baseColor: { w: 1024, h: 1024, pot: true, external: false } },
  flags: ['TINY_TEX'], texels: 1024 * 1024 },
{ verts: 999, islands: 0, uv_layers: [], material_name: 'matB', slots: {}, flags: ['NO_UV'], texels: 0 }];

let r = multipartRow(pm, mp, 0);
assert.equal(r.aligned, true);
assert.equal(r.islands, 3);
assert.equal(r.baseTex, '1024×1024');
assert.equal(r.vramKb, 4096);
assert.deepEqual(r.flags, ['TINY_TEX']);

// 顶点数对不上 → 显式不对齐（跨表拿错行的防线，别静默把别件的 UV 当本件读）
r = multipartRow(pm, mp, 1);
assert.equal(r.aligned, false);
assert.equal(r.verts, 999);

// 单侧缺件（multipart 没跑 / part_peek 没跑）→ 不炸，aligned=false
r = multipartRow(pm, null, 0);
assert.equal(r.aligned, false);
r = multipartRow(null, mp, 0);
assert.equal(r.aligned, false);
r = multipartRow(pm, mp, 5);          // 越界件号
assert.equal(r.aligned, false);

// —— 语义部件定位：同号 + 顶点数守卫；不做全表搜索 ——
assert.equal(semTargetIndex(pm, mp, 0), 0, '同号且顶点数相等 → 可定位');
assert.equal(semTargetIndex(pm, mp, 1), -1, '同号但顶点数不等 → 拒绝定位');
assert.equal(semTargetIndex(pm, mp, 9), -1, '越界 → 拒绝定位');
assert.equal(semTargetIndex(pm, null, 0), -1, '无 multipart → 拒绝定位');
assert.equal(semTargetIndex(null, mp, 0), -1, '无 part_peek → 拒绝定位');
assert.equal(semTargetIndex(pm, mp, null), -1, '未选中连通块 → 不定位');
// 顶点数相同的对称件在更后面：不能按 verts 搜索把它当成本件
assert.equal(semTargetIndex([{ verts: 50 }, { verts: 50 }], [{ verts: 50 }, { verts: 50 }], 0), 0);

const unknown = multipartRow(pm, [{ ...mp[0], slots: { baseColor: { w: 0, h: 0, pot: null } } }], 0);
assert.equal(unknown.baseTex, '尺寸未验证');
const npot = multipartRow(pm, [{ ...mp[0], slots: { baseColor: { w: 256, h: 192, pot: false } } }], 0);
assert.equal(npot.baseTex, '256×192 非POT');

// —— chip 渲染：未登记 flag 退化为原样码，不吞 ——
const chips = flagChipsHtml(['TINY_TEX', 'SOME_NEW_CODE']);
assert.ok(chips.includes('小图') || chips.includes('TINY_TEX'), 'TINY_TEX 应有 chip');
assert.ok(chips.includes('SOME_NEW_CODE'), '未登记码应原样显示');
assert.equal(flagChipsHtml([]), '');
assert.equal(flagChipsHtml(null), '');

// —— 汇总头：判词/L0/rev 都进文案 ——
const s = multipartSummaryHtml({ rev: '2026-12-04a', file: 'x.glb', format: 'glb',
  verdict: 'DRAWCALL_BAD', codes: ['DRAWCALL_BAD', 'TINY_TEX'],
  l0: { ok: false, n_errors: 2, n_warnings: 0 },
  summary: { n_parts: 103, n_drawcalls: 103, n_islands: 6569, vram_mb: 16.2 } });
assert.ok(s.includes('103'), '件数进文案');
assert.ok(s.includes('6569'), '岛数进文案');
assert.ok(s.includes('DRAWCALL_BAD'), '判词码进文案');
assert.ok(s.includes('L0 ERROR 2'), 'L0 计数进文案');
assert.ok(s.includes('2026-12-04a'), 'rev 进文案');

console.log('multipart_join.test: 全部通过');