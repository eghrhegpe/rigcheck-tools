/* js/pose_chart.js — 形变姿态排行：横向条形图 + gate 阈值线（2026-12-04）。
   动机：单份 anim 读数最多 123 姿态 × 8 列纯数字（animdefect_fangnai_seamverify），
   一屏读不出「哪几姿态超线、超多少」。改成图找异常 + 行内数值保精确：
   条长 = 最坏 mm（线性），竖线 = gate，红 = 超线；点行仍进 3D（绑定在 app.js）。

   边界：纯渲染模块，不读 app 顶层可变状态；格式化与严重度色由调用方注入。
   契约：vw-defect-pose-row + data-pose-index 原样保留，不动 #dPoseTable 容器。 */

/**
 * @param {object} o
 * @param {Array}  o.rows      已排好序的行；每项 {i,label,mm,hot,color,sel,mmText,ratioText,overText,seamText,bone,aria,title}
 *                             字符串字段由调用方 esc 过，本模块只拼模板。
 * @param {number} o.gate      gate mm
 * @param {number} o.scaleMax  条形满格参考（通常取全量最坏 mm）
 * @param {number} o.selPose   当前选中姿态下标（高亮行；调用方 defect_tabs.js 传入）
 * @param {string} o.gateText  gate 标注文案（已 esc）
 * @param {string} o.fullText  满格标注文案（已 esc）
 */
export function poseChartHtml(o) {
  const rows = o.rows || [];
  const gate = Number(o.gate) || 0;
  // 1.08 留边：gate 线不贴右缘，超线姿态的条也能看出来超过多少
  const scale = Math.max(Number(o.scaleMax) || 0, gate, 1e-9) * 1.08;
  const gp = Math.min(100, gate / scale * 100);

  const body = rows.map(r => {
    const pct = Math.max(0, Math.min(100, (Number(r.mm) || 0) / scale * 100));
    const cls = ['pc-row', r.hot ? 'hot' : '', r.sel ? 'sel' : ''].filter(Boolean).join(' ');
    return `<button type="button" class="${cls}" data-testid="vw-defect-pose-row" data-pose-index="${r.i}"`
      + ` aria-label="${r.aria}" title="${r.title}">`
      + `<span class="pc-nm">${r.label}</span>`
      + `<span class="pc-track"><span class="pc-fill" style="width:${pct.toFixed(1)}%;background:${r.color}"></span>`
      + `<i class="pc-gate" style="left:${gp.toFixed(1)}%"></i></span>`
      + `<span class="pc-vals"><b class="pc-mm">${r.mmText}</b><span class="pc-ratio">${r.ratioText}</span>`
      + `<span>超线 ${r.overText}</span><span>接缝 ${r.seamText}</span>`
      + `<span class="pc-sample" title="top-${r.seamTop} 导出样本，非全量">样本 ${r.seamNText}</span>`
      + `<span class="pc-bone">${r.bone}</span></span>`
      + `<span class="pc-go" aria-hidden="true">→</span></button>`;
  }).join('');

  return `<div class="pose-chart" role="group" aria-label="姿态排行：条长为最坏形变，竖线为 gate，红色为超线">`
    + `<div class="pc-head" aria-hidden="true">`
    + `<span class="pc-nm">姿态</span>`
    + `<span class="pc-track"><i class="pc-gate-tip" style="left:${gp.toFixed(1)}%"`
    + ` data-label="gate ${o.gateText || gate}"></i></span>`
    + `<span class="pc-vals">最坏 / ×gate / 超线边 / 接缝超线 / 接缝样本 / 主骨</span><span class="pc-go"></span></div>`
    + `<div class="pc-rows" role="list">${body}</div>`
    + `<div class="pc-foot" aria-hidden="true">条长 = 最坏 mm（线性，满格 ${o.fullText || '—'}） · 竖线 = gate · 红 = 超线 · 点行进 3D 定位</div>`
    + `</div>`;
}
