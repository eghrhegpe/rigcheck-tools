// defect_viewer 主模块——从 index.html 内联抽出（2026-11-29，docs/105b：内联语法错误=整页假死无报错）
// 拆分第一批（2026-11-30）：零状态依赖的纯工具外提 js/util.js；本文件继续持有全部可变状态，
// 依赖状态的函数（sevCss/assetVisual/loadJson/paintStamp…）不许顺手搬进 util。
// 拆分第二批（2026-11-30）：固定舞台（renderer/scene/camera/controls/灯/网格/resize/动效）外提 js/stage3d.js；
// 叠加层、拾取、渲染循环、quad 同框仍在本文件（耦合数据层与 a11y 静态契约的 app.js 文本 grep）。
import * as THREE from 'three';
import { esc, fmtMm, boneName, TOGGLE_IDS, D_MODES, when, normalizeD, emptyD, deformOver,
  RENDER_ROLE, renderOf, imgTag, statusClass, statusLabel, stemOf,
  worstPose, ratioOf, deformPeak, overLinePoses, flagsBy, sevHex,
  critQueueSort, critAgeText, critAgeClass, critPlanSummary, critSettleCmd, critAssetsInline,
  boneAxisHtml, seamSlipHtml, glbGateBriefHtml } from './js/util.js';
import { createStage } from './js/stage3d.js';
import { createPageTabHost } from './js/page_tabs.js';
// 拆分第四批（2026-11-30）：缓存表 → js/cache.js；纯数据配置（tab 声明/置灰表/标签文案/调色标尺锚点）→ js/configs.js。
// 读模块级可变状态的函数（sevColor/applyGating/matchAssetDefect…）留在本文件，表只放数据。
import { cacheGet, cacheSet, cacheAge, clearCaches, cacheDel, cachedJson } from './js/cache.js';
import { STAGE_MIN, STAGE_CMD, PANESET, PAGE_META, D_TAB_SPECS, D_TAB_BY_KEY,
  V_TAB_SPECS, V_TABS, V_TAB_BY_KEY, VMIRROR, ROLE_LABEL, REF_ORDER, BAND5, BAND_EDGES,
  C_TAB_SPECS, C_TAB_BY_KEY,
  BONES_MIN, BUDGET_TIERS,
  RATIO_BAND_SMOOTH, RATIO_BAND_DOABLE, RATIO_BAND_HARD_SPLIT,
  glbStemOf, jsonStemOf, MATCH_NOTE, matchNote, STOPS, SEV_HEX,
  FLAG_SPEC, FLAG_NAME, FLAG_COLOR, flagCodeOf, partActionOf, PART_ACTIONS, PART_ACTION_LABELS, partActionWeight, VOL_NA,
  TOPO_NAME } from './js/configs.js';
// 拆分第五批（2026-11-30）：右侧面板/抽屉 UI 域 → js/ui.js（panelTab 状态、开合、Escape/Tab 焦点圈定）。
import { createUi } from './js/ui.js';
import { matchAssetDefect as _matchAssetDefect } from './js/match.js';
// 拆分第七批（2026-12-03）：贴图 UV 页域（renderUVPane/renderUVHot/renderS35Bridge）→ js/uv.js；
// 贴图材质页域（renderTexturePane）→ js/texture.js（docs/169 准入线：不读 app 顶层可变状态）。
// 顶层 let（noAsset/hdrAge/vlog/$/curAsset/metas/DATA/curOutfit）经工厂 ctx 的 getter 注入，
// 规避 152 那族 TDZ；渲染函数保留原名做转发（makePaneCtx 延迟建厂），TABFN/表行/S3.5 定位按钮零改动。
import { createUvPane } from './js/uv.js';
import { createTexturePane } from './js/texture.js';
// 2026-12-04：形变姿态排行改横向条形图（gate 阈值线 + 超线染红），纯渲染模块不读顶层状态。
import { poseChartHtml } from './js/pose_chart.js';
// 2026-12-04：分件预期 tab 的 multipart 逐件 UV/贴图 join（docs/751），纯函数模块不读顶层状态。
import { multipartRow, flagChipsHtml, multipartSummaryHtml } from './js/multipart_join.js';

let q = new URLSearchParams(location.search);   // syncUrl() 会随就地换数据/切资产重建（R13-F7）
// 12-04：深链首值单独冻结——syncUrl 会在首屏渲染期重建 q（姿态 off/off 等），
// 重建后 q 里已无原始 outfit/gen 深链；setAsset 初始化必须读这一份，否则
// 「S3.5 卡默认落点」会把显式 ?outfit= 深链顶掉（实测校服深链被私服覆盖）。
const Q_INIT = new URLSearchParams(location.search);
let _setAssetFirstCall = true;
const $ = id => document.getElementById(id);

// 右侧合并面板当前 tab（panelTab）→ js/ui.js 内部状态（拆分第五批），外部经 ui.panelTab() 读。
// status 提前并行拉：gate 要认「当前资产指针件」的阈值，不能等到页面后半段（R13-F4）
const _statP = fetch('/api/status').then(r => r.ok ? r.json() : null).catch(() => null);

// DATA 容错：404/坏 json 不再白屏——降级为空数据 + 在缺陷页 stats 里写明
// R13-F3：默认值不再硬编码某件 defect 读数（原先写死 congyu_textured = 旧线件），
// 没选数据源就老老实实空着，避免把别人的数字当本件判读。
// R13-F7：DATA / D / gate 由 const 改成可重赋——换读数走 switchData() 就地重建数据层，
// 不再 `location.search = ...` 把整个页面（含 THREE 场景与数 MB json）重载一遍。
let DATA = q.get('data') || '';

// 152 运行时日记（本轮失败排查的教训：纯前端环节「失败无日记」，CDP 人肉探了七轮才定位）。
// 每条 = {t, step, ok, extra(栈/原因)}；挂 window.__vlog 让命令行/CDP 一行读出：
//   Runtime.evaluate → JSON.stringify(window.__vlog)（home_shot 族验证脚本的收尾动作）。
// 失败不止进 console——关键动作失败同步写 #stats，人看页面也能看见。
window.__vlog = [];
const vlog = (step, ok, extra) => {
  const e = { t: new Date().toISOString().slice(11, 19), step, ok };
  if (!ok) e.extra = String((extra && extra.stack) || extra).slice(0, 400);
  window.__vlog.push(e);
  ok ? console.log('[vlog] ' + step) : console.error('[vlog] ' + step, extra);
  if (!ok && $('stats')) {
    $('stats').innerHTML = `<span class="warn">⚠ ${esc(step)} 失败：${esc(e.extra?.split('\n')[0])}（CDP 日记 window.__vlog）</span>`;
  }
  return e;
};
// 未捕获异常/未处理 rejection 也进 __vlog（CDP 监听 task 会崩，window 级钩子不依赖它）
window.addEventListener('error', ev => vlog('uncaught ' + (ev.message || ''), false, ev.error || ev.message));
window.addEventListener('unhandledrejection', ev => vlog('unhandledrejection', false, ev.reason));

// normalizeD / emptyD → js/util.js（纯函数，拆分第一批）。
let D = emptyD(), gate = 9, gateSrc = '缺省';

async function loadJson(url) {
  if (!url) {
    D = Object.assign(emptyD(), { no_source: true });
    $('stats').textContent = '未选数据源：到「数据源」页挑一件 defect 读数，或从资产卡点「缺陷定位」。';
    return;
  }
  $('stats').textContent = '正在加载数据…（defect json 可达数 MB）';
  try {
    // R14 读数缓存：reports/ 下的 defect json 落盘后不可变（同名重导走 switchData 的 fresh 分支清缓存），
    // 切走再切回 = 复用已解析对象，零网络零 JSON.parse。/api/obj-three 不在其列——
    // 后端按 obj mtime 会重生成，同 URL 内容可变，必须每次现拉（后端侧已有字节缓存）。
    const cachable = url.startsWith('/_rigcheck/reports/');
    const hit = cachable && cacheGet('defect', url);
    if (hit) { D = normalizeD(hit); return; }
    const r = await fetch(url);
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const doc = await r.json();
    if (cachable) cacheSet('defect', url, doc);
    D = normalizeD(doc);
  } catch (e) {
    D = Object.assign(emptyD(), { load_error: String(e) });
    $('stats').textContent = `⚠ 数据加载失败：${url}（${e}）。请到「数据源」选可用项。`;
  }
}

// gate 单源（R13-F4）：阈值认「当前资产的指针件」（status_scan 从探针带出的 身高×0.9%），
// 不是「当前加载的 json」——两者经常不是同一件（旧线/跨资产读数），拿 json 的 gate 上色会错量级。
// 这里只留深链 ?asset= 的兜底；真正的口径由 recomputeGate() 在切资产/换数据时重算（R13-F7）。
const _stat0 = await _statP;
let stat = _stat0;
const _urlAsset = (_stat0?.assets || []).find(a => a.dir === q.get('asset')) || null;
// mm/gate 四档色阶（与热力条同语义），文字侧/数据源卡共用。
// 色值不再手抄：SEV_HEX 由 configs.js 从 STOPS 派生（旧版顶档手抄成 '#ff7bd5'，与 STOPS/图例的
// #c81e6e 分叉——同一条数据在热力条与文字表上显示两种颜色，2026-12-02 收口）。
// R38-F32：档位本体下移到 util.sevHex(mm, g)，gate 改**显式入参**，这里只剩「默认取本页 gate」。
// 默认值保留是因为形变页/姿态列表的数据（D.poses）与 recomputeGate 的 gate 同源；
// 数据来自别处（动作页的指针 asset.json、数据源卡里跨资产的读数）必须显式传各自 gate，
// 否则「倍数按 A、颜色按 B」这种同行分叉会一路绿到用户眼前。
const sevCss = (mm, g = gate) => sevHex(mm, g) || 'var(--dim)';
// datasources 与 DATA 并行拉（原先串行多等一次 RTT）
const _metasP = fetch('/api/datasources').then(r => r.ok ? r.json() : null).catch(() => null);
let metas = await _metasP;
const apiOK = metas !== null;
/* 数据源重取：⟳ 刷新（:1980）与「刚跑完 defect 导出」的 switchData（:2451）两处共用。
   这两处**必须绕开前端缓存直拉**——新读数得先进列表，否则下拉与归属对不上（R13-F7/F8），
   所以别把它们换成 cachedJson。出错不吞，交给调用方的 try 报「刷新失败」。 */
async function metasFresh() {
  const ms = await (await fetch('/api/datasources')).json();
  if (Array.isArray(ms)) metas = ms;
  return metas;
}

