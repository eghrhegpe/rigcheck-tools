/* 姿态排序分档。 */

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


export function matchEvidencePose(poses, row) {
  const bone = row?.bone, deg = row?.deg;
  if (!bone || bone === '—' || !Number.isFinite(deg) || !Array.isArray(poses)) return -1;
  let candidate = -1;
  for (const [i, p] of poses.entries()) {
    const bones = new Set([p?.bone, ...(Array.isArray(p?.bones) ? p.bones : [])].filter(Boolean));
    if (bones.size !== 1 || !bones.has(bone) || !Number.isFinite(p?.deg) || Math.abs(p.deg - deg) >= 1e-6) continue;
    if (Number.isFinite(row?.deg_z) && Number.isFinite(p?.z) && Math.abs(p.z - row.deg_z) >= 1e-6) continue;
    if (candidate >= 0) return -1;
    candidate = i;
  }
  return candidate;
}


/* 证据定位聚焦：优先命中目标骨骼的边；退回其他边必须标 fallback，不得冒充 exact。 */
export function pickEvidenceEdge(edges, bone) {
  if (!Array.isArray(edges) || !edges.length) return {state: "unavailable", edge: null};
  const exact = edges.find(r => Array.isArray(r) && (r[3] === bone
    || (typeof r[4] === "string" && r[4] === bone)));
  if (exact) return {state: "exact", edge: exact};
  return {state: "fallback", edge: edges[0]};
}
