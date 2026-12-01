// defect_viewer 右侧抽屉 UI 域（拆分第五批，2026-11-30）——从 app.js 原样外提。
// 203：检查器 tab 整个删除（100% 复读别处读数），抽屉回归纯资产库，无 tab 状态。
// 跨域依赖全部走 deps 注入：$ 选择器、escapeTail（Escape 关抽屉后对 $tip 兜底关闭）。
/* 右侧抽屉 = 资产库单一面板（不再有检查器 tab）。顶栏一个按钮控制开合。
   开合要同时管四件事：CSS 状态、inert（否则收起时里面的按钮仍能被 Tab 到）、
   aria-expanded / aria-hidden（读屏要知道开没开），以及焦点交还给触发按钮。 */
import { FOCUSABLE_SEL } from './configs.js';

export function createUi(deps) {
  const { $, escapeTail } = deps;

  const focusablesIn = (root) => [...root.querySelectorAll(FOCUSABLE_SEL)]
    .filter(el => !el.closest('[inert]') && (el.offsetWidth || el.offsetHeight || el.getClientRects().length));

  function setDrawer(open) {
    const d = $('drawer');
    d.classList.toggle('closed', !open);
    d.toggleAttribute('inert', !open);
    d.setAttribute('aria-hidden', open ? 'false' : 'true');
    $('btnDrawer').setAttribute('aria-expanded', open ? 'true' : 'false');
    $('btnDrawer').textContent = open ? '收起面板' : '资产库';
    if (open) focusablesIn(d)[0]?.focus(); else $('btnDrawer').focus();
  }

  // 顶栏按钮 = 抽屉开合；页内快捷入口也走这里（203：无 tab 参数）
  function openPanel() { setDrawer(true); }
  function togglePanel() {
    return $('drawer').classList.contains('closed') ? setDrawer(true) : setDrawer(false);
  }

  addEventListener('keydown', e => {
    // Escape：关抽屉，焦点交还顶栏开合按钮（154）
    // 203：检查器 tab 已删，只剩这一条路径。
    if (e.key === 'Escape') {
      if (!$('drawer').classList.contains('closed')) { setDrawer(false); e.preventDefault(); return; }
      escapeTail(e);
      return;
    }
    // Tab：抽屉开着时把焦点圈在抽屉里，别跑到背景页去
    if (e.key === 'Tab') {
      const d = $('drawer');
      if (d.classList.contains('closed')) return;
      const f = focusablesIn(d);
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { last.focus(); e.preventDefault(); }
      else if (!e.shiftKey && document.activeElement === last) { first.focus(); e.preventDefault(); }
    }
  });

  // 初始状态：抽屉默认收起（CSS .closed 已就位），只补 aria-expanded
  $('btnDrawer').setAttribute('aria-expanded', 'false');

  return { setDrawer, openPanel, togglePanel, focusablesIn };
}