/* ---------- 编排 2.0（142/E4：rail=阶段轴 + 置灰 + 台账子页；A+B 骨架沿用） ---------- */
let curAsset = null, curNext = '', curTab = 'overview', ledSec = 'assets';
// D_TAB_SPECS / D_TAB_BY_KEY / PANESET / PAGE_META → js/configs.js（拆分第四批；
// 原先「声明跟着 curTab 走防 TDZ」的讲究对 import 绑定不存在——跨文件导入在任何顶层语句前就绪）。
let dTab = 'overview', _d3dAutoFocused = false, _dReady = false;
// 次级维度（159）：主档仍是 dir；服装/生成源是资产内两级归属，选择随资产切换复位。
let curOutfit = null, curGen = null;
// 12-04：旧深链 ?tab=texture 落到 UV 页贴图 tab 的暂存值（startTabFromUrl 早于初始化块，不能用 const 后置）
let uvTabInit = null;
// 161：旧深链 ?tab=part 兼容——分件已并入变体页第五 tab，阶段轴不再有独立入口。
// ?vtab=parts 可直接落到分件预期；其余 vtab 值同样按 V_TABS 白名单还原。
function startTabFromUrl() {
  const t = q.get('tab');
  if (t === 'part') { vTab = 'parts'; return 'variant'; }
  // 12-04：贴图材质并入 UV 页第五 tab。旧深链 ?tab=texture 不 404/不静默丢，落到 UV 页并选中贴图 tab。
  if (t === 'texture') { uvTabInit = 'texture'; return 'uv'; }
  const vt = q.get('vtab');
  if (t === 'variant' && V_TABS.includes(vt)) vTab = vt;
  const vm = q.get('vmode');   // 162：白模诊断模式深链
  if (vm && ['clay', 'comp', 'sus', 'flags', 'band', 'uvdensity'].includes(vm)) {
    vMode = vm;
    // 按钮是静态 DOM，变量改了必须同步高亮，否则深链着色对了但界面还停在 sus
    document.querySelectorAll('#vModes .vmode').forEach(b => {
      const on = b.dataset.mode === vm;
      b.classList.toggle('on', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
  }
  return t;
}
// PAGE_META → js/configs.js（拆分第四批）。
function showPane(k) {
  const leavingVariant = curTab === 'variant' && k !== 'variant';
  // P0/P1/P2：UV 判读、面积预算、动作页都可能持有借来的单例视口；离开任一个都按 borrower 归还。
  const leavingBorrowed = k !== curTab && (curTab === 'uv' || curTab === 'anim');
  curTab = k;
  document.querySelectorAll('#rail button[data-tab]').forEach(x => {
    const on = x.dataset.tab === k;
    x.classList.toggle('active', on);
    if (on) x.setAttribute('aria-current', 'page');   // 154：读屏知道当前在哪一页（154 §六：非当前页不写 aria-current="false"，省略即默认）
    else x.removeAttribute('aria-current');
  });
  for (const p of PANESET) {
    const el = $('pane-' + p);
    const flex = p === 'ledger' || p === 'defect' ||
      (p === 'variant' && $('v3dHost') && !$('v3dHost').hidden);  // 变体页 3D 态改用 flex 列（顶部让位）
    if (el) el.style.display = (p === k) ? (flex ? 'flex' : 'block') : 'none';
  }
  // 离开借走视口的页：退出四版同看、按 borrower 归还；回形变页按 S2–S3 图层重铺
  if (leavingVariant || leavingBorrowed) {
    if (leavingVariant && typeof exitQuad === 'function') exitQuad();
    releaseViewport();
    if (k === 'defect') setStageLayers('defect');
  }
  renderPageHeader();
  if (k === 'refimg' || k === 'uv') setPageTab(pageTabs.active());   // 12-04：恢复素材/UV 页上次子 tab，面板显隐与 tab 选态同步
  if (k === 'defect') setDefectTab(dTab);   // 163：恢复上次的子页（默认概览），隐藏态与尺寸一起重算
  if (k === 'defect' || (k === 'variant' && $('v3dHost') && !$('v3dHost').hidden)) requestAnimationFrame(resize);
  emitStateHook();   // 208：tab/vtab/vmode 是快照字段——切页必刷，初始化期是空实现不会踩 TDZ
}

/* 2026-12-04 P0：UV 判读页「3D 密度预览」入口——就地借形变页单例视口到判读 tab，
   自动选中本资产智能 UV OBJ 并切密度模式。判读与 3D 同屏，不再跳到变体页打断流。
   找不到带 vt 的 OBJ 就安静退回（按钮置灰在 uv.js 侧按 isUVPreviewable 判），不猜件、不拿 GLB 冒充。 */
async function openUVDensityPreview() {
  const dir = curAsset?.dir;
  if (!dir) return;
  const pm = await partmap(dir);
  const vs = (pm?.variants || []).filter(v => v.registered && !v.broken);
  // 12-04 P0：变体 name 可带「服装/生成源/阶段/件名」路径。不按当前归属收窄会挂到
  // 别的服装的同名智能 UV 件上（实测默认服装私服却选中居家服-v4_副本）——挂错件比没图更糟。
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  const inGen = gen ? vs.filter(v => v.dir === gen.dir) : vs;
  const inOutfit = curOutfit
    ? inGen.filter(v => {
        const s = String(v.name || '').replace(/\\/g, '/');
        return s.startsWith(curOutfit + '/') || s.includes('/' + curOutfit + '/');
      })
    : inGen;
  const pool = inOutfit.length ? inOutfit : inGen;
  const uvObj = pool.find(v => /\/(智能UV|[^/]*?uv[^/]*?)\//i.test(String(v.name || '').replace(/\\/g, '/')))
    || pool.find(v => /uv/i.test(v.name || ''));
  if (!uvObj) return;   // 当前归属没有带 vt 的智能 UV 件：安静退回，不跨服装借件
  if (curTab !== 'uv') showPane('uv');
  setPageTab('read');   // 宿主在判读 tab；从别的 tab 调入口也要先回到这里
  await switchData(`/api/obj-three?dir=${encodeURIComponent(dir)}&obj=${encodeURIComponent(uvObj.name)}`);
  if (!borrowViewport($('uv3dHost'), 'uv')) return;
  const nm = $('uv3dName'), mt = $('uv3dMeta');
  if (nm) nm.textContent = stemOf(uvObj.name);
  // faces 是整数不是数组：写 (D.faces||[]).length 会得到 undefined 并在 toLocaleString 抛错，
  // 中断后面的 setVMode —— 上一轮实测就是「视口借来了但停在素模、2D 浮窗不出现」。
  const nFace = Number(D.n_faces || D.faces || 0);
  if (mt) mt.textContent = `${nFace.toLocaleString()} 面 · ${(D.uvs || []).length.toLocaleString()} vt · 读数 obj_three`;
  setStageLayers('variant');   // 白模图层（不碰形变图层）
  setVMode('uvdensity');
  setVariantView('front');
  requestAnimationFrame(resize);
  $('uv3dHost')?.scrollIntoView({ block: 'nearest' });
}

/* 12-04 P1：面积预算「3D 实时看」——就地借同一单例视口，把静态三视换成可转的壳色模型。
   壳色只读 uv_area_budget 的权威 JSON（/api/area3d），不在这里重算密度/份额。
   找不到与这份预算同名的登记 OBJ 就安静退回，不拿别的版本冒充。 */
async function openArea3DPreview(rec) {
  const dir = curAsset?.dir;
  if (!dir || !rec) return;
  // 12-04：入参是 UV 页按当前服装过滤后的预算对象。旧口径传 mtime 序号，
  // 私服视图点「3D 实时看」会打开居家服的壳色——挂错图比没图更糟。
  let ab = rec;
  if (typeof rec === 'number') {
    const uv = await fetch('/api/uv?dir=' + encodeURIComponent(dir)).then(r => r.json()).catch(() => null);
    ab = (uv?.area_budgets || [])[rec];
  }
  if (!ab) return;
  if (curOutfit && ab.outfit && ab.outfit !== curOutfit) return;
  const pm = await partmap(dir);
  const base = String(ab.file || '').replace(/\\/g, '/').split('/').pop();
  // 同名 OBJ 在多个服装下都可能有登记：先按生成源、再按服装收窄，不能靠 basename 全库找。
  const vs = (pm?.variants || []).filter(v => v.registered && !v.broken);
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  let pool = gen ? vs.filter(v => v.dir === gen.dir) : vs;
  if (curOutfit) {
    const own = pool.filter(v => {
      const s = String(v.name || '').replace(/\\/g, '/');
      return s.startsWith(curOutfit + '/') || s.includes('/' + curOutfit + '/');
    });
    if (own.length) pool = own;
  }
  const v = pool.find(x =>
    String(x.name || '').replace(/\\/g, '/').split('/').pop() === base);
  if (!v) return;
  if (curTab !== 'uv') showPane('uv');
  setPageTab('area');
  await switchData(`/api/area3d?dir=${encodeURIComponent(dir)}&obj=${encodeURIComponent(v.name)}`, { force: true });
  if (!borrowViewport($('uvArea3dHost'), 'uv')) return;
  const nm = $('uvArea3dName'), mt = $('uvArea3dMeta');
  if (nm) nm.textContent = base.replace(/\.obj$/i, '');
  if (mt) mt.textContent = `${D.n_shells ?? '—'} 壳 · ${(D.n_tris || 0).toLocaleString()} 面 · 壳色来自 uv_area_budget JSON`;
  applySurface();
  setAreaView('front');
  requestAnimationFrame(resize);
  $('uvArea3dHost')?.scrollIntoView({ block: 'nearest' });
}
function setAreaView(which) {
  if (which === 'top') {
    if (!geo || !center) return;
    camera.position.copy(center).add(new THREE.Vector3(0, Math.max(radius, 1e-3) * 2.6, 0));
    camera.up.set(0, 0, -1);
    controls.target.copy(center); controls.update();
    return;
  }
  setVariantView(which === 'front' ? 'front' : 'side');
}

/* 12-04 P2：动作卡就地 3D——此前点卡必跳形变页，逐帧撕裂得在两页之间来回找。
   数据仍走同一份 animdefect JSON（不另算姿态），只是把单例视口借到动作页；
   形变页的 dTab 同步设为 3d，切回去时视口已归还到 #dViewStage，状态连续。 */
async function openAnim3D(f, dir) {
  if (!f) return;
  // 12-04：深链/旧状态可能绕过动作页的服装闸；这里再挡一次，别把别套逐帧读数搬进当前视口。
  const srcMeta = (metas || []).find(x => x.file === f);
  if (curOutfit && srcMeta?.outfit && srcMeta.outfit !== curOutfit) {
    toast(`这份逐帧读数属于「${srcMeta.outfit}」，当前看「${curOutfit}」——已挡下`);
    return;
  }
  // 动作卡只在本资产的动作页出现，curAsset 已经是它——不要再走首页那条 setAsset/findAsset
  // 路径（findAsset 是初始化块内的局部函数，这里引用会在点卡时 ReferenceError）。
  await switchData(f, { force: true });   // 不传 tab：留在动作页
  dTab = '3d';
  setDefectTab('3d');                    // 铺形变图层 + 姿态叠加（视口稍后搬走）
  if (!borrowViewport($('anim3dHost'), 'anim')) return;
  const base = String(f).replace(/\\/g, '/').split('/').pop().replace(/\.json$/i, '');
  const nm = $('anim3dName'), mt = $('anim3dMeta');
  if (nm) nm.textContent = base;
  if (mt) mt.textContent = `${(D.poses || []).length} 帧 · gate ${gate ?? '—'}mm · 读数 animdefect`;
  setDMode('heat');                      // 动作页要看的是形变热力，不是默认素模
  requestAnimationFrame(resize);
  $('anim3dHost')?.scrollIntoView({ block: 'nearest' });
}

/* ---------- 白模 3D 就地渲染（C）：白模专用面板 + 借视口，渲染器单例不动 ----------
   不新建 canvas / WebGL 上下文 —— 只把 #viewport 搬进变体页的 #v3dHost；
   形变页的 #panel 留在原处（那 10 个开关对白模无意义）。
   162：着色走独立单选模式 vMode（素模/连通块/可疑件/判据/高度带），
   不再镜像 tComp/tSus——互斥着色在 UI 上必须显式，两个都勾只会骗人。
   只剩网格与线框两个显示开关镜像 t*，不参与颜色编码。 */
// VMIRROR → js/configs.js（拆分第四批）。
// 12-04 P0：单例视口的「谁借谁还」。此前只有 variant 借、离开 variant 固定还回 defect；
// UV 判读要就地看 3D，就必须在同一条借还链上多一个 borrower，而不是再开 WebGL 上下文。
let _vpBorrower = null, _vpHostId = null;   // null | 'variant' | 'uv'；null = 视口在形变页 #dViewStage（默认家）
// 白模成像管线的统一守卫：变体页 3D tab 或 UV 判读就地借来的视口，都走 obj_three 分色。
// 三处旧守卫各写 curTab/vTab，漏一处就会在 UV 页把密度图渲染成形变的 dmode。
const whiteStageActive = () => (curTab === 'variant' && vTab === '3d') || _vpBorrower === 'uv';
function borrowViewport(host, who) {
  const vp = $('viewport');
  if (!host || !vp) return false;
  if (_vpBorrower && _vpBorrower !== who) releaseViewport();
  // 同一 borrower 换宿主（UV 判读 → 源选版）：直接搬 canvas，不要归还再借——
  // 归还会把视口塞回形变页一帧，且把旧宿主的 hidden 状态留在错误的地方。
  if (_vpHostId && _vpHostId !== host.id) {
    const old = $(_vpHostId); if (old) old.hidden = true;
  }
  host.appendChild(vp);
  host.hidden = false;
  _vpHostId = host.id;
  _vpBorrower = who;
  if (who === 'variant') {
    // 顶部让位：四卡压成横条、视口 flex:1 吃满剩余高度（页头已全局压缩，只动变体页 3D 态）
    $('pane-variant').classList.add('v3d-open');
    $('pane-variant').style.display = 'flex';   // showPane 的内联 block 优先级高于 class
  }
  return true;
}
function borrow3DToVariant() { return borrowViewport($('v3dHost'), 'variant'); }
function releaseViewport() {
  const vp = $('viewport');
  if (!vp || !_vpBorrower) return;
  if (_vpBorrower === 'variant') {
    $('pane-variant').classList.remove('v3d-open');
    if (curTab === 'variant') $('pane-variant').style.display = 'block';
  }
  // 宿主统一按 _vpHostId 收起（P0 的 uv3dHost / P1 的 uvArea3dHost 都走这里）
  if (_vpHostId) { const h = $(_vpHostId); if (h) h.hidden = true; }
  _vpHostId = null;
  _vpBorrower = null;
  // 默认家仍是形变页 3D 定位 tab（#dViewStage），不能再 append 到 pane 末尾——
  // 那会落到 tab 外面，切概览时跟着露出来。
  ($('dViewStage') || $('pane-defect')).appendChild(vp);
}
function return3DToDefect() { releaseViewport(); }
/* 变体页五 tab（161）：概览=分色缩略图 / 3D=单版白模 / 4模同框=2×2 / 数据表=矩阵 / 分件预期=逐件体检。
   分件预期从阶段轴独立模块搬回这里（docs/161）：变体登记已含逐件读数与可疑判据，
   再开一个 rail 入口属于重复建模。概览是默认落地页：先看四版外观，点卡片才进 3D。
   渲染器是形变页借来的单例 #viewport——只有 3D 与 4模同框占用它；
   切到概览/数据表/分件预期必须归还，否则隐藏 tab 里挂活上下文，切回尺寸错乱。 */
/* 164：五 tab 的唯一声明 → js/configs.js（拆分第四批）。
   DOM 生成、显隐映射、方向键漫游、能力门控全读这一份——
   之前散在 index.html 按钮块 / V_TABS / setVariantTab.on / vtabKeys.ids 四处，
   加一个 tab 要改四处，漏一处就出深链不同步（161/162 都栽过）。 */
let vTab = 'overview';
// 164 门控：按当前生成源的已登记变体数（.obj/.glb）决定哪些 tab 可用；原因写进 title 和容器后的提示条。
let _vGateNote = null, _vGateState = {};
function applyVariantTabGate(nVariants, genName) {
  const g = _vGateState = { quad: nVariants >= 2, parts: nVariants >= 1 };
  const why = {
    quad: nVariants >= 2 ? '' : `仅 ${nVariants} 版登记，4模同框至少需 2 版`,
    parts: nVariants >= 1 ? '' : (genName ? `生成源「${genName}」无变体读数（先跑 variant_scan）` : '尚无已登记的逐件读数'),
  };
  for (const s of V_TAB_SPECS) {
    const el = $(s.id); if (!el) continue;
    const disabled = g[s.key] === false;
    el.disabled = disabled;
    el.title = disabled ? why[s.key] : '';
  }
  // disabled 按钮不派发 click；把原因放在 tab 栏里让人看得见，而不是靠 hover 猜
  const note = $('vTabsNote');
  const blocked = Object.values(why).filter(Boolean);
  if (note) {
    note.textContent = blocked.length ? '⚠ ' + blocked.join(' · ') : '';
    note.hidden = !blocked.length;   // 常驻 DOM、按显隐切换：契约静态 testid 与 role=status 都稳定
  }
  _vGateNote = blocked;
  // 深链落在被禁用的 tab：退回概览，别让隐藏 tab 里挂活上下文
  if (g[vTab] === false) { vTab = 'overview'; setVariantTab('overview'); }
}
let _vActiveObj = null;   // 当前 3D 直显的 obj（切概览/数据表再切回时恢复；换资产/换生成源必须清，见 setAsset / bindDimPicker）
/* 3D tab 直显某版：先载 obj-three 读数，再借形变页的单例视口到本页。
   概览页的彩色分色图只作缩略；进 3D tab 才是白模诊断视图——两 tab 两种成像管线，不再塞一张卡。 */
async function openVariant3D(obj, dir) {
  if (!obj || !dir) return;
  if (quadOn) exitQuad();   // 先释放四份场景（本函数马上要直显新 obj）
  _vActiveObj = obj;
  syncVariantFocus(obj);   // 显示哪版就选中哪版：三处高亮统一由这里兜底（含首次进 3D 时 chip 未定的情形）
  await switchData(`/api/obj-three?dir=${encodeURIComponent(dir)}&obj=${encodeURIComponent(obj)}`);
  if (!borrow3DToVariant()) return;
  const pm = await partmap(dir);
  const vv = (pm?.variants || []).find(x => x.name === obj) || {};
  const sus = vv.n_suspect ?? 0;
  $('v3dSummary').innerHTML = `<b style="color:var(--tx)">${esc(stemOf(obj))}</b><br>
    件 <b>${vv.n_parts ?? '—'}</b> · 可疑 <b id="vSumSus" class="sum-link" style="color:${sus ? '#ff8c42' : '#7bd88f'}">${sus}</b><br>
    焊后块 ${vv.raw_components ?? '—'} · 顶点 ${(vv.verts ?? 0).toLocaleString()}<br>
    ${(() => { const f = D.facing || {};
      return f.error
        ? `<span style="color:#e0a030">朝向判不出（${esc(f.error)}）</span><br>`
        : `面朝 <b>${esc(f.front || '?')}</b>（轴 ${esc(f.axis_confidence || '?')}·符号 ${esc(f.sign_confidence || '?')}）<br>`; })()}
    <span style="color:var(--dim)">读数：obj_three（纯 Python）</span>
    ${vv.src_sha ? `<br><span style="color:var(--dim)">源件 sha <code title="测过的字节才算：与 s3gate 过闸/归档件比对">${esc(vv.src_sha)}</code></span>` : ''}`;
  $('vSumSus').onclick = () => setVariantTab('parts');   // 可疑数直达逐件表（162）
  setStageLayers('variant');   // S1：铺白模图层（vMode 单独管着色）
  setVariantView('front');     // 载入即按朝向判据摆正面相机（D.facing 随 obj_three 读数来；Tripo 实测面朝 ±X，不摆=默认 +Z 斜着看）
  _vPicked = null;             // 换版后旧选中件失效
  renderVariantGuide();        // 指导栏按当前模式重算
  syncUrl({ tab: 'variant' }); // URL 的 off 快照跟着新勾选走（深链可复现）
  requestAnimationFrame(resize);
}
function setVariantTab(tab) {
  if (!V_TAB_BY_KEY[tab]) tab = 'overview';
  if ($(V_TAB_BY_KEY[tab].id)?.disabled) tab = 'overview';   // 门控态不接受禁用 tab（深链已退回，这里是点击兜底）
  vTab = tab;
  const stage = V_TAB_BY_KEY[tab].stage;   // 3D / 4模同框占用借来的 #viewport
  for (const s of V_TAB_SPECS) {
    const panel = $(s.panel); if (panel) panel.hidden = s.key !== tab;
    const el = $(s.id); if (!el) continue;
    el.classList.toggle('on', s.key === tab);
    el.setAttribute('aria-selected', s.key === tab ? 'true' : 'false');
    el.tabIndex = s.key === tab ? 0 : -1;   // 154 §六：roving tabindex 随切换同步
  }
  $('v3dPick').hidden = tab !== '3d';   // 4模同框四版同看，顶部单版切换器隐藏
  syncUrl({ tab: 'variant' });   // 164：切 tab 写回 URL（此前只在 openVariant3D 里写，概览/parts 切换会漂在旧 vtab）
  if (!stage) {
    if (quadOn) exitQuad();          // 离开舞台：先释放四份场景
    return3DToDefect();              // 把 #viewport 还回形变页，避免隐藏 tab 里挂活渲染器
    $('pane-variant').style.display = 'block';   // showPane 内联 display 优先，还原块布局
    if (tab === 'parts') renderPart();          // 分件预期：逐件读数在切 tab 时才拉（同其余 tab 的懒加载口径）
    return;
  }
  // 进舞台：概览/数据表时视口已归还，这里按需借回并铺场景
  if (tab === '3d') {
    renderVariantGrid();   // 选版对照总拼图：.work 下 view_compare grid 枚举（缺图时收起块），同 renderPart 懒加载口径
    if (quadOn) exitQuad();
    renderV3dPick().then(() => {   // 舞台顶部模型 chip：独立于概览卡，同源 partmap + curGen
      // chip 渲染完再铺场景：openVariant3D 会 syncVariantFocus 兜底高亮，避免首屏 chip 无选中
      if (_vActiveObj && curAsset?.dir) openVariant3D(_vActiveObj, curAsset.dir);
      else ensureVariant3D();      // 没进过单版：取第一版铺上，别留空舞台
    });
  } else if (tab === 'quad' && !quadOn) {
    toggleQuad();   // 4模同框：async 取 4 份读数后借视口铺 2×2
  }
}
async function ensureVariant3D() {
  const dir = curAsset?.dir;
  if (!dir || vTab !== '3d' || quadOn || !$('v3dHost').hidden) return;
  const pm = await partmap(dir);
  // 生成源过滤（R27）：此前取全资产第一版，纯 GLB 源会显示另一生成源（混元）的模型冒充。
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  const pool = (pm?.variants || []).filter(v => v.registered && !v.broken);
  const vs = gen ? pool.filter(v => v.dir === gen.dir) : pool;
  const first = vs[0];
  if (first && vTab === '3d' && !quadOn) { syncVariantFocus(first.name); openVariant3D(first.name, dir); }
}
/* 164：一份配置生成按钮 + 接线。再点「4模同框」= 退出对比回 3D，保留原交互口径。 */
(function buildVariantTabs() {
  const host = $('vTabs'); if (!host) return;
  host.querySelectorAll('button.vt').forEach(b => b.remove());  // 幂等：热替换/重跑不重复生成
  host.insertAdjacentHTML('afterbegin', V_TAB_SPECS.map(s =>
    `<button id="${s.id}" data-testid="${s.testid}" class="vt" role="tab"
       aria-selected="${s.key === vTab ? 'true' : 'false'}" aria-controls="${s.panel}"
       tabindex="${s.key === vTab ? 0 : -1}">${esc(s.label)}</button>`).join(''));
  for (const s of V_TAB_SPECS) {
    $(s.id).onclick = () => setVariantTab(s.key === 'quad' && vTab === 'quad' ? '3d' : s.key);
  }
})();

const STAGE_LAYERS = {
  variant: { tMesh: 1 },   // 744：着色随 162/744 改单选（vMode/dmode），预设不再置 tComp/tSus 复选框
  defect:  { tMesh: 1, tDef: 1, tSeam: 1 },             // S2–S3：形变超线 + 接缝（166：并集不当默认，见 selectPose）
};
function setStageLayers(stage) {
  const on = STAGE_LAYERS[stage];
  if (!on) return;
  for (const id of TOGGLE_IDS) { const el = $(id); if (el) el.checked = !!on[id]; }
  if (stage === 'variant') for (const [v, t] of Object.entries(VMIRROR))
    if ($(v) && $(t)) $(v).checked = !!on[t];
  applyToggles();
}
/* 白模显示开关 → t*（单一源）；着色模式不在这里，走下面的 vMode 单选 */
for (const [v, t] of Object.entries(VMIRROR)) {
  const el = $(v); if (!el) continue;
  el.addEventListener('change', e => {
    $(t).checked = e.target.checked;
    applyToggles();
    if (t === 'tWire' && wire) wire.visible = e.target.checked;
  });
}

/* ---------- 162：白模诊断模式（单选）+ 动态图例 / 指导栏 ----------
   顶部摘要 = 这是什么版本（身份，静态）；颜色图例 = 当前颜色什么意思（随模式变）；
   指导栏 = 看到这个该怎么办（随模式 + 选中件变）。三者职责分开，不再把数字塞进图例。 */
const V_MODES = ['clay', 'comp', 'sus', 'flags', 'band', 'uvdensity'];
let vMode = 'sus';                       // 默认可疑件总览，与旧默认观感一致
let _vPicked = null;                     // 当前点选的件下标（射线拾取）
const V_MODE_LABEL = { clay: '素模', comp: '连通块', sus: '可疑件', flags: '判据分色', band: '高度带', uvdensity: 'UV 密度' };
// 判据类别色/名与「主类别 → 处置」映射的唯一声明在 js/configs.js（FLAG_SPEC，镜像 rigcheck_util）：
// 这里不再本地再算一遍——两处各算就是 2026-12-01 那次「3D 分色蓝、表格写补面」分叉 15.2% 的来源。
const flagCode = flagCodeOf;                 // 别名只为少改调用点；语义看 configs.js FLAG_SPEC 注释
// 「可疑件」总览（sus 模式）的单一色：图例与顶点色同源，别再一处写 #ff8c42、一处写 FLAG_COLOR[3]。
const SUS_COLOR = '#ff8c42';
// 排序分 = 处置权重 × 件规模（只用于显示排序，不算质量分）。避免 40 顶点小饰件的“碎”压过 1 万顶点主体的“非流形”。
// 权重不再本地手抄：configs.js 从 FLAG_SPEC.rank 派生（docs/211），新增判据类别时自动跟进。
const partPriority = p => partActionWeight(partActionOf(p)) * Math.max(1, p?.verts || 1);
const BAND_COLOR = ['#5DCAA5', '#85B7EB', '#BA7517', '#D85A30', '#7F77DD'];
// 167-2：跨关节长壳预警——用 part_peek 现成的 bbox y 范围数覆盖了几档身高带。
// BAND_EDGES 已与 part_peek.band_label 同源于 rigcheck_util（经 configs.js import，docs/211）；
// 开壳件天然带边界边，所以只作提示不作判据。
function bandSpan(p) {
  const b = p?.bbox;
  if (!Array.isArray(b) || b.length < 6) return 0;
  // part_peek 的 bbox 布局是 [xmin,xmax,ymin,ymax,zmin,zmax]（按 y_band 与中点反查校准过）
  const lo = Math.max(0, Math.min(1, b[2])), hi = Math.max(0, Math.min(1, b[3]));
  let n = 0;
  for (let i = 0; i < 5; i++) if (hi > BAND_EDGES[i] && lo < BAND_EDGES[i + 1]) n++;
  return n;
}
// 边界边色阶：展示映射，不是判据（119 §四「开壳件天然带边界边」）
const bndTone = p => {
  const r = p.verts ? (p.boundary_edges || 0) / p.verts : 0;
  return r >= .05 ? '#ff8b6b' : r >= .02 ? '#e8c668' : '#7bd88f';
};

function setVMode(mode, quiet = false) {
  if (!V_MODES.includes(mode)) return;
  vMode = mode;
  _vPicked = null;
  document.querySelectorAll('#vModes .vmode').forEach(b => {
    const on = b.dataset.mode === mode;
    b.classList.toggle('on', on);
    b.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
  // P0：UV 就地 3D 的两个模式按钮与变体页 vModes 同步高亮（同一 vMode，不能两处状态分叉）
  $('uv3dClay')?.classList.toggle('on', mode === 'clay');
  $('uv3dDensity')?.classList.toggle('on', mode === 'uvdensity');
  applySurface();
  renderVariantGuide();
  if (!quiet) syncUrl();
}
document.querySelectorAll('#vModes .vmode').forEach(b => b.onclick = () => setVMode(b.dataset.mode));

/* ---------- 744：形变页表面着色单选（dmode） ----------
   旧 tHeat/tComp/tSus 三个复选框争同一个顶点色槽，靠 applySurface 的 sus>comp>heat 静默
   优先级——两个亮着只有一个生效 = 162 判过的骗人态。改单选组（?dmode= 承载，与变体页
   vmode 同范式）：clay 素模 / heat 顶点热力 / comp 连通块 / sus 可疑件。
   comp/sus 在本读数无数据（compAttr/susAttr 为 null）时自动回落 heat——选了没反应仍是
   骗人，回落+图例注明比灰牌更省一层交互（灰牌留给「页根本不可用」的情形）。
   D_MODES → js/util.js（与 TOGGLE_IDS 同址，纯数据无状态）。 */
let dmode = 'clay';   // 744：默认素模，与旧三复选框全不勾（applySurface 走 matClay 灰）观感一致
const D_MODE_LABEL = { clay: '素模', heat: '顶点热力', comp: '连通块', sus: '可疑件' };
function setDMode(mode, quiet = false) {
  if (!D_MODES.includes(mode)) return;
  dmode = mode;
  // 745：radio 控件视觉隐藏、外观交给 label（.on=选中、.off=本读数无该数据不可选）；
  // 原生语义保留（checked/键盘/读屏照旧），这里只同步 label 类
  document.querySelectorAll('input[name="dmode"]').forEach(r => {
    const on = r.value === mode;
    r.checked = on;
    const lb = r.closest('label');
    if (lb) lb.classList.toggle('on', on);
  });
  // P2：动作页就地 3D 的两个按钮与形变页 dmode 同一状态，别两处显示不一致。
  $('anim3dHeat')?.classList.toggle('on', mode === 'heat');
  $('anim3dClay')?.classList.toggle('on', mode === 'clay');
  applySurface();
  renderDefLegend();
  if (!quiet) syncUrl();
}
// 当前生效的着色：选了 comp/sus 但本读数没该数据时回落 heat（不静默，图例会注明为什么）
function effDMode() {
  if (dmode === 'comp' && !compAttr) return 'heat';
  if (dmode === 'sus' && !susAttr) return 'heat';
  return dmode;
}
// 745：radio 视觉隐藏、外观在 label 上——灰态单源：disabled 与 label.off 同步
// （radio disabled 本身仍在 DOM，键盘/读屏能感知不可用，.off 只是把它画灰）
function dmodeOff(value, off) {
  const r = document.querySelector(`input[name="dmode"][value="${value}"]`);
  if (r) { r.disabled = off; r.closest('label')?.classList.toggle('off', off); }
}
// 744：形变页图例改动态（按「当前着色 + 当前激活叠层」重画，旧静态 #legend 图文无关）——
// 着色行随 effDMode（回落态会注「已回落」）、热力标尺 #bar 仅 heat 显、叠层行随各 checkbox。
// 调用点：setDMode / applyToggles（换数据·切 stage 全量重铺）/ tDef·tSeam·tPosed 的 onchange
// （tXray 是材质透明度修饰，不进图例行）。
function renderDefLegend() {
  const el = $('defLegend'); if (!el) return;
  const bar = $('bar');
  const sw = (c, t) => `<span class="swatch" style="background:${c}"></span>${t}`;
  const eff = effDMode();
  if (bar) bar.style.display = (eff === 'heat') ? '' : 'none';
  let html;
  if (eff === 'clay') html = '素模（灰）：看整体轮廓与形变叠加，不做顶点着色。';
  else if (eff === 'heat')
    html = `顶点热力：边长增量 ` + [1, 2, 4, 8].map((m, i) => `<span style="color:${SEV_HEX[i]}">${m}×gate</span>`).join(' ─ ') + '<br>';
  else if (eff === 'comp') html = `连通块：每块一色（焊 0.1mm，≠UV 岛）<br>`;
  else html = `${sw(FLAG_COLOR[0], '未标记')} ${sw(SUS_COLOR, '可疑件')}<br>判据来自 part_peek，本页只画不改。<br>`;
  if (eff !== dmode)
    html += `<span style="color:#ffb347">⚠ 选了 ${D_MODE_LABEL[dmode]} 但本读数无该逐顶点数据，已回落热力</span><br>`;
  // 叠层（加法叠加，各自跟 checkbox，与着色互不影响）
  const over = [];
  if ($('tDef').checked) over.push(`<span style="color:${SEV_HEX[3]}">━</span> 形变超线（按热力分档）`);
  if ($('tSeam').checked) over.push(`<span style="color:#ff5d5d">━</span> 同壳接缝（实线）　<span style="color:#ffa63f">•</span> 跨件接缝（点）`);
  if ($('tPosed').checked) over.push(`<span style="color:#7ec8e3">━</span> 变形形态（当前姿态）`);
  if (over.length) html += '<b>叠加层：</b>' + over.join('　');
  el.innerHTML = html;
}

/* 白模正/侧/背视：按 obj_facing 判出的正面轴把相机摆到对应方位（判不出退默认 +Z 同侧） */
function setVariantView(which) {
  if (!geo || !center) return;
  const V = { '+X': [1, 0, 0], '-X': [-1, 0, 0], '+Y': [0, 1, 0], '-Y': [0, -1, 0], '+Z': [0, 0, 1], '-Z': [0, 0, -1] };
  const fv = (D.facing && D.facing.front && V[D.facing.front]) || [0, 0, 1];
  const F = new THREE.Vector3(fv[0], fv[1], fv[2]).normalize();
  const UP = new THREE.Vector3(0, 1, 0);
  let dir;
  if (which === 'front') dir = F.clone();
  else if (which === 'back') dir = F.clone().negate();
  else { dir = new THREE.Vector3().crossVectors(UP, F); if (dir.lengthSq() < 1e-6) dir.set(1, 0, 0); dir.normalize(); }
  camera.position.copy(center).add(dir.multiplyScalar(Math.max(radius, 1e-3) * 2.6));
  camera.up.copy(UP);
  controls.target.copy(center);
  controls.update();
}
document.querySelectorAll('#vViews .vview').forEach(b => b.onclick = () => setVariantView(b.dataset.view));

/* 对照闸（2026-12-02 茉子私服背板误判后补）：白模三视角渲染与参考图 views 并排。
   S3 目检的 GUI 落地——「该不该连」的答案只在参考图里，拓扑读数只说明连了。 */
const _vCompare = { obj: null, cache: new Map() };   // 键 = dir|obj|outfit，值 = {pngs, views}
async function openCompareShots() {
  if (!_vActiveObj || !curAsset) { toast('先在 3D 直显一版白模再对照'); return; }
  const dir = curAsset.dir, obj = _vActiveObj, outfit = curOutfit || '';
  // 键必须带 outfit（R38-F31）：后端按 outfit 选参考图 views（<资产>/<服装>/参考图/views/，
  // view_serve 的 outfit → 首段 → 根 三档回退）。键里只有 dir|obj 时，先看「和服」再切「校服」
  // 会直接命中旧缓存、连请求都不发，页面显示上一套衣服的参考图，白模却是当前这版——
  // 而对照闸的全部价值就在「这张立绘和这个白模」是不是同一套。
  const key = dir + '|' + obj + '|' + outfit;
  $('vCompareBtn').disabled = true;
  const cacheable = d => d && (d.pngs || []).length && (d.views || []).length;
  try {
    let d = _vCompare.cache.get(key);
    if (d && !cacheable(d)) { _vCompare.cache.delete(key); d = null; }  // 旧坏缓存（views 空）不许复用
    if (!d) {
      const r = await fetch('/api/compare-shots', { method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dir, obj, outfit }) });
      d = await r.json();
      if (!r.ok || d.error) { toast('对照视图失败：' + (d.error || r.status)); vlog('compare-shots', false, d.error || r.status); return; }
      if (cacheable(d)) _vCompare.cache.set(key, d);   // 同一 obj+outfit 渲一次复用；空 views 不缓存（后端修好后重按能拿到新数据）
      vlog('compare-shots', true, `${(d.pngs || []).length} 视角`);
    }
    const viewByRole = {};
    (d.views || []).forEach(v => { viewByRole[v.role] = v.url; });
    const row = (label, refUrl, shotUrl) => `
      <div>
        <div style="font-size:11px;color:var(--dim);margin-bottom:3px">${esc(label)}　<small>左=参考图 · 右=白模渲染</small></div>
        <div style="display:flex;gap:6px;align-items:stretch">
          <img src="${refUrl}" loading="lazy" style="width:50%;min-width:0;object-fit:contain;background:#111;border-radius:6px"
               onerror="this.style.outline='1px solid #a33'">
          <img src="${shotUrl}" loading="lazy" style="width:50%;min-width:0;object-fit:contain;background:#111;border-radius:6px"
               onerror="this.style.outline='1px solid #a33'">
        </div>
      </div>`;
    const pairs = [
      ['正面 front', viewByRole.front, d.pngs.find(u => u.includes('_c_front'))],
      ['背面 back（面桥高危区）', viewByRole.back, d.pngs.find(u => u.includes('_c_back'))],
      ['侧面 side', viewByRole.left || viewByRole.right, d.pngs.find(u => u.includes('_c_left'))],
    ].filter(x => x[1] && x[2]);
    if (!pairs.length) { toast('立绘 views 缺 front/back/left，配齐参考图再对照'); return; }
    $('vCompareBody').innerHTML = pairs.map(p => row(p[0], p[1], p[2])).join('')
      + '<div style="font-size:11px;color:#e0a030;margin-top:4px">判读：任何「立绘镂空/分层、渲染实心/粘连」= 生成端面桥嫌疑，先跑壳判读再选版。</div>';
    $('vCompareBox').hidden = false;
    $('vCompareBtn').textContent = '🖼 收起对照';
  } catch (e) {
    toast('对照视图异常：' + String(e).slice(0, 60));
    vlog('compare-shots', false, String(e));
  } finally { $('vCompareBtn').disabled = false; }
}
$('vCompareBtn').onclick = () => {
  if ($('vCompareBox').hidden) openCompareShots();
  else { $('vCompareBox').hidden = true; $('vCompareBtn').textContent = '🖼 单版实渲对照'; }
};

/* 选版对照总拼图（2026-12-03）：view_compare.py 落盘的多版+参考图并排 grid，递归枚举 <资产>/.work/ 下。
   与 compare-shots 不同源：那是端点现跑 mesh_render 单版三视角；这里是既有多版总拼图（账外 .work 目录）。
   缺图不判死——grid 是「选版看这张」的辅助尺子，缺了给可复制出图命令（同 uv.js 面积预算块口径）。 */
let _vGridSeq = 0;   // 防竞态：只让最后一次调用落 DOM
async function renderVariantGrid() {
  const seq = ++_vGridSeq;
  // 按钮写归属+短路径，不写「版本 1/2/3」——序号在不同服装下会指向不同件，这正是挂错图的来源。
  const outfitTagGrid = g => {
    const tag = g?.outfit ? `${g.outfit}${g.outfit_inferred ? '·推定' : ''}` : '未归属';
    const rel = String(g?.rel || '').replace(/\\/g, '/').split('/').filter(Boolean).slice(-2).join('/');
    return `${tag} · ${rel || '总拼图'}`;
  };
  const wrap = $('vGridSection'), meta = $('vGridMeta'), body = $('vGridBody');
  if (!wrap || !curAsset) { if (wrap) wrap.hidden = true; return; }
  meta.textContent = '…';
  let d;
  try {
    const r = await fetch('/api/compare-grid', { method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dir: curAsset.dir, outfit: curOutfit || '' }) });
    d = await r.json();
  } catch (e) { if (seq === _vGridSeq) { meta.textContent = '取数失败'; } return; }
  if (seq !== _vGridSeq) return;
  const grids = (d.grids || []).slice(0, 3);   // 最新 3 份横评；更多去 .work/ 翻
  if (!grids.length) {
    // 空：整块收起（不留空壳），但 summary 提示一句缺图出口
    wrap.hidden = true;
    meta.textContent = `（当前服装「${curOutfit || '未选'}」无 .work 总拼图）`;
    return;
  }
  wrap.hidden = false;
  wrap.open = true;
  const fmtT = ts => new Date(ts * 1000).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
  const item = (g, i) => `
    <div data-testid="vw-variant-grid-item" data-i="${i}" ${i ? 'hidden' : ''}>
      <img src="${esc(g.url)}" width="560" style="max-width:100%;border-radius:6px;background:#111"
           alt="选版对照总拼图：参考图顶行 + 各版三视角行内并排（${esc(g.rel)}）" loading="lazy"
           onerror="this.style.outline='1px solid #a33'">
      <div style="font-size:11px;color:var(--dim)">${esc(g.rel)} · ${g.kb}KB · ${fmtT(g.mtime)}（.work 未入账，只作选版横评不作交付判据）</div>
    </div>`;
  const pick = grids.length > 1
    ? `<div class="uv-area-pick" role="group" aria-label="总拼图版本切换" data-testid="vw-variant-grid-pick" style="margin:4px 0">
         ${grids.map((g, k) => `<button type="button" class="uv-area-goto${k ? '' : ' on'}" data-i="${k}" data-testid="vw-variant-grid-btn"
           title="${esc(g.rel)}">${esc(outfitTagGrid(g))}</button>`).join('')}
         <span class="dim" style="font-size:11px;margin-left:6px">当前服装 · 最新在前，点行切</span></div>` : '';
  body.innerHTML = pick + grids.map(item).join('')
    + `<div style="font-size:11px;color:var(--dim)">缺某版时本地出图：<code>blender -b --factory-startup -P _rigcheck\\view_compare.py -- --models v1.obj v2.obj … --outdir &lt;资产&gt;\\.work\\viewcompare</code>（多版并排+参考图顶行，只渲不判）</div>`;
  meta.textContent = `当前服装「${curOutfit || '未选'}」· ${grids.length} 份`;
  body.querySelectorAll('.uv-area-goto').forEach(b => b.onclick = () => {
    body.querySelectorAll('[data-testid="vw-variant-grid-item"]').forEach(it => it.hidden = (+it.dataset.i !== +b.dataset.i));
    body.querySelectorAll('.uv-area-goto').forEach(x => x.classList.toggle('on', x === b));
  });
}

function renderVariantLegend() {
  const el = $('vlegend'); if (!el) return;
  const sw = (c, t) => `<span class="swatch" style="background:${c}"></span>${t}`;
  let html = '';
  if (vMode === 'clay') html = '无着色：看整体轮廓与拆件外形。判读请切到下面的诊断模式。';
  else if (vMode === 'comp') html = `每块一色（焊 0.1mm 连通块，≠UV 岛）。<br>${sw('#1D9E75', '一块一色')} 每色 = 一个独立件`;
  else if (vMode === 'sus') html = `${sw(FLAG_COLOR[0], '深绿')} 未标记　${sw(SUS_COLOR, '橙红')} 命中判据<br>判据来自 part_peek，本页只画不改；点橙红看是哪类问题。`;
  else if (vMode === 'flags') html = [0, ...FLAG_SPEC.map(s => s.code), VOL_NA.code, 6].map(k =>
    sw(FLAG_COLOR[k], FLAG_NAME[k])).join('　') +
    '<br>每件只取一个主色 = 最需处置项（同件多判据时按处置优先级取最高）；洋红 = 未识别，先看同件「标记」列；灰 = 体积判据不适用（开壳件，体积符号无定义）。';
  else if (vMode === 'band') html = BAND5.map((n, i) => sw(BAND_COLOR[i], n)).join('　') +
    '<br>高度带按件重心归一化；跨关节长壳不能整件绑死。';
  else if (vMode === 'uvdensity') html = sw('#2f6fd0', '低密度（挤）') + sw('#3fae8f', '中位') +
    sw('#e0a44a', '高密度（松）') + '<br>逐三角形 UV面积/3D面积 按顶点聚合，log 归一；蓝=像素被摊薄会糊，橙=像素富余。仅 OBJ 带 vt 的件有此色。';
  el.innerHTML = html;
}

/* R28-F9：three.json 只是 part_peek 的显示派生快照（缓存可能落后判据）。
   概览/指导栏的宏观计数必须读判据真源 *_parts.json；3D 分色/点选仍走 D.parts（几何同源）。 */
async function freshVariantParts() {
  const dir = curAsset?.dir;
  if (!dir || !_vFocus) return null;
  const pm = await partmap(dir);
  const v = (pm?.variants || []).find(x => x.name === _vFocus);
  if (!v?.json) return null;
  try { return await cachedJson('partjson', v.json, v.json); } catch { return null; }
}
let _vGuideSeq = 0;   // 异步取数防竞态：只让最后一次调用落 DOM

async function renderVariantGuide(idx = _vPicked) {
  const seq = ++_vGuideSeq;
  const el = $('vGuide'); if (!el) return;
  const parts = D?.parts || [];
  if (!parts.length) { el.innerHTML = '逐件读数加载中…'; return; }
  const pick = (idx != null && idx >= 0 && idx < parts.length) ? parts[idx] : null;
  if (pick) {
    const s = pick.suspect || (pick.vol_na ? '无（体积判据不适用：开壳件体积符号无定义）' : '未命中判据');
    const act = `<span class="guide-act" id="vGoPartsPart">去「分件预期」看这件 →</span>`;
    const sp = bandSpan(pick);
    el.innerHTML = `<span class="part-hit">件#${idx}</span> · ${pick.verts.toLocaleString()}v @${bandLabel(pick.y_band)}<br>
      标记：${esc(s)}<br><span style="color:${bndTone(pick)}">边界 ${pick.boundary_edges}</span> · 非流形 ${pick.nonmanifold_edges} · 绕向 ${pick.flip_edges}
      ${sp >= 3 ? `<br><span style="color:#ffb347">⚠ 跨 ${sp} 身高带（长壳）→ 不能整件绑死，heat + 吸附</span>` : ''}<br>${act}`;
    el.querySelector('#vGoPartsPart').onclick = () => gotoPartExpected(idx);
    return;
  }
  // 无选中件：宏观数字取判据真源 parts.json（R28-F9），不是可能过期的 three.json 快照。
  const fp = await freshVariantParts();
  if (seq !== _vGuideSeq) return;
  const cp = Array.isArray(fp?.parts) && fp.parts.length ? fp.parts : parts;
  const srcNote = fp?.parts?.length ? '' : '<span style="color:var(--dim)">（parts.json 未取到，暂用 three.json 快照）</span>';
  const sus = cp.filter(p => p.suspect).length;
  const kinds = {};
  for (const p of cp) {
    const c = flagCode(p.suspect);
    if (c) kinds[FLAG_NAME[c]] = (kinds[FLAG_NAME[c]] || 0) + 1;
  }
  const kindText = Object.entries(kinds).map(([k, n]) => `${k} ${n}`).join(' · ') || '无';
  // R28-F3：与同页「下一步建议」区同口径——只数 suspect 件，不再按 a.rank<=3 过滤。
  // 旧版把「未识别」(rank 8) 静默漏掉；开壳无 suspect 的正常薄壳本来就不该算可疑。
  const acts = {};
  for (const p of cp) {
    if (!p.suspect) continue;
    const a = partActionOf(p);
    acts[a.label] = (acts[a.label] || 0) + 1;
  }
  const actText = PART_ACTION_LABELS
    .filter(k => acts[k]).map(k => `${k} ${acts[k]}`).join(' · ') || '无';
  const longBand = cp.filter(p => bandSpan(p) >= 3).length;   // 167-2：按 bbox 跨度，不再用重心 y_band 冒充跨度
  const GUIDE = {
    clay: '先看整体轮廓；发现局部异常后切「判据分色」定位。',
    comp: `焊后 ${D.raw_components ?? '—'} 块 / 登记 ${parts.length} 件。块数远大于件数 = 有碎片。`,
    sus: `本版 <span class="part-hit">${sus} 件</span>可疑件（${kindText}）。按处置候选：${actText}（回生成端=先目检是否真缺件）；点橙红区域看具体是哪一件。${srcNote}`,
    flags: `判据分布：${kindText}。碎/开壳 → 先目检是否缺件，确认缺件才回生成端；负体积 → 翻法线；非流形 → 修边。`,
    band: `跨 ≥3 身高带的长壳 ${longBand} 件需 heat + 吸附，不能整件权重 1.0（119 §四）。`,
  };
  el.innerHTML = GUIDE[vMode] || '';
}

function gotoPartExpected(idx) {
  setVariantTab('parts');
  setTimeout(() => {
    const row = document.querySelector(`#partBody table.pt tbody tr[data-part="${idx}"]`);
    if (!row) return;
    document.querySelectorAll('#partBody table.pt tbody tr').forEach(r => r.style.background = '');
    row.style.background = '#17313b';
    row.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }, 400);
}
function renderPageHeader() {
  const meta = PAGE_META[curTab] || PAGE_META.overview;
  // eyebrow 已全局隐藏（155/746），pageAction 已删：左栏=阶段轴，顶栏=资产库/刷新，台账页左侧直达。
  // DOM/testid 保留供契约闸校验，不再写文案也不绑 onclick。
  $('pageTitle').textContent = meta[1];
  $('pageDesc').textContent = meta[2];
  pageTabs.render();
  renderDimPicker();
}

/* 12-04：标题栏页内 tab 宿主（实现见 js/page_tabs.js）。素材页生成式按钮；
   变体/形变的 #vTabs/#dTabs 整块挂进宿主，3D 视口借还与门控状态机仍在 app.js 原处。 */
const pageTabs = createPageTabHost({
  getPage: () => curTab,
  syncUrl,
  onEnterNew: () => {
    // 进「新建资产」tab 即展开表单（tab 名已是动作，不该再点第二次按钮）；
    // 从概览页跳来时额外把焦点交给首个字段。
    const nf = $('newForm');
    if (nf && nf.style.display !== 'block') nf.style.display = 'block';
    if (window.__pendingNewForm) {
      delete window.__pendingNewForm;
      $('newName')?.focus();
    }
  },
  onChange: (page, key) => {
    // P0/P1：宿主属于哪个 tab 就只在那个 tab 留视口；切走必归还，别在隐藏面板里挂活上下文。
    const UV3D_TAB = { uv3dHost: 'read', uvArea3dHost: 'area' };
    if (page === 'uv' && _vpBorrower === 'uv' && UV3D_TAB[_vpHostId] !== key) {
      releaseViewport();
      requestAnimationFrame(resize);
    }
  },
});
const setPageTab = key => pageTabs.set(key);
// 次级维度选择器（159）：从 status 派生的 outfits[]/generations[] 填选项；单项自动隐藏。
// 切换只改归属上下文并刷新当前页，不动主档 dir、不动读数/探针。
// docs/713 B 方案：生成源可带 outfit 归属（服装层内的源）。可见源 = 顶层通用源
// （outfit 空）+ 当前服装专属源。存量资产所有源 outfit 空 → 全部可见，行为不变。
function visibleGens() {
  return visibleGensFor(curAsset, curOutfit);
}
// 12-04：抽成纯函数供 setAsset 初始化挑服装用（当时 curOutfit 还没赋值，不能走 visibleGens）。
function visibleGensFor(asset, outfit) {
  return (asset?.generations || []).filter(g => !g.outfit || g.outfit === outfit);
}
function renderDimPicker() {
  const ow = $('dimOutfitWrap'), gw = $('dimGenWrap'), os = $('outfitSel'), gs = $('genSel');
  if (!ow || !gw || !os || !gs) return;
  const a = curAsset || {};
  const outfits = a.outfits || [], vg = visibleGens();
  // 198：服装/生成源已在顶栏同一行。服装常驻显示（哪怕单套），解决"看半天不知道在看哪套"；
  // 单套时 disabled 但仍显示名字。生成源多套才出现（docs/159）。
  ow.hidden = !outfits.length;
  if (outfits.length) {
    os.disabled = outfits.length < 2;
    os.title = outfits.length < 2 ? '当前资产只有这一套服装' : '切换服装：UV/贴图/形变/选版总拼图都收敛到这一套';
    // 单一事实源可见性：悬停就知道当前服装是 asset.json 声明的，还是路径推导的。
    const src = (outfits.find(o => o.name === curOutfit) || {}).source || '';
    ow.title = src === 'asset.json' ? '✓ 服装归属来自 asset.json（单一事实源）'
      : src.startsWith('derived') ? '⚠ 服装归属由路径/注册表推导，asset.json 未声明' : '';
  } else {
    ow.title = '';
  }
  const fill = (sel, items, cur) => {
    sel.innerHTML = items.map(it => `<option value="${esc(it.name)}"${it.name === cur ? ' selected' : ''}>${esc(it.name)}</option>`).join('');
  };
  fill(os, outfits, curOutfit);
  gw.hidden = vg.length < 2;
  fill(gs, vg, curGen);
}
// 服装切换：顶栏徽标与标题行下拉共用一条路径，状态永不打架。
function setOutfit(name) {
    // 12-04：单例视口里若还开着上一套的 UV/面积/动作 3D，先归还再重渲染——
    // 留着就是「顶栏写和服、画面还是校服 mesh」，与挂错图同级。
    const hadBorrow = !!_vpBorrower;
    if (hadBorrow) releaseViewport();
    curOutfit = name;
    // docs/713：切服装后若当前生成源是别的服装专属，回退到该服装可见的第一个源，
    // 否则变体页 find(g => g.name === curGen) 落空 → 显示成"无生成源"（误判）。
    // 12-04：该服装**无可见源**时（如 asset.json 死值「常服」），旧逻辑留着别服装的 curGen
    // → 顶栏写常服、卡片却是和服；现在清空，让 renderVariant 出「无可见生成源」提示。
    const vg = visibleGens();
    if (!vg.length) {
      curGen = null;
      _vActiveObj = null;
      _vPicked = null;
    } else if (!vg.some(g => g.name === curGen)) {
      curGen = vg[0].name;
      _vActiveObj = null;
      _vPicked = null;   // 同换源路径：服装切换改了 parts 清单，旧拾取下标失效
    }
    renderDimPicker();
    renderHome(); renderRefImg();
    // defect 页不在 TABFN（它有自己的 dTab 子页），换服装必须单独重绘归属警告条——
    // 否则顶栏已切到校服、红条还写着「这份属于校服，当前看私服」。
    if (curTab === 'defect') setDefectTab(dTab); else TABFN[curTab]?.();
    syncUrl();
    emitStateHook();   // 服装是快照里的归属维度（208）；切完不刷，脚本读到的还是上一套
    toast('服装切到 ' + name + '（UV/贴图/形变/选版按本套收敛' + (hadBorrow ? '；3D 预览已收起' : '') + '）');
}
function bindDimPicker() {
  // 198：顶栏只有一处服装选择器（outfitSel），不再绑已移除的 topOutfitSel
  $('outfitSel')?.addEventListener('change', e => setOutfit(e.target.value));
  $('genSel')?.addEventListener('change', e => {
    curGen = e.target.value;
    // 切源必须清 3D 直显缓存：_vActiveObj 不清，再进 3D tab 会拿旧源 obj 名 + 新源 dir 重开（串数据，R28 实测）。
    _vActiveObj = null;
    _vPicked = null;   // 同源族：换生成源换了 parts 清单，旧拾取下标同样失效
    // 4模同框场景不随 renderVariant 重画：旧源四份 scene 会留在视口里冒充新源（R27 实测）。
    // 先释放旧场景，等新源读数/门控刷完再按新源重建；不足 2 版时 toggleQuad 自己 toast 并退出。
    const wasQuad = quadOn;
    const was3d = curTab === 'variant' && vTab === '3d' && !wasQuad;
    if (wasQuad) exitQuad();
    const pr = TABFN[curTab]?.();
    Promise.resolve(pr).then(() => {
      if (wasQuad && vTab === 'quad') toggleQuad();
      // 单版 3D 场景同样不随 renderVariant 重铺 → 主动按新源重建，别把旧源模型留在视口
      else if (was3d && vTab === '3d') ensureVariant3D();
    });
    syncUrl();
    emitStateHook();
    toast('生成源切到 ' + curGen + '（读数与交付件不变）');
  });
}
function toast(text) {
  const el = $('toast');
  el.textContent = text;
  el.classList.add('show');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove('show'), 1600);
}
// RENDER_ROLE / renderOf / imgTag / statusClass / statusLabel → js/util.js（纯函数，拆分第一批）。
// 封面主图 = S1 分色 3D（单一事实源 role=cover）；未渲图退回设计基准立绘 / 三视图启发式。
function assetVisual(a) {
  if (!a) return '';
  const cover = renderOf(a, RENDER_ROLE.cover);
  if (cover) return imgTag(cover, a.dir + ' 3D 分色正面');
  if (a.art) return `<img src="${a.art}" alt="${esc(a.dir)}" onerror="this.style.display='none'">`;
  const tok = (a.asset_id || '').split('_')[0];
  const shot = (stat?.shots_dirs || []).find(s => s.includes(tok) || s.includes((a.dir || '').split('-').pop()));
  return shot ? `<img src="/_rigcheck/reports/${shot}/${shot.replace(/^shots_/, '')}_grid.png" alt="${esc(a.dir)}" onerror="this.style.display='none'">` : '';
}
function ledTab(sec) {
  ledSec = sec;
  document.querySelectorAll('.ltabs button').forEach(b => b.classList.toggle('on', b.dataset.sec === sec));
  document.querySelectorAll('.lsec').forEach(s => s.style.display = (s.id === 'tab-' + sec) ? '' : 'none');
  if (sec === 'crit') critRender();   // 194：锐评台账子页首次进入才取数（cachedJson 去重）
  emitStateHook();   // 208：sec 进 URL 也进快照，切子页要同步
}
// ?sec= 只在**用户点 tab** 时写回：ledTab 也被 showPane 调用，而 showPane 可能在初始化段
// 之前跑（syncUrl 读 vTab/curOutfit 等 let，早调就是 TDZ——docs/152 那一族的坑）。
document.querySelectorAll('.ltabs button').forEach(b => b.onclick = () => { ledTab(b.dataset.sec); syncUrl({}); });

// F8 置灰：STAGE_MIN / STAGE_CMD → js/configs.js（拆分第四批）。
// 743：灰牌改 aria-disabled+class（不再用原生 disabled）——原生 disabled 会把点击整个吞掉，
// 「点了没反应」正是卡点的第一反馈形态；变体页 224 行同款教训（把原因放在看得见的地方）。
// 灰因存 dataset.locktip，点击/回车走 toast 出灰因+解锁命令；方向键漫游不受影响。
const _tip0 = {};   // 原始 tooltip 存一份，解除灰态时还原
function applyGating() {
  const ptr = curAsset ? (curAsset.pointer ?? 0) : null;
  const glb = !!curAsset?.files?.glb?.exists;
  for (const b of document.querySelectorAll('#rail button[data-tab]')) {
    const k = b.dataset.tab;
    if (!(_tip0[k] ??= b.dataset.tip)) continue;
    let why = null;
    if (curAsset && STAGE_MIN[k] != null) {
      if (k === 'defect' && !glb) why = '无指针 GLB（files.glb 不存在）——先绑骨出库：run.py deliver --poses';
      // 195：UV 页改认「有没有读数」，不再只认阶段指针——S4 指针件同样有 UV 读数（莲 103 材质、
      // 芳乃 BLUR_MINOR 都出自 S4 件），旧规则把 8 件有读数的资产锁掉 5 件。
      // uv_reports 缺字段 = status.json 是旧版，此时不锁（页内空态自会给补跑命令，比灰牌有用）。
      else if (k === 'uv' && curAsset.uv_reports === 0)
        why = `本资产 0 份 UV 读数：先跑 ${STAGE_CMD.uv}（或 variant_scan --asset 本件）`;
      // 210：texture 页同 UV 页口径——认「有没有读数」不认阶段指针（贴图读数出自生成源件，指针常停在 S3/S4）。
      // texture_reports 缺字段 = 旧 status.json，不锁（页内空态自给补跑命令）。
      else if (k !== 'uv' && ptr < STAGE_MIN[k]) why = `指针 S${ptr} ＜ S${STAGE_MIN[k]}：本页要 S${STAGE_MIN[k]} 后的读数。解锁：${STAGE_CMD[k] || '先推进阶段指针'}`;
    }
    if (why) {
      b.classList.add('locked');
      b.setAttribute('aria-disabled', 'true');
      b.dataset.locktip = why;
      b.dataset.tip = `⛔ ${k === 'defect' ? '形变' : '此页'}灰：${why}`;
    } else {
      b.classList.remove('locked');
      b.removeAttribute('aria-disabled');
      delete b.dataset.locktip;
      b.dataset.tip = _tip0[k];
    }
  }
}
function renderStepper() {
  const ptr = curAsset?.pointer;
  $('stepper').innerHTML = curAsset
    ? [...Array(7).keys()].map(s =>
        `<i class="${s === ptr ? 'now' : (ptr != null && s < ptr ? 'hit' : '')}">S${s}</i>`).join('')
    : '';
}
// 12-04：贴图材质并入 UV 页折叠区（全库 0 份 texture 读数，空 tab 白占导航位）。
// renderTexturePane 保持独立域、只写 texAsset/texBody（现已移入 UV pane），仍由 AI 契约寻址。
const TABFN = { overview: () => renderHome(), refimg: () => renderRefImg(), variant: () => renderVariant(),
  anim: () => renderAnim(), uv: () => { renderUVPane(); renderTexturePane(); } };
document.querySelectorAll('#rail button[data-tab]').forEach(b => b.onclick = () => {
  const t = b.dataset.tab;
  // 743：灰态点击不再被 disabled 吞掉，改成 toast 出灰因+解锁命令（aria-disabled 门控）
  if (b.dataset.locktip) { toast('⛔ ' + b.dataset.locktip); return; }
  if (t === 'defect') {
    if (!curAsset) {
      // R12-F1：未选资产不落默认 DATA——静默渲染别人的 defect 是最危险的假读数
      showPane(t);
      renderStats();
      return;
    }
    // E5 堵点：点「形变」必须载本资产自己的 defect 数据（认指针 GLB 首段匹配），
    // 否则 3D 残留默认 DATA（治 Q4「形变哪坏了」在页面内答不上）。抽屉点击同款行为。
    setAsset(curAsset.dir, 'defect');
    return;
  }
  showPane(t);
  if (t === 'ledger') ledTab(ledSec);
  TABFN[t]?.();
});
// 142/E4：默认首屏=素材页（治 P1）；?tab= 深链恢复阶段轴位置（切页不丢状态）
{
  const _t0 = startTabFromUrl();
  // 12-04：?rtab=new 直达素材页「新建资产」；?utab=bridge 直达 UV 页 S3.5 桥接。
  // 旧深链 ?tab=texture 由 startTabFromUrl 暂存 uvTabInit='texture'，也走 utab 通道。
  const _sub = _t0 === 'uv' ? (uvTabInit || new URLSearchParams(location.search).get('utab'))
                            : new URLSearchParams(location.search).get('rtab');
  pageTabs.setActiveFromUrl(_sub);
  showPane(_t0 && PANESET.includes(_t0) ? _t0 : 'overview');
}

/* 参考图页 ROLE_LABEL / REF_ORDER → js/configs.js；前端缓存（R13-F8）→ js/cache.js（拆分第四批）。 */
// 跨块前向声明（R13-F9）：这些原先挂 window 是为了为内联 onclick 服务，
// 而 index.html 早已没有内联 handler——模块内互相引用不需要全局命名空间。
// 实体在 apiOK 块里赋值（没 /api 时保持空函数，调用点不炸）。
let setAsset = () => {}, gotoDefect = () => {}, openRefImg = () => {}, postPath = () => {};
// 拆分第七批（2026-12-03）：贴图 UV 页（renderUVPane）与贴图材质页（renderTexturePane）渲染外提
// js/uv.js / js/texture.js（docs/169 准入线：不读 app 顶层 let）。此处声明、noAsset 后建厂赋值；
// TABFN（:695）经箭头引用，首次调用（apiOK 块/用户交互）时已赋值，不踩 TDZ。
let renderUVPane, renderTexturePane;
let refreshStatHook = null;   // 模块级写操作（立绘晋升）回调 apiOK 块里的重渲染
let renderSourcesHook = () => {};   // 同上：renderSources 定义在 if (apiOK) {} 块里，块作用域，模块级 switchData 够不着
// 状态快照的统一出口（208）：emitState 是模块末尾的 const，setAsset 在初始化段（2668）就会跑，
// 那时候直呼会踩 TDZ。用延迟绑定——先给空实现，emitState 定义完成后挂真身，之后所有状态变更出口
// 都调它，AI 读的 window.__viewerState 就不会停在「换资产/换服装/换页之前」。
// R28-F11：必须是函数声明（提升），不能是 let——showPane 在首屏初始化（约 653）就会调它，
// let 绑定尚未初始化 → ReferenceError 把整个模块打断，页面连 __V 都没有（实测白屏）。
function emitStateHook() {}

/* 时点单一出口（底栏 badge）：可见只留一枚时刻（当前页读数优先，无读数则 status），
   status/viewer 全量进 title 悬浮（R13-F8 过期一眼可见 + R13-F10 服务版本露出）。
   原先散在页头卡片与四页 stamp 的四处渲染收进这里，别再往 .data-stamp 写时点。 */
let _svcMeta = '';
function paintStamp(readAge) {
  const el = $('statGen');
  if (!el) return;
  const statAge = String(stat?.generated || '').slice(5, 19);
  el.textContent = readAge ? `读数 @ ${readAge}` : (statAge ? `status @ ${statAge}` : '');
  el.title = _svcMeta + (readAge ? ` ｜ 读数 @ ${readAge}` : '');
}
async function renderRefImg() {
  const dir = curAsset?.dir || $('gasset').value;
  const hdr = t => $('refimgAsset').textContent = t;
  hdr(!dir || dir.startsWith('—') ? '未选资产（顶栏选一个）' : '参考图读数');
  const grid = $('refimgGrid');
  if (!dir || dir.startsWith('—')) { grid.innerHTML = '<div class="irep">先在顶栏选择资产，或在下方直接新建一件（S0 脚手架）。</div>'; return; }
  const g = await cachedJson('refimgs', dir, '/api/refimgs?dir=' + encodeURIComponent(dir));
  const age = cacheAge('refimgs', dir);
  if (age) paintStamp(age);   // 时点进底栏 badge；页内 stamp 已隐藏（资产名 = 顶栏单一事实源）
  if (!g) { grid.innerHTML = '<div class="irep">⚠ 参考图接口不可达。</div>'; return; }
  const outfits = Object.keys(g.auth || {});
  // 服装单一源 = 顶栏 curOutfit（159/209）。原先这里还有一次二次推导：
  //   curOutfit 不在 g.auth 就退 g.primary / outfits[0]
  // 后端 _refimgs 已接回 files.primary_outfit，auth key 与顶栏同源；万一仍未对齐，
  // 宁可显示「该服装暂无权威登记」也不能静默拿另一套的图冒充（docs/198/209）。
  const active = curOutfit || null;
  const a = active ? (g.auth[active] || {}) : {};
  const orphan = active && outfits.length && !g.auth[active]
    ? `<div class="ref-stale">⚠ 当前服装「${esc(active)}」在 asset.json.refs 暂无权威登记；下面只显示按目录归属的推测图，不会自动切到别套。</div>` : '';
  const item = (it, role, promote, outfitTag) =>
    `<figure class="ref-figure">
      <img src="${it.url}" alt="${esc(it.name)}" onerror="this.style.borderColor='#e5484d'">
      <figcaption>
        <span title="${esc(it.rel)}">${esc(it.name)}</span>
        ${promote ? `<button class="chipbtn" data-promote="${esc(it.rel)}" data-role="${esc(role)}" data-outfit="${esc(outfitTag || '')}"
          title="晋升为权威登记">晋升</button>` : ''}
      </figcaption></figure>`;
  const slot = (role) => {
    const [label, hint] = ROLE_LABEL[role];
    const aArr = a[role] || [];
    // 防串台（159/716）：进入多服装模式（refs.outfits 非空）后，无归属推测图一律不显示。
    // 归属由后端 _refimgs 按服装目录给出（顶层主服装会补成隐式 tab，未登记服装目录也带归属）；
    // 旧口径 `outfits.length > 1` 在「主服装在顶层 + 只登记一套旁套」时会漏图（docs/716）。
    const multi = !!g.has_outfits;
    const gu = g.guess ? (g.guess[role] || []).filter(it =>
      it.outfit === active || (!it.outfit && !multi)) : [];
    const aHtml = aArr.map(it => item(it, role, false)).join('');
    const gHtml = gu.map(it => item(it, role, true, active)).join('');
    const missing = !aArr.length && !gu.length;
    return `<div class="ref-slot${missing ? ' missing' : ''}">
      <div class="ref-slot-head"><span>${label}</span><span class="${aArr.length ? 'ok' : (gu.length ? 'guess' : '')}">${aArr.length ? `权威 ${aArr.length}` : gu.length ? `推测 ${gu.length}` : '缺失'}</span></div>
      <div class="ref-figures">${aHtml}${gHtml}${missing ? `<div class="ref-empty">${hint}</div>` : ''}</div>
    </div>`;
  };
  // 服装 tab 行（含「服装层（refs.outfits，docs/138）」提示）已删：页头全局选择器是唯一服装入口，
  // 页内再摆一套等价 tab 只是重复占位（docs/159）。选择状态仍走 curOutfit。
  // 顶层 refs：多服装资产单列一行（overlay 主指针）；单服装存量已折进「默认」权威层。
  // 被权威槽位完全覆盖时整块隐藏——否则同一张图在权威层与顶块各显一遍
  // （丛雨多服装、单服装存量，两侧实测都冗余）。
  const covered = new Set();
  const covOutfits = (g.has_outfits ? g.auth : ((g.auth['默认']||{}) ? g.auth : {}));
  for (const o of Object.keys(covOutfits)) for (const r of REF_ORDER)
    for (const it of (covOutfits[o][r]||[])) covered.add(it.rel);
  const topList = {};
  if (g.top) for (const r of Object.keys(g.top)) topList[r] = (g.top[r]||[]).filter(it => !covered.has(it.rel));
  const top = Object.values(topList).some(v => v && v.length) ?
    `<div class="ref-top">
       <div class="ref-top-title">主服装指针（顶层 refs${g.has_outfits ? '，overlay 用它做轮廓对照底' : ''}）</div>
       <div class="ref-figures">${REF_ORDER.map(r => (topList[r]||[]).map(it => item(it, r, false)).join('')).join('')}</div>
     </div>` : '';
  const stale = (g.stale || []).length ?
    `<div class="ref-stale">⚠ 权威登记路径失效 ${g.stale.length} 处（真图会掉进推测层）：` +
      g.stale.map(s => `${esc(s.outfit)}/${esc(s.role)} → ${esc(s.rel)}`).join('；') + `</div>` : '';
  grid.innerHTML =
    `${orphan}${stale}${top}` +
    `<div class="ref-slots">${REF_ORDER.map(slot).join('')}</div>` +
    `<div class="ref-legend">
      权威 = <b style="color:var(--green)">asset.json.refs${g.has_outfits ? '.outfits.&lt;服装&gt;' : ''}</b> · 推测 = <b style="color:#7dd3fc">文件名启发式</b>（点「晋升」登记）·
      ${g.has_asset_json ? '该资产已有 asset.json' : '<span class="warn">该资产无 asset.json（推测图晋升只拷图，需先绑定出库建 asset.json 再落 refs）</span>'}</div>`;
  // R13-F9：内联 onclick 拼字符串（服装名/图片路径带撇号即断）换成 data-* + 事件绑定
  grid.querySelectorAll('[data-promote]').forEach(b => b.onclick = () =>
    promoteRef(dir, b.dataset.role, b.dataset.promote, b, b.dataset.outfit));
}
const promoteRef = async (dir, role, rel, btn, outfit) => {
  // 推测图晋升：outfit 有 → 拷入 <outfit>/参考图/<固定槽位>/ 写 refs.outfits（docs/138）；无 → 顶层 refs 存量行为
  const out = $('anaout');
  if (out) { out.style.display = 'block'; out.textContent = '登记中：' + rel + (outfit ? ' → ' + dir + '/' + outfit + '/参考图/' : ' → ' + dir + '/参考图/'); }
  const r = await fetch('/api/ref-art', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ dir, role, rel, outfit: outfit || '' }) }).then(x => x.json()).catch(e => ({ error: String(e) }));
  if (out) out.textContent = (r.ok ? '✓ ' : '⚠ ') + (r.note || r.error || r.rel
    || (r.ok ? '(后端未回 note)' : '(后端未回错误说明——看 serve 日志)'));
  if (!r.ok) vlog('ref-art', false, r.error || 'registered=false');
  cacheDel('refimgs', dir);
  await renderRefImg();
  // R13-F7：登记改了 asset.json → 资产卡的立绘/徽章要跟着重算。
  // 原先这里只 fetch 一次 /api/status?force=1 把响应丢掉，卡片永不更新（要手动重载才见效）。
  if (r.ok) await refreshStatHook?.();
};


