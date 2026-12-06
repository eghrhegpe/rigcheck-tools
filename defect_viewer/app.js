/* 资产控制台的前端：把 /api 的读数铺成"左栏阶段轴 + 各页视图"，并维护那一个 3D 视口。 */
import * as THREE from 'three';
import { esc, fmtMm, boneName, TOGGLE_IDS, D_MODES, when, normalizeD, emptyD, deformOver,
  RENDER_ROLE, renderOf, imgTag, statusClass, statusLabel, stemOf,
  worstPose, ratioOf, deformPeak, overLinePoses, flagsBy, sevHex,
  critQueueSort, critAgeText, critAgeClass, critPlanSummary, critSettleCmd, critAssetsInline,
  boneAxisHtml, seamSlipHtml, glbGateBriefHtml } from './js/util.js';
import { createStage } from './js/stage3d.js';
import { createPageTabHost } from './js/page_tabs.js';
import { cacheGet, cacheSet, cacheAge, clearCaches, cacheDel, cachedJson, cacheEpoch, isErrorPayload } from './js/cache.js';
import { fetchJson } from './js/fetch_json.js';
import { STAGE_MIN, STAGE_CMD, PANESET, PAGE_META, D_TAB_SPECS, D_TAB_BY_KEY,
  V_TAB_SPECS, V_TABS, V_TAB_BY_KEY, VMIRROR, ROLE_LABEL, REF_ORDER, BAND5, BAND_EDGES,
  C_TAB_SPECS, C_TAB_BY_KEY,
  BONES_MIN, BUDGET_TIERS,
  RATIO_BAND_SMOOTH, RATIO_BAND_DOABLE, RATIO_BAND_HARD_SPLIT,
  glbStemOf, jsonStemOf, MATCH_NOTE, matchNote, STOPS, SEV_HEX,
  FLAG_SPEC, FLAG_NAME, FLAG_COLOR, flagCodeOf, partActionOf, PART_ACTIONS, PART_ACTION_LABELS, partActionWeight, VOL_NA,
  TOPO_NAME, PART_TERMS, partTerm, vModeAllowed } from './js/configs.js';
import { createUi } from './js/ui.js';
import { matchAssetDefect as _matchAssetDefect } from './js/match.js';
import { pickUvPreviewVariant } from './js/uv_preview.js';
import { createUvPane } from './js/uv.js';
import { createTexturePane } from './js/texture.js';
import { poseChartHtml } from './js/pose_chart.js';
import { poseOrder, poseRowView, poseMatches } from './js/pose_rows.js';
import { statsRows, statsRowHtml } from './js/stats_rows.js';
import { seamSummary, poseSummary, gateSummary } from './js/defect_summary.js';
import { groupSources, sourceTag, groupLabel, sourceCard } from './js/source_picker.js';
import { statsEmpty } from './js/empty_stats.js';
import { multipartRow, flagChipsHtml, multipartSummaryHtml, semTargetIndex } from './js/multipart_join.js';
import { createDefectTabs } from './js/defect_tabs.js';
import { createVariantReads } from './js/variant_reads.js';
import { createCritPanel } from './js/crit_panel.js';

let q = new URLSearchParams(location.search);
const Q_INIT = new URLSearchParams(location.search);
let _setAssetFirstCall = true;
const $ = id => document.getElementById(id);

const _statP = fetchJson('/api/status', { timeout: 12000 }).catch(() => null);
// 启动期两请求并行：status 冷启动约 5s，datasources 不必等它。
const _metasP = fetchJson('/api/datasources', { timeout: 12000 }).catch(() => null);

let DATA = q.get('data') || '';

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
window.addEventListener('error', ev => vlog('uncaught ' + (ev.message || ''), false, ev.error || ev.message));
window.addEventListener('unhandledrejection', ev => vlog('unhandledrejection', false, ev.reason));

let D = emptyD(), gate = 9, gateSrc = '缺省';
let _switchSeq = 0;
// 2026-12-06：页面级代次号。switchData 只守 D/DATA；各 pane 自己的
// refimgs/partmap/partjson/texture 请求仍可能在 await 后写旧 DOM。
let _refRenderSeq = 0, _partRenderSeq = 0, _vRenderSeq = 0, _vPickSeq = 0;
// 3D 预览共用 #viewport，所有 open* 共用一个意图代次。
let _previewSeq = 0;
let _statRefreshSeq = 0, _metasSeq = 0;
let _dataCtrl = null;   // switchData 的旧大 JSON 请求：新切换直接 abort，不靠 seq 空跑

async function loadJson(url, token = null, signal = null) {
  const current = () => token === null || token === _switchSeq;
  if (!current()) return false;
  if (!url) {
    D = Object.assign(emptyD(), { no_source: true });
    const e = statsEmpty({ D, DATA: '', curAsset, metas });
    if (e) $('stats').textContent = e.text;
    return true;
  }
  $('stats').textContent = '正在加载数据…（defect json 可达数 MB）';
  const epoch = cacheEpoch();
  try {
    const cachable = url.startsWith('/_rigcheck/reports/');
    const hit = cachable && cacheGet('defect', url);
    if (hit) {
      if (!current() || epoch !== cacheEpoch()) return false;
      D = normalizeD(hit);
      return true;
    }
    const doc = await fetchJson(url, { timeout: 20000, signal });
    if (!current() || epoch !== cacheEpoch()) return false;
    if (cachable) cacheSet('defect', url, doc);
    D = normalizeD(doc);
    return true;
  } catch (e) {
    if (!current() || epoch !== cacheEpoch() || signal?.aborted) return false;
    D = Object.assign(emptyD(), { load_error: String(e) });
    const em = statsEmpty({ D, DATA: url, curAsset, metas, esc });
    if (em) $('stats').textContent = em.text;
    return true;
  }
}

const _stat0 = await _statP;
let stat = _stat0;
const _urlAsset = (_stat0?.assets || []).find(a => a.dir === q.get('asset')) || null;
const sevCss = (mm, g = gate) => sevHex(mm, g) || 'var(--dim)';
let metas = await _metasP;
const apiOK = metas !== null;
async function metasFresh() {
  const seq = ++_metasSeq;
  const ms = await fetchJson('/api/datasources', { timeout: 12000 });
  if (seq !== _metasSeq) return metas;   // 旧请求晚到不能盖掉新资产表
  if (Array.isArray(ms)) metas = ms;
  return metas;
}

/* 左栏是阶段轴：点哪一段看哪一段，灰的是还没产出。 */
let curAsset = null, curNext = '', curTab = 'overview', ledSec = 'assets';
let dTab = 'overview', _d3dAutoFocused = false, _dReady = false;
let curOutfit = null, curGen = null;
let uvTabInit = null;
function startTabFromUrl() {
  const t = q.get('tab');
  if (t === 'part') { vTab = 'parts'; return 'variant'; }
  if (t === 'texture') { uvTabInit = 'texture'; return 'uv'; }
  const vt = q.get('vtab');
  if (t === 'variant' && V_TABS.includes(vt)) vTab = vt;
  const dt = q.get('dtab');
  if (t === 'defect' && D_TAB_BY_KEY[dt]) dTab = dt;
  const vm = q.get('vmode');
  if (vm && vModeAllowed('variant', vm)) {
    vMode = vm;
    _vModeByStage.variant = vm;   // 写回本页槽：openVariant3D 进页时会按槽归位，不写回会覆盖深链
    document.querySelectorAll('input[name="vMode"]').forEach(r => {
      const on = r.value === vm;
      r.checked = on;
      r.closest('label')?.classList.toggle('on', on);
    });
  }
  return t;
}
function showPane(k) {
  const leavingVariant = curTab === 'variant' && k !== 'variant';
  const leavingBorrowed = k !== curTab && (curTab === 'uv' || curTab === 'anim');
  curTab = k;
  document.querySelectorAll('#rail button[data-tab]').forEach(x => {
    const on = x.dataset.tab === k;
    x.classList.toggle('active', on);
    if (on) x.setAttribute('aria-current', 'page');
    else x.removeAttribute('aria-current');
  });
  for (const p of PANESET) {
    const el = $('pane-' + p);
    const flex = p === 'ledger' || p === 'defect' ||
      (p === 'variant' && $('v3dHost') && !$('v3dHost').hidden);  // 变体页 3D 态改用 flex 列（顶部让位）
    if (el) el.style.display = (p === k) ? (flex ? 'flex' : 'block') : 'none';
  }
  if (leavingVariant || leavingBorrowed) {
    if (leavingVariant && typeof exitQuad === 'function') exitQuad();
    releaseViewport();
    if (k === 'defect') setStageLayers('defect');
  }
  renderPageHeader();
  if (k === 'refimg' || k === 'uv') setPageTab(pageTabs.active());
  if (k === 'defect') setDefectTab(dTab);
  if (k === 'defect' || (k === 'variant' && $('v3dHost') && !$('v3dHost').hidden)) requestAnimationFrame(resize);
  emitStateHook();
}

async function openUVDensityPreview() {
  const seq = ++_previewSeq;
  const dir = curAsset?.dir;
  const outfit = curOutfit;
  const isCurrent = () => seq === _previewSeq && dir === curAsset?.dir && outfit === curOutfit;
  if (!dir) { toast('先选择资产'); return; }
  const pm = await partmap(dir);
  if (!isCurrent()) return;
  if (!pm || pm.error) { toast('变体清单读取失败：' + (pm?.error || 'unknown')); return; }
  const vs = (pm?.variants || []).filter(v => !v.broken
    && (v.format === 'obj' || /\.obj$/i.test(String(v.name || ''))));
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  const { pool, uvObj } = pickUvPreviewVariant(vs, curOutfit, gen?.dir);
  if (!pool.length) { toast('当前服装/生成源下没有可用 OBJ 变体，3D 密度预览无件可开'); return; }
  if (!uvObj) { toast('当前服装/生成源下没有智能 UV 件（目录名需含「智能UV」或 OBJ 名含 uv）'); return; }
  if (curTab !== 'uv') showPane('uv');
  setPageTab('read');   // 宿主在判读 tab；从别的 tab 调入口也要先回到这里
  const ok = await switchData(`/api/obj-three?dir=${encodeURIComponent(dir)}&obj=${encodeURIComponent(uvObj.name)}`);
  if (!ok || !isCurrent()) return;
  if (D.load_error) { toast('这件 3D 读数加载失败：' + D.load_error); return; }
  if (!borrowViewport($('uv3dHost'), 'uv')) { toast('3D 视口被其他预览占用，先收起再试'); return; }
  const nm = $('uv3dName'), mt = $('uv3dMeta');
  if (nm) nm.textContent = stemOf(uvObj.name);
  const nFace = Number(D.n_faces || D.faces || 0);
  if (mt) mt.textContent = `${nFace.toLocaleString()} 面 · ${(D.uvs || []).length.toLocaleString()} vt · 读数 obj_three`;
  setStageLayers('variant');   // 白模图层（不碰形变图层）
  setVMode('uvdensity');
  setVariantView('front');
  requestAnimationFrame(resize);
  $('uv3dHost')?.scrollIntoView({ block: 'nearest' });
}

function paintAreaShells(focusShell = null) {
  if (!area3dAttr || !D || !Array.isArray(D.vertex_shell) || !Array.isArray(D.shells)) return;
  const arr = area3dAttr.array, tmp = new THREE.Color();
  for (let i = 0; i < D.n_verts; i++) {
    const sh = D.shells[D.vertex_shell[i]];
    tmp.set(sh?.frag ? '#ff4d4f' : (sh?.color || '#607086'));
    if (focusShell != null && D.vertex_shell[i] === focusShell) tmp.set('#ffd166');
    arr[i * 3] = tmp.r; arr[i * 3 + 1] = tmp.g; arr[i * 3 + 2] = tmp.b;
  }
  area3dAttr.needsUpdate = true;
}

