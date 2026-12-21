/* 右侧抽屉＝资产库：开合同时管样式、inert、aria 和焦点归还。 */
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
    if (open) focusablesIn(d)[0]?.focus();
    else {
      const toggle = $('btnTopActions');
      const drawerButton = $('btnDrawer');
      (drawerButton.getClientRects().length ? drawerButton : toggle || drawerButton).focus();
    }
  }

  function openPanel() { setDrawer(true); }
  function togglePanel() {
    return $('drawer').classList.contains('closed') ? setDrawer(true) : setDrawer(false);
  }

  addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      if (!$('drawer').classList.contains('closed')) { setDrawer(false); e.preventDefault(); return; }
      escapeTail(e);
      return;
    }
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

  $('btnDrawer').setAttribute('aria-expanded', 'false');

  return { setDrawer, openPanel, togglePanel, focusablesIn };
}