/* ---------- 变体页 F2 / 分件页 F3 / 动作页 F5 / 贴图UV页 F6（142/E4，全只读） ---------- */
// 缓存统一走 _CACHES（R13-F8）：拉取时刻进表，⟳ 时整体清空，各页页头露出「读数 @ 时刻」
async function partmap(dir) {
  if (!dir) return null;
  if (!cacheGet('partmap', dir)) cacheSet('partmap', dir,
    fetch('/api/partmap?dir=' + encodeURIComponent(dir))
      .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(v => { cacheSet('partmap', dir, v); return v; })
      // R14：失败只回给本次调用，不落表——否则一次后端抖动把该资产钉死到 ⟳ 为止。
      // （cacheSet 先写的是去重用 Promise，catch 里删掉它，重试自然发生。）
      .catch(e => { vlog('partmap ' + dir, false, e); cacheDel('partmap', dir); return { error: String(e) }; }));
  return cacheGet('partmap', dir);
}
const hdrAge = (id, dir, table, key) => {
  const age = cacheAge(table, key);
  // stamp DOM/testid 保留供契约校验但 CSS 隐藏；时点统一进底栏 badge（paintStamp）
  $(id).textContent = dir ? (age ? `读数 @ ${age}` : '读数拉取中…') : '未选资产';
  if (age) paintStamp(age);
};
const noAsset = (el, id) => { el.innerHTML = `<div class="irep">先在顶栏/抽屉选择资产。</div>`; $(id).textContent = '未选资产'; };
// 拆分第七批：uv/texture 两页域的外提接线。ctx 顶层 let（curAsset/metas/DATA/curOutfit）走 getter
// 调用时求值，bandLabel/drawUV 也走 getter（定义在本文件更晚处），规避 152 那族 TDZ。
const makeUvCtx = () => ({ $, curAsset: () => curAsset, metas: () => metas, DATA: () => DATA,
  curOutfit: () => curOutfit, noAsset, hdrAge, vlog, drawUV: () => drawUV(), bandLabel: b => bandLabel(b),
  setUvTab: k => setPageTab(k),   // 12-04：S3.5「定位权威源」从桥接 tab 切到判读 tab
  openUVDensityPreview: () => openUVDensityPreview(),   // 12-04 P0：判读页就地 3D 密度预览
  openArea3DPreview: i => openArea3DPreview(i) });      // 12-04 P1：源选版就地 3D 面积壳色
const makeTexCtx = () => ({ $, curAsset: () => curAsset, curOutfit: () => curOutfit,
  noAsset, hdrAge, vlog });
renderUVPane = createUvPane(makeUvCtx()).renderUVPane;
renderTexturePane = createTexturePane(makeTexCtx()).renderTexturePane;

let _vSel = new Set();       // 变体勾选（Δ 表选两版）
let _vFocus = null;          // 变体页当前版本：概览卡 / 3D / 分件预期共用（161 合并后单一选择态）
let _vAsset = null;          // 以上选择态归属资产：换资产即清
// stemOf → js/util.js（纯函数，拆分第一批）。

/* 三处模型选择态的单一同步点：概览缩略图卡 / 3D 舞台 chip / 分件 chip。
   三套 DOM 各自独立渲染（不互相复用节点），只共享 _vFocus 这个值——点任一处，另外两处高亮跟着走。
   这样 3D tab 不必退回概览页点卡片切模型，也不污染分件页的选择态。 */
function syncVariantFocus(name) {
  _vFocus = name;
  document.querySelectorAll('#variantGrid .vcard').forEach(x => x.classList.toggle('sel', x.dataset.obj === name));
  document.querySelectorAll('#v3dPick .chipbtn').forEach(x => x.classList.toggle('on', x.dataset.n === name));
  document.querySelectorAll('#partPick .chipbtn').forEach(x => x.classList.toggle('on', x.dataset.n === name));
}

/* 3D 舞台顶部模型切换 chip：与分件页那排同款，独立于概览的四张缩略图卡。
   数据同源 partmap + curGen 过滤（与 renderVariant/renderPart 一口径），带 ⚠ 可疑数。 */
async function renderV3dPick() {
  const dir = curAsset?.dir, pick = $('v3dPick');
  if (!dir) { pick.hidden = true; return; }
  const pm = await partmap(dir);
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  const vsAll = (pm?.variants || []).filter(v => v.registered && !v.broken);
  const vs = gen ? vsAll.filter(v => v.dir === gen.dir) : vsAll;
  if (!vs.length) { pick.hidden = true; return; }
  pick.hidden = false;
  pick.innerHTML = vs.map(v => `<button type="button" class="chipbtn${v.name === _vFocus ? ' on' : ''}"
    data-testid="vw-variant-3d-pick-chip" data-n="${esc(v.name)}"
    title="${esc(v.name)} · 件 ${v.n_parts ?? '—'} · 可疑 ${v.n_suspect ?? 0}">${esc(stemOf(v.name))}${v.n_suspect ? ` <span class="warn">⚠${v.n_suspect}</span>` : ''}</button>`).join('');
  pick.querySelectorAll('.chipbtn[data-n]').forEach(b => b.onclick = () => {
    const obj = b.dataset.n;
    syncVariantFocus(obj);
    openVariant3D(obj, curAsset.dir);
  });
}
/* ---------- 预算汇总（167-1 / 12-04 归类）：status.json 现成的 tri/joints/morph，零新指标 ----------
   口径抄 run.py cmd_budget（rigcheck_util.BUDGET_TIERS pc 档）：≤80k 面 / 骨数下限 60
   （150 是档位目标不是合规线）；面骨比 ≤500 顺 / ≤2,000 可做 / ≤10,000 硬分段必现。
   12-04 归类：这是**已绑定交付件（资产指针件）**读数，不是绑骨前的白模。
   docs/167 当初为「不新增 tab」把它塞进变体页概览，导致交付件骨数与白模卡片同屏、
   用户误以为白模带骨；现在并进概览页「读数摘要」，与「结构/绑定 73 joints」同类同卡。 */
function assetBudgetHtml() {
  const a = curAsset;
  if (!a || !a.tri) return '';
  const tri = a.tri, bones = a.joints || 0, morph = a.morph || 0;
  const ratio = bones ? tri / bones : 0;
  // 档位判据单源在 rigcheck_util（经生成件 readout_contract.js → configs.js import），
  // 前端不再手抄 500/2000/10000，也不抄 PC 档 80,000 / 合规下限 60——
  // 与 UV 阈值同范式，toollint/uv-mirror 按「名字形状 + 值锁」两边一起校，防漂移。
  const band = !bones ? '骨数未知' : ratio <= RATIO_BAND_SMOOTH ? '顺' : ratio <= RATIO_BAND_DOABLE ? '可做'
    : ratio <= RATIO_BAND_HARD_SPLIT ? '硬分段必现' : '这根骨绑不动这块面';
  const PC_TRI = BUDGET_TIERS.pc.tri, PC_BONES = BUDGET_TIERS.pc.bones;
  const bad = [];
  if (tri > PC_TRI) bad.push(`三角面 ${tri.toLocaleString()} > PC 档 ${PC_TRI.toLocaleString()}`);
  if (bones && bones < BONES_MIN) bad.push(`骨数 ${bones} < 合规下限 ${BONES_MIN}（须含手指链）`);
  return `<div id="vBudget" data-testid="vw-asset-budget" class="vbudget">
    <div class="vb-title">入场预算 <span class="vb-note">已绑定交付件（资产指针件）· 不是白模 · 不是出库闸门 · 口径同 run.py budget</span></div>
    <div class="vb-grid">
      <div><span>三角面</span><b style="color:${tri > PC_TRI ? '#ffb347' : 'var(--tx)'}">${tri.toLocaleString()}</b><i>PC 档 ≤${PC_TRI.toLocaleString()}</i></div>
      <div><span>骨</span><b style="color:${bones && bones < BONES_MIN ? '#ffb347' : 'var(--tx)'}">${bones || '—'}</b><i>下限 ${BONES_MIN} · 档位目标 ${PC_BONES}</i></div>
      <div><span>面/骨</span><b>${bones ? Math.round(ratio).toLocaleString() : '—'}</b><i>${band}</i></div>
      <div><span>表情</span><b>${morph}</b><i>morph targets</i></div>
    </div>${bad.length ? `<div class="vb-warn">⚠ ${bad.join(' · ')}</div>` : ''}</div>`;
}

async function renderVariant() {
  const dir = curAsset?.dir;
  if (_vAsset !== dir) { _vSel = new Set(); _vFocus = null; _vAsset = dir; }
  $('variantAsset').textContent = dir ? '读数拉取中…' : '未选资产';
  const grid = $('variantGrid'), dbox = $('variantDiff');
  // 12-04：预算已归类到概览页「读数摘要」（assetBudgetHtml），变体页只管白模选版。
  if (!dir) return noAsset(grid, 'variantAsset');
  const pm = await partmap(dir);
  hdrAge('variantAsset', dir, 'partmap', dir);
  if (!pm || pm.error) return grid.innerHTML = `<div class="irep">⚠ ${pm?.error || '接口失败'}<br>白模登记：python _rigcheck\\variant_scan.py --asset "${dir}"</div>`;
  const vsAll = pm.variants || [];
  // 生成源次级维度（159）：按选中源过滤变体（v.dir = 资产名/生成源（xxx））。
  // 变体按生成源过滤，不拿别源的件冒充（防串显示）。GLB 源 2026-12-01 起也进登记（docs/704）。
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  // 12-04：curGen 落空（服装无可见源 / 深链 gen 失效）不再 vs=vsAll 全铺——
  // 那会把 5 套服装 19 张卡混成一片。只显示提示 + 空网格，把选择权交回顶栏。
  if (!gen && (curAsset?.generations || []).length) {
    applyVariantTabGate(0, null);
    return grid.innerHTML = `<div class="guide" style="grid-column:1/-1">
      当前服装「${esc(curOutfit || '未选')}」没有可见的生成源（asset.json 的服装归属可能与生成源不一致）。
      请在顶栏切换服装 / 生成源；要修根因改 <code>asset.json</code> 的 <code>files.primary_outfit</code>。</div>`;
  }
  const vs = gen ? vsAll.filter(v => v.dir === gen.dir) : vsAll;
  applyVariantTabGate(vs.filter(v => v.registered && !v.broken).length, gen?.name);  // 164 能力门控
  // 12-04：常规态不再复读顶栏生成源 + 卡片数量（.guide 是琥珀警告底，摆常规信息=假报警）。
  // 只留真异常：当前源一个变体读数都没有，给出可执行的下一步。
  const genNote = gen && !vs.length
    ? `<div class="guide" style="grid-column:1/-1">生成源「${esc(gen.name)}」无变体读数（先跑 variant_scan）</div>` : '';
  if (!vsAll.length) return grid.innerHTML =
    `<div class="guide">该资产没有登记到白模目录（<code>obj原始模型*/</code> 或 <code>生成源*/</code>）。生成件进门后跑：<br>
     <code>python _rigcheck\\variant_scan.py --asset "${dir}"</code>（119 §五：全保留全登记）</div>`;
  const noBlender = !(stat?.env?.blender);
  grid.innerHTML = genNote + vs.map(v => {
    const png = (pm.pngs || []).find(p => stemOf(p.in) === stemOf(v.name));
    const cmd = `blender -b -P _rigcheck/part_color.py -- --in "${v.dir}/${v.name}" --outdir _rigcheck/reports/${dir}_parts --tag ${stemOf(v.name)}_p --meta`;
    const isGlb = /\.glb$/i.test(v.name);
    const img = png?.pngs?.length
      ? `<img src="${png.dir}${png.pngs[0]}" title="part_color ${png.tag}（${png.total_parts} 件）"
           onerror="this.style.display='none'">`
      : isGlb
      ? `<div class="vrender" style="height:110px; display:flex; flex-direction:column; gap:6px;
           align-items:center; justify-content:center; text-align:center;
           background:#0b0d10; border-radius:4px; color:var(--dim); font-size:11px; padding:4px">
           <span style="font-size:18px">🧊</span><span>GLB 变体 · 点卡片看 3D 诊断</span>
           <span class="rstat">不走 Blender 分色渲染</span></div>`
      : `<div class="vrender" data-obj="${esc(v.name)}" style="height:110px; display:flex; flex-direction:column; gap:6px;
           align-items:center; justify-content:center; text-align:center;
           background:#0b0d10; border-radius:4px; color:var(--dim); font-size:11px; padding:4px; cursor:pointer">
           <button class="chipbtn rendobtn" ${noBlender ? 'disabled title="Blender 未配置——见下方提示"' : ''}>▶ 渲这版（逐件分色图）</button>
           <span class="rstat">${noBlender ? 'Blender 未找到，渲图不可用' : '点击渲染 part_color 分色图'}</span>
           <a class="copycmd" title="${cmd}">或复制命令行自己跑</a></div>`;
    const bg = v.registered
      ? `<span class="bg">件 <b>${v.n_parts}</b>${v.n_suspect ? ` <span class="warn">可疑 ${v.n_suspect}</span>` : ''}</span>
         <span class="bg">焊后块 <b>${v.raw_components}</b></span>
         <span class="bg">v <b>${(v.verts ?? 0).toLocaleString()}</b></span>
         <span class="bg">f <b>${(v.faces ?? 0).toLocaleString()}</b></span>`
      : `<span class="bg warn">未登记</span>`;
    // 概览页缩略图卡：先看四版彩色分色外观，点卡片切到 3D tab 直显该版白模（无独立 3D 按钮）
    return `<div class="vcard ${_vFocus === v.name ? 'sel' : ''}"
      data-testid="vw-variant-card" data-name="${esc(v.name)}" data-obj="${esc(v.name)}"
      title="${esc(v.dir)}/${esc(v.name)}${v.registered && !v.broken ? ' · 点开看白模 3D' : '（未登记/损坏，不能开 3D）'}">
      ${img}<div class="nm">${esc(stemOf(v.name))}</div>${bg}
    </div>`;
  }).join('') + (noBlender ? `<div class="guide" style="grid-column:1/-1">
    ⚠ <b>Blender 未找到 → 分色图渲不了</b>（数字读数不受影响）。配置三选一：
    ① 环境变量 <code>RIGCHECK_BLENDER</code> 指向 blender.exe；
    ② 把 Blender 目录加进 PATH；
    ③ 装到 <code>C:\\Program Files\\Blender Foundation\\</code> 默认位。
    配好后重启 <code>python _rigcheck\\run.py serve</code> 即生效（AI：查 /api/status 的 env.blender）。</div>` : '');
  grid.querySelectorAll('.vcard').forEach(c => {
    c.onclick = async e => {
      const copyA = e.target.closest('.copycmd');
      if (copyA) {
        // 剪贴板失败要出声（155 F2）：非安全上下文/权限拒绝时 writeText 的 rejection 此前被吞，
        // toast 照样报「已复制」。
        const txt = copyA.getAttribute('title') || '';
        (navigator.clipboard?.writeText(txt) || Promise.reject('clipboard 不可用'))
          .then(() => toast('渲染命令已复制'))
          .catch(err => { vlog('clipboard', false, err); toast('⚠ 复制失败——见 copycmd 的 title 属性'); });
        return;
      }
      // 161：只有点「渲这版」按钮才走渲染分支。旧写法 c.querySelector('.vrender') 让
      // 无 part_color 图的整张卡都命中，点卡片再也进不了 3D（无图资产必现）。
      const rbtn = e.target.closest('.rendobtn');
      if (rbtn) {
        const rbox = c.querySelector('.vrender');
        if (!rbox) return;
        if (rbtn?.disabled) { toast('Blender 未配置：设 RIGCHECK_BLENDER 或装到默认位后重启 serve'); return; }
        if (rbox.dataset.busy) return;
        rbox.dataset.busy = '1';
        const st = rbox.querySelector('.rstat');
        if (st) st.textContent = 'blender -b 渲染中（~10s）…';
        fetch('/api/render-variant', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ dir, obj: rbox?.dataset.obj }) })
          .then(x => x.json())
          .then(r => {
            if (r.error) {
              vlog('render-variant', false, r.error + (r.hint ? ` ｜ ${r.hint}` : ''));
              if (st) st.textContent = '⚠ ' + r.error + (r.hint ? ` ｜ ${r.hint}` : '');
              rbox.dataset.busy = '';
              return;
            }
            cacheDel('partmap', dir); renderVariant();
            vlog('render-variant.done', true);
            toast('分色图已出：' + (r.total_parts ?? '?') + ' 视角');
          })
          .catch(err => { vlog('render-variant', false, err); if (st) st.textContent = '⚠ 接口失败 ' + err; rbox.dataset.busy = ''; });
        return;
      }
      // 点概览缩略图卡 = 切到 3D tab 直显该版白模（四 tab 分工：概览看图、3D 看模型）
      const obj = c.dataset.obj;
      if (vs.find(x => x.name === obj)?.broken) return toast('该变体读数损坏，不能开 3D');
      syncVariantFocus(obj);
      setVariantTab('3d');
      await openVariant3D(obj, dir);
    };
  });
  // 默认落在概览页（缩略图分栏），不自动开 3D——用户先看四版外观，点卡片才进 3D tab
  if (vTab === '3d' && vs.length && $('v3dHost').hidden && !quadOn) {
    const first = vs.find(v => v.registered && !v.broken);
    if (first) openVariant3D(first.name, dir);
  }
  renderVariantDiff({ ...pm, variants: vs }, dbox);   // 矩阵也按生成源过滤，与卡片同源
  renderVariantSelection(pm, vs.map(v => v.name));     // 选版图表（只读落盘 JSON，同生成源过滤）
}
/* ---------- 选版线索（docs/717）：只读 variant_select.py 落盘读数，页面不现算、不排名。
   红线继承 141/155：viewer 只画不判——候选/名次来自探针 JSON，指针分叉只提示不静默改。 */
/* 名次新鲜度标注（docs/720）：unpinned = 存量读数无源件指纹，既不叫「新鲜」也不叫「陈旧」。 */
const FRESH_MARK = { stale: '旧件读数', missing: '源件丢失', unpinned: '无指纹', rev_skew: '旧判据读数' };
function renderVariantSelection(pm, names) {
  const title = $('variantSelectionTitle'), chart = $('variantSelectionChart');
  if (!title || !chart) return;
  const sel = pm?.selection;
  if (!sel?.variants?.length) {
    title.textContent = '📊 同批选版线索';
    chart.innerHTML = `<div class="irep">无选版读数——先跑 <code>python _rigcheck\\variant_scan.py --asset "${esc(pm?.asset || '')}"</code></div>`;
    return;
  }
  const vs = sel.variants.filter(v => names.includes(v.name)).sort((a, b) => a.rank - b.rank);
  if (!vs.length) {
    title.textContent = '📊 同批选版线索';
    chart.innerHTML = '<div class="irep">当前生成源无逐件读数，切到有变体的生成源再看。</div>';
    return;
  }
  const base = vs.find(v => v.is_baseline) || vs[0];
  const note = base.registered_baseline
    ? (base.pointer_matches
        ? '✓ 与 asset.json 已登记基准版一致'
        : `⚠ 已登记基准版 ${esc(base.registered_baseline)}，与读数候选分叉——未改指针（docs/717）`)
    : '尚无 asset.json 基准版指针';
  title.innerHTML = `📊 同批选版线索<span class="sel-note">${esc(sel.level || 'topology')} · 同批互比 · #名次=基准版候选序（非单项排名） · 展示映射非判据 · ⏳=读数新鲜度存疑、✱=同批内读数全等的派生件（docs/720）</span>`;
  const metricRows = (sel.metrics || []).map(m => {
    const max = Math.max(1, ...vs.map(v => Number(v.metrics?.[m.key] || 0)));
    const rows = vs.map(v => {
      const val = Number(v.metrics?.[m.key] || 0);
      const pct = Math.max(0, Math.min(100, val / max * 100)).toFixed(1);
      return `<div class="sel-row${v.is_baseline ? ' top' : ''}" data-testid="vw-variant-selection-row"
          data-name="${esc(v.name)}" title="${esc(v.name)}：${esc(m.label)} ${val}（越低越好，同批互比）${v.freshness_note ? ' · ' + esc(v.freshness_note) : ''}">
          <span class="sel-name">#${v.rank}${v.rank_trusted ? '·可信#' + v.rank_trusted : ''} ${esc(stemOf(v.name))}${v.freshness && v.freshness !== 'fresh' ? ' ⏳' + (FRESH_MARK[v.freshness] || v.freshness) : ''}${v.dup_n > 1 ? ' ✱同读数×' + v.dup_n : ''}</span>
          <span class="sel-track" aria-hidden="true"><i class="sel-bar" style="width:${pct}%"></i></span>
          <span class="sel-val">${val.toLocaleString()}</span></div>`;
    }).join('');
    return `<div class="sel-metric"><div class="sel-lbl">${esc(m.label)}（越低越好 · 条长按本批最大值归一，仅展示）</div>${rows}</div>`;
  }).join('');
  const warns = (sel.warn || []).map(w => `⏳ ${esc(w)}`).join('<br>');
  // uv_islands 旁挂列（720 §三② 归口 / 评审 B4-#5：首版透出了却零呈现）。只读数不排序——
  // 同源内比较有判别力，跨源是不同量纲（混元逐面布线 vs Tripo 一致布线），脚注写明。
  // rev3 起 OBJ 读数优先焊后口径（uv_islands_basis=welded）；行内标出口径，别把
  // 「焊后 562」与旧读数的「原始 2,257」并排当同口径（茉子私服选版错误的形态）。
  const uvRows = vs.filter(v => v.uv_islands != null);
  const uvBasisTag = (v) => v.uv_islands_basis === 'welded' ? '（焊后）'
    : v.uv_islands_basis === 'raw' ? '（原始）' : '';
  const uvBlock = uvRows.length ? `<div class="sel-metric"><div class="sel-lbl">UV 岛数（OBJ 优先焊后口径；只随读数展示，不参与排序；判别力=同源内，跨源是不同量纲）</div>${
    uvRows.map(v => `<div class="sel-row${v.is_baseline ? ' top' : ''}" data-name="${esc(v.name)}">
      <span class="sel-name">#${v.rank} ${esc(stemOf(v.name))}${v.uv_freshness && v.uv_freshness !== 'fresh' ? ' ⏳' + (FRESH_MARK[v.uv_freshness] || v.uv_freshness) : ''}</span>
      <span class="sel-val">${Number(v.uv_islands).toLocaleString()}${uvBasisTag(v)}${v.uv_freshness === 'unpinned' ? '（无指纹）' : ''}</span></div>`).join('')}</div>` : '';
  chart.innerHTML = `<div class="sel-baseline${base.registered_baseline && !base.pointer_matches ? ' warn' : ''}">
      🧭 候选基准版：<b>${esc(stemOf(base.name))}</b> · ${esc(base.basis || '按落盘排序')}<br>${note}${warns ? '<br>' + warns : ''}</div>
    ${metricRows}${uvBlock}
    <div class="sel-foot">${esc(sel.caveat || '')}<br>
      可复核：<code>python _rigcheck\\variant_select.py --asset "${esc(sel.asset || '')}"</code>
      · 重算逐件：<code>python _rigcheck\\variant_scan.py --asset "${esc(sel.asset || '')}" --force</code></div>`;
}

/* ---------- 全版矩阵（B）：部位 × 变体，格 = part_peek 已判的 suspect 占比分色 ----------
   不勾选、不新增指标：格里的 0/1 来自 part_peek 的 suspect，绿/橙/红只是展示映射。
   行 = y_band 五档（与 part_peek.band_label 同口径），跨版按部位对齐（不做逐顶点）。 */
// 五档区间直接由 BAND_EDGES + BAND5 推出来：这张表与 part_peek.band_label、obj_three 的逐件带索引同口径，
// 手抄第四份迟早漂移（原来就是四个 [lo,hi,名] 字面量）。
const MX_BANDS = BAND5.map((n, i) => [BAND_EDGES[i], BAND_EDGES[i + 1], n]);
async function renderVariantDiff(pm, dbox) {
  const vs = (pm.variants || []).filter(v => v.registered && v.json);
  if (!vs.length) { dbox.innerHTML = ''; return; }
  const loaded = await Promise.all(vs.map(async v => {
    const j = await cachedJson('partjson', v.json, v.json);
    return { v, j };
  }));
  const head = loaded.map(({ v }) => `<th title="${esc(v.name)}">${esc(stemOf(v.name))}</th>`).join('');
  const rows = MX_BANDS.map(([lo, hi, band]) => {
    const cells = loaded.map(({ v, j }) => {
      if (!j?.parts) return `<td class="mx-cell na" title="parts.json 不可用">—</td>`;
      const ps = j.parts.filter(p => p.y_band >= lo && p.y_band < hi);
      if (!ps.length) return `<td class="mx-cell na" title="该部位带无件">·</td>`;
      const sus = ps.filter(p => p.suspect);
      const ratio = sus.length / ps.length;
      const cls = ratio === 0 ? 'ok' : ratio >= .5 ? 'bad' : 'warn';
      // R28-F1：格内标签走 configs.js 的主类别（最需处置项），与 3D 判据分色/处置列同源。
      // 旧版取 suspect 首 token：「非流形 碎97%」在矩阵写非流形、处置列写回生成端补面，
      // 存量实测 363/2381 件（15.2%）分叉——同一份 part_peek 读数页内左右脑互博。
      const tags = [...new Set(sus.map(p => FLAG_NAME[flagCode(p.suspect)]))].slice(0, 3).join(' / ');
      const tip = `${stemOf(v.name)} @${band}：可疑 ${sus.length}/${ps.length}${tags ? ' ｜ ' + tags : ''}（判据 part_peek，标签=主类别，本页只画不判）`;
      return `<td class="mx-cell ${cls}" title="${esc(tip)}"><b>${sus.length}/${ps.length}</b><small>${esc(tags || '健康')}</small></td>`;
    }).join('');
    return `<tr><th>${band}</th>${cells}</tr>`;
  }).join('');
  // 现成 Δ 降级为折叠区：全部列出，不要求勾选；指标只呈现不判优
  const diffs = await Promise.all((pm.diffs || []).slice(0, 6).map(async d => {
    const dd = await cachedJson('partjson', d.file, d.file);
    if (!dd) return `<div class="irep">⚠ Δ JSON 打不开：${esc(d.file)}</div>`;
    const trs = (dd.metrics || []).map(m =>
      `<tr><td>${esc(m.label)}</td><td>${m.a ?? '—'}</td><td>${m.b ?? '—'}</td>
       <td style="color:${m.worse ? '#ff8c42' : 'var(--dim)'}">${m.delta > 0 ? '+' : ''}${m.delta ?? ''}</td></tr>`).join('');
    return `<details><summary style="cursor:pointer;font-size:11px;color:var(--muted)">${esc(stemOf(d.a))} ↔ ${esc(stemOf(d.b))}
        ${dd.same_topology ? '<span class="bg" style="color:#7bd88f">同拓扑</span>' : ''}
        ${dd.axes_swapped ? '<span class="bg warn">⚠ 轴互换嫌疑</span>' : ''}</summary>
      <table class="pt"><tr><th>指标</th><th>A</th><th>B</th><th>Δ(B−A)</th></tr>${trs}</table>
      <div style="color:var(--dim);font-size:10px">Δ 仅呈现；判优看 docs/119 §五（设计级比件清单，拓扑级比焊接健康）。</div></details>`;
  }));
  const adviceHtml = await renderRedrawCandidates(pm, vs.map(v => v.name)) + await renderVariantAdvice(pm, vs.map(v => v.name), null);
  dbox.innerHTML = `<div style="font-size:13px;color:#fff;margin-bottom:6px">🧭 全版体检矩阵
      <span style="color:var(--dim);font-size:10px;font-weight:400">行=部位带 · 列=变体 · 格=可疑件占比（part_peek 现成读数，不新算）</span></div>
    <div class="mx-scroll"><table class="mx"><thead><tr><th>部位</th>${head}</tr></thead><tbody>${rows}</tbody></table></div>
    <div class="mx-legend"><span class="mx-cell ok">✓ 0</span> 全部健康
      <span class="mx-cell warn">△ &lt;50%</span> 局部可疑
      <span class="mx-cell bad">▲ ≥50%</span> 过半可疑
      <span class="mx-cell na">—</span> 无读数/无件</div>
    <div style="margin-top:10px">${adviceHtml}</div>
    <details style="margin-top:8px"><summary style="cursor:pointer;font-size:11px;color:var(--muted)">版间 objdiff Δ（${diffs.length} 组现成读数，折叠）</summary>
      ${diffs.join('') || '<div style="color:var(--dim);font-size:10px">无现成 Δ 读数。</div>'}</details>`;
  // 「下一步建议」只留每版一句结论 + 这个入口；逐件清单由分件预期 tab 的正经表格承接。
  const toParts = $('btnAdviceToParts');
  if (toParts) toParts.onclick = () => setVariantTab('parts');
}

/* ---------- 下一步建议（152）：把 part_peek/objdiff 现成读数组装成行动项，不算新数值。
   口径全按 docs/119：可疑件→生成端局部重建；缺件靠多变体件清单 diff 发现；零 UV 单网格→S3.5a 网页展 UV，拆分件→S3.5b 贴图。 */
// 身高带标签：刻度表 = BAND_EDGES（与 bandSpan 同一张表，非均分），标签 = BAND5，别另抄一份阈值。
const bandLabel = b => BAND5[Math.min(4, Math.max(0, BAND_EDGES.filter(e => b >= e).length - 1))];
/* 局部重绘候选（人工确认的候选，不是自动判据）：JSON 只登记「从哪版哪块来 / 图在哪 / 框在哪」，
   这里只负责把框按数据画在正视图上。没有 JSON 就静默不出卡片——不拿拓扑数字冒充设计级建议。 */
async function renderRedrawCandidates(pm, picks) {
  const dir = curAsset?.dir;
  if (!dir) return '';
  const diag = msg => `<div data-testid="vw-redraw-diag" style="border:1px dashed #7a5a3a;background:#2a2420;color:#ffb347;border-radius:8px;padding:8px;font-size:11px;margin-bottom:8px">局部重绘候选：${esc(msg)}</div>`;
  let cj = null;
  try {
    const url = '/api/auxjson?dir=' + encodeURIComponent(dir) + '&name=' + encodeURIComponent('局部重绘候选.json');
    cj = await cachedJson('redraw', dir, url);
  } catch (e) { return diag('候选 JSON 读取失败：' + String(e)); }
  if (!cj || !Array.isArray(cj.candidates)) return diag('候选 JSON 结构不符（缺 candidates 数组）');
  // pm.asset 是资产根目录（如「千恋万花-朝武芳乃」），服装名只在变体路径里——
  // 只看 pm.asset 会把全部候选滤掉（2026-12-01 实测踩过），所以把当前变体路径并进范围。
  const scope = [pm.asset || '', ...(picks || [])].join(' ');
  const list = cj.candidates.filter(c => !c.outfit || scope.includes(c.outfit));
  if (!list.length) return diag(`JSON 有 ${cj.candidates.length} 条候选，但当前范围未命中（当前变体：${esc(String(picks?.[0] || '无'))}）`);
  const assetUrl = p => '/' + String(p).split('/').map(encodeURIComponent).join('/');
  const cards = [];
  for (const c of list) {
    const [iw, ih] = c.render_size || [800, 1000];
    const panels = ['baseline', 'source'].map(role => {
      const src = c.renders?.[role];
      if (!src) return '';
      const boxes = (c.boxes || []).filter(b => b.panel === role).map(b =>
        `<div title="${esc(b.label || '')}" style="position:absolute;left:${(b.x / iw * 100).toFixed(2)}%;top:${(b.y / ih * 100).toFixed(2)}%;width:${(b.w / iw * 100).toFixed(2)}%;height:${(b.h / ih * 100).toFixed(2)}%;border:3px solid ${esc(b.color || '#ff5d5d')};box-shadow:0 0 0 1px rgba(0,0,0,.65);border-radius:3px"></div>`).join('');
      const cap = role === 'baseline'
        ? `基准版 ${esc(c.baseline || '')} · 红框 = 这里缺`
        : `来源版 ${esc(c.source || '')} · 绿框 = 能搬这块`;
      return `<div style="flex:1;min-width:0;position:relative">
        <img src="${assetUrl(src)}" alt="${cap}" style="width:100%;display:block;border-radius:6px">
        ${boxes}
        <div style="font-size:11px;color:var(--dim);margin-top:4px">${cap}</div>
      </div>`;
    }).join('');
    cards.push(`<div class="redraw-card" data-testid="vw-redraw-candidate" style="border:1px solid #49495a;background:#23232d;border-radius:10px;padding:10px;margin-bottom:8px">
      <div style="font-size:13px;color:#fff;font-weight:600">局部重绘候选（人工确认 · 不是自动判据）</div>
      <div style="font-size:12px;color:#e8e8ee;margin:4px 0"><b>${esc(c.title || '')}</b> · ${esc(c.baseline || '')} ← ${esc(c.source || '')}</div>
      <div style="font-size:12px;color:var(--dim);margin-bottom:6px">${esc(c.plain || '')}</div>
      <div style="display:flex;gap:8px;align-items:flex-start">${panels}</div>
      ${(c.steps || []).length ? `<div style="font-size:11px;color:var(--dim);margin-top:6px">${c.steps.map((s, i) => `${i + 1}. ${esc(s)}`).join('<br>')}</div>` : ''}
      ${c.hint_image ? `<div style="margin-top:6px"><a href="${assetUrl(c.hint_image)}" target="_blank" rel="noopener" style="font-size:11px;color:#7ec8e3">打开完整标注图 ↗</a></div>` : ''}
    </div>`);
  }
  // 概览页常驻入口条：候选卡片在「数据表」tab，萌新不该靠猜 tab 才找到（162 的教训）。
  const banner = $('vRedrawBanner');
  if (banner) {
    banner.innerHTML = cards.length
      ? `<div data-testid="vw-redraw-entry" style="display:flex;align-items:center;gap:10px;border:1px solid #6b5a34;background:#2c2618;color:#ffd166;border-radius:8px;padding:7px 10px;font-size:12px;margin-bottom:8px">
           <span>本资产有 ${list.length} 条局部重绘候选（带图，人工确认）→ 想知道「哪里该局部重试」，点这里</span>
           <button id="btnRedrawGo" type="button" style="margin-left:auto;background:#3a3320;color:#ffd166;border:1px solid #6b5a34;border-radius:5px;padding:3px 9px;cursor:pointer">去数据表看 ↗</button>
         </div>`
      : '';
    const go = $('btnRedrawGo');
    if (go) go.onclick = () => setVariantTab('data');
  }
  return cards.join('');
}

