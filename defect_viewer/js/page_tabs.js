// 12-04：标题栏页内 tab 宿主。治「内容区往死里堆 tab」——所有页内视图切换共用标题栏那一行。
// 两类视图分开对待：
//   1) 生成式（素材页）：PAGE_META[page][3] 声明键/按钮/容器，本模块生成按钮、显隐面板、管 a11y；
//   2) 托管式（变体/形变）：既有 #vTabs / #dTabs 整块挂进宿主，id/testid/监听器/状态机全留原处——
//      它们牵着 3D 视口借还、能力门控、深链与 audit，搬家只换父节点，不重写逻辑。
// 准入同 configs.js：不读 app.js 的模块级可变状态；需要状态的入口由 app.js 以回调注入。
import { PAGE_META } from './configs.js';
import { esc } from './util.js';

const HOSTED = { variant: 'vTabs', defect: 'dTabs' };

export function createPageTabHost({ getPage, syncUrl, onEnterNew, onChange }) {
  const host = document.getElementById('pageTabs');
  let active = 'refs';   // 生成式 tab 的当前键（素材页 refs/new）；深链由 setActiveFromUrl 注入

  const specsFor = page => PAGE_META[page]?.[3] || [];

  function showHosted(id) {
    // `:scope > .vtabs` 命中的是托管 tab 容器；Element 上不声明 hidden，按 HTMLElement 取（checkJs）。
    const els = /** @type {NodeListOf<HTMLElement>} */ (host.querySelectorAll(':scope > .vtabs'));
    els.forEach(el => { el.hidden = el.id !== id; });
  }

  function render() {
    if (!host) return;
    const page = getPage();
    host.querySelectorAll(':scope > button.pt').forEach(b => b.remove());   // 幂等：showPane 每次重渲

    // 托管式页：宿主退化成纯容器，role 让给内部的原生 tablist（a11y 脚本按 .vtabs 找）
    if (HOSTED[page]) {
      host.hidden = false;
      host.setAttribute('role', 'presentation');
      host.removeAttribute('aria-label');
      showHosted(HOSTED[page]);
      return;
    }
    showHosted('');

    const specs = specsFor(page);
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
    host.insertAdjacentHTML('afterbegin', specs.map(s =>
      `<button id="pt-${s.key}" data-testid="${s.testid}" class="pt" role="tab"
         aria-selected="${s.key === active ? 'true' : 'false'}" aria-controls="${s.panel}"
         tabindex="${s.key === active ? 0 : -1}">${esc(s.label)}</button>`).join(''));
    for (const s of specs) document.getElementById('pt-' + s.key).onclick = () => set(s.key);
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
    // P0：UV 判读的 3D 宿主只在 read tab。切到别的 tab 必须归还单例视口，否则隐藏面板里挂活渲染器。
    onChange?.(getPage(), active);
    // 初始化期 showPane 早于 let 变量就绪（docs/152 TDZ 坑），syncUrl 兜底同原 3263 行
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
