// defect_viewer 右侧面板/抽屉 UI 域（拆分第五批，2026-11-30）——从 app.js 原样外提，行为零改动。
// 域内闭环：panelTab 状态完全内化（外部只有 app.js 一处读，走 panelTab() getter）。
// 跨域依赖全部走 deps 注入：$ 选择器、renderInspector（读资产状态的数据渲染，留 app.js）、
// escapeTail（Escape 关抽屉之后对 $tip 悬浮层做兜底关闭的行为）。
/* 资产库 / 检查器共用一个右侧面板，靠 tab 切换（不再各开各的抽屉 / 常驻侧栏）。
   顶栏只留一个开合按钮：tab 决定内容，按钮决定开合——同一状态不再有两套控制器。
   开合要同时管四件事：CSS 状态、inert（否则收起时里面的按钮仍能被 Tab 到）、
   aria-expanded / aria-hidden（读屏要知道开没开），以及焦点交还给触发按钮。 */
import { FOCUSABLE_SEL } from './configs.js';

export function createUi(deps) {
  const { $, renderInspector, escapeTail } = deps;
  // 右侧合并面板当前 tab：'library' | 'inspector'，默认资产库、面板整体默认收起。
  let panelTab = 'library';

  const focusablesIn = (root) => [...root.querySelectorAll(FOCUSABLE_SEL)]
    .filter(el => !el.closest('[inert]') && (el.offsetWidth || el.offsetHeight || el.getClientRects().length));

  function selectPanel(tab) {
    panelTab = tab;
    const lib = tab === 'library';
    $('paneLibrary').hidden = !lib;
    $('inspector').hidden = lib;
    $('tabLibrary').setAttribute('aria-pressed', lib ? 'true' : 'false');
    $('tabInspector').setAttribute('aria-pressed', lib ? 'false' : 'true');
    $('drawer').setAttribute('aria-label', lib ? '资产库' : '当前检查器');
    if (!lib) renderInspector();   // 首次切到检查器 tab 时才真渲染读数
  }

  function setDrawer(open) {
    const d = $('drawer');
    d.classList.toggle('closed', !open);
    d.toggleAttribute('inert', !open);
    d.setAttribute('aria-hidden', open ? 'false' : 'true');
    $('btnDrawer').setAttribute('aria-expanded', open ? 'true' : 'false');
    $('btnDrawer').textContent = open ? '收起面板' : '资产库';
    if (open) focusablesIn(d)[0]?.focus(); else $('btnDrawer').focus();
  }

  // 顶栏按钮 = 面板开合（不带 tab）；页内快捷入口仍可指定 tab 展开
  function openPanel(tab) { selectPanel(tab); setDrawer(true); }
  function togglePanel(tab) {
    if (tab) return (!$('drawer').classList.contains('closed') && panelTab === tab) ? setDrawer(false) : openPanel(tab);
    return $('drawer').classList.contains('closed') ? setDrawer(true) : setDrawer(false);
  }

  addEventListener('keydown', e => {
    // Escape：关合并面板（含检查器 tab），焦点交还顶栏唯一开合按钮（154）
    // 原第二行条件写反（contains 少了 !）导致检查器常驻时 Escape 关不掉；合并后只需一条。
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

  // 初始状态：合并面板默认收起、默认 tab = 资产库（检查器不再常驻挤压画布）
  selectPanel('library');
  $('btnDrawer').setAttribute('aria-expanded', 'false');

  return { selectPanel, setDrawer, openPanel, togglePanel, focusablesIn,
    panelTab: () => panelTab };
}