async function renderVariantAdvice(pm, picks, dd) {
  const dir = pm.asset;
  // _vSel 存的是完整相对路径（v.name），这里统一成 stem 再对 variants（键也是 stem）
  const stems = picks.map(stemOf);
  const per = [];
  for (const name of stems) {
    const v = (pm.variants || []).find(x => stemOf(x.name) === name);
    if (!v?.json) { per.push({ name, error: '未登记' }); continue; }
    const full = await cachedJson('partjson', v.json, v.json);
    if (!full) { per.push({ name, error: 'parts.json 打不开' }); continue; }
    per.push({ name, full });
  }
  const items = [];
  for (const p of per) {
    if (p.error) { items.push(`<div class="irep">⚠ ${esc(p.name)}：${p.error}</div>`); continue; }
    const sus = (p.full.parts || []).map((pt, i) => ({ pt, i, act: partActionOf(pt) }))
      .filter(({ pt }) => pt.suspect)
      .sort((a, b) => partPriority(b.pt) - partPriority(a.pt) || b.pt.verts - a.pt.verts);
    if (sus.length) {
      const counts = {};
      for (const { act } of sus) counts[act.label] = (counts[act.label] || 0) + 1;
      const countText = PART_ACTION_LABELS
        .filter(k => counts[k]).map(k => `${k} ${counts[k]}`).join(' · ');
      const regenLabel = PART_ACTION_LABELS[0];   // 处置序第一位 = 回生成端（rank 最高），别在此写死标签
      const regen = counts[regenLabel] || 0;
      // 数据表只给「每版一句结论」。逐件清单（件号/规模/带/判据/处置）在「分件预期」tab 已经是正经表格，
      // 这里再铺 8 行圆点文字 = 同一份 part_peek 读数的劣质副本，且把矩阵挤成阅读障碍（用户 2026-12-01 反馈）。
      items.push(`<div style="margin-bottom:6px"><b style="color:#ffb347">${esc(p.name)}</b>
        可疑 ${sus.length}/${p.full.parts.length} 件：${countText}<br>
        ${regen ? `<b>「${esc(regenLabel)}」判据命中 ${regen} 件</b>——判据候选，不等于必须重生成；先看 3D/渲染是否真缺件。`
                : `<b>没有命中${esc(regenLabel)}的件</b>（负体积/非流形本地修，薄壳属正常）。`}</div>`);
    } else {
      items.push(`<div style="margin-bottom:6px"><b style="color:#7bd88f">${esc(p.name)}</b>：无可疑件（拓扑健康）。
        下一步按形态分流：单网格零 UV 走 S3.5a 网页展 UV（Save 后导出），拆分件直接 S3.5b 贴图（119/s3.5-uv）。</div>`);
    }
  }
  if (per.some(p => p.full?.parts?.some(pt => pt.suspect))) {
    items.push(`<div style="color:var(--dim);font-size:11px;margin:2px 0 6px">
      逐件处置清单（件号 / 顶点 / 拓扑 / 判据 / 处置）已按「处置×规模」排序，在「分件预期」tab 的完整表格里；件号与 3D 点选同号。</div>
      <button type="button" id="btnAdviceToParts" class="chipbtn" style="background:#2b3948;color:#9fc0e8;
        border:1px solid #3a4656;border-radius:5px;padding:4px 10px;cursor:pointer;font-size:11px">📋 去分件预期看逐件处置清单 ↗</button>`);
  }
  // 跨版比较（有 Δ 读数时）：件数差 = 设计级变体嫌疑；worse 指标 = 拓扑级判优线索
  if (dd) {
    const [va, vb] = per.map(p => p.full).filter(Boolean);
    if (va && vb && va.parts && vb.parts && va.parts.length !== vb.parts.length) {
      items.push(`<div class="guide" style="margin-top:4px">⚖ 件数 ${va.parts.length} vs ${vb.parts.length}：
        <b>设计级变体</b>（119 §五：缺件只在多变体对比里现形）——逐件页并排看件清单，确认是省件还是缺件。</div>`);
    }
    const worse = (dd.metrics || []).filter(m => m.worse);
    if (worse.length) {
      items.push(`<div style="color:var(--dim); font-size:11px; margin-top:4px">⚖ 拓扑级：${worse.map(m => esc(m.label) + ' ' + (m.delta > 0 ? '+' : '') + m.delta).join('、')}
        → ${dd.same_topology ? '同拓扑下比焊接健康，恶化侧优先淘汰' : '拓扑不同，别逐行硬比，看件清单趋势'}</div>`);
    }
    // 件级差值：bbox 质心近邻对齐（阈值 = 模型包围盒对角 8%；Tripo 各版顶点序不齐，
    // 逐顶点位移是噪声 → 只比件级 hole_ratio 增量，这是可靠粒度）
    if (va && vb && va.parts && vb.parts) {
      const [pa, pb] = [va, vb].map(r => {
        const bb = r.parts.map(p => p.bbox);
        const lo = [0, 2, 4].map(k => Math.min(...bb.map(b => b[k])));
        const hi = [1, 3, 5].map(k => Math.max(...bb.map(b => b[k])));
        return { parts: r.parts, diag: Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) };
      });
      const cen = p => [(p.bbox[0] + p.bbox[1]) / 2, (p.bbox[2] + p.bbox[3]) / 2, (p.bbox[4] + p.bbox[5]) / 2];
      const matched = [];
      const usedB = new Set();
      for (const x of pa.parts) {
        const cx = cen(x);
        let best = null, bd = Infinity;
        pb.parts.forEach((y, j) => {
          if (usedB.has(j)) return;
          const cy = cen(y);
          const d = Math.hypot(cx[0] - cy[0], cx[1] - cy[1], cx[2] - cy[2]);
          if (d < bd) { bd = d; best = j; }
        });
        if (best !== null && bd <= pa.diag * 0.08) { usedB.add(best); matched.push([x, pb.parts[best]]); }
        else matched.push([x, null]);
      }
      const drows = matched.map(([x, y], i) => {
        if (!y) return `<tr><td>#${i}</td><td>${x.verts.toLocaleString()}</td><td>—</td><td colspan="2" style="color:#ffb347">B 侧无对齐件（疑似缺件/改造）</td></tr>`;
        const dh = +(y.hole_ratio - x.hole_ratio).toFixed(2);
        const bad = dh > 0.1;
        return `<tr><td>#${i}</td><td>${x.verts.toLocaleString()}</td><td>${y.verts.toLocaleString()}</td>
          <td style="color:${bad ? '#ff8c42' : 'var(--dim)'}">${dh > 0 ? '+' : ''}${dh}</td>
          <td>${esc([x.suspect, y.suspect, (x.vol_na || y.vol_na) ? '体积不适用' : ''].filter(Boolean).join(' ').trim() || '✓')}</td></tr>`;
      }).join('');
      const unB = pb.parts.length - usedB.size;
      items.push(`<details style="margin-top:4px"><summary style="cursor:pointer; font-size:12px">件级Δ（A→B 质心对齐，hole_ratio 增量）</summary>
        <table class="pt" style="margin-top:4px"><tr><th>件</th><th>A顶点</th><th>B顶点</th><th>Δ碎裂</th><th>标记</th></tr>${drows}</table>
        ${unB ? `<div style="color:#ffb347; font-size:11px">B 多出 ${unB} 件未对齐（新增件）</div>` : ''}
        <div style="color:var(--dim); font-size:10px; margin-top:2px">逐顶点位移不做：各版顶点序不对齐，比了是噪声（docs/152）。</div></details>`);
    }
  }
  items.push(`<div style="color:var(--dim); font-size:11px; margin-top:6px; border-top:1px solid var(--line); padding-top:4px">
    💡 进入绑骨前：贴图由生成端/S3.5b 提供；单网格零 UV 走 S3.5a 网页展 UV（Save 后导出），拆分件直接贴图（602/730）；贴图要单图集 + 三角面（docs/116）。
    本面板只组装探针现成读数，判据全文见 docs/119。</div>`);
  return `<div style="color:#fff; font-size:13px; margin-bottom:4px">🧭 下一步建议（119 口径）</div>${items.join('')}`;
}

async function renderPart() {
  const dir = curAsset?.dir;
  $('partAsset').textContent = dir ? '读数拉取中…' : '未选资产';
  const pick = $('partPick'), body = $('partBody');
  if (!dir) return noAsset(body, 'partAsset');
  const pm = await partmap(dir);
  hdrAge('partAsset', dir, 'partmap', dir);
  // 与变体页概览同源：按页头生成源过滤，别拿别源的逐件结果串进来（159/161）
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  const vsAll = (pm?.variants || []).filter(v => v.registered && !v.broken);
  const vs = gen ? vsAll.filter(v => v.dir === gen.dir) : vsAll;
  if (!vsAll.length) return body.innerHTML =
    `<div class="guide">无已登记的逐件读数。先在「变体」页确认白模进门，再跑
     <code>python _rigcheck\\variant_scan.py --asset "${dir}"</code></div>`;
  if (!vs.length) return body.innerHTML =
    `<div class="guide">当前生成源 <b>${esc(gen.name)}</b> 没有变体读数（先跑 variant_scan）。
     切到页头的其他生成源再看分件。</div>`;
  if (_vAsset !== dir) { _vSel = new Set(); _vFocus = null; _vAsset = dir; }
  if (!_vFocus || !vs.some(v => v.name === _vFocus)) _vFocus = vs[0].name;
  pick.innerHTML = vs.map(v => `<button class="chipbtn${v.name === _vFocus ? ' on' : ''}" data-n="${esc(v.name)}">
    ${esc(v.name)}${v.n_suspect ? ` <span class="warn">⚠${v.n_suspect}</span>` : ''}</button>`).join('');
  pick.querySelectorAll('.chipbtn[data-n]').forEach(b => b.onclick = () => {
    syncVariantFocus(b.dataset.n);
    renderPart();
  });
  const v = vs.find(x => x.name === _vFocus);
  const full = await cachedJson('partjson', v.json, v.json);
  if (!full) return body.innerHTML = '<div class="irep">⚠ parts JSON 打不开：' + esc(v.json) + '</div>';
  // 关联口径：meta.in 是裸文件名（如 丛雨-和服1.obj），而变体 name 可能带子层
  // （智能网格/丛雨-和服1.obj，viewer_serve.py:524）。双方都取 basename 再比，否则有图也判无图。
  const png = (pm.pngs || []).find(p => p.in && stemOf(p.in) === stemOf(v.name));
  const nSpan = (full.parts || []).filter(p => bandSpan(p) >= 3).length;
  const nBnd = (full.parts || []).filter(p => p.verts && (p.boundary_edges || 0) / p.verts >= .05).length;
  // 显示顺序 = 处置必要性（处置权重 × 件规模）：主体大件先出现，避免 40v 小饰件的“碎”压过 1 万 v 主体。
  // 件号仍保留 part_peek 原始下标：3D 点选、判据定位、任务卡都按同号回指。
  const ordered = (full.parts || []).map((p, i) => ({ p, i, act: partActionOf(p) }))
    .sort((a, b) => partPriority(b.p) - partPriority(a.p) || b.p.verts - a.p.verts);
  const rows = ordered.map(({ p, i, act }) => {
    const sp = bandSpan(p), warn = sp >= 3;
    return `<tr data-part="${i}"><td>#${i}</td><td style="color:${act.color}; white-space:nowrap">${act.label}</td><td>${p.verts.toLocaleString()}</td><td>${p.faces.toLocaleString()}</td>
     <td title="b/χ 拓扑类型（docs/712）：开放薄面不算可疑件${p.nm_verts ? `；非流形顶点 ${p.nm_verts}（焊接后口径，同壳自折为主，只作信息位）` : ''}${p.shells > 1 ? `；本件由 ${p.shells} 块零容差壳被 0.1mm 焊接并成 → 不同件粘在一起（拆件摆太近），docs/712 §落地四` : ''}">${TOPO_NAME[p.topo] || '—'}${p.nm_verts ? `<span style="color:var(--dim); font-size:10px"> ↑${p.nm_verts}</span>` : ''}${p.shells > 1 ? `<span style="color:var(--amber); font-size:10px"> ‡${p.shells}壳</span>` : ''}</td>
     <td style="color:${bndTone(p)}" title="边界边/顶点 ${p.verts ? ((p.boundary_edges || 0) / p.verts * 100).toFixed(1) : '—'}%">${p.boundary_edges}</td>
     <td>${p.nonmanifold_edges}</td><td>${p.flip_edges}</td>
     <td>${p.y_band} ${bandLabel(p.y_band)}</td>
     <td style="color:${warn ? '#ffb347' : 'var(--dim)'}" title="bbox y 覆盖的身高带数">${sp} 带${warn ? ' ⚠' : ''}</td>
     <td style="text-align:left;color:${p.suspect ? '#ffb347' : (p.vol_na ? VOL_NA.color : '#7bd88f')}">${p.suspect ? esc(p.suspect) : (p.vol_na ? '体积不适用' : '✓')}</td></tr>`;
  }).join('');
  // multipart 逐件 UV/贴图块（docs/751）：与白模表同 tab 并列，件号同序展示。
  // join 口径在 js/multipart_join.js（顶点数守卫）；本块只组装不判——判词来自
  // multipart_audit（run.py multipart），观感密度仍归 glb_uv_peek，岛数闸只认焊后口径。
  // **声明必须在 body.innerHTML 之前**：模板里 ${mpHtml} 是立即求值，声明在后=TDZ
  // （Cannot access 'mpHtml' before initialization，2026-12-04 实测复现）。
  const mp = v.multipart;
  let mpHtml = '';
  if (mp?.broken) {
    mpHtml = `<div class="guide" style="margin-top:6px">⚠ multipart 读数打不开：${esc(mp.json || '')}（重跑 <code>run.py multipart</code>）</div>`;
  } else if (mp) {
    const mpParts = mp.parts || [];
    const nAligned = mpParts.filter((m, i) => {
      const p = full.parts?.[i];
      return p && m.verts === p.verts;
    }).length;
    const alignedNote = nAligned
      ? `<span style="color:#7bd88f">${nAligned}/${mpParts.length} 件顶点数对齐（可跨表对读）</span>`
      : `<span style="color:var(--dim)">两侧件序/件数不一致（part_peek ${full.parts?.length ?? '?'} 件 vs multipart ${mpParts.length} 件）——本表按 multipart 件号独立展示，不与白模表逐行对读</span>`;
    const mpRows = mpParts.map((m, i) => {
      const r = multipartRow(full.parts, mpParts, i);
      const fl = flagChipsHtml(r.flags);
      return `<tr><td>#${i}</td><td>${(m.verts ?? 0).toLocaleString()}</td>
        <td>${m.islands ?? '—'}</td><td>${(m.uv_layers || []).length || '—'}</td><td>${esc(m.material_name || '—')}</td>
        <td>${esc(r.baseTex)}${r.slotCount > 1 ? ` <span class="bg">${r.slotCount} 槽</span>` : ''}</td>
        <td style="text-align:left">${fl || '<span style="color:var(--dim)">—</span>'}</td></tr>`;
    }).join('');
    mpHtml = `<details style="margin-top:8px;border-top:1px solid var(--line);padding-top:6px">
      <summary style="cursor:pointer;font-size:12px;color:#fff">📦 逐件 UV / 贴图（multipart 直读，件号=节点序）</summary>
      <div style="margin:4px 0;font-size:11px">${multipartSummaryHtml(mp)}</div>
      <div style="margin:2px 0 4px;font-size:10px">${alignedNote}</div>
      <div style="max-height:300px;overflow-y:auto;background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:6px 10px">
        <table class="pt"><tr><th>件</th><th>顶点</th><th title="逐件 UV 岛（本件内事实读数，不进 200 采样闸）">岛</th><th>UV层</th><th>材质</th><th>baseColor</th><th style="text-align:left">判词</th></tr>${mpRows}</table>
      </div>
      <div style="color:var(--dim);font-size:10px;margin-top:2px">岛数=本件内 UV 岛事实（焊后口径见 docs/723，别混 200 采样闸）。本表件号=multipart 节点序，与白模表（part_peek 扫描序）件序独立；顶点数对齐的行才可跨表对读（顶点数守卫，别把别件的 UV/贴图当本件读）。观感密度（会糊岛/px·m）仍归 glb_uv_peek。</div>
    </details>`;
  }
  body.innerHTML = `
    <div style="color:var(--dim); font-size:11px; margin-bottom:4px">
      ${v.name} ｜ v=${full.verts.toLocaleString()} f=${full.faces.toLocaleString()} ｜ 焊 0.1mm 后 ${full.raw_components} 块 ｜ 按处置必要性排序（处置×规模；件号=part_peek 原始件号，3D 点选同号）</div>
    <div class="part-action-legend">${PART_ACTIONS.map(a =>
      `<span><i style="background:${a.color}"></i>${a.label}</span>`).join('')}
      <span style="color:var(--dim)">同分按顶点数降序；处置只组装 part_peek 现成判据，不新增指标</span></div>
    <div style="display:flex; gap:12px; flex-wrap:wrap; align-items:flex-start">
      <div style="flex:2; min-width:420px; max-height:420px; overflow-y:auto; background:var(--panel);
        border:1px solid var(--line); border-radius:6px; padding:6px 10px">
        <table class="pt"><tr><th>件</th><th>处置</th><th>顶点</th><th>面</th><th title="b/χ 拓扑类型（docs/712）">拓扑</th><th title="色阶=边界边/顶点，仅展示非判据">边界</th><th>非流形</th><th>绕向</th><th>高度带</th><th title="bbox y 覆盖的身高带数">跨度</th><th style="text-align:left">标记</th></tr>${rows}</table>
      </div>
      <div style="flex:1; min-width:250px">
        ${png ? png.pngs.map(n => `<img src="${png.dir}${n}" style="width:100%; border-radius:4px; margin-bottom:6px"
              title="part_color ${png.tag}·${n}（${png.total_parts} 件，小件并灰）" onerror="this.style.display='none'">`).join('')
            : `<div class="guide">无 part_color 渲图（有 meta 才关联，D5 不猜名）。要图就跑：<br>
               <code>blender -b -P _rigcheck\\part_color.py -- --in "${v.dir}\\${v.name}" --outdir _rigcheck\\reports\\${dir}_parts --tag ${stemOf(v.name)}_p --meta</code></div>`}
        <div style="background:var(--panel); border:1px solid var(--line); border-radius:6px; padding:8px 10px;
          font-size:11px; color:var(--dim); margin-top:6px">
          <b style="color:#fff">绑骨口径速查（119 §四，页面不自动判路线）</b><br>
          件边界对齐单骨影响域（解剖边界拆件/硬质附件）→ 件→骨直接指定权重 1.0；<br>
          跨关节长壳（裙摆/大袖/躯干）与 Tripo 自由拆件 → heat + 零权重吸附；<br>
          跨多骨域的件整件绑死必撕裂。
          ${nSpan ? `<div style="color:#ffb347; margin-top:5px">⚠ ${nSpan} 件跨 ≥3 身高带（按 bbox，非重心）→ 长壳，不能整件绑死。</div>` : ''}
          ${nBnd ? `<div style="color:#ff8b6b; margin-top:3px">⚠ ${nBnd} 件边界边/顶点 ≥5% → 开放面（裙片/发片/丝带多属正常）；「拓扑」列已按 b/χ 归类，只有「多开口」且洞占比高才按碎裂/开壳处理（docs/712）。</div>` : ''}
          <div style="margin-top:4px">「拓扑」列右上角 ↑N = 非流形顶点（蝴蝶结，两片面只在一个点相接）；这是焊接后口径，接缝处会天然出现，**只作信息位不进可疑件**——χ 比 2 多出的量多半就是它（docs/712 §落地二）。</div>
        </div>
        <button class="taskcard" style="width:100%; margin-top:6px; background:#2b3948; color:#9fc0e8;
          border:1px solid #3a4656; border-radius:4px; padding:4px 0; cursor:pointer; font-size:11px">📋 复制绑骨任务卡</button>
        <div id="taskPreview" style="font:10px/1.5 Consolas,monospace; color:var(--dim); white-space:pre-wrap;
          background:#0e1116; border:1px solid var(--line); border-radius:4px; padding:6px; margin-top:4px; display:none"></div>
      </div>
    </div>
    ${mpHtml}`;
  const card = () => [
    `# 绑骨任务卡 — ${dir} / ${v.name}`,
    `白模：${v.dir}\\${v.name}`,
    `逐件：${full.parts.length} 件（焊后 ${full.raw_components} 块，v=${full.verts} f=${full.faces}）`,
    ...(full.parts || []).map((p, i) => ({ p, i })).filter(({ p }) => p.suspect)
      .sort((a, b) => partPriority(b.p) - partPriority(a.p) || b.p.verts - a.p.verts)
      .map(({ p, i }) => `⚠ 件#${i} [${partActionOf(p).label}] ${p.verts}v @高度带${p.y_band}：${p.suspect}`),
    `路线：件边界对齐单骨→整件权重1.0；跨关节长壳→heat+吸附（119 §四）`,
    `绑前预检：python _rigcheck\\run.py rigfit "${dir}\\${v.dir}\\${v.name}"`,
  ].join('\n');
  const tp = body.querySelector('#taskPreview');
  body.querySelector('.taskcard').onclick = async () => {
    const t = card(); tp.textContent = t; tp.style.display = 'block';
    try { await navigator.clipboard.writeText(t); toast('绑骨任务卡已复制'); }
    catch (e) { vlog('clipboard', false, e); toast('⚠ 复制失败——任务卡已在下方预览框，可手动选择复制'); }
  };
}

async function renderAnim() {
  const dir = curAsset?.dir, a = curAsset;
  const body = $('animBody');
  if (!dir) return noAsset(body, 'animAsset');
  const anim = a?.anim_summary || {};
  const keys = Object.keys(anim);
  const hit = matchAssetDefect(a, 'animdefect_');   // 只认同本资产的逐帧读数（R13-F3）
  const ads = hit.meta ? [hit.meta] : [];
  // 12-04：动作段表源于指针 GLB（资产级 summary），逐帧读数自带服装水印。
  // 指针属于校服时，在私服/居家服视图整表都不该出现——数字看着像当前这套，其实是别套的。
  const animOutfit = hit.meta?.outfit || null;
  if (curOutfit && animOutfit && animOutfit !== curOutfit) {
    body.innerHTML = `<div class="guide" data-testid="vw-anim-scope">当前服装「${esc(curOutfit)}」没有动作读数；
      已隐藏归属「${esc(animOutfit)}」的指针动作表与逐帧读数。切顶栏到那套查看，别把两套的撕裂数字混读。</div>`;
    return;
  }
  // gate 单源（R13-F4）：本页倍数用「本资产指针件」的阈值，不用当前 json 的 gate
  // R38-F32：颜色也必须跟着这条走——anim 来自 a.anim_summary（指针件），
  // 旧实现颜色用模块级 gate（当前加载的 json），于是同一行「颜色按 json、倍数按指针件」。
  const agate = a?.gate_mm || gate;
  // 资产名归顶栏单一事实源；这里只留 gate 口径与匹配链判别（R13-F3/F4）
  $('animAsset').textContent = `gate ${agate ?? '—'}mm（${a?.gate_mm ? '指针件 身高×0.9%' : '缺省'}）｜ `
    + `归属 ${animOutfit || '未登记'}${hit.meta?.outfit_inferred ? '（推定）' : ''} ｜ ${matchNote(hit.how, '动作逐帧')}`;
  body.innerHTML =
    (keys.length ? `<table class="pt" style="max-width:560px"><tr><th>动作段</th><th>帧</th><th>最坏 mm</th><th>最坏帧</th><th>vs gate</th></tr>
      ${keys.map(k => `<tr><td>${esc(k)}</td><td>${anim[k].frames ?? '—'}</td>
        <td style="color:${sevCss(anim[k].max_mm, agate)}">${anim[k].max_mm}</td>
        <td>${esc(anim[k].worst_frame ?? '—')}</td>
        <td>${agate ? (anim[k].max_mm / agate).toFixed(1) + '×' : '—'}</td></tr>`).join('')}</table>
      <div style="color:var(--dim); font-size:11px; margin-top:4px">gate = ${agate}mm（${a?.gate_mm ? '本资产指针件 身高×0.9%，status_scan 从探针带出' : '缺省——本件无 deform 探针读数'}）；段数按指针 asset.json 现读——003 §S4 同规则</div>`
      : `<div class="guide">该资产 ${a?.files?.glb?.exists ? '尚无 anim_probe 读数' : '还没有指针 GLB'}。
         ${a?.files?.glb?.exists ? '' : '先走 S2 绑定出库：'}<code>python _rigcheck\\run.py deliver --asset … --poses</code><br>
         出库后动画验收：<code>blender -b --python _rigcheck\\anim_probe.py</code>（打 FK 键前先设 IK_FK=1.0，死路表）</div>`) +
    (ads.length ? `<div style="margin-top:10px">${ads.map(m =>
      `<button class="adb chipbtn" data-f="${esc(m.file)}" data-testid="vw-anim-card" data-file="${esc(m.file)}">
        ◇ ${esc(m.name)}（${m.poses || '?'}帧 · 最坏 <b style="color:${sevCss(m.sev_max, m.gate_mm || agate)}">${m.sev_max ?? '?'}</b>mm · ${m.kb}KB）</button>`).join('')}
      <div style="color:var(--dim); font-size:11px">${esc(matchNote(hit.how, '动作逐帧'))} · 点开 = 在本页就地 3D 逐帧看撕裂位置与骨归因（506），可拖动旋转、点姿态切换</div></div>`
      : `<div style="color:var(--dim); font-size:11px; margin-top:8px">${esc(matchNote(hit.how, '动作逐帧'))}。要 3D 复核撕裂：
        台账→进门分析→「出动作 defect 数据」。</div>`);
  body.querySelectorAll('.adb').forEach(b => b.onclick = () => openAnim3D(b.dataset.f, dir));
}

/* ---------- 资产 ↔ defect/animdefect 匹配（R13-F2/F3 重写） ----------
   旧判据把 asset_id 词元（unicorn_ijn→unicorn、congyu_tripo→congyu）喂进「精确」档，
   实测三件资产点「形变」载到的是别的资产/旧线的读数，还打成最可信的「按指针GLB前缀匹配」标签
   （战舰少女 hit defect_unicorn.json：卡 93.81 vs 3D 127.93；丛雨 hit 旧线 textured：85.98 vs 242.07）。
   新判据两级：① 归属——后端按读数里 glb/source 的**路径段**判定它属于哪个资产（文件名不参与）；
   ② 同资产内只认「完整指针 GLB stem」精确命中，落空退到同资产最新一版并如实标注。
   连同资产读数都没有 → null，调用方走空态给补跑命令（AGENTS：文件名不等于指针，宁空勿错）。
   glbStemOf / jsonStemOf / MATCH_NOTE / matchNote → js/configs.js（拆分第四批，纯数据/纯函数）。 */
function matchAssetDefect(a, prefix) {
  // 2026-12-02 拆分第六批：实现外提到 js/match.js（metas 显式入参，进 node 单测）；
  // 这里留同名片转发保 5 处调用点零改动。metas 是模块级 let（:104），显式传下去。
  return _matchAssetDefect(a, prefix, metas);
}

function renderHome() {
  const body = $('homeBody');
  if (!body) return;
  if (!curAsset) {
    body.innerHTML = `<div class="home-hero">
      <div class="hero-visual"><div class="hero-placeholder"><strong>还没有选择资产</strong>选一件角色开始阶段检查，或直接新建一件（S0 脚手架）。</div></div>
      <div class="hero-info">
        <div class="hero-status panel-card"><div><div class="big">资产工作台</div><div class="sub">状态、探针读数与下一步动作会在这里汇总。</div></div></div>
        <div class="home-metrics">
          <div class="home-metric"><span>资产</span><strong>—</strong></div>
          <div class="home-metric"><span>当前阶段</span><strong>—</strong></div>
          <div class="home-metric"><span>指针件</span><strong>—</strong></div>
        </div>
        <div class="home-actions">
          <button class="primary" id="homeNew">＋ 新建资产（S0 脚手架）</button>
          <button id="homeOpenDrawer">打开资产库</button>
        </div>
      </div></div>`;
    $('homeOpenDrawer').onclick = () => togglePanel('library');
    // 空状态 = 最想建资产的时刻（docs/142/E6 出生权原先只藏在抽屉里，首页没入口）
    $('homeNew').onclick = () => {
      // 12-04：表单在素材页「新建资产」子 tab——直达该 tab 并展开（不再绕抽屉）
      window.__pendingNewForm = true;
      showPane('refimg');
      setPageTab('new');
    };
    return;
  }
  const a = curAsset;
  // 素材标记（评审 A7-F5）：快照 a.material 在盘且无交付 status 时显示「素材」徽标——
  // 数据已在 status.json，首版前端只认 a.status，素材资产徽标显示「未知」。
  // material 与 status 并存时 MATERIAL_STALE 黄旗已在 hflags，徽标以交付 status 为准（同 status_scan/docgen）。
  const matBadge = (a.material && !a.status)
    ? `<span class="status-badge mat" title="${esc(a.material.reason || '已标素材（不走验收）')} · 摘标记：run.py material --asset … --remove">素材</span>` : '';
  const ds = a.deform_summary || {};
  const anim = a.anim_summary || {};
  const clips = Object.keys(anim);
  const worstAnim = clips.length ? Math.max(...clips.map(k => anim[k].max_mm ?? 0)) : null;  // max_mm 缺失仍按 0 参与 max，但显示层区分 null（156）
  const hit = matchAssetDefect(a, 'defect_');
  const visual = assetVisual(a);
  // 设计基准角标（159）：多服装资产按选中服装取该套立绘，不再固定第一套；单服装走原清单/art。
  const chosen = (a.outfits || []).find(o => o.name === curOutfit && o.has_art);
  const basisUrl = chosen?.url || null;
  const basis = renderOf(a, RENDER_ROLE.basis);
  const basisTag = basisUrl
    ? `<div class="hero-basis" title="${esc(curOutfit)} · 设计基准">
        <img src="${encodeURI(basisUrl)}" alt="${esc(a.dir)} ${esc(curOutfit)} 设计基准" onerror="this.parentElement.style.display='none'"><span>${esc(curOutfit)} · 设计基准</span></div>`
    : basis ? `<div class="hero-basis" title="${esc(basis.label)}">
      ${imgTag(basis, a.dir + ' 设计基准')}<span>设计基准</span></div>`
    : (a.art ? `<div class="hero-basis" title="已登记基准立绘">
        <img src="${a.art}" alt="${esc(a.dir)} 设计基准" onerror="this.parentElement.style.display='none'"><span>设计基准</span></div>` : '');
  const limits = a.known_limits || [];
  const stage = a.pointer ?? 0;
  // 180：over 有「真值」与「最坏5姿态合计」两种口径，界面必须说清是哪一种
  const ov = deformOver(ds);
  // 12-01 同族：峰值有「全量 peak」与「worst[0]」两种口径，撕边最多姿态是第三个数
  const pk = deformPeak(ds), olp = overLinePoses(ds);
  const hflags = [...flagsBy(a, 'red'), ...flagsBy(a, 'yellow')];
  // 12-04：首页形变/动作数字来自指针 GLB，不是当前服装另算的一份。
  // 多服装资产指针常停在主服装，不写清楚就会被读成「当前这套的形变」。
  const pointerOutfit = String(a.files?.glb?.raw || '').replace(/\\/g, '/').split('/')[1] || '';
  const pointerOff = !!(curOutfit && pointerOutfit && pointerOutfit !== curOutfit);
  body.innerHTML = `<div class="home-hero">
    <div class="hero-visual">${visual || '<div class="hero-placeholder"><strong>暂无 3D 分色或立绘</strong>可进入「变体」页渲染分色图，或「素材」页登记立绘。</div>'}
      ${basisTag}
      <div class="hero-caption"><div><h2>${esc(a.dir)}</h2><p>${a.files?.glb?.exists ? `指针 GLB · ${a.files.glb.mb}MB` : '指针 GLB 缺失'} · ${a.tri ? a.tri.toLocaleString() + ' tri' : '面数未知'}</p></div>
      ${matBadge || `<span class="status-badge ${statusClass(a.status)}">${statusLabel(a.status)}</span>`}</div>
    </div>
    <div class="hero-info">
      <div class="hero-status panel-card"><div><div class="big">${stage >= 0 ? 'S' + stage + ' · ' : ''}${matBadge ? '素材（不走验收）' : statusLabel(a.status)}</div><div class="sub">${a.stage_gen ? `生成侧 ${esc(a.stage_gen)} · ` : ''}${a.gate_mm ? `gate ${a.gate_mm}mm（身高 × 0.9%）` : '暂无 gate 读数'}${hit.meta ? ` · ${matchNote(hit.how)}` : ''}</div></div></div>
      ${pointerOff ? `<div class="guide" data-testid="vw-home-pointer-outfit">下面形变/动作数字来自指针件（${esc(pointerOutfit)}），`
        + `当前看的是「${esc(curOutfit)}」——不是这一套的读数；切顶栏到 ${esc(pointerOutfit)} 再看判读。</div>` : ''}
      <div class="home-metrics">
        <div class="home-metric"><span>形变峰值${pk && !pk.full ? '<small style="font-size:9px;color:var(--dim)"> worst0</small>' : ''}</span><strong>${pk ? pk.mm + '<small style="font-size:10px;color:var(--dim)"> mm</small>' : '—'}</strong></div>
        <div class="home-metric"><span>超线边${ov && !ov.total ? '<small style="font-size:9px;color:var(--dim)"> 最坏5姿态</small>' : ''}</span><strong>${ov ? ov.n.toLocaleString() : '—'}</strong></div>
        <div class="home-metric"><span>超线姿态</span><strong>${olp ? olp.n + '<small style="font-size:10px;color:var(--dim)"> /' + olp.m + '（' + olp.pct + '%）</small>' : '—'}</strong></div>
        <div class="home-metric"><span>动作最坏</span><strong>${worstAnim != null ? worstAnim.toFixed(1) + '<small style="font-size:10px;color:var(--dim)"> mm</small>' : '—'}</strong></div>
      </div>
      ${hflags.length ? `<div class="aflags" data-testid="vw-asset-flag-row" role="list">` + hflags.map(f =>
        `<span role="listitem" class="flag ${f.level}" title="${esc(f.msg)}">${f.level === 'red' ? '■' : '▲'} ${esc(f.code)}</span>`).join('') + `</div>` : ''}
      <div class="home-actions">
        <button id="homeRef">查看素材</button>
        <button class="primary" id="homeDefect">${hit.meta ? '查看形变定位' : '查看阶段状态'}</button>
      </div>
    </div>
  </div>
  <div class="home-lower">
    <div class="panel-card" style="padding:16px;">
      <div class="section-title"><h3>读数摘要</h3><span>交付件预算 · 峰值与超线边成对读</span></div>
      ${assetBudgetHtml()}
      <table class="pt"><thead><tr><th>检查</th><th>结果</th><th>说明</th></tr></thead><tbody>
        <tr><td>结构 / 绑定</td><td>${a.files?.glb?.exists ? '<span style="color:var(--green)">指针件存在</span>' : '<span class="warn">缺指针 GLB</span>'}</td><td>${a.joints ? a.joints + ' joints' : '骨数未知'}</td></tr>
        <tr><td>形变峰值</td><td>${pk ? pk.mm + ' mm' : '—'}</td><td>${pk ? esc(pk.bone) + (pk.full ? '' : '（worst 首条，未取全量）') : '暂无探针读数'}${olp ? ` · ${olp.n}/${olp.m} 姿态超线` : ''}</td></tr>
        <tr><td>撕边最多</td><td>${ds.worst_mm != null ? ds.worst_mm + ' mm' : '—'}</td><td>${ds.worst_bone ? esc(ds.worst_bone) + ` · 超线边 ${ov ? ov.n.toLocaleString() : '—'}` : '—'}</td></tr>
        <tr><td>动作</td><td>${worstAnim != null ? worstAnim.toFixed(1) + ' mm' : '—'}</td><td>${clips.length} 个动作段</td></tr>
        <tr><td>读数新鲜度</td><td>${(()=>{const g=a.files?.glb||{};return g.stale==='content_changed'
            ? '<span class="warn">内容已变（读数过期）</span>' : g.stale==='copy_only'
            ? (g.stale_baseline==='freeze' ? '<span style="color:var(--green)">仅拷贝，指纹一致</span>'
              : '<span class="warn">仅比对备份清单</span>') : g.exists ? '—' : '<span class="warn">缺件</span>';})()}</td><td>${(()=>{const g=a.files?.glb||{};
            return g.freeze_sha ? `冻结指纹 ${esc(g.freeze_sha.slice(0,8))}（${esc(g.sha_src||'freeze')}）` : 'asset.json 无冻结指纹，判据靠 backup_manifest';})()}</td></tr>
        <tr><td>UV / 贴图</td><td>${curTab === 'uv' ? '查看 UV 页' : '按需检查'}</td><td>岛数与 texel 密度以 uv_peek 为准</td></tr>
      </tbody></table>
    </div>
    <div class="panel-card" style="padding:16px;">
      <div class="section-title"><h3>已知限制</h3><span>${limits.length} 条</span></div>
      <div class="limit-list">${limits.length ? limits.slice(0, 4).map(l => `<div class="limit-item">${esc(l)}</div>`).join('') : '<div style="color:var(--dim);font-size:12px;">asset.json 未登记 known_limits。</div>'}</div>
    </div>
  </div>`;
  $('homeRef').onclick = () => showPane('refimg');
  $('homeDefect').onclick = () => hit.meta ? gotoDefect(hit.meta.file, a.dir) : showPane('ledger');
}

/* ---------- 模块级状态：全部声明集中在初始化块之前（152 / 160 P1）----------
   历史事故：初始化块（if (apiOK){…}）会同步调用 recomputeGate()，
   而它们读 seamWorst / gateAsset；声明若在块之后 = TDZ ReferenceError，整个模块初始化中断。
   160 起把 3D 场景与数据层状态也一并前置：新增「被初始化块同步调用」的函数时，
   不再依赖它引用的 let 恰好在块前声明——结构上消灭同类事故。只挪声明，不改调用顺序。 */
let allRecords = [], seamWorst = '—', radius = 1, center = new THREE.Vector3();
// R24 收口：全量接缝真值（defect_export/anim_defect_export 重出后带 seam_worst_mm/seam_over_total）。
// 老读数没这些字段 → seamFull=false，卡上显「仅样本」降级，别把 top-N 样本最大当全量最坏（docs/166）。
let seamFull = false, seamWorstNote = '';
let critData = null, critBusy = false;

