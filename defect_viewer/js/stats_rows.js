// 读数面板（#stats）的行模型（拆分第十二批，2026-12-06）——P3 试点第二步（docs/773 §三、docs/1023）。
// 准入线（docs/169）：只做「读数 D + 元数据 → 行表」的计算，不碰 DOM、不读模块外可变状态；
// 需要状态的东西（sevCss 的四档色、当页 gate）一律由调用方注入。
//
// 抽它的理由与 pose_rows 同：这里 12 行里有 5 个判据是「看着简单、改一行就错」的——
//   · 结构模式后缀、gate 口径差 0.05 的严格大于、接缝最坏「全量真值 vs 仅样本」的分叉、
//     清单 N 条却 0 跑成的空读数提示、posed_positions 的计数口径。
// 它们原先夹在 innerHTML 模板里，只能靠开浏览器比对；现在行表由 stats_rows.test.mjs 钉住。
import { esc, fmtMm, worstPose, when } from './util.js';

// gate 口径差判据（R「本页比率按读数 gate ≠ 指针件」）：0.05mm 以上才算差，等于不算。
export const GATE_DIFF_EPS = 0.05;

const baseName = p => String(p ?? '').split(/[\\/]/).pop();

export function statsRows({ D, dm = {}, curAssetDir, ga, gate, gateSrc, sevCss }) {
  const rows = [];
  const num = n => (typeof n === 'number' ? n.toLocaleString() : String(n ?? '—'));

  // 1) 数据文件名（+ 结构模式后缀）
  rows.push({ key: 'data', label: '数据', raw: true,
    value: esc(baseName(D.glb || D.source)) + (D.mode === 'structure' ? '（结构模式）' : '') });

  // 2) 归属：与当前资产一致才绿，否则黄 + 一句「不一致」
  const assetOk = dm.asset === curAssetDir;
  rows.push({ key: 'asset', label: '归属',
    value: `<b style="color:${assetOk ? '#7bd88f' : '#ffb347'}">${esc(dm.asset || '未知')}</b>`
      + (assetOk ? '' : ' ⚠ 与当前资产不一致') });

  // 3) gate + 来源（身高取本读数，缺则指针件）
  rows.push({ key: 'gate', label: 'gate', value: String(gate),
    unit: `mm（${gateSrc}·身高 ${D.height_m ?? ga?.height_m ?? '?'}m × 0.9%）` });

  // 4) 口径差：只在两边都有值且超过 0.05mm 时出现
  // 先按 0.001mm 归整再比：9 与 9.05 的 IEEE754 差是 0.05000000000000071，
  // 直接 `> 0.05` 会让「恰好差 0.05」被判成口径差——注释写的是「等于不算」。
  const gateGap = (ga?.gate_mm && D.gate_mm)
    ? Math.abs(Math.round((ga.gate_mm - D.gate_mm) * 1000) / 1000) : 0;
  const gateDiff = !!(ga?.gate_mm && D.gate_mm && gateGap > GATE_DIFF_EPS);
  if (gateDiff)
    rows.push({ key: 'gateDiff', label: '口径差',
      value: `<b class="warn">本页比率按读数 gate ${D.gate_mm}mm ≠ 指针件 ${ga.gate_mm}mm</b>` });

  // 5) 探针：名字缺省写「无」；跳过件数是黄色附注
  rows.push({ key: 'probe', label: '探针',
    value: `${dm.probe_name ? esc(dm.probe_name) : '无'}${dm.skips ? ` <span class="warn">跳过 ${esc(dm.skips)}</span>` : ''}` });

  // 6-8) 拓扑三行
  rows.push({ key: 'verts', label: '顶点', value: num(D.n_verts) });
  rows.push({ key: 'components', label: '连通块', value: String(D.component_count ?? '—') });
  rows.push({ key: 'seamPairs', label: '接缝对（静息）', value: num(D.seam_pairs_total ?? 0) });

  // 9) 最坏滑移：全量真值优先（seam_worst_mm 存在，**0 也算存在**），否则退样本最大并明写
  const seamFull = D.seam_worst_mm != null;
  let seamWorstText, seamWorstUnit;
  if (seamFull) {
    seamWorstText = `${fmtMm(D.seam_worst_mm)}mm`;
    seamWorstUnit = `全量真值 · 超线对 ${num(D.seam_over_total ?? 0)}`;
  } else {
    const mms = (D.poses || []).flatMap(p => (p.seam || []).map(s => s[2]));
    seamWorstText = mms.length ? `${Math.max(...mms).toFixed(1)}mm` : '—';
    seamWorstUnit = '仅导出样本最大（老读数；重出 defect 出全量）';
  }
  rows.push({ key: 'seamWorst', label: '最坏滑移', value: seamWorstText, unit: seamWorstUnit });

  // 10) 变形快照计数（posed_positions 才算）
  const posedCount = (D.poses || []).filter(p => p.posed_positions).length;
  rows.push({ key: 'posed', label: '变形快照', value: num(posedCount), unit: '姿态（变形形态层）' });

  // 11) 导出姿态：有姿态 → 条数 + 最坏（按 sevCss 上色）；0 条但清单有 → 明说空读数不是没超线
  const poses = D.poses || [];
  const wp = worstPose(poses);
  if (poses.length) {
    rows.push({ key: 'poses', label: '导出姿态',
      value: `${poses.length}｜最坏 <span style="color:${sevCss ? sevCss(wp?.max_mm) : 'inherit'}">${fmtMm(wp?.max_mm)}</span>`,
      unit: `mm / ${wp?.over ?? '—'} 边` });
  } else if (dm.poses_selected) {
    rows.push({ key: 'poses', label: '导出姿态', raw: true,
      value: `<span class="warn">清单 ${esc(dm.poses_selected)} 条却 0 跑成（探针骨架与本件骨名对不上，空读数≠无超线）</span>` });
  } else {
    rows.push({ key: 'poses', label: '导出姿态', raw: true, value: '无（结构模式）' });
  }

  // 12) 读数时点
  rows.push({ key: 'mtime', label: '读数时点', raw: true, value: dm.mtime ? when(dm.mtime) : '—' });

  return { rows, posesCount: poses.length, posedCount };
}

// 行 → `<div class="row">` 片段。模板与拆前 app.js 逐字符一致（raw = 值本身自带标签）。
export function statsRowHtml(r) {
  return `<div class="row"><span>${esc(r.label)}</span>`
    + `<b${r.raw ? ' style="font-weight:400"' : ''}>${r.value}${r.unit ? `<i> ${esc(r.unit)}</i>` : ''}</b></div>`;
}
