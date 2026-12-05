// stats_rows.js 的 node 单测（2026-12-06）：纯计算，无 DOM / 无服务。
// 锁五条判据：①结构模式后缀 ②gate 口径差 0.05 严格大于 ③接缝最坏「全量 vs 仅样本」
// （含 seam_worst_mm = 0 也算全量）④清单 N 条却 0 跑成的提示 ⑤posed_positions 计数口径。
// 另钉一行 HTML 的逐字符等价（模板拆前后必须一致）。
import { statsRows, statsRowHtml, GATE_DIFF_EPS } from './stats_rows.js';

let pass = 0, fail = 0;
const ok = (cond, label) => {
  if (cond) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}`); }
};
const base = (o = {}) => ({
  D: { glb: 'rigcheck-dist/千恋万花-丛雨/deform.json', source: '', mode: '', gate_mm: 9,
    height_m: 1.5, n_verts: 12345, component_count: 7, seam_pairs_total: 100,
    poses: [{ label: 'p1', max_mm: 12, over: 3, seam: [[0, 1, 4.5, true], [1, 2, 2.0, false]] }],
    ...(o.D || {}) },
  dm: { file: 'deform.json', asset: '千恋万花-丛雨', probe_name: 'probeA', mtime: 1767225600, ...(o.dm || {}) },
  curAssetDir: o.curAssetDir === undefined ? '千恋万花-丛雨' : o.curAssetDir,
  ga: o.ga === undefined ? { gate_mm: 9, height_m: 1.5 } : o.ga,
  gate: o.gate === undefined ? 9 : o.gate,
  gateSrc: '读数',
  sevCss: o.sevCss || (() => '#cccccc'),
});
const byKey = m => Object.fromEntries(m.rows.map(r => [r.key, r]));
const html = m => m.rows.map(statsRowHtml).join('');

// ---- ① 数据行：结构模式后缀 + 只留文件名 ----
{
  const a = byKey(statsRows(base()));
  ok(a.data.value === 'deform.json', '普通读数只显示文件名（去掉路径）');
  const b = byKey(statsRows(base({ D: { mode: 'structure' } })));
  ok(b.data.value === 'deform.json（结构模式）', '结构模式带后缀');
  ok(a.data.raw === true, '数据行是 raw（font-weight:400）');
}

// ---- ② 口径差：0.05 严格大于 ----
{
  ok(GATE_DIFF_EPS === 0.05, '阈值常量 0.05');
  ok(!byKey(statsRows(base({ D: { gate_mm: 9.05 } }))).gateDiff, '差 0.05 → 不报（严格大于）');
  ok(!!byKey(statsRows(base({ D: { gate_mm: 9.06 } }))).gateDiff, '差 0.06 → 报口径差');
  ok(!byKey(statsRows(base({ ga: null }))).gateDiff, '指针件缺 gate → 不报');
  ok(!byKey(statsRows(base({ D: { gate_mm: null } }))).gateDiff, '读数缺 gate → 不报');
}

// ---- ③ 接缝最坏：全量真值优先，0 也算全量 ----
{
  const full = byKey(statsRows(base({ D: { seam_worst_mm: 18, seam_over_total: 3 } })));
  ok(full.seamWorst.value === '18mm' && full.seamWorst.unit.includes('全量真值'), '有 seam_worst_mm → 全量真值');
  const zero = byKey(statsRows(base({ D: { seam_worst_mm: 0, seam_over_total: 0 } })));
  ok(zero.seamWorst.value === '0mm' && zero.seamWorst.unit.includes('全量真值'), 'seam_worst_mm = 0 仍算全量（!= null）');
  const sample = byKey(statsRows(base()));
  ok(sample.seamWorst.value === '4.5mm', '无全量字段 → 退样本最大');
  ok(sample.seamWorst.unit.includes('仅导出样本'), '并写明是样本最大');
  const none = byKey(statsRows(base({ D: { poses: [{ max_mm: 1, seam: [] }] } })));
  ok(none.seamWorst.value === '—', '无接缝样本 → —');
}

// ---- ④ 导出姿态：有 / 0 条但清单有 / 结构模式 ----
{
  const m = statsRows(base({ sevCss: mm => (mm > 10 ? 'red' : 'gray') }));
  const p = byKey(m).poses;
  ok(p.value.includes('1｜最坏') && p.value.includes('color:red'), '有姿态 → 条数 + 最坏按 sevCss 上色');
  ok(p.unit === 'mm / 3 边', '单位带超线边数');
  const zero = byKey(statsRows(base({ D: { poses: [] }, dm: { poses_selected: 6 } })));
  ok(zero.poses.value.includes('清单 6 条却 0 跑成'), '清单有但 0 跑成 → 明说空读数≠无超线');
  const structure = byKey(statsRows(base({ D: { poses: [] }, dm: { poses_selected: 0 } })));
  ok(structure.poses.value === '无（结构模式）', '真结构模式 → 无（结构模式）');
}

// ---- ⑤ 计数与归属 ----
{
  const m = statsRows(base({ D: { poses: [
    { max_mm: 5, posed_positions: [1] }, { max_mm: 8 }, { max_mm: 2, posed_positions: [2] },
  ] } }));
  ok(m.posedCount === 2 && m.posesCount === 3, '变形快照只数 posed_positions');
  ok(byKey(m).verts.value === '12,345', '顶点千分位');
  ok(byKey(m).asset.value.includes('#7bd88f'), '归属与当前资产一致 → 绿');
  const bad = statsRows(base({ curAssetDir: '别的资产' }));
  ok(byKey(bad).asset.value.includes('⚠ 与当前资产不一致'), '不一致 → 黄 + 提示');
  const noProbe = statsRows(base({ dm: { probe_name: '' } }));
  ok(byKey(noProbe).probe.value === '无', '无探针名 → 无');
  const skips = statsRows(base({ dm: { skips: 2 } }));
  ok(byKey(skips).probe.value.includes('跳过 2'), '跳过件数是黄色附注');
}

// ---- ⑥ HTML 逐字符：模板与拆前一致 ----
{
  const m = statsRows(base());
  const line = statsRowHtml(m.rows[0]);
  ok(line === '<div class="row"><span>数据</span><b style="font-weight:400">deform.json</b></div>', 'raw 行模板');
  const gateLine = statsRowHtml(byKey(m).gate);
  ok(gateLine.startsWith('<div class="row"><span>gate</span><b>9<i> '), '普通行：值 + <i> 单位</i>');
  ok(html(m).includes('</b></div>') && html(m).split('<div class="row">').length === m.rows.length + 1,
    '每行恰好一个 .row 容器');
}

console.log(`\n${fail ? 'FAIL' : 'OK'} — ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
