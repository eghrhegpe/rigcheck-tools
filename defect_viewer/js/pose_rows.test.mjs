// pose_rows.js 的 node 单测（2026-12-06）：纯计算，无 DOM / 无服务。
// 锁三件事：①按 max_mm 降序且同值稳定（原始下标不变）②分档阈值左闭右开
// ③行字段只做搬运，不改数值（ratio/over/seamN/主骨）。
import { poseOrder, poseBandIndex, poseBandBg, poseRowView, poseMatches, matchEvidencePose, pickEvidenceEdge, POSE_BAND_EDGES } from './pose_rows.js';

let pass = 0, fail = 0;
const ok = (cond, label) => {
  if (cond) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}`); }
};
const pose = (o = {}) => ({ label: 'p', max_mm: 10, over: 3, seam: [], bones: [], ...o });

// ---- ① 排序：降序 + 原始下标 + 同值稳定 ----
{
  const order = poseOrder([pose({ max_mm: 5 }), pose({ max_mm: 18 }), pose({ max_mm: 12 })]);
  ok(order.map(x => x.i).join(',') === '1,2,0', '按 max_mm 降序，i 是 D.poses 原始下标');
  ok(order[0].p.max_mm === 18, '第一行是最坏的那条');
}
{
  const order = poseOrder([pose({ max_mm: 7 }), pose({ max_mm: 7 }), pose({ max_mm: 9 })]);
  ok(order.map(x => x.i).join(',') === '2,0,1', '同值保持原始先后（稳定排序）');
}
{
  ok(poseOrder([]).length === 0, '空数组 → 空');
  ok(poseOrder(undefined).length === 0, '缺 poses → 空，不抛');
  const order = poseOrder([pose({ max_mm: 4 }), pose({ max_mm: undefined })]);
  ok(order.map(x => x.i).join(',') === '0,1', 'max_mm 缺值当 0（沉底，不 NaN 乱序）');
}

// ---- ② 分档：左闭右开，边界逐格验 ----
{
  const cases = [
    [0, 0], [1.99, 0], [2, 1], [3.99, 1], [4, 2], [7.99, 2], [8, 3], [99, 3],
  ];
  ok(cases.every(([r, want]) => poseBandIndex(r) === want), 'r<2 / <4 / <8 / ≥8 四档边界（2/4/8 各归高挡）');
  ok(POSE_BAND_EDGES.join(',') === '2,4,8', '阈值常量就是 2/4/8');
  ok(poseBandBg(0) === '#3a331d' && poseBandBg(3) === '#3a1430', '档位底色与原手写三元链一致');
  ok(poseBandBg(99) === '#3a1430', '越界下标落到最后一档，不返回 undefined');
}

// ---- ③ 行字段：只搬运，不改数 ----
{
  const p = pose({ max_mm: 18, over: 12, seam: [1, 2, 3], bones: ['DEF-spine', 'DEF-hip'] });
  const v = poseRowView(p, 9);
  ok(Math.abs(v.ratio - 2) < 1e-9, 'ratio = max_mm / gate');
  ok(v.ratioText === '2.0' && v.bandIndex === 1, '1 位小数文案 + 档位与 ratio 同步');
  ok(v.over === 12 && v.seamN === 3 && v.topBone === 'DEF-spine', 'over/缝样数/主骨原样搬运');
  ok(v.bg === '#3d2417', '2.0× 落第 2 档底色');
}
{
  const v = poseRowView(pose({ seam: [], bones: [] }), 9);
  ok(v.seamN === 0 && v.topBone === '', '无接缝/无骨时给空值，DOM 侧据此省掉那一段文案');
}
{
  const v = poseRowView(pose({ max_mm: 9 }), 9);
  ok(v.ratioText === '1.0' && v.bandIndex === 0, '正好 1.0× 不进高挡（与三元链 < 2 一致）');
}

// ---- ④ 筛选：空查询放行 / 大小写不敏感 / overOnly 优先 ----
{
  ok(poseMatches('Stand_A · DEF-spine', 0, '', false), '空查询放行');
  ok(poseMatches('Stand_A · DEF-spine', 0, 'stand', false), '名称匹配不分大小写');
  ok(poseMatches('Stand_A · DEF-spine', 0, 'def-spine', false), '主骨匹配');
  ok(!poseMatches('Stand_A · DEF-spine', 0, 'walk', false), '不匹配返回 false');
  ok(!poseMatches('Stand_A', 0, '', true), 'overOnly 只看超线：0 边拒绝');
  ok(poseMatches('Stand_A', 1, '', true), 'overOnly 只看超线：>0 放行');
  ok(!poseMatches('Walk', 3, 'stand', true), 'overOnly 与文本同时满足才放行');
  ok(poseMatches('  Stand  ', 0, '  sTaNd ', false), '查询两端空格忽略');
}

// ---- ⑤ 证据定位：骨+角度匹配，优先同号/高形变 ----
{
  const poses = [
    pose({ bone: 'DEF-thigh.R', bones: ['DEF-thigh.R'], deg: -60, max_mm: 20 }),
    pose({ bone: 'DEF-thigh.R', bones: ['DEF-thigh.R'], deg: 60, max_mm: 81 }),
    pose({ bone: 'DEF-thigh.L', bones: ['DEF-thigh.L'], deg: 60, max_mm: 99 }),
  ];
  ok(matchEvidencePose(poses, { bone: 'DEF-thigh.R', deg: 60 }) === 1, '同骨同号角度命中且优先正号');
  ok(matchEvidencePose(poses, { bone: 'DEF-thigh.R', deg: -60 }) === 0, '负角度命中对应姿态');
  ok(matchEvidencePose(poses, { bone: 'DEF-spine', deg: 60 }) === -1, '骨不匹配返回 -1，不蹭其他骨');
  ok(matchEvidencePose(poses, { bone: 'DEF-thigh.R' }) === -1, '证据缺角度不自动选姿态');
  ok(matchEvidencePose([poses[0]], { bone: 'DEF-thigh.R', deg: 60 }) === -1, '只有反号角度不自动选姿态');
  ok(matchEvidencePose([{...poses[1], deg: undefined, max_mm: 900}, poses[1]], { bone: 'DEF-thigh.R', deg: 60 }) === 1, '缺角度的高读数不能压过正确姿态');
  ok(matchEvidencePose([poses[1], {...poses[1], axis: 'Z'}], { bone: 'DEF-thigh.R', deg: 60 }) === -1, '没有唯一的同骨同号姿态不自动选');
  ok(matchEvidencePose([poses[1], {...poses[1], bones: ['DEF-thigh.R', 'DEF-spine']}], { bone: 'DEF-thigh.R', deg: 60 }) === 0, '排除多骨联动的近似姿态');
  ok(matchEvidencePose([], { bone: 'DEF-thigh.R', deg: 60 }) === -1, '空姿态表返回 -1');
  ok(matchEvidencePose([{bones:['DEF-thigh.R'],bone:'DEF-thigh.R',deg:60,z:60}, {bones:['DEF-thigh.R'],bone:'DEF-thigh.R',deg:60,z:-60}],
    { bone: 'DEF-thigh.R', deg: 60, deg_z: -60 }) === 1, '同骨同号不同 Z 轴时用 deg_z 唯一命中');
}

// ---- ⑥ 证据边聚焦：exact / fallback / unavailable 三态 ----
{
  const edges = [[0, 1, 12, 'spine', 'hip'], [2, 3, 5, 'upperarm_L', 'spine']];
  ok(pickEvidenceEdge(edges, 'upperarm_L').state === 'exact', '命中目标骨骼边 → exact');
  ok(pickEvidenceEdge(edges, 'upperarm_L').edge[0] === 2, 'exact 返回目标骨骼边而不是第一条');
  ok(pickEvidenceEdge(edges, 'DEF-thigh.R').state === 'fallback', '未命中目标骨 → fallback');
  ok(pickEvidenceEdge(edges, 'DEF-thigh.R').edge[0] === 0, 'fallback 明确退回第一条边');
  ok(pickEvidenceEdge([], 'upperarm_L').state === 'unavailable', '没有边 → unavailable');
  ok(pickEvidenceEdge(null, 'upperarm_L').state === 'unavailable', '缺 edges → unavailable');
}

console.log(`\n${pass} 通过 / ${fail} 失败`);
process.exit(fail ? 1 : 0);
