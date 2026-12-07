/* 工具页：把 docs/016 的工具清单（/api/tools）搬到控制台里看。
   数据只读；不进 3D、不改资产。口径见 docs/1110。 */
import { esc } from './util.js';
import { fetchJson } from './fetch_json.js';

const $ = id => document.getElementById(id);

/* 纯函数：行 → 计数。能力域按数量降序（同数按名），用在按数量降序。 */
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

const state = { q: '', cap: '', use: '' };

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
  if (body.dataset.loaded === '1') { paint(); return; }
  body.innerHTML = '<div class="empty">读取 /api/tools …</div>';
  fetchJson('/api/tools').then(d => {
    const rows = Array.isArray(d?.rows) ? d.rows : [];
    body.dataset.loaded = '1';
    body._rows = rows;
    body._error = d?.error || '';
    body._source = d?.source || '';
    paint();
  }).catch(e => {
    body.dataset.loaded = '';
    body.innerHTML = `<div class="empty">工具清单读不出：${esc(e && e.message || e)}</div>
      <p class="hint">先跑 <code>python3 _rigcheck/run.py table --write</code> 生成 016 的清单块，再重启控制台。</p>`;
  });

  function paint() {
    const rows = body._rows || [];
    const sum = toolsSummary(rows);
    const kpi = [
      ['总数', sum.total],
      ['在用', (sum.uses.find(u => u[0] === '在用') || [0, 0])[1]],
      ['备用', (sum.uses.find(u => u[0] === '备用') || [0, 0])[1]],
      ['新件 ≤14 天', (sum.uses.find(u => u[0] === '新件') || [0, 0])[1]],
      ['回归网', (sum.uses.find(u => u[0] === '回归网') || [0, 0])[1]],
    ].map(([k, v]) => `<div class="tools-kpi"><b>${v}</b><span>${k}</span></div>`).join('');

    body.innerHTML = `
      ${body._error ? `<div class="empty">清单块有毛病：${esc(body._error)}</div>` : ''}
      <div class="tools-kpis" data-testid="vw-tools-kpis">${kpi}</div>
      ${chipRow(sum.caps, 'cap', '能力域')}
      ${chipRow(sum.uses, 'use', '在用')}
      <div class="tools-search">
        <input id="toolsQ" data-testid="vw-tools-q" placeholder="搜文件名或用途，如 bind / 贴图 / gate" value="${esc(state.q)}">
        <span class="dim" data-testid="vw-tools-count"></span>
      </div>
      <div class="tools-table-wrap" id="toolsTableWrap"></div>
      <p class="hint">口径：能力域按脚本名前缀启发式归域，「其他」占大头说明命名还不成域；「在用」= 被 ≥4 篇 docs 提到，1–3 篇算备用，0 篇且 14 天内落的记「新件」（新件不是死件）。</p>`;

    const q = $('toolsQ');
    if (q) q.oninput = () => { state.q = q.value; paintTable(); };   // 只换表，输入框不重建
    body.querySelectorAll('.chipbtn').forEach(b => {
      b.onclick = () => { state[b.dataset.key] = b.dataset.val; paint(); };
    });
    paintTable();
  }

  function paintTable() {
    const rows = body._rows || [];
    const sum = toolsSummary(rows);
    const shown = toolsFilter(rows, state);
    const wrap = $('toolsTableWrap');
    const cnt = $('vw-tools-count');
    if (cnt) cnt.textContent = `${shown.length} / ${sum.total} 行${body._source ? ' · ' + body._source : ''}`;
    if (!wrap) return;
    if (!shown.length) {
      wrap.innerHTML = '<div class="empty">没有匹配的工具：把搜索词清掉，或把能力域/在用切回「全部」。</div>';
      return;
    }
    wrap.innerHTML = `<table class="pt tools-table" data-testid="vw-tools-table"><thead><tr>
        <th>工具</th><th>形态</th><th>能力域</th><th>在用</th><th>用途</th></tr></thead><tbody>
        ${shown.map(r => `<tr>
          <td><code>${esc(r.file)}</code></td>
          <td>${esc(r.kind)}</td>
          <td>${esc(r.cap)}</td>
          <td>${esc(r.use)}${r.refs ? ` <span class="dim">(${r.refs} 篇)</span>` : ''}</td>
          <td class="tools-purpose">${esc(r.purpose || '—')}</td></tr>`).join('')}
        </tbody></table>`;
  }
}
