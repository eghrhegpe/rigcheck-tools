// defect_viewer 贴图 UV 页域（拆分第七批，2026-12-03）——从 app.js 原样外提，行为零改动。
// 准入线（docs/169）：不直接读 app.js 顶层可变状态。顶层 let（curAsset/metas/DATA/curOutfit）
// 经 createUvPane(ctx) 注入的 getter 读（ctx.curAsset() 调用时求值，规避 152 那族 TDZ）；
// app 局部函数（noAsset/hdrAge/vlog/drawUV/bandLabel）同走 ctx——bandLabel 在 app.js 1154 行、
// 定义晚于 ctx 创建点，必须箭头延迟求值。纯表/阈值 import configs/readout_contract（顶层就绪）。
// 域内闭环：三问块选中态（_uvSel/_uvManual）与热区态（_uvHotSrc/_uvHotIdx/_uvHotDir）随工厂闭包，不外泄。
import { esc, uvReadKind } from './util.js';
import { scopeRows, outfitTag, scopeNote } from './outfit_scope.js';
import { createUv3d } from './uv3d.js';
import { cacheGet, cacheSet, cacheDel, cachedJson } from './cache.js';
import { UV_Q, UV_DISPOSE, UV_CODE_CLASS, uvDispose,
  UV_HOT_COLORS, UV_HOT_LEGEND, UV_DISPOSE_METHOD_MUTED, UV_ISLAND_GATE, UV_REV,
  UV_BLUR_PX_PER_M, UV_AMPLE_PX_PER_M, UV_OVER_PX_PER_M,
  BAND5, BAND_EDGES, glbStemOf, matchNote } from './configs.js';

