/* 形变摘要（最坏形变、超线边、接缝）只算一遍，三处都读它。 */
import { fmtMm, worstPose, ratioOf } from './util.js';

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

export function gateSummary(D, ga, gate, gateSrc, owner) {
  return {
    value: String(gate),
    note: `mm（${gateSrc}·身高 ${D.height_m ?? ga?.height_m ?? '?'}m × 0.9%）`,
    owner: owner || '',
  };
}