/* ---------- 锐评台账页（194）：ledger.json 只读进控制台，可筛选 ----------
   真源仍是 `_rigcheck/reports/critique/ledger.json`；本页**不写台账**（AGENTS：锐评只读，
   不得直接改交付件与 asset.json；写路径只有 critique_log.py --add-round/--add-finding）。
   数据走 /api/critique（critique_log.api_view）：坏 JSON 回 `error` 字段而不是把请求打崩
   （R22-F6 同族——一个截断字节曾连坐整条 table）。函数留模块顶层（ledTab 在初始化段之前，
   点击时状态已就位；声明集中在上面的模块级状态块）。 */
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
let cView = 'queue';   // 锐评工作区当前视图（C_TAB_SPECS.key）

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
  const cviewParam = q.get('cview');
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
      + `<td>${c.open ? '<span class="warn">' + c.open + '</span>' : 0}</td></tr>`).join(''))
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

/* ---------- 场景（拆分第二批 → js/stage3d.js）----------
   createStage 只造固定设施；resize 在本文件保持「函数声明」形态——
   showPane('defect') 在初始化段（本行之前定义的调用点）就 requestAnimationFrame(resize)，
   const 绑定会撞 TDZ（正是 1369 注释防的那类事故），函数声明提升才等价于迁移前。 */
const canvas = $('c');
const stage = createStage(canvas);
const { renderer, scene, camera, controls } = stage;
function resize() { stage.resize(); }

/* ---------- 数据依赖件（R13-F7 热替换）----------
   换读数只重建这一层：几何 / 叠加线 / 姿态列表 / UV 画布跟着 D 走；
   renderer、scene、camera、controls、灯光、地面网格、材质留在模块级。
   原先换一份读数是 `location.search = ...` = 整个页面（含 THREE 场景与数 MB json）重来一遍。 */
let matClay = null, matHeat = null;
let pos = null, posAttr = null, geo = null, heatAttr = null, compAttr = null, susAttr = null,
    flagsAttr = null, bandAttr = null, uvDensityAttr = null, area3dAttr = null;
let mesh = null, wire = null, posed = null, posedGeo = null, posedAttr = null, marker = null;
let defLines = null, seamLines = null, seamPoints = null, current = [];
let posedSrc = -1, linePosArr = null, selPose = 0, uvDrawnKey = '';

// gate 的「当前资产」= 底栏选中的件，退回深链 ?asset=（R13-F4 单源，热替换后必须可重算）
const gateAsset = () => curAsset || _urlAsset;

/* ---------- 形变页三 tab（163）----------
   用户原话：「缺陷定位我看不懂怎么操作；形变页无 tab 全显示一大堆」。
   病因不是排版，是主路径没露出来——点姿态 → 相机自动飞到最坏边 → 看变形形态，这条链
   原先只写在「点击超线边查看骨归因」一句提示里（而点 1px 细线几乎不可能命中）。
   现在：概览先说结论与排行（点一行进 3D 并聚焦），3D 定位专看模型，读数表专供查数与脚本直读。
   数据源下拉压在 tab 栏右侧常驻，三视图共用同一读数，不再三处各放一份。 */
function setDefectTab(tab) {
  dTab = D_TAB_BY_KEY[tab] ? tab : 'overview';
  for (const s of D_TAB_SPECS) {
    const v = $(s.panel); if (v) v.hidden = s.key !== dTab;
    const b = $(s.id); if (!b) continue;
    b.classList.toggle('on', s.key === dTab);
    b.setAttribute('aria-selected', s.key === dTab ? 'true' : 'false');
    b.tabIndex = s.key === dTab ? 0 : -1;   // roving tabindex，与变体页 tablist 同口径（154）
  }
  if (dTab === 'overview' && _dReady) renderDefectOverview();
  if (dTab === 'table' && _dReady) renderEdgeTable();
  if (dTab === '3d' && _dReady) {
    // 首次进 3D：直接落到最坏姿态并对准最坏边——用户不需要先学会点列表
    if (D.poses && D.poses.length && !_d3dAutoFocused) {
      _d3dAutoFocused = true;
      selectPose(Math.min(Math.max(selPose, 0), D.poses.length - 1));
    }
    requestAnimationFrame(resize);
  }
}

/* 163：静态 DOM 与 D_TAB_SPECS 的对账（生成式 DOM 靠构造保证，这里只能显式查）。
   漏改一处（改名、换 testid、改 aria-controls）不会白屏，只在控制台留一行告警。
   与 doctor 的 AI 契约闸互补：那边查「契约声明 ↔ DOM」，这里查「代码声明 ↔ DOM」。 */
function auditDefectTabs() {
  const bad = [], ids = new Set();
  for (const s of D_TAB_SPECS) {
    ids.add(s.id);
    const b = $(s.id);
    if (!b) { bad.push(`缺按钮 #${s.id}`); continue; }
    if (b.dataset.testid !== s.testid) bad.push(`#${s.id} testid=${b.dataset.testid}，声明是 ${s.testid}`);
    if (b.getAttribute('aria-controls') !== s.panel) bad.push(`#${s.id} aria-controls=${b.getAttribute('aria-controls')}，声明是 ${s.panel}`);
    if ($(s.panel)?.getAttribute('role') !== 'tabpanel') bad.push(`#${s.panel} 缺 role=tabpanel`);
  }
  document.querySelectorAll('#dTabs button.vt').forEach(b => {
    if (!ids.has(b.id)) bad.push(`DOM 里多出未登记的 tab #${b.id || '(无 id)'}`);
  });
  if (bad.length) console.warn('[163] 形变页 tab 声明与 DOM 不一致：' + bad.join('；'));
  return bad;
}

/* 196/746：锐评工作区 tab 的声明与 DOM 对账（与 auditDefectTabs 同口径）。
   静态 DOM 靠 audit 保证「键→按钮/容器」映射不散写：加一个 tab 只改 C_TAB_SPECS 一处，
   漏改 DOM 会被这里抓到（testid / aria-controls / role=tabpanel 逐项对）。 */
function auditCritTabs() {
  const bad = [], ids = new Set();
  for (const s of C_TAB_SPECS) {
    ids.add(s.id);
    const b = $(s.id);
    if (!b) { bad.push(`缺按钮 #${s.id}`); continue; }
    if (b.dataset.testid !== s.testid) bad.push(`#${s.id} testid=${b.dataset.testid}，声明是 ${s.testid}`);
    if (b.getAttribute('aria-controls') !== s.panel) bad.push(`#${s.id} aria-controls=${b.getAttribute('aria-controls')}，声明是 ${s.panel}`);
    if ($(s.panel)?.getAttribute('role') !== 'tabpanel') bad.push(`#${s.panel} 缺 role=tabpanel`);
  }
  document.querySelectorAll('.ctabs button.vt').forEach(b => {
    if (!ids.has(b.id)) bad.push(`DOM 里多出未登记的 tab #${b.id || '(无 id)'}`);
  });
  if (bad.length) console.warn('[196] 锐评工作区 tab 声明与 DOM 不一致：' + bad.join('；'));
  return bad;
}

/* 163：tablist 接线（点击 + ←→/Home/End 漫游，与变体页 vtabKeys 同一口径，154 §六）。
   顶层只跑一次：放在数据渲染里会随重绘叠加 keydown，方向键按一下走两格。 */
function wireDefectTabs() {
  const bar = $('dTabs');
  if (!bar || bar.dataset.wired) return;
  bar.dataset.wired = '1';
  for (const s of D_TAB_SPECS) {
    const b = $(s.id); if (!b) continue;
    b.onclick = () => setDefectTab(s.key);
  }
  bar.addEventListener('keydown', e => {
    const specs = D_TAB_SPECS.filter(s => { const b = $(s.id); return b && !b.disabled; });
    const btns = specs.map(s => $(s.id));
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
    if (specs[j].key !== dTab) setDefectTab(specs[j].key);
  });
  // 对账结果挂到 window：走查脚本/人工都能一句话读到（与 __vlog 同一口径，不额外弹窗打扰）
  window.__dTabAudit = auditDefectTabs();
}

function renderPoseBar() {
  const el = $('poseBar');
  if (!el) return;
  const p = D.poses && D.poses[selPose];
  if (!p) { el.textContent = '未选姿态'; return; }
  // 163 顺手修：bones 是字符串数组（探针导出 DEF-spine 这类骨名），旧写法 .bone 一直是 undefined
  const bone = (p.bones && p.bones.length) ? ` · 主骨 ${esc(boneName(p.bones[0]))}` : '';
  el.innerHTML = `当前姿态 <b>${esc(poseLabel(p))}</b> · <b style="color:${sevCss(p.max_mm)}">${fmtMm(p.max_mm)}mm</b>`
    + `（${ratioOf(p.max_mm, gate)}×gate）· ${p.over} 条超线边${bone}`;
}

function dataOwnership() {
  // R41-F3：读数归属判定**单源**——DOM 警告条与 snapshot 共用这一份，别再各写一套
  // （docs/193 F8 的教训：人侧封了、AI 侧没封，就是因为两条实现）。
  const dm = (metas || []).find(m => m.file === DATA) || {};
  const owner = dm.asset || null;
  // 12-04：归属不只看资产，还要看服装。同资产但别套的形变读数不比跨资产更可信——
  // 私服视图读校服的姿态峰值，一样是挂错。这里和 DOM 警告条共用一份判定。
  const outfit = dm.outfit || null;
  const crossOutfit = !!(curOutfit && outfit && outfit !== curOutfit);
  return {
    owner, outfit, crossOutfit,
    foreign: !!(curAsset && owner && owner !== curAsset.dir) || crossOutfit,
    own: !!(curAsset && owner === curAsset.dir) && !crossOutfit,
  };
}

/* 2026-12-04：姿态排行从 8 列纯数字表改成「横向条形图 + 行内数值」。
   图负责找异常（条长/门槛线/红），数值列原样保留做精确读数；
   「仅看超线」把 123 行压到十几行，点行仍走原 setDefectTab + selectPose 契约。 */
let _poseHotOnly = false;
function renderPoseTable(poses, gate, selPose, worst) {
  const tb = $('dPoseTable'), cnt = $('dPoseCount');
  if (!tb) return;
  // 排序副本：D.poses 的原始下标是 URL/探针口径，排序不能就地改（selectPose 按下标索引）
  const order = poses.map((p, i) => ({ p, i }))
    .sort((a, b) => (b.p.max_mm || 0) - (a.p.max_mm || 0));
  const shown = _poseHotOnly ? order.filter(x => (x.p.max_mm || 0) >= gate) : order;
  const full = Math.max(...order.map(x => x.p.max_mm || 0), gate, 0);
  const rows = shown.map(({ p, i }) => {
    const mm = p.max_mm || 0;
    const hot = mm >= gate;
    const bone = p.bones?.[0] ? boneName(p.bones[0]) : '—';
    const seam = p.seam_over != null ? p.seam_over.toLocaleString() : '—';
    const seamN = (p.seam || []).length;
    const seamTop = D.top_seam ?? 200;
    const mmText = `${fmtMm(mm)} mm`;
    const ratio = ratioOf(mm, gate);
    const detail = `${poseLabel(p)}：最坏 ${mmText}，${ratio}×gate，超线边 ${p.over}，`
      + `接缝超线 ${seam}${p.seam_over == null ? '（老读数无全量真值，重出 defect 补）' : ''}，`
      + `接缝样本 ${seamN}（top-${seamTop} 非全量），主骨 ${bone}`;
    return {
      i, mm, hot, sel: i === selPose,
      label: esc(poseLabel(p)),
      color: hot ? '#ff6b6b' : sevCss(mm, gate),
      mmText, ratioText: `${ratio}×`, overText: String(p.over ?? 0),
      seamText: seam, seamNText: String(seamN), seamTop, bone: esc(bone),
      aria: esc(`${detail}，进 3D 定位`), title: esc(detail),
    };
  });
  const hotN = order.filter(x => (x.p.max_mm || 0) >= gate).length;
  const tools = order.length ? `<div class="pc-tools" role="group" aria-label="姿态排行筛选">`
    + `<button type="button" class="pc-filter${_poseHotOnly ? ' on' : ''}" data-testid="vw-pose-hot-filter"`
    + ` aria-pressed="${_poseHotOnly}">${_poseHotOnly ? '显示全部' : '仅看超线'}</button>`
    + `<span class="pc-tools-note">${_poseHotOnly
      ? `${shown.length}/${order.length} 姿态超线`
      : `${order.length} 姿态 · 超线 ${hotN} 个`}</span></div>` : '';
  tb.innerHTML = tools + (shown.length
    ? poseChartHtml({ rows, gate, scaleMax: full, selPose,
      gateText: esc(`${fmtMm(gate)}mm`), fullText: esc(`${fmtMm(full)}mm`) })
    : `<div class="dempty">${order.length
      ? '本读数没有超线姿态，点「显示全部」看全量。'
      : '本读数 0 姿态（结构模式）。要看形变级读数，重出带 <code>--poses</code> 的 defect（资产控制台：台账 → 进门分析 → 出 defect 数据）。'}</div>`);
  const filter = tb.querySelector('.pc-filter');
  if (filter) filter.onclick = () => { _poseHotOnly = !_poseHotOnly; renderPoseTable(poses, gate, selPose, worst); };
  tb.querySelectorAll('button.pc-row').forEach(btn => {
    btn.onclick = () => { setDefectTab('3d'); selectPose(Number(btn.dataset.poseIndex)); };
  });
  if (cnt) cnt.textContent = poses.length ? `${poses.length} 个姿态 · 最坏 ${fmtMm(worst.max_mm)}mm` : '0 个姿态';
}

function renderDefectOverview() {
  const box = $('dSummary'), tb = $('dPoseTable'), cnt = $('dPoseCount'), guide = $('dGuide');
  if (!box || !tb) return;
  renderAssetLevel();
  const poses = D.poses || [];
  const hasMesh = !!(D.positions && D.positions.length);
  const ga = gateAsset();
  // 12-04：既有 bug——下方 gate 指标原引用作用域外的 dm，整页 uncaught。归属判读统一走 dataOwnership 单源。
  const _dmOwner = dataOwnership().owner;
  // 163：先回答「这是谁的数字」再给结论——旧页只有一个小徽章，用户看不出自己在读别人的件。
  const hit = curAsset ? matchAssetDefect(curAsset, 'defect_') : null;
  const warn = $('dWarn');
  if (warn) {
    warn.removeAttribute('data-testid');   // 跨服装标记只属于当前这次判定，别残留到下一套
    const how = hit?.how;
    const srcName = (D.glb || D.source || '').split(/[\\/]/).pop() || '未知源件';
    // 判据先看「已加载这份读数归谁」，再看「本资产最好匹配是哪份」——只看后者有两种坏法：
    // ① 本资产有 exact 读数、用户从下拉选了别人的读数对照 → 警告静默隐藏（跨资产误读窗口）；
    // ② 本资产无读数时提示「3D 无网格」，可 3D 明明在画别人的网格（实测冲突态：警告+旧表格并存）。
    const { owner: dmOwner, foreign, own, outfit: dmOutfit, crossOutfit } = dataOwnership();
    if (!curAsset) {
      warn.hidden = false; warn.className = 'dwarn';
      warn.textContent = '未选资产：下面数字只代表这份 json 本身，未与任何资产指针件核对。';
    } else if (!DATA) {
      warn.hidden = true;   // 空态走 #stats 的判词（含补跑命令），这里不重复
    } else if (D.generated_kind === 'obj_three') {
      // 白模视图（变体页 3D tab 借用的 obj-three 读数）：恒属当前资产、无 defect 读数可归属，
      // 说「归属未知/跨资产」都不对口（obj_three.build 返回体没有 asset 字段，metas 里也找不到它）→ 隐藏
      warn.hidden = true;
    } else if (crossOutfit) {
      warn.hidden = false; warn.className = 'dwarn bad';
      warn.setAttribute('data-testid', 'vw-defect-scope');
      warn.innerHTML = `⛔ 跨服装读数：这份形变读数归 <b>${esc(dmOutfit)}</b>，当前看 <b>${esc(curOutfit)}</b>——`
        + `下方姿态数字与 3D 都是那套的，勿据此判读本套。切顶栏到 ${esc(dmOutfit)} 再看判读。`;
    } else if (foreign) {
      warn.hidden = false; warn.className = 'dwarn bad';
      warn.innerHTML = `⛔ 跨资产读数：这份读数归属 <b>${esc(dmOwner)}</b>，不是当前资产 <b>${esc(curAsset.dir)}</b>——`
        + `下方数字与 3D 都是 ${esc(dmOwner)} 的，勿据此判读当前资产。`
        + (hit?.meta
          ? ` <button type="button" class="dwarn-act" data-testid="vw-defect-warn-own">切到本资产读数（${esc(hit.meta.name)}）</button>`
          : ` 本资产暂无 defect 读数，先到「台账 → 进门分析」补跑。`);
      const btn = warn.querySelector('[data-testid="vw-defect-warn-own"]');
      if (btn) btn.onclick = () => switchData(hit.meta.file, { tab: 'defect' });
    } else if (own && how === 'exact') {
      // 评审 E1/E2-#2（2026-12-02）：exact 命中多件时不再恒隐藏——选到「无全量真值」的旧
      // sample-only 件（R27-F2 的病灶）用户只能从接缝卡一句旁证里看出来。exact 且带接缝
      // 字段时披露选件依据；exact 但不带（老读数/结构模式）亮黄条提示降级口径。
      const m = hit?.meta || {};
      if (m.seam_worst_mm != null && m.mode !== 'structure') {
        warn.hidden = true;
      } else {
        warn.hidden = false; warn.className = 'dwarn';
        warn.innerHTML = `⚠ 本读数 <b>${esc(m.name || srcName)}</b> 无全量接缝真值（老 sample-only 或结构模式导出），`
          + `接缝卡按「仅样本」口径显示——补全量：台账 → 进门分析 → 指针 GLB 跑「出 defect 数据」+ <code>--poses</code>。`;
      }
    } else if (own && how === 'older') {
      warn.hidden = false; warn.className = 'dwarn';
      warn.innerHTML = `⚠ 本读数来自 <b>${esc(srcName)}</b>，不是指针件 <b>${esc(glbStemOf(curAsset) + '.glb')}</b>——`
        + `数字只代表那一版，别当交付件结论。要本件读数：台账 → 进门分析 → 粘指针 GLB 跑「出 defect 数据」+ <code>--poses</code>。`;
    } else if (!dmOwner) {
      // 归属未知（读数里认不出资产目录）：仍有误读风险，常亮黄条
      warn.hidden = false; warn.className = 'dwarn';
      warn.textContent = '⚠ 读数归属未知（认不出资产目录）：下面数字只代表这份 json，未与当前资产核对。';
    } else {
      warn.hidden = false; warn.className = 'dwarn bad';
      warn.textContent = `⛔ ${matchNote(how || 'none')}：读数与指针件核对不上，先到「台账 → 数据源」确认归属与版本。`;
    }
  }
  // 空态：直接把 #stats 的判词搬过来（同一份文案只维护一处），不另编一套
  if (!hasMesh) {
    box.innerHTML = '';
    if (guide) guide.innerHTML = '';
    if ($('dCaliber')) $('dCaliber').innerHTML = '';
    tb.innerHTML = `<div class="dempty">${esc(($('stats')?.textContent || '').trim()
      || '暂无读数：到「台账 → 数据源」选一份 defect 读数，或从资产卡点「缺陷定位」。')}</div>`;
    if (cnt) cnt.textContent = '—';
    renderPoseBar();
    return;
  }
  const worst = worstPose(poses);
  const metric = (k, v, s) => `<div class="dmetric" data-testid="vw-defect-metric"><div class="k">${esc(k)}</div>`
    + `<div class="v">${v}</div><div class="s" title="${esc(s)}">${esc(s)}</div></div>`;
  box.innerHTML = [
    metric('最坏形变', worst ? `${fmtMm(worst.max_mm)}<small>mm</small>` : '—',
      worst ? `${ratioOf(worst.max_mm, gate)}×gate · ${poseLabel(worst)}` : '本读数 0 姿态（结构模式）'),
    metric('超线边', worst ? worst.over.toLocaleString() : '—',
      worst ? `最坏${D.mode === 'anim' ? '帧' : '姿态'}下（真值）· 本读数合计 ${poses.reduce((s, p) => s + (p.over || 0), 0).toLocaleString()} · 叠加层只画导出样本`
            : '最坏姿态下 · 与峰值成对读'),
    metric('接缝最坏', seamWorst, seamWorstNote || '导出样本内最坏 · 同壳+跨件合批'),
    metric('gate', `${gate}<small>mm</small>`,
      `${gateSrc} · 身高 ${D.height_m ?? ga?.height_m ?? '?'}m × 0.9%${_dmOwner ? ` · 读数归属 ${_dmOwner}` : ''}`),
  ].join('');
  // 746：三步引导压成一行常驻（新手指引不该默认折叠，老手也不再被三张大卡占地方）；
  // 口径警示是安全线，拆到 #dCaliber 常驻，不随引导收起。testid 原样保留。
  if (guide) guide.innerHTML =
    `<div class="dstep-quick">选姿态（排行/3D 列表点一行）→ 看模型（自动对准最坏边）→ 查数字（读数表逐条边）。`
    + `红线=超线边 · 实线=同壳裂口 · 点=跨件。</div>`;
  const caliber = $('dCaliber');
  if (caliber) caliber.innerHTML =
    `<div class="dstep dstep-note" data-testid="vw-defect-caliber"><b>口径</b>：本页数字是<b>诊断读数</b>（defect_export 重跑姿态导坐标），`
    + `不是交付判词——交付以 <code>asset.json</code> 的 <code>known_limits</code>/<code>over_total</code> 与 glb_probe 为准，两者可分叉。</div>`;
  renderPoseTable(poses, gate, selPose, worst);
  renderPoseBar();
}

/* R24（docs/703）：资产级判定块——把 5 条探针里形变页原先没接的 3 条读数补显，
   数据源 = 当前选中资产（curAsset，status.json 的 bone_axis/seam_slip/glb_gate_brief 三字段），
   **不是**可能跨资产的已加载 DATA。三块都是报告项（docs/149 §一 定案），不进 pass/fail：
   ①骨位体检（J2，asset.json 已固化但旧页 0 接线） ②接缝错位（seam_slip 汇总，边长增量看不见的那种坏）
   ③结构闸门明细（glb_gate findings，旧页只见三态字母）。空态显「无读数」不静默成绿。
   F4：已加载 DATA 是结构模式（无姿态/无接缝池）时，黄边警示行提醒别当形变读数读。 */
function renderAssetLevel() {
  const box = $('dAssetLevel');
  if (!box) return;
  const a = curAsset;
  if (!a) { box.innerHTML = ''; return; }
  const blocks = [
    boneAxisHtml(a.bone_axis),
    seamSlipHtml(a.seam_slip, a.seam_slip_all),
    glbGateBriefHtml(a.glb_gate_brief),
  ];
  // F4：结构模式警示——挂在判定块区顶部，与数据态分离（不是第 N 步操作指引）
  const structNote = (D.mode === 'structure')
    ? `<div class="dlvl-sec dstruct-note" data-testid="vw-defect-structnote"><span class="dlvl-sec-k">本读数 = 结构模式</span>`
    + ` <b>无姿态、无接缝池</b>（defect_export 未带 <code>--poses</code>）：下面只做连通块/碎块诊断，`
    + `不能读成形变级数字。要看形变，重出带 <code>--poses</code> 的 defect（资产控制台：台账 → 进门分析）。</div>`
    : '';
  box.innerHTML = `<div class="dsec-head" style="margin-top:10px"><span>资产级判定 · ${esc(a.dir)}</span>`
    + `<span style="color:var(--dim)">报告项，不进 pass/fail（docs/703 / 149 §一）</span></div>`
    + structNote + blocks.join('');
}


