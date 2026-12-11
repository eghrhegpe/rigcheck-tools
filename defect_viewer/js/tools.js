/* 工具页：把 docs/016 的工具清单（/api/tools）搬到控制台里看。
   数据只读；不进 3D、不改资产。口径见 docs/1110。
   注意：这张表按 docs 提及数分档，是「文档热度」不是工具台账；别拿它判断某工具今天该不该跑。 */
import { esc } from './util.js';
import { fetchJson } from './fetch_json.js';

const $ = id => document.getElementById(id);

/* 纯函数：行 → 计数。能力域按数量降序（同数按名），文档热度按数量降序。 */
export function toolsSummary(rows = []) {
  const caps = new Map(), uses = new Map();
  for (const r of rows) {
    if (!r) continue;
    caps.set(r.cap, (caps.get(r.cap) || 0) + 1);
    uses.set(r.use, (uses.get(r.use) || 0) + 1);
  }
  const byCount = (a, b) => (b[1] - a[1]) || String(a[0]).localeCompare(String(b[0]));
  return {
    total: rows.filter(Boolean).length,
    registered: rows.filter(r => r && r.registered).length,
    caps: [...caps.entries()].sort(byCount),
    uses: [...uses.entries()].sort(byCount),
  };
}

/* 纯函数：三条件过滤。q 命中文件名与用途（不分大小写）；cap/use 精确匹配。 */
export function toolsFilter(rows = [], { q = '', cap = '', use = '' } = {}) {
  const t = String(q || '').trim().toLowerCase();
  return rows.filter(r => r
    && (!cap || r.cap === cap)
    && (!use || r.use === use)
    && (!t || String(r.file).toLowerCase().includes(t) || String(r.purpose || '').toLowerCase().includes(t)));
}

/** @type {{q:string,cap:string,use:string,loaded:boolean,rows:any[],error:string,source:string,sourceAt:string,headerTotal:(number|null),registryTotal:(number|null)}} */
const state = { q: '', cap: '', use: '', loaded: false,
  rows: [], error: '', source: '', sourceAt: '', headerTotal: null, registryTotal: null };

function chipRow(list, key, label) {
  const chips = list.map(([k, n]) =>
    `<button class="chipbtn${state[key] === k ? ' on' : ''}" data-key="${key}" data-val="${esc(k)}">${esc(k)} <b>${n}</b></button>`
  ).join('');
  return `<div class="tools-chips" data-testid="vw-tools-chips-${key}">
    <span class="tools-chip-label">${label}</span>
    <button class="chipbtn${!state[key] ? ' on' : ''}" data-key="${key}" data-val="">全部</button>${chips}
  </div>`;
}

