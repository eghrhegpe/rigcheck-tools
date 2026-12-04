// defect_viewer 锐评工作区域外提（拆分第十批，2026-12-05）——从 app.js 原样外提，行为零改动。
// 准入线（docs/169）：不直接读 app.js 顶层可变状态。域态（critData/critBusy/cView）随工厂闭包；
// q 走 ctx 调用时求值（syncUrl 会重建 q，见 app.js 41 行 R13-F7）；$ /emitStateHook/vlog/toast/
// syncUrl 定义晚于工厂创建点，同走箭头延迟，规避 152 那族 TDZ。纯工具 import util（critQueueSort/
// critAgeText/critAgeClass/critPlanSummary/critSettleCmd/critAssetsInline/esc），纯表 import configs
// （C_TAB_SPECS/C_TAB_BY_KEY），缓存走 cache.js。
// critSnap 留 app.js 转发：它是 snapshot()（AI 契约读口）的 crit 字段源，与 dataOwnership 同族
// （docs/193 F8：人侧/AI 侧共用一份），模块只导出同名函数，app.js 顶层 const 绑定不变。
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
  // 证据是仓库相对路径（可带 :行号）；服务根就是仓库根，所以能直接点开——
  // 报告 A 的「证据是纯文本，新手要自己复制去文件系统找」在这页不再成立。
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
    // R23-F7：资产下拉的候选取自本批 findings 的 assets 并集（含推断值），
    // 另给「（无资产归属）」哨兵值 __none__，用来捞回没归到任何资产的条目。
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
    if (!spec || !spec.live) { cView = 'queue'; }   // 未知/不可出数的视图退回 queue（746：置灰视图已删）
    for (const s of C_TAB_SPECS) {
      const p = $(s.panel); if (p) p.hidden = (s.key !== cView);
      const b = $(s.id); if (!b) continue;
      b.classList.toggle('on', s.key === cView);
      b.setAttribute('aria-selected', s.key === cView ? 'true' : 'false');
      b.tabIndex = s.key === cView ? 0 : -1;   // roving tabindex（154 §六 同口径）
    }
    emitStateHook();   // 208：cView 在快照的 crit.view 里，切视图要同步
  }
  function critRender() {
    const box = $('critTable');
    if (box) box.remove();   // 旧平铺表容器已移除（196：改视图 tab + 销账队列），清掉遗留节点
    // 196/746：深链 ?cview= 还原（只认 live 视图；未知值退回 queue，不猜）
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
      rd.innerHTML = `<table class="pt"><thead><tr><th>轮次</th><th>日期</th><th>声明域</th>
        <th>发现</th><th>未结清</th><th>审什么</th></tr></thead><tbody>`
      + ((d.rounds || []).slice().reverse().map(r => `<tr data-testid="vw-crit-round">`
        + `<td><button type="button" class="crit-round-link" data-testid="vw-crit-round-link"`
        + ` data-round="${esc(r.id)}" title="只用这一轮筛发现">${esc(r.id)}</button></td>`
        + `<td>${esc(r.date || '')}</td><td>${esc((r.declared_categories || []).join(' '))}</td>`
        + `<td>${r.n}</td><td>${r.n_open ? '<span class="warn">' + r.n_open + '</span>' : 0}</td>`
        + `<td>${esc(r.scope || '')}</td></tr>`).join('')) + '</tbody></table>';
      // R23-F7：轮次索引行可点筛选（旧版纯静态表）。点 = 把搜索框设成该轮 id，
      // 复用既有搜索通道（critHay 含 round），不新增筛选维度；再点「重取台账」不清搜索。
      rd.querySelectorAll('.crit-round-link').forEach(b => {
        b.onclick = () => {
          const el = $('critSearch');
          if (el) el.value = b.dataset.round || '';
          critRender();
        };
      });
    }
    const cv = $('critCoverage');
    if (cv) cv.innerHTML = `<table class="pt"><thead><tr><th>主题域</th><th>发现数</th><th>未结清</th></tr></thead><tbody>`
      + ((d.coverage || []).map(c => `<tr><td>${esc(c.category)}</td><td>${c.n}</td>`
        + `${c.open ? '<span class="warn">' + c.open + '</span>' : 0}</td></tr>`).join(''))
      + '</tbody></table>'
      + `<div class="guide" style="margin-top:6px">0 发现的域 = 从没被锐评碰过，排下一轮优先挑这些</div>`;
  }
  // 销账队列的行集：本地按筛选再筛后**重排**（与服务端 open_by_age 同口径，
  // 否则筛选后顺序漂移、"先做哪条"失真）。筛选语义与旧平铺表一致：未勾「只看未结清」显示全部
  // （含已结清，供回看）；勾了只显示未结清项，此时以服务端排好的 open_by_age 为源，省去本地再判 open。
  function queueRows() {
    const f = critFilters();
    const src = f.open ? (critData.open_by_age || []) : (critData.findings || []);
    const filtered = (src || []).filter(x =>
      (!f.cat || x.category === f.cat) && (!f.tier || x.tier === f.tier) &&
      (!f.status || x.status === f.status) && (!f.asset || critAssetHit(x, f.asset)) &&
      (!f.q || critHay(x).includes(f.q)));
    return critQueueSort(filtered);
  }
  // R23-F7：资产筛选认 assets[]（显式/推断同一套读侧形状）；__none__ = 一条资产归属都没有。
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
    // 只替换队列表容器，不碰 #cViewQueue 整块——否则同级的轮次索引/分类覆盖两个
    // `<details>` 会被一并 innerHTML 掉（2026-12-02 实测 critRounds 恒 null，两张表从未显示）。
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
        <th>发现</th><th>域</th><th>档位</th><th>状态</th><th>挂多久</th>
        <th>计划</th><th>资产</th><th>结论</th><th>落地 / 证伪</th><th>证据</th><th>销账</th>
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
          // 销账按钮 = 生成可复制 CLI（界面不写台账，docs/141 红线④ + AGENTS 锐评只读）。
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

  // ⟳ 刷新出口（app.js refreshStat）专用：clearCaches 只清前端 fetch 缓存表，critData 是
  // 模块私有内存态，不清它 → critRender 见 critData 还在就直接用旧对象，⟳ 在锐评页点了没反应。
  // 与 renderUVPane 的「R14 失败响应不进缓存」同一条纪律：内存态必须跟缓存一起失效。
  function resetCrit() { critData = null; critBusy = false; }
  // syncUrl 读 cView 写 ?cview=（196 深链），模块内态不外泄。
  const cViewKey = () => cView;

  return { critFilters, critEvLinks, critFillSelects, critFetch, setCView, critRender,
    queueRows, critAssetHit, critHay, renderCritQueue, critSnap, resetCrit, cViewKey };
}