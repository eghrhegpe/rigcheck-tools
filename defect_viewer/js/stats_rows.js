/* 读数面板的行表：数据加元数据算出每一行，阈值只有一份。 */
import { esc, fmtMm, when } from './util.js';
import { seamSummary, poseSummary, gateSummary } from './defect_summary.js';

export const GATE_DIFF_EPS = 0.05;

const baseName = p => String(p ?? '').split(/[\\/]/).pop();

export function statsRows(args) {
  const { D, dm = {}, curAssetDir, ga, gate, gateSrc, sevCss } = args || {};
  const rows = [];
  const num = n => (typeof n === 'number' ? n.toLocaleString() : String(n ?? '—'));

  rows.push({ key: 'data', label: '数据', raw: true,
    value: esc(baseName(D.glb || D.source)) + (D.mode === 'structure' ? '（结构模式）' : '') });

  const assetOk = dm.asset === curAssetDir;
  rows.push({ key: 'asset', label: '归属',
    value: `<b style="color:${assetOk ? '#7bd88f' : '#ffb347'}">${esc(dm.asset || '未知')}</b>`
      + (assetOk ? '' : ' ⚠ 与当前资产不一致') });

  const gs = gateSummary(D, ga, gate, gateSrc);
  rows.push({ key: 'gate', label: 'gate', value: gs.value, unit: gs.note });

  const gateGap = (ga?.gate_mm && D.gate_mm)
    ? Math.abs(Math.round((ga.gate_mm - D.gate_mm) * 1000) / 1000) : 0;
  const gateDiff = !!(ga?.gate_mm && D.gate_mm && gateGap > GATE_DIFF_EPS);
  if (gateDiff)
    rows.push({ key: 'gateDiff', label: '口径差',
      value: `<b class="warn">本页比率按读数 gate ${D.gate_mm}mm ≠ 指针件 ${ga.gate_mm}mm</b>` });

  rows.push({ key: 'probe', label: '探针',
    value: `${dm.probe_name ? esc(dm.probe_name) : '无'}${dm.skips ? ` <span class="warn">跳过 ${esc(dm.skips)}</span>` : ''}` });

  rows.push({ key: 'verts', label: '顶点', value: num(D.n_verts) });
  rows.push({ key: 'components', label: '连通块', value: String(D.component_count ?? '—') });
  rows.push({ key: 'seamPairs', label: '接缝对（静息）', value: num(D.seam_pairs_total ?? 0) });

  const seam = seamSummary(D);
  rows.push({ key: 'seamWorst', label: '最坏滑移', value: seam.text, unit: seam.note });

  const ps = poseSummary(D, gate);
  rows.push({ key: 'posed', label: '变形快照', value: num(ps.posedCount), unit: '姿态（变形形态层）' });
  if (ps.count) {
    rows.push({ key: 'poses', label: '导出姿态',
      value: `${ps.count}｜最坏 <span style="color:${sevCss ? sevCss(ps.worst?.max_mm) : 'inherit'}">${ps.maxMmText}</span>`,
      unit: `mm / ${ps.worst?.over ?? '—'} 边` });
  } else if (dm.poses_selected) {
    rows.push({ key: 'poses', label: '导出姿态', raw: true,
      value: `<span class="warn">清单 ${esc(dm.poses_selected)} 条却 0 跑成（探针骨架与本件骨名对不上，空读数≠无超线）</span>` });
  } else {
    rows.push({ key: 'poses', label: '导出姿态', raw: true, value: '无（结构模式）' });
  }

  rows.push({ key: 'mtime', label: '读数时点', raw: true, value: dm.mtime ? when(dm.mtime) : '—' });

  return { rows, posesCount: ps.count, posedCount: ps.posedCount };
}

export function statsRowHtml(r) {
  return `<div class="row"><span>${esc(r.label)}</span>`
    + `<b${r.raw ? ' style="font-weight:400"' : ''}>${r.value}${r.unit ? `<i> ${esc(r.unit)}</i>` : ''}</b></div>`;
}
