// defect_summary.js 的 node 单测（2026-12-06）：纯判据，无 DOM / 无服务。
// 锁三件事：①接缝最坏「全量 vs 样本」分叉（含 seam_worst_mm = 0 也算全量）
// ②姿态总览在最坏条缺 over 字段时不抛、给 '—' ③gate 说明句由身高回落拼成。
import { seamSummary, poseSummary, gateSummary } from './defect_summary.js';

let pass = 0, fail = 0;
const ok = (cond, label) => {
  if (cond) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}`); }
};

// ---- ① 接缝：全量优先，0 也算，样本退路写明 ----
{
  const full = seamSummary({ seam_worst_mm: 12.4, seam_over_total: 7 });
  ok(full.full === true && full.text === '12.4mm', '有 seam_worst_mm → 全量真值');
  ok(full.note.includes('超线对 7') && full.note.includes('同壳/跨连通块合批'), '全量注里带超线对数与合批口径');

  const zero = seamSummary({ seam_worst_mm: 0, seam_over_total: 0 });
  ok(zero.full === true && zero.text === '0mm', 'seam_worst_mm = 0 仍算全量（!= null）');

  const sample = seamSummary({ poses: [{ seam: [[0, 1, 3.2, true]] }, { seam: [[2, 3, 9.7, false]] }] });
  ok(sample.full === false && sample.text === '9.7mm', '无全量字段 → 退样本最大（一条小数）');
  ok(sample.note.includes('仅导出样本最大') && sample.note.includes('需重出 defect'), '样本注写明需要重出');

  const none = seamSummary({ poses: [{ seam: [] }] });
  ok(none.text === '—' && none.note.includes('无接缝样本'), '无样本 → —（不是 0mm）');

  const nul = seamSummary({ seam_worst_mm: null, poses: [] });
  ok(nul.full === false, 'seam_worst_mm 显式 null 不算全量（老读数会写 null）');
}

// ---- ② 姿态总览：最坏条、超线边缺失不抛、计数口径 ----
{
  const ps = poseSummary({ poses: [
    { label: 'p1', max_mm: 6, over: 2, posed_positions: [1] },
    { label: 'p2', max_mm: 14, over: 5 },
  ] }, 9);
  ok(ps.count === 2 && ps.worst.max_mm === 14, '最坏取 max_mm 最大那条（不假设 poses[0]）');
  ok(ps.ratioText === '1.6×gate', 'ratio 用同一 gate');
  ok(ps.overText === '5' && ps.overKnown === true, '超线边取最坏姿态的 over');
  ok(ps.overTotalText === '7', '本读数合计 = 逐条 over 求和');
  ok(ps.posedCount === 1, '变形快照只数 posed_positions');

  const missing = poseSummary({ poses: [{ label: 'old', max_mm: 4 }] }, 9);
  ok(missing.overText === '—' && missing.overKnown === false,
    '缺 over 字段 → —（拆前 worst.over.toLocaleString() 会抛）');
  ok(missing.overTotalText === '0', '缺 over 参与求和当 0');

  const empty = poseSummary({ poses: [] }, 9);
  ok(empty.count === 0 && empty.worst === null && empty.maxMmText === '—', '0 姿态 → 空摘要不抛');
}

// ---- ③ gate 说明：身高回落顺序（本读数 → 指针件 → '?'）----
{
  const a = gateSummary({ height_m: 1.5 }, { height_m: 1.2 }, 9, '读数', '千恋万花-丛雨');
  ok(a.value === '9' && a.note.includes('1.5m') && a.note.includes('读数'), '优先用本读数身高');
  const b = gateSummary({}, { height_m: 1.2 }, 9.11, '指针件', '');
  ok(b.note.includes('1.2m') && b.note.includes('指针件'), '缺本读数 → 指针件身高');
  const c = gateSummary({}, null, 9, '缺省');
  ok(c.note.includes('?m') && c.owner === '', '两边都缺 → ?，无归属时 owner 为空串');
}

console.log(`\n${fail ? 'FAIL' : 'OK'} — ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
