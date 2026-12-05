// 形变读数的「摘要判据」单源（拆分第十三批，2026-12-06）——P3 试点第三步（docs/1027）。
// 准入线（docs/169）：纯函数，不碰 DOM、不读模块外状态；需要文案域的（poseLabel）由调用方注入。
//
// 为什么要有它：同一张页面上，「最坏形变 / 超线边 / 接缝最坏」在三处各算一份——
//   · loadData 里的 seamWorst/seamWorstNote（驱动 #stats 与概览）
//   · renderDefectOverview 的 metric(...)（概览四卡）
//   · stats_rows.js 的 statsRows()（读数面板行）
// 三处的「仅样本」措辞还各不相同（一处带「合批」、一处不带、一处写「老读数」），
// 阈值也各写一遍。docs/795 的口径唯一出口原则在这里被绕过了。
// 本模块把三条判据收成一处：改了阈值/措辞，三处一起变。
import { fmtMm, worstPose, ratioOf } from './util.js';

// 接缝最坏：全量真值优先（`seam_worst_mm` 存在，**0 也算存在**），否则退导出样本最大并明写。
export function seamSummary(D) {
  if (D.seam_worst_mm != null) {
    return {
      full: true,
      text: `${fmtMm(D.seam_worst_mm)}mm`,
      note: `全量真值 · 超线对 ${(D.seam_over_total ?? 0).toLocaleString()} · 同壳/跨连通块合批`,
    };
  }
  const mms = (D.poses || []).flatMap(p => (p.seam || []).map(s => s[2]));
  if (!mms.length) {
    return { full: false, text: '—', note: '无接缝样本 · 同壳+跨连通块合批' };
  }
  return {
    full: false,
    text: `${Math.max(...mms).toFixed(1)}mm`,
    note: '仅导出样本最大（全量真值需重出 defect）· 同壳+跨连通块合批',
  };
}

// 姿态总览：最坏一条、超线边（最坏姿态下 / 本读数合计）、变形快照计数。
// `over` 缺失（老读数没有这个字段）时给 '—'，不再 `undefined.toLocaleString()` 抛。
export function poseSummary(D, gate) {
  const poses = D.poses || [];
  const worst = worstPose(poses);
  const overTotal = poses.reduce((s, p) => s + (p.over || 0), 0);
  const overKnown = !!(worst && typeof worst.over === 'number');
  return {
    poses,
    count: poses.length,
    worst,
    maxMmText: worst ? `${fmtMm(worst.max_mm)}` : '—',
    ratioText: worst ? `${ratioOf(worst.max_mm, gate)}×gate` : '—',
    overText: overKnown ? worst.over.toLocaleString() : '—',
    overKnown,
    overTotalText: overTotal.toLocaleString(),
    posedCount: poses.filter(p => p.posed_positions).length,
  };
}

// gate 一行的两段：数值与来源说明（#stats 行、概览卡共用同一句）。
export function gateSummary(D, ga, gate, gateSrc, owner) {
  return {
    value: String(gate),
    note: `mm（${gateSrc}·身高 ${D.height_m ?? ga?.height_m ?? '?'}m × 0.9%）`,
    owner: owner || '',
  };
}
