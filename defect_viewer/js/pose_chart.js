/* 姿态排行画成条形图：条长是最坏形变，竖线是阈值，点行仍进 3D。 */

export function poseChartHtml(o) {
  const rows = o.rows || [];
  const gate = Number(o.gate) || 0;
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