export function createUvPane(ctx) {
  // 稳定函数：解构取一次即可（ctx 里它们都是 app 顶层箭头/函数，引用不变）。
  const { $, noAsset, hdrAge, vlog, drawUV, bandLabel } = ctx;
  // 顶层 let 态：域内私有，随工厂闭包（同 app.js 1742/1761 原声明，注释随迁）。
  let _uvSel = 0, _uvManual = null;   // _uvManual={dir,stem}：手动选中后不再被自动退档弹回
  let _uvScopeOutfit = null;          // 12-04：选中态归属哪套；顶栏换服装即清，不把别套选行带过来
  let _areaScoped = [];               // 面积预算「版本 1/2/3」按钮对应的过滤后列表（3D 预览按对象取，不按原始下标）
  let _uvHotSrc = 0, _uvHotIdx = 0, _uvHotDir = null;
  // 判读页 three 视图（2026-12-04）：canvas 随 body.innerHTML 重建，实例与单点 WebGL context
  // 按元素身份复用/重建，避免每次点表行都泄漏一个 renderer。
  let _uv3d = null, _uv3dCanvas = null, _uv3dCtx = null;
  // UV 读数指纹：值不手抄——UV_REV 由 readout_contract.js 从 glb_uv_peek.py 生成，toollint/uv-code-tables 双向锁。
  const UV_REV_EXPECT = UV_REV;

  /* 贴图观感登记（UV→贴图桥，2026-12-01 建；2026-12-06 改文件名/标签）：
     UV 页挂这张卡，但三问块全是 S5 本地判据。
     skill web-uv-texture.md 停止条件要求的「利用率/可见区接缝/分辨率/去光照/PBR 四件套/四视图」，
     项目里原本无处登记 → GUI 无从检查。本卡读资产根 S5贴图观感.json（旧名 S3.5检查.json，读侧兼容；人工确认，不自动宣布通过）。
     读取失败显式出条，不静默吞掉——2026-12-01 局部重绘候选卡踩过的坑。 */
  async function renderS35Bridge(dir, uvReports) {
    // R41-F3：把桥卡状态同步进 window.__S35，由 app.js snapshot() 以 s35 字段外露。
    // 目的：AI/脚本答「五项观感哪些还没裁定」不必解析 DOM；这是人机判定的共享读口。
    const publish = payload => { window.__S35 = payload; };
    const empty = msg => {
      publish({ asset: dir || null, registered: false, note: msg, checks: [] });
      return { label: '未登记', html: `<div class="s35-bridge empty" data-testid="vw-s35-bridge">
      <b>贴图观感登记</b><span class="uv-stage-tag st-s35" data-testid="vw-uv-stage-s35">S4a/S5a 人工桥</span> <span class="s35-st missing">未登记</span> · ${esc(msg)}。
      在资产根建 <code>S5贴图观感.json</code>（旧名 S3.5检查.json），按 s5a-texture-first 停止条件逐项填。
      没有这张表，本页只能证明 S5 本地判据，证明不了 UV→贴图桥走完。</div>`, src: '' };
    };
    if (!dir) return empty('未选资产');
    let cj = null;
    try {
      const q = n => '/api/auxjson?dir=' + encodeURIComponent(dir) + '&name=' + encodeURIComponent(n);
      cj = await cachedJson('s35', dir, q('S5贴图观感.json'));
      if (cj && cj.exists === false) cj = await cachedJson('s35-legacy', dir, q('S3.5检查.json'));
    } catch (e) { return empty('读取失败：' + (e?.message || e)); }
    if (!cj || !Array.isArray(cj.checks)) return empty(cj?.error || '文件不存在或结构不符');
    // 归属过滤：这张卡登记的是哪套衣服，就只在看那套时出现——避免把私服的 UV 状态当成校服的。
    const curOutfit = ctx.curOutfit();
    if (cj.outfit && curOutfit && cj.outfit !== curOutfit) {
      publish({ asset: dir, outfit: cj.outfit || null, registered: true,
                outfit_mismatch: true, checks: [] });
      return { label: '服装不符', html: `<div class="s35-bridge empty" data-testid="vw-s35-bridge">
      <b>贴图观感登记</b><span class="uv-stage-tag st-s35" data-testid="vw-uv-stage-s35">S4a/S5a 人工桥</span> · 本卡登记的是 <b>${esc(cj.outfit)}</b>，当前看 <b>${esc(curOutfit)}</b>。
      切到「${esc(cj.outfit)}」才看这套的 UV→贴图桥状态；别把两件的读数混在一起。</div>`, src: '' };
    }
    // 未登记服装（curOutfit 为空）的资产读到带 outfit 的旧表时，不能把所有行都过滤掉：
    // 文件级 outfit 就是这张表的归属，空当前值 = 没得比，按全表展示。
    const list = cj.checks.filter(c => !c.outfit || !curOutfit || c.outfit === curOutfit);
    const passed = list.filter(c => c.status === 'pass').length;
    const src = cj.authoritative_source || '';
    // 12-04 试跑：权威源预览图只认卡里人工登记的相对路径，不从 GLB 路径猜图——
    // 同目录可能是四视图/立绘/旧版 layout，猜错比不挂更糟（docs/1007 人工出口同一口径）。
    const preview = String(cj.authoritative_preview || '').trim();
    const firstSeg = preview.replace(/\\/g, '/').split('/')[0];
    const outfitNames = (ctx.curAsset()?.outfits || []).map(o => o?.name || o).filter(Boolean);
    // 路径自核对：首段若是「另一个已知服装」的目录名，说明人把路径写错了——直接挡住。
    // 这是挂错图的最高风险点：卡归属私服却登记校服的图，图比文字更像证据，更得拦。
    const crossOutfit = !!cj.outfit && !!firstSeg && firstSeg !== cj.outfit
      && outfitNames.includes(firstSeg);
    // 挂图闸门：卡登记 outfit 时只有当前正看同一套才挂；curOutfit 为空（没得比）也不挂。
    const previewOk = !!preview && !!dir && !crossOutfit && (!cj.outfit || cj.outfit === curOutfit);
    const previewUrl = previewOk
      ? '/' + [dir, ...preview.replace(/\\/g, '/').split('/').filter(Boolean)]
          .map(encodeURIComponent).join('/')
      : '';
    // 手写 JSON 可能用 Windows 反斜杠：取 basename 时两种分隔符都认。
    const srcBase = src.split(/[\\/]/).pop();
    const stem = srcBase.replace(/\.(glb|obj|fbx)$/i, '').toLowerCase();
    // 快照要回答的不只是「过没过」，还有「人为什么这么判」：verdict_label/note/by
    // 由写回端点落盘，这里一并外露，AI 读 snapshot 就不再需要二次解析 S5贴图观感.json。
    publish({ asset: dir, outfit: cj.outfit || null, registered: true,
              updated: cj.updated || null, authoritative_source: src || null,
              authoritative_preview: preview || null,
              checks: list.map(c => ({ id: c.id || null, label: c.label || null,
                status: c.status || null, verdict: c.verdict || null,
                verdict_label: c.verdict_label || null,
                verdict_at: c.verdict_at || null,
                verdict_by: c.verdict_by || null,
                verdict_note: c.verdict_note || null })) });
    // 交叉验证（锐评 2026-12-04）：人工卡的 status=pass 与本页 GLB 读数互检——
    // 桥卡全 pass 但权威源 stem 在读数表里找不到（没跑过 glb_uv_peek / OBJ 源被 B4 过滤）→ 红条披露。
    // 数值仍以读数表为准，这里只拦「目视清单替代读数闸门」的假绿。
    let xcheck = '';
    if (passed === list.length && list.length && uvReports) {
      const hit = stem && uvReports.some(x => (x.file || '').toLowerCase().startsWith(stem));
      if (!hit) xcheck = `<div class="s35-row" data-testid="vw-s35-xcheck" style="color:#c81e6e">
        <span class="s35-st missing">!</span>
        <span class="s35-body"><b>读数缺位</b> · 桥卡 ${passed}/${list.length} 全 pass，但权威源 <code>${esc(stem || '(空)')}</code>
        在下方 GLB 读数表里没有对应份——先跑 <code>glb_uv_peek.py ${esc(srcBase || '权威源')}</code> 再认这张卡。</span></div>`;
    }
    const MARK = { pass: '✓', partial: '~', missing: '!', na: '—' };
    // docs/1007：贴图观感五项（fv_*）必须逐项问用户、三态记录。按钮只出现在 fv_* 行；
    // 旧版 `fourview` 汇总项不再给按钮——先按 skill 五项拆 id，别用一个笼统勾代替逐项裁定。
    const VOTE = [['complete', '完整'], ['suspect', '有嫌疑'], ['uncertain', '不确定']];
    const voteRow = c => {
      if (!/^fv_/.test(String(c.id || ''))) {
        return c.id === 'fourview'
          ? `<span class="s35-vmeta">旧版汇总项——按 skill 五项拆成 fv_* id 后逐项判定（docs/1007）</span>` : '';
      }
      const cur = c.verdict || '';
      const btns = VOTE.map(([st, label]) =>
        `<button type="button" class="s35-vbtn${cur === st ? ' on' : ''}" data-testid="vw-s35-verdict"
          data-id="${esc(c.id)}" data-state="${st}" aria-pressed="${cur === st ? 'true' : 'false'}"
          >${label}</button>`).join('');
      const meta = c.verdict_at
        ? `<span class="s35-vmeta">${esc(String(c.verdict_at).replace('T', ' ').slice(0, 16))}${c.verdict_by ? ' · ' + esc(c.verdict_by) : ''}</span>`
        : '';
      return `<span class="s35-votes" role="group" aria-label="${esc(c.label || c.id)} 目视三态">${btns}${meta}</span>`;
    };
    const rows = list.map(c => `<div class="s35-row" data-testid="vw-s35-row">
      <span class="s35-st ${esc(c.status || 'missing')}">${MARK[c.status] || '!'}</span>
      <span class="s35-body"><b>${esc(c.label || c.id)}</b> · ${esc(c.detail || '—')}
        ${c.how ? `<span class="s35-how">补法：${esc(c.how)}</span>` : ''}
        ${voteRow(c)}</span></div>`).join('');
    return {
      label: `${passed}/${list.length} 已通过`,
      html: `<section class="s35-bridge" data-testid="vw-s35-bridge">
      <h4>贴图观感登记 · ${passed}/${list.length} 已通过
        <span class="uv-stage-tag st-s35" data-testid="vw-uv-stage-s35">S4a/S5a 人工桥</span>
        <span class="s35-note">绑骨前的 UV→贴图桥（停止条件 + 登记项 + 五项观感）；下面三问是 S5 本地判据，不是这张卡。
        贴图观感五项（fv_*）在行内点三态——结论写回 S5贴图观感.json，AI 不出观感结论（docs/1007）</span></h4>
      <div class="s35-row" data-testid="vw-s35-retrywin">
        <span class="s35-st missing">🔒</span>
        <span class="s35-body"><b>局部重试窗口已关</b> · 本卡在登记 = 已进 S3.5；网页局部重试只在白模阶段可用（每版 3 次），
        进 UV/贴图后作废回不去（docs/729）。缺件 → 接受记 <code>known_limits</code> 或回生成端重做一版重走 S3。</span></div>
      ${src ? `<div class="s35-src">权威源：<code>${esc(src)}</code>
        ${stem ? `<button type="button" class="s35-goto" data-testid="vw-s35-goto" data-stem="${esc(stem)}">切到判读 tab 定位这份 UV 读数</button>` : ''}</div>` : ''}
      ${crossOutfit ? `<div class="s35-preview bad" data-testid="vw-s35-preview-bad">
        <b>预览图已挡下</b> · 登记路径首段 <code>${esc(firstSeg)}</code> 是另一套衣服，但本卡归属 <b>${esc(cj.outfit)}</b>；
        先改 <code>authoritative_preview</code>，别让图替卡说话。</div>` : ''}
      ${previewUrl ? `<div class="s35-preview" data-testid="vw-s35-preview">
        <a href="${esc(previewUrl)}" target="_blank" rel="noopener" title="打开原图">
          <img src="${esc(previewUrl)}" alt="S3.5 权威源登记预览图" loading="lazy"></a>
        <span class="s35-preview-note">登记预览：<code>${esc(preview)}</code> · 人工登记，仅本卡 <b>${esc(cj.outfit || '全资产')}</b> 显示</span></div>` : ''}
      ${xcheck}${rows}</section>`,
      src: stem
    };
  }

  /* UV 面积预算（uv_area_budget.py：OBJ 源连通壳 + texel density 表，选版「哪个部位会更清楚」给用户拍板的图）。
     与 GLB 三问不同源：三问读 glb_uv_peek（GLB 交付件），本块读 reports/uv/<资产>/ 里 tool==uv_area_budget.py 的
     读数（viewer_serve._uvreports 已单独走 area_budgets 字段，不再混进三问表）。PNG 不进库 → 缺图给可复制出图命令。 */
  function renderAreaBudgets(uv, outfit) {
    _areaScoped = [];
    const sc = scopeRows(uv.area_budgets || [], outfit);
    const abs = sc.rows;
    const hiddenNote = scopeNote(sc.hidden, '面积预算', outfit, 'vw-uv-hidden-area');
    if (!abs.length) return hiddenNote
      ? `<section class="uv-area" data-testid="vw-uv-area-wrap">${hiddenNote}</section>` : '';
    const items = abs.slice(0, 3);   // 本服装最多 3 版横评；更多去 reports 仓翻
    _areaScoped = items;             // 按钮 data-i 是过滤后下标，3D 预览必须按对象取
    const html = items.map((ab, k) => {
      const jpath = ab.jsonpath || ('_rigcheck/reports/uv/' + (ctx.curAsset()?.dir || '') + '/' + (ab.file || '').replace(/\.obj$/i, '') + '.json');
      const png = '/' + jpath.replace(/\.json$/, '.png');
      const stem = jpath.split('/').pop().replace(/\.json$/, '');
      const t = ab.totals || {};
      const dens = (ab.density_median_4k_px_per_cm != null) ? ab.density_median_4k_px_per_cm : '—';
      const shells = (ab.shells || []).slice();
      const top = shells.slice(0, 12);
      const frags = shells.filter(s => (s.flags || []).includes('FACE_FRAGMENT_SHELL'))
        .map(s => `${s.shell}(${(s.area3_share * 100).toFixed(2)}%)`);
      const row = s => `<tr><td>${s.shell}</td><td>${(s.area3_share * 100).toFixed(2)}%</td>
          <td>${(s.uv_footprint_share * 100).toFixed(2)}%</td><td>${s.density_rel_median ?? '—'}</td>
          <td>${s.uv_islands}</td><td>${(s.flags || []).join(', ') || ''}</td></tr>`;
      return `<div class="uv-area-item" data-i="${k}" ${k ? 'hidden' : ''}>
      <h4>UV 面积预算 · ${esc(outfitTag(ab))} · ${esc(stem)} <span class="dim">${t.shells ?? '—'} 壳 / ${t.uv_islands ?? '—'} 岛(焊后) / 中位密度 ${dens} px/cm(4K)</span></h4>
      <div class="uv-area-legend" data-testid="vw-uv-area-legend">颜色 = 该壳 3D 面积份额（蓝小→黄棕大）；红 = 上部碎壳候选；编号 = 最大 12 壳。密度过/欠分配见下表 flags 列。</div>
      <button type="button" class="uv-resbar-i" data-open-area3d="${k}" data-testid="vw-uv-area3d-open"
        title="就地借单例视口渲染这份面积预算的壳色（与下表同源），可拖动旋转；静态三视留作对照">3D 实时看 →</button>
      <img class="uv-area-img" data-testid="vw-uv-area-img" src="${esc(png)}" width="520"
        alt="连通件渲染图：模型三视，每个 0.1mm 焊后 3D 连通壳一色（蓝小→黄棕大），大件标号，上部碎壳候选标红">
      <div class="uv-area-hint uv-map-note" hidden>连通件图不在盘（PNG 不进库）。本地出图（**与这份 json 同目录同 stem**，否则 GUI 仍判缺）：
        <code>python _rigcheck\\uv_area_budget.py ${esc(ab.file || '')} --png ${esc(jpath.replace(/\.json$/, '.png'))} --json ${esc(jpath)}</code>
        （texel density 相对全件中位，&gt;1 拿超额像素；碎壳是几何属性，UV 改不了）</div>
      <table class="pt uv-tbl"><tr><th>壳</th><th>3D 面积</th><th>UV 足迹</th><th>密度 rel</th><th>岛数</th><th>flags</th></tr>
      ${top.map(row).join('')}</table>
      <div class="uv-area-frag">${frags.length
        ? `碎壳候选（上部 &lt;0.5%）：${esc(frags.join(' · '))}。碎壳脸回生成端处理：走 skill <code>head-part-texture</code>（头部独立件单独出图）或局部重绘——重出整件是抽卡、不可复现（docs/721）`
        : '未标碎壳候选（上部 &gt;60% 且 3D 面积 &lt;0.5% 的壳）'}</div>
      </div>`;
    }).join('');
    const pick = items.length > 1
      ? `<div class="uv-area-pick" role="group" aria-label="面积预算版切换">
         ${items.map((ab, k) => `<button type="button" class="${k ? 'uv-area-goto' : 'uv-area-goto on'}" data-testid="vw-uv-area-btn" data-i="${k}"
           title="${esc(ab.file || '')}">${esc(outfitTag(ab))} · ${esc(String(ab.file || '').split('/').pop().replace(/\.obj$/i, '').slice(0, 20))}</button>`).join('')}
         <span class="dim">当前服装 ${esc(outfit || '未选')} · ${items.length} 版横评，点行切</span></div>` : '';
    return `<section class="uv-area" data-testid="vw-uv-area-wrap">
      <h4>UV 面积预算 <span class="dim">只列当前服装（${esc(outfit || '未选')}）的连通件密度横评；与上方 GLB 三问不同源，别混读</span></h4>
      ${hiddenNote}${pick}${html}</section>`;
  }

  /* OBJ 生成源 UV 读数（2026-12-04）：判读页只认 GLB 交付件三问（rev/.glb），24 份 OBJ 源
     uv_peek 读数被滤掉，只在判读页留一行「已隐去 N 份」——六份私服生成源文件明明有读数
     却看不到，等于白跑。这里把被滤的份数原样列在源选版 tab：无 rev/无三问字段，只给
     岛数/vt/工具口径，明示「不是 GLB 三问、不能混进观感判定」，按文件名排序方便按版本找。 */
  function renderObjSources(uv, outfit) {
    const all = uv.reports || [];
    // 与判读页同一把尺：按读数字段归口，不再看 file 后缀（4Kpbr 旧 .obj 读数曾因此被误隐）。
    const sc = scopeRows(all.filter(x => uvReadKind(x) === 'source'), outfit);
    const objs = sc.rows;
    const hiddenNote = scopeNote(sc.hidden, 'OBJ 源读数', outfit, 'vw-uv-hidden-obj');
    if (!objs.length) return hiddenNote
      ? `<section class="uv-objsrc" data-testid="vw-uv-objsrc">${hiddenNote}</section>` : '';
    objs.sort((a, b) => String(a.file || '').localeCompare(String(b.file || '')));
    const rows = objs.map(x => {
      const name = String(x.file || '').split('/').pop().replace(/_uv\.json$/, '');
      const isl = x.uv_islands ?? '—';
      return `<tr data-testid="vw-uv-obj-row"><td>${esc(name)}</td><td>${esc(isl)}</td>
        <td>${esc(x.vt ?? '—')}</td><td>${esc(x.tool || 'uv_peek.py')}</td></tr>`;
    }).join('');
    const groups = {};
    objs.forEach(x => {
      const name = String(x.file || '').split('/').pop().replace(/_uv\.json$/, '');
      const key = name.replace(/[-_]v\d+.*$/i, '') || name;
      groups[key] = (groups[key] || 0) + 1;
    });
    const gtxt = Object.entries(groups).map(([k, n]) => `${esc(k)} ×${n}`).join(' · ');
    return `<section class="uv-objsrc" data-testid="vw-uv-objsrc">
      <h4>OBJ 生成源 UV 读数 · ${esc(outfit || '全资产')} <span class="dim">${objs.length} 份 · 只有岛数/vt（uv_peek 口径），无贴图与密度字段，不能当观感判据</span></h4>
      ${hiddenNote}
      <div class="uv-objsrc-note">归口按读数字段，不看文件后缀：带贴图/密度的档（含 2K/4K/PBR）已进判读页横比表；这里只留旧 uv_peek 源读数。
        要看白模岛数就看这里，或到变体页「UV 岛数」块；判贴图糊不糊以判读页三问为准。</div>
      <div class="uv-objsrc-groups">${gtxt}</div>
      <table class="pt uv-tbl"><tr><th>生成源文件</th><th>UV 岛</th><th>vt</th><th>工具</th></tr>${rows}</table>
    </section>`;
  }

  /* GLB 三问读数件选版（2026-12-06）：S3.5 的顺序是「先定产物，再判这一版」。
     判读页只显示当前选中件；全服装 GLB 读数横比表归源选版，别在判读首页并排列所有产物。
     表行/按钮都锁 _uvManual，避免自动退指针件把用户刚选的版弹回去（195 的坑）。 */
  function renderThreeqPicker(rows, outfit) {
    if (!rows.length) return '';
    const want = (glbStemOf(ctx.curAsset()) || '').toLowerCase();
    const stemOf = x => (x.file || '').split('/').pop().replace(/\.glb$/i, '').toLowerCase();
    const isPtr = x => !!want && stemOf(x) === want;
    const bodyRows = rows.map((x, i) => {
      const s = x.island_density || {};
      const cc = UV_CODE_CLASS[x.verdict_code] || 'warn';
      return `<tr data-testid="vw-uv-row" data-i="${i}" class="${i === _uvSel ? 'on' : ''}" tabindex="0"
          aria-label="${esc(x.file || '')} 的 UV 读数，主判词 ${esc(x.verdict_code || '')}，回车选为判读件">
        <td>${esc(x.file || '?')}${isPtr(x) ? ' <b>指针</b>' : ''}</td>
        <td>${x.uv_islands ?? '—'}</td><td>${s.median ?? '—'}</td>
        <td>${s.blurred_lt500 ?? '—'}（${s.blur_area_pct ?? '—'}%）</td>
        <td>${s.worst_major ?? '—'}</td>
        <td>${x.tex_desc && x.tex_desc !== '无' ? `${esc(x.tex_desc)} ×${x.textures ?? 1}` : '无'}</td>
        <td>${x.materials}</td><td>${x.vram_mb ?? '—'}</td>
        <td class="code ${cc}">${esc(x.verdict_code || '—')}</td>
        <td>${i === _uvSel ? '<b>当前判读</b>' : '<button type="button" data-pick="' + i + '">判读这版</button>'}</td></tr>`;
    }).join('');
    return `<section class="uv-threeq-pick" data-testid="vw-uv-threeq-pick">
      <h4>GLB 三问读数件 · 先选版再判读 <span class="dim">${esc(outfit || '全服装')} · ${rows.length} 版</span></h4>
      <div class="uv-objsrc-note">这里才是选版入口：定下这版 UV 产物，判读页只读它。不同产物的拓扑/展 UV 方式不同，并排数字不是同一把尺。</div>
      <table class="pt uv-tbl" data-testid="vw-uv-table"><tr>
        <th>读数件</th><th>岛</th><th>岛级 median</th><th>低密度岛（占表面）</th><th>大岛最糊</th>
        <th>贴图</th><th>材质</th><th>显存 MB</th><th>主判词</th><th>操作</th></tr>
        ${bodyRows}</table>
    </section>`;
  }

  /* 缺图 onerror + 面积预算版切换：PNG 不进库，主流程与「无 GLB 三问」早退分支共用。
     12-04 五 tab 后调用方传的是各 tabpanel 的 body，函数本身不关心容器是谁。 */
  function bindUvExtras(body) {
    body.querySelectorAll('[data-testid="vw-uv-map"]').forEach(map => {
      map.onerror = () => {
        map.hidden = true;
        const h = body.querySelector('.uv-map-missing');
        if (h) h.hidden = false;
      };
    });
    body.querySelectorAll('[data-testid="vw-uv-area-img"]').forEach(img => {
      img.onerror = () => {
        img.hidden = true;
        const h = img.parentElement.querySelector('.uv-area-hint');
        if (h) h.hidden = false;
      };
    });
    body.querySelectorAll('[data-testid="vw-uv-area-btn"]').forEach(b => {
      b.onclick = () => {
        const i = +b.dataset.i;
        body.querySelectorAll('.uv-area-item').forEach(it => {
          it.hidden = (+it.dataset.i !== i);
        });
        body.querySelectorAll('[data-testid="vw-uv-area-btn"]').forEach(x => {
          x.classList.toggle('on', +x.dataset.i === i);
        });
        // 3D 正开着就跟着换版本，别让画面停在上一份预算的壳色上。
        // data-i 是过滤后下标，传对象而不是原始序号——否则私服视图会打开居家服预算。
        if (!ctx.$('uvArea3dHost')?.hidden && _areaScoped[i]) ctx.openArea3DPreview?.(_areaScoped[i]);
      };
    });
    body.querySelectorAll('[data-open-area3d]').forEach(b => {
      b.onclick = () => { const ab = _areaScoped[+b.dataset.openArea3d]; if (ab) ctx.openArea3DPreview?.(ab); };
    });
  }

  /* 判读页顶部资源导航条（2026-12-04）：默认进页只看得到 S5 三问，S3.5 桥接完成度与
     源选版面积预算都藏在子 tab 里——资源全的资产（芳乃 27 读数/3 面积预算/S3.5 表）不点
     就永远看不见。这里把"这套 UV 能不能交给贴图"的进度直接露头，点一下跳对应 tab。
     口径：数字一律取自 s35.label 与 uv.area_budgets（与子 tab 同源），不另算一份。 */
  function resourceBar(s35, uv, outfit) {
    const nArea = scopeRows(uv.area_budgets || [], outfit).rows.length;
    const s35Txt = s35?.label || '未登记';
    const m = /^(\d+)\/(\d+) 已通过$/.exec(s35Txt);
    const cls = !m ? 'off' : (m[1] === m[2] ? 'ok' : 'warn');
    return `<div class="uv-resbar" data-testid="vw-uv-resource-bar">
      <span class="uv-resbar-t">当前服装（${esc(outfit || '未选')}）UV 资源</span>
      <button type="button" class="uv-resbar-i ${cls}" data-gototab="bridge" data-testid="vw-uv-resbar-s35"
        title="切到 S3.5 桥接 tab 看逐项检查">S3.5 桥接 <b>${esc(s35Txt)}</b> →</button>
      <button type="button" class="uv-resbar-i ${nArea ? 'ok' : 'off'}" data-gototab="area"
        data-testid="vw-uv-resbar-area" title="切到选版 tab 看 GLB 三问读数件、面积预算图与 uv_peek 源读数">选版 <b>${nArea ? nArea + ' 份面积预算' : '无面积预算'}</b> →</button>
      <button type="button" class="uv-resbar-i" data-open-uv3d="1" data-testid="vw-uv-resbar-3d"
        title="就地借单例视口展开白模 3D，自动加载当前服装/生成源下的智能 UV OBJ 并切 UV 密度模式；可转可看 2D 岛联动，不跳变体页">3D 密度预览 →</button>
      <span class="uv-resbar-branch" data-testid="vw-uv-branch-note"
        title="docs/730：整模走 S3.5a Smart UV→S3.5b 贴图；拆分件 S3.6 直接贴图。贴图是两条分支共同下游，UV 只属整模分支">
        两道工序：整模 S3.5 UV→S5 贴图；拆分件直接 S5（不展 UV）</span>
    </div>`;
  }

  /* 导航条点击：只切 tab，不改读数选中态（读数仍由各 tab 自己的选择逻辑管）。
     早退分支也要绑——无 GLB 读数时 S3.5/源选版反而是唯一有内容的视图。 */
  function bindResourceBar(host) {
    host.querySelectorAll('[data-gototab]').forEach(b => {
      // 与 S3.5 卡「定位权威源」按钮同一条切 tab 路径（app.js 注入的 ctx.setUvTab → setPageTab）。
      b.onclick = () => ctx.setUvTab?.(b.dataset.gototab);
    });
    host.querySelectorAll('[data-open-uv3d]').forEach(b => {
      b.onclick = () => ctx.openUVDensityPreview?.();
    });
  }

  async function renderUVPane() {
    const curAsset = ctx.curAsset();
    const dir = curAsset?.dir;
    $('uvAsset').textContent = dir ? '读数拉取中…' : '未选资产';
    const body = $('uvBody');
    if (!dir) return noAsset(body, 'uvAsset');
    const outfit = ctx.curOutfit() || '';
    // 顶栏换服装：选中行/手动锁定跟着失效，不能把别套的读数带过来。
    if (_uvScopeOutfit !== outfit) { _uvSel = 0; _uvManual = null; _uvScopeOutfit = outfit; }
    if (!cacheGet('uv', dir)) cacheSet('uv', dir, fetch('/api/uv?dir=' + encodeURIComponent(dir))
      .then(r => r.json())
      // R14：同 partmap——失败响应不进缓存，下次进页自然重试
      .catch(e => { vlog('uv ' + dir, false, e); cacheDel('uv', dir); return { error: '接口不可达' }; })
      .then(v => { cacheSet('uv', dir, v); return v; }));
    const uv = await cacheGet('uv', dir);
    hdrAge('uvAsset', dir, 'uv', dir);
    // 五 tab 各自独立容器：换资产/重渲染时先清空，避免上一件的 S3.5/面积预算残留在新件里
    const bridge = $('uvBridgeBody'), area = $('uvAreaBody');
    bridge.innerHTML = ''; area.innerHTML = '';
    if (uv.error) { body.innerHTML = `<div class="irep">⚠ ${uv.error}</div>`; renderUVHot([], dir); _uv3d?.clear(); _uv3dCtx = null; return; }
    const rs0 = uv.reports || [];
    // 2026-12-04 归口改按读数字段（util.uvReadKind），不再按 file 后缀/rev：
    // 4Kpbr 旧读数 file=.obj 却带贴图、智能UV 是 .glb 却 textures=0——后缀与内容早已脱钩。
    // 三问字段齐的（贴图/密度/rev）进判读件表，只有 vt/岛数的 uv_peek 源读数归源选版。
    // error 早退在前：error 时 rs0 未消费，过滤块不执行。
    const threeqAll = rs0.filter(x => uvReadKind(x) === 'threeq');
    const scoped = scopeRows(threeqAll, outfit);
    const rs = scoped.rows;
    const skipped = rs0.length - threeqAll.length;
    // 必须拼进 body.innerHTML 模板：insertAdjacentHTML 插入的内容会被随后的整体赋值冲掉（12-04 CDP 实测）。
    const skipNote = (skipped
      ? `<div class="irep">另有 ${skipped} 份 uv_peek 源读数（只有岛数/vt，无贴图与密度字段）收在选版 tab——不做观感判据。</div>`
      : '') + scopeNote(scoped.hidden, '三问读数', outfit, 'vw-uv-hidden-threeq');
    // S3.5 桥接与面积预算各有独立 tab：即使无 GLB 三问，也照常渲染（OBJ 源选版不依赖 GLB 读数）
    const s35 = await renderS35Bridge(dir, rs);
    bridge.innerHTML = s35.html;
    if (!rs.length) {
      area.innerHTML = renderAreaBudgets(uv, outfit) + renderObjSources(uv, outfit);
      bindUvExtras(area);   // 面积预算缺图 onerror / 版切换（PNG 不进库）
      body.innerHTML = `${resourceBar(s35, uv, outfit)}${skipNote}<div class="guide">当前服装「${esc(outfit || '未选')}」尚无三问读数（有贴图/密度字段的 GLB 读数）。登记：<br>
      <code>python _rigcheck\\variant_scan.py --asset "${dir}"</code>（认 files.glb 指针跑 glb_uv_peek --json）<br>
      白模/零 UV 件属正常形态——单网格走 S3.5a 网页 Smart UV，拆分件直接 S3.5b（602/730）；本页等带贴图 GLB 交付件。</div>`;
      renderUVHot([], dir);   // 空态必须把热区面板收起来（165 F 项）——早退不渲染就会留着上一件的图
      _uv3d?.clear(); _uv3dCtx = null;   // 同源 3D 也收起来，别留上一件的几何
      bindResourceBar(body);
      return;
    }
    // 选中件：优先「指针 GLB 同名」的那份读数（文件名不等于指针，认 asset.json 的 files.glb.raw），
    // 落空退到第一份；下表行可点选切换三问块。
    // 195 补一条：指针件本身无贴图（如小春指针 koharu_sym_animated 是灰模）时，退到「带贴图的那份」并写明——
    // 否则进页第一屏永远是「无贴图 → 密度不可算」，正是 docs/192 要治的「不知道验证什么」。
    const want = (glbStemOf(curAsset) || '').toLowerCase();
    const stemOf = x => (x.file || '').split('/').pop().replace(/\.glb$/i, '').toLowerCase();
    const isPtr = x => !!want && stemOf(x) === want;
    const hasTex = x => !!x.total_texels;
    // 手动锁定优先：下列自动退档每次重渲染都会跑，若无条件执行，点表行/S3.5 定位按钮
    // 刚选中的件会被弹回指针件（docs/195 声称「仍可手动回灰模件」其实一直是假的）。
    if (_uvManual && _uvManual.dir !== dir) _uvManual = null;
    if (_uvManual) {
      const mi = rs.findIndex(x => stemOf(x) === _uvManual.stem);
      if (mi >= 0) _uvSel = mi;
    } else if (_uvSel >= rs.length || (want && !isPtr(rs[_uvSel]))) {
      let i = want ? rs.findIndex(isPtr) : -1;
      if (i >= 0 && !hasTex(rs[i])) {
        const t = rs.findIndex(x => hasTex(x));
        if (t >= 0) i = t;          // 指针件灰模 → 切到带贴图件（手动锁定时不再覆盖）
      }
      _uvSel = i >= 0 ? i : 0;
    }
    const r = rs[_uvSel];
    // 选版表归源选版：判读页只读当前这一版，避免把「先选产物」反转成「先横比全部产物」。
    area.innerHTML = renderThreeqPicker(rs, outfit) + renderAreaBudgets(uv, outfit) + renderObjSources(uv, outfit);
    bindUvExtras(area);
    const ptrRow = rs.find(isPtr);
    const switched = want && !isPtr(r) && !!ptrRow;   // 自动从指针件切走的场合必须披露
    const revBad = !!UV_REV_EXPECT && (r.rev || '') !== UV_REV_EXPECT;
    const isl = r.island_density || {}, td = r.texel_density_px_per_m || {};
    const fmt = (v, d = 0) => v == null ? '—'
      : Number(v).toLocaleString(undefined, { maximumFractionDigits: d });
    const tile = (label, value, unit, tone) => `<div class="uv-metric${tone ? ' ' + tone : ''}">
      <span>${esc(label)}</span><b>${value ?? '—'}${unit ? `<small>${esc(unit)}</small>` : ''}</b></div>`;
    // 密度尺：横轴 log10 从会糊线一半到最大读数，四档底色 + 中位/大岛两个游标。
    const blur = isl.blur_px_per_m || UV_BLUR_PX_PER_M;
    const ample = isl.ample_px_per_m || UV_AMPLE_PX_PER_M;
    const over = isl.over_px_per_m || UV_OVER_PX_PER_M;
    const bandColor = v => v == null ? '#8aa0b8' : v < blur ? '#e24b4a'
      : v < ample ? '#ba7517' : v < over ? '#378add' : '#7bd88f';
    const bandTone = v => v == null ? '' : v < blur ? 'bad' : v < ample ? 'warn' : 'ok';
    const densityGauge = (() => {
      const med = isl.median, worst = isl.worst_major;
      const lo = Math.max(1, blur / 2);
      const hi = Math.max(over * 1.2, med || 0, worst || 0, lo * 2);
      const pos = v => v == null || v <= 0 ? 0
        : Math.max(0, Math.min(100, (Math.log10(Math.max(v, lo)) - Math.log10(lo)) / (Math.log10(hi) - Math.log10(lo)) * 100));
      const seg = (a, b, color, label) => `<i style="left:${pos(a)}%;width:${Math.max(0, pos(b) - pos(a))}%;background:${color}" title="${esc(label)}"></i>`;
      return `<div class="uv-gauge" data-testid="vw-uv-density-gauge" role="img"
          aria-label="UV 密度尺：中位 ${fmt(med, 1)} px/m，大岛最糊 ${fmt(worst, 1)} px/m">
        <div class="uv-gauge-track">
          ${seg(lo, blur, '#e24b4a', '会糊')}${seg(blur, ample, '#ba7517', '临界')}
          ${seg(ample, over, '#378add', '富余')}${seg(over, hi, '#7bd88f', '过密')}
          <span class="uv-gauge-dot med" style="left:${pos(med)}%;background:${bandColor(med)}" title="岛级中位 ${fmt(med, 1)} px/m"></span>
          <span class="uv-gauge-dot worst" style="left:${pos(worst)}%;background:${bandColor(worst)}" title="大岛最糊 ${fmt(worst, 1)} px/m"></span>
        </div>
        <div class="uv-gauge-meta">
          <span class="med" style="color:${bandColor(med)}">中位 <b style="color:${bandColor(med)}">${fmt(med, 1)}</b> px/m</span>
          <span class="worst" style="color:${bandColor(worst)}">大岛 <b style="color:${bandColor(worst)}">${fmt(worst, 1)}</b> px/m</span>
          <span>会糊 &lt;${blur} · 临界 ${blur}–${ample} · 富余 ${ample}–${over} · 过密 ≥${over}</span>
        </div>
      </div>`;
    })();

    const blocks = UV_Q.map(q => {
      const c = r[q.code] || {};
      // ①方法轨在存量件上是常量：16/16 份读数全是 SAMPLE_FORBIDDEN（Tripo 件最低 404 岛 vs 闸门 200）。
      // docs/192 把它移出主判词，但整块仍按 warn 着色 = 页面视觉重心还是那句人人相同的红字。
      // 现降级成中性信息条；只有 NO_UV（白模件，真会阻断贴图阶段）保留告警色。
      const muted = q.key === 'method' && c.code === 'SAMPLE_FORBIDDEN';
      const cls = muted ? 'info' : (UV_CODE_CLASS[c.code] || 'warn');
      const tiles = {
        method: [
          tile('vt', fmt(r.vt), ''),
          tile('UV 岛 / 闸 ' + UV_ISLAND_GATE, fmt(r.uv_islands), '',
            r.uv_islands > UV_ISLAND_GATE ? 'warn' : 'ok'),
          tile('材质', r.materials ?? '—', '个'),
        ],
        quality: [
          tile('岛级 median', fmt(isl.median, 1), 'px/m', bandTone(isl.median)),
          tile('大岛最糊', fmt(isl.worst_major, 1), 'px/m', bandTone(isl.worst_major)),
          tile('低密度岛', fmt(isl.blurred_lt500), `个 / ${isl.blur_area_pct ?? '—'}%`,
            (isl.blurred_lt500 || 0) === 0 ? 'ok' : 'warn'),
          tile('三角级极差', fmt(td.spread_x, 1), '×'),
        ],
        cost: [
          tile('贴图', esc(r.tex_desc || '无'), ''),
          tile('总 texel', r.total_texels == null ? '—' : (r.total_texels / 1e6).toFixed(1), 'M'),
          tile('显存 RGBA8', fmt(r.vram_mb, 1), 'MB'),
          tile('POT / 退化', r.pot_ok == null ? '—' : (r.pot_ok ? '✓' : '⚠'), ' / ' + (r.degenerate_tri ?? '—'),
            r.pot_ok === false ? 'warn' : ''),
        ],
      }[q.key].join('');
      const pic = q.key !== 'quality' ? '' : (r.uvmap
        ? `<img class="uv-map" data-testid="vw-uv-map" src="/${r.uvmap}" width="420" height="420"
           alt="UV 岛分色图：逐岛按密度档平涂（红=低于会糊线，橙=临界，蓝=富余，绿=过密）">
         <div class="uv-map-note uv-map-missing" hidden>岛分色图不在盘（PNG 不进库，2026-11-30 证据图瘦身）。本地出图：<br>
           <code>glb_uv_peek.py 件.glb --json 读数.json --uvmap 图.png</code></div>
         <div class="uv-map-note">${r.uvmap_note ? '⚠ ' + esc(r.uvmap_note) + '。' : ''}
           这张图画的是<b>岛级 texel 密度档</b>，不是贴图内容；一格糊不糊 = 该岛的贴图像素 ÷ 世界面积。</div>`
        : `<div class="uv-map-note">该件没有岛分色图（零贴图，或读数出自未出图的旧版）。出图：<br>
         <code>glb_uv_peek.py 件.glb --json 读数.json --uvmap 图.png</code></div>`);
      return `<section class="uv-q ${cls}" data-testid="${q.testid}">
      <div class="uv-q-head">
        <h4>${q.title}</h4>
        <span class="uv-q-code code ${cls}">${esc(c.code || '—')}</span>
        <span class="uv-stage-tag st-s5"${q.key === 'method' ? ' data-testid="vw-uv-stage-s5"' : ''}>S5 本地判据</span>
        ${muted ? '<span class="uv-q-flag">存量件恒定</span>' : ''}
      </div>
      <p class="uv-q-ans">${esc(c.text || '—')}</p>
      <div class="uv-metrics ${q.key}">${tiles}</div>
      ${q.key === 'quality' ? densityGauge : ''}
      <details class="uv-q-why"><summary>判据说明</summary><p>${esc(q.ask)}</p></details>
      ${pic}
      <p class="uv-q-do${muted ? ' muted' : ''}">下一步：${esc(muted ? UV_DISPOSE_METHOD_MUTED : uvDispose(c.code))}</p>
    </section>`;
    }).join('');

    body.innerHTML =
      `${resourceBar(s35, uv, outfit)}
     ${skipNote}
     <div class="uv-read-current" data-testid="vw-uv-current">
       <span class="uv-rc-l">判读件</span><b>${esc(stemOf(r))}.glb</b>${isPtr(r) ? ' <span class="bg">指针</span>' : ''}
       <span class="dim">本服装 ${rs.length} 版 GLB 读数在「选版」选；判读页只读这一版</span>
       <button type="button" data-testid="vw-uv-goto-source">换版 →</button>
     </div>
     <div class="uv-verdict" data-testid="vw-uv-verdict">
       <span class="uv-chip ${UV_CODE_CLASS[r.verdict_code] || 'warn'}">${esc(r.verdict_code || '—')}</span>
       <span class="uv-verdict-text">${esc(r.verdict || '—')}</span>
       <span class="uv-rev ${revBad ? 'bad' : ''}">rev ${esc(r.rev || '无（旧版无此字段）')}${revBad ? ' ⚠ 旧判据，重跑' : ''}</span>
     </div>
       ${switched ? `<div class="uv-ptrnote" data-testid="vw-uv-ptrnote">指针件 <b>${esc(want)}.glb</b> 本身无贴图（${esc((ptrRow.check_quality || {}).code || 'NO_TEX')}），
       已自动选带贴图的 <b>${esc(stemOf(r))}.glb</b>；要看灰模件点位表第一行。</div>` : ''}
     <div class="uv-read-split">
     <section class="uv-3d-card" data-testid="vw-uv-3d-card">
       <div class="uv-3d-head"><b>判读视图 · ${esc(stemOf(r))}</b>
         <span class="dim">同源交付 GLB 的 three 渲染（不是变体页的 OBJ 白模）</span>
         <span class="uv-3d-tip">拖动旋转 · 滚轮缩放 · 点编号跳定位（圆点也可点）</span>
         <span class="uv-3d-jumps" data-testid="vw-uv-3d-jumps" role="group" aria-label="热区岛跳定位">
           ${(r.worst_islands_world || []).map((h, i) =>
             `<button type="button" data-testid="vw-uv-3d-jump" data-i="${i}" title="第 ${i + 1} 岛 ${h.px_per_m ?? '—'} px/m">#${i + 1}</button>`).join('')}
         </span></div>
       <div class="uv-3d-wrap">
         <canvas id="uv3dCanvas" data-testid="vw-uv-3d-canvas" role="img"
           aria-label="当前读数件的 three 渲染：按岛 texel 密度档着色，圆点为会糊/临界岛"></canvas>
         <div class="uv-3d-note" id="uv3dNote" data-testid="vw-uv-3d-note" hidden></div>
       </div>
       <div class="uv-3d-foot">颜色取本件岛分色图（与 ② 的 2D 图同档同色），几何与数字同读一份交付 GLB——
         换版去「选版」、点圆点跳定位。${Object.entries(UV_HOT_LEGEND).map(([k, v]) =>
           `<i style="background:${UV_HOT_COLORS[k]}"></i>${esc(v)}`).join('')}</div>
     </section>
     <div class="uv-read-data">${blocks}</div>
     </div>
     ${(() => {
        /* 195：大预览的归属必须自证。它画的是「当前 defect 数据」，与上方三问块（/api/uv 读数）不同源，
           旧文案只写「连通块≠UV岛」却没说这份数据是谁的——与 docs/193 治的「形变界面跨资产误读窗口」同族。 */
        const m = (ctx.metas() || []).find(x => x.file === ctx.DATA());
        const own = !ctx.DATA() ? 'no-data' : (!m || !m.asset) ? 'unknown'
                    : (m.asset !== (ctx.curAsset() || {}).dir) ? 'foreign' : 'own';
        const tag = own === 'foreign'
          ? `⛔ ${matchNote('foreign')}：这份 defect 属于 ${esc(m.asset)}`
          : own === 'unknown' ? `归属未知（${esc((ctx.DATA() || '').split('/').pop())}）`
          : own === 'own' ? `本资产 ${esc((ctx.DATA() || '').split('/').pop())}`
          : '未载入——到台账→数据源选一件 defect';
        return `<div class="uv-srcnote ${own === 'foreign' ? 'bad' : ''}" data-testid="vw-uv-srcnote">
           <b>定位 tab</b>里的<b>网格分块预览</b>（不是 UV 岛图）读的是 <b>defect 数据</b>：${tag}。
           ${own === 'foreign' ? '换资产不会自动换 defect，别把它的贴图与分块当本件读数。' : ''}
           它回答「网格分几块」，<b>不回答 UV 岛</b>——岛请看 ② 观感块里的岛分色图，岛数以本表为准（139 五轮）。`;
      })()}`;
    // S3.5 卡的「定位权威源」按钮：切到判读 tab 并选中那份读数，不让用户自己去表里找对应行。
    bridge.querySelectorAll('[data-testid="vw-s35-goto"]').forEach(b => {
      b.onclick = () => {
        const i = rs.findIndex(x => stemOf(x) === b.dataset.stem);
        if (i >= 0) {
          _uvSel = i; _uvManual = { dir, stem: b.dataset.stem }; renderUVPane();
          ctx.setUvTab?.('read');   // 12-04 五 tab：按钮在 S3.5 页，表在判读页，得切过去才看得见
        }
        else vlog('S3.5 权威源读数不在表里：' + b.dataset.stem, false);
      };
    });
    // R41-F3：目视三态写回（docs/1007 第四步）。按钮只由人点——AI 的动作止于出图+读快照。
    bridge.querySelectorAll('[data-testid="vw-s35-verdict"]').forEach(b => {
      b.onclick = async () => {
        const id = b.dataset.id, state = b.dataset.state;
        let note = '';
        if (state !== 'complete') {
          note = (window.prompt(`记录「${b.textContent}」说明：部位/现象（可留空）`) || '').trim();
        }
        const grp = b.closest('.s35-votes');
        if (grp) grp.querySelectorAll('button').forEach(x => { x.disabled = true; });
        try {
          const r = await fetch('/api/verdict', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ dir, outfit: ctx.curOutfit() || '', id, state, note })
          });
          const j = await r.json().catch(() => ({}));
          if (!r.ok || !j.ok) throw new Error(j.error || ('HTTP ' + r.status));
          vlog(`S3.5 ${id} → ${j.verdict_label || state}（${j.passed}/${j.total} 通过）`, true);
          cacheDel('s35', dir);
          renderUVPane();
        } catch (e) {
          vlog('S3.5 判定写回失败：' + (e?.message || e), false);
          if (grp) grp.querySelectorAll('button').forEach(x => { x.disabled = false; });
        }
      };
    });
    const pickReadRow = tr => {
      _uvSel = +tr.dataset.i;
      _uvManual = { dir, stem: stemOf(rs[_uvSel]) };
      renderUVPane();
      ctx.setUvTab?.('read');
    };
    area.querySelectorAll('[data-testid="vw-uv-row"]').forEach(tr => {
      tr.onclick = () => pickReadRow(tr);
      tr.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pickReadRow(tr); } };
      const b = tr.querySelector('[data-pick]');
      if (b) b.onclick = e => { e.stopPropagation(); pickReadRow(tr); };
    });
    body.querySelectorAll('[data-testid="vw-uv-goto-source"]').forEach(b => {
      b.onclick = () => ctx.setUvTab?.('area');
    });
    // 3D 卡上的岛号按钮：WebGL 圆点拾取属增强，键盘/脚本走这条稳定的 DOM 路径跳定位。
    body.querySelectorAll('[data-testid="vw-uv-3d-jump"]').forEach(b => {
      b.onclick = () => {
        _uvHotSrc = _uvSel; _uvHotDir = dir; _uvHotIdx = +b.dataset.i;
        ctx.setUvTab?.('locate');
        renderUVHot(rs, dir);
      };
    });
    // PNG 不进库（2026-11-30 证据图瘦身）：缺图不空挂，岛分色/连通件图给可复制出图命令，版切换切横评。
    bindUvExtras(body);
    bindResourceBar(body);
    drawUV();
    renderUVHot(rs, dir);
    // 3D 判读视图：几何/纹理/热区全取当前选中读数件，与上方三问同源。
    // canvas 随 body.innerHTML 重建 → 只在元素身份变化时换实例，避免泄漏 WebGL context。
    const c3 = $('uv3dCanvas');
    if (c3) {
      if (_uv3dCanvas !== c3) {
        _uv3d?.dispose();
        _uv3dCtx = null;
        _uv3d = createUv3d(c3, $('uv3dNote'), i => {
          if (!_uv3dCtx) return;
          _uvHotSrc = _uv3dCtx.i; _uvHotDir = _uv3dCtx.dir; _uvHotIdx = i;
          ctx.setUvTab?.('locate');
          renderUVHot(_uv3dCtx.rs, _uv3dCtx.dir);
        });
        _uv3dCanvas = c3;
      }
      _uv3dCtx = { rs, dir, i: _uvSel };
      const idn = r.island_density || {};
      const hotColors = (r.worst_islands_world || []).map(h => {
        const px = h.px_per_m || 0;
        if (px < (idn.blur_px_per_m || UV_BLUR_PX_PER_M)) return UV_HOT_COLORS.blur;
        if (px < (idn.ample_px_per_m || UV_AMPLE_PX_PER_M)) return UV_HOT_COLORS.ample;
        if (px < (idn.over_px_per_m || UV_OVER_PX_PER_M)) return UV_HOT_COLORS.rich;
        return UV_HOT_COLORS.over;
      });
      _uv3d.setData('/api/uvmesh?dir=' + encodeURIComponent(dir) + '&stem=' + encodeURIComponent(stemOf(r)),
                    r.uvmap ? '/' + r.uvmap : '', r.worst_islands_world || [], hotColors);
    }
  }

  /* 165：UV 热区定位——用 glb_uv_peek 的 worst_islands_world（归一化身高带 y∈[0,1] × 左右 x）
     做 2D 投影，不叠 3D：热区坐标属 GLB，单例视口画的是 OBJ 白模（不同源，硬叠会错位）。
     只回答三件事：糊岛在哪个高度带/哪一侧、密度差几倍、该用什么贴图策略。零新指标。
     195 两处口径修正：
     ① 显隐认「有没有会糊岛」（island_density.blurred_lt500），不再认「有没有密度最低岛」——
        旧版对 blurred=0 的件（茉子/芦花_sym/两件独角兽…）照样画 5 个点、标题写「5 个最糊岛」，
        而那几个点其实 6,677px/m = 会糊线的 13 倍，是「富余」不是「糊」。
     ② 配色改读**绝对阈值**（与岛分色图 glb_uv_peek 的 band 同源：会糊/临界/富余/过密），
        不再读「相对中位数比值」——旧比值在 median 6.5 万 px/m 的件上把富余岛判成橙色临界，
        同页两张图对同一座岛给相反结论。比值只留作详情里的次要说明。 */
  function renderUVHot(rs, dir) {
    const box = $('uvHot'); if (!box) return;
    // 归属守卫：_uvHotSrc/_uvHotIdx 是「当前资产 rs 数组的位置语义」，换资产后旧索引会
    // 悄悄套到新资产的另一份读数上（第 0/1 份都有热区时最隐蔽——不越界就不退档）。
    // 与 _uvManual={dir,stem} 同族：那次只锁了三问块，热区这块一直在裸用索引。
    if (_uvHotDir !== dir) { _uvHotSrc = -1; _uvHotIdx = 0; _uvHotDir = dir; }
    const withHot = rs.map((r, i) => ({ i, r, hot: r.worst_islands_world || [] }))
      .filter(x => x.hot.length && ((x.r.island_density || {}).blurred_lt500 || 0) > 0);
    if (!withHot.length) {
      box.hidden = true; return;
    }
    box.hidden = false;
    if (!withHot.some(x => x.i === _uvHotSrc)) _uvHotSrc = withHot[0].i;
    const cur = withHot.find(x => x.i === _uvHotSrc);
    if (_uvHotIdx >= cur.hot.length) _uvHotIdx = 0;
    const td = cur.r.texel_density_px_per_m || {};
    const idn = cur.r.island_density || {};
    const med = td.median || 0;
    const blurLine = idn.blur_px_per_m || UV_BLUR_PX_PER_M;
    // 分档边优先读读数自带值（glb_uv_peek 2026-12-01 起落 ample/over），configs 镜像只做旧读数兜底
    const ampleLine = idn.ample_px_per_m || UV_AMPLE_PX_PER_M;
    const overLine = idn.over_px_per_m || UV_OVER_PX_PER_M;
    const file = (cur.r.file || '').split('/').pop().replace(/_uv\.json$/, '') || cur.r.file || '?';
    const nBelow = cur.hot.filter(h => (h.px_per_m || 0) < blurLine).length;
    $('uvHotSrc').textContent = `${file} · 会糊岛 ${nBelow}/${cur.hot.length}（<${blurLine}px/m，全件共 ${idn.blurred_lt500} 个）`
      + ` · 中位 ${med || '—'} px/m · 极差 ${td.spread_x || '—'}×`;
    $('uvHotPick').innerHTML = withHot.map(x => {
      const f = (x.r.file || '').split('/').pop().replace(/_uv\.json$/, '') || '?';
      return `<button data-testid="vw-uv-hot-srcbtn" data-i="${x.i}" class="${x.i === _uvHotSrc ? 'on' : ''}" title="${esc(f)}">${esc(f.length > 18 ? f.slice(0, 17) + '…' : f)}</button>`;
    }).join('');
    $('uvHotPick').querySelectorAll('button').forEach(b => b.onclick = () => {
      _uvHotSrc = +b.dataset.i; _uvHotIdx = 0; renderUVHot(rs, dir);
    });
    const uvBand = px => {                       // 与 glb_uv_peek --uvmap 的 band 同档同色
      if (px < blurLine) return { c: UV_HOT_COLORS.blur, t: '会糊' };
      if (px < ampleLine) return { c: UV_HOT_COLORS.ample, t: '临界' };
      if (px < overLine) return { c: UV_HOT_COLORS.rich, t: '富余' };
      return { c: UV_HOT_COLORS.over, t: '过密' };
    };
    const pts = cur.hot.map((h, i) => {
      const xyz = h.center_xyz_m || [0, 0, 0];
      const x = Math.max(-1, Math.min(1, xyz[0] / 0.4));    // x 范围 ±0.4m → 左右半幅
      const y = Math.max(0, Math.min(1, xyz[1]));           // y 已是归一化身高
      const ratio = med ? (h.px_per_m || 0) / med : 0;
      const b = uvBand(h.px_per_m || 0);
      return { i, x, y, px: h.px_per_m, xyz, area: h.area_pct, band: bandLabel(y),
               color: b.c, tag: b.t, ratio, below: b.t === '会糊' };
    });
    // 正视图叠点（2026-12-04）：后端 _uv_hot_view 给出底图 + 每点屏幕百分比。
    // 与身高带同源同序（同一 hot 数组），颜色/选中态共用 uvBand()，两张图点同一个岛。
    // 没有底图（无 shots / GLB / bbox）就不渲染，退回身高带——不空挂一张坏图。
    const hv = cur.r.hot_view;
    const view = hv && hv.points && hv.points.length
      ? `<div class="uv-hot-view" data-testid="vw-uv-hot-view">
         <div class="uv-hot-view-cap">标准正视图 · 热区示意叠点 <span class="dim">同一岛与左侧身高带同色</span></div>
         <div class="uv-hot-view-canvas" role="img" aria-label="正视图叠加热区点：点击圆点看该岛详情">
           <img src="${esc(hv.front)}" alt="交付 GLB 标准正视图" loading="lazy">
           ${hv.points.map((q, i) => {
             const b = uvBand(q.px_per_m || 0);
             const below = b.t === '会糊';
             return `<button type="button" class="hot ${i === _uvHotIdx ? 'on' : ''} ${below ? '' : 'above'}"
               data-testid="vw-uv-hot-vpt" data-i="${i}" title="#${i} ${bandLabel((q.xyz || [])[1] || 0)} ${q.px_per_m}px/m ${b.t}"
               style="left:${q.px}%; top:${q.py}%; background:${b.c}"><span>${i + 1}</span></button>`;
           }).join('')}
         </div>
         <div class="uv-hot-view-note">${esc(hv.scale_note || '')}</div>
       </div>` : '';
    $('uvHotBody').innerHTML =
      `${view}
     <div class="uv-band" data-testid="vw-uv-hot-band" role="img" aria-label="热区身高带投影">
       <div class="axis"></div>
       ${BAND5.map((b, k) => `<span class="lbl" style="bottom:${(BAND_EDGES[k] + BAND_EDGES[k + 1]) / 2 * 100}%">${b}</span>`).join('')}
       ${pts.map(p => `<div class="hot ${p.i === _uvHotIdx ? 'on' : ''} ${p.below ? '' : 'above'}" data-testid="vw-uv-hot-pt" data-i="${p.i}"
          title="#${p.i} ${p.band} ${p.px}px/m ${p.tag}" style="left:${50 + p.x * 46}%; bottom:${p.y * 100}%; background:${p.color}"></div>`).join('')}
     </div>
     <div class="uv-hot-legend">${Object.entries(UV_HOT_LEGEND).map(([k, v]) =>
        `<span><i style="background:${UV_HOT_COLORS[k]}"></i>${v}</span>`).join('')}
        <span class="dim">空心 = 不在会糊线上（仅登记）</span></div>
     <div class="uv-hot-detail" id="uvHotDetail"></div>`;
    // 3D 判读视图的选中态与身高带同索引；热区源不是判读表选中件时清空高亮，避免两件岛号对串。
    _uv3d?.setHot(cur.i === _uvSel ? _uvHotIdx : -1);
    $('uvHotBody').querySelectorAll('.hot').forEach(el => el.onclick = () => {
      _uvHotIdx = +el.dataset.i; renderUVHot(rs, dir);
    });
    const p = pts[_uvHotIdx] || pts[0];
    // 处置文案改读 check_quality.code（139 五轮）：旧版拿 verdict 串做 `/禁|超标/` 正则猜，
    // 判词一改文案就静默变味——机器码才是可依赖的接口。面积占比决定「值不值得修」。
    const cq = cur.r.check_quality || {};
    const area = (cur.r.island_density || {}).blur_area_pct;
    const vsBlur = blurLine ? (p.px / blurLine) : 0;         // 认绝对线：会糊线的几倍/几成
    const strategy = UV_DISPOSE[cq.code]
      ? `【${esc(cq.code)}】低密度岛合计占表面 ${area ?? '—'}%，选中岛在<b>${p.band}</b>`
        + `（${p.px} px/m = 会糊线 ${blurLine} 的 ${vsBlur < 1 ? vsBlur.toFixed(2) + ' 倍（低于线）' : vsBlur.toFixed(1) + ' 倍（高于线，属' + p.tag + '）'}）`
        + `。${esc(UV_DISPOSE[cq.code])}`
      : `选中岛在<b>${p.band}</b>，${p.px} px/m；旧版读数没有三问字段，重跑 \`glb_uv_peek --json\` 后这里会给处置。`;
    $('uvHotDetail').innerHTML =
      `<div><span class="k">选中热区</span> <span class="v">#${p.i} · ${p.band} · ${p.xyz.map(v => +v.toFixed(3)).join(', ')}m · <b>${p.tag}</b></span></div>
      <div><span class="k">岛密度</span> <span class="v" style="color:${p.color}">${p.px} px/m</span>（会糊线 ${blurLine} 的 ${vsBlur.toFixed(2)}×｜中位 ${med || '—'} 的 ${(p.ratio * 100).toFixed(0)}%）
        · <span class="k">占表面</span> <span class="v">${p.area ?? '—'}%</span></div>
      <div><span class="k">退化三角</span> <span class="v">${cur.r.degenerate_tri ?? '—'}</span> · <span class="k">&lt;${blurLine} 岛</span> <span class="v">${cur.r.island_density?.blurred_lt500 ?? '—'}</span></div>
      <div class="uv-hot-tip">${strategy}</div>`;
  }

  return { renderUVPane, renderUVHot };
}
