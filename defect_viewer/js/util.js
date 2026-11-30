// defect_viewer 纯工具层（拆分第一批，docs/166 后续）——从 app.js 原样外提，行为零改动。
// 准入标准：不读模块顶层可变状态（D/stat/gate/curAsset…）、无副作用。
// 依赖状态的函数（sevCss/assetVisual/loadJson/paintStamp…）留在 app.js，别顺手搬进来。
// 注意本文件的 import 图：只允许依赖浏览器全局（document/fetch），不得反向 import app.js。

// 文本一律过 esc() 再进 innerHTML（R13-F9）：资产名/文件名/探针原文里出现引号或尖括号时，
// 拼串版本会静默截断 DOM 或把文本当标签吃掉。
export const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
// 数值呈现统一到 0.01mm：探针给多少位就存多少位，界面不该把 20.736934591136905mm 原样吐出来
// （动作帧导出没有 round，静态姿态扫描已 round 到 0.01——两种读数在同一页看着像两种精度）。
export const fmtMm = v => (typeof v === 'number' ? String(Math.round(v * 100) / 100) : (v ?? '—'));
// 骨名两种形态：静态姿态扫描的 bones 是字符串数组（'DEF-spine'），
// 动作帧导出的是对象数组（{bone, acc_mm, edges, bbox}，anim_defect_export）。
// 只认一种就会在另一种读数上渲染出「[object Object]」或「undefinedmm/undefined边」。
export const boneName = b => (typeof b === 'string' ? b : (b && b.bone) || '');
// 图层开关 id 全集：URL 的 ?off= 与状态快照的 layers 都按这张表走（改开关清单只改这里）。
// 顺序 = index.html 里的勾选顺序，读数与快照都稳定。
export const TOGGLE_IDS = ['tMesh', 'tHeat', 'tComp', 'tSus', 'tWire', 'tDef', 'tSeam', 'tXray', 'tPosed', 'tAll'];

// 数据时点：读数/缓存的拉取时刻统一格式化，别让用户猜「这是刚跑的还是早上的」
// 用本地时间（toISOString 是 UTC，和 status 的 +08:00 差八小时，看着像昨天的数）
export const when = t => {
  if (!t) return '—';
  const d = new Date(t * 1000), p = n => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
};

// 非 defect 导出（体检/轮廓对照等 B 层读数）没有网格键，全补缺省——后面 geometry 代码才不会炸
export function normalizeD(d) {
  d.poses = d.poses || [];            // 缺 poses 键的旧/坏数据归一化，防 TypeError 白屏
  for (const k of ['positions', 'triangles', 'edges', 'uvs', 'severity', 'components', 'textures']) {
    if (d[k] == null) d[k] = [];
  }
  return d;
}
export const emptyD = () => normalizeD({ poses: [], positions: [], triangles: [], edges: [],
  severity: [], components: [], textures: [], seam_pairs_total: 0, gate_mm: null });

export const RENDER_ROLE = { cover: 'cover', basis: 'design_basis' };
// 180：台账「超线边」原先取自 asset.json 的 worst[:5] 求和（manifest 截断），实测低报 3.6~16 倍。
// status_scan 现在带 over（探针 all_poses 全量真值）/ over_worst5 / over_src——这里只按字段给数与口径，
// 存量 asset.json 没固化 over_total 时返回 total:false，由界面标「最坏 N 姿态合计」而不是冒充总数。
export const deformOver = ds => !ds ? null
  : ds.over != null ? { n: ds.over, total: true }
  : ds.over_worst5 != null ? { n: ds.over_worst5, total: false } : null;
export function renderOf(a, role) {
  return ((a?.renders) || []).find(r => r.role === role && r.available) || null;
}
export function imgTag(entry, alt, extra = '') {
  if (!entry?.url) return '';
  return `<img src="${encodeURI(entry.url)}" alt="${esc(alt)}" ${extra}
    onerror="this.style.display='none'">`;
}
export function statusClass(st) {
  st = (st || '').toUpperCase();
  if (st === 'PASS') return 'pass';
  if (st === 'PASS_WITH_LIMITS' || st === 'MISSING') return 'warn';
  if (st === 'BLOCKED' || st === 'FAIL') return 'fail';
  return '';
}
export function statusLabel(st) {
  return ({PASS:'通过',PASS_WITH_LIMITS:'超标带限制',BLOCKED:'阻断',FAIL:'失败',MISSING:'缺文件'})[(st || '').toUpperCase()] || st || '未知';
}

// v3：model_dirs.objs 可能是相对子路径（智能网格/x.obj）——stem 一律取文件名，
// 与读数文件名契约 <件名>_parts.json 同口径（2026-11-30 契约修复）。
export const stemOf = n => (n || '').split('/').pop().split('\\').pop().replace(/\.obj$/i, '');
