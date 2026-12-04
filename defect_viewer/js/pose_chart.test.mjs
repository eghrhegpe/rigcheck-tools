// pose_chart.js 的 node 单测（2026-12-04）：纯渲染函数，无 DOM / 无服务。
// 锁的是「图形化了但把契约或口径弄丢」这族病：testid/原始下标必须留住，
// gate 线位置和超线染色必须真按 gate 算，而不是写死样式或靠肉眼对齐。
import { poseChartHtml } from './pose_chart.js';

let pass = 0, fail = 0;
const ok = (cond, label) => {
  if (cond) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}`); }
};
const row = (o = {}) => ({
  i: 3, mm: 18, hot: true, sel: false, color: '#ff6b6b',
  label: 'torso_twist Z+45°', mmText: '18 mm', ratioText: '2×',
  overText: '12', seamText: '34', seamNText: '200', seamTop: 200,
  bone: 'DEF-spine', aria: 'aria', title: 'title', ...o,
});

// ---- ① 契约：testid + 原始下标 + 进 3D 的抓手都在 ----
{
  const html = poseChartHtml({ rows: [row()], gate: 9, scaleMax: 20 });
  ok(html.includes('data-testid="vw-defect-pose-row"'), '姿态行 testid 保留');
  ok(html.includes('data-pose-index="3"'), 'data-pose-index 用原始下标（URL/探针口径）');
  ok(html.includes('type="button"'), '行是可聚焦 button（a11y 可访问名由 aria-label 给）');
  ok(html.includes('aria-label="aria"') && html.includes('title="title"'), '详情走 aria-label + title');
  ok(html.includes('样本 200') && html.includes('DEF-spine'), '接缝样本/主骨数值列保留');
}

// ---- ② gate 线与超线染色：换 gate 必须真的改变图形 ----
{
  // full=20、gate=9 → scale=21.6 → gate 线 41.7%，18mm 条 83.3%
  const h = poseChartHtml({ rows: [row()], gate: 9, scaleMax: 20, gateText: '9mm', fullText: '20mm' });
  ok(h.includes('left:41.7%'), 'gate 竖线按 gate/scale 归一（不是写死位置）');
  ok(h.includes('width:83.3%'), '条长按 mm/scale 归一');
  ok(h.includes('pc-row hot') && h.includes('background:#ff6b6b'), '超线行带 hot 且用注入的红');
  const h2 = poseChartHtml({ rows: [row({ hot: false, color: '#4fb3a5' })], gate: 40, scaleMax: 20 });
  ok(!h2.includes('pc-row hot'), '未超线行不带 hot');
  ok(!h2.includes('left:41.7%'), '换 gate 后竖线位置跟着变');
}

// ---- ③ 选中态与空态：不能把「0 姿态」画成空图表 ----
{
  const h = poseChartHtml({ rows: [row({ sel: true })], gate: 9, scaleMax: 20 });
  ok(h.includes('pc-row hot sel'), '选中行带 sel（与 3D 姿态同步）');
  const empty = poseChartHtml({ rows: [], gate: 9, scaleMax: 20 });
  ok(empty.includes('pc-rows') && !empty.includes('vw-defect-pose-row'), '空 rows 只出骨架不出行');
}

console.log(`pose_chart.test.mjs：${pass} 项通过 / ${fail} 项失败`);
process.exit(fail ? 1 : 0);
