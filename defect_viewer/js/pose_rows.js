// defect_viewer 姿态列表的纯计算边界（拆分第十一批，2026-12-06）——P3 试点第一步（docs/773 §三、docs/1021）。
// 准入线（docs/169）：这里只做「posese 数据 → 呈现字段」的计算，不碰 DOM、不读模块外可变状态。
// 顺序口径（746）：按 max_mm 降序；显示顺序不改 data-pose-index —— 下标始终是 D.poses 的原始下标。
//
// 为什么先抽这一块：`renderPoseList` 里「排序 / 分档 / 文案字段」是纯算术，
// 混在 innerHTML 与事件绑定之间，改一格颜色阈值就得开浏览器看；抽出来之后
// 阈值边界（2/4/8）由 `pose_rows.test.mjs` 钉住，DOM 装配仍留在 app.js，行为零改动。

// 分档阈值与暗色底：暗色底是主题变体、非 STOPS 派生，故保留手写字面量（与 app.js 原注释同）。
export const POSE_BAND_EDGES = [2, 4, 8];
const POSE_BAND_BG = ['#3a331d', '#3d2417', '#3a1d1d', '#3a1430'];

// r = max_mm / gate → 档位下标 0..3。左闭右开：恰好 2.0 进第 2 档（与原三元链一致）。
export function poseBandIndex(r) {
  if (r < 2) return 0;
  if (r < 4) return 1;
  if (r < 8) return 2;
  return 3;
}

export function poseBandBg(index) {
  return POSE_BAND_BG[index] ?? POSE_BAND_BG[POSE_BAND_BG.length - 1];
}

// 排序：max_mm 降序，缺值当 0；Array.prototype.sort 在 Node/浏览器里稳定，同值保持原始先后。
export function poseOrder(poses) {
  return (poses || [])
    .map((p, i) => ({ p, i }))
    .sort((a, b) => (b.p.max_mm || 0) - (a.p.max_mm || 0));
}

// 一行所需的全部呈现字段；字符串拼接与 DOM 属性仍由 app.js 负责（esc / boneName 是它的域）。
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

// 姿态筛选（2026-12-06）：列表从 438 行里找目标，UI 只给一个输入框 + 一个「只看超线」。
// 纯文本匹配（名称/主骨由调用方拼好），大小写不敏感；空查询放行。overOnly 优先于文本。
export function poseMatches(hay, over, q, overOnly = false) {
  if (overOnly && !(over > 0)) return false;
  const needle = String(q || '').trim().toLowerCase();
  return !needle || String(hay || '').toLowerCase().includes(needle);
}