export function renderTools() {
  const body = $('toolsBody');
  if (!body) return;
  if (state.loaded) { paint(); return; }
  body.innerHTML = '<div class="empty-state">读取 /api/tools …</div>';
  fetchJson('/api/tools').then(d => {
    state.rows = Array.isArray(d?.rows) ? d.rows : [];
    state.error = d?.error || '';
    state.source = d?.source || '';
    state.sourceAt = d?.source_mtime_text || '';
    state.headerTotal = Number.isFinite(d?.header_total) ? d.header_total : null;
    state.registryTotal = Number.isFinite(d?.registry_total) ? d.registry_total : null;
    state.loaded = true;
    paint();
  }).catch(e => {
    state.loaded = false;
    body.innerHTML = `<div class="empty-state err">工具清单读不出：${esc(e && e.message || e)}</div>
      <p class="hint">先跑 <code>python3 _rigcheck/run.py table --write</code> 生成 016 的清单块，再重启控制台。</p>`;
  });

  function paint() {
    const rows = state.rows || [];
    const sum = toolsSummary(rows);
    const kpi = [
      ['清单行数', sum.total],
      ['台账已登记', sum.registered],
      ['docs≥4 篇', (sum.uses.find(u => u[0] === '在用') || [0, 0])[1]],
      ['docs 1–3 篇', (sum.uses.find(u => u[0] === '备用') || [0, 0])[1]],
      ['新件 ≤14 天', (sum.uses.find(u => u[0] === '新件') || [0, 0])[1]],
      ['回归网', (sum.uses.find(u => u[0] === '回归网') || [0, 0])[1]],
    ].map(([k, v]) => `<div class="tools-kpi"><b>${v}</b><span>${k}</span></div>`).join('');

    body.innerHTML = `
      ${state.error ? `<div class="empty-state err">清单块有毛病：${esc(state.error)}</div>` : ''}
      <div class="tools-kpis" data-testid="vw-tools-kpis">${kpi}</div>
      <div class="guide info" data-testid="vw-tools-caliber"><b>口径</b>：这张表是 <b>docs 提及热度榜</b>，不是工具台账。
        「在用/备用/新件」只按被 docs 提到的篇数分档——新工具刚推广时通常还是「新件」，老工具也可能靠历史文档长期「在用」。
        「台账」列来自 <code>rigcheck_tools.py</code> 的 TOOLS：有 entry 的才可能被 <code>run.py</code> 直接调度；
        想知道某个工具今天该不该跑，以台账 + <code>run.py toollint</code> 为准。</div>
      ${chipRow(sum.caps, 'cap', '能力域')}
      ${chipRow(sum.uses, 'use', '文档热度')}
      <div class="tools-search">
        <input id="toolsQ" data-testid="vw-tools-q" placeholder="搜文件名或用途，如 bind / 贴图 / gate" value="${esc(state.q)}">
        <span class="dim" id="toolsCount" data-testid="vw-tools-count"></span>
      </div>
      <div class="tools-table-wrap" id="toolsTableWrap"></div>
      <p class="hint">分档：被 ≥4 篇 docs 提到记「在用」，1–3 篇记「备用」，0 篇且 14 天内落的记「新件」（新件不是死件）。能力域按脚本名前缀启发式归域，「其他」占大头说明命名还不成域。</p>`;

    const q = $('toolsQ');
    if (q) {
      const input = /** @type {HTMLInputElement} */ (q);
      input.oninput = () => { state.q = input.value; paintTable(); };   // 只换表，输入框不重建
    }
    body.querySelectorAll('.chipbtn').forEach(el => {
      const b = /** @type {HTMLElement} */ (el);
      b.onclick = () => {
        const key = b.dataset.key === 'cap' ? 'cap' : 'use';
        state[key] = b.dataset.val || '';
        paint();
      };
    });
    paintTable();
  }

  function paintTable() {
    const rows = state.rows || [];
    const sum = toolsSummary(rows);
    const shown = toolsFilter(rows, state);
    const wrap = $('toolsTableWrap');
    const cnt = $('toolsCount');
    if (cnt) cnt.textContent = `${shown.length} / ${sum.total} 行${state.headerTotal != null && state.headerTotal !== sum.total ? ' · 016 头部计数 ' + state.headerTotal : ''}${state.registryTotal != null ? ' · 台账 ' + sum.registered + '/' + state.registryTotal : ''}${state.source ? ' · ' + state.source : ''}${state.sourceAt ? ' @ ' + state.sourceAt : ''}`;
    if (!wrap) return;
    if (!shown.length) {
      wrap.innerHTML = '<div class="empty-state">没有匹配的工具：把搜索词清掉，或把能力域/文档热度切回「全部」。</div>';
      return;
    }
    /* 运行命令：有 run.py entry 走子命令，否则直跑脚本。界面只复制不执行。 */
    const runCmd = r => r.entry
      ? `python _rigcheck/run.py ${r.entry}`
      : `python _rigcheck/${r.file}`;
    wrap.innerHTML = `<table class="pt tools-table" data-testid="vw-tools-table"><thead><tr>
        <th scope="col">工具</th><th scope="col">形态</th><th scope="col">能力域</th><th scope="col">文档热度</th><th scope="col">台账</th><th scope="col">用途</th><th scope="col">运行</th></tr></thead><tbody>
        ${shown.map(r => `<tr>
          <td><code>${esc(r.file)}</code></td>
          <td>${esc(r.kind)}</td>
          <td>${esc(r.cap)}</td>
          <td>${esc(r.use)}${r.refs ? ` <span class="dim">(${r.refs} 篇)</span>` : ''}</td>
          <td>${r.entry ? `<code>${esc(r.entry)}</code>` : (r.registered ? '已登记' : '—')}</td>
          <td class="tools-purpose">${esc(r.purpose || '—')}</td>
          <td><button type="button" class="tool-cmd-btn" data-testid="vw-tool-cmd" data-cmd="${esc(runCmd(r))}"
            title="${esc(runCmd(r))} · 界面只复制不执行，参数自行补齐">复制命令</button></td></tr>`).join('')}
        </tbody></table>`;
    // 复制委托：按钮只改自身文案反馈，不依赖 app.js 的 toast
    wrap.querySelectorAll('.tool-cmd-btn').forEach(el => {
      const b = /** @type {HTMLElement} */ (el);
      b.onclick = async () => {
        const cmd = b.dataset.cmd || '';
        const old = b.textContent;
        try { await navigator.clipboard.writeText(cmd); b.textContent = '✓ 已复制'; }
        catch (e) {
          const ta = document.createElement('textarea'); ta.value = cmd;
          document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove();
          b.textContent = '✓ 已复制';
        }
        b.classList.add('copied');
        setTimeout(() => { b.textContent = old; b.classList.remove('copied'); }, 1200);
      };
    });
  }
}