async function openArea3DPreview(rec, focusShell = null) {
  const seq = ++_previewSeq;
  const dir = curAsset?.dir;
  const outfit = curOutfit;
  const isCurrent = () => seq === _previewSeq && dir === curAsset?.dir && outfit === curOutfit;
  if (!dir || !rec) return;
  let ab = rec;
  if (typeof rec === 'number') {
    const uv = await fetchJson('/api/uv?dir=' + encodeURIComponent(dir), { timeout: 15000 }).catch(() => null);
    if (!isCurrent()) return;
    ab = (uv?.area_budgets || [])[rec];
  }
  if (!ab) return;
  if (outfit && ab.outfit && ab.outfit !== outfit) return;
  const pm = await partmap(dir);
  if (!isCurrent()) return;
  const base = String(ab.file || '').replace(/\\/g, '/').split('/').pop();
  const vs = (pm?.variants || []).filter(v => v.registered && !v.broken);
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  let pool = gen ? vs.filter(v => v.dir === gen.dir) : vs;
  if (outfit) {
    const own = pool.filter(v => {
      const s = String(v.name || '').replace(/\\/g, '/');
      return s.startsWith(outfit + '/') || s.includes('/' + outfit + '/');
    });
    if (own.length) pool = own;
  }
  const v = pool.find(x =>
    String(x.name || '').replace(/\\/g, '/').split('/').pop() === base);
  if (!v) return;
  if (curTab !== 'uv') showPane('uv');
  setPageTab('area');
  const ok = await switchData(`/api/area3d?dir=${encodeURIComponent(dir)}&obj=${encodeURIComponent(v.name)}`, { force: true });
  if (!ok || !isCurrent()) return;
  if (!borrowViewport($('uvArea3dHost'), 'uv')) return;
  setVMode('clay', true);   // 壳色走 area3d 自己的 attr，不继承上一眼 UV 密度的模式/按钮高亮
  const nm = $('uvArea3dName'), mt = $('uvArea3dMeta');
  if (nm) nm.textContent = base.replace(/\.obj$/i, '');
  if (mt) mt.textContent = `${D.n_shells ?? '—'} 个连通块 · ${(D.n_tris || 0).toLocaleString()} 面`
    + (focusShell == null ? '' : ` · 高亮 #${focusShell}`);
  applySurface();
  paintAreaShells(focusShell);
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

async function openAnim3D(f, dir) {
  if (!f) return;
  const seq = ++_previewSeq;
  const outfit = curOutfit;
  const isCurrent = () => seq === _previewSeq && dir === curAsset?.dir && outfit === curOutfit;
  const srcMeta = (metas || []).find(x => x.file === f);
  if (curOutfit && srcMeta?.outfit && srcMeta.outfit !== curOutfit) {
    toast(`这份逐帧读数属于「${srcMeta.outfit}」，当前看「${curOutfit}」——已挡下`);
    return;
  }
  const ok = await switchData(f, { force: true });   // 不传 tab：留在动作页
  if (!ok || !isCurrent()) return;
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

/* 白模预览复用同一个 3D 视口，不另建渲染器。 */
let _vpBorrower = null, _vpHostId = null;   // null | 'variant' | 'uv'；null = 视口在形变页 #dViewStage（默认家）
const whiteStageActive = () => (curTab === 'variant' && vTab === '3d') || _vpBorrower === 'uv';
function borrowViewport(host, who) {
  const vp = $('viewport');
  if (!host || !vp) return false;
  if (_vpBorrower && _vpBorrower !== who) releaseViewport();
  if (_vpHostId && _vpHostId !== host.id) {
    const old = $(_vpHostId); if (old) old.hidden = true;
  }
  host.appendChild(vp);
  host.hidden = false;
  _vpHostId = host.id;
  _vpBorrower = who;
  if (who === 'variant') {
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
  if (_vpHostId) { const h = $(_vpHostId); if (h) h.hidden = true; }
  _vpHostId = null;
  _vpBorrower = null;
  ($('dViewStage') || $('pane-defect')).appendChild(vp);
}
function return3DToDefect() { releaseViewport(); }
let vTab = 'overview';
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
  const note = $('vTabsNote');
  const blocked = Object.values(why).filter(Boolean);
  if (note) {
    note.textContent = blocked.length ? '⚠ ' + blocked.join(' · ') : '';
    note.hidden = !blocked.length;   // 常驻 DOM、按显隐切换：契约静态 testid 与 role=status 都稳定
  }
  _vGateNote = blocked;
  if (g[vTab] === false) { vTab = 'overview'; setVariantTab('overview'); }
}
let _vActiveObj = null;   // 当前 3D 直显的 obj（切概览/数据表再切回时恢复；换资产/换生成源必须清，见 setAsset / bindDimPicker）
async function openVariant3D(obj, dir) {
  if (!obj || !dir) return;
  const seq = ++_previewSeq;
  const isCurrent = () => seq === _previewSeq && dir === curAsset?.dir && _vActiveObj === obj;
  if (quadOn) exitQuad();   // 先释放四份场景（本函数马上要直显新 obj）
  _vActiveObj = obj;
  const want = vModeAllowed('variant', _vModeByStage.variant) ? _vModeByStage.variant : V_MODE_HOME.variant;
  _vModeByStage.variant = want;
  vMode = want;
  syncVariantFocus(obj);   // 显示哪版就选中哪版：三处高亮统一由这里兜底（含首次进 3D 时 chip 未定的情形）
  const ok = await switchData(`/api/obj-three?dir=${encodeURIComponent(dir)}&obj=${encodeURIComponent(obj)}`);
  if (!ok || !isCurrent()) return;
  if (!borrow3DToVariant()) return;
  setVMode(want);   // 从 UV 预览回来：恢复白模自己的模式，别把 UV 密度带进来（非 quiet：顺手把 URL 的 vmode 清掉）
  const pm = await partmap(dir);
  if (!isCurrent()) return;
  const vv = (pm?.variants || []).find(x => x.name === obj) || {};
  const sus = vv.n_suspect ?? 0;
  const nSem = vv.multipart?.summary?.n_parts;
  $('v3dSummary').innerHTML = `<b style="color:var(--tx)">${esc(stemOf(obj))}</b><br>
    ${partTerm('component')} <b title="part_peek 焊 0.1mm 连通块（拓扑壳），不是语义部件">${vv.n_parts ?? '—'}</b> · 可疑 <b id="vSumSus" class="sum-link" style="color:${sus ? '#ff8c42' : '#7bd88f'}">${sus}</b><br>
    ${partTerm('semantic')} <b id="vSumSem" class="sum-link" role="button" tabindex="0" title="点：跳到分件预期并高亮同号 📦 行（需顶点数对齐）；S4b 拆件节点序，与连通块不同">${nSem ?? '—'}</b>${nSem == null ? '<span style="color:var(--dim)">（未跑 multipart）</span>' : ''} · 顶点 ${(vv.verts ?? 0).toLocaleString()}<br>
    ${(() => { const f = D.facing || {};
      return f.error
        ? `<span style="color:#e0a030">朝向判不出（${esc(f.error)}）</span><br>`
        : `面朝 <b>${esc(f.front || '?')}</b>（轴 ${esc(f.axis_confidence || '?')}·符号 ${esc(f.sign_confidence || '?')}）<br>`; })()}
    <span style="color:var(--dim)">读数：obj_three（纯 Python）</span>
    ${vv.src_sha ? `<br><span style="color:var(--dim)">源件 sha <code title="测过的字节才算：与 s3gate 过闸/归档件比对">${esc(vv.src_sha)}</code></span>` : ''}`;
  $('vSumSus').onclick = () => setVariantTab('parts');
  const semEl = $('vSumSem');
  if (semEl) {
    semEl.onclick = () => gotoPartSemantic();
    semEl.onkeydown = e => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); gotoPartSemantic(); }
    };
  }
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
  syncUrl({ tab: 'variant' });
  if (!stage) {
    if (quadOn) exitQuad();          // 离开舞台：先释放四份场景
    return3DToDefect();              // 把 #viewport 还回形变页，避免隐藏 tab 里挂活渲染器
    $('pane-variant').style.display = 'block';   // showPane 内联 display 优先，还原块布局
    if (tab === 'parts') renderPart();          // 分件预期：逐件读数在切 tab 时才拉（同其余 tab 的懒加载口径）
    return;
  }
  if (tab === '3d') {
    renderVariantGrid();   // 选版对照总拼图：.work 下 view_compare grid 枚举（缺图时收起块），同 renderPart 懒加载口径
    if (quadOn) exitQuad();
    renderV3dPick().then(() => {   // 舞台顶部模型 chip：独立于概览卡，同源 partmap + curGen
      if (_vActiveObj && curAsset?.dir) openVariant3D(_vActiveObj, curAsset.dir);
      else ensureVariant3D();      // 没进过单版：取第一版铺上，别留空舞台
    });
  } else if (tab === 'quad' && !quadOn) {
    toggleQuad();   // 4模同框：async 取 4 份读数后借视口铺 2×2
  }
}
async function ensureVariant3D() {
  const seq = ++_previewSeq;
  const dir = curAsset?.dir;
  const isCurrent = () => seq === _previewSeq && dir === curAsset?.dir;
  if (!dir || vTab !== '3d' || quadOn || !$('v3dHost').hidden) return;
  const pm = await partmap(dir);
  if (!isCurrent()) return;
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  const pool = (pm?.variants || []).filter(v => v.registered && !v.broken);
  const vs = gen ? pool.filter(v => v.dir === gen.dir) : pool;
  const first = vs[0];
  if (first && vTab === '3d' && !quadOn) { syncVariantFocus(first.name); openVariant3D(first.name, dir); }
}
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
  variant: { tMesh: 1 },
  defect:  { tMesh: 1, tDef: 1, tSeam: 1 },
};
function setStageLayers(stage) {
  const on = STAGE_LAYERS[stage];
  if (!on) return;
  for (const id of TOGGLE_IDS) { const el = $(id); if (el) el.checked = !!on[id]; }
  if (stage === 'variant') for (const [v, t] of Object.entries(VMIRROR))
    if ($(v) && $(t)) $(v).checked = !!on[t];
  applyToggles();
}
for (const [v, t] of Object.entries(VMIRROR)) {
  const el = $(v); if (!el) continue;
  el.addEventListener('change', e => {
    $(t).checked = e.target.checked;
    applyToggles();
    if (t === 'tWire' && wire) wire.visible = e.target.checked;
  });
}

/* 白模诊断一次只选一种，图例和提示跟着换。 */
const V_MODE_HOME = { variant: 'sus', uv: 'uvdensity' };
const _vModeByStage = { ...V_MODE_HOME };   // 每页记住自己的模式，切页不串色
const vStage = () => (_vpBorrower === 'uv' ? 'uv' : 'variant');
let vMode = 'sus';                       // 白模默认可疑块总览，与旧默认观感一致
let _vPicked = null;                     // 当前点选的连通块下标（射线拾取）
let _pendingSem = null;                  // 3D 摘要点「语义部件」后待高亮的 { partIdx }（切换 tab 后由 renderPart 消费）
const V_MODE_LABEL = { clay: '素模', comp: '连通块', sus: '可疑块', flags: '判据分色', band: '高度带', uvdensity: 'UV 密度' };
const flagCode = flagCodeOf;                 // 别名只为少改调用点；语义看 configs.js FLAG_SPEC 注释
const SUS_COLOR = '#ff8c42';
const partPriority = p => partActionWeight(partActionOf(p)) * Math.max(1, p?.verts || 1);
const BAND_COLOR = ['#5DCAA5', '#85B7EB', '#BA7517', '#D85A30', '#7F77DD'];
function bandSpan(p) {
  const b = p?.bbox;
  if (!Array.isArray(b) || b.length < 6) return 0;
  const lo = Math.max(0, Math.min(1, b[2])), hi = Math.max(0, Math.min(1, b[3]));
  let n = 0;
  for (let i = 0; i < 5; i++) if (hi > BAND_EDGES[i] && lo < BAND_EDGES[i + 1]) n++;
  return n;
}
const bndTone = p => {
  const r = p.verts ? (p.boundary_edges || 0) / p.verts : 0;
  return r >= .05 ? '#ff8b6b' : r >= .02 ? '#e8c668' : '#7bd88f';
};

function setVMode(mode, quiet = false) {
  const stage = vStage();
  if (!vModeAllowed(stage, mode)) mode = _vModeByStage[stage] && vModeAllowed(stage, _vModeByStage[stage])
    ? _vModeByStage[stage] : V_MODE_HOME[stage];
  vMode = mode;
  _vModeByStage[stage] = mode;
  _vPicked = null;
  document.querySelectorAll('input[name="vMode"]').forEach(r => {
    const on = r.value === mode;
    r.checked = on;
    r.closest('label')?.classList.toggle('on', on);
  });
  document.querySelectorAll('input[name="uv3dMode"]').forEach(r => {
    const on = r.value === mode;
    r.checked = on;
    r.closest('label')?.classList.toggle('on', on);
  });
  applySurface();
  renderVariantGuide();
  if (!quiet) syncUrl();
}
document.querySelectorAll('input[name="vMode"]').forEach(r => r.onchange = () => setVMode(r.value));

/* 形变页的着色方式：素模、热力、连通块、可疑面，一次一种。 */
let dmode = 'clay';
const D_MODE_LABEL = { clay: '素模', heat: '顶点热力', comp: '连通块', sus: '可疑块' };
function setDMode(mode, quiet = false) {
  if (!D_MODES.includes(mode)) return;
  dmode = mode;
  document.querySelectorAll('input[name="dmode"]').forEach(r => {
    const on = r.value === mode;
    r.checked = on;
    const lb = r.closest('label');
    if (lb) lb.classList.toggle('on', on);
  });
  document.querySelectorAll('input[name="anim3dMode"]').forEach(r => {
    const on = r.value === mode;
    r.checked = on;
    r.closest('label')?.classList.toggle('on', on);
  });
  applySurface();
  renderDefLegend();
  if (!quiet) syncUrl();
}
function effDMode() {
  if (dmode === 'comp' && !compAttr) return 'heat';
  if (dmode === 'sus' && !susAttr) return 'heat';
  return dmode;
}
function dmodeOff(value, off) {
  const r = document.querySelector(`input[name="dmode"][value="${value}"]`);
  if (r) { r.disabled = off; r.closest('label')?.classList.toggle('off', off); }
}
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
  const over = [];
  if ($('tDef').checked) over.push(`<span style="color:${SEV_HEX[3]}">━</span> 形变超线（按热力分档）`);
  if ($('tSeam').checked) over.push(`<span style="color:#ff5d5d">━</span> 同壳接缝（实线）　<span style="color:#ffa63f">•</span> 跨${partTerm('component')}接缝（点）`);
  if ($('tPosed').checked) over.push(`<span style="color:#7ec8e3">━</span> 变形形态（当前姿态）`);
  if (over.length) html += '<b>叠加层：</b>' + over.join('　');
  el.innerHTML = html;
}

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

const _vCompare = { obj: null, cache: new Map() };   // 键 = dir|obj|outfit，值 = {pngs, views}
async function openCompareShots() {
  if (!_vActiveObj || !curAsset) { toast('先在 3D 直显一版白模再对照'); return; }
  const dir = curAsset.dir, obj = _vActiveObj, outfit = curOutfit || '';
  const key = dir + '|' + obj + '|' + outfit;
  $('vCompareBtn').disabled = true;
  const cacheable = d => d && (d.pngs || []).length && (d.views || []).length;
  try {
    let d = _vCompare.cache.get(key);
    if (d && !cacheable(d)) { _vCompare.cache.delete(key); d = null; }  // 旧坏缓存（views 空）不许复用
    if (!d) {
      d = await fetchJson('/api/compare-shots', { method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dir, obj, outfit }), timeout: 60000 });
      if (d.error) { toast('对照视图失败：' + d.error); vlog('compare-shots', false, d.error); return; }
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

let _vGridSeq = 0;   // 防竞态：只让最后一次调用落 DOM
async function renderVariantGrid() {
  const seq = ++_vGridSeq;
  const dir = curAsset?.dir;
  const isCurrent = () => seq === _vGridSeq && dir === curAsset?.dir;
  const outfitTagGrid = g => {
    const tag = g?.outfit ? `${g.outfit}${g.outfit_inferred ? '·推定' : ''}` : '未归属';
    const rel = String(g?.rel || '').replace(/\\/g, '/').split('/').filter(Boolean).slice(-2).join('/');
    return `${tag} · ${rel || '总拼图'}`;
  };
  const wrap = $('vGridSection'), meta = $('vGridMeta'), body = $('vGridBody');
  if (!wrap || !dir) { if (wrap) wrap.hidden = true; return; }
  meta.textContent = '…';
  let d;
  try {
    const d0 = await fetchJson('/api/compare-grid', { method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dir, outfit: curOutfit || '' }), timeout: 30000 });
    d = d0;
  } catch (e) { if (isCurrent()) { meta.textContent = '取数失败'; } return; }
  if (!isCurrent()) return;
  const grids = (d.grids || []).slice(0, 3);   // 最新 3 份横评；更多去 .work/ 翻
  if (!grids.length) {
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
  else if (vMode === 'comp') html = `每块一色（焊 0.1mm ${partTerm('component')}，≠UV 岛）。<br>${sw('#1D9E75', '一块一色')} 每色 = 一个${partTerm('component')}（拓扑壳，不是${partTerm('semantic')}）`;
  else if (vMode === 'sus') html = `${sw(FLAG_COLOR[0], '深绿')} 未标记　${sw(SUS_COLOR, '橙红')} 命中判据<br>判据来自 part_peek，本页只画不改；点橙红看是哪类问题。`;
  else if (vMode === 'flags') html = [0, ...FLAG_SPEC.map(s => s.code), VOL_NA.code, 6].map(k =>
    sw(FLAG_COLOR[k], FLAG_NAME[k])).join('　') +
    `<br>每个${partTerm('component')}只取一个主色 = 最需处置项（同一${partTerm('component')}多判据时按处置优先级取最高）；洋红 = 未识别，先看同块「标记」列；灰 = 体积判据不适用（开壳${partTerm('component')}，体积符号无定义）。`;
  else if (vMode === 'band') html = BAND5.map((n, i) => sw(BAND_COLOR[i], n)).join('　') +
    `<br>高度带按${partTerm('component')}重心归一化；跨关节长壳不能整个${partTerm('component')}绑死。`;
  else if (vMode === 'uvdensity') html = sw('#2f6fd0', '低密度（挤）') + sw('#3fae8f', '中位') +
    sw('#e0a44a', '高密度（松）') + '<br>逐三角形 UV面积/3D面积 按顶点聚合，log 归一；蓝=像素被摊薄会糊，橙=像素富余。仅 OBJ 带 vt 的' + partTerm('component') + '有此色。';
  html += `<div style="color:var(--dim);font-size:10px;margin-top:4px">口径：${partTerm('component')} = 焊 0.1mm 拓扑壳；${partTerm('semantic')} = S4b 拆件节点序；${partTerm('binding')} = U1 splitgate。三者数量/件序/判据都不同，不可互称，也不可按件号跨表对读。</div>`;
  el.innerHTML = html;
}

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
    const act = `<span class="guide-act" id="vGoPartsPart">去「分件预期」看这个${partTerm('component')} →</span>`;
    const sp = bandSpan(pick);
    el.innerHTML = `<span class="part-hit">${partTerm('component')}#${idx}</span> · ${pick.verts.toLocaleString()}v @${bandLabel(pick.y_band)}<br>
      标记：${esc(s)}<br><span style="color:${bndTone(pick)}">边界 ${pick.boundary_edges}</span> · 非流形 ${pick.nonmanifold_edges} · 绕向 ${pick.flip_edges}
      ${sp >= 3 ? `<br><span style="color:#ffb347">⚠ 跨 ${sp} 身高带（长壳）→ 不能整块绑死，heat + 吸附</span>` : ''}<br>${act}`;
    el.querySelector('#vGoPartsPart').onclick = () => gotoPartExpected(idx);
    return;
  }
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
    comp: `焊后${partTerm('component')} ${parts.length} 个（0.1mm 焊，≠${partTerm('semantic')}）。数量明显多于${partTerm('semantic')}数 = 拓扑碎块/未焊，不是真的拆成了这么多件。`,
    sus: `本版 <span class="part-hit">${sus} 个</span>可疑${partTerm('component')}（${kindText}）。按处置候选：${actText}（回生成端=先目检是否真缺件）；点橙红区域看具体是哪一个。${srcNote}`,
    flags: `判据分布：${kindText}。碎/开壳 → 先目检是否缺件，确认缺件才回生成端；负体积 → 翻法线；非流形 → 修边。`,
    band: `跨 ≥3 身高带的长壳 ${longBand} 个${partTerm('component')}需 heat + 吸附，不能整个权重 1.0（119 §四）。`,
  };
  el.innerHTML = GUIDE[vMode] || '';
}

