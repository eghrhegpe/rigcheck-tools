/* 锐评工作区：只读队列与销账动作。 */
import { esc, critQueueSort, critAgeText, critAgeClass, critPlanSummary, critSettleCmd, critAssetsInline } from './util.js';
import { cachedJson, cacheDel } from './cache.js';
import { C_TAB_SPECS, C_TAB_BY_KEY } from './configs.js';

export function createCritPanel(ctx) {
  const { $, q, emitStateHook, vlog, toast, syncUrl } = ctx;

  let critData = null, critBusy = false;
  let cView = 'queue';   // 锐评工作区当前视图（C_TAB_SPECS.key）

  const critFilters = () => ({
    cat: $('critCat')?.value || '', tier: $('critTier')?.value || '',
    status: $('critStatus')?.value || '', asset: $('critAsset')?.value || '',
    q: ($('critSearch')?.value || '').trim().toLowerCase(),
    open: !!$('critOpen')?.checked,
  });
  function critEvLinks(ev) {
    return (ev || []).map(e => {
      const s = String(e || ''), m = /^(.*?)(:[0-9]+(-[0-9]+)?)$/.exec(s);
      const rel = (m ? m[1] : s).replace(/\\/g, '/'), ln = m ? m[2] : '';
      if (!rel || /[<>"]/.test(rel)) return `<span class="crit-ev">${esc(s)}</span>`;
      return `<a class="crit-ev" href="/${encodeURI(rel)}" target="_blank" rel="noopener">${esc(rel)}${esc(ln)}</a>`;
    }).join(' ');
  }
  function critFillSelects() {
    const d = critData || {};
    const opt = (v, t) => `<option value="${esc(v)}">${esc(t)}</option>`;
    const set = (id, list, all) => {
      const el = $(id); if (!el) return;
      const keep = el.value;
      el.innerHTML = opt('', all) + list.map(v => opt(v, v)).join('');
      if (list.includes(keep)) el.value = keep;
    };
    set('critCat', d.taxonomy || [], '全部主题域');
    set('critTier', d.tiers || [], '全部档位');
    set('critStatus', d.statuses || [], '全部状态');
    const ea = $('critAsset');
    if (ea) {
      const keep = ea.value;
      const assets = [...new Set((d.findings || []).flatMap(x => x.assets || []))]
        .sort((a, b) => String(a).localeCompare(String(b), 'zh'));
      ea.innerHTML = opt('', '全部资产') + opt('__none__', '（无资产归属）')
        + assets.map(v => opt(v, v)).join('');
      if (keep === '__none__' || assets.includes(keep)) ea.value = keep;
    }
  }
  async function critFetch(force) {
    critBusy = true;
    const el = $('critSummary');
    if (el && !critData) el.textContent = '锐评台账加载中…';
    if (force) cacheDel('crit', 'ledger');
    let v = await cachedJson('crit', 'ledger', '/api/critique');
    critBusy = false;
    if (!v) v = { error: '/api/critique 不可达（裸 http.server 无 /api；用 run.py serve 起）',
                  rounds: [], findings: [], coverage: [] };
    critData = v;
    critFillSelects();
    critRender();
    vlog('critique', !v.error, v.error || undefined);
  }

  function setCView(key) {
    const spec = C_TAB_BY_KEY[key];
    if (!spec || !spec.live) { cView = 'queue'; }
    for (const s of C_TAB_SPECS) {
      const p = $(s.panel); if (p) p.hidden = (s.key !== cView);
      const b = $(s.id); if (!b) continue;
      b.classList.toggle('on', s.key === cView);
      b.setAttribute('aria-selected', s.key === cView ? 'true' : 'false');
      b.tabIndex = s.key === cView ? 0 : -1;
    }
    emitStateHook();
  }
  function critRender() {
    const box = $('critTable');
    if (box) box.remove();
    const cviewParam = q().get('cview');
    if (cviewParam && C_TAB_BY_KEY[cviewParam] && C_TAB_BY_KEY[cviewParam].live) cView = cviewParam;
    setCView(cView);
    const d = critData;
    if (!d) { critFetch(false); return; }
    const sum = $('critSummary'), st = d.stats || {};
    if (sum) {
      sum.innerHTML = (d.error || !d.exists)
        ? `<span class="warn">⚠ 锐评台账读不了：${esc(d.error || 'ledger.json 不存在')}</span>`
          + ` 真源 <code>${esc(d.path || '_rigcheck/reports/critique/ledger.json')}</code>；`
          + '建表 <code>critique_log.py --init .</code>，坏 JSON 修完再点「重取台账」。'
        : `轮次 <b>${st.rounds}</b> · 发现 <b>${st.findings}</b> · 未结清 <b class="warn">${st.open}</b>`
          + ` ｜ 档位 ${esc(Object.entries(st.per_tier || {}).map(([k, v]) => k + ' ' + v).join(' / '))}`
          + ` ｜ 状态 ${esc(Object.entries(st.per_status || {}).map(([k, v]) => k + ' ' + v).join(' / '))}`
          + ` ｜ 留痕 ${d.with_history ?? '?'}/${st.findings} · 结构化 ${d.with_metrics ?? '?'}/${st.findings}`
          + ` ｜ 台账 <code>${esc(d.sha12 || '—')}</code> @ ${esc(String(d.generated || '').slice(5, 16))}`
          + `（校验 <code>run.py critique .</code>，人读索引 <code>docs/critiques/README.md</code>）`;
    }
    if (cView === 'queue') renderCritQueue(d);
    const cnt = $('critCount');
    if (cnt) {
      const f = critFilters();
      const shown = cView === 'queue' ? queueRows().length : 0;
      cnt.textContent = `命中 ${shown} / ${((d.findings || []).length)}`
        + (f.open ? '（只看未结清）' : '') + (critBusy ? ' · 取数中…' : '');
    }
    const rd = $('critRounds');
    if (rd) {
      rd.innerHTML = `<table class="pt"><thead><tr><th scope="col">轮次</th><th scope="col">日期</th><th scope="col">声明域</th>
        <th scope="col">发现</th><th scope="col">未结清</th><th scope="col">审什么</th></tr></thead><tbody>`
      + ((d.rounds || []).slice().reverse().map(r => `<tr data-testid="vw-crit-round">`
        + `<td><button type="button" class="crit-round-link" data-testid="vw-crit-round-link"`
        + ` data-round="${esc(r.id)}" title="只用这一轮筛发现">${esc(r.id)}</button></td>`
        + `<td>${esc(r.date || '')}</td><td>${esc((r.declared_categories || []).join(' '))}</td>`
        + `<td>${r.n}</td><td>${r.n_open ? '<span class="warn">' + r.n_open + '</span>' : 0}</td>`
        + `<td>${esc(r.scope || '')}</td></tr>`).join('')) + '</tbody></table>';
      rd.querySelectorAll('.crit-round-link').forEach(b => {
        b.onclick = () => {
          const el = $('critSearch');
          if (el) el.value = b.dataset.round || '';
          critRender();
        };
      });
    }
    const cv = $('critCoverage');
    if (cv) cv.innerHTML = `<table class="pt"><thead><tr><th scope="col">主题域</th><th scope="col">发现数</th><th scope="col">未结清</th></tr></thead><tbody>`
      + ((d.coverage || []).map(c => `<tr><td>${esc(c.category)}</td><td>${c.n}</td>`
        + `${c.open ? '<span class="warn">' + c.open + '</span>' : 0}</td></tr>`).join(''))
      + '</tbody></table>'
      + `<div class="guide" style="margin-top:6px">0 发现的域 = 从没被锐评碰过，排下一轮优先挑这些</div>`;
  }
  function queueRows() {
    const f = critFilters();
    const src = f.open ? (critData.open_by_age || []) : (critData.findings || []);
    const filtered = (src || []).filter(x =>
      (!f.cat || x.category === f.cat) && (!f.tier || x.tier === f.tier) &&
      (!f.status || x.status === f.status) && (!f.asset || critAssetHit(x, f.asset)) &&
      (!f.q || critHay(x).includes(f.q)));
    return critQueueSort(filtered);
  }
  function critAssetHit(x, want) {
    const a = x.assets || [];
    return want === '__none__' ? !a.length : a.includes(want);
  }
  function critHay(x) {
    return [x.id, x.round, x.claim, x.landed, x.plan, x.falsified_by,
      (x.evidence || []).join(' '), (x.assets || []).join(' ')]
      .map(v => String(v ?? '').toLowerCase()).join(' ');
  }
  function renderCritQueue(d) {
    const box = $('critQueueTable');
    if (!box) return;
    const rows = queueRows();
    if (!rows.length) {
      box.innerHTML = !d.findings || !d.findings.length
        ? `<div class="guide">台账为空？开新一轮 <code>python _rigcheck\\critique_log.py . --add-round R23-… --scope … --categories 工具,流程</code>。</div>`
        : `<div class="guide">没有可结清项：放宽筛选（分类/档位/状态/搜索/只看未结清）试试。</div>`;
      return;
    }
    const cell = x => `<td>${esc(x ?? '—')}</td>`;
    box.innerHTML = `<table class="crit-queue"><thead><tr>
        <th scope="col">发现</th><th scope="col">域</th><th scope="col">档位</th><th scope="col">状态</th><th scope="col">挂多久</th>
        <th scope="col">计划</th><th scope="col">资产</th><th scope="col">结论</th><th scope="col">落地 / 证伪</th><th scope="col">证据</th><th scope="col">销账</th>
      </tr></thead><tbody>`
      + rows.map(x => {
        const plan = critPlanSummary(x.plan);
        const planCell = plan
          ? `<span class="crit-plan">${esc(plan)}</span>`
          : `<span class="crit-noplan">无计划·需先补方案</span>`;
        const settleCmd = critSettleCmd(x);
        return `<tr data-testid="vw-crit-row" data-id="${esc(x.id)}">`
          + `<td class="crit-idcell"><b>${esc(x.id)}</b><div class="crit-when">${esc(x.round)} · ${esc(x.date || '')}</div></td>`
          + cell(x.category) + cell(x.tier)
          + `<td${x.status === '挂起' ? ' class="warn"' : ''}>${esc(x.status ?? '—')}</td>`
          + `<td><span class="${critAgeClass(x.age_days)}">${esc(critAgeText(x.age_days))}</span></td>`
          + `<td>${planCell}</td>`
          + `<td>${critAssetsInline(x.assets, x.assets_source)}</td>`
          + `<td class="crit-claim">${esc(x.claim || '')}</td>`
          + `<td>${x.landed ? `<span class="crit-landed">落地 ${esc(x.landed)}</span>`
              : x.falsified_by ? `<span class="crit-false">证伪 ${esc(x.falsified_by)}</span>` : '—'}</td>`
          + `<td>${critEvLinks(x.evidence) || '—'}</td>`
          + `<td><button class="settle-btn" data-testid="vw-crit-settle" data-cmd="${esc(settleCmd)}" `
          + `title="${esc(settleCmd)}">复制销账命令</button></td></tr>`;
      }).join('') + '</tbody></table>';
  }
  function critSnap() {
    const d = critData || {};
    return { loaded: !!critData, error: d.error || null, sha12: d.sha12 || null,
             rounds: (d.rounds || []).length, findings: (d.findings || []).length,
             open: (d.stats || {}).open ?? null, shown: critData ? queueRows().length : 0,
             view: cView, filters: critData ? critFilters() : null };
  }

  function resetCrit() { critData = null; critBusy = false; }
  const cViewKey = () => cView;

  return { critFilters, critEvLinks, critFillSelects, critFetch, setCView, critRender,
    queueRows, critAssetHit, critHay, renderCritQueue, critSnap, resetCrit, cViewKey };
}