if (apiOK) {
  const sel = $('srcsel');
  const fmt = n => n >= 1e6 ? (n/1e6).toFixed(1)+'M' : n >= 1e4 ? (n/1e3).toFixed(1)+'k' : (n??0).toLocaleString();
  // R13-F9：原先同一文件里两份 KIND_TAG、文案还不一样（下拉「轮廓对照读数」/卡片「轮廓对照」）——收成一份
  const KIND_TAG = { overlay: '轮廓对照', intake: '进门体检', misc: '读数' };
  // R13-F2/F3：匹配依据现算——后端已按读数里的 glb/source 路径段判归属，词元猜法删除。
  // 惰性函数：curAsset 在本块执行时可能还没就绪（setAsset 在后面初始化）。
  const srcNoteFor = file => {
    // 认 defect_ 前缀的 basename：读数已从 reports/ 平铺搬到 reports/defect/<资产>/（R13-F2）
    if (!/^defect_/.test((file || '').split('/').pop() || '')) return '';
    if (!curAsset) return '·' + matchNote('no-asset');
    const m = (metas || []).find(x => x.file === file);
    if (!m || !m.asset) return '·' + matchNote('unknown');
    if (m.asset !== curAsset.dir) return '·' + matchNote('foreign');
    // 与 matchAssetDefect 同口径：认读数内部 src 的 stem，别拿 json 文件名猜（198 自相矛盾黄条）
    const mstem = (((m.src_name || m.src || m.glb || m.source || '')).split(/[\\/]/).pop() || '')
      .replace(/\.[^.]+$/, '').toLowerCase();
    return '·' + matchNote(mstem === glbStemOf(curAsset).toLowerCase()
      || jsonStemOf(m.name, 'defect_').toLowerCase() === glbStemOf(curAsset).toLowerCase()
      ? 'exact' : 'older');
  };
  function renderSources() {
    // 163：下拉按「本资产 / 其他资产 / 不可渲染」分组——原先把全库 20 份读数平铺，
    // 其中 14 份是体检/轮廓对照（选了无网格），跟变体页「只列本资产产物」的口径差太远。
    // 只分组不过滤：跨资产对照与深链调试仍要能选到，但第一屏先看到自己的。
    const optFor = m => {
      const tag = m.error ? '⚠ 数据损坏'
        : m.kind && m.kind !== 'defect' ? `〔${KIND_TAG[m.kind] || '读数'}·不可渲染〕`
        : `${m.poses||0}姿态·最坏${m.sev_max??'?'}mm`
          + (m.outfit ? `·${m.outfit}${m.outfit_inferred ? '?' : ''}` : '·归属未登记');
      return `<option value="${esc(m.file)}" ${m.file===DATA?'selected':''}>${esc(m.name)}（${tag}${m.file===DATA ? srcNoteFor(DATA) : ''}）</option>`;
    };
    // 12-04：同资产也按当前服装分组。形变/动作读数不再因为「同资产」就混进判读，
    // 但数据源页是诊断入口，别套项保留在独立分组里，能查、能切，不默认混入。
    const mine = [], other = [], inert = [], otherOutfit = [];
    for (const m of metas) {
      if (m.error || (m.kind && m.kind !== 'defect')) inert.push(m);
      else if (curAsset && m.asset === curAsset.dir) {
        if (curOutfit && m.outfit && m.outfit !== curOutfit) otherOutfit.push(m);
        else mine.push(m);
      } else other.push(m);
    }
    mine.sort((a, b) => (b.mtime || 0) - (a.mtime || 0));
    other.sort((a, b) => String(a.asset || '').localeCompare(String(b.asset || '')) || (b.mtime || 0) - (a.mtime || 0));
    const grp = (label, arr) => arr.length
      ? `<optgroup label="${esc(label)}">${arr.map(optFor).join('')}</optgroup>` : '';
    sel.innerHTML = (DATA ? '' : '<option value="" disabled selected>— 未选数据源 —</option>')
      + grp(`本资产 · ${curOutfit || '全部'} · ${mine.length} 份`, mine)
      + (otherOutfit.length ? grp(`本资产 · 其他服装 · ${otherOutfit.length} 份（不混入本套判读）`, otherOutfit) : '')
      + grp(`其他资产 · ${other.length} 份（参照，勿据此判读本资产）`, other)
      + grp(`不可渲染读数 · ${inert.length} 份（体检/轮廓对照，无网格快照）`, inert);
    // 常驻徽章：当前读数归属 + 匹配档位（指针件精确 / 同资产旧版 / 跨资产），数据源页看全量
    const noteEl = $('srcNote');
    if (noteEl) {
      const note = DATA ? srcNoteFor(DATA).replace(/^·/, '') : '未选读数';
      noteEl.textContent = note;
      noteEl.classList.toggle('warn', !!note && /非指针|跨资产|未知|无/.test(note));
    }
    // 数据源 rail 页：归属/源件/探针/时点全部露出（R13-F2/F5/F8——认错源与读旧数都从这里可查）
    // R38-F32：这里列的是**跨资产/旧线**的读数，色阶必须用每份读数自己的 gate（后端 defect_meta 带出），
    // 拿当前资产的 gate 给别人的读数上色 = 同一屏两种口径（与动作页同一个病，面更大）。
    $('srcGrid').innerHTML = metas.length ? metas.map(m => {
      const td = m.tex_dims;
      const texInfo = td ? ` · 贴图 ${td.w}×${td.h}${td.pow2 ? '' : ' <span class="warn">⚠ 非2的幂</span>'}` : '';
      const kindTag = m.kind && m.kind !== 'defect' ? `<b>[${KIND_TAG[m.kind] || '读数'}]</b> ` : '';
      const meta = m.error ? `<span class="warn">⚠ ${esc(String(m.error).slice(0,80))}</span>`
        : m.kind && m.kind !== 'defect'
          ? `${m.poses||0}姿态 · ${m.kb}KB · <span style="color:var(--dim)">非缺陷导出，点开无网格可渲</span>`
        : `${m.poses||0}姿态 · ${m.uv?fmt(m.uv)+' UV':'无UV'} · ${m.textures||0}贴图${texInfo} · <b style="color:${sevCss(m.sev_max, m.gate_mm || gate)}">${m.sev_max??'?'}mm</b> · ${m.kb}KB`;
      const who = `<span style="color:var(--dim)">归属 ${esc(m.asset || '未知')}${m.outfit ? ` · ${esc(m.outfit)}${m.outfit_inferred ? '（推定）' : ''}` : ''} ｜ 源件 ${esc(m.src_name || '—')}`
        + (m.mode ? ` ｜ 模式 ${esc(m.mode)}` : '')
        + ` ｜ 探针 ${esc(m.probe_name || '无')}${m.skips ? ` <span class="warn">跳过 ${m.skips}</span>` : ''}`
        + ` ｜ ${when(m.mtime)}</span>`;
      return `<div class="irep" style="cursor:pointer" data-f="${esc(m.file)}" data-testid="vw-source-card" data-bad="${m.error?1:0}" data-kind="${m.kind||'defect'}">
        <div class="ih">${kindTag}${esc(m.name)}${m.asset && m.asset === curAsset?.dir ? ' <span style="color:#7bd88f">·本资产</span>' : ''}</div>
        <span style="color:var(--dim)">${meta}</span><br>${who}</div>`;
    }).join('') : '<div class="irep">暂无 defect 数据。先到「进门分析」粘 .glb 路径跑「出 defect 数据」。</div>';
    $('srcGrid').querySelectorAll('.irep').forEach(el => el.onclick = () => {
      if (el.dataset.bad === '1') { el.querySelector('.ih').textContent += '（⚠ 已损坏，加载会失败）'; return; }
      if (el.dataset.kind && el.dataset.kind !== 'defect' && !confirm('这不是缺陷导出（无网格快照），3D 视口会是空白。仍要打开吗？')) return;
      switchData(el.dataset.f, { tab: 'defect' });   // R13-F7：原先整页重载
    });
  }
  renderSources();
  sel.onchange = () => { if (!sel.value) return; switchData(sel.value, { tab: curTab }); };

  // 163：tab 接线搬去 wireDefectTabs()（顶层、只跑一次）。原先它写在 renderDefectOverview 里，
  // 而本函数每次回到概览都会重绘一次 → addEventListener 累积，方向键按一下走 N 格（N=回过几次概览）。

  const out = $('anaout');
  // R13-F9：探针/报告原文一律按行建节点，不再 innerHTML——原文里有尖括号或引号就把后半段当标签吃了
  const show = txt => {
    out.style.display = 'block';
    out.textContent = '';
    for (const l of String(txt).split('\n')) {
      const s = document.createElement('span');
      if (l.startsWith('⚠')) s.className = 'warn';
      s.textContent = l + '\n';
      out.appendChild(s);
    }
  };
  const path = () => $('anapath').value.trim();

  $('btnQuick').onclick = async () => {
    if (!path()) return show('⚠ 先填模型文件绝对路径');
    $('btnQuick').disabled = true; out.classList.add('busy');
    show('分析中…（纯 Python 快速层，≤1 分钟）');
    try {
      const r = await (await fetch('/api/analyze', {method:'POST',
        headers:{'Content-Type':'application/json'}, body: JSON.stringify({path: path()})})).json();
      show(r.error ? '⚠ ' + r.error : r.report);
      if (!r.error) loadIntake();
    } finally { $('btnQuick').disabled = false; out.classList.remove('busy'); }
  };
  $('btnDefect').onclick = async () => {
    if (!path()) return show('⚠ 先填 .glb 绝对路径');
    $('btnDefect').disabled = true; out.classList.add('busy');
    $('btnDefect').textContent = '⏳ 深检中…';
    show('blender 探针跑姿态中…（1-3 分钟，别关页面）');
    try {
      const r = await (await fetch('/api/defect', {method:'POST',
        headers:{'Content-Type':'application/json'}, body: JSON.stringify({path: path()})})).json();
      if (r.error || r.ok === false) {   // blender 崩溃时 log 有 traceback，且绝不能跳转到不存在的 json
        show('⚠ defect 导出失败\n' + (r.log || r.error || ''));
        return;
      }
      // R13-F5：把探针溯源打在结果上——选错骨架/整批 SKIP 时读数会「成功但为空」
      show('✓ 已生成 ' + r.out
        + '\n探针 ' + (r.probe || '无') + (r.probe_how ? `（${r.probe_how}）` : '')
        + ` ｜ 姿态 ${r.poses ?? '?'}/${r.poses_selected ?? '?'} · 跳过 ${r.skips ?? '?'}`
        + ((r.poses === 0 && r.poses_selected)
            ? '\n⚠ 姿态清单非空却一条没跑成：探针骨架与本件骨名对不上（空读数≠无超线）' : '')
        + '\n' + r.log);
      const owner = (stat?.assets || []).find(a => a.files?.glb?.path?.toLowerCase() === path().toLowerCase());
      if (owner && owner.dir !== curAsset?.dir) setAsset(owner.dir, null);
      switchData(r.out, { tab: 'defect', fresh: true });   // fresh=新文件先进数据源
    } finally { $('btnDefect').disabled = false; $('btnDefect').textContent = '出 defect 数据（blender 深检）'; out.classList.remove('busy'); }
  };

  // 动作模式：逐帧超线边 + 骨归因（2026-11-29, docs/505）——动作撕裂在模型上直接看得见
  $('btnAnimDefect').onclick = async () => {
    if (!path()) return show('⚠ 先填 .glb 绝对路径');
    $('btnAnimDefect').disabled = true; out.classList.add('busy');
    $('btnAnimDefect').textContent = '⏳ 逐帧动作中…';
    show('blender 跑逐帧动作形变…（每段动作每帧都算，5-15 分钟，别关页面）');
    // 心跳（156 遗留）：长任务期间用户无从判断「在跑」还是「卡死」，每 30s 刷新耗时
    const t0 = Date.now();
    const hb = setInterval(() => show(`blender 跑逐帧动作形变…（已 ${Math.round((Date.now() - t0) / 60000)} 分 ${Math.round((Date.now() - t0) / 1000) % 60} 秒；5-15 分钟属正常，服务端日记 [serve] subproc 有起止）`), 30000);
    try {
      const r = await (await fetch('/api/defect', {method:'POST',
        headers:{'Content-Type':'application/json'},
        body: JSON.stringify({path: path(), mode: 'anim', step: 2, top_frames: 30, top_edges: 120})})).json();
      if (r.error || r.ok === false) {
        vlog('animdefect', false, r.error || 'ok=false');
        show('⚠ 动作 defect 导出失败\n' + (r.log || r.error || ''));
        return;
      }
      vlog('animdefect.done', true);
      show('✓ 已生成 ' + r.out + (r.asset ? `\n归属 ${r.asset}` : '\n⚠ 归属未知（读数里的源件路径认不出资产目录）') + '\n' + r.log);
      const owner = (stat?.assets || []).find(a => a.files?.glb?.path?.toLowerCase() === path().toLowerCase());
      if (owner && owner.dir !== curAsset?.dir) setAsset(owner.dir, null);
      switchData(r.out, { tab: 'defect', fresh: true });   // fresh=新文件先进数据源
    } catch (e) {
      vlog('animdefect', false, e);
      show('⚠ 请求失败（连接中断或服务重启）：' + e);
    } finally { clearInterval(hb); $('btnAnimDefect').disabled = false; $('btnAnimDefect').textContent = '出动作 defect 数据（逐帧超线边）'; out.classList.remove('busy'); }
  };

  $('btnRefArt').onclick = async () => {
    const p = $('refartpath').value.trim();
    if (!p) return show('⚠ 先粘贴基准立绘绝对路径（.png/.jpg）');
    const dir = curAsset?.dir || $('gasset').value;
    if (!dir || dir.startsWith('—')) return show('⚠ 先在顶栏选择资产（立绘会拷入该资产目录）');
    show(`登记中：${p} → ${dir}/基准立绘/`);
    try {
      const r = await (await fetch('/api/ref-art', { method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dir, path: p }) })).json();
      show(r.error ? '⚠ ' + r.error : `✓ ${r.rel}\n${r.note}`);
      if (r.ok) { $('refartpath').value = ''; await refreshStat(); }   // R13-F7：原先把 force 响应丢掉，
      // stat 是 const 快照 → a.art 永不重渲染，「登记成功但卡片还是没图」只能手动重载才见效
    } catch (e) { show('⚠ 请求失败：' + e); }
  };

  async function loadIntake() {
    // 142/E3 结构化：flags=真风险、neutral=中性说明（白模零UV 等）、asset=归属目录——按资产分组，F7
    // （155 F4）此前是全文唯一无 try 的 await 链：/api/intake 500 时直接抛，
    // btnQuick 路径下连 #astatus 都不报错。
    let items;
    try {
      const r = await fetch('/api/intake');
      if (!r.ok) throw new Error('HTTP ' + r.status);
      items = await r.json();
    } catch (e) {
      vlog('intake', false, e);
      $('intakeGrid').innerHTML = `<div class="guide">approach /api/intake 加载失败：${esc(String(e))}</div>`;
      return;
    }
    const groups = {};
    for (const m of items) (groups[m.asset || '（未归属资产）'] ??= []).push(m);
    const gnames = Object.keys(groups).sort((a, b) =>
      (a === '（未归属资产）') - (b === '（未归属资产）') || a.localeCompare(b, 'zh'));
    $('intakeGrid').innerHTML = gnames.map(g => `
      <div style="grid-column:1/-1; color:#fff; font-size:12px; margin-top:4px">${g}
        <span style="color:var(--dim); font-size:10px">× ${groups[g].length} 份报告</span></div>
      ${groups[g].map(m => `<div class="irep" data-t="${encodeURIComponent(m.text.slice(0, 8000))}">
        <div class="ih">${m.name.replace(/^intake_?/, '').slice(0, 80)}
          ${m.flags?.length ? `<span class="warn">⚠${m.flags.length}</span>` : '<span style="color:#7bd88f">✓</span>'}</div>
        ${(m.flags || []).map(w => `<span class="warn">${w.replace(/</g, '&lt;')}</span>`).join('<br>') || ''}
        ${(m.neutral || []).map(w => `<span style="color:var(--dim)">${w.replace(/</g, '&lt;')}</span>`).join('<br>') || ''}
        ${!m.flags?.length && !m.neutral?.length ? '<span style="color:#7bd88f">无风险</span>' : ''}
      </div>`).join('')}`).join('');
    $('intakeGrid').querySelectorAll('.irep').forEach(el => el.onclick = () => {
      if (!el.classList.contains('open')) { el.classList.add('open'); return; }  // 先展开，再点才全文到输出框
      show(decodeURIComponent(el.dataset.t));
    });
  }
  loadIntake();

  // 194：锐评台账页的筛选控件（纯前端过滤，改筛选不重新取数；「重取台账」才清缓存）
  ['critCat', 'critTier', 'critStatus', 'critAsset', 'critOpen'].forEach(id => {
    const el = $(id); if (el) el.onchange = () => critRender();
  });
  (() => {
    const el = $('critSearch');
    if (!el) return;
    let t = 0;
    el.oninput = () => { clearTimeout(t); t = setTimeout(() => critRender(), 150); };   // R14 同款防抖（IME 组合过程别逐键重排 200 行）
  })();
  const crf = $('critRefresh');
  if (crf) crf.onclick = () => critFetch(true);
  // 196：锐评工作区视图 tab（点击 + roving tabindex 方向键漫游，与 154 §六/形变页同口径）。
  // 746：置灰视图已删；:not([disabled]) 留作将来门控视图的兜底。
  const cViewBtns = () => document.querySelectorAll('.ctabs button:not([disabled])');
  const roveCView = (from, dir) => {
    const bs = [...cViewBtns()];
    if (!bs.length) return;
    const i = bs.indexOf(from);
    const n = bs[(i + dir + bs.length) % bs.length];
    if (n) { n.focus(); setCView(n.dataset.testid.replace('vw-crit-tab-', '')); }
  };
  document.querySelectorAll('.ctabs button').forEach(b => {
    b.onclick = () => { if (!b.disabled) { setCView(b.dataset.testid.replace('vw-crit-tab-', '')); critRender(); syncUrl({}); } };
    b.onkeydown = e => {
      if (b.disabled) return;
      if (e.key === 'ArrowRight') { e.preventDefault(); roveCView(b, 1); }
      else if (e.key === 'ArrowLeft') { e.preventDefault(); roveCView(b, -1); }
      else if (e.key === 'Home') { e.preventDefault(); const bs = cViewBtns(); if (bs[0]) { bs[0].focus(); setCView(bs[0].dataset.testid.replace('vw-crit-tab-', '')); } }
      else if (e.key === 'End') { e.preventDefault(); const bs = cViewBtns(); if (bs.length) { bs[bs.length - 1].focus(); setCView(bs[bs.length - 1].dataset.testid.replace('vw-crit-tab-', '')); } }
    };
  });
  // 销账按钮 = 复制填好的 CLI 命令（界面不写台账，docs/141 红线④）。失败要出声（155 F2）。
  // 事件委托到队列容器：critRender 每次重建 tbody，不挂逐行监听。
  const qv = $('cViewQueue');
  if (qv) qv.addEventListener('click', async e => {
    const btn = e.target.closest('.settle-btn');
    if (!btn) return;
    const cmd = btn.dataset.cmd || btn.getAttribute('title') || '';
    try { await navigator.clipboard.writeText(cmd); toast('销账命令已复制（界面不写台账，请在终端执行）'); }
    catch (err) {
      const ta = document.createElement('textarea'); ta.value = cmd;
      document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove();
      toast('销账命令已复制（界面不写台账，请在终端执行）');
      vlog('crit-settle', false, err);
    }
  });
  // 对账结果挂到 window（与 __dTabAudit 同口径，走查脚本/人工一句话读到，不弹窗打扰）
  window.__cTabAudit = auditCritTabs();

  /* ---- 资产总览 pane（status.json 机读直出）+ topbar 徽章/选择器 + 抽屉 + 底栏 ----
     R13-F7：这块原先是「一次性渲染」——stat 是 const 快照，写完数据只能整页 reload。
     现在 renderOverview() 可重入：登记立绘 / 新建资产 / ⟳ 之后就地重画。 */
  const ag = $('assetGrid');
  const findAsset = dir => (stat?.assets || []).find(a => a.dir === dir);
  const shrink = s => { s = s.replace('千恋万花-', '').replace('永不枯萎的世界与终焉之花-', '');
    return s.length > 12 ? s.slice(0, 7) + '…' + s.slice(-4) : s; };

  function paintBottomBar() {
    if (!curAsset) return;
    const acts = curAsset.actions || [];
    curNext = acts[0] || '';
    $('bbAsset').textContent = `当前资产：${curAsset.dir} · S${curAsset.pointer ?? '—'} · ${curAsset.status}`;
    $('bbNext').textContent = curNext ||
      (acts.length ? '' : (curAsset.status || '').startsWith('PASS') ? '（PASS：无待办命令）' : '（无 actions）');
    $('bbNext').dataset.more = acts.length > 1 ? `+${acts.length - 1} 条` : '';
  }

  function renderOverview() {
    if (!stat || !stat.assets) {
      $('astatus').textContent = (stat && stat.error) || 'status 数据不可用（裸 http.server 无 /api）';
      _svcMeta = ''; paintStamp(null);
      return;
    }
    // 服务版本露出（R13-F10）：status/viewer 全量进 _svcMeta，由 paintStamp 挂到 badge 的 title
    const v = stat.viewer;
    _svcMeta = 'status @ ' + String(stat.generated).slice(5, 19)
      + (v ? ` ｜ viewer ${v.sha} @ ${when(v.started)}` : '');
    paintStamp(null);   // 概览页无页级缓存读数，badge 露 status 时刻
    // 黄红报警的**分类计数**：光给「黄 39」没人知道去哪看，code tally 指到 CLI/卡片明细
    const tally = {};
    for (const a of stat.assets) for (const f of a.flags || [])
      if (f.level !== 'red') tally[f.code] = (tally[f.code] || 0) + 1;
    const tallyTxt = Object.entries(tally).filter(([k]) => k !== '__red')
      .sort((x, y) => y[1] - x[1]).map(([k, n]) => `${k}×${n}`).join(' ');
    $('astatus').innerHTML =
      `${stat.assets.length} 资产 ｜ 红 ${stat.red?.length ?? stat.red ?? 0} 黄 ${stat.yellow?.length ?? stat.yellow ?? 0}` +
      (tallyTxt ? ` <span style="color:var(--dim);font-size:11px">（${esc(tallyTxt)}，明细见卡片报警条 / run.py status）</span>` : '') +
      ` ｜ status.json ${esc(stat.generated)}` +
      (v && v.sha !== undefined ? ` ｜ 服务 ${esc(v.sha)}` : '') +
      // 后端 docs/156 B3 已发 status_stale，此前没人读它：刷新失败时页面看着像刚刷过
      (stat.status_stale ? '<br><span class="warn">⚠ 本轮 status 刷新失败/超时，下面全是旧读数（手动跑 python _rigcheck\\run.py status 看原因）</span>' : '') +
      ((stat.md_dangling || []).length
        ? `<br><span class="warn">⚠ 文档悬空引用 ${stat.md_dangling.length} 处（run.py status 可看明细）</span>` : '');
    const cardOf = a => {
      const st = (a.status || 'MISSING').toUpperCase();
      const glb = a.files?.glb?.exists ? `GLB ${a.files.glb.mb}MB` : 'GLB 缺';
      const meta = `${a.tri ? a.tri.toLocaleString()+' tri' : ''}${a.joints ? ' · '+a.joints+' joints' : ''}\n${glb}${a.known_limits_n ? ' · known_limits ' + a.known_limits_n : ''}`;
      const acts = (a.actions || []).join('\n');
      // 「缺陷定位」只认同资产的 defect 读数（R13-F3），overlay/体检读数不进
      const hit = matchAssetDefect(a, 'defect_');
      const tok = (a.asset_id || '').split('_')[0];      // congyu_tripo → congyu
      const shot = (stat.shots_dirs || []).find(s => s.includes(tok) || s.includes((a.dir || '').split('-').pop()));
      // 富化字段（deform_summary/anim_summary/known_limits/reasons/versions）自 2026-11-30
      // 起由 status_scan 直接写进 status.json（R13-F6 单一真源），viewer 不再二次注入
      const ds = a.deform_summary;
      // R12-F4 + R13-F6：mm 与超线边数成对读——只给峰值会被单点最大值骗
      const gateTag = ds ? ` / gate <b>${a.gate_mm ?? '?'}</b>mm` : '';
      // 180：真值（manifest 固化的 over_total）优先；存量没重跑 manifest 时退「最坏5姿态合计」并标明，不冒充总数
      const ov = deformOver(ds);
      const overTag = ov ? ` · 超线边 <b>${ov.n.toLocaleString()}</b>${ov.total ? '' : '<span class="warn">（最坏5姿态合计·未固化真值）</span>'}` : '';
      // 12-01 同族修正：「形变最坏」用 peak_*（all_poses 按 max_mm 取），不是 worst[0]（按超线边
      // 排序截断的首条）——两者在 8 件里有 7 件不同，芳乃差 2.15 倍且归因骨都不一样。
      const pk = deformPeak(ds);
      const olp = overLinePoses(ds);
      const peakTag = pk ? ` · 峰值 <b>${esc(pk.bone)}</b> <b>${pk.mm}</b>mm`
        + (pk.full ? '' : '<span class="warn" title="asset.json 没固化 peak_mm，退回 worst[0]">（未取全量）</span>') : '';
      const edgeTag = (pk && ds.worst_mm != null && Math.abs(ds.worst_mm - pk.mm) > 0.005)
        ? ` · 撕边最多 ${esc(ds.worst_bone)} <span title="worst[0]：按超线边数排序的首条，不是峰值">${ds.worst_mm}mm</span>` : '';
      const olpTag = olp ? ` · 超线姿态 <b>${olp.n}</b>/${olp.m}<span style="color:var(--dim)">（${olp.pct}%）</span>` : '';
      const dsum = ds ? `<div class="dsum">形变 <b>${ds.poses_run}</b> 跑${peakTag}${edgeTag}${overTag}${olpTag}${gateTag}${pk && a.gate_mm ? `（${pk.mm > a.gate_mm ? '⌈' : '✓'}${(pk.mm / a.gate_mm).toFixed(1)}× gate）` : ''}</div>` : '';
      // 报警进卡片（12-01）：flags 决定 run.py status 的退出码，原先只到 CLI，
      // 卡片却一脸干净地显示冻结读数——「该说不说」的显示缺口。
      const aflags = [...flagsBy(a, 'red'), ...flagsBy(a, 'yellow')];
      const flagTags = aflags.length ? `<div class="aflags" data-testid="vw-asset-flag-row" role="list">`
        + aflags.map(f => `<span role="listitem" class="flag ${f.level}" title="${esc(f.msg)}">`
          + `${f.level === 'red' ? '■' : '▲'} ${esc(f.code)}<span class="fl-dim">${esc((f.msg || '').slice(0, 42))}…</span></span>`).join('')
        + `</div>` : '';
      const anim = a.anim_summary || {};
      const spark = Object.keys(anim).length ? `<div class="spark">${Object.values(anim)
          .map(x => `<i style="height:${Math.max(8, Math.round(x.max_mm / (a.gate_mm || gate) * 10))}px" title="最坏帧 ${esc(x.worst_frame)} · ${x.max_mm}mm · ${x.frames_sampled ?? x.frames}采样帧${x.edges_over_gate != null ? ` · 跨帧超线边 ${x.edges_over_gate}` : ''}"></i>`).join('')}
        </div><div class="spark-l">动作超标概览（柱高=max_mm/gate，本件 gate ${a.gate_mm ?? '—'}mm）· 最坏 <b>${(() => { const vs = Object.values(anim).map(x => x.max_mm).filter(v => typeof v === 'number'); return vs.length ? Math.max(...vs).toFixed(1) + 'mm' : '—'; })()}</b></div>` : '';
      const vers = (a.versions || []).map(x =>
        `<div>S${x.stage} ${esc(x.name)}${x.referenced ? ' <span style="color:#7bd88f">在链</span>' : ''}</div>`).join('');
      const det = (a.known_limits?.length || a.reasons?.length || vers) ? `<details>
        <summary>体检详情（known_limits / 超标原因 / 版本链）</summary>
        ${(a.reasons||[]).map(r => `<div class="lim" style="color:#ffb347">${esc(r)}</div>`).join('')}
        ${(a.known_limits||[]).map(l => `<div class="lim">${esc(l)}</div>`).join('')}
        ${vers ? `<div style="color:var(--dim); margin-top:4px">版本链</div>${vers}` : ''}
      </details>` : '';
      return `<div class="acard" data-dir="${esc(a.dir)}" data-testid="vw-asset-card">
        <h3>${esc(a.dir)}</h3>
        <span class="st ${st}">${({PASS:'● 通过',PASS_WITH_LIMITS:'▲ 超标',BLOCKED:'■ 阻断',FAIL:'■ 失败',MISSING:'○ 缺文件'})[st] || st}</span>
        <span style="color:var(--dim);font-size:11px;">指针 S${a.pointer ?? '—'}</span>
        <div class="meta">${esc(meta)}</div>
        ${flagTags}
        ${dsum}${spark}
        ${acts ? `<div class="next">${esc(acts)}</div>` : ''}
        ${det}
        <div class="abtns">
          ${hit.meta ? `<button class="chipbtn" data-d="${esc(hit.meta.file)}" data-dir="${esc(a.dir)}" title="${esc(matchNote(hit.how))}">缺陷定位</button>` : ''}
          ${a.files?.glb?.exists ? `<button class="chipbtn" data-p="${esc(a.files.glb.path)}">进门分析</button>` : ''}
          <button class="chipbtn" data-refimg="${esc(a.dir)}">▣ 参考图页</button>
        </div>
        ${renderOf(a, RENDER_ROLE.cover)
          ? `<img class="art" src="${encodeURI(renderOf(a, RENDER_ROLE.cover).url)}" style="display:block; object-fit:contain; height:120px; background:#0b0d10; cursor:pointer"
               title="3D 分色正面（封面主图 · 单一事实源 renders.cover）· 点开变体页"
               data-variant="${esc(a.dir)}"
               onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'ph',textContent:'分色图文件丢失'}))">`
          : a.art
          ? `<img class="art" src="${a.art}" style="display:block; object-fit:contain; height:120px; background:#0b0d10; cursor:pointer"
               title="${a.art_reg ? '基准立绘（已登记 refs.character_art）' : '三视图目录启发式找到的立绘（未登记，可在「进门分析」登记）'} · 点开参考图页"
               data-refimg="${esc(a.dir)}"
               onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'ph',textContent:'立绘文件丢失'}))">`
          : shot ? `<img src="/_rigcheck/reports/${shot}/${shot.replace(/^shots_/, '')}_grid.png" title="模型三视图渲图（该资产未登记基准立绘）" onerror="this.style.display='none'" onload="this.style.display='block'">`
          : '<div class="ph">无立绘</div>'}
      </div>`;
    };
    ag.innerHTML = stat.assets.map(cardOf).join('');
    // 卡片按钮走事件绑定（R13-F9：内联 onclick + 拼路径转义是两套坑，data-* 一份就够）
    ag.querySelectorAll('[data-p]').forEach(b => b.onclick = () => postPath(b));
    ag.querySelectorAll('[data-refimg]').forEach(b => b.onclick = () => openRefImg(b.dataset.refimg));
    ag.querySelectorAll('[data-variant]').forEach(b => b.onclick = () => {
      setAsset(b.dataset.variant, 'reload');
      showPane('variant');
    });
    ag.querySelectorAll('[data-d]').forEach(b => b.onclick = e => {
      e.stopPropagation();
      gotoDefect(b.dataset.d, b.dataset.dir);
    });
    ag.querySelectorAll('.acard').forEach(c => c.onclick = () => setAsset(c.dataset.dir, null));
    // 右栏抽屉：缩略图网格，点选 = 选中资产（底栏/全局选择器联动；有 defect 数据则载入）
    $('drawerGrid').innerHTML = stat.assets.map(a => {
      const tok = (a.asset_id || '').split('_')[0];
      const shot = (stat.shots_dirs || []).find(s => s.includes(tok) || s.includes((a.dir || '').split('-').pop()));
      return `<div class="ditem" data-dir="${esc(a.dir)}" data-testid="vw-drawer-item" title="${esc(a.dir)}（S${a.pointer ?? '—'}·${esc(a.status)}）">
        ${shot ? `<img src="/_rigcheck/reports/${shot}/${shot.replace(/^shots_/, '')}_grid.png" alt="" onerror="this.remove()" onload="this.style.display='block'">` : '<div class="ph">无图</div>'}
        <div><div class="dname">${esc(a.dir)}</div><div class="dmeta">${statusLabel(a.status)} · ${a.tri ? a.tri.toLocaleString() + ' tri' : '面数未知'}</div></div>
        <div class="dstage">S${a.pointer ?? '—'}</div></div>`;
    }).join('');
    // 全局资产选择器
    // 198：资产下拉只显示资产名——S4/状态由顶栏徽章单点承载，别在下拉、徽章、底栏各写一遍
    $('gasset').innerHTML = '<option>— 选择资产 —</option>' +
      stat.assets.map(a => `<option value="${esc(a.dir)}">${esc(a.dir)}</option>`).join('');
    $('drawerGrid').querySelectorAll('.ditem').forEach(d =>
      d.onclick = () => {
        setAsset(d.dataset.dir, 'defect');
        setDrawer(false);   // 选中资产后收起面板，不再借 btnDrawer.click() 误切回资产库 tab
      });
    if (curAsset) curAsset = findAsset(curAsset.dir) || curAsset;
    document.querySelectorAll('.ditem').forEach(d => d.classList.toggle('sel', d.dataset.dir === curAsset?.dir));
    document.querySelectorAll('.acard').forEach(c => c.classList.toggle('sel', c.dataset.dir === curAsset?.dir));
    paintBottomBar(); renderStepper(); applyGating(); renderPageHeader();
    const search = $('drawerSearch');
    if (search && !search.dataset.bound) {
      search.dataset.bound = '1';
      // R14：150ms 防抖——逐键全量扫 .ditem 在 IME 组合过程里尤其浪费
      let _sq = 0;
      search.oninput = () => {
        clearTimeout(_sq);
        _sq = setTimeout(() => {
          const q = search.value.trim().toLowerCase();
          $('drawerGrid').querySelectorAll('.ditem').forEach(d => {
            d.style.display = d.textContent.toLowerCase().includes(q) ? '' : 'none';
          });
        }, 150);
      };
    }
  }

  setAsset = (dir, jump) => {
    curAsset = findAsset(dir);
    if (!curAsset) return;
    // 次级维度（159）：换资产复位到该资产的第一套服装 / 第一生成源（深链参数优先）。
    // 12-04：服装初值必须落在**有可见生成源**的那套上——asset.json 的 files.primary_outfit
    // 可能是历史死值（丛雨=常服，但 5 个 generation 全是和服/居家服/校服/神刀服），
    // 直接取 outfits[0] → visibleGens() 空 → curGen=null → renderVariant 把全库 19 卡铺出来。
    // 首次初始化读冻结深链 Q_INIT（见模块顶）：syncUrl 在首屏渲染期会重建 q，
    // 原始 ?outfit=/?gen= 已丢，读 q 会让 S3.5 卡默认落点顶掉显式深链。
    // 首次之后读 q——用户手动切换/换资产要按当前 URL 走，不能被初始深链钉死。
    const _srcQ = _setAssetFirstCall ? Q_INIT : q;
    _setAssetFirstCall = false;
    const oStmt = _srcQ.get('outfit'), gStmt = _srcQ.get('gen');
    const allOutfits = curAsset.outfits || [];
    const pickOutfit = allOutfits.some(o => o.name === oStmt) ? oStmt : null;
    // 12-04：无深链时优先落 S3.5 卡登记的服装（status_scan 已按 outfits 校验后带出 s35_outfit）。
    // 卡是贴图观感归属的权威；默认落错服装会让 S3.5 tab 永远只剩一句「切到 X」，12 项登记全看不到。
    // 前端再校验一次合法性与可见生成源——手写卡的死值不能复现常服那个坑（curGen=null → 全铺）。
    const s35Name = curAsset.s35_outfit;
    const s35Pick = !pickOutfit && s35Name
      && allOutfits.some(o => o.name === s35Name)
      && visibleGensFor(curAsset, s35Name).length ? s35Name : null;
    curOutfit = pickOutfit || s35Pick
      || allOutfits.find(o => visibleGensFor(curAsset, o.name).length)?.name
      || allOutfits[0]?.name || null;
    // docs/713：深链的 gen 必须在该服装可见源里；否则回退到第一个可见源。
    const vg = visibleGens();
    curGen = vg.some(g => g.name === gStmt) ? gStmt : (vg[0]?.name || null);
    _vActiveObj = null;   // 换资产清 3D 直显缓存，防止旧资产 obj 名 + 新 dir 重开（串数据，R28 实测）
    _vPicked = null;      // 射线拾取件下标是「当前 D.parts 的位置语义」，换资产必失效——留着会把旧下标套到新件的判据上
    paintBottomBar();
    $('gasset').value = dir;
    document.querySelectorAll('.ditem').forEach(d => d.classList.toggle('sel', d.dataset.dir === dir));
    document.querySelectorAll('.acard').forEach(c => c.classList.toggle('sel', c.dataset.dir === dir));
    renderStepper(); applyGating(); renderPageHeader();
    renderSources();
    const hit = matchAssetDefect(curAsset, 'defect_');
    if (jump === 'defect') {
      if (hit.meta && hit.meta.file !== DATA)
        switchData(hit.meta.file, { tab: 'defect' });
      else {
        showPane('defect');
        renderStats();
      }
    } else {
      TABFN[curTab]?.();
    }
    if (jump === 'reload') {
      // 换资产不换读数：gate 口径跟着资产走 → 热力色/比值/姿态列表都要按新 gate 重铺（R13-F4/F7）
      recomputeGate(); applyData(); renderStats(); syncUrl({ dir });
    }
    // 换资产无论哪条分支都要刷快照（208）：jump='defect' 走 switchData 内部已 emit，这里再刷一次无害；
    // jump=null/reload 分支此前完全不刷 → 脚本读 window.__viewerState 拿到的是上一个资产的归属。
    emitStateHook();
  };
  $('gasset').onchange = e => setAsset(e.target.value, 'reload');
  bindDimPicker();   // 次级维度选择器（159）：服装/生成源切换
  // URL 带 asset 参数（刷新/跳转后恢复底栏上下文）；tab 参数恢复阶段轴位置（138 教训：切页不丢状态）
  renderOverview();
  const preDir = q.get('asset');
  // 深链只带 asset+tab=defect（没有 ?data=）时，等价于点了一次「形变」rail：自动挑本资产匹配到的读数
  if (preDir && findAsset(preDir)) setAsset(preDir,
    !DATA && q.get('tab') === 'defect' ? 'defect' : null);
  const startTab = startTabFromUrl() || 'overview';
  if (PANESET.includes(startTab)) {
    showPane(startTab);
    if (startTab === 'ledger') ledTab(['assets', 'intake', 'src', 'crit', 'help'].includes(q.get('sec'))
      ? q.get('sec') : ledSec);   // 194：?tab=ledger&sec=crit 深链直达锐评台账
    else if (startTab === 'defect') renderStats();
    else TABFN[startTab]?.();
    // 161/162：深链 ?vtab=3d/quad/data/parts（含旧 ?tab=part）必须同步整套 UI 状态：
    // 只设 vTab 变量不够 —— tab 高亮、view hidden、视口借还都由 setVariantTab 统一管。
    // quadOn 在模块末尾才用 let 声明，启动同步阶段直接调会踩 TDZ；延到脚本跑完再切。
    if (startTab === 'variant' && vTab !== 'overview') {
      const target = vTab;
      setTimeout(() => setVariantTab(target), 0);
    }
  }
  gotoDefect = (f, dir) => {
    if (dir && findAsset(dir)) setAsset(dir, null);
    return switchData(f, { tab: 'defect' });
  };
  // 立绘缩略图点击 → 进该角色的参考图页（设计意图整页视图），不换 3D 数据
  openRefImg = (dir) => {
    if (findAsset(dir)) setAsset(dir, null);
    showPane('refimg');
    renderRefImg();
  };
  $('btnDrawer').onclick = () => togglePanel();
  $('drawerToggle').onclick = () => setDrawer(false);
  $('btnCopy').onclick = async () => {
    if (!curNext) { toast('该资产暂无下一步命令'); return; }
    try { await navigator.clipboard.writeText(curNext); }
    catch { const ta = document.createElement('textarea'); ta.value = curNext;
      document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove(); }
    toast('下一步命令已复制');
  };
  postPath = btn => {
    showPane('ledger'); ledTab('intake');   // 进门分析并入台账
    $('anapath').value = btn.dataset.p;
    $('btnQuick').click();
  };

  // ⟳ = 重取 status + datasources + intake、清前端缓存、就地重画（R13-F7/F8：
  // 原先 const stat 不能改写，只能 location.reload() 把整个 THREE 场景和数 MB json 重来一遍）
  async function refreshStat() {
    $('btnRailRefresh').disabled = true;
    $('btnRailRefresh').textContent = '⟳…';
    try {
      stat = await (await fetch('/api/status?force=1')).json();
      await metasFresh();
      clearCaches();
      // 统一刷新出口：clearCaches 只清前端 fetch 缓存表，critData 是模块私有内存态，
      // 不清它 → critRender 见 critData 还在就直接用旧对象，⟳ 在锐评页点了没反应。
      // 与 renderUVPane 的「R14 失败响应不进缓存」同一条纪律：内存态必须跟缓存一起失效。
      if (ledSec === 'crit' || curTab === 'ledger') { critData = null; critBusy = false; }
      const g0 = gate;
      recomputeGate();
      renderSources(); renderOverview(); loadIntake();
      if (g0 !== gate) applyData();   // 只有阈值真变了才重铺热力色/姿态列表（省一次数 MB 重建）
      renderStats();
      if (curTab !== 'defect') TABFN[curTab]?.();
      // TABFN 没有 ledger 项：台账页（含锐评子页）此前完全不在 ⟳ 的重画范围里。
      if (curTab === 'ledger' && ledSec === 'crit') await critFetch(true);
      // 任何刷新出口都要刷新结构化快照——脚本读 window.__viewerState 才不会拿到刷新前的旧资产/旧 gate。
      emitState();
    } catch (e) {
      $('astatus').textContent = '⚠ 刷新失败：' + e;
    } finally {
      $('btnRailRefresh').disabled = false;
      $('btnRailRefresh').textContent = '⟳';
    }
  }
  $('btnRailRefresh').onclick = refreshStat;
  // F10：抽屉「＋新建」表单 → POST /api/new-asset → 直跳素材页
  const newForm = $('newForm');
  $('btnNew').onclick = () => {
    const open = newForm.style.display !== 'block';
    newForm.style.display = open ? 'block' : '';
    // 12-04：素材页表单在参考图下方，展开后把焦点与视图带到首个字段（读屏与滚动双收益）
    if (open) $('newName')?.focus();
  };
  $('btnNewCancel').onclick = () => { newForm.style.display = ''; $('newMsg').textContent = '按 new_asset.py 在仓库根建：参考图槽位 + obj原始模型 + 绑定成品 + .work + 说明.md(S0)。计划字段回填进说明.md。不建 asset.json。'; };
  $('btnNewGo').onclick = async () => {
    const name = $('newName').value.trim(), series = $('newSeries').value.trim(), outfit = $('newOutfit').value.trim();
    const target = $('newTarget') ? $('newTarget').value.trim() : '';
    const format = $('newFormat') ? $('newFormat').value.trim() : '';
    const multi = $('newMulti') ? $('newMulti').checked : false;
    const plan = $('newPlan') ? $('newPlan').value.trim() : '';
    if (!name) return $('newMsg').textContent = '⚠ 目录名必填（<系列>-<角色>）';
    $('newMsg').textContent = '建目录中（new_asset.py + run.py status）…';
    const r = await fetch('/api/new-asset', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, series, outfit, target, format, multi, plan }) }).then(x => x.json()).catch(e => ({ error: String(e) }));
    if (r.error || !r.ok) return $('newMsg').textContent = '⚠ ' + (r.log || r.error || '创建失败');
    $('newMsg').textContent = '✓ 已建 ' + r.dir + '\n直跳素材页…';
    newForm.style.display = '';
    // /api/new-asset 里后端已经跑过 run.py status，这里只需带 asset 导航；
    // 原先 force 拉一次 status 再 location.reload()——导航本身就会重载，两句是竞态（R13-F7）
    setAsset(r.dir, null);
    showPane('refimg');
    syncUrl({ dir: r.dir, tab: 'refimg' });
  };
  refreshStatHook = refreshStat;
  renderSourcesHook = renderSources;
} else {
  $('astatus').textContent = '裸 http.server 模式：仅缺陷定位可用；正式启动请用 python _rigcheck\\run.py serve';
}

/* ---------- 无障碍：键盘、焦点、ARIA 状态（154）——面板/抽屉域 → js/ui.js（拆分第五批）。
   deps 注入：$（本文件选择器）、escapeTail（Escape 关抽屉后对 $tip 兜底关闭，$tip 是本文件状态）。
   工厂调用即执行「抽屉默认收起」，与原内联顺序一致。203：检查器 tab 已删，无 selectPanel。 ---------- */
const ui = createUi({ $, escapeTail: e => {
    const t = $('tip');
    if (t && t.style.display === 'block') { t.style.display = 'none'; e.preventDefault(); }
  } });
const { setDrawer, openPanel, togglePanel, focusablesIn } = ui;

// 阶段轴方向键：上下/左右在页之间移动，Home/End 到首尾
$('rail').addEventListener('keydown', e => {
  if (!['ArrowDown', 'ArrowRight', 'ArrowUp', 'ArrowLeft', 'Home', 'End'].includes(e.key)) return;
  const btns = [...$('rail').querySelectorAll('button[data-tab]')];
  const i = btns.indexOf(document.activeElement);
  if (i < 0) return;
  e.preventDefault();
  let j = i;
  if (e.key === 'ArrowDown' || e.key === 'ArrowRight') j = (i + 1) % btns.length;
  else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') j = (i - 1 + btns.length) % btns.length;
  else if (e.key === 'Home') j = 0;
  else if (e.key === 'End') j = btns.length - 1;
  btns[j].focus();
});

// 姿态列表（listbox）方向键：上下换选中项，Home/End 到首尾
$('list').addEventListener('keydown', e => {
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return;
  const items = [...$('list').children];
  const i = items.indexOf(document.activeElement);
  if (i < 0) return;
  e.preventDefault();
  let j = i;
  if (e.key === 'ArrowDown') j = Math.min(i + 1, items.length - 1);
  else if (e.key === 'ArrowUp') j = Math.max(i - 1, 0);
  else if (e.key === 'Home') j = 0;
  else if (e.key === 'End') j = items.length - 1;
  items[j].focus();
  selectPose(j);
});

// 变体页 tablist 方向键：←→在 5 个视图 tab 间漫游（154 §六：role=tab 按 APG 要支持方向键）
// roving tabindex：只有选中 tab tabindex=0，焦点进 tablist 即落在当前 tab 上
(function vtabKeys() {
  const tl = $('vTabs');   // 164：只管变体页（形变页 #dTabs 走自己的 dTabKeys）
  if (!tl) return;
  tl.addEventListener('keydown', e => {
    // 门控禁用的 tab 不参与漫游（disabled 按钮 focus 不到，跳过免得方向键卡死）
    const ids = V_TAB_SPECS.filter(s => !$(s.id)?.disabled).map(s => s.id);
    const btns = ids.map(id => $(id)).filter(Boolean);
    if (!btns.length) return;
    const i = btns.indexOf(document.activeElement);
    if (i < 0) return;
    let j = i;
    if (e.key === 'ArrowRight') j = (i + 1) % btns.length;
    else if (e.key === 'ArrowLeft') j = (i - 1 + btns.length) % btns.length;
    else if (e.key === 'Home') j = 0;
    else if (e.key === 'End') j = btns.length - 1;
    else return;
    e.preventDefault();
    const b = btns[j];
    b.focus();
    if (b.getAttribute('aria-selected') !== 'true') b.click();   // 触发 setVariantTab → roving tabindex 同步
  });
})();

/* ---------- 调色：mm/gate 比值 → 颜色（对数标尺，1×黄 8×紫）。STOPS → js/configs.js（拆分第四批） ---------- */
function sevColor(mm) {
  const r = Math.max(1, mm / gate);
  const t = Math.min(1, Math.log2(r) / 3);
  for (let i = 1; i < STOPS.length; i++) {
    const [r0, c0] = STOPS[i - 1], [r1, c1] = STOPS[i];
    const t1 = Math.min(1, Math.log2(r1) / 3);
    if (t <= t1) {
      const f = (t - Math.log2(r0) / 3) / (t1 - Math.log2(r0) / 3);
      const a = new THREE.Color(c0), b = new THREE.Color(c1);
      return a.lerp(b, f);
    }
  }
  return new THREE.Color(STOPS.at(-1)[1]);
}

function recomputeGate() {
  const a = gateAsset();
  // 166：读数自带 gate 优先——页面上所有 ×gate 比率除的是这份读数自己的边增量，
  // 分母必须同源。资产优先时，数据源里「其他资产」那几份会拿 A 的身高去除 B 的数，错得看不出来。
  gate = D.gate_mm || a?.gate_mm || 9;
  gateSrc = D.gate_mm ? '当前 defect json' : (a?.gate_mm ? '资产指针件' : '缺省');
}

/* 统一释放：几何 + 逐次新建的材质。matClay/matHeat 是模块级常驻材质（换读数复用），
   不能跟着数据对象一起销毁——否则下一次 applyData 拿到的是已释放材质（160 P7）。 */
function disposeObj(o) {
  if (!o) return;
  o.geometry?.dispose();
  const mats = Array.isArray(o.material) ? o.material : (o.material ? [o.material] : []);
  for (const m of mats) {
    if (m === matClay || m === matHeat) continue;
    m.map?.dispose();
    m.dispose?.();
  }
}

function dropDataObjects() {
  for (const o of [mesh, wire, posed, defLines, seamLines, seamPoints]) {
    if (!o) continue;
    scene.remove(o);
    disposeObj(o);
  }
  mesh = wire = posed = defLines = seamLines = seamPoints = null;
  posedAttr = null;
  susAttr = flagsAttr = bandAttr = null;
}

/* ---------- 叠加层构建（超线边 / 接缝）---------- */
function rebuildOverlay() {
  for (const l of [defLines, seamLines, seamPoints]) if (l) { scene.remove(l); disposeObj(l); }
  defLines = seamLines = seamPoints = null;
  if (!linePosArr || !allRecords.length) { current = []; return; }
  const selAll = $('tAll').checked;
  const pick = selAll ? allRecords : allRecords.filter(r => r.pose === D.poses[selPose]);
  current = pick;
  const mk = (recs, colorFn) => {
    if (!recs.length) return null;
    const p = new Float32Array(recs.length * 6), c = new Float32Array(recs.length * 6);
    recs.forEach((r, i) => {
      // 端点位置取 linePosArr（变形层开时跟随快照，顶点序与 rest 同源，索引通用）
      for (let k = 0; k < 3; k++) {
        p[i * 6 + k] = linePosArr[r.a * 3 + k]; p[i * 6 + 3 + k] = linePosArr[r.b * 3 + k];
      }
      const col = colorFn(r);
      c.set([col.r, col.g, col.b], i * 6); c.set([col.r, col.g, col.b], i * 6 + 3);
    });
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(p, 3));
    g.setAttribute('color', new THREE.BufferAttribute(c, 3));
    return new THREE.LineSegments(g, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: .95 }));
  };
  // 154：跨件接缝画成点——原先两种接缝都是实线、只差一个相近的暖色，
  // 色觉障碍或低对比屏幕下分不出「可见裂口」与「可能被盖住的错位」。形状是冗余编码。
  const mkPts = (recs, colorFn) => {
    if (!recs.length) return null;
    const p = new Float32Array(recs.length * 6), c = new Float32Array(recs.length * 6);
    recs.forEach((r, i) => {
      for (let k = 0; k < 3; k++) {
        p[i * 6 + k] = linePosArr[r.a * 3 + k]; p[i * 6 + 3 + k] = linePosArr[r.b * 3 + k];
      }
      const col = colorFn(r);
      c.set([col.r, col.g, col.b], i * 6); c.set([col.r, col.g, col.b], i * 6 + 3);
    });
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(p, 3));
    g.setAttribute('color', new THREE.BufferAttribute(c, 3));
    return new THREE.Points(g, new THREE.PointsMaterial({ size: 4, sizeAttenuation: false,
      vertexColors: true, transparent: true, opacity: .95 }));
  };
  defLines = mk(pick.filter(r => r.type === 'deform'), r => sevColor(r.mm));
  const seams = pick.filter(r => r.type === 'seam');
  seamLines = mk(seams.filter(r => r.same),
    r => new THREE.Color(0xff5d5d).multiplyScalar(r.mm > gate ? 1 : .45));
  seamPoints = mkPts(seams.filter(r => !r.same),
    r => new THREE.Color(0xffa63f).multiplyScalar(r.mm > gate ? 1 : .45));
  // 开关要真的管住图层：原先只重建成什么样、从不读 tDef/tSeam，取消勾选仍全画（__V.counts 的 visible 恒 true）
  if (defLines) { defLines.visible = $('tDef').checked; scene.add(defLines); }
  if (seamLines) { seamLines.visible = $('tSeam').checked; scene.add(seamLines); }
  if (seamPoints) { seamPoints.visible = $('tSeam').checked; scene.add(seamPoints); }
}

function setPosed(i) {
  if (posedGeo && posedAttr && i >= 0 && i < D.poses.length && D.poses[i].posed_positions) {
    // R14：每个姿态的摊平只做一次（挂在姿态对象上，随读数生命周期存亡）；
    // 之后选姿态 = 拷进 posedAttr 专用缓冲 + needsUpdate，不再新建 BufferAttribute，
    // 也绝不写 posAttr（那是 mesh/wire 共享的 rest 缓冲，写穿即污染全场景几何）。
    let pa = D.poses[i]._posedF32;
    if (!pa) pa = D.poses[i]._posedF32 = new Float32Array(D.poses[i].posed_positions.flat());
    posedAttr.array.set(pa);
    posedAttr.needsUpdate = true;
    if (posedGeo.getAttribute('position') !== posedAttr) posedGeo.setAttribute('position', posedAttr);
    linePosArr = posedAttr.array;
    posedSrc = i;
  } else {
    if (posedGeo && posAttr) posedGeo.setAttribute('position', posAttr);
    linePosArr = pos;
    posedSrc = -1;
  }
}

function applySurface() {
  if (!mesh) return;
  // P1 面积预算：这份读数只有一种有意义的着色（壳面积份额），不让 vMode/dmode 插手——
  // 两个着色状态机都作用于形变/OBJ 白模，套到面积图上只会让人以为颜色是别的判据。
  if (whiteStageActive() && D.generated_kind === 'area3d' && area3dAttr) {
    geo.setAttribute('color', area3dAttr);
    mesh.material = matHeat;
    return;
  }
  // 162：白模单版页走独立 vMode 单选，和形变页 t* 完全解耦。
  // 旧代码两个开关都勾时 sus 静默覆盖 comp，UI 却显示两个都亮 —— 现在必须显式选一种。
  if (whiteStageActive() && D.generated_kind === 'obj_three') {
    const attr = vMode === 'comp' ? compAttr
               : vMode === 'sus' ? susAttr
               : vMode === 'flags' ? flagsAttr
               : vMode === 'band' ? bandAttr
               : vMode === 'uvdensity' ? uvDensityAttr : null;
    if (attr) { geo.setAttribute('color', attr); mesh.material = matHeat; }
    else mesh.material = matClay;         // 素模：单色材质，不设空 heatAttr（白模 severity 为空）
    renderVariantLegend();
    uv2dSync();
    return;
  }
  // 744：形变页着色按 dmode 单选分发（不再读 tHeat/tComp/tSus 三个复选框——互斥改显式单选，
  // comp/sus 无数据时 effDMode 回落 heat）。白模单版页仍走 vMode，两者互不越界。
  const eff = effDMode();
  const attr = eff === 'sus' ? susAttr
             : eff === 'comp' ? compAttr
             : eff === 'heat' ? heatAttr : null;
  if (attr) { geo.setAttribute('color', attr); mesh.material = matHeat; }
  else mesh.material = matClay;   // clay：单色材质
  uv2dSync();
}

/* ---------- 2026-12-04：2D UV 岛 ↔ 3D 面联动（仅 UV 密度模式）----------
   底图 + 空间网格缓存：4 万面只画一次，hover 只重贴底图 + 描一个三角。
   3D 高亮用独立临时 mesh，不碰主 geo 顶点色（切模式/拾取互不污染）。
   var 声明避免 applySurface 早期调用撞 let 的 TDZ。 */
var uv2dBase = null, uv2dGrid = null, uv2dKey = '', uv2dHover = -1, uv2dHiMesh = null;
const UV2D_N = 32;
// 2026-12-04 对比度：obj_three 的 log 归一按「8× 差铺满刻度」设计，但真实件多落在 p05=0.27~p95=0.64，
// 直接铺色 77% 的面挤在青绿中段。这里按当前件的 p05/p95 拉伸到 0..1（超出钳制），
// 3D 顶点色与 2D 岛图共用同一映射；数据本身不动，仍是「偏离中位」的如实相对判据。
var uv2dRange = null;
function uv2dStretch(t) {
  if (!uv2dRange) return t;
  const [lo, hi] = uv2dRange;
  return Math.max(0, Math.min(1, (t - lo) / Math.max(1e-6, hi - lo)));
}
function uv2dComputeRange() {
  const a = Array.isArray(D.uv_density) ? D.uv_density : null;
  if (!a || a.length < 100) { uv2dRange = null; return; }
  // 步长采样：4 万顶点取 1/16 即 2500 个，足够估分位；排序一次 O(n log n) 可接受
  const s = [];
  for (let i = 0; i < a.length; i += 16) s.push(a[i]);
  s.sort((x, y) => x - y);
  uv2dRange = [s[Math.floor(s.length * 0.05)], s[Math.floor(s.length * 0.95)]];
}
function uv2dColor(t) {
  const lo = [47, 111, 208], mid = [63, 174, 143], hi = [224, 164, 74];
  const x = uv2dStretch(Number.isFinite(t) ? t : 0.5);
  const a = x < 0.5 ? lo : mid, b = x < 0.5 ? mid : hi, f = x < 0.5 ? x * 2 : (x - 0.5) * 2;
  return [Math.round(a[0] + (b[0] - a[0]) * f), Math.round(a[1] + (b[1] - a[1]) * f),
          Math.round(a[2] + (b[2] - a[2]) * f)];
}
function uv2dInTri(px, py, x0, y0, x1, y1, x2, y2) {
  const d1 = (px - x1) * (y0 - y1) - (x0 - x1) * (py - y1);
  const d2 = (px - x2) * (y1 - y2) - (x1 - x2) * (py - y2);
  const d3 = (px - x0) * (y2 - y0) - (x2 - x0) * (py - y0);
  return !((d1 < 0 || d2 < 0 || d3 < 0) && (d1 > 0 || d2 > 0 || d3 > 0));
}
function uv2dEnsureBase() {
  const cv = $('uv2dCanvas');
  if (!cv || !Array.isArray(D.uvs) || !Array.isArray(D.triangles) || !Array.isArray(D.uv_density)) return false;
  if (D.uvs.length !== D.n_verts || D.uv_density.length !== D.n_verts) return false;
  const key = `${DATA}|${D.n_verts}|${D.triangles.length}`;
  if (key === uv2dKey && uv2dBase) return true;
  uv2dKey = key;
  const W = cv.width, H = cv.height;
  uv2dBase = document.createElement('canvas'); uv2dBase.width = W; uv2dBase.height = H;
  const bc = uv2dBase.getContext('2d');
  bc.fillStyle = '#0b0d10'; bc.fillRect(0, 0, W, H);
  uv2dGrid = new Map();
  const tri = D.triangles, uvs = D.uvs, den = D.uv_density;
  for (let f = 0; f < tri.length; f += 3) {
    // uvs 是 [[u,v],...] 嵌套数组（obj_three 的 schema），不是扁平 [u,v,u,v,...]
    const p0 = uvs[tri[f]], p1 = uvs[tri[f + 1]], p2 = uvs[tri[f + 2]];
    if (!p0 || !p1 || !p2) continue;
    const u0 = p0[0], v0 = p0[1], u1 = p1[0], v1 = p1[1], u2 = p2[0], v2 = p2[1];
    if (![u0, v0, u1, v1, u2, v2].every(Number.isFinite)) continue;
    const d = (den[tri[f]] + den[tri[f + 1]] + den[tri[f + 2]]) / 3;
    const [r, g, b] = uv2dColor(d);
    bc.fillStyle = `rgb(${r},${g},${b})`;
    bc.beginPath();
    bc.moveTo(u0 * W, (1 - v0) * H); bc.lineTo(u1 * W, (1 - v1) * H); bc.lineTo(u2 * W, (1 - v2) * H);
    bc.closePath(); bc.fill();
    const gx0 = Math.max(0, Math.min(UV2D_N - 1, Math.floor(Math.min(u0, u1, u2) * UV2D_N)));
    const gx1 = Math.max(0, Math.min(UV2D_N - 1, Math.floor(Math.max(u0, u1, u2) * UV2D_N)));
    const gy0 = Math.max(0, Math.min(UV2D_N - 1, Math.floor(Math.min(v0, v1, v2) * UV2D_N)));
    const gy1 = Math.max(0, Math.min(UV2D_N - 1, Math.floor(Math.max(v0, v1, v2) * UV2D_N)));
    for (let gy = gy0; gy <= gy1; gy++) for (let gx = gx0; gx <= gx1; gx++) {
      const k = gy * UV2D_N + gx;
      let cell = uv2dGrid.get(k); if (!cell) { cell = []; uv2dGrid.set(k, cell); }
      cell.push(f / 3);
    }
  }
  return true;
}
function uv2dPaint(f) {
  const cv = $('uv2dCanvas'); if (!cv || !uv2dBase) return;
  const ctx = cv.getContext('2d'), W = cv.width, H = cv.height;
  ctx.drawImage(uv2dBase, 0, 0);
  uv2dHover = f;
  if (f >= 0 && Array.isArray(D.triangles)) {
    const t = D.triangles, uvs = D.uvs;
    ctx.beginPath();
    for (let k = 0; k < 3; k++) {
      const p = uvs[t[f * 3 + k]]; if (!p) continue;
      const x = p[0] * W, y = (1 - p[1]) * H;
      if (k === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.closePath();
    ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 2; ctx.stroke();
  }
}
function uv2dShowHi(f) {
  if (!uv2dHiMesh) {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(12), 3)); // 4 点闭合线框
    const m = new THREE.LineBasicMaterial({ color: 0xffffff, depthTest: false, transparent: true, opacity: 1 });
    uv2dHiMesh = new THREE.Line(g, m); uv2dHiMesh.renderOrder = 999; uv2dHiMesh.visible = false;
    scene.add(uv2dHiMesh);
  }
  if (f < 0 || !pos || !Array.isArray(D.triangles)) { uv2dHiMesh.visible = false; return; }
  const t = D.triangles, arr = uv2dHiMesh.geometry.attributes.position.array;
  for (let k = 0; k < 3; k++) {
    const vi = t[f * 3 + k] * 3;
    arr[k * 3] = pos[vi]; arr[k * 3 + 1] = pos[vi + 1]; arr[k * 3 + 2] = pos[vi + 2];
  }
  arr[9] = arr[0]; arr[10] = arr[1]; arr[11] = arr[2]; // 闭合
  uv2dHiMesh.geometry.attributes.position.needsUpdate = true;
  uv2dHiMesh.geometry.computeBoundingSphere();
  uv2dHiMesh.visible = true;
}
function uv2dHit(u, v) {
  if (!uv2dGrid) return -1;
  const gx = Math.max(0, Math.min(UV2D_N - 1, Math.floor(u * UV2D_N)));
  const gy = Math.max(0, Math.min(UV2D_N - 1, Math.floor(v * UV2D_N)));
  const cand = uv2dGrid.get(gy * UV2D_N + gx) || [];
  const tri = D.triangles, uvs = D.uvs;
  for (const f of cand) {
    const p0 = uvs[tri[f * 3]], p1 = uvs[tri[f * 3 + 1]], p2 = uvs[tri[f * 3 + 2]];
    if (!p0 || !p1 || !p2) continue;
    if (uv2dInTri(u, v, p0[0], p0[1], p1[0], p1[1], p2[0], p2[1])) return f;
  }
  return -1;
}
function uv2dSync() {
  const box = $('uv2dFloat'); if (!box) return;
  const ok = !!(vMode === 'uvdensity' && whiteStageActive() &&
                D.generated_kind === 'obj_three' && uv2dEnsureBase());
  box.hidden = !ok;
  if (!ok) { if (uv2dHiMesh) uv2dHiMesh.visible = false; return; }
  uv2dPaint(uv2dHover);
  uv2dShowHi(uv2dHover);
}
{
  const cv = $('uv2dCanvas');
  if (cv) {
    cv.addEventListener('pointermove', e => {
      if ($('uv2dFloat').hidden) return;
      const r = cv.getBoundingClientRect();
      const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
      if (x < 0 || x > 1 || y < 0 || y > 1) return;
      const f = uv2dHit(x, 1 - y);
      uv2dPaint(f); uv2dShowHi(f);
      const info = $('uv2dInfo');
      if (info) info.innerHTML = f < 0 ? 'UV 间隙（无面）'
        : `面 <b>#${f}</b> · 密度 <b>${(D.uv_density[D.triangles[f * 3]] ?? 0).toFixed(2)}</b> · 3D 已高亮`;
    });
    cv.addEventListener('pointerleave', () => {
      uv2dPaint(-1); uv2dShowHi(-1);
      const info = $('uv2dInfo'); if (info) info.textContent = '—';
    });
  }
}