function gotoPartSemantic() {
  const partIdx = (_vPicked != null && D?.parts?.[_vPicked]) ? _vPicked : null;
  _pendingSem = { partIdx };
  setVariantTab('parts');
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
  $('pageTitle').textContent = meta[1];
  $('pageDesc').textContent = meta[2];
  pageTabs.render();
  renderDimPicker();
}

const pageTabs = createPageTabHost({
  getPage: () => curTab,
  syncUrl,
  onEnterNew: () => {
    const nf = $('newForm');
    if (nf && nf.style.display !== 'block') nf.style.display = 'block';
    if (window.__pendingNewForm) {
      delete window.__pendingNewForm;
      $('newName')?.focus();
    }
  },
  onChange: (page, key) => {
    const UV3D_TAB = { uv3dHost: 'read', uvArea3dHost: 'area' };
    if (page === 'uv' && _vpBorrower === 'uv' && UV3D_TAB[_vpHostId] !== key) {
      releaseViewport();
      requestAnimationFrame(resize);
    }
  },
});
const setPageTab = key => pageTabs.set(key);
function visibleGens() {
  return visibleGensFor(curAsset, curOutfit);
}
function visibleGensFor(asset, outfit) {
  return (asset?.generations || []).filter(g => !g.outfit || g.outfit === outfit);
}
function renderDimPicker() {
  const ow = $('dimOutfitWrap'), gw = $('dimGenWrap'), os = $('outfitSel'), gs = $('genSel');
  if (!ow || !gw || !os || !gs) return;
  const a = curAsset || {};
  const outfits = a.outfits || [], vg = visibleGens();
  ow.hidden = !outfits.length;
  if (outfits.length) {
    os.disabled = outfits.length < 2;
    os.title = outfits.length < 2 ? '当前资产只有这一套服装' : '切换服装：UV/贴图/形变/选版总拼图都收敛到这一套';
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
function setOutfit(name) {
    const hadBorrow = !!_vpBorrower;
    if (hadBorrow) releaseViewport();
    curOutfit = name;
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
    if (curTab === 'defect') setDefectTab(dTab); else TABFN[curTab]?.();
    syncUrl();
    emitStateHook();
    toast('服装切到 ' + name + '（UV/贴图/形变/选版按本套收敛' + (hadBorrow ? '；3D 预览已收起' : '') + '）');
}
function bindDimPicker() {
  $('outfitSel')?.addEventListener('change', e => setOutfit(e.target.value));
  $('genSel')?.addEventListener('change', e => {
    curGen = e.target.value;
    _vActiveObj = null;
    _vPicked = null;   // 同源族：换生成源换了 parts 清单，旧拾取下标同样失效
    const wasQuad = quadOn;
    const was3d = curTab === 'variant' && vTab === '3d' && !wasQuad;
    if (wasQuad) exitQuad();
    const pr = TABFN[curTab]?.();
    Promise.resolve(pr).then(() => {
      if (wasQuad && vTab === 'quad') toggleQuad();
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
  if (sec === 'crit') critRender();
  emitStateHook();
}
document.querySelectorAll('.ltabs button').forEach(b => b.onclick = () => { ledTab(b.dataset.sec); syncUrl({}); });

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
      else if (k === 'uv' && curAsset.uv_reports === 0)
        why = `本资产 0 份 UV 读数：先跑 ${STAGE_CMD.uv}（或 variant_scan --asset 本件）`;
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
const TABFN = { overview: () => renderHome(), refimg: () => renderRefImg(), variant: () => renderVariant(),
  anim: () => renderAnim(), uv: () => { renderUVPane(); renderTexturePane(); } };
document.querySelectorAll('#rail button[data-tab]').forEach(b => b.onclick = () => {
  const t = b.dataset.tab;
  if (b.dataset.locktip) { toast('⛔ ' + b.dataset.locktip); return; }
  if (t === 'defect') {
    if (!curAsset) {
      showPane(t);
      renderStats();
      return;
    }
    setAsset(curAsset.dir, 'defect');
    return;
  }
  showPane(t);
  if (t === 'ledger') ledTab(ledSec);
  TABFN[t]?.();
});
{
  const _t0 = startTabFromUrl();
  const _sub = _t0 === 'uv' ? (uvTabInit || new URLSearchParams(location.search).get('utab'))
                            : new URLSearchParams(location.search).get('rtab');
  pageTabs.setActiveFromUrl(_sub);
  showPane(_t0 && PANESET.includes(_t0) ? _t0 : 'overview');
}

let setAsset = () => {}, gotoDefect = () => {}, openRefImg = () => {}, postPath = () => {};
let renderUVPane, renderTexturePane;
let refreshStatHook = null;   // 模块级写操作（立绘晋升）回调 apiOK 块里的重渲染
let renderSourcesHook = () => {};   // 同上：renderSources 定义在 if (apiOK) {} 块里，块作用域，模块级 switchData 够不着
let _statusPollTimer = 0, _statusPollTries = 0, _statusForcePending = false;
function scheduleStatusPoll() {
  if (_statusPollTimer || !refreshStatHook || _statusPollTries >= 8) return;
  _statusPollTimer = setTimeout(async () => {
    _statusPollTimer = 0;
    _statusPollTries++;
    try { await refreshStatHook({ force: false, poll: true }); }
    catch (e) { console.warn('[viewer] status poll failed', e); }
  }, 1200);
}
function cancelStatusPoll() {
  if (_statusPollTimer) { clearTimeout(_statusPollTimer); _statusPollTimer = 0; }
}
function emitStateHook() {}

let _svcMeta = '';
function paintStamp(readAge) {
  const el = $('statGen');
  if (!el) return;
  const statAge = String(stat?.generated || '').slice(5, 19);
  el.textContent = readAge ? `读数 @ ${readAge}` : (statAge ? `status @ ${statAge}` : '');
  el.title = _svcMeta + (readAge ? ` ｜ 读数 @ ${readAge}` : '');
}
async function renderRefImg() {
  const seq = ++_refRenderSeq;
  const dir = curAsset?.dir || $('gasset').value;
  const nowDir = () => curAsset?.dir || $('gasset').value || '';
  const isCurrent = () => seq === _refRenderSeq && dir === nowDir();
  const hdr = t => $('refimgAsset').textContent = t;
  hdr(!dir || dir.startsWith('—') ? '未选资产（顶栏选一个）' : '参考图读数');
  const grid = $('refimgGrid');
  if (!dir || dir.startsWith('—')) { grid.innerHTML = '<div class="irep">先在顶栏选择资产，或在下方直接新建一件（S0 脚手架）。</div>'; return; }
  const g = await cachedJson('refimgs', dir, '/api/refimgs?dir=' + encodeURIComponent(dir));
  if (!isCurrent()) return;
  const age = cacheAge('refimgs', dir);
  if (age) paintStamp(age);   // 时点进底栏 badge；页内 stamp 已隐藏（资产名 = 顶栏单一事实源）
  if (!g) { grid.innerHTML = '<div class="irep">⚠ 参考图接口不可达。</div>'; return; }
  if (g.error) { grid.innerHTML = `<div class="irep">⚠ 参考图接口失败：${esc(g.error)}</div>`; return; }
  if (!g.auth) { grid.innerHTML = '<div class="irep">⚠ 参考图接口返回空数据；检查资产目录是否还在。</div>'; return; }
  const outfits = Object.keys(g.auth);
// 参考图只认顶栏当前服装，不再自己猜。
  const active = curOutfit || null;
  const a = active ? (g.auth[active] || {}) : {};
  const orphan = active && outfits.length && !g.auth[active]
    ? `<div class="ref-stale">⚠ 当前服装「${esc(active)}」在 asset.json.refs 暂无权威登记；下面只显示按目录归属的推测图，不会自动切到别套。</div>` : '';
  const item = (it, role, promote, outfitTag) =>
    `<figure class="ref-figure">
      <img src="${it.rel ? `/api/thumb?dir=${encodeURIComponent(dir)}&rel=${encodeURIComponent(it.rel)}&w=480` : it.url}"
        data-full="${esc(it.url)}" alt="${esc(it.name)}" loading="lazy" decoding="async"
        onerror="if(!this.dataset.fb){this.dataset.fb='1';this.src=this.dataset.full}else{this.style.borderColor='#e5484d'}">
      <figcaption>
        <span title="${esc(it.rel)}">${esc(it.name)}</span>
        ${promote ? `<button class="chipbtn" data-promote="${esc(it.rel)}" data-role="${esc(role)}" data-outfit="${esc(outfitTag || '')}"
          title="晋升为权威登记">晋升</button>` : ''}
      </figcaption></figure>`;
  const slot = (role) => {
    const [label, hint] = ROLE_LABEL[role];
    const aArr = a[role] || [];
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
  grid.querySelectorAll('[data-promote]').forEach(b => b.onclick = () => {
    if (!isCurrent()) return;   // 旧网格里的按钮不能在已切资产后登记到当前页
    promoteRef(dir, b.dataset.role, b.dataset.promote, b, b.dataset.outfit);
  });
}
const promoteRef = async (dir, role, rel, btn, outfit) => {
  const out = $('anaout');
  if (out) { out.style.display = 'block'; out.textContent = '登记中：' + rel + (outfit ? ' → ' + dir + '/' + outfit + '/参考图/' : ' → ' + dir + '/参考图/'); }
  const r = await fetch('/api/ref-art', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ dir, role, rel, outfit: outfit || '' }) }).then(x => x.json()).catch(e => ({ error: String(e) }));
  if (out) out.textContent = (r.ok ? '✓ ' : '⚠ ') + (r.note || r.error || r.rel
    || (r.ok ? '(后端未回 note)' : '(后端未回错误说明——看 serve 日志)'));
  if (!r.ok) vlog('ref-art', false, r.error || 'registered=false');
  cacheDel('refimgs', dir);
  await renderRefImg();
  if (r.ok) await refreshStatHook?.();
};


/* 变体、分件、动作、贴图 UV 四页只读，不回写资产。 */
async function partmap(dir) {
  if (!dir) return null;
  if (!cacheGet('partmap', dir)) {
    const epoch = cacheEpoch();
    cacheSet('partmap', dir,
      fetchJson('/api/partmap?dir=' + encodeURIComponent(dir), { timeout: 15000 })
        .then(v => {
          if (epoch !== cacheEpoch()) return v;
          if (v && !isErrorPayload(v)) cacheSet('partmap', dir, v);
          else cacheDel('partmap', dir);
          return v;
        })
        .catch(e => {
          if (epoch === cacheEpoch()) cacheDel('partmap', dir);
          vlog('partmap ' + dir, false, e);
          return { error: String(e) };
        }));
  }
  return cacheGet('partmap', dir);
}
const hdrAge = (id, dir, table, key) => {
  const age = cacheAge(table, key);
  $(id).textContent = dir ? (age ? `读数 @ ${age}` : '读数拉取中…') : '未选资产';
  if (age) paintStamp(age);
};
const noAsset = (el, id) => { el.innerHTML = `<div class="irep">先在顶栏/抽屉选择资产。</div>`; $(id).textContent = '未选资产'; };
const makeUvCtx = () => ({ $, curAsset: () => curAsset, metas: () => metas, DATA: () => DATA,
  curOutfit: () => curOutfit, noAsset, hdrAge, vlog, drawUV: () => drawUV(), bandLabel: b => bandLabel(b),
  setUvTab: k => setPageTab(k),
  openUVDensityPreview: () => openUVDensityPreview(),
  openArea3DPreview: (i, shell) => openArea3DPreview(i, shell) });
const makeTexCtx = () => ({ $, curAsset: () => curAsset, curOutfit: () => curOutfit,
  noAsset, hdrAge, vlog });
renderUVPane = createUvPane(makeUvCtx()).renderUVPane;
renderTexturePane = createTexturePane(makeTexCtx()).renderTexturePane;

const makeDefectTabsCtx = () => ({ $, D: () => D, gate: () => gate, selPose: () => selPose,
  dTab: () => dTab, sevCss, poseLabel: p => poseLabel(p),
  setDefectTab: t => setDefectTab(t), selectPose: i => selectPose(i), resize: () => resize(),
  renderDefectOverview: () => renderDefectOverview(), renderEdgeTable: () => renderEdgeTable() });
const defectTabs = createDefectTabs(makeDefectTabsCtx());
const auditDefectTabs = defectTabs.auditDefectTabs;
const auditCritTabs = defectTabs.auditCritTabs;
const wireDefectTabs = defectTabs.wireDefectTabs;
const renderPoseBar = defectTabs.renderPoseBar;
const renderPoseTable = defectTabs.renderPoseTable;

const makeVariantReadsCtx = () => ({ $, curAsset: () => curAsset, setVariantTab: t => setVariantTab(t) });
const variantReads = createVariantReads(makeVariantReadsCtx());
const renderVariantSelection = variantReads.renderVariantSelection;
const renderVariantDiff = variantReads.renderVariantDiff;
const renderRedrawCandidates = variantReads.renderRedrawCandidates;
const renderVariantAdvice = variantReads.renderVariantAdvice;

const makeCritPanelCtx = () => ({ $, q: () => q, emitStateHook: () => emitStateHook(),
  vlog, toast, syncUrl: o => syncUrl(o) });
const critPanel = createCritPanel(makeCritPanelCtx());
const critFilters = critPanel.critFilters;
const critEvLinks = critPanel.critEvLinks;
const critFillSelects = critPanel.critFillSelects;
const critFetch = critPanel.critFetch;
const setCView = critPanel.setCView;
const critRender = critPanel.critRender;
const queueRows = critPanel.queueRows;
const critAssetHit = critPanel.critAssetHit;
const critHay = critPanel.critHay;
const renderCritQueue = critPanel.renderCritQueue;
const critSnap = critPanel.critSnap;

let _vSel = new Set();       // 变体勾选（Δ 表选两版）
let _vFocus = null;
let _vAsset = null;          // 以上选择态归属资产：换资产即清

function syncVariantFocus(name) {
  _vFocus = name;
  document.querySelectorAll('#variantGrid .vcard').forEach(x => x.classList.toggle('sel', x.dataset.obj === name));
  document.querySelectorAll('#v3dPick .chipbtn').forEach(x => x.classList.toggle('on', x.dataset.n === name));
  document.querySelectorAll('#partPick .chipbtn').forEach(x => x.classList.toggle('on', x.dataset.n === name));
}

async function renderV3dPick() {
  const seq = ++_vPickSeq;
  const dir = curAsset?.dir, pick = $('v3dPick');
  const isCurrent = () => seq === _vPickSeq && dir === curAsset?.dir;
  if (!dir) { pick.hidden = true; return; }
  const pm = await partmap(dir);
  if (!isCurrent()) return;
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  const vsAll = (pm?.variants || []).filter(v => v.registered && !v.broken);
  const vs = gen ? vsAll.filter(v => v.dir === gen.dir) : vsAll;
  if (!vs.length) { pick.hidden = true; return; }
  pick.hidden = false;
  pick.innerHTML = vs.map(v => `<button type="button" class="chipbtn${v.name === _vFocus ? ' on' : ''}"
    data-testid="vw-variant-3d-pick-chip" data-n="${esc(v.name)}"
    title="${esc(v.name)} · 连通块 ${v.n_parts ?? '—'}（≠语义部件） · 可疑 ${v.n_suspect ?? 0}">${esc(stemOf(v.name))}${v.n_suspect ? ` <span class="warn">⚠${v.n_suspect}</span>` : ''}</button>`).join('');
  pick.querySelectorAll('.chipbtn[data-n]').forEach(b => b.onclick = () => {
    if (!isCurrent()) return;
    const obj = b.dataset.n;
    syncVariantFocus(obj);
    openVariant3D(obj, curAsset.dir);
  });
}
/* 预算直接读 status.json 里的三角、骨、形态数，不新算指标。 */
function assetBudgetHtml() {
  const a = curAsset;
  if (!a || !a.tri) return '';
  const tri = a.tri, bones = a.joints || 0, morph = a.morph || 0;
  const ratio = bones ? tri / bones : 0;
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
  const seq = ++_vRenderSeq;
  const dir = curAsset?.dir;
  const isCurrent = () => seq === _vRenderSeq && dir === curAsset?.dir;
  if (_vAsset !== dir) { _vSel = new Set(); _vFocus = null; _vAsset = dir; }
  $('variantAsset').textContent = dir ? '读数拉取中…' : '未选资产';
  const grid = $('variantGrid'), dbox = $('variantDiff');
  if (!dir) return noAsset(grid, 'variantAsset');
  const pm = await partmap(dir);
  if (!isCurrent()) return;
  hdrAge('variantAsset', dir, 'partmap', dir);
  if (!pm || pm.error) return grid.innerHTML = `<div class="irep">⚠ ${pm?.error || '接口失败'}<br>白模登记：python _rigcheck\\variant_scan.py --asset "${dir}"</div>`;
  const vsAll = pm.variants || [];
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  if (!gen && (curAsset?.generations || []).length) {
    applyVariantTabGate(0, null);
    return grid.innerHTML = `<div class="guide" style="grid-column:1/-1">
      当前服装「${esc(curOutfit || '未选')}」没有可见的生成源（asset.json 的服装归属可能与生成源不一致）。
      请在顶栏切换服装 / 生成源；要修根因改 <code>asset.json</code> 的 <code>files.primary_outfit</code>。</div>`;
  }
  const vs = gen ? vsAll.filter(v => v.dir === gen.dir) : vsAll;
  applyVariantTabGate(vs.filter(v => v.registered && !v.broken).length, gen?.name);  // 164 能力门控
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
      ? `<img src="${png.dir}${png.pngs[0]}" title="part_color ${png.tag}（${png.total_parts} 个${partTerm('component')}）"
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
      ? `<span class="bg">连通块 <b>${v.n_parts}</b>${v.n_suspect ? ` <span class="warn">可疑 ${v.n_suspect}</span>` : ''}</span>
         <span class="bg" title="S4b 拆件节点序（multipart）；与左侧连通块不是同一口径">语义部件 <b>${v.multipart?.summary?.n_parts ?? '—'}</b></span>
         <span class="bg">v <b>${(v.verts ?? 0).toLocaleString()}</b></span>
         <span class="bg">f <b>${(v.faces ?? 0).toLocaleString()}</b></span>`
      : `<span class="bg warn">未登记</span>`;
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
      if (!isCurrent()) return;   // 旧卡片事件不能操作已切走的资产
      const copyA = e.target.closest('.copycmd');
      if (copyA) {
        const txt = copyA.getAttribute('title') || '';
        (navigator.clipboard?.writeText(txt) || Promise.reject('clipboard 不可用'))
          .then(() => toast('渲染命令已复制'))
          .catch(err => { vlog('clipboard', false, err); toast('⚠ 复制失败——见 copycmd 的 title 属性'); });
        return;
      }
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
      const obj = c.dataset.obj;
      if (vs.find(x => x.name === obj)?.broken) return toast('该变体读数损坏，不能开 3D');
      syncVariantFocus(obj);
      setVariantTab('3d');
      await openVariant3D(obj, dir);
    };
  });
  if (vTab === '3d' && vs.length && $('v3dHost').hidden && !quadOn) {
    const first = vs.find(v => v.registered && !v.broken);
    if (first) openVariant3D(first.name, dir);
  }
  renderVariantDiff({ ...pm, variants: vs }, dbox, isCurrent);   // 矩阵也按生成源过滤，与卡片同源
  renderVariantSelection(pm, vs.map(v => v.name));     // 选版图表（只读落盘 JSON，同生成源过滤）
}
/* 选版线索只显示脚本算好的结果，页面不重算、不排名。 */

/* 全版矩阵：行是部位、列是变体，格子的颜色是可疑面占比。 */

/* 下一步建议由已有读数拼成，不引入新数值。 */
const bandLabel = b => BAND5[Math.min(4, Math.max(0, BAND_EDGES.filter(e => b >= e).length - 1))];


async function renderPart() {
  const seq = ++_partRenderSeq;
  const dir = curAsset?.dir;
  const isCurrent = () => seq === _partRenderSeq && dir === curAsset?.dir;
  $('partAsset').textContent = dir ? '读数拉取中…' : '未选资产';
  const pick = $('partPick'), body = $('partBody');
  if (!dir) return noAsset(body, 'partAsset');
  const pm = await partmap(dir);
  if (!isCurrent()) return;
  hdrAge('partAsset', dir, 'partmap', dir);
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  const vsAll = (pm?.variants || []).filter(v => v.registered && !v.broken);
  const vs = gen ? vsAll.filter(v => v.dir === gen.dir) : vsAll;
  if (!vsAll.length) return body.innerHTML =
    `<div class="guide">无已登记的逐${partTerm('component')}读数。先在「变体」页确认白模进门，再跑
     <code>python _rigcheck\\variant_scan.py --asset "${dir}"</code></div>`;
  if (!vs.length) return body.innerHTML =
    `<div class="guide">当前生成源 <b>${esc(gen.name)}</b> 没有变体读数（先跑 variant_scan）。
     切到页头的其他生成源再看分件。</div>`;
  if (_vAsset !== dir) { _vSel = new Set(); _vFocus = null; _vAsset = dir; }
  if (!_vFocus || !vs.some(v => v.name === _vFocus)) _vFocus = vs[0].name;
  pick.innerHTML = vs.map(v => `<button class="chipbtn${v.name === _vFocus ? ' on' : ''}" data-n="${esc(v.name)}">
    ${esc(v.name)}${v.n_suspect ? ` <span class="warn">⚠${v.n_suspect}</span>` : ''}</button>`).join('');
  pick.querySelectorAll('.chipbtn[data-n]').forEach(b => b.onclick = () => {
    if (!isCurrent()) return;
    syncVariantFocus(b.dataset.n);
    renderPart();
  });
  const v = vs.find(x => x.name === _vFocus);
  const full = await cachedJson('partjson', v.json, v.json);
  if (!isCurrent()) return;
  if (!full) return body.innerHTML = '<div class="irep">⚠ parts JSON 打不开：' + esc(v.json) + '</div>';
  if (full.error) return body.innerHTML = '<div class="irep">⚠ parts JSON 失败：' + esc(full.error) + '</div>';
  const png = (pm.pngs || []).find(p => p.in && stemOf(p.in) === stemOf(v.name));
  const nSpan = (full.parts || []).filter(p => bandSpan(p) >= 3).length;
  const nBnd = (full.parts || []).filter(p => p.verts && (p.boundary_edges || 0) / p.verts >= .05).length;
  const ordered = (full.parts || []).map((p, i) => ({ p, i, act: partActionOf(p) }))
    .sort((a, b) => partPriority(b.p) - partPriority(a.p) || b.p.verts - a.p.verts);
  const rows = ordered.map(({ p, i, act }) => {
    const sp = bandSpan(p), warn = sp >= 3;
    return `<tr data-part="${i}"><td>#${i}</td><td style="color:${act.color}; white-space:nowrap">${act.label}</td><td>${p.verts.toLocaleString()}</td><td>${p.faces.toLocaleString()}</td>
     <td title="b/χ 拓扑类型（docs/712）：开放薄面不算可疑${partTerm('component')}${p.nm_verts ? `；非流形顶点 ${p.nm_verts}（焊接后口径，同壳自折为主，只作信息位）` : ''}${p.shells > 1 ? `；本${partTerm('component')}由 ${p.shells} 块零容差壳被 0.1mm 焊接并成 → 不同壳粘在一起（拆件摆太近），docs/712 §落地四` : ''}">${TOPO_NAME[p.topo] || '—'}${p.nm_verts ? `<span style="color:var(--dim); font-size:10px"> ↑${p.nm_verts}</span>` : ''}${p.shells > 1 ? `<span style="color:var(--amber); font-size:10px"> ‡${p.shells}壳</span>` : ''}</td>
     <td style="color:${bndTone(p)}" title="边界边/顶点 ${p.verts ? ((p.boundary_edges || 0) / p.verts * 100).toFixed(1) : '—'}%">${p.boundary_edges}</td>
     <td>${p.nonmanifold_edges}</td><td>${p.flip_edges}</td>
     <td>${p.y_band} ${bandLabel(p.y_band)}</td>
     <td style="color:${warn ? '#ffb347' : 'var(--dim)'}" title="bbox y 覆盖的身高带数">${sp} 带${warn ? ' ⚠' : ''}</td>
     <td style="text-align:left;color:${p.suspect ? '#ffb347' : (p.vol_na ? VOL_NA.color : '#7bd88f')}">${p.suspect ? esc(p.suspect) : (p.vol_na ? '体积不适用' : '✓')}</td></tr>`;
  }).join('');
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
      ? `<span style="color:#7bd88f">${nAligned}/${mpParts.length} 个${partTerm('semantic')}顶点数对齐（可跨表对读）</span>`
      : `<span style="color:var(--dim)">两侧口径/件数不一致（part_peek ${full.parts?.length ?? '?'} 个${partTerm('component')} vs multipart ${mpParts.length} 个${partTerm('semantic')}）——本表按 S4b 节点序独立展示，不与左表逐行对读</span>`;
    const mpRows = mpParts.map((m, i) => {
      const r = multipartRow(full.parts, mpParts, i);
      const fl = flagChipsHtml(r.flags);
      return `<tr data-mp="${i}"><td>#${i}</td><td>${(m.verts ?? 0).toLocaleString()}</td>
        <td>${m.islands ?? '—'}</td><td>${(m.uv_layers || []).length || '—'}</td><td>${esc(m.material_name || '—')}</td>
        <td>${esc(r.baseTex)}${r.slotCount > 1 ? ` <span class="bg">${r.slotCount} 槽</span>` : ''}</td>
        <td style="text-align:left">${fl || '<span style="color:var(--dim)">—</span>'}</td></tr>`;
    }).join('');
    mpHtml = `<details id="mpBox" style="margin-top:8px;border-top:1px solid var(--line);padding-top:6px">
      <summary style="cursor:pointer;font-size:12px;color:#fff">📦 逐${partTerm('semantic')} UV / 贴图（multipart 直读，编号=S4b 节点序）</summary>
      <div style="margin:4px 0;font-size:11px">${multipartSummaryHtml(mp)}</div>
      <div style="margin:2px 0 4px;font-size:10px">${alignedNote}</div>
      <div style="max-height:300px;overflow-y:auto;background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:6px 10px">
        <table class="pt"><tr><th>${partTerm('semantic')}</th><th>顶点</th><th title="本语义部件内 UV 岛（事实读数，不进 200 采样闸）">岛</th><th>UV层</th><th>材质</th><th>baseColor</th><th style="text-align:left">判词</th></tr>${mpRows}</table>
      </div>
      <div style="color:var(--dim);font-size:10px;margin-top:2px">岛数=本${partTerm('semantic')}内 UV 岛事实（焊后口径见 docs/723，别混 200 采样闸）。本表编号=multipart 节点序，与左表（part_peek 扫描序）独立；顶点数对齐的行才可跨表对读（顶点数守卫，别把别的${partTerm('semantic')}的 UV/贴图当本${partTerm('semantic')}读）。观感密度（会糊岛/px·m）仍归 glb_uv_peek。</div>
    </details>`;
  }
  body.innerHTML = `
    <div class="guide" style="margin-bottom:6px">
      <b style="color:#fff">本页三种「部件」不可互读：</b>
      <b>${partTerm('component')}</b>（左表，焊 0.1mm 拓扑壳，part_peek 原始序）｜
      <b>${partTerm('semantic')}</b>（下方 📦，S4b 拆件节点序）｜
      <b>${partTerm('binding')}</b>（U1 splitgate，另页验收）。数量/件序/判据都不同，别按件号跨表对读。</div>
    <div style="color:var(--dim); font-size:11px; margin-bottom:4px">
      ${v.name} ｜ v=${full.verts.toLocaleString()} f=${full.faces.toLocaleString()} ｜ 焊 0.1mm 后 ${full.raw_components} 个${partTerm('component')} ｜ 按处置必要性排序（处置×规模；${partTerm('component')}号=part_peek 原始序，3D 点选同号）</div>
    <div class="part-action-legend">${PART_ACTIONS.map(a =>
      `<span><i style="background:${a.color}"></i>${a.label}</span>`).join('')}
      <span style="color:var(--dim)">同分按顶点数降序；处置只组装 part_peek 现成判据，不新增指标</span></div>
    <div style="display:flex; gap:12px; flex-wrap:wrap; align-items:flex-start">
      <div style="flex:2; min-width:420px; max-height:420px; overflow-y:auto; background:var(--panel);
        border:1px solid var(--line); border-radius:6px; padding:6px 10px">
        <table class="pt"><tr><th>${partTerm('component')}</th><th>处置</th><th>顶点</th><th>面</th><th title="b/χ 拓扑类型（docs/712）">拓扑</th><th title="色阶=边界边/顶点，仅展示非判据">边界</th><th>非流形</th><th>绕向</th><th>高度带</th><th title="bbox y 覆盖的身高带数">跨度</th><th style="text-align:left">标记</th></tr>${rows}</table>
      </div>
      <div style="flex:1; min-width:250px">
        ${png ? png.pngs.map(n => `<img src="${png.dir}${n}" style="width:100%; border-radius:4px; margin-bottom:6px"
              title="part_color ${png.tag}·${n}（${png.total_parts} 个${partTerm('component')}，小件并灰）" onerror="this.style.display='none'">`).join('')
            : `<div class="guide">无 part_color 渲图（有 meta 才关联，D5 不猜名）。要图就跑：<br>
               <code>blender -b -P _rigcheck\\part_color.py -- --in "${v.dir}\\${v.name}" --outdir _rigcheck\\reports\\${dir}_parts --tag ${stemOf(v.name)}_p --meta</code></div>`}
        <div style="background:var(--panel); border:1px solid var(--line); border-radius:6px; padding:8px 10px;
          font-size:11px; color:var(--dim); margin-top:6px">
          <b style="color:#fff">绑骨口径速查（119 §四，页面不自动判路线）</b><br>
          这是按<b>${partTerm('component')}</b>读的权重建议，不等于 U1 ${partTerm('binding')}验收。<br>
          ${partTerm('component')}边界对齐单骨影响域（解剖边界拆件/硬质附件）→ 整块权重 1.0；<br>
          跨关节长壳（裙摆/大袖/躯干）与 Tripo 自由拆件 → heat + 零权重吸附；<br>
          跨多骨域的长壳整块绑死必撕裂。
          ${nSpan ? `<div style="color:#ffb347; margin-top:5px">⚠ ${nSpan} 个${partTerm('component')}跨 ≥3 身高带（按 bbox，非重心）→ 长壳，不能整块绑死。</div>` : ''}
          ${nBnd ? `<div style="color:#ff8b6b; margin-top:3px">⚠ ${nBnd} 个${partTerm('component')}边界边/顶点 ≥5% → 开放面（裙片/发片/丝带多属正常）；「拓扑」列已按 b/χ 归类，只有「多开口」且洞占比高才按碎裂/开壳处理（docs/712）。</div>` : ''}
          <div style="margin-top:4px">「拓扑」列右上角 ↑N = 非流形顶点（蝴蝶结，两片面只在一个点相接）；这是焊接后口径，接缝处会天然出现，**只作信息位不进可疑${partTerm('component')}**——χ 比 2 多出的量多半就是它（docs/712 §落地二）。</div>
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
    `逐${partTerm('component')}：${full.parts.length} 个（焊 0.1mm，v=${full.verts} f=${full.faces}）`,
    ...(full.parts || []).map((p, i) => ({ p, i })).filter(({ p }) => p.suspect)
      .sort((a, b) => partPriority(b.p) - partPriority(a.p) || b.p.verts - a.p.verts)
      .map(({ p, i }) => `⚠ ${partTerm('component')}#${i} [${partActionOf(p).label}] ${p.verts}v @高度带${p.y_band}：${p.suspect}`),
    `路线：${partTerm('component')}边界对齐单骨→整块权重1.0；跨关节长壳→heat+吸附（119 §四）`,
    `绑前预检：python _rigcheck\\run.py rigfit "${dir}\\${v.dir}\\${v.name}"`,
  ].join('\n');
  if (_pendingSem) {
    const want = _pendingSem; _pendingSem = null;
    const box = body.querySelector('#mpBox');
    if (!box) {
      toast(mp?.broken ? 'multipart 读数打不开（重跑 run.py multipart）'
                       : '本版未跑 multipart（先跑 run.py multipart）');
    } else {
      const target = semTargetIndex(full.parts || [], mp?.parts || [], want.partIdx);
      setTimeout(() => {
        box.open = true;
        if (target >= 0) {
          const row = box.querySelector(`tr[data-mp="${target}"]`);
          if (row) {
            box.querySelectorAll('tr[data-mp]').forEach(x => x.style.background = '');
            row.style.background = '#17313b';
            row.scrollIntoView({ block: 'center', behavior: 'smooth' });
            return;
          }
        }
        if (want.partIdx != null) toast(`连通块#${want.partIdx} 与同号${partTerm('semantic')}顶点数不对齐，不能跨表定位`);
        else box.scrollIntoView({ block: 'start', behavior: 'smooth' });
      }, 60);
    }
  }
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
  const hit = matchAssetDefect(a, 'animdefect_');
  const ads = hit.meta ? [hit.meta] : [];
  const animOutfit = hit.meta?.outfit || null;
  if (curOutfit && animOutfit && animOutfit !== curOutfit) {
    body.innerHTML = `<div class="guide" data-testid="vw-anim-scope">当前服装「${esc(curOutfit)}」没有动作读数；
      已隐藏归属「${esc(animOutfit)}」的指针动作表与逐帧读数。切顶栏到那套查看，别把两套的撕裂数字混读。</div>`;
    return;
  }
  const agate = a?.gate_mm || gate;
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

/* 把资产和它的形变读数对上：先认显式声明，再看目录名。 */
function matchAssetDefect(a, prefix) {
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
    $('homeNew').onclick = () => {
      window.__pendingNewForm = true;
      showPane('refimg');
      setPageTab('new');
    };
    return;
  }
  const a = curAsset;
  const matBadge = (a.material && !a.status)
    ? `<span class="status-badge mat" title="${esc(a.material.reason || '已标素材（不走验收）')} · 摘标记：run.py material --asset … --remove">素材</span>` : '';
  const ds = a.deform_summary || {};
  const anim = a.anim_summary || {};
  const clips = Object.keys(anim);
  const worstAnim = clips.length ? Math.max(...clips.map(k => anim[k].max_mm ?? 0)) : null;
  const hit = matchAssetDefect(a, 'defect_');
  const visual = assetVisual(a);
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
  const ov = deformOver(ds);
  const pk = deformPeak(ds), olp = overLinePoses(ds);
  const hflags = [...flagsBy(a, 'red'), ...flagsBy(a, 'yellow')];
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

/* 模块级状态集中写在初始化之前，一眼能看完。 */
let allRecords = [], seamWorst = '—', radius = 1, center = new THREE.Vector3();
let seamFull = false, seamWorstNote = '';

/* 3D 舞台在 js/stage3d.js 里建，这里只管往里挂数据。 */
const canvas = $('c');
const stage = createStage(canvas);
const { renderer, scene, camera, controls } = stage;
function resize() { stage.resize(); }
// 没有 WebGL 就只关 3D，其余照常，并在 3D 区说明原因。
const noWebGL = !renderer;
if (noWebGL) {
  canvas.setAttribute('aria-label', '3D 视图不可用：当前环境没有 WebGL（读数与看板不受影响）');
  const note = document.createElement('p');
  note.id = 'noglNotice';
  note.className = 'nogl-note';
  note.textContent = '3D 视图不可用：当前浏览器/环境没有 WebGL（无 GPU 的服务器、'
    + '关闭硬件加速、headless 都会这样）。看板、读数、台账照常可用；'
    + '要看模型请换有 GPU 的浏览器，或在本机用 Blender 渲染。';
  const _vp = canvas.parentElement;
  (_vp && _vp.parentElement ? _vp.parentElement : document.body).insertBefore(note, _vp);
  setTimeout(() => {
    const st = document.getElementById('dViewStage');
    if (st && st.offsetParent) return;
    toast('3D 视图不可用：本环境没有 WebGL（看板照常）');
  }, 900);
}

/* 换读数只重建这一层；渲染器、相机、灯光一直留着。 */
let matClay = null, matHeat = null;
let pos = null, posAttr = null, geo = null, heatAttr = null, compAttr = null, susAttr = null,
    flagsAttr = null, bandAttr = null, uvDensityAttr = null, area3dAttr = null;
let mesh = null, wire = null, posed = null, posedGeo = null, posedAttr = null, marker = null;
let defLines = null, seamLines = null, seamPoints = null, current = [];
let posedSrc = -1, linePosArr = null, selPose = 0, uvDrawnKey = '';

const gateAsset = () => curAsset || _urlAsset;

/* 形变页三个视图：概览、3D 定位、读数表。 */
function setDefectTab(tab) {
  dTab = D_TAB_BY_KEY[tab] ? tab : 'overview';
  for (const s of D_TAB_SPECS) {
    const v = $(s.panel); if (v) v.hidden = s.key !== dTab;
    const b = $(s.id); if (!b) continue;
    b.classList.toggle('on', s.key === dTab);
    b.setAttribute('aria-selected', s.key === dTab ? 'true' : 'false');
    b.tabIndex = s.key === dTab ? 0 : -1;
  }
  if (dTab === 'overview' && _dReady) renderDefectOverview();
  if (dTab === 'table' && _dReady) renderEdgeTable();
  if (dTab === '3d' && _dReady) {
    if (D.poses && D.poses.length && !_d3dAutoFocused) {
      _d3dAutoFocused = true;
      selectPose(Math.min(Math.max(selPose, 0), D.poses.length - 1));
    }
    requestAnimationFrame(resize);
  }
  if (_dReady) syncUrl();   // 形变子页也进 URL；初始化阶段不写，避免把默认概览盖到深链上
}


function dataOwnership() {
  const dm = (metas || []).find(m => m.file === DATA) || {};
  const owner = dm.asset || null;
  const outfit = dm.outfit || null;
  const crossOutfit = !!(curOutfit && outfit && outfit !== curOutfit);
  return {
    owner, outfit, crossOutfit,
    foreign: !!(curAsset && owner && owner !== curAsset.dir) || crossOutfit,
    own: !!(curAsset && owner === curAsset.dir) && !crossOutfit,
  };
}

function renderDefectOverview() {
  const box = $('dSummary'), tb = $('dPoseTable'), cnt = $('dPoseCount'), guide = $('dGuide');
  if (!box || !tb) return;
  renderAssetLevel();
  const poses = D.poses || [];
  const hasMesh = !!(D.positions && D.positions.length);
  const ga = gateAsset();
  const _dmOwner = dataOwnership().owner;
  const hit = curAsset ? matchAssetDefect(curAsset, 'defect_') : null;
  const warn = $('dWarn');
  if (warn) {
    warn.removeAttribute('data-testid');   // 跨服装标记只属于当前这次判定，别残留到下一套
    const how = hit?.how;
    const srcName = (D.glb || D.source || '').split(/[\\/]/).pop() || '未知源件';
    const { owner: dmOwner, foreign, own, outfit: dmOutfit, crossOutfit } = dataOwnership();
    if (!curAsset) {
      warn.hidden = false; warn.className = 'dwarn';
      warn.textContent = '未选资产：下面数字只代表这份 json 本身，未与任何资产指针件核对。';
    } else if (!DATA) {
      warn.hidden = true;   // 空态走 #stats 的判词（含补跑命令），这里不重复
    } else if (D.generated_kind === 'obj_three') {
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
      warn.hidden = false; warn.className = 'dwarn';
      warn.textContent = '⚠ 读数归属未知（认不出资产目录）：下面数字只代表这份 json，未与当前资产核对。';
    } else {
      warn.hidden = false; warn.className = 'dwarn bad';
      warn.textContent = `⛔ ${matchNote(how || 'none')}：读数与指针件核对不上，先到「台账 → 数据源」确认归属与版本。`;
    }
  }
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
  const ps = poseSummary(D, gate);
  const ss = seamSummary(D);
  const gs = gateSummary(D, ga, gate, gateSrc, _dmOwner);
  const worst = ps.worst;
  const metric = (k, v, s) => `<div class="dmetric" data-testid="vw-defect-metric"><div class="k">${esc(k)}</div>`
    + `<div class="v">${v}</div><div class="s" title="${esc(s)}">${esc(s)}</div></div>`;
  box.innerHTML = [
    metric('最坏形变', worst ? `${ps.maxMmText}<small>mm</small>` : '—',
      worst ? `${ps.ratioText} · ${poseLabel(worst)}` : '本读数 0 姿态（结构模式）'),
    metric('超线边', ps.overText,
      worst ? `最坏${D.mode === 'anim' ? '帧' : '姿态'}下${ps.overKnown ? '（真值）' : '（该读数无 over 字段）'}`
              + ` · 本读数合计 ${ps.overTotalText} · 叠加层只画导出样本`
            : '最坏姿态下 · 与峰值成对读'),
    metric('接缝最坏', ss.text, ss.note),
    metric('gate', `${gate}<small>mm</small>`,
      `${gateSrc} · 身高 ${D.height_m ?? ga?.height_m ?? '?'}m × 0.9%${gs.owner ? ` · 读数归属 ${gs.owner}` : ''}`),
  ].join('');
  if (guide) guide.innerHTML =
    `<div class="dstep-quick">选姿态（排行/3D 列表点一行）→ 看模型（自动对准最坏边）→ 查数字（读数表逐条边）。`
    + `红线=超线边 · 实线=同壳裂口 · 点=跨连通块。</div>`;
  const caliber = $('dCaliber');
  if (caliber) caliber.innerHTML =
    `<div class="dstep dstep-note" data-testid="vw-defect-caliber"><b>口径</b>：本页数字是<b>诊断读数</b>（defect_export 重跑姿态导坐标），`
    + `不是交付判词——交付以 <code>asset.json</code> 的 <code>known_limits</code>/<code>over_total</code> 与 glb_probe 为准，两者可分叉。</div>`;
  renderPoseTable(poses, gate, selPose, worst);
  renderPoseBar();
}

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
  const srcNoteFor = file => {
    if (!/^defect_/.test((file || '').split('/').pop() || '')) return '';
    if (!curAsset) return '·' + matchNote('no-asset');
    const m = (metas || []).find(x => x.file === file);
    if (!m || !m.asset) return '·' + matchNote('unknown');
    if (m.asset !== curAsset.dir) return '·' + matchNote('foreign');
    const mstem = (((m.src_name || m.src || m.glb || m.source || '')).split(/[\\/]/).pop() || '')
      .replace(/\.[^.]+$/, '').toLowerCase();
    return '·' + matchNote(mstem === glbStemOf(curAsset).toLowerCase()
      || jsonStemOf(m.name, 'defect_').toLowerCase() === glbStemOf(curAsset).toLowerCase()
      ? 'exact' : 'older');
  };
  function renderSources() {
    const optFor = m => {
      const tag = sourceTag(m);
      return `<option value="${esc(m.file)}" ${m.file===DATA?'selected':''}>${esc(m.name)}（${tag}${m.file===DATA ? srcNoteFor(DATA) : ''}）</option>`;
    };
    const { mine, other, inert, otherOutfit } = groupSources(metas, { curAssetDir: curAsset?.dir, curOutfit });
    const grp = (text, arr, tail = '') => arr.length
      ? `<optgroup label="${esc(groupLabel(text, arr.length, tail))}">${arr.map(optFor).join('')}</optgroup>` : '';
    sel.innerHTML = (DATA ? '' : '<option value="" disabled selected>— 未选数据源 —</option>')
      + grp(`本资产 · ${curOutfit || '全部'}`, mine)
      + grp('本资产 · 其他服装', otherOutfit, '（不混入本套判读）')
      + grp('其他资产', other, '（参照，勿据此判读本资产）')
      + grp('不可渲染读数', inert, '（体检/轮廓对照，无网格快照）');
    const noteEl = $('srcNote');
    if (noteEl) {
      const note = DATA ? srcNoteFor(DATA).replace(/^·/, '') : '未选读数';
      noteEl.textContent = note;
      noteEl.classList.toggle('warn', !!note && /非指针|跨资产|未知|无/.test(note));
    }
    const card = m => {
      const c = sourceCard(m, { gate, curAssetDir: curAsset?.dir, sevCss, esc, when, fmt });
      return `<div class="irep" style="cursor:pointer" data-f="${esc(m.file)}" data-testid="vw-source-card" data-bad="${c.bad}" data-kind="${c.kind}">
        <div class="ih">${c.kindTag}${esc(m.name)}${c.isMine ? ' <span style="color:#7bd88f">·本资产</span>' : ''}</div>
        <span style="color:var(--dim)">${c.metaHtml}</span><br>${c.whoHtml}</div>`;
    };
    $('srcGrid').innerHTML = metas.length ? metas.map(card).join('')
      : '<div class="irep">暂无 defect 数据。先到「进门分析」粘 .glb 路径跑「出 defect 数据」。</div>';
    $('srcGrid').querySelectorAll('.irep').forEach(el => el.onclick = () => {
      if (el.dataset.bad === '1') { el.querySelector('.ih').textContent += '（⚠ 已损坏，加载会失败）'; return; }
      if (el.dataset.kind && el.dataset.kind !== 'defect' && !confirm('这不是缺陷导出（无网格快照），3D 视口会是空白。仍要打开吗？')) return;
      switchData(el.dataset.f, { tab: 'defect' });
    });
  }
  renderSources();
  sel.onchange = () => { if (!sel.value) return; switchData(sel.value, { tab: curTab }); };


  const out = $('anaout');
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

  $('btnAnimDefect').onclick = async () => {
    if (!path()) return show('⚠ 先填 .glb 绝对路径');
    $('btnAnimDefect').disabled = true; out.classList.add('busy');
    $('btnAnimDefect').textContent = '⏳ 逐帧动作中…';
    show('blender 跑逐帧动作形变…（每段动作每帧都算，5-15 分钟，别关页面）');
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
      if (r.ok) { $('refartpath').value = ''; await refreshStat(); }
    } catch (e) { show('⚠ 请求失败：' + e); }
  };

  let _intakeSeq = 0;
  async function loadIntake() {
    const seq = ++_intakeSeq;
    let items;
    try {
      items = await fetchJson('/api/intake', { timeout: 12000 });
    } catch (e) {
      if (seq !== _intakeSeq) return;
      vlog('intake', false, e);
      $('intakeGrid').innerHTML = `<div class="guide">approach /api/intake 加载失败：${esc(String(e))}</div>`;
      return;
    }
    if (seq !== _intakeSeq) return;
    const groups = {};
    for (const m of items) (groups[m.asset || '（未归属资产）'] ??= []).push(m);
    const gnames = Object.keys(groups).sort((a, b) =>
      (a === '（未归属资产）') - (b === '（未归属资产）') || a.localeCompare(b, 'zh'));
    $('intakeGrid').innerHTML = gnames.map(g => `
      <div style="grid-column:1/-1; color:#fff; font-size:12px; margin-top:4px">${g}
        <span style="color:var(--dim); font-size:10px">× ${groups[g].length} 份报告</span></div>
      ${groups[g].map(m => `<div class="irep" data-t="${encodeURIComponent(m.text.slice(0, 8000))}">
        <div class="ih">${m.name.replace(/^intake_?/, '').slice(0, 80)}
          ${m.broken ? '<span class="warn">⚠ 读不出</span>'
            : m.flags?.length ? `<span class="warn">⚠${m.flags.length}</span>`
            : m.risk_source === 'fallback' ? '<span class="warn">⚠ 兜底</span>'
            : '<span style="color:#7bd88f">✓</span>'}</div>
        ${m.broken ? `<div style="color:#ff8c42">⚠ 报告读不出：${esc(m.broken)}——不是「没风险」</div>` : ''}
        ${(m.flags || []).map(w => `<span class="warn">${w.replace(/</g, '&lt;')}</span>`).join('<br>') || ''}
        ${(m.neutral || []).map(w => `<span style="color:var(--dim)">${w.replace(/</g, '&lt;')}</span>`).join('<br>') || ''}
        ${!m.broken && !m.flags?.length && !m.neutral?.length
          ? (m.risk_source === 'fallback'
              ? '<span class="warn">⚠ 风险行按 ⚠ 前缀近似（intake_watch 不可用），可能少报——别当「无风险」</span>'
              : '<span style="color:#7bd88f">无风险</span>')
          : ''}
      </div>`).join('')}`).join('');
    $('intakeGrid').querySelectorAll('.irep').forEach(el => el.onclick = () => {
      if (!el.classList.contains('open')) { el.classList.add('open'); return; }  // 先展开，再点才全文到输出框
      show(decodeURIComponent(el.dataset.t));
    });
  }
  loadIntake();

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
  window.__cTabAudit = auditCritTabs();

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
    const v = stat.viewer;
    _svcMeta = stat.status_boot ? 'status 首次生成中'
      : 'status @ ' + String(stat.generated).slice(5, 19)
        + (v ? ` ｜ viewer ${v.sha} @ ${when(v.started)}` : '');
    paintStamp(null);   // 概览页无页级缓存读数，badge 露 status 时刻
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
      (stat.status_boot ? '<br><span class="warn">⏳ 首次生成 status.json 中，页面会自动更新</span>'
        : stat.status_refreshing ? '<br><span class="warn">⏳ status 已过期，后台刷新中；当前先显示旧读数，完成后自动更新</span>' : '') +
      (stat.status_stale ? '<br><span class="warn">⚠ 本轮 status 刷新失败/超时，下面全是旧读数（手动跑 python _rigcheck\\run.py status 看原因）</span>' : '') +
      (stat.status_refresh_error ? `<br><span class="warn">⚠ ${esc(stat.status_refresh_error)}</span>` : '') +
      ((stat.md_dangling || []).length
        ? `<br><span class="warn">⚠ 文档悬空引用 ${stat.md_dangling.length} 处（run.py status 可看明细）</span>` : '');
    const cardOf = a => {
      const st = (a.status || 'MISSING').toUpperCase();
      const glb = a.files?.glb?.exists ? `GLB ${a.files.glb.mb}MB` : 'GLB 缺';
      const meta = `${a.tri ? a.tri.toLocaleString()+' tri' : ''}${a.joints ? ' · '+a.joints+' joints' : ''}\n${glb}${a.known_limits_n ? ' · known_limits ' + a.known_limits_n : ''}`;
      const acts = (a.actions || []).join('\n');
      const hit = matchAssetDefect(a, 'defect_');
      const tok = (a.asset_id || '').split('_')[0];      // congyu_tripo → congyu
      const shot = (stat.shots_dirs || []).find(s => s.includes(tok) || s.includes((a.dir || '').split('-').pop()));
      const ds = a.deform_summary;
      const gateTag = ds ? ` / gate <b>${a.gate_mm ?? '?'}</b>mm` : '';
      const ov = deformOver(ds);
      const overTag = ov ? ` · 超线边 <b>${ov.n.toLocaleString()}</b>${ov.total ? '' : '<span class="warn">（最坏5姿态合计·未固化真值）</span>'}` : '';
      const pk = deformPeak(ds);
      const olp = overLinePoses(ds);
      const peakTag = pk ? ` · 峰值 <b>${esc(pk.bone)}</b> <b>${pk.mm}</b>mm`
        + (pk.full ? '' : '<span class="warn" title="asset.json 没固化 peak_mm，退回 worst[0]">（未取全量）</span>') : '';
      const edgeTag = (pk && ds.worst_mm != null && Math.abs(ds.worst_mm - pk.mm) > 0.005)
        ? ` · 撕边最多 ${esc(ds.worst_bone)} <span title="worst[0]：按超线边数排序的首条，不是峰值">${ds.worst_mm}mm</span>` : '';
      const olpTag = olp ? ` · 超线姿态 <b>${olp.n}</b>/${olp.m}<span style="color:var(--dim)">（${olp.pct}%）</span>` : '';
      const dsum = ds ? `<div class="dsum">形变 <b>${ds.poses_run}</b> 跑${peakTag}${edgeTag}${overTag}${olpTag}${gateTag}${pk && a.gate_mm ? `（${pk.mm > a.gate_mm ? '⌈' : '✓'}${(pk.mm / a.gate_mm).toFixed(1)}× gate）` : ''}</div>` : '';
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
    $('drawerGrid').innerHTML = stat.assets.map(a => {
      const tok = (a.asset_id || '').split('_')[0];
      const shot = (stat.shots_dirs || []).find(s => s.includes(tok) || s.includes((a.dir || '').split('-').pop()));
      return `<div class="ditem" data-dir="${esc(a.dir)}" data-testid="vw-drawer-item" title="${esc(a.dir)}（S${a.pointer ?? '—'}·${esc(a.status)}）">
        ${shot ? `<img src="/_rigcheck/reports/${shot}/${shot.replace(/^shots_/, '')}_grid.png" alt="" onerror="this.remove()" onload="this.style.display='block'">` : '<div class="ph">无图</div>'}
        <div><div class="dname">${esc(a.dir)}</div><div class="dmeta">${statusLabel(a.status)} · ${a.tri ? a.tri.toLocaleString() + ' tri' : '面数未知'}</div></div>
        <div class="dstage">S${a.pointer ?? '—'}</div></div>`;
    }).join('');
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
    const _srcQ = _setAssetFirstCall ? Q_INIT : q;
    _setAssetFirstCall = false;
    const oStmt = _srcQ.get('outfit'), gStmt = _srcQ.get('gen');
    const allOutfits = curAsset.outfits || [];
    const pickOutfit = allOutfits.some(o => o.name === oStmt) ? oStmt : null;
    const s35Name = curAsset.s35_outfit;
    const s35Pick = !pickOutfit && s35Name
      && allOutfits.some(o => o.name === s35Name)
      && visibleGensFor(curAsset, s35Name).length ? s35Name : null;
    curOutfit = pickOutfit || s35Pick
      || allOutfits.find(o => visibleGensFor(curAsset, o.name).length)?.name
      || allOutfits[0]?.name || null;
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
      recomputeGate(); applyData(); renderStats(); syncUrl({ dir });
    }
    emitStateHook();
  };
  $('gasset').onchange = e => setAsset(e.target.value, 'reload');
  bindDimPicker();
  renderOverview();
  const preDir = q.get('asset');
  if (preDir && findAsset(preDir)) setAsset(preDir,
    !DATA && q.get('tab') === 'defect' ? 'defect' : null);
  const startTab = startTabFromUrl() || 'overview';
  if (PANESET.includes(startTab)) {
    showPane(startTab);
    if (startTab === 'ledger') ledTab(['assets', 'intake', 'src', 'crit', 'help'].includes(q.get('sec'))
      ? q.get('sec') : ledSec);
    else if (startTab === 'defect') renderStats();
    else TABFN[startTab]?.();
    if (startTab === 'variant' && vTab !== 'overview') {
      const target = vTab;
      setTimeout(() => setVariantTab(target), 0);
    }
  }
  gotoDefect = (f, dir) => {
    if (dir && findAsset(dir)) setAsset(dir, null);
    return switchData(f, { tab: 'defect' });
  };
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

  async function refreshStat(opts = {}) {
    const poll = !!opts.poll;
    const force = opts.force !== false;
    const forceFollowup = !poll ? force : _statusForcePending;
    const seq = ++_statRefreshSeq;
    if (!poll) {
      cancelStatusPoll();
      _statusPollTries = 0;
      _statusForcePending = force;
      $('btnRailRefresh').disabled = true;
      $('btnRailRefresh').textContent = '⟳…';
    }
    try {
      const url = '/api/status' + (force ? '?force=1' : '');
      const nextStat = await fetchJson(url, { timeout: poll ? 12000 : 20000 });
      if (seq !== _statRefreshSeq) return;   // 手动刷新已开始，旧 poll 不得回写
      stat = nextStat;
      // 过期 status 的后台刷新：先保留旧读数，轮询到新文件再重铺。
      if (stat?.status_refreshing) {
        if (_statusPollTries >= 8) {
          stat.status_refreshing = false;
          stat.status_refresh_error = '后台刷新超过 10s，请手动刷新（⟳）';
        }
        renderOverview();
        if (stat.status_refreshing) scheduleStatusPoll();
        return;
      }
      await metasFresh();
      if (seq !== _statRefreshSeq) return;
      // 手动 force 现在先回旧 payload，真正新读数在随后的 poll 里到；
      // 派生缓存与进门报告要等这次 poll 成功后再清/重拉，否则会停在旧图。
      if (!poll || forceFollowup) {
        clearCaches();
        _statusForcePending = false;
      }
      if ((!poll || forceFollowup) && (ledSec === 'crit' || curTab === 'ledger')) critPanel.resetCrit();
      const g0 = gate;
      recomputeGate();
      renderSources(); renderOverview();
      if (!poll || forceFollowup) loadIntake();
      if (g0 !== gate) applyData();   // 只有阈值真变了才重铺热力色/姿态列表（省一次数 MB 重建）
      renderStats();
      if (curTab !== 'defect') TABFN[curTab]?.();
      if ((!poll || forceFollowup) && curTab === 'ledger' && ledSec === 'crit') await critFetch(true);
      _statusPollTries = 0;
      emitState();
    } catch (e) {
      if (seq !== _statRefreshSeq) return;
      if (!poll) _statusForcePending = false;
      $('astatus').textContent = '⚠ 刷新失败：' + e;
      if (poll) scheduleStatusPoll();
    } finally {
      if (!poll) {
        $('btnRailRefresh').disabled = false;
        $('btnRailRefresh').textContent = '⟳';
      }
    }
  }
  $('btnRailRefresh').onclick = () => refreshStat();
  const newForm = $('newForm');
  $('btnNew').onclick = () => {
    const open = newForm.style.display !== 'block';
    newForm.style.display = open ? 'block' : '';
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
    setAsset(r.dir, null);
    showPane('refimg');
    syncUrl({ dir: r.dir, tab: 'refimg' });
  };
  refreshStatHook = refreshStat;
  renderSourcesHook = renderSources;
} else {
  $('astatus').textContent = '裸 http.server 模式：仅缺陷定位可用；正式启动请用 python _rigcheck\\run.py serve';
}

/* 键盘、焦点、ARIA 状态；面板与抽屉的细节在 js/ui.js。 */
const ui = createUi({ $, escapeTail: e => {
    const t = $('tip');
    if (t && t.style.display === 'block') { t.style.display = 'none'; e.preventDefault(); }
  } });
const { setDrawer, openPanel, togglePanel, focusablesIn } = ui;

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

(function vtabKeys() {
  const tl = $('vTabs');
  if (!tl) return;
  tl.addEventListener('keydown', e => {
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

/* 颜色按形变倍数取对数：1 倍黄、8 倍紫，色标在 configs.js。 */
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
  gate = D.gate_mm || a?.gate_mm || 9;
  gateSrc = D.gate_mm ? '当前 defect json' : (a?.gate_mm ? '资产指针件' : '缺省');
}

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

/* 叠加层：超线边画线、接缝画点，需要时才建。 */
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
  if (defLines) { defLines.visible = $('tDef').checked; scene.add(defLines); }
  if (seamLines) { seamLines.visible = $('tSeam').checked; scene.add(seamLines); }
  if (seamPoints) { seamPoints.visible = $('tSeam').checked; scene.add(seamPoints); }
}

function setPosed(i) {
  if (posedGeo && posedAttr && i >= 0 && i < D.poses.length && D.poses[i].posed_positions) {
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
  if (whiteStageActive() && D.generated_kind === 'area3d' && area3dAttr) {
    geo.setAttribute('color', area3dAttr);
    mesh.material = matHeat;
    return;
  }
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
  const eff = effDMode();
  const attr = eff === 'sus' ? susAttr
             : eff === 'comp' ? compAttr
             : eff === 'heat' ? heatAttr : null;
  if (attr) { geo.setAttribute('color', attr); mesh.material = matHeat; }
  else mesh.material = matClay;   // clay：单色材质
  uv2dSync();
}

/* UV 密度模式下，2D 岛与 3D 面互相高亮。 */
var uv2dBase = null, uv2dGrid = null, uv2dKey = '', uv2dHover = -1, uv2dHiMesh = null;
const UV2D_N = 32;
var uv2dRange = null;
function uv2dStretch(t) {
  if (!uv2dRange) return t;
  const [lo, hi] = uv2dRange;
  return Math.max(0, Math.min(1, (t - lo) / Math.max(1e-6, hi - lo)));
}
function uv2dComputeRange() {
  const a = Array.isArray(D.uv_density) ? D.uv_density : null;
  if (!a || a.length < 100) { uv2dRange = null; return; }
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

function applyToggles() {
  if (mesh) mesh.visible = $('tMesh').checked;
  if (wire) wire.visible = $('tWire').checked;
  const canPosed = !!(posed && D.poses.some(p => p.posed_positions));
  if (posed) posed.visible = $('tPosed').checked && canPosed;
  setPosed(posed && posed.visible && D.poses[selPose]?.posed_positions ? selPose : -1);
  applySurface();
  renderDefLegend();
}

/* 点列表和敲键盘走同一条选中路径。 */
function selectPose(i) {
  const p = D.poses[i];
  if (!p) return;
  selPose = i; markSel();
  renderPoseBar();
  if ($('tAll').checked) $('tAll').checked = false;
  rebuildOverlay();
  focusWorst(p);
  if ($('tPosed').checked) { setPosed(p.posed_positions ? i : -1); rebuildOverlay(); }
  syncUrl();
}

/* 给读屏软件一句话描述当前 3D 画面。 */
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

/* 换数据要重画姿态列表，选中回到第一个。 */
let poseQ = '', poseOverOnly = false;
function renderPoseList() {
  const list = $('list');
  list.innerHTML = '';
  const q = poseQ.trim().toLowerCase();
  let shown = 0;
  for (const { p, i } of poseOrder(D.poses)) {
    const row = poseRowView(p, gate);
    const hay = `${poseLabel(p)} ${row.topBone ? boneName(row.topBone) : ''}`;
    if (!poseMatches(hay, row.over, q, poseOverOnly)) continue;
    shown++;
    const div = document.createElement('div');
    div.className = 'pose';
    div.setAttribute('data-testid', 'vw-pose-item');   // 152/AI 契约：条目可寻址（下标在 data-pose-index）
    div.dataset.poseIndex = String(i);
    div.setAttribute('role', 'option');
    div.setAttribute('aria-selected', 'false');
    div.tabIndex = -1;                             // 漫游 tabindex：只有选中项能 Tab 到
    const topBone = row.topBone ? ` · 主骨 ${boneName(row.topBone)}` : '';
    const seamTxt = row.seamN ? ` · 缝样${row.seamN}` : '';
    div.innerHTML = `<b>${esc(poseLabel(p))}</b> <span class="m">${fmtMm(p.max_mm)}mm<span class="r" style="background:${row.bg};color:${SEV_HEX[row.bandIndex]}">${row.ratioText}×</span></span> <span class="o">· ${row.over} 边${seamTxt}${esc(topBone)}</span>`;
    div.dataset.poseMaxMm = String(p.max_mm);
    div.dataset.poseOver = String(row.over);
    div.dataset.poseLabel = poseLabel(p);
    div.onclick = () => selectPose(i);
    div.onkeydown = e => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); selectPose(i); }
    };
    list.appendChild(div);
  }
  if (!shown) list.innerHTML = `<div class="pose-empty">${D.poses.length
    ? '没有匹配的姿态；清空筛选或取消「只看超线」。'
    : '暂无姿态读数。'}</div>`;
  $('poseCount').textContent = `${shown} / ${D.poses.length}`;
  markSel();
}
$('poseSearch')?.addEventListener('input', e => { poseQ = e.target.value; renderPoseList(); });
$('poseOverOnly')?.addEventListener('change', e => { poseOverOnly = e.target.checked; renderPoseList(); });

function markSel() {
  [...$('list').children].forEach(el => {
    if (!el.dataset.poseIndex) return;   // 空态提示不是姿态项
    const on = Number(el.dataset.poseIndex) === selPose;
    el.classList.toggle('sel', on);
    el.setAttribute('aria-selected', on ? 'true' : 'false');
    el.tabIndex = on ? 0 : -1;                                  // 漫游 tabindex
  });
}

/* 超线边读数有文本出口，脚本可以直接读。 */
const EDGE_LIMIT = 400;   // 表里最多列多少行（每行 8 列；全量可能几万行，列前 N 条并写明）
const EDGE_FILTER_IDS = ['fPose', 'fSeam', 'fCross'];
function edgeFilters() {
  const o = {};
  for (const id of EDGE_FILTER_IDS) o[id] = !!$(id)?.checked;
  return o;
}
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
  if (f.fSeam) rows = rows.filter(r => r.type === 'seam');
  if (f.fCross) rows = rows.filter(r => r.type === 'seam' && !r.same);
  return rows;
}
function renderEdgeTable() {
  const box = $('edgeTable');
  if (!box) return;
  if (!allRecords.length) {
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
      fOn.map(k => ({ fPose: '当前姿态', fSeam: '接缝', fCross: '跨连通块' })[k]).join(' + ')) : '') +
    hr('本表已列', shown.length, rows.length > shown.length ? `前 ${EDGE_LIMIT} 条 · 按 mm 降序` : '全部');
  const enote = `⚠ ${trunc}<b>最大值可信、条数不可信</b>——判「坏得多不多」看上面的真实总数，别按本表行数想。`
    + (isAnim ? `动作读数只导「有超线」的前若干帧，故真实总数是本读数已导 ${t.poseN} 帧之和，非全片。`
              : '每姿态超线接缝对数探针未导出，故接缝只有候选池与本姿态样本数。')
    + `真实总数按姿态独立计数，同一根边跨姿态重复计（≠不同边的条数）。`
    + `本表是诊断读数（defect_export），交付判词认 asset.json 的 known_limits / over_total 与 glb_probe——两者可分叉。`;
  const trs = shown.map(r => {
    const pi = D.poses.indexOf(r.pose);
    return `<tr data-testid="vw-edge-row" data-pose-index="${pi}">` +
      `<td>${esc(poseLabel(r.pose))}</td>` +
      `<td>${r.type === 'deform' ? '形变' : '接缝' + (r.same ? '（同壳）' : '（跨连通块）')}</td>` +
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

/* UV 预览从浮层搬到「贴图 UV」主屏。 */
function drawUV() {
  const cv = document.getElementById('uvcv');
  if (!cv) return;
  const tex = (D.textures || []).find(t => t.img);
  const key = DATA + '|' + (tex ? tex.img : '') + '|' + ((D.uvs || []).length);
  if (key === uvDrawnKey) return;
  uvDrawnKey = key;
  const ctx = cv.getContext('2d');
  ctx.fillStyle = '#0b0d10'; ctx.fillRect(0, 0, cv.width, cv.height);
  const draw = (img) => {
    if (img) ctx.drawImage(img, 0, 0, cv.width, cv.height);
    if (!D.uvs || !D.uvs.length || !D.triangles) {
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
    ctx.lineWidth = 0.4;
    for (let t = 0; t < tri.length; t += 3) {
      const a = tri[t] * 2, b = tri[t+1] * 2, c = tri[t+2] * 2;
      const u0 = D.uvs[a], v0 = D.uvs[a+1], u1 = D.uvs[b], v1 = D.uvs[b+1], u2 = D.uvs[c], v2 = D.uvs[c+1];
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
    const m = (metas || []).find(x => x.file === DATA);
    const td = m?.tex_dims;
    $('uvtex').textContent = td ? `贴图 ${td.w}×${td.h}${td.pow2 ? '（2 的幂 ✓）' : '（⚠ 非 2 的幂，mipmap 不生效）'}` : '';
    const im = new Image();
    im.onload = () => draw(im);
    im.onerror = () => { uvDrawnKey = ''; draw(null); };
    im.src = DATA.replace(/[^/]*$/, '') + encodeURIComponent(tex.img);
  } else draw(null);
}

/* 换读数：拉数据、重算、重建数据层、就地重画；慢的旧请求直接丢弃。 */
async function switchData(url, opts = {}) {
  const next = url || '';
  const seq = ++_switchSeq;
  const same = next === DATA && !opts.force;
  if (!same) {
    _dataCtrl?.abort();
    _dataCtrl = new AbortController();
  }
  try {
  if (opts.fresh) {   // 刚跑完 defect 导出：新文件要先进数据源，否则下拉与归属都对不上
    await metasFresh();
    if (seq !== _switchSeq) return false;
    cacheDel('defect', next);   // R14：同名重导 = 内容已更新，读数缓存必须作废再取
  }
  if (next === DATA && !opts.force) {
    if (opts.tab) showPane(opts.tab);
    return true;
  }
  const ok = await loadJson(next, seq, same ? null : _dataCtrl?.signal);
// 旧请求晚到就丢弃，避免把 A 的数据画到 B 上。
  if (seq !== _switchSeq || !ok) return false;
  DATA = next;
  vlog('switchData.load ' + (next.split('/').pop() || next), !D.load_error, D.load_error);
  recomputeGate();
  applyData();
  renderStats();
  renderSourcesHook();
  syncUrl(opts);
  if (opts.tab) showPane(opts.tab);
  console.log('[viewer] defect data:', DATA, (D.poses?.length || 0) + ' poses');   // 整包 D 数 MB，别灌控制台
  emitState();
  vlog('switchData.done tab=' + (opts.tab || curTab), true);
  return true;
  } catch (e) {
    if (seq !== _switchSeq) return false;
    vlog('switchData FAILED at ' + (DATA || next), false, e);
    if (opts.tab && !D.load_error) { try { showPane(opts.tab); } catch (_) {} }
    return false;
  }
}

function syncUrl(opts = {}) {
  const p = new URLSearchParams(location.search);
  if (DATA) p.set('data', DATA); else p.delete('data');
  const dir = opts.dir ?? (curAsset && curAsset.dir);
  if (dir) p.set('asset', dir);
  const tab = opts.tab ?? curTab;
  if (tab) p.set('tab', tab);
  const _rt = curTab === 'refimg' ? pageTabs.active() : 'refs';
  if (_rt !== 'refs') p.set('rtab', _rt); else p.delete('rtab');
  const _ut = curTab === 'uv' ? pageTabs.active() : 'read';
  if (_ut !== 'read') p.set('utab', _ut); else p.delete('utab');
  if (curTab === 'variant' && vTab !== 'overview') p.set('vtab', vTab); else p.delete('vtab');
  if (curTab === 'defect' && dTab !== 'overview') p.set('dtab', dTab); else p.delete('dtab');
  if (curTab === 'ledger' && ledSec !== 'assets') p.set('sec', ledSec); else p.delete('sec');
  if (curTab === 'ledger' && ledSec === 'crit' && critPanel.cViewKey() !== 'queue') p.set('cview', critPanel.cViewKey()); else p.delete('cview');
  if (curTab === 'variant' && vTab === '3d' && vMode !== 'sus') p.set('vmode', vMode); else p.delete('vmode');
  if (curOutfit && (curAsset?.outfits || []).length > 1) p.set('outfit', curOutfit); else p.delete('outfit');
  if (curGen && (curAsset?.generations || []).length > 1) p.set('gen', curGen); else p.delete('gen');
  if (D.poses.length) p.set('pose', String(selPose)); else p.delete('pose');
  const off = TOGGLE_IDS.filter(id => { const el = $(id); return el && !el.checked; });
  if (off.length) p.set('off', off.join(',')); else p.delete('off');
  if (dmode !== 'clay') p.set('dmode', dmode); else p.delete('dmode');
  history.replaceState(null, '', '?' + p.toString());
  q = new URLSearchParams(p);   // 深链判据（q）跟着 URL 走，别停在首次加载的参数上（URLSearchParams 没有 clear()）
  emitStateHook();
}

/* 链接里带视图状态，刷新或分享后回到同一屏。 */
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
  const dm = q.get('dmode');
  if (dm && D_MODES.includes(dm)) setDMode(dm, true);
}

/* 姿态快照和叠加层一起重建，保证跟当前数据同源。 */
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
  _d3dAutoFocused = false;
  if (!matClay) {
    matClay = new THREE.MeshStandardMaterial({ color: 0x9aa3ad, roughness: .85, metalness: 0, flatShading: true,
      side: THREE.DoubleSide,   // 生成件薄壳大量翻面（v1 载读 92 条绕向冲突边）：单面剔除=翅膀忽隐忽现，误判缺件
      polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2 });
    matHeat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: .85, metalness: 0, flatShading: true,
      side: THREE.DoubleSide,
      polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2 });
  }
  if (!D.positions || !D.positions.length) {
    pos = new Float32Array(0); linePosArr = null; posAttr = null; geo = null; heatAttr = null; posedAttr = null;
    allRecords = []; current = []; seamWorst = '—'; seamFull = false; seamWorstNote = '';
    $('list').innerHTML = '';
    $('edgeTable').textContent = '无超线边读数（本读数没有网格快照）。';
    $('tPosed').disabled = true;
    dmodeOff('comp', true); dmodeOff('sus', true);
    drawUV();
    return;
  }
  pos = new Float32Array(D.positions.flat());
  posAttr = new THREE.BufferAttribute(pos, 3);
  geo = new THREE.BufferGeometry();
  geo.setAttribute('position', posAttr);
  geo.setIndex(D.triangles.flat());
  geo.computeVertexNormals();
  geo.computeBoundingBox();
  center = geo.boundingBox.getCenter(new THREE.Vector3());
  radius = geo.boundingBox.getSize(new THREE.Vector3()).length() / 2;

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

  if (D.components && D.components.length === D.n_verts) {
    const cc = new Float32Array(D.components.length * 3);
    const tmp = new THREE.Color();
    for (let i = 0; i < D.components.length; i++) {
      tmp.setHSL((D.components[i] * 0.618033988749895) % 1, .5, .6);
      cc[i * 3] = tmp.r; cc[i * 3 + 1] = tmp.g; cc[i * 3 + 2] = tmp.b;
    }
    compAttr = new THREE.BufferAttribute(cc, 3);
  }
  if (D.suspect && D.suspect.length === D.n_verts) {
    const sa = new Float32Array(D.suspect.length * 3);
    const cOk = new THREE.Color(0x3a5c46), cSus = new THREE.Color(SUS_COLOR);
    for (let i = 0; i < D.suspect.length; i++) {
      const c = D.suspect[i] ? cSus : cOk;
      sa[i * 3] = c.r; sa[i * 3 + 1] = c.g; sa[i * 3 + 2] = c.b;
    }
    susAttr = new THREE.BufferAttribute(sa, 3);
  }
  const fillAttr = (arr, colorMap) => {
    if (!arr || arr.length !== D.n_verts) return null;
    const out = new Float32Array(arr.length * 3), tmp = new THREE.Color();
    for (let i = 0; i < arr.length; i++) {
      tmp.set(colorMap[arr[i]] ?? '#888780');
      out[i * 3] = tmp.r; out[i * 3 + 1] = tmp.g; out[i * 3 + 2] = tmp.b;
    }
    return new THREE.BufferAttribute(out, 3);
  };
  let flagArr = D.flags;
  if (Array.isArray(D.parts) && D.parts.some(p => p && 'suspect' in p) &&
      Array.isArray(D.components) && D.components.length === D.n_verts) {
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
  if (D.generated_kind === 'area3d' && Array.isArray(D.vertex_shell) &&
      D.vertex_shell.length === D.n_verts && Array.isArray(D.shells)) {
    area3dAttr = new THREE.BufferAttribute(new Float32Array(D.n_verts * 3), 3);
    paintAreaShells();
  }
  dmodeOff('comp', !compAttr);
  dmodeOff('sus', !susAttr);
  if (!uvDensityAttr && vMode === 'uvdensity') setVMode('clay', true);

  const wireGeo = new THREE.BufferGeometry();
  wireGeo.setAttribute('position', posAttr);
  wireGeo.setIndex((D.edges || []).flat());
  wire = new THREE.LineSegments(wireGeo,
    new THREE.LineBasicMaterial({ color: 0x5a6673, transparent: true, opacity: .5 }));
  scene.add(wire);

  posedGeo = new THREE.BufferGeometry();
  posedAttr = new THREE.BufferAttribute(new Float32Array(pos), 3);   // 专用缓冲，选姿态就地覆写用（R14）
  posedGeo.setAttribute('position', posedAttr);
  posedGeo.setIndex((D.edges || []).flat());
  posed = new THREE.LineSegments(posedGeo,
    new THREE.LineBasicMaterial({ color: 0x7ec8e3, transparent: true, opacity: .85 }));
  scene.add(posed);
  linePosArr = pos;
  $('tPosed').disabled = !D.poses.some(p => p.posed_positions);

  allRecords = [];
  for (const p of D.poses) {
    for (const [a, b, mm, dA, dB] of p.edges)
      allRecords.push({ a, b, mm, domA: dA, domB: dB, type: 'deform', pose: p });
    for (const [a, b, mm, same, dA, dB] of p.seam)
      allRecords.push({ a, b, mm, domA: dA, domB: dB, type: 'seam', pose: p, same });
  }
  allRecords.sort((a, b) => b.mm - a.mm);
  {
    const _ss = seamSummary(D);
    seamFull = _ss.full;
    seamWorst = _ss.text;
    seamWorstNote = _ss.note;
  }

  if (marker) { marker.geometry.dispose(); marker.geometry = new THREE.SphereGeometry(radius * .012, 12, 8); }

  renderPoseList();
  restoreUrlState();
  applyToggles();
  rebuildOverlay();
  renderEdgeTable();
  frameCamera();
  drawUV();
}

/* 动作模式的姿态标签来自导出文件。 */
const poseLabel = p => p.label ? p.label
                              : p.pose ? `${p.pose} ${p.axis}${p.deg > 0 ? '+' : ''}${p.deg}°`
                              : `${p.bone} ${p.axis}${p.deg > 0 ? '+' : ''}${p.deg}°`;

/* 界面文案集中在这里，改词只改一处。 */
function syncStatsLive() {
  const live = $('statsLive');
  if (!live) return;
  const d = document.createElement('div');
  d.innerHTML = $('stats').innerHTML;
  live.textContent = d.textContent.replace(/\s+/g, ' ').trim();
}
function renderStats() {
updateCanvasLabel();
const empty = statsEmpty({ D, DATA, curAsset, metas, esc });
const _dm = empty ? {} : (metas || []).find(m => m.file === DATA) || {};   // 本读数的归属/探针/时点（后端带出）
const _ga = gateAsset();   // 纯读（curAsset || _urlAsset），空态也留原值，不改语义
if (empty) {
  if (empty.html) $('stats').innerHTML = empty.html; else $('stats').textContent = empty.text;
  syncStatsLive();   // 空态也要播报，别只留视觉区
} else {
  const m = statsRows({ D, dm: _dm, curAssetDir: curAsset?.dir, ga: _ga, gate, gateSrc, sevCss });
  $('stats').innerHTML = m.rows.map(statsRowHtml).join('');
  $('poseCount').textContent = String(m.posesCount);
  syncStatsLive();
}
  renderDefectOverview();
  renderPoseBar();
}

function focusWorst(p) {
  const rec = p.edges[0];
  if (!rec || !pos || !pos.length) return;
  const mid = new THREE.Vector3((pos[rec[0] * 3] + pos[rec[1] * 3]) / 2,
    (pos[rec[0] * 3 + 1] + pos[rec[1] * 3 + 1]) / 2, (pos[rec[0] * 3 + 2] + pos[rec[1] * 3 + 2]) / 2);
  const dir = camera.position.clone().sub(controls.target).normalize();
  const focus = center.clone().lerp(mid, .55);
  controls.target.copy(focus);
  camera.position.copy(focus).add(dir.multiplyScalar(radius * 1.75));
}

/* 开关只注册一次；闭包读最新绑定，换数据不用重挂。 */
$('tMesh').onchange = e => { if (mesh) mesh.visible = e.target.checked; };
document.querySelectorAll('input[name="dmode"]').forEach(r => r.onchange = () => setDMode(r.value));
$('tWire').onchange = e => { if (wire) wire.visible = e.target.checked; };
$('tDef').onchange = () => { if (defLines) defLines.visible = $('tDef').checked; renderDefLegend(); };
$('tSeam').onchange = () => { const on = $('tSeam').checked;
  if (seamLines) seamLines.visible = on; if (seamPoints) seamPoints.visible = on;   // 154 §六：同壳线与跨件点同属「接缝」图层，开关要管住两个
  renderDefLegend();
};
$('tAll').onchange = () => rebuildOverlay();
for (const id of EDGE_FILTER_IDS) {
  const el = $(id);
  if (el) el.onchange = () => { renderEdgeTable(); emitState(); };
}
$('tPosed').onchange = e => {
  if (!posed) return;
  posed.visible = e.target.checked;
  if (e.target.checked) {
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

/* 点画布时选中屏幕上最近的那条叠加边。 */
const tip = $('tip');
let downXY = null;
canvas.addEventListener('pointerdown', e => downXY = [e.clientX, e.clientY]);
canvas.addEventListener('pointerup', e => {
  if (!downXY || Math.hypot(e.clientX - downXY[0], e.clientY - downXY[1]) > 4) return;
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

/* 四版同看：一块画布分四格，共用一个相机。 */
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
  $('v3dSummary').innerHTML = quadMeta.length ? '已退出对比。点「3D」tab 看单版。' : '—';
  disposeQuad();
  if (renderer) renderer.setScissorTest(false);
  requestAnimationFrame(resize);
}
async function toggleQuad() {
  if (quadOn) return exitQuad();
  const dir = curAsset?.dir;
  if (!dir) return toast('先在顶栏选资产');
  const pm = await partmap(dir);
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
      <small>连通块 ${v.n_parts ?? '—'} · 可疑 ${v.n_suspect ?? 0} · ${(v.verts ?? 0).toLocaleString()}v</small></div>`).join('');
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


/* window.__V 是给脚本和测试的结构化出口，别删。 */
function snapshot() {
  return {
    ready: !!window.__viewerReady,
    asset: curAsset ? curAsset.dir : null,
    asset_status: curAsset ? curAsset.status : null,
    outfit: curOutfit || null,
    data_outfit: (metas || []).find(m => m.file === DATA)?.outfit || null,
    data_cross_outfit: dataOwnership().crossOutfit,
    gen: curGen || null,
    tab: curTab,
    vtab: curTab === 'variant' ? vTab : null,
    utab: curTab === 'uv' ? pageTabs.active() : null,
    dtab: curTab === 'defect' ? dTab : null,
    vmode: curTab === 'variant' && vTab === '3d' ? vMode : null,
    dmode: curTab === 'defect' ? effDMode() : null,
    data: DATA || null,
    data_owner: dataOwnership().owner,
    data_foreign: dataOwnership().foreign,
    caliber: 'diagnostic',
    s35: (window.__S35 && curAsset && window.__S35.asset === curAsset.dir) ? window.__S35 : null,
    gate_mm: gate,
    gate_src: gateSrc,
    sel_pose: selPose,
    pose_count: D.poses.length,
    poses: D.poses.map((p, i) => ({ i, label: poseLabel(p), max_mm: p.max_mm, over: p.over,
      seam_over: p.seam_over ?? null,
      bone: (p.bones && p.bones.length) ? boneName(p.bones[0]) : null })),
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
    edges_true_total: edgeTotals().overTrue,
    edges_filtered: edgeFiltered().length,
    edge_filters: edgeFilters(),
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
  renderCalls: () => (renderer ? renderer.info.render.calls : 0),
/* window.__V 是给脚本和测试的结构化出口，别删。 */
  snapshot,
  json: () => JSON.stringify(snapshot()),
  setPose: (i) => {
    if (!Number.isInteger(i) || i < 0 || i >= D.poses.length) return false;
    selPose = i; markSel();
    if ($('tAll').checked) $('tAll').checked = false;
    rebuildOverlay();
    syncUrl();
    return window.__viewerState;
  },
  testids: () => [...document.querySelectorAll('[data-testid]')].map(e => e.getAttribute('data-testid')),
};

/* 首屏：数据到了再建数据层，之后换读数走 switchData。 */
marker = new THREE.Mesh(new THREE.SphereGeometry(.01, 12, 8),
  new THREE.MeshBasicMaterial({ color: 0xffffff }));
marker.visible = false;
scene.add(marker);

await loadJson(DATA);
recomputeGate();
applyData();
renderStats();
_dReady = true;
wireDefectTabs();
function wire3DDock(btnId, bodyId) {
  const btn = $(btnId), body = $(bodyId);
  if (!btn || !body) return;
  const apply = open => {
    body.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
    btn.textContent = open ? '图层 / 图例 ▴' : '图层 / 图例 ▾';
  };
  btn.onclick = () => apply(body.hidden);
  const dock = btn.closest('.d3d-dock');
  dock?.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !body.hidden) { e.stopPropagation(); apply(false); btn.focus(); }
  });
  document.addEventListener('pointerdown', e => {
    if (!body.hidden && dock && !dock.contains(e.target)) apply(false);
  });
  apply(false);
}
wire3DDock('dDockBtn', 'dDockBody');
wire3DDock('vDockBtn', 'vDockBody');
function wire3DFold(btnId, hostId) {
  const btn = $(btnId), host = $(hostId);
  if (!btn || !host) return;
  const apply = fold => {
    host.classList.toggle('d3d-folded', fold);
    btn.textContent = fold ? '展开左栏 ⟩' : '收起左栏 ⟨';
    btn.setAttribute('aria-pressed', String(fold));
  };
  btn.onclick = () => apply(!host.classList.contains('d3d-folded'));
  apply(false);
}
wire3DFold('dFoldBtn', 'dViewStage');
wire3DFold('vFoldBtn', 'v3dHost');
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && curAsset?.dir) cacheDel('partmap', curAsset.dir);
});
pageTabs.wire();
(function wireUV3DControls() {
  const close = $('uv3dClose');
  if (close) close.onclick = () => { releaseViewport(); requestAnimationFrame(resize); };
  document.querySelectorAll('input[name="uv3dMode"]').forEach(r => r.onchange = () => setVMode(r.value));
  const aClose = $('uvArea3dClose');
  if (aClose) aClose.onclick = () => { releaseViewport(); requestAnimationFrame(resize); };
  for (const [id, view] of [['uvAreaFront', 'front'], ['uvAreaSide', 'side'], ['uvAreaTop', 'top']]) {
    const b = $(id); if (b) b.onclick = () => setAreaView(view);
  }
  const anClose = $('anim3dClose');
  if (anClose) anClose.onclick = () => { releaseViewport(); requestAnimationFrame(resize); };
  document.querySelectorAll('input[name="anim3dMode"]').forEach(r => r.onchange = () => setDMode(r.value));
})();
setDefectTab(dTab);
renderSourcesHook();
const _renderLoop = () => {
  const vp = $('viewport');
// 视口看不见就一帧都不画，省 GPU。
  if (!vp || vp.offsetParent === null) return;
  controls.update();
  if (quadOn && quadScenes.length) {
    const _dpr = renderer.getPixelRatio();
    const w = renderer.domElement.width / _dpr, h = renderer.domElement.height / _dpr;
    const hw = Math.floor(w / 2), hh = Math.floor(h / 2);
    camera.aspect = hw / hh; camera.updateProjectionMatrix();
// 四格用 scissor 分区各画各的，共用一块画布。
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
};
// 有渲染器才起循环；没有就只跑看板。
if (renderer) renderer.setAnimationLoop(_renderLoop);
if (stat?.status_refreshing) scheduleStatusPoll();
window.__viewerReady = true;
emitState();
console.log('[viewer] defect data:', DATA, (D.poses?.length || 0) + ' poses');   // 整包 D 数 MB，别灌控制台
