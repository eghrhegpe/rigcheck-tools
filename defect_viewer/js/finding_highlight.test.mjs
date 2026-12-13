// finding_highlight 单测：索引安全、拒涂条件、追溯文案口径。node 直跑，无 three / 无 DOM。
import { buildHighlightPoints, traceHtml, hlStyle } from './finding_highlight.js';

let pass = 0, fail = 0;
const ok = (cond, label, extra = '') => {
  if (cond) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}${extra ? `\n    ${extra}` : ''}`); }
};

// 4 个顶点的方片；取 2 个做高亮
const pos = new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0]);

{
  const r = buildHighlightPoints(pos, 4, [1, 3], undefined);
  ok(r.ok && r.count === 2, '合法索引 → 2 个点');
  ok(r.points.length === 6, '点云 6 个 float');
  ok(r.points[0] === 1 && r.points[1] === 0 && r.points[2] === 0, '第 1 个点坐标 = 顶点 1');
  ok(r.points[3] === 1 && r.points[5] === 0, '第 2 个点坐标 = 顶点 3');
}

{
  const r = buildHighlightPoints(new Float32Array(0), 0, [0], undefined);
  ok(!r.ok && r.reason.includes('几何未加载'), '空几何拒绝');
}

{
  const r = buildHighlightPoints(pos, 4, [0], false);
  ok(!r.ok && r.reason.includes('REJECT'), '映射判 REJECT → 禁用高亮');
}

{
  const r = buildHighlightPoints(pos, 4, [4], undefined);
  ok(!r.ok && r.reason.includes('越界'), '越界索引拒绝');
  const r2 = buildHighlightPoints(pos, 4, [1.5], undefined);
  ok(!r2.ok && r2.reason.includes('越界'), '非整数索引拒绝');
  const r3 = buildHighlightPoints(pos, 5, [0], undefined);
  ok(!r3.ok && r3.reason.includes('不一致'), 'n_verts 与几何不一致拒绝');
}

{
  const r = buildHighlightPoints(pos, 4, [], undefined);
  ok(!r.ok && r.reason.includes('没有 where.verts'), '空 where 拒绝');
}

{
  ok(hlStyle('WEIGHT_SUM').hex === 0xffa63f, '已知码取配色');
  ok(hlStyle('SOME_NEW').hex === 0x59c3ff, '未知码回落默认色');
}

{
  const h = traceHtml({ code: 'WEIGHT_SUM', msg: '32 行权重和偏离 1.0', where: { rows: [1, 2], count: 32 } },
                      { mappingSafe: undefined });
  ok(h.includes('抽样前 2 个'), '截断文案：抽样前 2 个');
  ok(h.includes('mono-num">32') && h.includes('实际异常数量</dt><dd>32 处'), 'KPI 与键值都取 where.count');
  ok(h.includes('未固化'), '缺省映射判据明写未固化');
  ok(h.includes('hud-close') && h.includes('取消高亮 (Esc)'), '可取消提示：关闭按钮 + Esc');
  const h2 = traceHtml({ code: 'UNWEIGHTED_VERTS', where: { verts: [1], count: 1 } },
                       { mappingSafe: true });
  ok(h2.includes('映射已固化 · SAFE') && h2.includes('全部 1 个'), '全样本 + SAFE 胶囊');
}
{
  const h = traceHtml({ code: 'X', msg: 'm', where: { verts: [] } }, { mappingSafe: false });
  ok(h.includes('映射错位 · 已拦截') && h.includes('data-gate="reject"'), 'REJECT 胶囊可见');
}

console.log(`\nfinding_highlight：${pass} 过 / ${fail} 红`);
process.exit(fail ? 1 : 0);
