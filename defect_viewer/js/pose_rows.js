/* 姿态列表的排序与分档（2/4/8 倍），下标始终指原始数据。 */

export const POSE_BAND_EDGES = [2, 4, 8];
const POSE_BAND_BG = ['#3a331d', '#3d2417', '#3a1d1d', '#3a1430'];

export function poseBandIndex(r) {
  if (r < 2) return 0;
  if (r < 4) return 1;
  if (r < 8) return 2;
  return 3;
}

export function poseBandBg(index) {
  return POSE_BAND_BG[index] ?? POSE_BAND_BG[POSE_BAND_BG.length - 1];
}

export function poseOrder(poses) {
  return (poses || [])
    .map((p, i) => ({ p, i }))
    .sort((a, b) => (b.p.max_mm || 0) - (a.p.max_mm || 0));
}

export function poseRowView(p, gate) {
  const r = p.max_mm / gate;
  const bandIndex = poseBandIndex(r);
  return {
    ratio: r,
    ratioText: r.toFixed(1),
    bandIndex,
    bg: poseBandBg(bandIndex),
    over: p.over,
    seamN: (p.seam && p.seam.length) ? p.seam.length : 0,
    topBone: (p.bones && p.bones.length) ? p.bones[0] : '',
  };
}

export function poseMatches(hay, over, q, overOnly = false) {
  if (overOnly && !(over > 0)) return false;
  const needle = String(q || '').trim().toLowerCase();
  return !needle || String(hay || '').toLowerCase().includes(needle);
}


/* 证据定位记录（part/bone/deg）→ 当前 defect 读数里匹配的姿态下标；-1 表示未找到。 */
export function matchEvidencePose(poses, row) {
  const bone = String((row && row.bone) || '');
  if (!bone || !Array.isArray(poses) || !poses.length) return -1;
  const deg = row && typeof row.deg === 'number' ? row.deg : null;
  const candidates = [];
  poses.forEach((p, i) => {
    if (!p) return;
    const bones = Array.isArray(p.bones) ? p.bones : [];
    if (!bones.includes(bone) && p.bone !== bone) return;
    const pd = typeof p.deg === 'number' ? p.deg : null;
    const exact = deg == null || pd == null || Math.abs(pd - deg) < 1e-6;
    const abs = deg != null && pd != null && Math.abs(Math.abs(pd) - Math.abs(deg)) < 1e-6;
    if (exact || abs) candidates.push({ i, exact, mm: p.max_mm || 0 });
  });
  if (!candidates.length) return -1;
  candidates.sort((a, b) => (Number(b.exact) - Number(a.exact)) || (b.mm - a.mm) || (a.i - b.i));
  return candidates[0].i;
}
