/* 单例 3D 视口的借还：谁用谁借，用完还给形变页；不新建渲染器。 */
export function createViewportController({ $, getTab, getVtab }) {
  let borrower = null;   // null | 'variant' | 'uv' | 'anim'；null = 视口在形变页 #dViewStage（默认家）
  let hostId = null;

  // 画布操作提示随借用方走——写死形变文案会让白模页左上说「点姿态」、左下说「点连通块」。
  const STAGE_HINT = {
    variant: '拖动旋转 · 滚轮缩放 · 点连通块看判据',
    uv: '拖动旋转 · 滚轮缩放 · 顶点色 = UV 密度',
    anim: '拖动旋转 · 滚轮缩放 · 逐帧热力着色',
    defect: '拖动旋转 · 滚轮缩放 · 点姿态自动对准最坏边',
  };
  function setStageHint(who) {
    const h = $('viewport')?.querySelector('.viewport-hint');
    if (!h) return;
    h.textContent = STAGE_HINT[who] || STAGE_HINT.defect;
    h.dataset.stage = who || 'defect';
  }

  const whiteStageActive = () => (getTab() === 'variant' && getVtab() === '3d') || borrower === 'uv';

  // 工作台里视口排在审查条/工具轨之前；无标记的宿主保持旧的追加行为。
  function mountViewport(host, vp) {
    const before = host.querySelector?.('.workbench-review, .workbench-rail');
    if (before) host.insertBefore(vp, before);
    else host.appendChild(vp);
  }

  function borrowViewport(host, who) {
    const vp = $('viewport');
    if (!host || !vp) return false;
    if (borrower && borrower !== who) releaseViewport();
    if (hostId && hostId !== host.id) {
      const old = $(hostId);
      if (old) old.hidden = true;
    }
    mountViewport(host, vp);
    host.hidden = false;
    hostId = host.id;
    borrower = who;
    setStageHint(who);
    if (who === 'variant') {
      $('pane-variant').classList.add('v3d-open');
      $('pane-variant').style.display = 'flex';   // showPane 的内联 block 优先级高于 class
    }
    return true;
  }

  function borrow3DToVariant() {
    return borrowViewport($('v3dHost'), 'variant');
  }

  function releaseViewport() {
    const vp = $('viewport');
    if (!vp || !borrower) return;
    if (borrower === 'variant') {
      $('pane-variant').classList.remove('v3d-open');
      if (getTab() === 'variant') $('pane-variant').style.display = 'block';
    }
    if (hostId) {
      const h = $(hostId);
      if (h) h.hidden = true;
    }
    hostId = null;
    borrower = null;
    const stageCol = $('dStageCol');
    if (stageCol?.prepend) stageCol.prepend(vp);
    else ($('dViewStage') || $('pane-defect'))?.appendChild(vp);
    setStageHint(null);   // 还回形变页：提示跟回家
  }

  function revealVariantViewport() {
    const pane = $('pane-variant'), vp = $('viewport');
    if (!pane || !vp || borrower !== 'variant' || vp.parentElement !== $('v3dHost')
        || getTab() !== 'variant' || getVtab() !== '3d'
        || pane.ownerDocument.defaultView.getComputedStyle(pane).overflowY !== 'auto') return false;
    const r = vp.getBoundingClientRect(), height = pane.clientHeight;
    if (!r.height || !height) return false;
    const top = pane.getBoundingClientRect().top + pane.clientTop;
    const bottom = top + height;
    if ((r.top >= top && r.bottom <= bottom) || (r.top <= top && r.bottom >= bottom)) return false;
    const delta = r.top < top || r.height > height ? r.top - top : r.bottom - bottom;
    const next = Math.max(0, Math.min(pane.scrollHeight - height, Math.round(pane.scrollTop + delta)));
    if (next === pane.scrollTop) return false;
    pane.scrollTop = next;
    return true;
  }

  return {
    borrowViewport,
    borrow3DToVariant,
    revealVariantViewport,
    releaseViewport,
    return3DToDefect: releaseViewport,
    whiteStageActive,
    borrower: () => borrower,
    hostId: () => hostId,
  };
}