/* 复选框 → 图层状态：换数据后按当前勾选重铺一遍（初始态即 index.html 的默认值） */
function applyToggles() {
  if (mesh) mesh.visible = $('tMesh').checked;
  if (wire) wire.visible = $('tWire').checked;
  const canPosed = !!(posed && D.poses.some(p => p.posed_positions));
  if (posed) posed.visible = $('tPosed').checked && canPosed;
  setPosed(posed && posed.visible && D.poses[selPose]?.posed_positions ? selPose : -1);
  applySurface();
  renderDefLegend();   // 744：换数据 / 切 stage 时叠层与回落态可能变，图例随全量重铺
}

/* ---------- 姿态选中（点击与键盘共用一条路径，154）---------- */
function selectPose(i) {
  const p = D.poses[i];
  if (!p) return;
  selPose = i; markSel();
  renderPoseBar();          // 163：3D 视口左下常驻「当前姿态 / mm / 主骨」，不用回头看左栏
  // 166：「点一行 → 对准最坏边」的前提是只画这一姿态。并集开着，最坏边埋在 13 个姿态的 5,200 条线里，
  //       定位承诺被自己的默认值拆台 → 选姿态即退出并集（想看并集仍可显式勾「全部姿态」）。
  if ($('tAll').checked) $('tAll').checked = false;
  rebuildOverlay();
  focusWorst(p);
  // 变形形态层跟随选中姿态（无快照退 rest，不画错形）
  if ($('tPosed').checked) { setPosed(p.posed_positions ? i : -1); rebuildOverlay(); }
  // 152：姿态进 URL（AI 可直接落到指定姿态），快照由 syncUrl 统一刷新（208）
  syncUrl();
}

/* ---------- 画布的可读描述（154）----------
   <canvas> 没有可读文本 → 给它一句人话：读屏能知道现在在看哪件、哪个读数、哪个姿态。 */
function updateCanvasLabel() {
  const cv = $('c');
  if (!cv) return;
  const a = curAsset ? curAsset.dir : '未选资产';
  const src = (DATA || '').split(/[\\/]/).pop() || '无读数';
  const bits = [`3D 形变视图：${a}，读数 ${src}`];
  if (D.poses.length) {
    const w = worstPose(D.poses)?.max_mm;
    bits.push(`共 ${D.poses.length} 个姿态，最坏 ${fmtMm(w)}mm（${ratioOf(w, gate)}×gate）`);
    const sel = D.poses[selPose];
    if (sel) bits.push(`当前姿态 ${poseLabel(sel)}，${fmtMm(sel.max_mm)}mm，${sel.over} 条超线边`);
  }
  bits.push('逐条超线边与接缝读数在「读数表」子页里');
  cv.setAttribute('aria-label', bits.join('；'));
}

/* ---------- 姿态列表（换数据要重画，选中态归零） ---------- */
function renderPoseList() {
  const list = $('list');
  list.innerHTML = '';
  // 746：与概览榜单同口径按 max_mm 降序——概览点第一行（最坏）进 3D 后，最坏也该在第一行。
  // 显示顺序不影响口径：data-pose-index / onclick / URL 仍用 D.poses 原始下标。
  const order = D.poses.map((p, i) => ({ p, i }))
    .sort((a, b) => (b.p.max_mm || 0) - (a.p.max_mm || 0));
  order.forEach(({ p, i }) => {
    const r = p.max_mm / gate;
    const bg = r < 2 ? '#3a331d' : r < 4 ? '#3d2417' : r < 8 ? '#3a1d1d' : '#3a1430';   // 暗色底是主题变体，非 STOPS 派生，故保留手写法
    const fg = r < 2 ? SEV_HEX[0] : r < 4 ? SEV_HEX[1] : r < 8 ? SEV_HEX[2] : SEV_HEX[3];
    const div = document.createElement('div');
    div.className = 'pose';
    div.setAttribute('data-testid', 'vw-pose-item');   // 152/AI 契约：条目可寻址（下标在 data-pose-index）
    div.dataset.poseIndex = String(i);
    div.setAttribute('role', 'option');            // 154：#list 是 listbox，条目是 option
    div.setAttribute('aria-selected', 'false');
    div.tabIndex = -1;                             // 漫游 tabindex：只有选中项能 Tab 到
    const topBone = (p.bones && p.bones.length) ? ` · 主骨 ${boneName(p.bones[0])}` : '';
    const seamTxt = (p.seam && p.seam.length) ? ` · 缝样${p.seam.length}` : '';
    div.innerHTML = `<b>${esc(poseLabel(p))}</b> <span class="m">${fmtMm(p.max_mm)}mm<span class="r" style="background:${bg};color:${fg}">${r.toFixed(1)}×</span></span> <span class="o">· ${p.over} 边${seamTxt}${esc(topBone)}</span>`;
    div.dataset.poseMaxMm = String(p.max_mm);
    div.dataset.poseOver = String(p.over);
    div.dataset.poseLabel = poseLabel(p);
    div.onclick = () => selectPose(i);
    // 154：div 也能用键盘——Enter/空格等同点击
    div.onkeydown = e => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); selectPose(i); }
    };
    list.appendChild(div);
  });
  markSel();
}

function markSel() {
  // 746：列表按 max_mm 排序后 DOM 顺序 ≠ 原始下标，选中态认 data-pose-index（探针/URL 口径）
  [...$('list').children].forEach(el => {
    const on = Number(el.dataset.poseIndex) === selPose;
    el.classList.toggle('sel', on);
    el.setAttribute('aria-selected', on ? 'true' : 'false');   // 154：选中态不只靠底色
    el.tabIndex = on ? 0 : -1;                                  // 漫游 tabindex
  });
}

/* ---------- 超线边读数（文本出口，152/AI 契约）----------
   形变超线边与接缝原先只画在 <canvas> 里——像素，脚本读不到，AI 只能人眼看图。
   这里把同一批 allRecords 摊成纯文本表格（姿态/类型/mm/×gate/顶点/主导骨），
   数值一个不重算，只换呈现：探针仍是唯一出处。
   口径同 004/104：主指标 = 边长绝对增量 mm，gate = 身高 × 0.9%。 */
const EDGE_LIMIT = 400;   // 表里最多列多少行（每行 8 列；全量可能几万行，列前 N 条并写明）
const EDGE_FILTER_IDS = ['fPose', 'fSeam', 'fCross'];
function edgeFilters() {
  const o = {};
  for (const id of EDGE_FILTER_IDS) o[id] = !!$(id)?.checked;
  return o;
}
/* 166：导出器每姿态只给「按 mm 降序的前 N 条」（defect_export.py --top-edges / --top-seam）。
   所以样本条数**不是**超线边总数——真实总数在 poses[].over 里（探针在截断之前数的）。
   旧表头直接把样本数写成「超线边总数」，同一页与概览卡给出两个不同的数，且都不是真值。 */
function edgeTotals() {
  const poses = D.poses || [];
  const overTrue = poses.reduce((s, p) => s + (p.over || 0), 0);
  const nDef = allRecords.filter(r => r.type === 'deform').length;
  return { overTrue, poseN: poses.length, samples: allRecords.length, nDef,
    nSeam: allRecords.length - nDef, seamPool: D.seam_pairs_total ?? 0 };
}
function edgeFiltered() {
  const f = edgeFilters();
  let rows = allRecords;
  if (f.fPose) rows = rows.filter(r => r.pose === D.poses[selPose]);
  // 两个筛选显式 AND：勾「接缝」再勾「跨件」= 跨件接缝（跨件是接缝子集）。
  // 原先 else-if 写法结果相同但「勾了接缝看着没生效」——语义写进代码，别靠读者推。
  if (f.fSeam) rows = rows.filter(r => r.type === 'seam');
  if (f.fCross) rows = rows.filter(r => r.type === 'seam' && !r.same);
  return rows;
}
function renderEdgeTable() {
  const box = $('edgeTable');
  if (!box) return;
  if (!allRecords.length) {
    // 「没有记录」与「读了但一条没超线」分开说：干净读数不该被写成「没有形变/接缝记录」
    box.textContent = D.poses.length
      ? '本读数 0 条超线边（形变/接缝均未超线）——干净读数，或导出器未含接缝样本。'
      : '无超线边读数（本读数没有形变/接缝记录；结构模式读数需带 --poses 重出）。';
    return;
  }
  const hr = (k, v, s) => `<div class="row"><span>${esc(k)}</span><b>${v}${s ? ` <i>${esc(s)}</i>` : ''}</b></div>`;
  const t = edgeTotals();
  const f = edgeFilters();
  const fOn = EDGE_FILTER_IDS.filter(k => f[k]);
  const isAnim = D.mode === 'anim';
  const unit = isAnim ? '帧' : '姿态';
  const tr = [];
  if (D.top_edges) tr.push(`每${unit}前 ${D.top_edges} 条形变超线边`);
  if (D.top_seam) tr.push(`每姿态前 ${D.top_seam} 对接缝`);
  if (D.top_frames) tr.push(`最多 ${D.top_frames} 个有超线帧`);
  const trunc = tr.length ? `导出器按 mm 降序截断：${tr.join('、')}。`
    : '导出器按 mm 降序截断导出（本读数未记录上限）。';
  const rows = edgeFiltered();   // allRecords 已在 applyData 里按 mm 降序，filter 保序
  const shown = rows.slice(0, EDGE_LIMIT);
  const head =
    hr('形变超线边 · 真实总数', t.overTrue.toLocaleString(), `Σ over · 本读数 ${t.poseN} ${unit}`) +
    hr('导出样本', t.samples.toLocaleString(), `形变 ${t.nDef} / 接缝 ${t.nSeam}`) +
    (isAnim ? '' : hr('接缝候选池', (t.seamPool || 0).toLocaleString(), '静息近邻对')) +
    (fOn.length ? hr('筛选命中', rows.length.toLocaleString(),
      fOn.map(k => ({ fPose: '当前姿态', fSeam: '接缝', fCross: '跨件' })[k]).join(' + ')) : '') +
    hr('本表已列', shown.length, rows.length > shown.length ? `前 ${EDGE_LIMIT} 条 · 按 mm 降序` : '全部');
  const enote = `⚠ ${trunc}<b>最大值可信、条数不可信</b>——判「坏得多不多」看上面的真实总数，别按本表行数想。`
    + (isAnim ? `动作读数只导「有超线」的前若干帧，故真实总数是本读数已导 ${t.poseN} 帧之和，非全片。`
              : '每姿态超线接缝对数探针未导出，故接缝只有候选池与本姿态样本数。')
    // 逐姿态计数相加＝「姿态×边」出现次数，同一根边在两个姿态各计一次
    + `真实总数按姿态独立计数，同一根边跨姿态重复计（≠不同边的条数）。`
    + `本表是诊断读数（defect_export），交付判词认 asset.json 的 known_limits / over_total 与 glb_probe——两者可分叉。`;
  const trs = shown.map(r => {
    const pi = D.poses.indexOf(r.pose);
    return `<tr data-testid="vw-edge-row" data-pose-index="${pi}">` +
      `<td>${esc(poseLabel(r.pose))}</td>` +
      `<td>${r.type === 'deform' ? '形变' : '接缝' + (r.same ? '（同壳）' : '（跨件）')}</td>` +
      `<td>${r.mm.toFixed(1)}</td>` +
      `<td>${(r.mm / gate).toFixed(1)}×</td>` +
      `<td>${r.a}</td><td>${r.b}</td>` +
      `<td>${esc(r.domA || '—')}</td><td>${esc(r.domB || '—')}</td></tr>`;
  }).join('');
  box.innerHTML = head + `<div class="enote">${enote}</div>` +
    `<table class="pt"><tr><th>姿态</th><th>类型</th><th>mm</th><th>×gate</th>` +
    `<th>顶点a</th><th>顶点b</th><th>主导骨A</th><th>主导骨B</th></tr>${trs}</table>`;
}

function frameCamera() {
  if (!geo) return;
  camera.position.copy(center).add(new THREE.Vector3(radius * 1.1, radius * .35, radius * 1.5));
  controls.target.copy(center);
}

/* ---------- UV 预览（142/E4：从 defect 浮层迁到「贴图UV」主屏；D1 豁免见 142 §四） ---------- */
function drawUV() {
  const cv = document.getElementById('uvcv');
  if (!cv) return;
  const tex = (D.textures || []).find(t => t.img);
  // R14：三角循环量级 = 面数，反复进「贴图UV」页不必每次重画——数据/贴图/UV 三者未变即跳过。
  // 凭证在 applyData 开头作废；贴图加载失败时也作废（下次进页可重试，不把 error 态钉住）。
  const key = DATA + '|' + (tex ? tex.img : '') + '|' + ((D.uvs || []).length);
  if (key === uvDrawnKey) return;
  uvDrawnKey = key;
  const ctx = cv.getContext('2d');
  ctx.fillStyle = '#0b0d10'; ctx.fillRect(0, 0, cv.width, cv.height);
  const draw = (img) => {
    if (img) ctx.drawImage(img, 0, 0, cv.width, cv.height);
    if (!D.uvs || !D.uvs.length || !D.triangles) {
      // 195b：空态别留一块黑布——这张画布读的是 defect 数据（不是 /api/uv 读数），
      // 没载入时把「是什么、去哪载、UV 岛在哪看」写在画布上，别让人以为是加载失败。
      ctx.textAlign = 'center';
      ctx.fillStyle = 'rgba(160,178,200,.8)';
      ctx.font = '15px sans-serif';
      ctx.fillText(DATA ? '该读数不含 UV/网格数据（描边类 defect 读数）'
                        : '未载入 defect 数据：本画布画网格分块，不是 UV 岛', cv.width / 2, cv.height / 2 - 12);
      ctx.fillStyle = 'rgba(140,158,180,.65)';
      ctx.font = '12px sans-serif';
      ctx.fillText('到「台账 → 数据源」选一件 defect 载入；UV 岛请看上方 ② 观感块的岛分色图', cv.width / 2, cv.height / 2 + 14);
      ctx.textAlign = 'start';
      return;
    }
    const comp = D.components && D.components.length === D.n_verts ? D.components : null;
    const gold = 0.618033988749895;
    const tri = D.triangles;
    // 三角形量可能巨大, 画之前按 UV 边界剔除退化 (uva==0)
    ctx.lineWidth = 0.4;
    for (let t = 0; t < tri.length; t += 3) {
      const a = tri[t] * 2, b = tri[t+1] * 2, c = tri[t+2] * 2;
      const u0 = D.uvs[a], v0 = D.uvs[a+1], u1 = D.uvs[b], v1 = D.uvs[b+1], u2 = D.uvs[c], v2 = D.uvs[c+1];
      // 退化三角减细：正确叉积判零面积，每 997 留 1 示意（原表达式第二项错 + 模条件反，2026-11-29 修）
      const area2 = (u1-u0)*(v2-v0) - (v1-v0)*(u2-u0);
      if (Math.abs(area2) < 1e-9 && t % 997 !== 0) continue;
      if (comp) {
        const h = (comp[tri[t]] * gold) % 1;
        ctx.strokeStyle = `hsl(${Math.round(h*360)},72%,62%)`;
      } else ctx.strokeStyle = 'rgba(205,214,224,0.5)';
      ctx.beginPath();
      ctx.moveTo(u0*cv.width, (1-v0)*cv.height);
      ctx.lineTo(u1*cv.width, (1-v1)*cv.height);
      ctx.lineTo(u2*cv.width, (1-v2)*cv.height);
      ctx.closePath(); ctx.stroke();
    }
  };
  if (tex) {
    // 贴图边长 2 的幂检查（mipmap 口径，014 教程）：metas 里已有 tex_dims，
    // 这里原先为读一个字段再打一次 /api/datasources（每次进 UV 视图多一个 RTT）
    const m = (metas || []).find(x => x.file === DATA);
    const td = m?.tex_dims;
    $('uvtex').textContent = td ? `贴图 ${td.w}×${td.h}${td.pow2 ? '（2 的幂 ✓）' : '（⚠ 非 2 的幂，mipmap 不生效）'}` : '';
    const im = new Image();
    im.onload = () => draw(im);
    im.onerror = () => { uvDrawnKey = ''; draw(null); };
    // 贴图外置为读数同目录边文件（2026-12-01）：按 JSON 自身 URL 解兄弟路径，不内联 base64
    im.src = DATA.replace(/[^/]*$/, '') + encodeURIComponent(tex.img);
  } else draw(null);
}

/* ---------- 换数据主入口（R13-F7）：拉 json → 重算口径 → 重建数据层 → 就地重画 ----------
   152：全程 vlog 分步日记 + 总 try/catch。任一环节炸（applyData 几何/渲染、renderStats 文案、
   renderSources 归属）都留栈——不再像本轮「点了没反应、数据其实已加载、但页没切过去」静默死。 */
async function switchData(url, opts = {}) {
  // next 提到 try 外：catch 里要用它报「失败在哪份数据」，放 try 内就是块级作用域，
  // catch 读不到 → 数据加载失败时错误处理器自己抛 ReferenceError，原始错误被吞（2026-12-04 tsc 抓出）。
  const next = url || '';
  try {
  if (opts.fresh) {   // 刚跑完 defect 导出：新文件要先进数据源，否则下拉与归属都对不上
    await metasFresh();
    cacheDel('defect', next);   // R14：同名重导 = 内容已更新，读数缓存必须作废再取
  }
  if (next === DATA && !opts.force) {
    // 同一份读数重复点：只切页，不重拉数 MB json
    if (opts.tab) showPane(opts.tab);
    return;
  }
  DATA = next;
  await loadJson(DATA);
  vlog('switchData.load ' + (DATA.split('/').pop() || next), !D.load_error, D.load_error);
  recomputeGate();
  applyData();
  renderStats();
  renderSourcesHook();
  syncUrl(opts);
  if (opts.tab) showPane(opts.tab);
  console.log('[viewer] defect data:', DATA, (D.poses?.length || 0) + ' poses');   // 整包 D 数 MB，别灌控制台
  emitState();   // 152：换读数后刷新结构化快照（脚本读 window.__viewerState）
  vlog('switchData.done tab=' + (opts.tab || curTab), true);
  } catch (e) {
    vlog('switchData FAILED at ' + (DATA || next), false, e);
    // 数据层已加载就别白屏：至少把人切到 defect 页看 stats 里的错误说明
    if (opts.tab && !D.load_error) { try { showPane(opts.tab); } catch (_) {} }
  }
}

function syncUrl(opts = {}) {
  const p = new URLSearchParams(location.search);
  if (DATA) p.set('data', DATA); else p.delete('data');
  const dir = opts.dir ?? (curAsset && curAsset.dir);
  if (dir) p.set('asset', dir);
  const tab = opts.tab ?? curTab;
  if (tab) p.set('tab', tab);
  // 12-04：素材页内部 tab 进 URL —— ?tab=refimg&rtab=new 直达新建资产（默认 refs 不写）
  const _rt = curTab === 'refimg' ? pageTabs.active() : 'refs';
  if (_rt !== 'refs') p.set('rtab', _rt); else p.delete('rtab');
  // 12-04：UV 页五 tab 进 URL —— ?tab=uv&utab=bridge 直达 S3.5 桥接（默认 read 不写）
  const _ut = curTab === 'uv' ? pageTabs.active() : 'read';
  if (_ut !== 'read') p.set('utab', _ut); else p.delete('utab');
  // 161：变体页内部 tab 进 URL —— ?tab=variant&vtab=parts 可直接深链到分件预期
  if (curTab === 'variant' && vTab !== 'overview') p.set('vtab', vTab); else p.delete('vtab');
  // 194：台账子页也进 URL——?tab=ledger&sec=crit 直接深链锐评台账（脚本不必模拟点 tab）
  if (curTab === 'ledger' && ledSec !== 'assets') p.set('sec', ledSec); else p.delete('sec');
  // 196：锐评工作区视图也进 URL——?tab=ledger&sec=crit&cview=queue 深链到指定视图
  if (curTab === 'ledger' && ledSec === 'crit' && cView !== 'queue') p.set('cview', cView); else p.delete('cview');
  if (curTab === 'variant' && vTab === '3d' && vMode !== 'sus') p.set('vmode', vMode); else p.delete('vmode');
  // 次级维度（159）进 URL：多服装/多源资产深链可复现到具体归属。
  if (curOutfit && (curAsset?.outfits || []).length > 1) p.set('outfit', curOutfit); else p.delete('outfit');
  if (curGen && (curAsset?.generations || []).length > 1) p.set('gen', curGen); else p.delete('gen');
  // 152/AI 契约：姿态与图层开关也进 URL —— 脚本可以「直接落到指定读数的指定姿态与图层」，
  // 不用模拟点击。?off= 是**全部未勾选开关的快照**（不是增量），restore 时按快照重铺。
  if (D.poses.length) p.set('pose', String(selPose)); else p.delete('pose');
  const off = TOGGLE_IDS.filter(id => { const el = $(id); return el && !el.checked; });
  if (off.length) p.set('off', off.join(',')); else p.delete('off');
  // 744：表面着色单选进 URL（与变体页 vmode 同范式；默认 clay 不写，省一截）
  if (dmode !== 'clay') p.set('dmode', dmode); else p.delete('dmode');
  history.replaceState(null, '', '?' + p.toString());
  q = new URLSearchParams(p);   // 深链判据（q）跟着 URL 走，别停在首次加载的参数上（URLSearchParams 没有 clear()）
  // 208：syncUrl 是所有视图状态变更（切页/切 tab/切模式/切姿态/换归属）的唯一汇聚点，
  // 快照在这里统一刷新一次——免得每个状态函数各写一遍 emitState 又漏掉几个。
  // emitStateHook 是延迟绑定：初始化早期（emitState 尚未定义）调用是空操作，不会踩 TDZ。
  emitStateHook();
}

/* ---------- URL → 视图状态还原（152/AI 契约的另一半） ----------
   姿态：?pose=N → 选中 D.poses[N]；越界/非整数 → 忽略（不猜）。
   图层：?off=a,b → 全部开关先勾上，再把列出的关掉（快照语义，见 syncUrl 注释）。 */
function restoreUrlState() {
  const p = q.get('pose');
  if (p !== null && p !== '') {
    const i = Number(p);
    if (Number.isInteger(i) && i >= 0 && i < D.poses.length) { selPose = i; markSel(); }
  }
  const off = q.get('off');
  if (off !== null && off !== '') {
    for (const id of TOGGLE_IDS) { const el = $(id); if (el) el.checked = true; }
    for (const id of off.split(',').map(s => s.trim()).filter(Boolean)) {
      const el = $(id); if (el) el.checked = false;
    }
  }
  // 744：?dmode= 深链还原表面着色（quiet=true 不触发 syncUrl 回写，避免 restore 阶段自我打架）
  const dm = q.get('dmode');
  if (dm && D_MODES.includes(dm)) setDMode(dm, true);
}

