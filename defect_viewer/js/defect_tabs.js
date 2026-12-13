/* 形变页的 tab：声明与 DOM 对账，键盘可以左右切换。 */
import { esc, fmtMm, boneName, ratioOf } from './util.js';
import { poseChartHtml } from './pose_chart.js';
import { D_TAB_SPECS, C_TAB_SPECS, D_TAB_BY_KEY } from './configs.js';

export function createDefectTabs(ctx) {
  const { $, D, gate, sevCss, poseLabel, setDefectTab, selectPose, resize,
    renderDefectOverview, renderEdgeTable } = ctx;

  let _poseHotOnly = false;

  function auditDefectTabs() {
    const bad = [], ids = new Set();
    for (const s of D_TAB_SPECS) {
      ids.add(s.id);
      const b = $(s.id);
      if (!b) { bad.push(`缺按钮 #${s.id}`); continue; }
      if (b.dataset.testid !== s.testid) bad.push(`#${s.id} testid=${b.dataset.testid}，声明是 ${s.testid}`);
      if (b.getAttribute('aria-controls') !== s.panel) bad.push(`#${s.id} aria-controls=${b.getAttribute('aria-controls')}，声明是 ${s.panel}`);
      if ($(s.panel)?.getAttribute('role') !== 'tabpanel') bad.push(`#${s.panel} 缺 role=tabpanel`);
    }
    document.querySelectorAll('#dTabs button.vt').forEach(b => {
      if (!ids.has(b.id)) bad.push(`DOM 里多出未登记的 tab #${b.id || '(无 id)'}`);
    });
    if (bad.length) console.warn('[163] 形变页 tab 声明与 DOM 不一致：' + bad.join('；'));
    return bad;
  }

  function auditCritTabs() {
    const bad = [], ids = new Set();
    for (const s of C_TAB_SPECS) {
      ids.add(s.id);
      const b = $(s.id);
      if (!b) { bad.push(`缺按钮 #${s.id}`); continue; }
      if (b.dataset.testid !== s.testid) bad.push(`#${s.id} testid=${b.dataset.testid}，声明是 ${s.testid}`);
      if (b.getAttribute('aria-controls') !== s.panel) bad.push(`#${s.id} aria-controls=${b.getAttribute('aria-controls')}，声明是 ${s.panel}`);
      if ($(s.panel)?.getAttribute('role') !== 'tabpanel') bad.push(`#${s.panel} 缺 role=tabpanel`);
    }
    document.querySelectorAll('.ctabs button.vt').forEach(b => {
      if (!ids.has(b.id)) bad.push(`DOM 里多出未登记的 tab #${b.id || '(无 id)'}`);
    });
    if (bad.length) console.warn('[196] 锐评工作区 tab 声明与 DOM 不一致：' + bad.join('；'));
    return bad;
  }

  function wireDefectTabs() {
    const bar = $('dTabs');
    if (!bar || bar.dataset.wired) return;
    bar.dataset.wired = '1';
    for (const s of D_TAB_SPECS) {
      const b = $(s.id); if (!b) continue;
      b.onclick = () => setDefectTab(s.key);
    }
    bar.addEventListener('keydown', e => {
      const specs = D_TAB_SPECS.filter(s => { const b = $(s.id); return b && !b.disabled; });
      const btns = specs.map(s => $(s.id));
      const i = btns.indexOf(document.activeElement);
      if (i < 0) return;
      let j = i;
      if (e.key === 'ArrowRight') j = (i + 1) % btns.length;
      else if (e.key === 'ArrowLeft') j = (i - 1 + btns.length) % btns.length;
      else if (e.key === 'Home') j = 0;
      else if (e.key === 'End') j = btns.length - 1;
      else return;
      e.preventDefault();
      btns[j].focus();
      if (specs[j].key !== ctx.dTab()) setDefectTab(specs[j].key);
    });
    window.__dTabAudit = auditDefectTabs();
  }

  function renderPoseBar() {
    const el = $('poseBar');
    if (!el) return;
    const p = D().poses && D().poses[ctx.selPose()];
    if (!p) { el.textContent = '未选姿态'; return; }
    const bone = (p.bones && p.bones.length) ? ` <span class="pose-bone">· 主骨 ${esc(boneName(p.bones[0]))}</span>` : '';
    el.innerHTML = `当前姿态 <b>${esc(poseLabel(p))}</b> · <b style="color:${sevCss(p.max_mm)}">${fmtMm(p.max_mm)}mm</b>`
      + `（${ratioOf(p.max_mm, gate())}×gate）· ${p.over} 条超线边${bone}`;
  }

  function renderPoseTable(poses, g, selPose, worst) {
    const tb = $('dPoseTable'), cnt = $('dPoseCount');
    if (!tb) return;
    const order = poses.map((p, i) => ({ p, i }))
      .sort((a, b) => (b.p.max_mm || 0) - (a.p.max_mm || 0));
    const shown = _poseHotOnly ? order.filter(x => (x.p.max_mm || 0) >= g) : order;
    const full = Math.max(...order.map(x => x.p.max_mm || 0), g, 0);
    const rows = shown.map(({ p, i }) => {
      const mm = p.max_mm || 0;
      const hot = mm >= g;
      const bone = p.bones?.[0] ? boneName(p.bones[0]) : '—';
      const seam = p.seam_over != null ? p.seam_over.toLocaleString() : '—';
      const seamN = (p.seam || []).length;
      const seamTop = D().top_seam ?? 200;
      const mmText = `${fmtMm(mm)} mm`;
      const ratio = ratioOf(mm, g);
      const detail = `${poseLabel(p)}：最坏 ${mmText}，${ratio}×gate，超线边 ${p.over}，`
        + `接缝超线 ${seam}${p.seam_over == null ? '（老读数无全量真值，重出 defect 补）' : ''}，`
        + `接缝样本 ${seamN}（top-${seamTop} 非全量），主骨 ${bone}`;
      return {
        i, mm, hot, sel: i === selPose,
        label: esc(poseLabel(p)),
        color: hot ? '#ff6b6b' : sevCss(mm, g),
        mmText, ratioText: `${ratio}×`, overText: String(p.over ?? 0),
        seamText: seam, seamNText: String(seamN), seamTop, bone: esc(bone),
        aria: esc(`${detail}，进 3D 定位`), title: esc(detail),
      };
    });
    const hotN = order.filter(x => (x.p.max_mm || 0) >= g).length;
    const tools = order.length ? `<div class="pc-tools" role="group" aria-label="姿态排行筛选">`
      + `<button type="button" class="pc-filter${_poseHotOnly ? ' on' : ''}" data-testid="vw-pose-hot-filter"`
      + ` aria-pressed="${_poseHotOnly}">${_poseHotOnly ? '显示全部' : '仅看超线'}</button>`
      + `<span class="pc-tools-note">${_poseHotOnly
        ? `${shown.length}/${order.length} 姿态超线`
        : `${order.length} 姿态 · 超线 ${hotN} 个`}</span></div>` : '';
    tb.innerHTML = tools + (shown.length
      ? poseChartHtml({ rows, gate: g, scaleMax: full, selPose,
        gateText: esc(`${fmtMm(g)}mm`), fullText: esc(`${fmtMm(full)}mm`) })
      : `<div class="dempty empty-state in-table">${order.length
        ? '本读数没有超线姿态，点「显示全部」看全量。'
        : '本读数 0 姿态（结构模式）。要看形变级读数，重出带 <code>--poses</code> 的 defect（资产控制台：台账 → 进门分析 → 出 defect 数据）。'}</div>`);
    const filter = tb.querySelector('.pc-filter');
    if (filter) filter.onclick = () => { _poseHotOnly = !_poseHotOnly; renderPoseTable(poses, g, selPose, worst); };
    tb.querySelectorAll('button.pc-row').forEach(btn => {
      btn.onclick = () => { setDefectTab('3d'); selectPose(Number(btn.dataset.poseIndex)); };
    });
    if (cnt) cnt.textContent = poses.length ? `${poses.length} 个姿态 · 最坏 ${fmtMm(worst.max_mm)}mm` : '0 个姿态';
  }

  return { auditDefectTabs, auditCritTabs, wireDefectTabs, renderPoseBar, renderPoseTable };
}