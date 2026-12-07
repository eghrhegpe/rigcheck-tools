/* 单例 3D 视口的借还：谁用谁借，用完还给形变页；不新建渲染器。 */
export function createViewportController({ $, getTab, getVtab }) {
  let borrower = null;   // null | 'variant' | 'uv' | 'anim'；null = 视口在形变页 #dViewStage（默认家）
  let hostId = null;

  const whiteStageActive = () => (getTab() === 'variant' && getVtab() === '3d') || borrower === 'uv';

  function borrowViewport(host, who) {
    const vp = $('viewport');
    if (!host || !vp) return false;
    if (borrower && borrower !== who) releaseViewport();
    if (hostId && hostId !== host.id) {
      const old = $(hostId);
      if (old) old.hidden = true;
    }
    host.appendChild(vp);
    host.hidden = false;
    hostId = host.id;
    borrower = who;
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
    ($('dViewStage') || $('pane-defect')).appendChild(vp);
  }

  return {
    borrowViewport,
    borrow3DToVariant,
    releaseViewport,
    return3DToDefect: releaseViewport,
    whiteStageActive,
    borrower: () => borrower,
    hostId: () => hostId,
  };
}