/* ---------- 快照网格 + 叠加层重建 ---------- */
function applyData() {
  dropDataObjects();
  uvDrawnKey = '';   // R14：换数据 = UV 预览的重绘凭证作废
  compAttr = null;
  susAttr = null;
  flagsAttr = null;
  bandAttr = null;
  uvDensityAttr = null;
  area3dAttr = null;
  uv2dKey = ''; uv2dBase = null; uv2dGrid = null; uv2dHover = -1; uv2dRange = null;
  if (uv2dHiMesh) { scene.remove(uv2dHiMesh); uv2dHiMesh.geometry.dispose(); uv2dHiMesh.material.dispose(); uv2dHiMesh = null; }
  selPose = 0; posedSrc = -1;
  _d3dAutoFocused = false;   // 换读数/换资产后，下次进 3D tab 重新对准最坏姿态（163）
  if (!matClay) {
    matClay = new THREE.MeshStandardMaterial({ color: 0x9aa3ad, roughness: .85, metalness: 0, flatShading: true,
      side: THREE.DoubleSide,   // 生成件薄壳大量翻面（v1 载读 92 条绕向冲突边）：单面剔除=翅膀忽隐忽现，误判缺件
      polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2 });
    matHeat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: .85, metalness: 0, flatShading: true,
      side: THREE.DoubleSide,
      polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2 });
  }
  if (!D.positions || !D.positions.length) {
    // 非缺陷导出（体检/轮廓对照等 B 层读数）没有网格快照：清空视口，别留上一件的形
    pos = new Float32Array(0); linePosArr = null; posAttr = null; geo = null; heatAttr = null; posedAttr = null;
    allRecords = []; current = []; seamWorst = '—'; seamFull = false; seamWorstNote = '';
    $('list').innerHTML = '';
    $('edgeTable').textContent = '无超线边读数（本读数没有网格快照）。';
    $('tPosed').disabled = true;
    // 744/745：着色单选组——无网格快照时 comp/sus 灰掉（素模/热力仍可）
    dmodeOff('comp', true); dmodeOff('sus', true);
    drawUV();
    return;
  }
  /* positions/triangles 由探针导出，坐标 = glTF Y-up 世界系 */
  pos = new Float32Array(D.positions.flat());
  posAttr = new THREE.BufferAttribute(pos, 3);
  geo = new THREE.BufferGeometry();
  geo.setAttribute('position', posAttr);
  geo.setIndex(D.triangles.flat());
  geo.computeVertexNormals();
  geo.computeBoundingBox();
  center = geo.boundingBox.getCenter(new THREE.Vector3());
  radius = geo.boundingBox.getSize(new THREE.Vector3()).length() / 2;

  // 顶点热力色（severity：导出姿态里的最大边长增量）
  // P1 面积预算读数没有形变 severity（也不该假装「无超线」）；空数组让热力色走默认绿，
  // 实际画面由 area3dAttr 的壳色覆盖，不会被当成判据读。
  const sevArr = D.severity || (D.generated_kind === 'area3d' ? new Array(D.n_verts).fill(0) : []);
  const heat = new Float32Array(sevArr.length * 3);
  for (let i = 0; i < sevArr.length; i++) {
    const c = sevArr[i] <= gate ? new THREE.Color(0x3a5c46) : sevColor(sevArr[i]);
    heat[i * 3] = c.r; heat[i * 3 + 1] = c.g; heat[i * 3 + 2] = c.b;
  }
  heatAttr = new THREE.BufferAttribute(heat, 3);
  geo.setAttribute('color', heatAttr);
  mesh = new THREE.Mesh(geo, matClay);
  scene.add(mesh);

  // 连通块着色（structure 模式主视图；碎块诊断 = 每块一色）
  if (D.components && D.components.length === D.n_verts) {
    const cc = new Float32Array(D.components.length * 3);
    const tmp = new THREE.Color();
    for (let i = 0; i < D.components.length; i++) {
      tmp.setHSL((D.components[i] * 0.618033988749895) % 1, .5, .6);
      cc[i * 3] = tmp.r; cc[i * 3 + 1] = tmp.g; cc[i * 3 + 2] = tmp.b;
    }
    compAttr = new THREE.BufferAttribute(cc, 3);
  }
  // 可疑件高亮（152，白模读数特有 D.suspect 0/1）：可疑 = 橙红、健康 = 深绿。
  // 不是新指标——把 part_peek 已判的 suspect 布尔铺到顶点色，判据仍在探针。
  if (D.suspect && D.suspect.length === D.n_verts) {
    const sa = new Float32Array(D.suspect.length * 3);
    const cOk = new THREE.Color(0x3a5c46), cSus = new THREE.Color(SUS_COLOR);
    for (let i = 0; i < D.suspect.length; i++) {
      const c = D.suspect[i] ? cSus : cOk;
      sa[i * 3] = c.r; sa[i * 3 + 1] = c.g; sa[i * 3 + 2] = c.b;
    }
    susAttr = new THREE.BufferAttribute(sa, 3);
  }
  // 162：判据类别 / 高度带逐顶点色。数据由 obj_three 从 part_peek 已判字段映射，
  // 这里只做「类别 → 颜色」的展示映射，零新增指标。
  const fillAttr = (arr, colorMap) => {
    if (!arr || arr.length !== D.n_verts) return null;
    const out = new Float32Array(arr.length * 3), tmp = new THREE.Color();
    for (let i = 0; i < arr.length; i++) {
      tmp.set(colorMap[arr[i]] ?? '#888780');
      out[i * 3] = tmp.r; out[i * 3 + 1] = tmp.g; out[i * 3 + 2] = tmp.b;
    }
    return new THREE.BufferAttribute(out, 3);
  };
  // 162：判据类别逐顶点色。**优先按 parts[].suspect 现算**：存量 three.json 里的 D.flags
  // 是「首 token」旧口径（2026-12-01 前 obj_three 产出），直接铺色会与表格「处置」列判成两类
  // （存量 2381 件实测分叉 15.2%，全落在「负体积 碎…」「薄壳 碎…」这种多判据件上）。
  // 判据：parts 确实是 part_peek 的件清单（任一含 suspect 键）且有逐顶点件下标才重铺；
  // 形变读数的 parts 是本页不认识的另一套结构，落到 else 走原 flags（没有就不显示图层，不假装健康）。
  let flagArr = D.flags;
  if (Array.isArray(D.parts) && D.parts.some(p => p && 'suspect' in p) &&
      Array.isArray(D.components) && D.components.length === D.n_verts) {
    // vol_na 件（开壳/薄壳：体积判据不适用）若无别的判据，涂中性灰而非健康绿（docs/709）。
    const per = D.parts.map(p => {
      const c = flagCode((p && p.suspect) || '');
      return (c === 0 && p && p.vol_na) ? VOL_NA.code : c;
    });
    flagArr = new Array(D.n_verts);
    for (let i = 0; i < D.n_verts; i++) {
      const ci = D.components[i];
      flagArr[i] = (ci >= 0 && ci < per.length) ? per[ci] : 0;
    }
  }
  flagsAttr = fillAttr(flagArr, FLAG_COLOR);
  bandAttr = fillAttr(D.bands, Object.fromEntries(BAND_COLOR.map((c, i) => [i, c])));
  // 2026-12-04：OBJ 的逐顶点 UV 密度 → 连续色阶（蓝=摊薄/青=中位/橙=富余）。
  // 数据来自 obj_three.uv_density（逐三角形 UV面积/3D面积 log 归一，非壳级统计），
  // 无 vt 的件 / GLB 读数该数组为空 → 不建属性，下面灰掉 vmode 入口。
  if (Array.isArray(D.uv_density) && D.uv_density.length === D.n_verts) {
    uv2dComputeRange();   // 与 2D 岛图共用同一 p05~p95 拉伸区间
    const n = D.n_verts, ub = new Float32Array(n * 3), tmp = new THREE.Color();
    const lo = new THREE.Color('#2f6fd0'), mid = new THREE.Color('#3fae8f'), hi = new THREE.Color('#e0a44a');
    for (let i = 0; i < n; i++) {
      const t = uv2dStretch(Number.isFinite(D.uv_density[i]) ? D.uv_density[i] : 0.5);
      if (t < 0.5) tmp.copy(lo).lerp(mid, t * 2);
      else tmp.copy(mid).lerp(hi, (t - 0.5) * 2);
      ub[i * 3] = tmp.r; ub[i * 3 + 1] = tmp.g; ub[i * 3 + 2] = tmp.b;
    }
    uvDensityAttr = new THREE.BufferAttribute(ub, 3);
  }
  // P1 面积预算：壳色来自权威 area_budget JSON 的 _area_color（同一色阶函数出的 hex），
  // 碎壳按 PNG 同款标红。不在这里重算份额——判据只有 CLI 那一份。
  if (D.generated_kind === 'area3d' && Array.isArray(D.vertex_shell) &&
      D.vertex_shell.length === D.n_verts && Array.isArray(D.shells)) {
    const ac = new Float32Array(D.n_verts * 3), tmp = new THREE.Color();
    for (let i = 0; i < D.n_verts; i++) {
      const sh = D.shells[D.vertex_shell[i]];
      tmp.set(sh?.frag ? '#ff4d4f' : (sh?.color || '#607086'));
      ac[i * 3] = tmp.r; ac[i * 3 + 1] = tmp.g; ac[i * 3 + 2] = tmp.b;
    }
    area3dAttr = new THREE.BufferAttribute(ac, 3);
  }
  // 744/745：本读数没有连通块/可疑件逐顶点数据时灰掉对应 radio（外观走 label.off，effDMode 回落 heat，图例会注明）
  dmodeOff('comp', !compAttr);
  dmodeOff('sus', !susAttr);
  const uvBtn = document.querySelector('#vModes .vmode[data-mode="uvdensity"]');
  if (uvBtn) {
    const off = !uvDensityAttr;
    uvBtn.classList.toggle('off', off);
    uvBtn.title = off ? '本读数无 UV 密度（OBJ 无 vt / GLB 无 TEXCOORD_0）' : '逐三角形 texel density 热力图';
    if (off && vMode === 'uvdensity') setVMode('sus', true);  // 回落，避免选了没反应
  }

  // 真实拓扑线框：edges 是 me.edges——四边面源不含对角线，四边形显示为四边形
  const wireGeo = new THREE.BufferGeometry();
  wireGeo.setAttribute('position', posAttr);
  wireGeo.setIndex((D.edges || []).flat());
  wire = new THREE.LineSegments(wireGeo,
    new THREE.LineBasicMaterial({ color: 0x5a6673, transparent: true, opacity: .5 }));
  scene.add(wire);

  // 变形形态层（2026-11-29 补）：最坏前 N 姿态的变形位置快照，与 rest 同一套
  // edges 索引 + 顶点序，只换 position 属性 → 无朝向/顺序错位；纯渲染不算指标。
  posedGeo = new THREE.BufferGeometry();
  posedAttr = new THREE.BufferAttribute(new Float32Array(pos), 3);   // 专用缓冲，选姿态就地覆写用（R14）
  posedGeo.setAttribute('position', posedAttr);
  posedGeo.setIndex((D.edges || []).flat());
  posed = new THREE.LineSegments(posedGeo,
    new THREE.LineBasicMaterial({ color: 0x7ec8e3, transparent: true, opacity: .85 }));
  scene.add(posed);
  linePosArr = pos;
  $('tPosed').disabled = !D.poses.some(p => p.posed_positions);

  /* 姿态记录展平（列表项 → 线段记录；动作模式自带 label 优先） */
  allRecords = [];
  for (const p of D.poses) {
    for (const [a, b, mm, dA, dB] of p.edges)
      allRecords.push({ a, b, mm, domA: dA, domB: dB, type: 'deform', pose: p });
    for (const [a, b, mm, same, dA, dB] of p.seam)
      allRecords.push({ a, b, mm, domA: dA, domB: dB, type: 'seam', pose: p, same });
  }
  // R14：读数表要的就是「按 mm 降序的前 EDGE_LIMIT 条」，此处一次排序，
  // renderEdgeTable 不再每次进 tab/改筛选都全量重排（同 mm 保持插入序，V8 sort 稳定）。
  allRecords.sort((a, b) => b.mm - a.mm);
  const seamMms = allRecords.filter(r => r.type === 'seam').map(r => r.mm);
  // R24 收口：接缝最坏优先读全量真值（新导出器 seam_worst_mm + seam_over_total + seam_p95 随读数走），
  // 老读数没有这些字段 → 退 top-N 样本最大，标注「仅样本」——别把样本最大值当全量最坏（docs/166）。
  seamFull = D.seam_worst_mm != null;
  if (seamFull) {
    seamWorst = fmtMm(D.seam_worst_mm) + 'mm';
    seamWorstNote = `全量真值 · 超线对 ${(D.seam_over_total ?? 0).toLocaleString()} · 同壳/跨件合批`;
  } else {
    seamWorst = seamMms.length ? Math.max(...seamMms).toFixed(1) + 'mm' : '—';
    seamWorstNote = seamMms.length ? '仅导出样本最大（全量真值需重出 defect）· 同壳+跨件合批' : '无接缝样本 · 同壳+跨件合批';
  }

  // 拾取标记球的尺寸跟模型半径走
  if (marker) { marker.geometry.dispose(); marker.geometry = new THREE.SphereGeometry(radius * .012, 12, 8); }

  renderPoseList();
  restoreUrlState();   // 152：URL 里的姿态/图层先还原，再按还原后的状态铺图层
  applyToggles();
  rebuildOverlay();
  renderEdgeTable();
  frameCamera();
  drawUV();
}

/* ---------- 动作模式（anim_defect_export）姿态标签 ---------- */
const poseLabel = p => p.label ? p.label
                              : p.pose ? `${p.pose} ${p.axis}${p.deg > 0 ? '+' : ''}${p.deg}°`
                              : `${p.bone} ${p.axis}${p.deg > 0 ? '+' : ''}${p.deg}°`;

/* ---------- UI 文案 ---------- */
// renderStats 是函数而不是「跑一次的语句」：#stats 的内容同时取决于加载的 DATA 和当前资产，
// 切资产（没换数据）也要重算——原先它只在模块末尾跑一次，把 setAsset 写的空态提示盖掉。
// 154 §六：#stats 用 innerHTML 重建内容，部分读屏对节点替换不触发 live region 播报；
// 把主数值镜像进 #statsLive（.visually-hidden 的 aria-live 区，textContent 变更播报可靠）。
function syncStatsLive() {
  const live = $('statsLive');
  if (!live) return;
  const d = document.createElement('div');
  d.innerHTML = $('stats').innerHTML;
  live.textContent = d.textContent.replace(/\s+/g, ' ').trim();
}
function renderStats() {
updateCanvasLabel();   // 154：画布的可读描述跟着读数/资产/姿态走
const _dm = (metas || []).find(m => m.file === DATA) || {};   // 本读数的归属/探针/时点（后端带出）
const _ga = gateAsset();
if (D.no_source) {
  const hit = curAsset ? matchAssetDefect(curAsset, 'defect_') : null;
  $('stats').textContent = !curAsset
    ? '未选资产、未选数据源：3D 保持空白。'
    : !hit.meta
      ? `⛔ ${matchNote(hit.how)}（指针件 ${glbStemOf(curAsset) || '无 GLB'}）：3D 保持空白。`
        + ` 补跑：python _rigcheck\\run.py deliver --asset ${curAsset.dir} --blend … --glb …`
        + ` --out ${curAsset.dir}\\asset.json --poses`
      : `本资产匹配到 ${hit.meta.name}（${matchNote(hit.how)}）——到「数据源」点它载入 3D。`;
  syncStatsLive();   // 空态也要播报，别只留视觉区
} else if (D.load_error) {
  $('stats').textContent = `⚠ 数据加载失败：${DATA}。请到「数据源」选可用项。`;
  syncStatsLive();
} else if (!D.positions || !D.positions.length) {
  // 非缺陷导出（体检/轮廓对照等 B 层读数被直接打开）：无网格快照，别给一屏 NaN
  $('stats').innerHTML = `<div class="row"><span>数据</span><b style="font-weight:400">${esc((DATA || '').split('/').pop())}</b></div>` +
    `<span class="warn">⚠ 这不是缺陷导出（无网格/姿态快照），3D 视口与 UV 面板无内容。缺陷数据 = 数据源页带「姿态·最坏 mm」的项。</span>`;
  syncStatsLive();
} else {
  // 网格行 label/value：数字走白，单位走 dim，扫读不再逐字找
  const row = (k, v, u) => `<div class="row"><span>${esc(k)}</span><b>${v}${u ? `<i> ${esc(u)}</i>` : ''}</b></div>`;
  const gateDiff = _ga?.gate_mm && D.gate_mm && Math.abs(_ga.gate_mm - D.gate_mm) > 0.05;
  const wp = worstPose(D.poses);   // 导出姿态行：坏/旧读数没有 poses[0] 也不白屏
  $('stats').innerHTML =
    `<div class="row"><span>数据</span><b style="font-weight:400">${esc((D.glb || D.source || '').split(/[\\/]/).pop())}${D.mode === 'structure' ? '（结构模式）' : ''}</b></div>` +
    row('归属', `<b style="color:${_dm.asset === curAsset?.dir ? '#7bd88f' : '#ffb347'}">${esc(_dm.asset || '未知')}</b>${_dm.asset === curAsset?.dir ? '' : ' ⚠ 与当前资产不一致'}`) +
    row('gate', gate, `mm（${gateSrc}·身高 ${D.height_m ?? _ga?.height_m ?? '?'}m × 0.9%）`) +
    (gateDiff ? `<div class="row"><span>口径差</span><b class="warn">本页比率按读数 gate ${D.gate_mm}mm ≠ 指针件 ${_ga.gate_mm}mm</b></div>` : '') +
    row('探针', `${_dm.probe_name ? esc(_dm.probe_name) : '无'}${_dm.skips ? ` <span class="warn">跳过 ${_dm.skips}</span>` : ''}`) +
    row('顶点', D.n_verts.toLocaleString()) +
    row('连通块', D.component_count ?? '—') +
    row('接缝对（静息）', (D.seam_pairs_total ?? 0).toLocaleString()) +
    row('最坏滑移', seamWorst, seamFull ? `全量真值 · 超线对 ${(D.seam_over_total ?? 0).toLocaleString()}` : '仅导出样本最大（老读数；重出 defect 出全量）') +
    row('变形快照', D.poses.filter(p => p.posed_positions).length, '姿态（变形形态层）') +
    (D.poses.length
      ? row('导出姿态', `${D.poses.length}｜最坏 <span style="color:${sevCss(wp?.max_mm)}">${fmtMm(wp?.max_mm)}</span>`,
            'mm / ' + (wp?.over ?? '—') + ' 边')
      : `<div class="row"><span>导出姿态</span><b style="font-weight:400">${_dm.poses_selected
          ? `<span class="warn">清单 ${_dm.poses_selected} 条却 0 跑成（探针骨架与本件骨名对不上，空读数≠无超线）</span>`
          : '无（结构模式）'}</b></div>`) +
    `<div class="row"><span>读数时点</span><b style="font-weight:400">${_dm.mtime ? when(_dm.mtime) : '—'}</b></div>`;
  $('poseCount').textContent = String(D.poses.length);
  syncStatsLive();
}
  // 163：概览与读数表同源——stats 一变（换读数/换资产/空态）概览就跟着重算
  renderDefectOverview();
  renderPoseBar();
}

function focusWorst(p) {
  const rec = p.edges[0];
  if (!rec || !pos || !pos.length) return;
  const mid = new THREE.Vector3((pos[rec[0] * 3] + pos[rec[1] * 3]) / 2,
    (pos[rec[0] * 3 + 1] + pos[rec[1] * 3 + 1]) / 2, (pos[rec[0] * 3 + 2] + pos[rec[1] * 3 + 2]) / 2);
  const dir = camera.position.clone().sub(controls.target).normalize();
  // 163：0.55×radius 会把镜头怼到脸上（只剩头肩，病灶反而看不到）——收到 1.75×，
  // 效果是「整个模型仍可见 + 最坏边居中」，与 frameCamera 的全身取景同一量级。
  // 目标点取模型中心与病灶中点的 0.55 混合：纯病灶会让模型偏出画面右侧。
  const focus = center.clone().lerp(mid, .55);
  controls.target.copy(focus);
  camera.position.copy(focus).add(dir.multiplyScalar(radius * 1.75));
}

/* ---------- 开关（一次注册：闭包读的是 let 绑定，换数据后自动指向新件） ---------- */
$('tMesh').onchange = e => { if (mesh) mesh.visible = e.target.checked; };
// 744：表面着色改 dmode 单选组——radio 自带互斥，change 走 setDMode（不再读 tHeat/tComp/tSus 复选框）
document.querySelectorAll('input[name="dmode"]').forEach(r => r.onchange = () => setDMode(r.value));
$('tWire').onchange = e => { if (wire) wire.visible = e.target.checked; };
$('tDef').onchange = () => { if (defLines) defLines.visible = $('tDef').checked; renderDefLegend(); };
$('tSeam').onchange = () => { const on = $('tSeam').checked;
  if (seamLines) seamLines.visible = on; if (seamPoints) seamPoints.visible = on;   // 154 §六：同壳线与跨件点同属「接缝」图层，开关要管住两个
  renderDefLegend();
};
$('tAll').onchange = () => rebuildOverlay();
/* 166：读数表筛选只改「看得见哪些行」，不改口径——表头仍同时披露真实总数与导出样本。
   进/出 tab 会重画（setDefectTab），换姿态在 3D tab 上点，回表时自然是新的命中集。 */
for (const id of EDGE_FILTER_IDS) {
  const el = $(id);
  if (el) el.onchange = () => { renderEdgeTable(); emitState(); };
}
$('tPosed').onchange = e => {
  if (!posed) return;
  posed.visible = e.target.checked;
  if (e.target.checked) {
    // 优先跟随当前选中姿态，其无快照则退 rest
    setPosed(D.poses[selPose]?.posed_positions ? selPose : -1);
    rebuildOverlay();          // 叠加线换位置源重画
  } else {
    setPosed(-1); rebuildOverlay();
  }
  renderDefLegend();
};
$('tXray').onchange = e => {
  for (const m of [matClay, matHeat]) {
    if (!m) continue;
    m.transparent = e.target.checked; m.opacity = e.target.checked ? .3 : 1;
    m.depthWrite = !e.target.checked; m.needsUpdate = true;
  }
  stage.grid.visible = !e.target.checked;
};

/* ---------- 拾取：屏幕空间最近叠加边 ---------- */
const tip = $('tip');
let downXY = null;
canvas.addEventListener('pointerdown', e => downXY = [e.clientX, e.clientY]);
canvas.addEventListener('pointerup', e => {
  if (!downXY || Math.hypot(e.clientX - downXY[0], e.clientY - downXY[1]) > 4) return;
  // 162：白模单版页走射线拾取件 → 指导栏显示该件判据；形变页仍走下面的叠加边拾取。
  if (whiteStageActive() && D.generated_kind === 'obj_three' && mesh) {
    const rect = canvas.getBoundingClientRect();
    const ndc = new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1,
      -((e.clientY - rect.top) / rect.height) * 2 + 1);
    const rc = new THREE.Raycaster();
    rc.setFromCamera(ndc, camera);
    const hit = rc.intersectObject(mesh, false)[0];
    const vi = hit?.face?.a;
    const ci = vi != null ? D.components?.[vi] : null;
    _vPicked = ci ?? null;
    renderVariantGuide(_vPicked);
    // 2026-12-04：UV 密度模式下点 3D 面 → 反查该面第一个角顶点的 UV 落点，高亮 2D 岛。
    if (vMode === 'uvdensity' && vi != null && !$('uv2dFloat').hidden && uv2dBase) {
      let f = -1;
      for (let t = 0; t < D.triangles.length; t += 3)
        if (D.triangles[t] === vi || D.triangles[t + 1] === vi || D.triangles[t + 2] === vi) { f = t / 3; break; }
      if (f >= 0) {
        const p = D.uvs[vi];
        uv2dPaint(f); uv2dShowHi(f);
        const info = $('uv2dInfo');
        if (info) info.innerHTML = `3D 点选 → UV 面 <b>#${f}</b> · (${p ? p[0].toFixed(3) : '?'}, ${p ? p[1].toFixed(3) : '?'})`;
      }
    }
    return;
  }
  if (!pos || !pos.length) return;
  const rect = canvas.getBoundingClientRect();
  const mx = e.clientX - rect.left, my = e.clientY - rect.top;
  const v = new THREE.Vector3();
  let best = null;
  for (const r of current) {
    v.set((pos[r.a * 3] + pos[r.b * 3]) / 2, (pos[r.a * 3 + 1] + pos[r.b * 3 + 1]) / 2,
      (pos[r.a * 3 + 2] + pos[r.b * 3 + 2]) / 2).project(camera);
    if (v.z > 1) continue;
    const d = Math.hypot((v.x * .5 + .5) * rect.width - mx, (-v.y * .5 + .5) * rect.height - my);
    if (d < 14 && (!best || d < best.d)) best = { r, d };
  }
  if (!best) { tip.style.display = 'none'; if (marker) marker.visible = false; return; }
  const r = best.r;
  if (marker) {
    marker.position.set((pos[r.a * 3] + pos[r.b * 3]) / 2, (pos[r.a * 3 + 1] + pos[r.b * 3 + 1]) / 2,
      (pos[r.a * 3 + 2] + pos[r.b * 3 + 2]) / 2);
    marker.visible = true;
  }
  const poseTag = poseLabel(r.pose);
  // 骨归因：动作帧导出带 {bone, acc_mm, edges}，静态姿态扫描只有骨名串——
  // 旧写法一律按对象取，静态读数上就渲染成「undefinedmm/undefined边」。
  const attrib = (r.pose.bones && r.pose.bones.length)
    ? '<div class="warn">本帧骨归因：' + r.pose.bones.slice(0, 4).map(b => {
        const name = esc(boneName(b));
        return typeof b === 'string'
          ? `<b>${name}</b>` : `<b>${name}</b> ${fmtMm(b.acc_mm)}mm/${b.edges}边`;
      }).join(' · ') + '</div>' : '';
  tip.innerHTML = r.type === 'deform'
    ? `<div class="t">形变超线边 ${fmtMm(r.mm)}mm（${(r.mm / gate).toFixed(1)}×gate）</div>`
      + `姿态：${esc(poseTag)}<br>两端主导骨：<b>${esc(r.domA || '—')}</b> | <b>${esc(r.domB || '—')}</b>`
      + (r.domA !== r.domB ? `<div class="warn">两端不同骨 → 错绑/边界嫌疑</div>` : '')
      + attrib
    : `<div class="t">接缝滑移 ${fmtMm(r.mm)}mm · ${r.same ? '同壳（可见裂口）' : '跨件'}</div>`
      + `姿态：${esc(poseTag)}<br>两侧主导骨：<b>${esc(r.domA || '—')}</b> | <b>${esc(r.domB || '—')}</b>`;
  tip.style.display = 'block';
  tip.style.left = Math.min(e.clientX + 14, innerWidth - 300) + 'px';
  tip.style.top = (e.clientY + 14) + 'px';
});

/* ---------- 四版同看（A）：单 renderer + scissor 四象限，四 scene 共享一个相机 ----------
   每版几何各自归一化到中心原点、单位半径 → 同一相机转/缩天然同步，
   不新建 WebGL 上下文，也不吃 GLB（obj_three 纯 Python JSON 同 schema）。 */
let quadScenes = [], quadMeta = [], quadOn = false;
function disposeQuad() {
  for (const sc of quadScenes) sc.traverse(o => {
    if (o.geometry) o.geometry.dispose();
    if (o.material) o.material.dispose();
  });
  quadScenes = []; quadMeta = [];
}
function makeQuadScene(js, v) {
  const sc = new THREE.Scene();
  sc.background = new THREE.Color(0x0d1117);
  sc.add(new THREE.HemisphereLight(0xdfe8f2, 0x2a2622, 1.1));
  const sun = new THREE.DirectionalLight(0xffffff, 1.4);
  sun.position.set(1.5, 2.5, 1.2); sc.add(sun);
  sc.add(new THREE.GridHelper(2, 20, 0x2a323d, 0x20262e));
  if (!js?.positions?.length || !js.triangles?.length) return sc;
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(js.positions.flat()), 3));
  g.setIndex(js.triangles.flat());
  g.computeVertexNormals(); g.computeBoundingBox();
  const c = g.boundingBox.getCenter(new THREE.Vector3());
  const r = g.boundingBox.getSize(new THREE.Vector3()).length() / 2 || 1;
  const a = g.attributes.position.array;
  for (let i = 0; i < a.length; i += 3) {
    a[i] = (a[i] - c.x) / r; a[i + 1] = (a[i + 1] - c.y) / r; a[i + 2] = (a[i + 2] - c.z) / r;
  }
  g.attributes.position.needsUpdate = true; g.computeVertexNormals();
  // 分色可视化：复用 part_peek 的 suspect（已在 obj_three 铺成逐顶点 0/1），不新算指标
  const n = js.n_verts || js.positions.length;
  const col = new Float32Array(n * 3);
  const ok = new THREE.Color(0x3a5c46), bad = new THREE.Color(SUS_COLOR);
  for (let i = 0; i < n; i++) {
    const cc = js.suspect?.[i] ? bad : ok;
    col[i * 3] = cc.r; col[i * 3 + 1] = cc.g; col[i * 3 + 2] = cc.b;
  }
  g.setAttribute('color', new THREE.BufferAttribute(col, 3));
  sc.add(new THREE.Mesh(g, new THREE.MeshStandardMaterial({
    vertexColors: true, roughness: .85, metalness: 0, flatShading: true, side: THREE.DoubleSide })));
  return sc;
}
function exitQuad() {
  if (!quadOn) return;
  quadOn = false;
  $('viewport').classList.remove('quad-on');
  // quadBtn 是固定标签的 tab（4模同框），高亮由 setVariantTab 管，这里不改文本/属性
  $('v3dSummary').innerHTML = quadMeta.length ? '已退出对比。点「3D」tab 看单版。' : '—';
  disposeQuad();
  renderer.setScissorTest(false);
  requestAnimationFrame(resize);
}
async function toggleQuad() {
  if (quadOn) return exitQuad();
  const dir = curAsset?.dir;
  if (!dir) return toast('先在顶栏选资产');
  const pm = await partmap(dir);
  // 生成源过滤（R27）：4模同框也只能比当前源的版本，不能把别源模型拉进来。
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  const pool = (pm?.variants || []).filter(v => v.registered && !v.broken);
  const vs = (gen ? pool.filter(v => v.dir === gen.dir) : pool).slice(0, 4);
  if (_vGateState.quad === false) return toast('当前生成源不足 2 版，无法 4模同框');
  if (!vs.length) return toast('没有已登记的白模变体（先跑 variant_scan）');
  $('quadBtn').disabled = true;
  toast('四版同看：正在取 4 份白模读数…');
  try {
    const jsons = await Promise.all(vs.map(v => {
      const url = `/api/obj-three?dir=${encodeURIComponent(dir)}&obj=${encodeURIComponent(v.name)}`;
      return cachedJson('objthree', url, url);   // 取不到给 null：makeQuadScene 自己有「无读数就空场景」的分支
    }));
    disposeQuad();
    jsons.forEach((j, i) => { quadScenes.push(makeQuadScene(j, vs[i])); quadMeta.push(vs[i]); });
    $('quadLabels').innerHTML = vs.map(v => `<div class="qlabel">${esc(stemOf(v.name))}
      <small>件 ${v.n_parts ?? '—'} · 可疑 ${v.n_suspect ?? 0} · ${(v.verts ?? 0).toLocaleString()}v</small></div>`).join('');
    // 取景距离 2.9 → 3.75：2.9 时单位半径人体会占满单元格高度，头顶/裙摆被四象限边界裁掉
    //（2026-12-01 GUI 实测，GLB 变体四版同框贴顶）；3.75 约为单元格高度的 65%，全身可见。
    camera.position.set(2.2, .55, 3.0); controls.target.set(0, 0, 0); controls.update();
    quadOn = true;
    borrow3DToVariant();
    $('viewport').classList.add('quad-on');
    $('v3dSummary').innerHTML = `<b style="color:var(--tx)">四版对比</b><br>${vs.length} 版并排 · 同步转/缩<br>
      <span style="color:var(--dim)">每版独立归一化取景；颜色 = part_peek suspect（不新算指标）</span>`;
    requestAnimationFrame(resize);
    toast('四版同看已开：拖任一处，四版同步转');
  } catch (e) {
    vlog('quad', false, String(e));
    toast('四版同看失败：' + String(e).slice(0, 60));
  } finally { $('quadBtn').disabled = _vGateState.quad === false; }  // 恢复门控态，别把能力禁用抹掉
}
// quadBtn 的 onclick 在四 tab 段统一绑定（进/出 4模同框都走 setVariantTab），此处不再覆盖

/* 相机取景 resize / addEventListener('resize') 已随拆分第二批进 js/stage3d.js（见文件头 createStage）；
   首次 resize 从本行位置提前到 createStage 内——读的是同一 #viewport 静态布局，无数值差。 */

/* ---------- AI 契约：结构化状态快照（152）----------
   脚本别去猜 DOM 结构：读 window.__V.snapshot()（或 window.__viewerState）拿一份 JSON。
   Runtime.evaluate → JSON.stringify(window.__V.snapshot())
   字段与 URL 参数一一对应（tab/data/pose/off ↔ 快照同名字段），快照反过来也能当深链用。 */
function snapshot() {
  return {
    ready: !!window.__viewerReady,
    asset: curAsset ? curAsset.dir : null,
    asset_status: curAsset ? curAsset.status : null,
    // 208：归属三元组 asset/outfit/gen——顶栏与 URL 都有这三件，快照此前只给 asset，
    // 脚本无法回答「现在看的是哪套衣服/哪个生成源」，只能去解析 URL 字符串。
    outfit: curOutfit || null,
    // 12-04：当前加载的形变读数与顶栏服装是否同套——AI/脚本不再自己解析文件名判断挂错。
    data_outfit: (metas || []).find(m => m.file === DATA)?.outfit || null,
    data_cross_outfit: dataOwnership().crossOutfit,
    gen: curGen || null,
    tab: curTab,
    vtab: curTab === 'variant' ? vTab : null,
    utab: curTab === 'uv' ? pageTabs.active() : null,
    vmode: curTab === 'variant' && vTab === '3d' ? vMode : null,
    // 744：形变页表面着色单选——含回落态（选了 comp/sus 但本读数无该数据 → effDMode 回落 heat），
    // 脚本据此区分「真热力」与「comp 无数据被迫回落」。
    dmode: curTab === 'defect' ? effDMode() : null,
    data: DATA || null,
    // R41-F3：读数归属三元组（与 #dWarn 同源 dataOwnership()）——脚本读跨资产读数不必自算：
    // data_owner=读数归属资产目录（null=认不出），data_foreign=true 时下方数字/3D 属于别人。
    data_owner: dataOwnership().owner,
    data_foreign: dataOwnership().foreign,
    // 本页数字是**诊断读数**不是交付判词（docs/193 F16）；交付只认 asset.json 的
    // known_limits/over_total。给机读枚举，AI 别把 poses[].over 当验收结论。
    caliber: 'diagnostic',
    // R41-F3：S3.5 桥卡的机读镜像（uv.js renderS35Bridge 写入 window.__S35）——
    // 人点过的三态裁定是共享状态，脚本答「五项观感还差哪几项」不必解析 DOM。
    // 归属守卫：只认当前资产的镜像；切资产后没重渲染过 UV 页时旧镜像必须显式 null，
    // 别让脚本把上一件的 fv_* 结论当本件（与 data_owner 同族的跨资产误读）。
    s35: (window.__S35 && curAsset && window.__S35.asset === curAsset.dir) ? window.__S35 : null,
    gate_mm: gate,
    gate_src: gateSrc,
    sel_pose: selPose,
    pose_count: D.poses.length,
    // 195/F17：poses 摘要带主骨——脚本答「哪根骨最坏」不必再解析 #edgeTable 文本（与 poseBar 人工侧同口径）
    // R24 收口：seam_over = 该姿态全量超线接缝对数（真值，新导出器才带；老读数 undefined → null，与页面「—」同口径）
    poses: D.poses.map((p, i) => ({ i, label: poseLabel(p), max_mm: p.max_mm, over: p.over,
      seam_over: p.seam_over ?? null,
      bone: (p.bones && p.bones.length) ? boneName(p.bones[0]) : null })),
    // R24：资产级判定块的机读摘要（与 #dAssetLevel 渲染同源）——脚本答「这资产骨悬空/接缝错位/结构病」
    // 不用去解析 dlvl-* DOM；全 null/空 = 该资产无对应读数（空态显形，不冒充「无病」）
    asset_level: curAsset ? {
      dir: curAsset.dir,
      bone_axis: (curAsset.bone_axis || []).map(b => ({ bone: b.bone, outside: b.outside,
        stations: b.stations, max_dist_mm: b.max_dist_mm })),
      seam_slip: curAsset.seam_slip ? {
        file: curAsset.seam_slip.file, pointer_match: curAsset.seam_slip.pointer_match,
        max_mm: (curAsset.seam_slip.worst || [])[0]?.max_mm ?? null,
        p95_mm: (curAsset.seam_slip.worst || [])[0]?.p95_mm ?? null,
        in_over: (curAsset.seam_slip.worst || [])[0]?.in_over ?? 0,
        cross_over: (curAsset.seam_slip.worst || [])[0]?.cross_over ?? 0,
        over_gate: curAsset.seam_slip.over_gate } : null,
      glb_gate: curAsset.glb_gate_brief ? { verdict: curAsset.glb_gate_brief.verdict,
        findings: (curAsset.glb_gate_brief.findings || []).map(f => ({ level: f.level, code: f.code })) } : null,
    } : null,
    // R24 收口：接缝全量真值机读（新导出器才带；老读数为 null → 脚本按「仅样本」降级，与卡上标注同口径）
    seam_truth: {
      full: seamFull,
      worst_mm: D.seam_worst_mm != null ? D.seam_worst_mm : null,
      over_total: D.seam_over_total ?? null,
      sample_worst_mm: (() => { const m = allRecords.filter(r => r.type === 'seam').map(r => r.mm);
        return m.length ? Math.max(...m) : null; })(),
      sample_count: allRecords.filter(r => r.type === 'seam').length,
    },
    layers: Object.fromEntries(TOGGLE_IDS.map(id => [id, !!($(id) && $(id).checked)])),
    visible: {
      records: current.length,
      deform: current.filter(r => r.type === 'deform').length,
      seam: current.filter(r => r.type === 'seam').length,
    },
    edges_total: allRecords.length,
    edges_listed: Math.min(allRecords.length, EDGE_LIMIT),
    // 166：样本数（edges_total）不是总数——脚本要能直接拿到探针真值与当前筛选命中数
    edges_true_total: edgeTotals().overTrue,
    edges_filtered: edgeFiltered().length,
    edge_filters: edgeFilters(),
    // 194：锐评台账页的取数与筛选状态（脚本要能读「命中多少条 / 是不是读不到台账」）
    crit: critSnap(),
    url: location.search,
    vlog_tail: (window.__vlog || []).slice(-5),
  };
}
const emitState = () => {
  const s = snapshot();
  window.__viewerState = s;
  console.info('[viewer-state] ' + JSON.stringify(s));
  return s;
};
emitStateHook = emitState;   // 延迟绑定完成：setAsset / setOutfit / refreshStat 等前置出口现在能安全刷新快照

window.__V = {
  counts: () => ({
    records: current.length,
    def: defLines ? defLines.geometry.attributes.position.count / 2 : 0,
    seam: seamLines ? seamLines.geometry.attributes.position.count / 2 : 0,
    seamCross: seamPoints ? seamPoints.geometry.attributes.position.count / 2 : 0,
    defVisible: defLines ? defLines.visible : null,
    seamVisible: seamLines ? seamLines.visible : null,
    data: DATA, verts: D.n_verts || 0, gate,
  }),
  sampleDef: () => current.filter(r => r.type === 'deform').slice(0, 3)
    .map(r => ({ a: r.a, b: r.b, mm: r.mm,
      pa: [...pos.slice(r.a * 3, r.a * 3 + 3)], pb: [...pos.slice(r.b * 3, r.b * 3 + 3)] })),
  switchData,
  // 帧计数：验证「换数据后循环仍在渲染」——黑屏/循环停摆光看 DOM 是看不出来的
  renderCalls: () => renderer.info.render.calls,
  /* 152/AI 契约 */
  snapshot,
  json: () => JSON.stringify(snapshot()),
  // 程序化选姿态：脚本不用去点 DOM（点了还得回读 class 判断有没有生效）
  setPose: (i) => {
    if (!Number.isInteger(i) || i < 0 || i >= D.poses.length) return false;
    selPose = i; markSel();
    if ($('tAll').checked) $('tAll').checked = false;   // 166：与点击同口径，脚本选姿态也退出并集
    rebuildOverlay();
    syncUrl();   // 208：快照由 syncUrl 统一刷新
    return window.__viewerState;
  },
  // 页面上现存的全部 testid（运行时自证：闸门说有的，这里必须真能读出来）
  testids: () => [...document.querySelectorAll('[data-testid]')].map(e => e.getAttribute('data-testid')),
};

/* ---------- 首屏（R13-F7：数据层与场景层分开，之后换读数走 switchData） ---------- */
marker = new THREE.Mesh(new THREE.SphereGeometry(.01, 12, 8),
  new THREE.MeshBasicMaterial({ color: 0xffffff }));
marker.visible = false;
scene.add(marker);

await loadJson(DATA);
recomputeGate();
applyData();
renderStats();
_dReady = true;       // 163：数据层就绪后才允许 tab 渲染内容（早期 showPane 只切壳，避免读未初始化的 gate/seam）
wireDefectTabs();     // 163：tab 点击/漫游接线只跑一次，且顺手对账 D_TAB_SPECS ↔ DOM
pageTabs.wire();      // 12-04：标题栏页内 tab 方向键漫游（素材页 refs/new）
/* P0：UV 就地 3D 的工具条按钮。关闭必须走 releaseViewport()（按 borrower 归还），
   不能直接 display:none——那会让活渲染器留在隐藏宿主里空转。 */
(function wireUV3DControls() {
  const close = $('uv3dClose'), clay = $('uv3dClay'), dens = $('uv3dDensity');
  if (close) close.onclick = () => { releaseViewport(); requestAnimationFrame(resize); };
  if (clay) clay.onclick = () => setVMode('clay');
  if (dens) dens.onclick = () => setVMode('uvdensity');
  const aClose = $('uvArea3dClose');
  if (aClose) aClose.onclick = () => { releaseViewport(); requestAnimationFrame(resize); };
  for (const [id, view] of [['uvAreaFront', 'front'], ['uvAreaSide', 'side'], ['uvAreaTop', 'top']]) {
    const b = $(id); if (b) b.onclick = () => setAreaView(view);
  }
  const anClose = $('anim3dClose');
  if (anClose) anClose.onclick = () => { releaseViewport(); requestAnimationFrame(resize); };
  if ($('anim3dHeat')) $('anim3dHeat').onclick = () => setDMode('heat');
  if ($('anim3dClay')) $('anim3dClay').onclick = () => setDMode('clay');
})();
setDefectTab(dTab);
renderSourcesHook();   // 首屏的 renderSources 跑在 loadJson 之前，DATA/归属注记要按真数据重画一次（R13-F7）
renderer.setAnimationLoop(() => {
  /* 视口不可见 = 一帧都不打（2026-12-01 实测）：#viewport 藏在 display:none 的 pane 里时，
     台账页空转 5s 仍发 13,952 次 GL draw（≈46 draw/帧、303 帧）——画面上没有它，GPU 却满帧跑。
     判据只用 offsetParent（可见性由浏览器算，pane 隐藏 / 子 tab 隐藏 / 视口借还三条路径一次覆盖）；
     循环里不写 DOM，布局是干净的，这次读取不触发强制重排。 */
  const vp = $('viewport');
  if (!vp || vp.offsetParent === null) return;
  controls.update();
  if (quadOn && quadScenes.length) {
    // 单 canvas 四象限：每个 scene 独立渲染到一块 scissor 区，共用一个相机 = 镜头天然同步
    const w = renderer.domElement.width / devicePixelRatio, h = renderer.domElement.height / devicePixelRatio;
    const hw = Math.floor(w / 2), hh = Math.floor(h / 2);
    camera.aspect = hw / hh; camera.updateProjectionMatrix();
    renderer.setScissorTest(true);
    quadScenes.forEach((sc, i) => {
      const x = (i % 2) * hw, y = (1 - Math.floor(i / 2)) * hh;  // WebGL y 从下往上
      renderer.setViewport(x, y, hw, hh);
      renderer.setScissor(x, y, hw, hh);
      renderer.render(sc, camera);
    });
    renderer.setScissorTest(false);
    renderer.setViewport(0, 0, w, h);
  } else renderer.render(scene, camera);
});
// 152：首屏就绪信号 + 首份状态快照（脚本等 window.__viewerReady 再动手，不用 sleep 猜）
window.__viewerReady = true;
emitState();
console.log('[viewer] defect data:', DATA, (D.poses?.length || 0) + ' poses');   // 整包 D 数 MB，别灌控制台
