/* 标题栏的页内 tab：素材页生成式，变体/形变页托管式（只换父节点，不重写逻辑）。 */
import { PAGE_META } from './configs.js';
import { esc } from './util.js';

const HOSTED = { variant: 'vTabs', defect: 'dTabs' };

export function createPageTabHost({ getPage, syncUrl, onEnterNew, onChange }) {
  const host = document.getElementById('pageTabs');
  let active = 'refs';   // 生成式 tab 的当前键（素材页 refs/new）；深链由 setActiveFromUrl 注入

  const specsFor = page => PAGE_META[page]?.[3] || [];

  function showHosted(id) {
    const els = /** @type {NodeListOf<HTMLElement>} */ (host.querySelectorAll(':scope > .vtabs'));
    els.forEach(el => { el.hidden = el.id !== id; });
  }

  // 页签只创建一次，切页时保留节点和键盘绑定，隐藏非当前页的控件。
  const generated = ['refimg', 'uv'].flatMap(page => specsFor(page));
  function render() {
    if (!host) return;
    const page = getPage();
    const specs = specsFor(page);
    if (!host.querySelector(':scope > button.pt')) {
      host.insertAdjacentHTML('afterbegin', generated.map(s =>
        `<button id="pt-${s.key}" data-testid="${s.testid}" class="pt" role="tab"
          aria-selected="false" aria-controls="${s.panel}" tabindex="-1" hidden>${esc(s.label)}</button>`).join(''));
      for (const s of generated) document.getElementById('pt-' + s.key).onclick = () => set(s.key);
    }
    for (const s of generated) document.getElementById('pt-' + s.key).hidden = !specs.includes(s);

    if (HOSTED[page]) {
      host.hidden = false;
      host.setAttribute('role', 'presentation');
      host.removeAttribute('aria-label');
      showHosted(HOSTED[page]);
      return;
    }
    showHosted('');
    if (!specs.length) {
      host.hidden = true;
      host.setAttribute('role', 'presentation');
      host.removeAttribute('aria-label');
      return;
    }

    host.hidden = false;
    host.setAttribute('role', 'tablist');
    host.setAttribute('aria-label', '页内视图');
    if (!specs.some(s => s.key === active)) active = specs[0].key;
  }

  function set(key) {
    const specs = specsFor(getPage());
    const s = specs.find(x => x.key === key) || specs[0];
    if (!s) return;
    active = s.key;
    for (const x of specs) {
      const panel = document.getElementById(x.panel);
      if (panel) panel.hidden = x.key !== active;
      const b = document.getElementById('pt-' + x.key);
      if (!b) continue;
      b.classList.toggle('on', x.key === active);
      b.setAttribute('aria-selected', x.key === active ? 'true' : 'false');
      b.tabIndex = x.key === active ? 0 : -1;   // 154 §六：roving tabindex
    }
    if (getPage() === 'refimg' && active === 'new') onEnterNew?.();
    onChange?.(getPage(), active);
    try { syncUrl(); } catch (_) {}
  }

  function wire() {
    if (!host || host.dataset.wired) return;
    host.dataset.wired = '1';
    host.addEventListener('keydown', e => {
      const specs = specsFor(getPage());   // 只对生成式页生效；托管页各有自己的 keydown 监听器
      if (!specs.length || host.getAttribute('role') !== 'tablist') return;
      const btns = specs.map(s => document.getElementById('pt-' + s.key)).filter(Boolean);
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
      set(specs[j].key);
    });
  }

  return {
    render, set, wire,
    active: () => active,
    setActiveFromUrl: key => { if (key) active = key; },
  };
}
