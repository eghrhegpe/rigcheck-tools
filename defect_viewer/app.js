/* 控制台前端：把 /api 读数铺成阶段轴与各页视图，维护 3D 视口。 */
import {finding as g1Label, readViewerRef, renderEvidenceCard, g1CardView} from "./js/evidence_semantics.mjs";
import * as THREE from 'three';
import { injectTwoSidedNormal } from './js/twoside.js';
import { resBadge } from './js/resolution_tag.js';
import { esc, fmtMm, boneName, TOGGLE_IDS, D_MODES, when, normalizeD, emptyD, deformOver,
  RENDER_ROLE, renderOf, imgTag, statusLabel, stemOf,
  worstPose, ratioOf, deformPeak, overLinePoses, flagsBy, flagLevel, groupFlags, sevHex,
  critQueueSort, critAgeText, critAgeClass, critPlanSummary, critSettleCmd, critAssetsInline,
  boneAxisHtml, seamSlipHtml, glbGateBriefHtml } from './js/util.js';
import { members, selectionKey } from './js/selection.js';
import { aim, standardView, fitDistance } from './js/camera.js';
import { createStage } from './js/stage3d.js';
import { createViewportController } from './js/viewport.js';
import { createStageMachine } from './js/stage_machine.mjs';
import { createAnimPane } from './js/anim.js';
import { createHomePane } from './js/home.js';
import { stageLanes, pageUnlockedByU, U_PAGE_MIN } from './js/stage_lanes.js';
import { compactAssetLabel, topVerdict } from './js/top_verdict.js';
import { renderTools } from './js/tools.js';
import { createRefImgPane } from './js/refimg.js';
import { createDataLoader } from './js/data_loader.js';
import { createPageTabHost } from './js/page_tabs.js';
import { cacheGet, cacheSet, cacheAge, clearCaches, cacheDel, cachedJson, cacheEpoch, isErrorPayload } from './js/cache.js';
import { fetchJson } from './js/fetch_json.js';
import { createJobClient, JOB_KIND_LABEL } from './js/jobs.js';
import { STAGE_MIN, STAGE_CMD, PANESET, PAGE_META, D_TAB_SPECS, D_TAB_BY_KEY,
  V_TAB_SPECS, V_TABS, V_TAB_BY_KEY, VMIRROR, BAND5, BAND_EDGES,
  C_TAB_SPECS, C_TAB_BY_KEY,
  BONES_MIN, BUDGET_TIERS,
  RATIO_BAND_SMOOTH, RATIO_BAND_DOABLE, RATIO_BAND_HARD_SPLIT,
  glbStemOf, jsonStemOf, MATCH_NOTE, matchNote, STOPS, SEV_HEX,
  FLAG_SPEC, FLAG_NAME, FLAG_COLOR, flagCodeOf, partActionOf, PART_ACTIONS, PART_ACTION_LABELS, partActionWeight, VOL_NA,
  TOPO_NAME, PART_TERMS, partTerm, vModeAllowed, SEV_COLOR, FRESH_MARK } from './js/configs.js';
import { createUi } from './js/ui.js';
import { matchAssetDefect as _matchAssetDefect } from './js/match.js';
import { pickUvPreviewVariant } from './js/uv_preview.js';
import { createUvPane } from './js/uv.js';
import { createTexturePane } from './js/texture.js';
import { poseChartHtml } from './js/pose_chart.js';
import { poseOrder, poseRowView, poseMatches, matchEvidencePose, pickEvidenceEdge } from './js/pose_rows.js';
import { evidenceIdentity } from './js/pose_evidence.js';
import { validateMeshTarget, localizationStates, verifySameReport } from './js/evidence_scene.js';
import { statsRows, statsRowHtml } from './js/stats_rows.js';
import { seamSummary, poseSummary, gateSummary } from './js/defect_summary.js';
import { groupSources, sourceTag, groupLabel, sourceCard } from './js/source_picker.js';
import { buildHighlightPoints, buildHighlightFaces, traceHtml, hlStyle, hasVertexLoc, hasFaceLoc,
  facesFromWhere, resolveG1Stage } from './js/finding_highlight.js';
import { statsEmpty } from './js/empty_stats.js';
import { multipartRow, flagChipsHtml, multipartSummaryHtml, semTargetIndex } from './js/multipart_join.js';
import { createDefectTabs } from './js/defect_tabs.js';
import { createVariantReads } from './js/variant_reads.js';
import { variantPool, strictVariantTarget } from './js/variant_pool.js';
import { createCritPanel } from './js/crit_panel.js';

let q = new URLSearchParams(location.search);
const Q_INIT = new URLSearchParams(location.search);
const _strictG1 = readViewerRef(Q_INIT);
if (_strictG1) {
  for (const legacy of ['data','obj','vobj','gen','outfit']) q.delete(legacy);
  if (_strictG1.invalid) q.delete('asset');
  else q.set('asset', _strictG1.asset);
  q.set('tab','variant'); q.set('vtab','3d');
}
let _setAssetFirstCall = true;
const $ = id => document.getElementById(id);
const jobClient = createJobClient({ fetchJson });

const _statP = fetchJson('/api/status', { timeout: 12000 }).catch(() => null);
// 启动期两请求并行：status 冷启动约5s，datasources 不等它。
const _metasP = fetchJson('/api/datasources', { timeout: 12000 }).catch(() => null);

let DATA = q.get('data') || '';

window.__vlog = [];
window.__viewerThreeRev = String(THREE.REVISION || '?');   // 页面实际加载的 three 版本；由 doctor/脚本对拍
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
let _switchSeq = 0, _poseLocateSeq = 0;
let evidenceLocateState = null;
let evidencePartHighlight = null, evidenceFocusPoint = null;
// 2026-12-06：页面级代次号。switchData 只守 D/DATA；各 pane 自己的
// refimgs/partmap/partjson/texture 请求仍可能在 await 后写旧 DOM。
let _partRenderSeq = 0, _vRenderSeq = 0, _vPickSeq = 0;
// 3D 预览共用 #viewport，所有 open* 共用一个意图代次。
let _previewSeq = 0, _quadSeq = 0;
const _stage = createStageMachine({ now: () => performance.now() });
let _stageHold = null;
let _stageStaged = [];
let _stagePreviewSeq = null, _stagePreviewUrl = null;
const _PREVIEW_MAX_BYTES = 4 * 1024 * 1024, _PREVIEW_MAX_PIXELS = 16000000;
const _stageObjects = () => [mesh, wire, edgeLines, posed, defLines, seamLines, seamPoints].filter(Boolean);
function _stagePreviewFallback(seq) {
  if (_stagePreviewSeq !== seq) return;
  const st = _stageState();
  _stageHidePreview(seq);
  if (st.state === 'PREVIEW_VISIBLE' && st.seq === seq) _stageMove('FULL_GEOMETRY_PREPARING', {seq});
}
function _stageShowPreview(seq, url) {
  const box = $('v3dCheapPreview'), img = $('v3dCheapPreviewImg');
  if (!box || !img || !url) return false;
  _stagePreviewSeq = seq;
  _stagePreviewUrl = url;
  img.onload = () => { img.onload = null; img.onerror = null; };
  img.onerror = () => _stagePreviewFallback(seq);
  img.src = url;
  box.hidden = false;
  return true;
}
function _stageHidePreview(seq) {
  if (seq !== undefined && _stagePreviewSeq !== seq) return;
  const box = $('v3dCheapPreview'), img = $('v3dCheapPreviewImg');
  if (box) box.hidden = true;
  if (img) {
    img.onload = null;
    img.onerror = null;
    if (img.getAttribute('src')) img.removeAttribute('src');
  }
  _stagePreviewSeq = null;
  _stagePreviewUrl = null;
}
function _variantCheapPreview(pm, obj, path) {
  const key = stemOf(obj);
  const hit = ((pm && pm.pngs) || []).find(x => stemOf(x.in) === key && x.preview);
  if (hit) {
    const bytes = Number(hit.preview_bytes) || 0;
    const w = Number(hit.preview_w) || 0, h = Number(hit.preview_h) || 0;
    if (bytes <= _PREVIEW_MAX_BYTES && !(w > 0 && h > 0 && w * h > _PREVIEW_MAX_PIXELS)) return hit.preview;
  }
  const row = ((pm && pm.variants) || []).find(v => v.preview_url
    && (v.name === obj || v.model_ref === obj || v.model_ref === path || stemOf(v.name) === key));
  return row ? row.preview_url : null;
}
function _stageStageRender(seq) {
  _stageHidePreview();
  _stageHold = seq;
  _stageStaged = [...new Set(_stageObjects())];
  for (const o of _stageStaged) { o.visible = false; scene.remove(o); }
}
function _stageDetachStaged() {
  if (_stageHold === null) return;
  _stageStaged = [...new Set(_stageObjects())];
  for (const o of _stageStaged) { o.visible = false; scene.remove(o); }
}
function _stageCommitRender(seq) {
  if (_stage.snapshot().state !== 'ATOMIC_COMMIT') return false;
  if (_stageHold === null) return true;
  if (_stageHold !== seq) return false;
  _stageHold = null;
  _stageHidePreview(seq);
  const staged = _stageStaged;
  _stageStaged = [];
  for (const o of staged) if (!o.parent) scene.add(o);
  applyToggles();
  if (defLines) defLines.visible = !!$('tDef')?.checked;
  if (seamLines) seamLines.visible = !!$('tSeam')?.checked;
  if (seamPoints) seamPoints.visible = !!$('tSeam')?.checked;
  return true;
}
function _stageDropRender(seq) {
  if (seq !== undefined && _stageHold !== seq) return;
  _stageHold = null;
  _stageStaged = [];
  _stageHidePreview(seq);
}
function _stageAbandonPending() {
  if (_stageHold === null) return;
  const staged = _stageStaged;
  _stageHold = null;
  _stageStaged = [];
  _stageHidePreview();
  for (const o of staged) if (!o.parent) scene.add(o);
  const st = _stage.snapshot().state;
  if (st === 'FULL_GEOMETRY_PREPARING' || st === 'PREVIEW_VISIBLE'
      || st === 'FULL_GEOMETRY_READY' || st === 'ATOMIC_COMMIT') {
    _stageMove('ERROR', {error: '舞台加载被切页中断'});
  }
  applyToggles();
}
const _stageMove = (state, patch = {}) => {
  const ok = _stage.move(state, patch);
  if (!ok) {
    const cur = _stage.snapshot();
    vlog(`stage illegal transition ${cur.state} -> ${state}`, false);
  }
  return ok;
};
const _stageState = () => _stage.snapshot();
let _statRefreshSeq = 0, _metasSeq = 0;
let _dataCtrl = null;   // switchData 的旧大 JSON 请求：新切换直接 abort，不靠 seq 空跑

const loadJson = createDataLoader({
  $, statsEmpty, getToken: () => _switchSeq, getAsset: () => curAsset, getMetas: () => metas,
  getD: () => D, setD: v => { D = v; }, normalizeD, emptyD,
});

const checkedStatus = data => Array.isArray(data?.assets) ? data : null;
const _stat0 = checkedStatus(await _statP);
let stat = _stat0;
if (stat?.viewer?.three && String(stat.viewer.three) !== window.__viewerThreeRev) {
  vlog(`three 版本不一致：页面 r${window.__viewerThreeRev} vs 服务端元信息 r${stat.viewer.three}`, false, '检查 vendor/ 与 THREE_VERSION');
}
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
let uvFaceSelection = null;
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
function cancelStrictStageLoad() {
  if (!_strictG1) return;
  ++_previewSeq;
  ++_switchSeq;
  const card = $('v3dG1Card');
  if (card) { card.hidden = true; card.replaceChildren(); }
  _dataCtrl?.abort();
  delete D.g1_finding;
  delete D.g1_evidence;
  if (window.__viewerReady) clearFindingHighlight();
}
function pauseStrictEvidence() {
  if (_strictG1 && !_strictG1.invalid) evidenceRefNotice('已离开证据定位。返回 3D 可重新核验。');
}
function showPane(k) {
  if (k !== curTab) clearPoseCandidate();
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
    if (leavingVariant) {
      ++_variantScopeSeq; ++_previewSeq; cancelStrictStageLoad(); exitQuad();
      if (vTab === '3d') pauseStrictEvidence();
    }
    releaseViewport();
    if (k === 'defect') setStageLayers('defect');
  }
  renderPageHeader();
  if (k === 'refimg' || k === 'uv') setPageTab(pageTabs.active());
  if (k === 'defect') setDefectTab(dTab);
  if (k === 'defect' || (k === 'variant' && $('v3dHost') && !$('v3dHost').hidden)) requestAnimationFrame(resize);
  emitStateHook();
  // 用户切页后把 tab 写回 URL；初始化阶段的 showPane 不写，避免覆盖深链恢复。
  if (window.__viewerReady) syncUrl();
}

async function openUVDensityPreview() {
  const seq = ++_previewSeq;
  const dir = curAsset?.dir;
  const source = uvFaceSelection;
  const outfit = curOutfit;
  const isCurrent = () => seq === _previewSeq && dir === curAsset?.dir && outfit === curOutfit;
  if (!dir) { toast('先选择资产'); return; }
  const pm = await partmap(dir);
  if (!isCurrent()) return;
  if (!pm || pm.error) { toast('变体清单读取失败：' + (pm?.error || 'unknown')); return; }
  const { healthy: vs } = variantPool(pm, null, { objOnly: true });
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  const { pool, uvObj } = pickUvPreviewVariant(vs, curOutfit, gen?.dir);
  if (!pool.length) { toast('当前服装/生成源下没有可用 OBJ 变体，3D 密度预览无件可开'); return; }
  if (!uvObj) { toast('当前服装/生成源下没有智能 UV 件（目录名需含「智能UV」或 OBJ 名含 uv）'); return; }
  if (curTab !== 'uv') showPane('uv');
  setPageTab('read');   // 宿主在判读 tab；从别的 tab 调入口也要先回到这里
  const ok = await switchData(`/api/obj-three?dir=${encodeURIComponent(dir)}&obj=${encodeURIComponent(uvObj.name)}`, {
    keepUvSource: () => isCurrent() && source?.dir === dir && source === uvFaceSelection,
  });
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
    arr[i * 3] = tmp.r; arr[i * 3 + 1] = tmp.g; arr[i * 3 + 2] = tmp.b;
  }
  const selected = members(D.vertex_shell, D.n_verts, D.shells.length, focusShell);
  if (selected) {
    tmp.set('#ffd166');
    for (const i of selected) tmp.toArray(arr, i * 3);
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
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  const { playable: pool } = variantPool(pm, gen?.dir, { outfit });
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
  setVariantView(which);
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

/* 白模预览复用同一个 3D 视口，不另建渲染器；借还逻辑在 js/viewport.js。 */
const viewport = createViewportController({ $, getTab: () => curTab, getVtab: () => vTab });
const { borrowViewport, borrow3DToVariant, releaseViewport, return3DToDefect, whiteStageActive } = viewport;
let vTab = 'overview';
let _vGateNote = null, _vGateState = {};
function applyVariantTabGate(nVariants, genName) {
  const g = _vGateState = { quad: !_strictG1 && nVariants >= 2, parts: nVariants >= 1 };
  const why = {
    quad: _strictG1 ? '证据链接只定位一个模型' : nVariants >= 2 ? '' : `仅 ${nVariants} 版登记，多模同框至少需 2 版`,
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
  if (g[vTab] === false) {
    const fallback = vTab === 'quad' ? '3d' : 'overview';
    setVariantTab(fallback);
  }
}
let _vActiveObj = null;   // 当前 3D 直显的 obj（切概览/数据表再切回时恢复；换资产/换生成源必须清，见 setAsset / bindDimPicker）
function evidenceRefNotice(message, onRetry = null) {
  const el = $('evidenceRefNotice');
  el.hidden = false;
  $('evidenceRefMessage').textContent = message;
  const retry = $('evidenceRefRetry');
  retry.hidden = !onRetry;
  retry.disabled = false;
  retry.onclick = onRetry;
}
async function loadG1EvidenceCard(obj, dir, modelD, isCurrent, verified = null) {
  const card = $('v3dG1Card');
  if (!card) return;
  card.hidden = true;
  card.replaceChildren();
  const stageIndices = triIdx;
  const currentStage = () => D === modelD && triIdx === stageIndices && isCurrent();
  try {
    const r = verified?.report ?? await fetchJson(
      `/api/g1-evidence?dir=${encodeURIComponent(dir)}&obj=${encodeURIComponent(obj)}`,
      { timeout: 12000 });
    const g = await resolveG1Stage(r, {
      triangles: stageIndices, stage_source_sha256: modelD.stage_source_sha256,
    }, currentStage);
    if (!g || !currentStage()) return;
    D.g1_evidence = {
      ...r,
      usable: g.ok,
      local_reason: g.ok ? '' : g.reason,
    };
    D.g1_finding = g.ok ? g.finding : null;
    if (!g.ok) {
      if (verified) evidenceRefNotice("本机舞台未通过同版校验：" + g.reason + "。请回 Workbench 查看原报告。");
      else if (r && (r.ok === true || r.verdict === 'REJECT' || r.msg)) {
        evidenceRefNotice("G1 证据不可用于本版：" + g.reason + (r.msg ? `｜原报告：${r.msg}` : ''));
      }
      return;
    }
    if (verified) evidenceRefNotice("同版 G1 证据已核验。点击「定位」查看涉及面。");
    const ev = g.finding.evidence;
    const view = g1CardView({asset:stemOf(obj), report:r, evidence:ev,
      verifiedFaces:g.finding.where.faces});
    const action = document.createElement('button');
    action.type = 'button';
    action.dataset.testid = 'vw-g1-evidence';
    action.textContent = view.ui.action + ' ' + g.finding.where.faces.length + ' 个涉及面';
    action.title = '按 G1 evidence 的真实面号定位；完整源件指纹与面序已核验';
    action.setAttribute('aria-pressed', 'false');
    action.onclick = () => {
      if (currentStage() && D.g1_finding === g.finding) {
        const shown = toggleFindingHighlight(g.finding) === true;
        action.setAttribute('aria-pressed', String(shown));
        if (shown && currentStage()) viewport.revealVariantViewport();
      }
    };
    renderEvidenceCard(card, view.ui, action, view.readout.report, view.metrics);
  } catch (_) {
    if (currentStage()) evidenceRefNotice(verified ? "证据核验未完成；请回 Workbench 查看原报告。"
      : "G1 证据核验未完成；辅助定位暂不可用（模型照常显示）。");
    // 辅助定位端点失败不挡模型显示；不把未知当 SAFE。
  }
}

async function openVariant3D(obj, dir, verified = null) {
  if (!obj || !dir) return;
  if (_strictG1 && (!verified || dir !== _strictG1.asset || verified.report?.evidence_ref_id !== _strictG1.id)) {
    evidenceRefNotice("当前是同版证据链接，不会自动换版。要浏览其他模型，请退出证据链接。");
    return;
  }
  const seq = ++_previewSeq;
  const stageMove = (state, patch = {}) => (typeof _stageMove === 'function' ? _stageMove(state, patch) : false);
  const prevStage = _stageState();
  const isCurrent = () => seq === _previewSeq && dir === curAsset?.dir && _vActiveObj === obj;
  if (quadOn) exitQuad();   // 先释放四份场景（本函数马上要直显新 obj）
  const prevObj = _vActiveObj;
  _vActiveObj = obj;
  const path = verified?.model ?? obj;
  const dataUrl = `/api/obj-three?dir=${encodeURIComponent(dir)}&obj=${encodeURIComponent(path)}`
    + (verified ? "&exact=1" : "");
  const reuseLoaded = !verified && dataUrl === DATA && !D.load_error && !!mesh;
  const sameLoaded = reuseLoaded && prevObj === obj && prevStage.state === 'READY' && mesh.parent === scene;
  const sid = {seq, asset_id: dir, version_id: obj, evidence_id: verified?.report?.evidence_ref_id || null, error: null};
  if (sameLoaded) {
    stageMove('READY', {...sid, source_hash: prevStage.asset_id === dir && prevStage.version_id === obj ? prevStage.source_hash : null});
  } else {
    stageMove('IDENTITY_RESERVED', {...sid, source_hash: null});
    _stageStageRender(seq);
    _vPicked = null;
    clearFindingHighlight();
    delete D.g1_finding;
    $('v3dSummary').innerHTML = `<b style="color:var(--tx)">${esc(stemOf(obj))}</b><br>`
      + '<span style="color:var(--dim)">正在加载新版读数…</span>';
    const staleRes = $('vResTag');
    if (staleRes) { staleRes.style.display = 'none'; staleRes.innerHTML = ''; }
  }
  const want = vModeAllowed('variant', _vModeByStage.variant) ? _vModeByStage.variant : V_MODE_HOME.variant;
  _vModeByStage.variant = want;
  vMode = want;
  syncVariantFocus(obj);   // 显示哪版就选中哪版：三处高亮统一由这里兜底（含首次进 3D 时 chip 未定的情形）
  if (!sameLoaded) stageMove('FULL_GEOMETRY_PREPARING', {seq});
  const pmPre = sameLoaded ? Promise.resolve(null) : partmap(dir).catch(() => null);
  const dataPromise = switchData(dataUrl, {force:!!verified || !reuseLoaded});
  let dataDone = false;
  void dataPromise.then(() => { dataDone = true; }, () => { dataDone = true; });
  if (!sameLoaded) {
    pmPre.then(pm => {
      if (!isCurrent() || dataDone) return;
      if (_stageState().state !== 'FULL_GEOMETRY_PREPARING') return;
      const pv = _variantCheapPreview(pm, obj, path);
      if (pv && stageMove('PREVIEW_VISIBLE', {seq})) _stageShowPreview(seq, pv);
    });
  }
  const ok = await dataPromise;
  // 注意 loadJson 取数失败时返回 true 并写 D.load_error（看板可以带着错误态继续画），
  // 所以这里不能只看 ok：3D 页必须把 load_error 当失败，否则会出现「空白舞台 + 看似正常的摘要」。
  if (!ok || !isCurrent() || D.load_error) {
    // 失败清场：旧网格已摘出场景，摘要改成失败态。
    if (isCurrent()) {
      if (mesh) mesh.visible = false;
      if (wire) wire.visible = false;
      _stageDropRender(seq);
      const err = D.load_error ? String(D.load_error) : '未返回本版数据';
      stageMove('ERROR', {seq, error: err});
      $('v3dSummary').innerHTML = `<b style="color:var(--tx)">${esc(stemOf(obj))}</b><br>`
        + '<span style="color:#e5484d">读数加载失败：' + esc(err) + '（画面已清空，不代表空模型）</span><br>'
        + (verified ? '' : '<span style="color:var(--dim)">可重试：重选同一版会强制重取，不用刷新页面</span>');
      if (verified) {
        evidenceRefNotice("本机同版模型加载失败，未定位证据；重试时不会换版。", () => {
          const retry = $('evidenceRefRetry');
          if (retry.disabled || !isCurrent() || curTab !== 'variant' || vTab !== '3d') return;
          retry.disabled = true;
          setVariantTab('3d');
        });
      }
      toast('本版读数加载失败：' + stemOf(obj));
    }
    return;
  }
  if (!borrow3DToVariant()) {
    if (isCurrent() && !sameLoaded) {
      stageMove('ERROR', {seq, error: '舞台视口不可用'});
      _stageDropRender(seq);
    }
    return;
  }
  if (!sameLoaded) stageMove('FULL_GEOMETRY_READY', {seq});
  setVMode(want);   // 从 UV 预览回来：恢复白模自己的模式，别把 UV 密度带进来（非 quiet：顺手把 URL 的 vmode 清掉）
  const pm = sameLoaded ? await partmap(dir) : await pmPre;
  if (!isCurrent()) return;
  const vv = (pm?.variants || []).find(x => verified ? x.model_ref === verified.model : x.name === obj) || {};
  const stageSourceHash = vv.src_sha || D.g1_evidence?.src_sha || verified?.report?.src_sha || null;
  // 未登记 parts.json 时 partmap 没有 n_suspect，但 obj_three 3D 现算仍会着色——
  // 不能把「没跑探针」显示成绿色 0 可疑；用现算 parts 兜底并标注未登记。
  const calcParts = !vv.registered && Array.isArray(D.parts) ? D.parts : null;
  const sus = vv.registered ? (vv.n_suspect ?? 0)
    : (calcParts ? calcParts.filter(p => p.suspect).length : null);
  const nParts = vv.n_parts ?? (calcParts ? calcParts.length : null);
  const nSem = vv.multipart?.summary?.n_parts;
  const summaryHtml = `<b style="color:var(--tx)">${esc(stemOf(obj))}</b><br>
    ${partTerm('component')} <b title="part_peek 焊 0.1mm 连通块（拓扑壳），不是语义部件">${nParts ?? '—'}</b> · 可疑 <b id="vSumSus" class="sum-link" style="color:${sus == null ? 'var(--dim)' : sus ? '#ff8c42' : '#7bd88f'}">${sus ?? '—'}</b>${calcParts ? '<span style="color:var(--dim)">（未登记，3D 现算）</span>' : ''}<br>
    ${partTerm('semantic')} <b id="vSumSem" class="sum-link" role="button" tabindex="0" title="点：跳到分件预期并高亮同号 📦 行（需顶点数对齐）；G2 拆分补全（G2 拆分→补全）节点序，与连通块不同">${nSem ?? '—'}</b>${nSem == null ? '<span style="color:var(--dim)">（未跑 multipart）</span>' : ''} · 顶点 ${((vv.verts ?? D.verts ?? 0)).toLocaleString()}<br>
    ${(() => { const f = D.facing || {};
      return f.error
        ? `<span style="color:#e0a030">朝向判不出（${esc(f.error)}）</span><br>`
        : `面朝 <b>${esc(f.front || '?')}</b>（轴 ${esc(f.axis_confidence || '?')}·符号 ${esc(f.sign_confidence || '?')}）<br>`; })()}
    ${verified ? "" : '<span style="color:var(--dim)">读数：obj_three（纯 Python）</span>'}
    ${!verified && vv.src_sha ? `<br><span style="color:var(--dim)">源件 sha <code title="测过的字节才算：与 g1gate 过闸/归档件比对">${esc(vv.src_sha)}</code></span>` : ''}`;
  setStageLayers('variant');
  setVariantView('front');
  _vPicked = null;             // 换版后旧选中件失效
  renderVariantGuide();        // 指导栏按当前模式重算
  // 原子提交：身份与源件 sha 已核完，接回场景、落摘要、置 READY 在同一同步任务内完成。
  if (!stageMove('ATOMIC_COMMIT', {seq, source_hash: stageSourceHash})) return;
  if (!_stageCommitRender(seq)) return;
  $('v3dSummary').innerHTML = summaryHtml;
  $('vSumSus').onclick = () => setVariantTab('parts');
  const semEl = $('vSumSem');
  if (semEl) {
    semEl.onclick = () => gotoPartSemantic();
    semEl.onkeydown = e => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); gotoPartSemantic(); }
    };
  }
  loadG1EvidenceCard(obj, dir, D, isCurrent, verified);
  stageMove('READY', {seq, source_hash: stageSourceHash});
  syncUrl({ tab: 'variant' }); // URL 的 off 快照跟着新勾选走（深链可复现）
  requestAnimationFrame(resize);
  // 深链直达 vtab=3d 时，首帧 resize 可能早于 v3d-open 布局生效（canvas 停在 300×150 → 空白舞台）。
  // 再补一次延时 resize，只在尺寸真的落地后生效，幂等。
  setTimeout(resize, 120);
}
function setVariantTab(tab) {
  if (!V_TAB_BY_KEY[tab]) tab = 'overview';
  // 多模同框不可用时优先落单版 3D，别把用户甩回概览；3D 也禁用才退 overview。
  if (tab === 'quad' && (_strictG1 || $('quadBtn')?.disabled)) tab = '3d';
  if ($(V_TAB_BY_KEY[tab].id)?.disabled) tab = 'overview';   // 门控态不接受禁用 tab（深链已退回，这里是点击兜底）
  ++_variantScopeSeq;
  _stageAbandonPending();
  ++_previewSeq;
  cancelStrictStageLoad();
  if (vTab === '3d' && tab !== '3d') pauseStrictEvidence();
  if (vTab === 'quad' && tab !== 'quad') exitQuad();
  vTab = tab;
  const stage = V_TAB_BY_KEY[tab].stage;   // 3D / 多模同框占用借来的 #viewport
  for (const s of V_TAB_SPECS) {
    const panel = $(s.panel); if (panel) panel.hidden = s.key !== tab;
    const el = $(s.id); if (!el) continue;
    el.classList.toggle('on', s.key === tab);
    el.setAttribute('aria-selected', s.key === tab ? 'true' : 'false');
    el.tabIndex = s.key === tab ? 0 : -1;   // 154 §六：roving tabindex 随切换同步
  }
  $('v3dPick').hidden = tab !== '3d';   // 多模同框四版同看，顶部单版切换器隐藏
  syncUrl({ tab: 'variant' });
  if (!stage) {
    return3DToDefect();              // 把 #viewport 还回形变页，避免隐藏 tab 里挂活渲染器
    $('pane-variant').style.display = 'block';   // showPane 内联 display 优先，还原块布局
    if (tab === 'parts') renderPart();          // 分件预期：逐件读数在切 tab 时才拉（同其余 tab 的懒加载口径）
    return;
  }
  if (tab === '3d') {
    if (_strictG1) { ensureVariant3D(); return; }
    renderVariantGrid();   // 选版对照总拼图：.work 下 view_compare grid 枚举（缺图时收起块），同 renderPart 懒加载口径
    const scope = _variantScopeSeq;
    renderV3dPick().then(() => {
      if (scope !== _variantScopeSeq || curTab !== 'variant' || vTab !== '3d') return;
      const pend = takeDeepObj();
      if (pend) ensureVariant3D(pend);            // 深链指定版优先，别被 _vActiveObj 回填抢跑
      else if (_vActiveObj && curAsset?.dir) openVariant3D(_vActiveObj, curAsset.dir);
      else ensureVariant3D();      // 没进过单版：取第一版铺上，别留空舞台
    });
  } else if (tab === 'quad' && !quadOn) {
    toggleQuad();   // 多模同框：async 取 4 份读数后借视口铺 2×2
  }
}
function takeDeepObj() {
  const v = _deepObjPending;
  _deepObjPending = '';
  if (!v) return '';
  const norm = x => String(x || '').replace(/\\/g, '/');
  if (_deepObjScope.asset && norm(_deepObjScope.asset) !== norm(curAsset?.dir)) return '';
  if (_deepObjScope.outfit && norm(_deepObjScope.outfit) !== norm(curOutfit)) return '';
  return v;
}

async function ensureVariant3D(wantArg = '') {
  const want = wantArg || takeDeepObj();
  const seq = ++_previewSeq;
  const dir = curAsset?.dir;
  const isCurrent = () => seq === _previewSeq && dir === curAsset?.dir && curTab === 'variant' && vTab === '3d';
  if (!dir || vTab !== '3d' || quadOn) return;
  if (_strictG1) {
    clearFindingHighlight();
    delete D.g1_finding;
    delete D.g1_evidence;
    if (mesh) mesh.visible = false;
    if (wire) wire.visible = false;
    $('v3dSummary').textContent = '';
    const card = $('v3dG1Card');
    card.hidden = true;
    card.replaceChildren();
    $('v3dPick').hidden = true;
    evidenceRefNotice('正在核验本机同版证据；不会自动换版。');
  }
  const pm = await partmap(dir);
  if (!isCurrent()) return;
  if (_strictG1) {
    const target = strictVariantTarget(pm, curAsset, _strictG1);
    if (!target || target.unresolvedScope) {
      evidenceRefNotice((target ? "这份证据的生成源归属无法唯一核对。" : "没有找到唯一的已登记同版源件。")
        + "请回 Workbench 查看原报告；不会换版。");
      return;
    }
    const params = new URLSearchParams({dir, obj:_strictG1.model, g1ref:_strictG1.id});
    let report;
    try { report = await fetchJson("/api/g1-evidence?" + params, {timeout:12000}); }
    catch (_) { report = null; }
    if (!isCurrent()) return;
    if (report?.ok !== true || report?.evidence_ref_id !== _strictG1.id) {
      evidenceRefNotice((report?.reason || "本机未核验这份 G1 证据") + "。请回 Workbench 查看原报告。");
      return;
    }
    curOutfit = target.outfit;
    curGen = target.gen;
    renderPageHeader();
    renderSourcesHook();
    await renderVariant();
    if (!isCurrent()) return;
    await renderV3dPick();
    if (!isCurrent()) return;
    await openVariant3D(target.model.name, dir, {model:_strictG1.model,report});
    return;
  }
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  const { playable: vs } = variantPool(pm, gen?.dir);
  const norm = x => String(x || '').replace(/\\/g, '/');
  const hit = want && vs.find(v => norm(v.name) === norm(want) || norm(v.rel) === norm(want) || norm(v.name).endsWith(norm(want)));
  if (want && !hit) toast('深链版未登记或不属于本生成源：' + want + '，已回退第一版');
  const first = hit || vs[0];
  if (first && vTab === '3d' && !quadOn) { syncVariantFocus(first.name); openVariant3D(first.name, dir); }
}
/* 切资产/换装/换源后的 variant 舞台统一事务：
   先等卡片+门控+chip 就位，再按上一态恢复 3D/四模；禁止在各个入口各拼一套顺序。 */
let _variantScopeSeq = 0;
async function refreshVariantScope({ stage = null } = {}) {
  if (curTab !== 'variant') return;
  const token = ++_variantScopeSeq;
  await renderVariant();                 // 卡片、diff、门控都在这里落定
  if (token !== _variantScopeSeq || curTab !== 'variant') return;
  if (vTab === '3d' || stage === '3d' || stage === 'quad') await renderV3dPick();
  if (!stage || token !== _variantScopeSeq || curTab !== 'variant') return;
  if (stage === 'quad') {
    // 门控已由 renderVariant 更新；不足 2 版就落单版，不留空 2×2、也不甩回概览
    if (!$('quadBtn')?.disabled) setVariantTab('quad');
    else setVariantTab('3d');
  } else {
    setVariantTab('3d');
  }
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
  variant: { tMesh: 1, tTwoSided: 1 },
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
const V_MODE_HOME = { variant: 'edge', uv: 'uvdensity' };
const _vModeByStage = { ...V_MODE_HOME };   // 每页记住自己的模式，切页不串色
// 深链 obj 只消费一次：setVariantTab('3d') 里 syncUrl 之外还有 renderV3dPick 的异步回填，
// 不先存下来会被「已有 _vActiveObj」抢跑（实测刷新后总落第一版）。
let _deepObjPending = new URLSearchParams(location.search).get('obj')
  || new URLSearchParams(location.search).get('vobj') || '';
// 深链 obj 只在它带来的 asset/outfit 还成立时才算数：先换了资产再进 3D，
// 不能拿上一资产的版名去新资产里碰运气（碰巧同名就是串数据）。
const _deepObjScope = {
  asset: new URLSearchParams(location.search).get('asset') || '',
  outfit: new URLSearchParams(location.search).get('outfit') || '',
};
const vStage = () => (viewport.borrower() === 'uv' ? 'uv' : 'variant');
let vMode = 'edge';                      // 白模默认只画缺陷边（与服务端边级图同口径），件级总览在「分级总览」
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
    html += `<span class="warn-tx">⚠ 选了 ${D_MODE_LABEL[dmode]} 但本读数无该逐顶点数据，已回落热力</span><br>`;
  const over = [];
  if ($('tDef').checked) over.push(`<span style="color:${SEV_HEX[3]}">━</span> 形变超线（按热力分档）`);
  if ($('tSeam').checked) over.push(`<span style="color:#ff5d5d">━</span> 同壳接缝（实线）　<span style="color:#ffa63f">•</span> 跨${partTerm('component')}接缝（点）`);
  if ($('tPosed').checked) over.push(`<span style="color:#7ec8e3">━</span> 变形形态（当前姿态）`);
  if (over.length) html += '<b>叠加层：</b>' + over.join('　');
  el.innerHTML = html;
}

function setVariantView(which) {
  if (!geo || !center) return;
  standardView(camera, controls, center, radius, which, D.facing?.front);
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
  else if (vMode === 'edge') html = `${sw('#e5484d', '非流形(≥3 面)')}　${sw('#ff4fd8', '翻转(2 面绕向相反)')}<br>焊 0.1mm 后按边分类，<b>只画缺陷边</b>；短边 &lt;0.5mm 不画（投影即噪点）。与服务端边级图同口径，大躯干不再整件涂橙；件级分级切「分级总览」。`;
  else if (vMode === 'sus') html = `${sw(SEV_COLOR.ERR, '错误(ERR)')}　${sw(SEV_COLOR.WARN, '警告(WARN)')}　${sw(SEV_COLOR.STRUCT, '结构破损')}　${sw(SEV_COLOR.INFO, '读数(INFO)')}　${sw(SEV_COLOR.OK, '健康')}<br>件级总览：整件按 part_peek.severity_of 上色（单一事实源），不是缺陷位置；定位切「缺陷边」或看服务端边级图。闸门只拦 ERR。`;
  else if (vMode === 'flags') html = [0, ...FLAG_SPEC.map(s => s.code), VOL_NA.code, 6].map(k =>
    sw(FLAG_COLOR[k], FLAG_NAME[k])).join('　') +
    `<br>每个${partTerm('component')}只取一个主色 = 最需处置项（同一${partTerm('component')}多判据时按处置优先级取最高）；洋红 = 未识别，先看同块「标记」列；灰 = 体积判据不适用（开壳${partTerm('component')}，体积符号无定义）。`;
  else if (vMode === 'band') html = BAND5.map((n, i) => sw(BAND_COLOR[i], n)).join('　') +
    `<br>高度带按${partTerm('component')}重心归一化；跨关节长壳不能整个${partTerm('component')}绑死。`;
  else if (vMode === 'uvdensity') html = sw('#2f6fd0', '低密度（挤）') + sw('#3fae8f', '中位') +
    sw('#e0a44a', '高密度（松）') + '<br>逐三角形 UV面积/3D面积 按顶点聚合，log 归一；蓝=像素被摊薄会糊，橙=像素富余。仅 OBJ 带 vt 的' + partTerm('component') + '有此色。';
  html += `<div style="color:var(--dim);font-size:10px;margin-top:4px">口径：${partTerm('component')} = 焊 0.1mm 拓扑壳；${partTerm('semantic')} = G2 拆分补全（G2 拆分→补全）节点序；${partTerm('binding')} = U1 splitgate。三者数量/件序/判据都不同，不可互称，也不可按件号跨表对读。</div>`;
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
    const sev = pick.severity || '';
    const tagTxt = pick.severity_tag === 'STRUCTURAL' ? '结构破损' : (pick.severity_tag ? '局部脏边' : '');
    const sevLine = sev ? `<br>分级：<b style="color:${SEV_COLOR[tagTxt === '结构破损' ? 'STRUCT' : sev] || '#ccc'}">${sev}${tagTxt ? '·' + tagTxt : ''}</b> ${esc(pick.severity_reason || '')}` : '';
    el.innerHTML = `<span class="part-hit">${partTerm('component')}#${idx}</span> · ${pick.verts.toLocaleString()}v @${bandLabel(pick.y_band)}<br>
      旧比例判据：${esc(s)}${sevLine}<br><span style="color:${bndTone(pick)}">边界 ${pick.boundary_edges}</span> · 非流形 ${pick.nonmanifold_edges} · 绕向 ${pick.flip_edges}
      ${sp >= 3 ? `<br><span class="warn-tx">⚠ 跨 ${sp} 身高带（长壳）→ 不能整块绑死，heat + 吸附</span>` : ''}<br>${act}`;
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
    edge: `红=非流形边（≥3 面共边）· 品红=绕向翻转（2 面反向）；短边 <0.5mm 不画（投影即噪点），与服务端边级图同口径。`
      + `点连通块看该件判据；整件分级看「分级总览」。`,
    clay: '先看整体轮廓；发现局部异常后切「判据分色」定位。',
    comp: `焊后${partTerm('component')} ${parts.length} 个（0.1mm 焊，≠${partTerm('semantic')}）。数量明显多于${partTerm('semantic')}数 = 拓扑碎块/未焊，不是真的拆成了这么多件。`,
    sus: `本版 <span class="part-hit">${sus} 个</span>可疑${partTerm('component')}（${kindText}）${(() => { const n = cp.filter(p => p.severity_tag === 'STRUCTURAL').length; return n ? `，其中<b class="warn-tx">结构破损 ${n} 件</b>（高密度非流形，建议局部修复或重摇，不降级）` : ''; })()}。按处置候选：${actText}（回生成端=先目检是否真缺件）；点橙红区域看具体是哪一个。${srcNote}`,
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
    if (page === 'uv' && viewport.borrower() === 'uv' && UV3D_TAB[viewport.hostId()] !== key) {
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
  ow.hidden = !outfits.length || (!!_strictG1 && !curOutfit);
  if (outfits.length) {
    os.disabled = !!_strictG1 || outfits.length < 2;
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
  gw.hidden = _strictG1 ? !curGen : vg.length < 2;
  gs.disabled = !!_strictG1;
  fill(gs, vg, curGen);
}
function setOutfit(name) {
    if (_strictG1) return;
    if (name !== curOutfit) clearPoseCandidate();
    const stageBefore = curTab === 'variant'
      ? (vTab === 'quad' || vTab === '3d' ? vTab : null)
      : null;
    const hadBorrow = !!viewport.borrower();
    if (hadBorrow) releaseViewport();
    uvFaceSelection = null;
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
    if (vTab === 'quad' || quadOn) exitQuad();   // 旧服装的四份场景先释放
    renderDimPicker();
    renderHome(); renderRefImg();
    if (curTab === 'defect') setDefectTab(dTab);
    else if (curTab === 'variant') refreshVariantScope({ stage: stageBefore });
    else TABFN[curTab]?.();
    syncUrl();
    emitStateHook();
    toast('服装切到 ' + name + '（UV/贴图/形变/选版按本套收敛' + (hadBorrow ? '；3D 预览已收起' : '') + '）');
}
function bindDimPicker() {
  $('outfitSel')?.addEventListener('change', e => setOutfit(e.target.value));
  $('genSel')?.addEventListener('change', e => {
    if (_strictG1) return;
    if (e.target.value !== curGen) clearPoseCandidate();
    curGen = e.target.value;
    _vActiveObj = null;
    _vPicked = null;   // 同源族：换生成源换了 parts 清单，旧拾取下标同样失效
    const stageBefore = curTab === 'variant'
      ? (vTab === 'quad' || vTab === '3d' ? vTab : null)
      : null;
    if (vTab === 'quad' || quadOn) exitQuad();
    if (curTab === 'variant') refreshVariantScope({ stage: stageBefore });
    else TABFN[curTab]?.();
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
  // 缩略图 URL 由 /api/status 的 a.thumb 给出（服务端只认真存在的那张）；
  // 以前这里硬拼 shots/<stem>_grid.png，文件不在就 404 再被 onerror 藏掉。
  return a.thumb ? `<img src="${a.thumb}" alt="${esc(a.dir)}" onerror="this.style.display='none'">` : '';
}
/* 路径预警：引用路径找不到 / 缩略图多个候选 / 文档路径失效——清单在「台账 → 数据源」顶部。
   只显示事实（哪条路径、哪个候选），修法留给人。 */
async function renderPathWarn() {
  const box = $('srcWarn');
  if (!box) return;
  let d = null;
  try { d = await (await fetch('/api/pathwarn', { cache: 'no-store' })).json(); } catch (e) { /* 接口没开也不挡数据源列表 */ }
  if (!d) return;
  if (d.error) { box.innerHTML = `<div class="pw-item warn">预警接口出错：${esc(d.error)}</div>`; return; }
  if (!d.count) { box.innerHTML = '<div class="pw-ok" data-testid="vw-pathwarn-ok">路径预警：引用路径与缩略图全部对得上</div>'; return; }
  const kindName = { ref_missing: '引用路径找不到', thumb_ambiguous: '缩略图多个候选', md_dangling: '文档路径失效' };
  const rowOf = w => {
    if (w.kind === 'thumb_ambiguous') {
      return `<li><b>${kindName[w.kind]}</b> · ${esc(w.asset || '')}：候选 ${(w.candidates || []).map(x => esc(x)).join(' / ')}</li>`;
    }
    if (w.kind === 'md_dangling') {
      return `<li><b>${kindName[w.kind]}</b> · ${esc(w.md || '')} → <code>${esc(w.path || '')}</code>${w.why ? `（${esc(w.why)}）` : ''}</li>`;
    }
    return `<li><b>${kindName[w.kind] || w.kind}</b> · ${esc(w.asset || '')} · ${esc(w.where || '')} → <code>${esc(w.path || '')}</code></li>`;
  };
  const all = (d.warnings || []).map(rowOf);
  const head = all.slice(0, 6).join('');       // 头 6 条直接看；长尾折叠，别把数据源列表挤到下一屏
  const rest = all.length > 6
    ? `<details class="pw-fold"><summary>展开其余 ${all.length - 6} 条</summary><ul class="pw-list">${all.slice(6).join('')}</ul></details>`
    : '';
  box.innerHTML = `<div class="pw-head">⚠ 路径预警 <b>${d.count}</b> 条${Object.keys(d.by_kind || {}).map(k => ` · ${esc(kindName[k] || k)} ${d.by_kind[k]}`).join('')}</div>
    <ul class="pw-list" data-testid="vw-pathwarn-list">${head}</ul>${rest}`;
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
  const led = curAsset?.stage_ledger ? String(curAsset.stage_ledger) : '';
  for (const b of document.querySelectorAll('#rail button[data-tab]')) {
    const k = b.dataset.tab;
    if (!(_tip0[k] ??= b.dataset.tip)) continue;
    let why = null;
    if (curAsset && STAGE_MIN[k] != null) {
      const uOk = pageUnlockedByU(k, led);   // null = 旧 S 件，回退 pointer 门
      if (k === 'defect' && !glb) why = '无指针 GLB（files.glb 不存在）——先绑骨出库：run.py deliver --poses';
      else if (k === 'uv' && curAsset.uv_reports === 0)
        why = `本资产 0 份 UV 读数：先跑 ${STAGE_CMD.uv}（或 variant_scan --asset 本件）`;
      else if (uOk === false)
        why = `台账 ${led} ＜ U${U_PAGE_MIN[k]}：本页要 U${U_PAGE_MIN[k]} 后的读数。解锁：${STAGE_CMD[k] || '先推进阶段台账'}`;
      else if (uOk == null && k !== 'uv' && ptr < STAGE_MIN[k]) why = `指针 S${ptr} ＜ S${STAGE_MIN[k]}：本页要 S${STAGE_MIN[k]} 后的读数。解锁：${STAGE_CMD[k] || '先推进阶段指针'}`;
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
  const a = curAsset;
  renderTopVerdict();
  if (!a) { $('stepper').innerHTML = ''; return; }
  // 取值逻辑在 js/stage_lanes.js（纯函数，单测钉住）；这里只管铺 DOM。
  const { gen, led } = stageLanes(a);
  const lane = (k, v, title) =>
    `<span class="slane" title="${esc(title)}"><em>${k}</em><i class="${v === '—' ? '' : 'now'}">${esc(v)}</i></span>`;
  $('stepper').innerHTML =
    lane('生成', gen, '生成侧 G0–G4：asset.json files.stage_gen（）')
    + lane('台账', led, '绑定侧阶段：asset.json files.stage（新号 U1–U5；旧件仍可能是 S4–S6）');
}

/* 顶栏常驻资产级判决胶囊：六档状态 + 素材态，与首页徽标同口径。 */
function renderTopVerdict() {
  const el = $('topVerdict');
  if (!el) return;
  const v = topVerdict(curAsset);
  $('gasset').title = curAsset?.dir || '选择资产';
  $('compactAssetLabel').textContent = compactAssetLabel(curAsset?.dir);
  $('topAssetName').textContent = curAsset?.dir || '';
  el.hidden = v.hidden;
  if (v.hidden) { el.textContent = ''; return; }
  el.className = `status-badge top-verdict ${v.cls}`;
  el.textContent = v.label;
  el.title = v.title;
}
const TABFN = { overview: () => renderHome(), refimg: () => renderRefImg(), variant: () => renderVariant(),
  anim: () => renderAnim(), uv: () => { renderUVPane(); renderTexturePane(); },
  tools: () => renderTools() };
function enterRailPane(t) {
  const resume = _strictG1 && curTab !== 'variant' && t === 'variant' && vTab === '3d';
  showPane(t);
  if (resume) { setVariantTab('3d'); return; }
  if (t === 'ledger') ledTab(ledSec);
  TABFN[t]?.();
}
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
  enterRailPane(t);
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
const renderRefImg = createRefImgPane({
  $, getAsset: () => curAsset, getOutfit: () => curOutfit, paintStamp, vlog,
  refreshStat: () => refreshStatHook?.(),
});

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
  faceSelection: () => uvFaceSelection,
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

const makeVariantReadsCtx = () => ({ $, curAsset: () => curAsset, setVariantTab: t => setVariantTab(t),
  focus: () => _vFocus, pickVariant: n => pickVariantFromData(n) });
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
  document.querySelectorAll('#variantSelectionChart .sel-row').forEach(x => x.classList.toggle('cur', x.dataset.name === name));
  document.querySelectorAll('#variantDiff .mx-vh').forEach(x => x.classList.toggle('cur', x.dataset.v === name));   // 矩阵列头跟当前版
}
/* 数据表点行 → 切到那一版进 3D，选版线索与当前查看对象接上。 */
function pickVariantFromData(name) {
  const dir = curAsset?.dir;
  if (!dir || !name) return;
  syncVariantFocus(name);
  setVariantTab('3d');
  openVariant3D(name, dir);
}

async function renderV3dPick() {
  const seq = ++_vPickSeq;
  const dir = curAsset?.dir, pick = $('v3dPick');
  const isCurrent = () => seq === _vPickSeq && dir === curAsset?.dir;
  if (!dir) { pick.hidden = true; return; }
  const pm = await partmap(dir);
  if (!isCurrent()) return;
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  const target = _strictG1 ? strictVariantTarget(pm, curAsset, _strictG1) : null;
  const vs = _strictG1 ? (target && !target.unresolvedScope ? [target.model] : []) : variantPool(pm, gen?.dir).playable;
  if (!vs.length) { pick.hidden = true; return; }
  pick.hidden = false;
  pick.innerHTML = vs.map(v => `<button type="button" class="chipbtn${v.name === _vFocus ? ' on' : ''}"
    data-testid="vw-variant-3d-pick-chip"${_strictG1 ? ' disabled' : ''} data-n="${esc(v.name)}"
    title="${esc(v.name)} · 连通块 ${v.n_parts ?? '—'}（≠语义部件） · 可疑 ${v.n_suspect ?? 0}">${esc(stemOf(v.name))}${v.n_suspect ? ` <span class="warn">⚠${v.n_suspect}</span>` : ''}</button>`).join('');
  pick.querySelectorAll('.chipbtn[data-n]').forEach(b => b.onclick = () => {
    if (_strictG1 || !isCurrent()) return;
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
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  if (!gen && (curAsset?.generations || []).length) {
    applyVariantTabGate(0, null);
    return grid.innerHTML = `<div class="guide" style="grid-column:1/-1">
      当前服装「${esc(curOutfit || '未选')}」没有可见的生成源（asset.json 的服装归属可能与生成源不一致）。
      请在顶栏切换服装 / 生成源；要修根因改 <code>asset.json</code> 的 <code>files.primary_outfit</code>。</div>`;
  }
  const pool = variantPool(pm, gen?.dir);
  const vsAll = pool.all;
  const vs = pool.scoped;
  applyVariantTabGate(pool.playable.length, gen?.name);  // 164 能力门控
  const genNote = gen && !vs.length
    ? `<div class="guide" style="grid-column:1/-1">生成源「${esc(gen.name)}」无变体读数（先跑 variant_scan）</div>` : '';
  if (!vsAll.length) return grid.innerHTML =
    `<div class="guide">该资产没有登记到白模目录（<code>obj原始模型*/</code> 或 <code>生成源*/</code>）。生成件进门后跑：<br>
     <code>python _rigcheck\\variant_scan.py --asset "${dir}"</code>（119 §五：全保留全登记）</div>`;
  const noBlender = !(stat?.env?.blender);
  // 概览卡选版角标——决策链起点一眼答「先看哪版」；只读 pm.selection（与数据表同源，不新算）。
  // 排序保持落盘序（chips/件号同序锚点不动），让 #1 靠角标现形而不是靠挪卡位。
  const selByStem = Object.fromEntries(((pm.selection?.variants) || []).map(s => [stemOf(s.name), s]));
  grid.innerHTML = genNote + vs.map(v => {
    const sv = selByStem[stemOf(v.name)];
    const selChip = sv ? `<div class="vsel-chip">
      ${sv.is_baseline ? `<span class="base" title="候选基准版（红线⑦：候选≠定版，依据见数据表）">🧭候选</span>` : ''}
      <span class="rank" title="同批选版线索 #名次（基准版候选序，非单项排名）">#${sv.rank}</span>
      ${sv.freshness && sv.freshness !== 'fresh' ? `<span class="untrust" title="读数新鲜度：${esc(FRESH_MARK[sv.freshness] || sv.freshness)}，名次不可信——重跑见数据表底部">⏳${esc(FRESH_MARK[sv.freshness] || sv.freshness)}</span>` : ''}
    </div>` : '';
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
         <span class="bg" title="G2 拆分补全（G2 拆分→补全）节点序（multipart）；与左侧连通块不是同一口径">语义部件 <b>${v.multipart?.summary?.n_parts ?? '—'}</b></span>
         <span class="bg">v <b>${(v.verts ?? 0).toLocaleString()}</b></span>
         <span class="bg" title="OBJ 多边形行数（四边面记 1）；预算门禁与 3D 页顶带用三角面数，两者不同口径">f <b>${(v.faces ?? 0).toLocaleString()}</b></span>`
      : `<span class="bg warn">未登记</span>`;
    return `<div class="vcard ${_vFocus === v.name ? 'sel' : ''}"
      data-testid="vw-variant-card" data-name="${esc(v.name)}" data-obj="${esc(v.name)}"
      title="${esc(v.dir)}/${esc(v.name)}${v.broken ? '（读数损坏，不能开 3D）' : v.registered ? ' · 点开看白模 3D' : ' · 未登记，点开看 3D（分件现算）'}">
      ${img}<div class="vnow" aria-hidden="true">▶ 正在查看</div>${selChip}<div class="nm">${esc(stemOf(v.name))}</div>${bg}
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
        if (st) st.textContent = '已入队，等待 blender 渲图…';
        try {
          const job = await jobClient.submit('render-variant', { dir, obj: rbox?.dataset.obj });
          const final = await jobClient.wait(job.id, {
            interval: 1000,
            onTick: j => { if (st) st.textContent = `${j.progress}（${j.id}）`; },
          });
          if (final.status !== 'done') {
            const err = final.result?.error || final.error || '渲图失败';
            vlog('render-variant', false, err + (final.result?.hint ? ` ｜ ${final.result.hint}` : ''));
            if (st) st.textContent = '⚠ ' + err + (final.result?.hint ? ` ｜ ${final.result.hint}` : '');
            return;
          }
          const r = final.result || {};
          cacheDel('partmap', dir); renderVariant();
          vlog('render-variant.done', true);
          toast('分色图已出：' + (r.total_parts ?? '?') + ' 视角');
        } catch (err) {
          vlog('render-variant', false, err);
          if (st) st.textContent = '⚠ 作业失败 ' + err;
        } finally {
          rbox.dataset.busy = '';
        }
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
  const pool = variantPool(pm, gen?.dir);
  const vsAll = pool.allPlayable;
  const vs = pool.playable;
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
      ? `<span class="ok-tx">${nAligned}/${mpParts.length} 个${partTerm('semantic')}顶点数对齐（可跨表对读）</span>`
      : `<span style="color:var(--dim)">两侧口径/件数不一致（part_peek ${full.parts?.length ?? '?'} 个${partTerm('component')} vs multipart ${mpParts.length} 个${partTerm('semantic')}）——本表按 G2 拆分补全（G2 拆分→补全）节点序独立展示，不与左表逐行对读</span>`;
    const mpRows = mpParts.map((m, i) => {
      const r = multipartRow(full.parts, mpParts, i);
      const fl = flagChipsHtml(r.flags);
      return `<tr data-mp="${i}"><td>#${i}</td><td>${(m.verts ?? 0).toLocaleString()}</td>
        <td>${m.islands ?? '—'}</td><td>${(m.uv_layers || []).length || '—'}</td><td>${esc(m.material_name || '—')}</td>
        <td>${esc(r.baseTex)}${r.slotCount > 1 ? ` <span class="bg">${r.slotCount} 槽</span>` : ''}</td>
        <td style="text-align:left">${fl || '<span style="color:var(--dim)">—</span>'}</td></tr>`;
    }).join('');
    mpHtml = `<details id="mpBox" style="margin-top:8px;border-top:1px solid var(--line);padding-top:6px">
      <summary style="cursor:pointer;font-size:12px;color:#fff">📦 逐${partTerm('semantic')} UV / 贴图（multipart 直读，编号=G2 拆分补全（G2 拆分→补全）节点序）</summary>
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
      <b>${partTerm('semantic')}</b>（下方 📦，G2 拆分补全（G2 拆分→补全）节点序）｜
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
          ${nSpan ? `<div class="warn-tx" style="margin-top:5px">⚠ ${nSpan} 个${partTerm('component')}跨 ≥3 身高带（按 bbox，非重心）→ 长壳，不能整块绑死。</div>` : ''}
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

/* 把资产和它的形变读数对上：先认显式声明，再看目录名。 */
function matchAssetDefect(a, prefix) {
  return _matchAssetDefect(a, prefix, metas);
}

const renderAnim = createAnimPane({
  $, sevCss, getAsset: () => curAsset, getOutfit: () => curOutfit,
  getGate: () => gate, matchAssetDefect, openAnim3D, setOutfit,
});

const renderHome = createHomePane({
  getStatus: () => stat, setOutfit,
  openSources: () => { showPane('ledger'); ledTab('src'); },
  $, getAsset: () => curAsset, getOutfit: () => curOutfit, getTab: () => curTab,
  matchAssetDefect,
  assetVisual: a => assetVisual(a), assetBudgetHtml: () => assetBudgetHtml(),
  showPane: (...a) => showPane(...a), gotoDefect: (...a) => gotoDefect(...a),
  togglePanel: (...a) => togglePanel(...a), setPageTab: (...a) => setPageTab(...a),
  locatePoseEvidence: (...a) => locatePoseEvidence(...a),
});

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
  // 提示要挂在 #viewport 里：原来插到 viewport 外，3D 页高度为 0 / 被面板盖住时看不见，
  // 表现成「空白画布 + 没有任何解释」（平台重启把 --disable-gpu 写回时复现）。
  const _vp = $('viewport') || canvas.parentElement;
  if (_vp) _vp.appendChild(note); else document.body.appendChild(note);
  setTimeout(() => {
    const st = document.getElementById('dViewStage');
    if (st && st.offsetParent) return;
    toast('3D 视图不可用：本环境没有 WebGL（看板照常）');
  }, 900);
}

/* 换读数只重建这一层；渲染器、相机、灯光一直留着。 */
let matClay = null, matHeat = null;
/* 双面法线打光：DoubleSide 让背面可见，按原法线打光却是黑块、与真缺陷难分；
   片段着色器按 gl_FrontFacing 翻法线，两面同照。只改显示，不动几何。 */
let twoSidedLight = true;
function twoSidedNormals(mat) { mat.userData.twosidedHook = true; return mat; }
function wireTwoSided(m) {
  m.onBeforeCompile = twoSidedLight
    ? sh => { sh.fragmentShader = injectTwoSidedNormal(sh.fragmentShader, true); }
    : () => {};
  m.customProgramCacheKey = () => (twoSidedLight ? 'twoside-normal' : 'onepass-normal');
  m.needsUpdate = true;
}
function applyTwoSided(on) {
  twoSidedLight = !!on;
  for (const m of [matClay, matHeat]) if (m && m.userData.twosidedHook) wireTwoSided(m);
  for (const sc of quadScenes) sc.traverse(o => {
    if (o.material && o.material.userData.twosidedHook) wireTwoSided(o.material);
  });
}
let pos = null, posAttr = null, geo = null, heatAttr = null, compAttr = null, susAttr = null,
    flagsAttr = null, bandAttr = null, uvDensityAttr = null, area3dAttr = null;
let mesh = null, wire = null, posed = null, posedGeo = null, posedAttr = null, marker = null;
let defLines = null, seamLines = null, seamPoints = null, edgeLines = null, current = [];
let hlPts = null, hlKey = '', hlLast = null, _vcorrSeq = 0, _vcorrKey = '';   // finding 高亮叠加层（独立对象）
let hlFolded = false;
let triIdx = null;   // 舞台三角形索引表（D.triangles.flat() 同引用），面定位高亮用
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
  const ownership = dataOwnership();   // 一次算清归属，下方警告与 gate 归属共用
  const hit = curAsset ? matchAssetDefect(curAsset, 'defect_') : null;
  const warn = $('dWarn');
  if (warn) {
    warn.replaceChildren();   // 保留静态警告容器，跨服装标记随本次内容清除
    const how = hit?.how;
    const srcName = (D.glb || D.source || '').split(/[\\/]/).pop() || '未知源件';
    const { owner: dmOwner, foreign, own, outfit: dmOutfit, crossOutfit } = ownership;
    if (!curAsset) {
      warn.hidden = false; warn.className = 'dwarn';
      warn.textContent = '未选资产：下面数字只代表这份 json 本身，未与任何资产指针件核对。';
    } else if (!DATA) {
      warn.hidden = true;   // 空态走 #stats 的判词（含补跑命令），这里不重复
    } else if (D.generated_kind === 'obj_three') {
      warn.hidden = true;
    } else if (crossOutfit) {
      warn.hidden = false; warn.className = 'dwarn bad';
      warn.innerHTML = `<span data-testid="vw-defect-scope">⛔ 跨服装读数：这份形变读数归 <b>${esc(dmOutfit)}</b>，当前看 <b>${esc(curOutfit)}</b>——`
        + `下方姿态数字与 3D 都是那套的，勿据此判读本套。切顶栏到 ${esc(dmOutfit)} 再看判读。</span>`;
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
  const gs = gateSummary(D, ga, gate, gateSrc, ownership.owner);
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
  const g = a.files?.glb || {};
  const gateOpts = {
    stale: g.stale,
    resolvedBy: g.resolved_by,
    ruleRevUnknown: (a.flags || []).some(f => f.code === 'RULE_REV_UNKNOWN'),
  };
  const blocks = [
    boneAxisHtml(a.bone_axis),
    seamSlipHtml(a.seam_slip, a.seam_slip_all),
    glbGateBriefHtml(a.glb_gate_brief, gateOpts),
  ];
  const structNote = (D.mode === 'structure')
    ? `<div class="dlvl-sec dstruct-note" data-testid="vw-defect-structnote"><span class="dlvl-sec-k">本读数 = 结构模式</span>`
    + ` <b>无姿态、无接缝池</b>（defect_export 未带 <code>--poses</code>）：下面只做连通块/碎块诊断，`
    + `不能读成形变级数字。要看形变，重出带 <code>--poses</code> 的 defect（资产控制台：台账 → 进门分析）。</div>`
    : '';
  box.innerHTML = `<div class="dsec-head" style="margin-top:10px"><span>资产级判定 · ${esc(a.dir)}</span>`
    + `<span style="color:var(--dim)">报告项，不进 pass/fail（docs/703 / 149 §一）</span></div>`
    + structNote + blocks.join('');
  // 结构闸门的可点行：按显示序取同一份筛选结果，索引不会错位
  const badFind = (a.glb_gate_brief && a.glb_gate_brief.findings || []).filter(x => x.level !== 'INFO');
  box.querySelectorAll('tr[data-find-idx]').forEach(tr => {
    const act = () => toggleFindingHighlight(badFind[+tr.dataset.findIdx]);
    tr.addEventListener('click', act);
    tr.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); act(); } });
  });
  loadAssetWhere(a);
}

/* 存量 asset.json 的 findings 冻结时没有 where：按当前 GLB 现算一次 code→where，
   合并后重画资产级块，可点行才出现。每个资产只问一次；算不出来就不加，不瞎指。 */
async function loadAssetWhere(a) {
  if (!a || a.__whereAsked) return;
  const gp = a.files && a.files.glb && a.files.glb.path;
  if (!gp) return;
  a.__whereAsked = true;
  try {
    const r = await fetch(`/api/gate_where?path=${encodeURIComponent(gp)}`).then(x => x.json());
    if (!r || !r.ok || !r.where) return;
    let changed = false;
    for (const f of ((a.glb_gate_brief && a.glb_gate_brief.findings) || [])) {
      if (!f.where && r.where[f.code]) { f.where = r.where[f.code]; changed = true; }
    }
    if (changed && curAsset === a) renderAssetLevel(a);
  } catch (_) { /* 端点不通就保持不可点 */ }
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
        <div class="ih">${c.kindTag}${esc(m.name)}${c.isMine ? ' <span class="ok-tx">·本资产</span>' : ''}</div>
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
  renderPathWarn();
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

  let _jobsTimer = 0, _jobsBusy = false;
  const JOB_STATUS_LABEL = { queued: '排队', running: '运行中', done: '完成', error: '失败', orphaned: '孤儿' };
  function jobMsg(j) {
    if (j.status === 'error') return j.error || '失败';
    if (j.status === 'done') return `${j.progress} · ${j.elapsed}s`;
    return j.progress || j.status;
  }
  async function openJobResult(id) {
    const j = await jobClient.get(id);
    if (!j || j.status !== 'done') return;
    const r = j.result || {};
    if (r.out) {
      const owner = (stat?.assets || []).find(a => a.files?.glb?.path?.toLowerCase() === String(r.out).toLowerCase());
      if (owner && owner.dir !== curAsset?.dir) setAsset(owner.dir, null);
      await switchData(r.out, { tab: 'defect', fresh: true });
      return;
    }
    if (r.report) { show(r.report); return; }
    if (j.kind === 'render-variant') { cacheDel('partmap', curAsset?.dir); renderVariant(); return; }
    toast('作业完成：' + (j.label || j.kind));
  }
  async function renderJobs() {
    const box = $('jobList');
    if (!box || _jobsBusy) return;
    _jobsBusy = true;
    let jobs = [];
    try { jobs = await jobClient.list({ limit: 8 }); } catch (_) { jobs = []; }
    _jobsBusy = false;
    if (!jobs.length) { box.innerHTML = ''; return; }
    box.innerHTML = jobs.map(j => `<div class="job-row" data-testid="vw-job-row" data-id="${esc(j.id)}" data-status="${esc(j.status)}">
        <b>${esc(JOB_KIND_LABEL[j.kind] || j.kind)}</b>
        <span class="job-st ${esc(j.status)}">${esc(JOB_STATUS_LABEL[j.status] || j.status)}</span>
        <span class="job-msg" title="${esc(jobMsg(j))}">${esc(jobMsg(j))}</span>
        ${j.status === 'done' ? `<button type="button" data-job-open="${esc(j.id)}">打开结果</button>` : ''}
      </div>`).join('');
    box.querySelectorAll('[data-job-open]').forEach(b => b.onclick = () => openJobResult(b.dataset.jobOpen));
    clearTimeout(_jobsTimer);
    // 有活跃作业才续轮询（orphaned 是终态，不轮询）；运行中的作业名在行里可见。
    if (jobs.some(j => j.status === 'queued' || j.status === 'running')) {
      _jobsTimer = setTimeout(renderJobs, 2000);
    }
  }
  async function waitJob(job, onTick) {
    const final = await jobClient.wait(job.id, {
      interval: 1000,
      onTick: j => { onTick?.(j); renderJobs(); },
    });
    await renderJobs();
    return final;
  }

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
    try {
      const job = await jobClient.submit('defect', { path: path() });
      show(`已提交作业 ${job.id}（${job.label}）\n服务端继续跑；关掉页面也不会丢，回来在「最近作业」里接着看。`);
      const final = await waitJob(job, j => show(`作业 ${j.id} · ${j.progress}\nBlender 探针跑姿态中（1-3 分钟属正常）。`));
      if (final.status !== 'done') {
        show('⚠ defect 导出失败\n' + (final.result?.log || final.error || ''));
        return;
      }
      const r = final.result || {};
      show('✓ 已生成 ' + r.out
        + '\n探针 ' + (r.probe || '无') + (r.probe_how ? `（${r.probe_how}）` : '')
        + ` ｜ 姿态 ${r.poses ?? '?'}/${r.poses_selected ?? '?'} · 跳过 ${r.skips ?? '?'}`
        + ((r.poses === 0 && r.poses_selected)
            ? '\n⚠ 姿态清单非空却一条没跑成：探针骨架与本件骨名对不上（空读数≠无超线）' : '')
        + '\n' + (r.log || ''));
      const owner = (stat?.assets || []).find(a => a.files?.glb?.path?.toLowerCase() === path().toLowerCase());
      if (owner && owner.dir !== curAsset?.dir) setAsset(owner.dir, null);
      await switchData(r.out, { tab: 'defect', fresh: true });   // fresh=新文件先进数据源
    } catch (e) {
      vlog('defect job', false, e);
      show('⚠ 作业提交失败：' + e);
    } finally { $('btnDefect').disabled = false; $('btnDefect').textContent = '出 defect 数据（Blender 深检）'; out.classList.remove('busy'); }
  };

  $('btnAnimDefect').onclick = async () => {
    if (!path()) return show('⚠ 先填 .glb 绝对路径');
    $('btnAnimDefect').disabled = true; out.classList.add('busy');
    $('btnAnimDefect').textContent = '⏳ 逐帧动作中…';
    try {
      const job = await jobClient.submit('animdefect', {
        path: path(), step: 2, top_frames: 30, top_edges: 120,
      });
      show(`已提交作业 ${job.id}（${job.label}）\n逐帧动作形变 5-15 分钟属正常；服务端继续跑，关页不丢。`);
      const final = await waitJob(job, j => show(`作业 ${j.id} · ${j.progress}\nblender 跑逐帧动作形变中（5-15 分钟属正常；服务端日记 [serve] subproc 有起止）。`));
      if (final.status !== 'done') {
        vlog('animdefect', false, final.error || '作业失败');
        show('⚠ 动作 defect 导出失败\n' + (final.result?.log || final.error || ''));
        return;
      }
      const r = final.result || {};
      vlog('animdefect.done', true);
      show('✓ 已生成 ' + r.out + (r.asset ? `\n归属 ${r.asset}` : '\n⚠ 归属未知（读数里的源件路径认不出资产目录）') + '\n' + (r.log || ''));
      const owner = (stat?.assets || []).find(a => a.files?.glb?.path?.toLowerCase() === path().toLowerCase());
      if (owner && owner.dir !== curAsset?.dir) setAsset(owner.dir, null);
      await switchData(r.out, { tab: 'defect', fresh: true });   // fresh=新文件先进数据源
    } catch (e) {
      vlog('animdefect', false, e);
      show('⚠ 作业提交失败：' + e);
    } finally { $('btnAnimDefect').disabled = false; $('btnAnimDefect').textContent = '出动作 defect 数据（逐帧超线边）'; out.classList.remove('busy'); }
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
            : '<span class="ok-tx">✓</span>'}</div>
        ${m.broken ? `<div style="color:#ff8c42">⚠ 报告读不出：${esc(m.broken)}——不是「没风险」</div>` : ''}
        ${(m.flags || []).map(w => `<span class="warn">${w.replace(/</g, '&lt;')}</span>`).join('<br>') || ''}
        ${(m.neutral || []).map(w => `<span style="color:var(--dim)">${w.replace(/</g, '&lt;')}</span>`).join('<br>') || ''}
        ${!m.broken && !m.flags?.length && !m.neutral?.length
          ? (m.risk_source === 'fallback'
              ? '<span class="warn">⚠ 风险行按 ⚠ 前缀近似（intake_watch 不可用），可能少报——别当「无风险」</span>'
              : '<span class="ok-tx">无风险</span>')
          : ''}
      </div>`).join('')}`).join('');
    $('intakeGrid').querySelectorAll('.irep').forEach(el => el.onclick = () => {
      if (!el.classList.contains('open')) { el.classList.add('open'); return; }  // 先展开，再点才全文到输出框
      show(decodeURIComponent(el.dataset.t));
    });
  }
  loadIntake();
  renderJobs();

  ['critCat', 'critTier', 'critStatus', 'critAsset', 'critOpen'].forEach(id => {
    const el = $(id); if (el) el.onchange = () => critRender();
  });
  (() => {
    const el = $('critSearch');
    if (!el) return;
    let t = 0;
    el.oninput = () => { clearTimeout(t); t = setTimeout(() => critRender(), 150); };   // 防抖（含 IME 组合）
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

  function paintBottomBar() {
    if (!curAsset) return;
    const acts = curAsset.actions || [];
    curNext = acts[0] || '';
    $('btnCopy').disabled = !curNext;
    $('bbAsset').textContent = `当前资产：${curAsset.dir} · S${curAsset.pointer ?? '—'} · ${curAsset.status}`;
    $('bbNext').textContent = curNext ||
      (acts.length ? '' : (curAsset.status || '').startsWith('PASS') ? '（PASS：无待办命令）' : '（无 actions）');
    $('bbNext').dataset.more = acts.length > 1 ? `+${acts.length - 1} 条` : '';
    // 颜色即状态：底栏窄色条随资产状态变色，
    // CSS 里 data-state 出样式。
    const st = String(curAsset.status || '');
    const state = st === 'PASS' ? 'ok'
      : (st === 'BLOCKED' || st === 'FAIL' || st === 'MISSING') ? 'bad' : 'warn';
    $('bottombar').dataset.state = state;
  }

  function renderOverview() {
    if (!stat || !stat.assets) {
      $('drawerGrid').textContent = '无法读取资产库，请检查查看器服务后刷新。';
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
        + groupFlags(aflags).map(g => {
          const icon = g.level === 'red' ? '■' : g.level === 'info' ? '○' : '▲';
          const tip = g.n > 1 ? g.msgs.map((m, i) => `${i + 1}. ${m}`).join('\n') : (g.msgs[0] || '');
          const snip = esc((g.msgs[0] || '').slice(0, 42));
          return `<span role="listitem" class="flag ${g.level}" title="${esc(tip)}">`
            + `${icon} ${esc(g.code)}${g.n > 1 ? ` <b>×${g.n}</b>` : ''}<span class="fl-dim">${snip}…</span></span>`;
        }).join('')
        + `</div>` : '';
      const anim = a.anim_summary || {};
      const spark = Object.keys(anim).length ? `<div class="spark">${Object.values(anim)
          .map(x => `<i style="height:${Math.max(8, Math.round(x.max_mm / (a.gate_mm || gate) * 10))}px" title="最坏帧 ${esc(x.worst_frame)} · ${x.max_mm}mm · ${x.frames_sampled ?? x.frames}采样帧${x.edges_over_gate != null ? ` · 跨帧超线边 ${x.edges_over_gate}` : ''}"></i>`).join('')}
        </div><div class="spark-l">动作超标概览（柱高=max_mm/gate，本件 gate ${a.gate_mm ?? '—'}mm）· 最坏 <b>${(() => { const vs = Object.values(anim).map(x => x.max_mm).filter(v => typeof v === 'number'); return vs.length ? Math.max(...vs).toFixed(1) + 'mm' : '—'; })()}</b></div>` : '';
      const vers = (a.versions || []).map(x =>
        `<div>S${x.stage} ${esc(x.name)}${x.referenced ? ' <span class="ok-tx">在链</span>' : ''}</div>`).join('');
      const det = (a.known_limits?.length || a.reasons?.length || vers) ? `<details>
        <summary>体检详情（known_limits / 超标原因 / 版本链）</summary>
        ${(a.reasons||[]).map(r => `<div class="lim warn-tx">${esc(r)}</div>`).join('')}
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
          : a.thumb ? `<img src="${a.thumb}" title="模型三视图渲图（该资产未登记基准立绘）" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'ph',textContent:'无渲图'}))">`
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
      return `<div class="ditem" data-dir="${esc(a.dir)}" data-testid="vw-drawer-item" title="${esc(a.dir)}（S${a.pointer ?? '—'}·${esc(a.status)}）">
        ${(a.thumb || a.art) ? `<img src="${a.thumb || a.art}" alt="" onerror="this.remove()">` : '<div class="ph">无图</div>'}
        <div><div class="dname">${esc(a.dir)}</div><div class="dmeta">${statusLabel(a.status)} · ${a.tri ? a.tri.toLocaleString() + ' tri' : '面数未知'}</div></div>
        <div class="dstage">S${a.pointer ?? '—'}${a.path_warn ? `<span class="pw-badge" title="引用路径预警 ${a.path_warn} 条：到「台账 → 数据源」看清单">⚠${a.path_warn}</span>` : ''}</div></div>`;
    }).join('');
    if (!stat.assets.length) $('drawerGrid').textContent = stat.status_boot
      ? '正在生成资产列表…' : '资产库为空，请在素材页新建资产。';
    $('gasset').innerHTML = '<option value="" disabled selected>— 选择资产 —</option>' +
      stat.assets.map(a => `<option value="${esc(a.dir)}">${esc(a.dir)}</option>`).join('');
    // 重填 options 会把 value 打回占位：curAsset 已定时回填，否则深链/刷新后顶栏显示「— 选择资产 —」而数据已加载
    if (curAsset) $('gasset').value = curAsset.dir;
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
    // 台账页资产总览：搜索 + 排序
    const assetSearch = $('assetSearch');
    const assetSort = $('assetSort');
    const assetCount = $('assetCount');
    const filterAndSortAssets = () => {
      const q = assetSearch?.value.trim().toLowerCase() || '';
      const sortBy = assetSort?.value || 'name';
      let assets = [...stat.assets];
      if (q) {
        assets = assets.filter(a => {
          const text = [a.dir, a.status, ...(a.flags || []).map(f => f.code)].join(' ').toLowerCase();
          return text.includes(q);
        });
      }
      assets.sort((a, b) => {
        if (sortBy === 'severity') {
          const severity = (asset) => {
            const flags = asset.flags || [];
            if (flags.some(f => f.level === 'red')) return 0;
            if (flags.some(f => f.level === 'yellow')) return 1;
            return 2;
          };
          return severity(a) - severity(b);
        } else if (sortBy === 'stage') {
          return (a.pointer || 0) - (b.pointer || 0);
        } else if (sortBy === 'tris') {
          return (b.tri || 0) - (a.tri || 0);
        } else {
          return a.dir.localeCompare(b.dir);
        }
      });
      ag.innerHTML = assets.map(cardOf).join('');
      if (assetCount) {
        assetCount.textContent = `${assets.length} / ${stat.assets.length} 件`;
      }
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
      ag.querySelectorAll('.acard').forEach(c => {
        c.onclick = () => setAsset(c.dataset.dir, null);
        c.classList.toggle('sel', c.dataset.dir === curAsset?.dir);
      });
    };
    if (assetSearch && !assetSearch.dataset.bound) {
      assetSearch.dataset.bound = '1';
      let _aq = 0;
      assetSearch.oninput = () => {
        clearTimeout(_aq);
        _aq = setTimeout(filterAndSortAssets, 150);
      };
    }
    if (assetSort && !assetSort.dataset.bound) {
      assetSort.dataset.bound = '1';
      assetSort.onchange = filterAndSortAssets;
    }
    if (assetCount) {
      assetCount.textContent = `${stat.assets.length} 件`;
    }
  }

  setAsset = (dir, jump) => {
    clearPoseCandidate();
    const prevDir = curAsset?.dir;
    curAsset = findAsset(dir);
    if (!curAsset) return;
    const assetChanged = !!prevDir && prevDir !== dir;
    cancelStrictStageLoad();
    // 首屏不能用 quadOn：其 let 在后面初始化（TDZ）。
    const _wasQuad = $('viewport')?.classList.contains('quad-on');
    const _relay3d = window.__viewerReady && curTab === 'variant' && (vTab === '3d' || vTab === 'quad');
    const stageBefore = _wasQuad ? 'quad' : (_relay3d ? vTab : null);
    if (stageBefore === 'quad') exitQuad();   // 旧资产的四份场景先释放
    const _srcQ = _setAssetFirstCall && !_strictG1 ? Q_INIT : q;
    _setAssetFirstCall = false;
    const oStmt = _srcQ.get('outfit'), gStmt = _srcQ.get('gen');
    const allOutfits = curAsset.outfits || [];
    const pickOutfit = allOutfits.some(o => o.name === oStmt) ? oStmt : null;
    const g2Name = curAsset.g2_outfit;
    const g2Pick = !pickOutfit && g2Name
      && allOutfits.some(o => o.name === g2Name)
      && visibleGensFor(curAsset, g2Name).length ? g2Name : null;
    uvFaceSelection = null;
    curOutfit = pickOutfit || g2Pick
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
    let staleForeignData = false;
    if (assetChanged && DATA) {
      const dm = (metas || []).find(m => m.file === DATA) || {};
      if (dm.asset && dm.asset !== curAsset.dir) staleForeignData = true;
    }
    if (staleForeignData) {
      DATA = '';
      D = Object.assign(emptyD(), { no_source: true });
      selPose = 0;
      _d3dAutoFocused = false;
      clearFindingHighlight();
      if (curTab === 'defect') setDefectTab('overview');
      applyData();
    }
    // 切资产时 3D 舞台还是旧资产的模型/摘要/chip：先清画面和摘要，再让统一事务重新取新版。
    if (_relay3d && vTab === '3d') {
      if (mesh) mesh.visible = false;
      if (wire) wire.visible = false;
      $('v3dSummary').innerHTML = '切换资产：正在加载新版读数…';
    }
    const hit = matchAssetDefect(curAsset, 'defect_');
    if (jump === 'defect') {
      if (hit.meta && hit.meta.file !== DATA)
        switchData(hit.meta.file, { tab: 'defect' });
      else {
        showPane('defect');
        renderStats();
      }
    } else if (_relay3d) {
      refreshVariantScope({ stage: stageBefore });   // 卡片+门控+chip 落定后，再恢复上一舞台态
    } else {
      TABFN[curTab]?.();   // 初始化阶段：仍交给 startTab/vtab 恢复逻辑，避免 TDZ
    }
    if (jump === 'reload') {
      recomputeGate();
      if (!_relay3d) applyData();   // 3D/四模要换新资产自己的读数；先把旧 DATA 画回舞台就是旧模型借新标题
      renderStats(); syncUrl({ dir });
      if (staleForeignData && hit.meta)
        switchData(hit.meta.file, { tab: curTab === 'defect' ? 'defect' : undefined, dir });
    }
    emitStateHook();
  };
  $('gasset').onchange = e => setAsset(e.target.value, 'reload');
  bindDimPicker();
  renderOverview();
  const preDir = q.get('asset');
  if (_strictG1) evidenceRefNotice(_strictG1.invalid || !findAsset(preDir)
    ? "证据引用无效或本机没有此资产。请回 Workbench 查看原报告。"
    : "正在核验本机同版证据；不会自动换版。");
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
  window.__viewerReady = true;   // 初始化恢复完成后再允许 showPane 回写 URL
  gotoDefect = (f, dir) => {
    if (dir && findAsset(dir)) setAsset(dir, null);
    return switchData(f, { tab: 'defect' });
  };
  openRefImg = (dir) => {
    if (findAsset(dir)) setAsset(dir, null);
    showPane('refimg');
    renderRefImg();
  };
  $('btnDrawer').onclick = () => { closeTopActions(); togglePanel(); };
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
      $('btnRailRefresh').textContent = compactTopbar.matches ? '正在刷新…' : '⟳…';
    }
    try {
      const url = '/api/status' + (force ? '?force=1' : '');
      const nextStat = await fetchJson(url, { timeout: poll ? 12000 : 20000 });
      if (seq !== _statRefreshSeq) return;   // 手动刷新已开始，旧 poll 不得回写
      if (!checkedStatus(nextStat)) throw new Error('资产列表不可用，请检查 /api/status');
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
        $('btnRailRefresh').textContent = compactTopbar.matches ? '刷新读数' : '⟳';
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

  /* 全局命令面板：Ctrl+K 唤起，跨资产/工具/锐评统一搜索。数据源按需 fetch，不预载。 */
  (function initCmdPalette() {
    const pal = $('cmdPalette'), input = $('cmdInput'), results = $('cmdResults');
    if (!pal || !input || !results) return;
    let _items = [], _sel = 0, _toolsCache = null, _critCache = null;

    const open = () => {
      closeTopActions();
      pal.setAttribute('aria-hidden', 'false'); pal.removeAttribute('inert');
      input.value = ''; _items = []; _sel = 0; renderResults('');
      input.focus();
    };
    const close = () => {
      pal.setAttribute('aria-hidden', 'true'); pal.setAttribute('inert', '');
      $('btnCmd')?.focus();
    };
    const hl = (text, q) => {
      if (!q) return esc(text);
      const i = text.toLowerCase().indexOf(q.toLowerCase());
      if (i < 0) return esc(text);
      return esc(text.slice(0, i) + '«' + text.slice(i, i + q.length) + '»' + text.slice(i + q.length));
    };
    // 搜索结果渲染：«» 标记命中段（CSS 里 mark 高亮）
    const renderResults = (q) => {
      results.innerHTML = '';
      if (!q) { results.innerHTML = '<div class="cmd-empty">输入关键词搜索资产、工具或锐评…</div>'; return; }
      if (!_items.length) { results.innerHTML = '<div class="cmd-empty">没有匹配项</div>'; return; }
      let lastGroup = '';
      _items.forEach((it, idx) => {
        if (it.group !== lastGroup) {
          lastGroup = it.group;
          const g = document.createElement('div'); g.className = 'cmd-group'; g.textContent = it.group;
          results.appendChild(g);
        }
        const el = document.createElement('div');
        el.className = 'cmd-item' + (idx === _sel ? ' on' : '');
        el.setAttribute('role', 'option');
        el.innerHTML = `<span class="cmd-icon">${it.icon}</span><span>${hl(it.title, q)}</span>`
          + (it.sub ? `<span class="cmd-sub">${esc(it.sub)}</span>` : '');
        el.onclick = () => { _sel = idx; goto(); };
        el.onmouseenter = () => { _sel = idx; results.querySelectorAll('.cmd-item').forEach((n, i) => n.classList.toggle('on', i === _sel)); };
        results.appendChild(el);
      });
    };
    // 搜索：资产（本地 stat）+ 工具（/api/tools 缓存）+ 锐评（/api/critique 缓存）
    // 资产同步先渲染，工具/锐评异步补充（fetch 慢或不阻塞资产结果）
    const searchAssets = (ql) => {
      const out = [];
      (stat?.assets || []).forEach(a => {
        const hay = [a.dir, a.status, ...(a.flags || []).map(f => f.code)].join(' ').toLowerCase();
        if (hay.includes(ql)) out.push({ group: '资产', icon: '◫', title: a.dir, sub: `S${a.pointer ?? '—'} · ${a.status}`, act: () => { setAsset(a.dir, null); showPane('overview'); } });
      });
      return out;
    };
    const doSearch = async (q) => {
      const ql = q.toLowerCase();
      // 1. 资产同步：立即渲染，不等网络
      _items = searchAssets(ql);
      _sel = 0;
      renderResults(q);
      // 2. 工具/锐评异步补充（缓存优先，fetch 失败静默）
      try {
        if (_toolsCache === null) { const j = await fetchJson('/api/tools'); _toolsCache = j.rows || j.tools || (Array.isArray(j) ? j : []); }
        _toolsCache.forEach(t => {
          const name = t.file || t.name || t.script || '';
          const hay = [name, t.cap || '', (t.purpose || '').slice(0, 80)].join(' ').toLowerCase();
          if (hay.includes(ql)) _items.push({ group: '工具', icon: '⚒', title: name, sub: t.cap || '', act: () => { showPane('tools'); toast('工具：' + name); } });
        });
      } catch { /* 工具不可达：只出资产结果 */ }
      try {
        if (_critCache === null) { const c = await fetchJson('/api/critique'); _critCache = c.items || c.rows || []; }
        _critCache.forEach(c => {
          const hay = [c.id || '', c.claim || '', (c.asset || '')].join(' ').toLowerCase();
          if (hay.includes(ql)) _items.push({ group: '锐评', icon: '≋', title: (c.id || '') + ' · ' + (c.claim || '').slice(0, 40), sub: c.asset || '', act: () => { showPane('ledger'); ledTab('crit'); toast('锐评：' + (c.id || '')); } });
        });
      } catch { /* 锐评不可达：只出资产+工具 */ }
      // 3. 截断：每组最多 6 条，总 18 条；重新渲染（含工具/锐评）
      const byGroup = {};
      _items = _items.filter(it => { byGroup[it.group] = (byGroup[it.group] || 0) + 1; return byGroup[it.group] <= 6; }).slice(0, 18);
      _sel = 0;
      renderResults(q);
    };
    const goto = () => {
      const it = _items[_sel];
      if (!it || !it.act) return;
      it.act(); close();
    };
    // 键盘导航
    input.addEventListener('input', () => { const q = input.value.trim(); q ? doSearch(q) : renderResults(''); });
    input.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown') { e.preventDefault(); _sel = Math.min(_sel + 1, _items.length - 1); renderResults(input.value.trim()); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); _sel = Math.max(_sel - 1, 0); renderResults(input.value.trim()); }
      else if (e.key === 'Enter') { e.preventDefault(); goto(); }
      else if (e.key === 'Escape') { e.preventDefault(); close(); }
    });
    // 全局 Ctrl+K / Cmd+K
    addEventListener('keydown', e => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        pal.getAttribute('aria-hidden') === 'true' ? open() : close();
      }
    });
    // 点击背景关闭
    pal.querySelector('[data-cmd-close]')?.addEventListener('click', close);
    // 顶栏可见入口（ discoverability：不只靠快捷键）
    if (!/Mac|iPhone|iPad/.test(navigator.platform)) $('cmdShortcut').textContent = 'Ctrl K';
    $('btnCmd')?.addEventListener('click', open);
  })();
} else {
  $('astatus').textContent = '裸 http.server 模式：仅缺陷定位可用；正式启动请用 python _rigcheck\\run.py serve';
}

/* 键盘、焦点、ARIA 状态；面板与抽屉的细节在 js/ui.js。 */
const ui = createUi({ $, escapeTail: e => {
    const t = $('tip');
    if (t && t.style.display === 'block') { t.style.display = 'none'; e.preventDefault(); }
  } });
/* 原控件随宽度切换宿主；服装、生成源与已核验禁用态不做副本。 */
const topbar = $('topbar'), topActionToggle = $('btnTopActions'), topActions = $('topActions');
const compactTopbar = matchMedia('(max-width: 1180px)');
function closeTopActions(restoreFocus = false) {
  if (topActionToggle.getAttribute('aria-expanded') !== 'true') return;
  topActionToggle.setAttribute('aria-expanded', 'false');
  if (restoreFocus) topActionToggle.focus();
}
function syncTopbarWidth() {
  const compact = compactTopbar.matches;
  const selected = document.activeElement;
  closeTopActions();
  const dimPick = $('dimPick');
  topbar.classList.toggle('is-compact', compact);
  if (compact) topActions.insertBefore(dimPick, $('btnRailRefresh'));
  else topbar.insertBefore(dimPick, $('topVerdict'));
  const refresh = $('btnRailRefresh');
  refresh.textContent = compact ? (refresh.disabled ? '正在刷新…' : '刷新读数') : (refresh.disabled ? '⟳…' : '⟳');
  if (compact && topActions.contains(selected)) topActionToggle.focus();
  else if (!compact && selected === topActionToggle) $('btnCmd').focus();
  else if (!compact && dimPick.contains(selected)) selected.focus();
}
compactTopbar.addEventListener('change', syncTopbarWidth);
syncTopbarWidth();
topActionToggle.addEventListener('click', () => {
  if (topActionToggle.getAttribute('aria-expanded') === 'true') closeTopActions();
  else topActionToggle.setAttribute('aria-expanded', 'true');
});
document.addEventListener('pointerdown', event => {
  if (!topActionToggle.contains(event.target) && !topActions.contains(event.target)) closeTopActions();
});
document.addEventListener('focusin', event => {
  if (!topActionToggle.contains(event.target) && !topActions.contains(event.target)) closeTopActions();
});
topbar.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || topActionToggle.getAttribute('aria-expanded') !== 'true') return;
  event.stopPropagation();
  closeTopActions(true);
});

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

function dropDataObjects(keepUvSource = false) {
  if (typeof clearEvidencePartHighlight === 'function') clearEvidencePartHighlight();
  for (const o of [mesh, wire, posed, defLines, seamLines, seamPoints, edgeLines, hlPts]) {
    if (!o) continue;
    scene.remove(o);
    disposeObj(o);
  }
  mesh = wire = posed = defLines = seamLines = seamPoints = edgeLines = hlPts = null;
  hlKey = '';
  // 跨 OBJ 对拍仍需原始面号和 SHA，不能让重建舞台中断正在等待的对应请求。
  if (!keepUvSource) uvFaceSelection = null;
  detachPoseBar();
  const tr = $('hlTrace'); if (tr) { tr.hidden = true; tr.innerHTML = ''; }
  posedAttr = null;
  susAttr = flagsAttr = bandAttr = null;
}

/* P0 对拍接线：/api/vcorr 按 (glb, data) mtime 缓存；拿不到就保持「未固化」，不冒充 SAFE。 */
async function loadMappingGate() {
  const seq = ++_vcorrSeq;
  const glb = D && D.glb;
  if (!glb || !DATA) return;
  const key = DATA + '|' + glb;
  if (key === _vcorrKey) return;      // 同一份读数不重复打端点（服务端另有 mtime 缓存）
  _vcorrKey = key;
  if ('vertex_mapping_safe' in D) delete D.vertex_mapping_safe;
  if ('face_mapping_safe' in D) delete D.face_mapping_safe;
  try {
    const r = await fetch(`/api/vcorr?path=${encodeURIComponent(glb)}&data=${encodeURIComponent(DATA)}`)
      .then(x => x.json());
    if (seq !== _vcorrSeq) return;
    D.vcorr = r;
    D.vertex_mapping_safe = r.verdict === 'SAFE' ? true : (r.verdict === 'REJECT' ? false : undefined);
    D.face_mapping_safe = r.face_mapping_safe === true ? true : (r.face_mapping_safe === false ? false : undefined);
    // HUD 正开着：换判据重画一次（点云不动，只更新胶囊与追溯块）
    const t = $('hlTrace');
    if (hlLast && t && !t.hidden) {
      hlKey = '';
      toggleFindingHighlight(hlLast);
    }
    console.log('[viewer] vcorr', r.verdict, r.vertex_mapping_safe, r.reason || '');
  } catch (e) {
    if (seq === _vcorrSeq) { delete D.vertex_mapping_safe; delete D.face_mapping_safe; }
  }
}

/* finding 高亮：只读 where.verts/rows 或 where.faces/evidence；独立叠加层，不动原网格。 */
function clearFindingHighlight() {
  if (hlPts) { scene.remove(hlPts); disposeObj(hlPts); hlPts = null; }
  hlKey = '';
  uvFaceSelection = null;
  detachPoseBar();
  $('v3dG1Card')?.querySelector('button')?.setAttribute('aria-pressed', 'false');
  const t = $('hlTrace'); if (t) { t.hidden = true; t.innerHTML = ''; }
}

function setHlFolded(folded) {
  hlFolded = !!folded;
  const t = $('hlTrace');
  if (t) {
    t.classList.toggle('folded', hlFolded);
    const fold = t.querySelector('.hud-fold');
    if (fold) fold.setAttribute('aria-expanded', hlFolded ? 'false' : 'true');
  }
}

/* 姿态胶囊与高亮详情共用底部审查条；保持独立 DOM，不随证据卡在画布内浮沉。 */
function attachPoseBar() {
  const pb = $('poseBar'), strip = $('dReviewStrip');
  if (!pb || !strip) return;
  pb.classList.remove('in-hud');
  if (pb.parentElement !== strip) strip.prepend(pb);
}
function detachPoseBar() {
  const pb = $('poseBar'), strip = $('dReviewStrip');
  if (!pb || !strip) return;
  pb.classList.remove('in-hud');
  if (pb.parentElement !== strip) strip.prepend(pb);
}
window.addEventListener('keydown', e => {
  if (e.key === 'Escape' && (hlPts || hlKey)) { clearFindingHighlight(); return; }
  // F 折叠/展开追溯卡；不在输入框时才接管，避免打断键入。
  const tag = (e.target && e.target.tagName) || '';
  if ((e.key === 'f' || e.key === 'F') && !/INPUT|TEXTAREA|SELECT/.test(tag)
    && !e.ctrlKey && !e.metaKey && (hlPts || hlKey)) {
    e.preventDefault();
    setHlFolded(!hlFolded);
  }
});

function toggleFindingHighlight(f) {
  if (!f) return;
  if ((_strictG1 || f.origin === 'g1gate' || f.source === 'asset.json.checks.g1gate') &&
      (!D.g1_evidence?.usable || f !== D.g1_finding)) return;
  hlLast = f;
  const box = (f.where || {});
  const faces = hasFaceLoc(box) ? facesFromWhere(box) : null;
  const verts = box.verts || box.rows;
  const key = faces ? selectionKey(f, 'face', faces) : selectionKey(f, 'vertex', verts);
  if (hlKey === key) { clearFindingHighlight(); return; }
  clearFindingHighlight();
  const t = $('hlTrace');
  const isG1 = !!(D.g1_finding && f === D.g1_finding);
  const mapSafe = (typeof D.vertex_mapping_safe === 'boolean') ? D.vertex_mapping_safe : undefined;
  const faceSafe = isG1
    ? (D.g1_evidence?.usable === true && D.g1_evidence?.face_mapping_safe === true && D.g1_evidence?.verdict === 'SAFE')
    : ((typeof D.face_mapping_safe === 'boolean') ? D.face_mapping_safe : undefined);
  // joint/bones 定位没有空间可涂：不建叠加层、不弹「未启用高亮」，HUD 照常出追溯卡。
  let r, isFaces = false;
  if (hasFaceLoc(box)) {
    isFaces = true;
    r = buildHighlightFaces(pos, triIdx, faces, faceSafe);
  } else if (hasVertexLoc(box)) {
    r = buildHighlightPoints(pos, D.n_verts, verts, mapSafe);
  } else {
    r = { ok: false, skipped: true, reason: '该判词是 ' + (Array.isArray(box.bones) ? '骨骼' : '索引') + '定位，无可涂空间' };
  }
  const st = hlStyle(f.code);
  const traceMeta = {
    mappingSafe: mapSafe,
    faceMappingSafe: faceSafe,
    source: isG1 ? 'asset.json.checks.g1gate' : 'asset.json',
    sourceLabel: isG1 ? 'g1gate evidence' : 'glb_gate_brief',
    evidence: isG1 ? f.evidence : undefined,
    compactEvidence: isG1 && !!_strictG1,
    label: isG1 && _strictG1 ? g1Label(f.code).label : undefined,
    srcTag: isG1 && _strictG1 ? D.g1_evidence.src_sha : undefined,
  };
  const paint = () => {
    if (!t) return;
    t.style.setProperty('--hud-accent', '#' + st.hex.toString(16).padStart(6, '0'));
    (traceMeta.compactEvidence ? $('v3dG1TraceHost') : $('dReviewStrip'))?.append(t);
    t.classList.toggle('hl-trace-docked', traceMeta.compactEvidence);
    t.innerHTML = traceHtml(f, traceMeta);
    // skipped=本来就没有空间定位（joint/bones），不是失败，不用红色告警条。
    if (!r.ok && !r.skipped) t.insertAdjacentHTML('afterbegin', `<div class="hl-t-bad">× 高亮未启用：${esc(r.reason)}</div>`);
    const btn = t.querySelector('.hud-close');
    if (btn) btn.onclick = () => {
      clearFindingHighlight();
      if (traceMeta.compactEvidence) $('v3dG1Card')?.querySelector('button')?.focus();
    };
    const fold = t.querySelector('.hud-fold');
    if (fold) fold.onclick = () => setHlFolded(!hlFolded);
    if (r.ok && isG1 && uvFaceSelection) {
      const jump = document.createElement('button');
      jump.type = 'button';
      jump.className = 'sum-link';
      jump.textContent = '查看对应 UV 岛';
      jump.onclick = () => {
        document.querySelector('#rail button[data-tab="uv"]')?.click();
        if (curTab === 'uv') setPageTab('read');
        openUVDensityPreview();
      };
      t.append(jump);
    }
    if (!traceMeta.compactEvidence) attachPoseBar();
    t.classList.toggle('folded', hlFolded);
    t.hidden = false;
  };
  if (!r.ok) { paint(); return; }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(r.positions || r.points, 3));
  hlPts = isFaces
    ? new THREE.Mesh(g, new THREE.MeshBasicMaterial({
        color: st.hex, side: THREE.DoubleSide, transparent: true, opacity: .55,
        depthTest: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 }))
    : new THREE.Points(g, new THREE.PointsMaterial({
        color: st.hex, size: 7, sizeAttenuation: false, transparent: true, opacity: .95 }));
  hlPts.renderOrder = 3;
  scene.add(hlPts);
  hlKey = key;
  if (isG1 && isFaces && faceSafe && D.g1_evidence.usable) {
    uvFaceSelection = { dir: D.g1_evidence.dir, obj: D.g1_evidence.obj, sha: D.g1_evidence.src_sha, faces, indices: triIdx, vertices: pos.length / 3 };
  }
  paint();
  // 行在「概览」、画布在「3D 定位」：点高亮后直接切过去，否则涂了也看不见
  const tab3d = $('dTab3D');
  if (!isG1 && tab3d && $('dViewStage') && $('dViewStage').hidden) tab3d.click();
  return true;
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


/* 缺陷边画成细三棱柱：WebGL 线宽被驱动锁 1px，全身看不出来；tube 直径随模型高度走，
   远景也有 2~3px。edges 端点索引与几何 position 共用，四模/单版都能用。 */
function makeDefectTube(geometry, edges, color, radius) {
  const pos = geometry.getAttribute('position').array;
  const vp = [], vi = [];
  const push = (x, y, z) => { vp.push(x, y, z); };
  for (const e of (edges || [])) {
    const a = e[0] * 3, b = e[1] * 3;
    const ax = pos[a], ay = pos[a + 1], az = pos[a + 2];
    const bx = pos[b], by = pos[b + 1], bz = pos[b + 2];
    let dx = bx - ax, dy = by - ay, dz = bz - az;
    const len = Math.hypot(dx, dy, dz);
    if (len < 1e-9) continue;
    dx /= len; dy /= len; dz /= len;
    const rx = Math.abs(dy) > .95 ? 1 : 0, ry = Math.abs(dy) > .95 ? 0 : 1;
    let sx = dy * 0 - dz * ry, sy = dz * rx - dx * 0, sz = dx * ry - dy * rx;
    const sl = Math.hypot(sx, sy, sz) || 1; sx /= sl; sy /= sl; sz /= sl;
    const tx = dy * sz - dz * sy, ty = dz * sx - dx * sz, tz = dx * sy - dy * sx;
    const base = vp.length / 3;
    for (const [px, py, pz] of [[ax, ay, az], [bx, by, bz]]) {
      for (const [u, v] of [[1, 1], [-1, 1], [-1, -1], [1, -1]]) {
        push(px + (sx * u + tx * v) * radius, py + (sy * u + ty * v) * radius,
             pz + (sz * u + tz * v) * radius);
      }
    }
    for (let k = 0; k < 4; k++) {
      const n = (k + 1) % 4;
      vi.push(base + k, base + n, base + 4 + n, base + k, base + 4 + n, base + 4 + k);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(vp, 3));
  g.setIndex(vi);
  const m = new THREE.Mesh(g, new THREE.MeshBasicMaterial({
    color, transparent: true, opacity: .95, side: THREE.DoubleSide }));
  m.renderOrder = 2;   // 走深度测试：背面的缺陷边不透过身体，前后分得清
  return m;
}

function syncEdgeLines() {
  if (edgeLines) edgeLines.visible = (vMode === 'edge');
}

function applySurface() {
  if (!mesh) return;
  syncEdgeLines();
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
  const held = _stageHold !== null;
  if (mesh) mesh.visible = !held && $('tMesh').checked;
  if (wire) wire.visible = !held && $('tWire').checked;
  const canPosed = !!(posed && D.poses.some(p => p.posed_positions));
  if (posed) posed.visible = !held && $('tPosed').checked && canPosed;
  setPosed(posed && !held && posed.visible && D.poses[selPose]?.posed_positions ? selPose : -1);
  applySurface();
  if (held) _stageDetachStaged();
  else if (edgeLines) syncEdgeLines();
  renderDefLegend();
}

/* 点列表和敲键盘走同一条选中路径。 */
function selectPose(i) {
  const p = D.poses[i];
  if (!p) return;
  if (evidenceLocateState?.candidate_found && i !== evidenceLocateState.candidate_pose) clearPoseCandidate();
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
  // #c 由白模/UV/动作/形变四页共用，视图名必须跟当前页走，形变专属提示只在形变页追加。
  const viewName = curTab === 'variant' ? '白模 3D 视图'
    : curTab === 'uv' ? 'UV 3D 视图'
    : curTab === 'anim' ? '动作逐帧 3D 视图'
    : curTab === 'defect' ? '3D 形变视图'
    : '3D 视图';
  const bits = [`${viewName}：${a}，读数 ${src}`];
  if (D.poses.length) {
    const w = worstPose(D.poses)?.max_mm;
    bits.push(`共 ${D.poses.length} 个姿态，最坏 ${fmtMm(w)}mm（${ratioOf(w, gate)}×gate）`);
    const sel = D.poses[selPose];
    if (sel) bits.push(`当前姿态 ${poseLabel(sel)}，${fmtMm(sel.max_mm)}mm，${sel.over} 条超线边`);
  }
  if (curTab === 'defect') bits.push('逐条超线边与接缝读数在「读数表」子页里');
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
  const current = () => seq === _switchSeq && (opts.preview?.current?.() ?? true);
  // 上次取数失败（D.load_error）时，同 URL 不能算“已经在看这一份”：
  // 否则重选同一版会命中 2858 的短路，永远不再重试。
  const same = next === DATA && !opts.force && !D.load_error;
  if (!same) {
    _dataCtrl?.abort();
    _dataCtrl = new AbortController();
  }
  try {
  if (opts.fresh) {   // 刚跑完 defect 导出：新文件要先进数据源，否则下拉与归属都对不上
    await metasFresh();
    if (!current()) return false;
    cacheDel('defect', next);   // R14：同名重导 = 内容已更新，读数缓存必须作废再取
  }
  if (next === DATA && !opts.force && !D.load_error) {
    if (!current() || (opts.preview?.accept && !opts.preview.accept(D))) return false;
    if (opts.tab) showPane(opts.tab);
    return true;
  }
  const ok = await loadJson(next, seq, same ? null : _dataCtrl?.signal, opts.preview);
// 旧请求晚到就丢弃，避免把 A 的数据画到 B 上。
  if (!current() || !ok) return false;
  if (!opts.preview) clearPoseCandidate();
  DATA = next;
  // 新载荷到达后先撤掉上一份载荷的 G1 证据。异步证据请求仍由 modelD/代次校验
  // 防旧响应；这里同步清空可避免新 D 首屏短暂显示旧来源状态。
  delete D.g1_evidence;
  delete D.g1_finding;
  vlog('switchData.load ' + (next.split('/').pop() || next), !D.load_error, D.load_error);
  recomputeGate();
  applyData(!D.load_error && opts.keepUvSource?.());
  loadMappingGate();
  renderStats();
  renderSourcesHook();
  syncUrl(opts);
  if (opts.tab) showPane(opts.tab);
  console.log('[viewer] defect data:', DATA, (D.poses?.length || 0) + ' poses');   // 整包 D 数 MB，别灌控制台
  emitState();
  vlog('switchData.done tab=' + (opts.tab || curTab), true);
  return true;
  } catch (e) {
    if (!current()) return false;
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
  if (curTab === 'variant' && vTab === '3d' && _vActiveObj) p.set('obj', _vActiveObj); else p.delete('obj');
  if (curOutfit && (curAsset?.outfits || []).length > 1) p.set('outfit', curOutfit); else p.delete('outfit');
  if (curGen && (curAsset?.generations || []).length > 1) p.set('gen', curGen); else p.delete('gen');
  if (D.poses.length) p.set('pose', String(selPose)); else p.delete('pose');
  const off = TOGGLE_IDS.filter(id => { const el = $(id); return el && !el.checked; });
  if (off.length) p.set('off', off.join(',')); else p.delete('off');
  if (dmode !== 'clay') p.set('dmode', dmode); else p.delete('dmode');
  if (_strictG1) {
    if (_strictG1.invalid) {
      p.delete('asset');
      for (const given of Q_INIT.getAll('asset')) p.append('asset', given);
    } else {
      p.set('g1ref', _strictG1.id);
      p.set('model_ref', _strictG1.model);
      p.set('asset', _strictG1.asset);
    }
    p.delete('data'); p.delete('obj');
  }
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
function applyData(keepUvSource = false) {
  loadMappingGate();
  dropDataObjects(keepUvSource);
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
    matClay = twoSidedNormals(new THREE.MeshStandardMaterial({ color: 0x9aa3ad, roughness: .85, metalness: 0, flatShading: true,
      side: THREE.DoubleSide,   // 生成件薄壳大量翻面（v1 载读 92 条绕向冲突边）：单面剔除=翅膀忽隐忽现，误判缺件
      polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2 }));
    matHeat = twoSidedNormals(new THREE.MeshStandardMaterial({ vertexColors: true, roughness: .85, metalness: 0, flatShading: true,
      side: THREE.DoubleSide,
      polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2 }));
    applyTwoSided($('tTwoSided') ? $('tTwoSided').checked : true);
  }
  if (!D.positions || !D.positions.length) {
    pos = new Float32Array(0); linePosArr = null; posAttr = null; geo = null; heatAttr = null; posedAttr = null;
    triIdx = null;   // 无网格快照：面定位高亮一并失效，不留旧索引
    allRecords = []; current = []; seamWorst = '—'; seamFull = false; seamWorstNote = '';
    $('list').innerHTML = '';
    $('edgeTable').textContent = '无超线边读数（本读数没有网格快照）。';
    $('tPosed').disabled = true;
    dmodeOff('comp', true); dmodeOff('sus', true);
    drawUV();
    return;
  }
  // 分辨率封顶：只判分辨率、不判缺陷；告诉接手的人「这版细节到毫米级就没了」。
  const resTag = $('vResTag');
  if (resTag) {
    const rb = resBadge(D.resolution);
    resTag.style.display = rb.hidden ? 'none' : '';
    resTag.innerHTML = rb.html;
  }
  pos = new Float32Array(D.positions.flat());
  posAttr = new THREE.BufferAttribute(pos, 3);
  geo = new THREE.BufferGeometry();
  geo.setAttribute('position', posAttr);
  triIdx = (Array.isArray(D.triangles) && D.triangles.length) ? D.triangles.flat() : null;
  geo.setIndex(triIdx || []);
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
  // 分级通道（2026-12-09）：优先读 parts[].severity（单一事实源 = part_peek.severity_of），
  // 没有该字段时按旧 suspect 布尔降级成 WARN —— 只影响配色，不新算判据。
  if ((D.suspect && D.suspect.length === D.n_verts) ||
      (Array.isArray(D.parts) && D.parts.some(p => p && 'severity' in p))) {
    const sevTier = (p) => {
      if (p && p.severity === 'WARN' && p.severity_tag === 'STRUCTURAL') return 'STRUCT';
      return (p && p.severity) || ((p && p.suspect) ? 'WARN' : 'OK');
    };
    const perColor = D.parts && D.parts.length
      ? D.parts.map(p => SEV_COLOR[sevTier(p)] || SEV_COLOR.OK)
      : null;
    const sa = new Float32Array(D.n_verts * 3);
    const cOk = new THREE.Color(SEV_COLOR.OK);
    for (let i = 0; i < D.n_verts; i++) {
      let hex = null;
      if (perColor && D.components && D.components.length === D.n_verts) {
        const ci = D.components[i];
        hex = (ci >= 0 && ci < perColor.length) ? perColor[ci] : null;
      }
      if (!hex) hex = (D.suspect && D.suspect[i]) ? SEV_COLOR.WARN : null;
      const c = hex ? new THREE.Color(hex) : cOk;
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

  // 缺陷边（2026-12-09）：与服务端 suspect_render 同一口径，只画焊后非流形/翻转边。
  // 件级分级仍走 susAttr（「分级总览」），这里解决「大躯干一 WARN 涂满上身」的定位问题。
  edgeLines = null;
  const de = D.defect_edges;
  if (de && ((de.nm && de.nm.length) || (de.flip && de.flip.length))) {
    // 画成细 tube（WebGL 线宽锁 1px，远景几乎看不见）；直径按模型高度定，缩放到 128px 也有 2px。
    edgeLines = new THREE.Group();
    const h = geo.boundingBox ? (geo.boundingBox.getSize(new THREE.Vector3()).y || 1) : 1;
    const rad = h * 0.006;
    if (de.nm && de.nm.length) edgeLines.add(makeDefectTube(geo, de.nm, 0xe5484d, rad));
    if (de.flip && de.flip.length) edgeLines.add(makeDefectTube(geo, de.flip, 0xff4fd8, rad * .8));
    scene.add(edgeLines);
  }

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
  if (_stageHold !== null) _stageDetachStaged();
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
  aim(camera, controls, center.clone().lerp(mid, .55), radius * 1.75);
}

function clearEvidencePartHighlight() {
  if (evidencePartHighlight) {
    scene.remove(evidencePartHighlight);
    disposeObj(evidencePartHighlight);
    evidencePartHighlight = null;
  }
}

function highlightEvidenceMeshTarget(check) {
  clearEvidencePartHighlight();
  if (!check || check.state !== 'exact' || !geo || !pos || !triIdx) return null;
  const group = new THREE.Group();
  group.name = 'evidencePartHighlight';
  const faces = Array.isArray(check.faceIds) ? check.faceIds : [];
  const verts = Array.isArray(check.vertexIds) ? check.vertexIds : [];
  if (faces.length) {
    const idx = [];
    for (const f of faces) {
      if (!Number.isInteger(f) || f < 0 || f * 3 + 2 >= triIdx.length) continue;
      idx.push(triIdx[f * 3], triIdx[f * 3 + 1], triIdx[f * 3 + 2]);
    }
    if (idx.length) {
      const g = new THREE.BufferGeometry();
      g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
      g.setIndex(idx);
      g.computeBoundingSphere();
      const m = new THREE.Mesh(g, new THREE.MeshBasicMaterial({
        color: 0xffc857, side: THREE.DoubleSide, transparent: true, opacity: .58,
        depthTest: false, polygonOffset: true, polygonOffsetFactor: -3, polygonOffsetUnits: -3 }));
      m.renderOrder = 4;
      group.add(m);
    }
  }
  if (verts.length) {
    const p = new Float32Array(verts.length * 3);
    verts.forEach((v, i) => {
      if (!Number.isInteger(v) || v < 0 || v * 3 + 2 >= pos.length) return;
      p[i * 3] = pos[v * 3]; p[i * 3 + 1] = pos[v * 3 + 1]; p[i * 3 + 2] = pos[v * 3 + 2];
    });
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(p, 3));
    const pts = new THREE.Points(g, new THREE.PointsMaterial({
      color: 0xffe08a, size: 8, sizeAttenuation: false, transparent: true, opacity: .95, depthTest: false }));
    pts.renderOrder = 5;
    group.add(pts);
  }
  if (!group.children.length) return null;
  scene.add(group);
  evidencePartHighlight = group;
  return {mesh_id: check.meshId, faces: faces.length, vertices: verts.length};
}

function clearPoseCandidate() {
  ++_poseLocateSeq;
  evidenceLocateState = null;
  evidenceFocusPoint = null;
  if (typeof clearEvidencePartHighlight === 'function') clearEvidencePartHighlight();
  const hud = $('evidenceLocateHud');
  if (hud) { hud.hidden = true; hud.textContent = ''; }
}

/* 诊断：当前 3D 舞台的网格/可见性/包围盒/相机覆盖/目标点是否在视锥内。 */
function sceneDiag() {
  if (!geo || !mesh || !geo.boundingBox) {
    return {model_loaded: false, source_meshes: Array.isArray(D.meshes) ? D.meshes.length : 0,
      model_mesh_visible: false, camera_inside_bounds: null, model_ndc: null,
      coverage: null, target_bone_point: null, evidence_part_highlight: {visible: false, faces: 0, vertices: 0}};
  }
  camera.updateMatrixWorld();
  camera.updateProjectionMatrix();
  const bb = geo.boundingBox;
  const corners = [];
  for (const x of [bb.min.x, bb.max.x]) for (const y of [bb.min.y, bb.max.y])
    for (const z of [bb.min.z, bb.max.z]) corners.push(new THREE.Vector3(x, y, z));
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity, minZ = Infinity, maxZ = -Infinity;
  let full = true;
  for (const c of corners) {
    const cs = c.clone().applyMatrix4(camera.matrixWorldInverse);
    const p = c.clone().project(camera);
    minX = Math.min(minX, p.x); maxX = Math.max(maxX, p.x);
    minY = Math.min(minY, p.y); maxY = Math.max(maxY, p.y);
    minZ = Math.min(minZ, p.z); maxZ = Math.max(maxZ, p.z);
    if (cs.z >= 0 || Math.abs(p.x) > 1 || Math.abs(p.y) > 1 || Math.abs(p.z) > 1) full = false;
  }
  let target = null;
  if (evidenceFocusPoint) {
    const cs = evidenceFocusPoint.clone().applyMatrix4(camera.matrixWorldInverse);
    const p = evidenceFocusPoint.clone().project(camera);
    target = {ndc: [p.x, p.y, p.z], in_frustum: cs.z < 0 && Math.abs(p.x) <= 1
      && Math.abs(p.y) <= 1 && Math.abs(p.z) <= 1};
  }
  const inside = camera.position.x >= bb.min.x && camera.position.x <= bb.max.x
    && camera.position.y >= bb.min.y && camera.position.y <= bb.max.y
    && camera.position.z >= bb.min.z && camera.position.z <= bb.max.z;
  const size = bb.getSize(new THREE.Vector3());
  const centerV = bb.getCenter(new THREE.Vector3());
  const hlFaceCount = evidencePartHighlight
    ? evidencePartHighlight.children.reduce((n, ch) => n + (ch.isMesh ? Math.max(0, (ch.geometry.index?.count || 0) / 3) : 0), 0) : 0;
  const hlVertCount = evidencePartHighlight
    ? evidencePartHighlight.children.reduce((n, ch) => n + (ch.isPoints ? (ch.geometry.getAttribute('position')?.count || 0) : 0), 0) : 0;
  return {
    model_loaded: true,
    source_meshes: Array.isArray(D.meshes) && D.meshes.length ? D.meshes.length : 1,
    model_mesh_visible: !!mesh.visible,
    model_ndc: {min_x: minX, max_x: maxX, min_y: minY, max_y: maxY, min_z: minZ, max_z: maxZ,
      full_in_frustum: full},
    coverage: {width_fraction: (maxX - minX) / 2, height_fraction: (maxY - minY) / 2},
    bounds: {min: [bb.min.x, bb.min.y, bb.min.z], max: [bb.max.x, bb.max.y, bb.max.z],
      size: [size.x, size.y, size.z], center: [centerV.x, centerV.y, centerV.z]},
    camera: {position: camera.position.toArray(), target: controls.target.toArray(),
      distance: camera.position.distanceTo(controls.target), inside_bounds: inside},
    target_bone_point: target,
    evidence_part_highlight: {visible: !!(evidencePartHighlight && evidencePartHighlight.visible),
      faces: hlFaceCount, vertices: hlVertCount},
    overlays: {wire: !!wire?.visible, posed: !!posed?.visible, deform_lines: !!defLines?.visible,
      evidence_part: !!(evidencePartHighlight && evidencePartHighlight.visible)},
  };
}

/* 姿态证据卡：核对同资产/同类型版本/几何指纹后切到 defect 3D，聚焦匹配骨边。
   相机以完整模型可见为约束聚焦目标附近；候选≠同版定位，状态分列。 */
function focusEvidencePose(p, bone) {
  if (typeof pickEvidenceEdge !== 'function') return 'unavailable';
  const pick = pickEvidenceEdge(p && p.edges, bone);
  if (pick.state === 'unavailable' || typeof pos === 'undefined' || !pos || !pos.length) return 'unavailable';
  const rec = pick.edge;
  const arr = (typeof linePosArr !== 'undefined' && linePosArr && linePosArr.length === pos.length) ? linePosArr : pos;
  if (!rec || rec[0] * 3 + 2 >= arr.length || rec[1] * 3 + 2 >= arr.length) return 'unavailable';
  const mid = new THREE.Vector3((arr[rec[0] * 3] + arr[rec[1] * 3]) / 2,
    (arr[rec[0] * 3 + 1] + arr[rec[1] * 3 + 1]) / 2,
    (arr[rec[0] * 3 + 2] + arr[rec[1] * 3 + 2]) / 2);
  evidenceFocusPoint = mid.clone();
  if (typeof fitDistance !== 'function' || typeof aim !== 'function') return pick.state;
  const r = Math.max(radius || 0.001, 0.001);
  const target = center.clone().lerp(mid, 0.22);
  const dist = fitDistance(camera, r * 1.2, r * 2.6);
  const dir = new THREE.Vector3(0.42, 0.16, 1);
  camera.up.set(0, 1, 0);
  aim(camera, controls, target, dist, dir);
  return pick.state;
}

function showPoseCandidate(st) {
  const vp = $('viewport');
  if (!vp) return;
  let hud = $('evidenceLocateHud');
  if (!hud) {
    hud = document.createElement('div');
    hud.id = 'evidenceLocateHud';
    hud.setAttribute('role', 'status');
    vp.append(hud);
  }
  hud.hidden = !(st && st.candidate_found);
  hud.className = 'evidence-locate-hud warn';
  if (!st || !st.candidate_found) { hud.textContent = ''; return; }
  const yes = v => (v === true ? '✓' : (v === false ? '✗' : '未知'));
  const states = st.localization || {overall: 'CANDIDATE', bone: st.focus_state || 'unavailable',
    mesh: st.mesh_state || 'unavailable', reasons: []};
  const focusText = states.bone === 'exact' ? 'EXACT（已找到目标骨骼边）'
    : states.bone === 'fallback' ? 'FALLBACK（仅聚焦其他边，未找到目标骨骼边）'
    : 'UNAVAILABLE（无可用骨骼几何）';
  const meshText = states.mesh === 'exact'
    ? `EXACT（${st.mesh_highlight?.mesh_id || '目标网格'} · ${st.mesh_highlight?.faces || 0} 面 / ${st.mesh_highlight?.vertices || 0} 顶点已高亮）`
    : states.mesh === 'candidate' ? `CANDIDATE（${st.mesh_reason || '网格身份未完整核验'}）`
    : `UNAVAILABLE（${st.mesh_reason === 'target_missing' ? '证据未提供网格级 target，不按 part 名称猜测' : (st.mesh_reason || '无网格级定位')}）`;
  const overallText = states.overall === 'EXACT' ? 'EXACT（同版、同部件、精确定位）'
    : states.overall === 'CANDIDATE' ? 'CANDIDATE（候选姿态，尚未证明与原报告同版）'
    : 'UNAVAILABLE（无法可靠定位）';
  const verText = st.version_match === false ? '✗ 与当前登记不一致'
    : st.version_match === true ? '✓ 与当前登记一致'
    : `未知（${st.version_reason || '缺少同类型登记文件'}）`;
  const geoText = st.geo_match === false ? `✗ 与当前不一致（证据 ${st.geo_hash}）`
    : st.geo_match === true ? `✓ ${st.geo_hash}`
    : st.geo_hash ? `${st.geo_hash}（当前未登记，无法比对）` : '未知（证据未绑定）';
  const sameVersion = states.overall === 'EXACT';
  hud.textContent = `${sameVersion ? '定位姿态' : '候选姿态'}：${st.bone} ${st.deg ?? '—'}° · 姿态 #${st.candidate_pose}（${sameVersion ? '同版报告定位' : '非同版定位'}）\n`
    + `定位状态：${overallText}\n`
    + `骨骼定位：${focusText}\n`
    + `网格定位：${meshText}\n`
    + `资产目录：${yes(st.asset_match)} · 文件 SHA256（${st.version_kind || '?'}）：${verText} · 几何指纹：${geoText}`;
}

async function locatePoseEvidence(ev, row) {
  clearPoseCandidate();
  const asset = curAsset, outfit = curOutfit, tab = curTab, intent = _poseLocateSeq;
  const current = () => intent === _poseLocateSeq && asset === curAsset && outfit === curOutfit && tab === curTab;
  const id = evidenceIdentity(ev, {
    assetDir: asset?.dir, assetId: asset?.asset_id,
    versions: {blend: asset?.files?.blend?.freeze_sha || '', glb: asset?.files?.glb?.freeze_sha || ''},
    geoHash: asset?.geo_hash || '',
  });
  const locate = {ok: false, matched: false, candidate_found: false, part: row?.part, bone: row?.bone,
    deg: row?.deg, asset_match: id.sameAsset, version_match: id.versionMatch, version_kind: id.kind || '',
    version_reason: id.versionReason || '', source_file: id.sourceFile || '', source_sha: id.sourceSha || '',
    geo_hash: id.geoHash || '', geo_match: id.geoMatch, matched_pose: -1, candidate_pose: -1,
    focus: false, focus_state: 'unavailable', overall_state: 'UNAVAILABLE', bone_state: 'unavailable',
    mesh_state: 'unavailable', mesh_reason: '', mesh_highlight: null,
    asset: asset?.dir, version_checked: id.versionMatch !== null};
  const refuse = (reason, text) => {
    locate.reason = reason;
    if (current()) { evidenceLocateState = locate; toast(text); }
    return locate;
  };
  if (!id.ok || !row) return refuse('unverified_identity', id.sameAsset === false ? '证据不属于当前资产，未跳转'
    : id.versionMatch === false ? '证据与当前登记源件版本不一致，未跳转'
    : id.geoMatch === false ? '证据与当前资产几何指纹不一致，未跳转'
    : '资产或登记源件身份未核对，未跳转；可继续阅读报告');
  const hit = matchAssetDefect(asset, 'defect_').meta;
  const owns = meta => meta?.asset === asset.dir && (!outfit || !meta.outfit || meta.outfit === outfit);
  const meta = (metas || []).find(m => m.file === DATA);
  const ownLoaded = !!DATA && owns(meta) && !D.load_error && (D.poses || []).length > 0;
  if (!ownLoaded && !owns(hit)) return refuse('no_owned_report', '当前资产无匹配的形变读数，未跳转');
  let index = -1;
  const accept = doc => {
    if (!doc || doc.load_error || (outfit && doc.outfit && doc.outfit !== outfit)) return false;
    index = matchEvidencePose(doc.poses, row);
    return index >= 0;
  };
  const ok = ownLoaded ? accept(D) : await switchData(hit.file, {preview: {current, accept}});
  if (!current()) return refuse('stale_intent', '');
  if (!ok) return refuse('candidate_unavailable', '未找到唯一同骨同号姿态，或读数不可用；未跳转');
  showPane('defect');
  setDefectTab('3d');
  selectPose(index);
  locate.candidate_found = true;
  locate.candidate_pose = index;
  locate.focus_state = focusEvidencePose(D.poses[index], row.bone);
  locate.focus = locate.focus_state === 'exact';
  const meshCheck = typeof validateMeshTarget === 'function'
    ? validateMeshTarget(row.target, D) : {state: 'unavailable', reason: 'validator_missing'};
  const sameReport = typeof verifySameReport === 'function'
    ? verifySameReport({evidence: ev, row, defect: D})
    : {verified: false, reasons: ['same_report_verifier_missing']};
  const states = typeof localizationStates === 'function'
    ? localizationStates({candidateFound: true, focusState: locate.focus_state, meshCheck,
        identity: {sameAsset: id.sameAsset, versionMatch: id.versionMatch},
        sameReportVerified: sameReport.verified === true})
    : {overall: 'CANDIDATE', bone: locate.focus_state, mesh: meshCheck.state, reasons: []};
  locate.same_report_verified = sameReport.verified === true;
  locate.same_report_reasons = sameReport.reasons || [];
  locate.same_report_binding = sameReport.binding || '';
  locate.localization = states;
  locate.overall_state = states.overall;
  locate.bone_state = states.bone;
  locate.mesh_state = states.mesh;
  locate.mesh_reason = meshCheck.reason || '';
  locate.mesh_highlight = states.mesh === 'exact' && typeof highlightEvidenceMeshTarget === 'function'
    ? highlightEvidenceMeshTarget(meshCheck) : null;
  evidenceLocateState = locate;
  showPoseCandidate(locate);
  toast(states.overall === 'EXACT' ? '已打开同版报告定位（源 SHA / 网格范围 / 三角序 / 骨骼与目标面均已核验）' : '已打开候选姿态，未核验与原报告同版或同部件');
  return locate;
}

/* 开关只注册一次；闭包读最新绑定，换数据不用重挂。 */
$('tMesh').onchange = e => { if (mesh) mesh.visible = e.target.checked; };
document.querySelectorAll('input[name="dmode"]').forEach(r => r.onchange = () => setDMode(r.value));
$('tWire').onchange = e => { if (wire) wire.visible = e.target.checked; };
$('tDef').onchange = () => { if (defLines) defLines.visible = $('tDef').checked; renderDefLegend(); };
$('tSeam').onchange = () => { const on = $('tSeam').checked;
  if (seamLines) seamLines.visible = on; if (seamPoints) seamPoints.visible = on;   // 接缝图层开关同时管同壳线与跨件点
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
if ($('tTwoSided')) $('tTwoSided').onchange = e => { applyTwoSided(e.target.checked); try { emitState(); } catch (_) {} };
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
  if (vMode === 'edge' && js.defect_edges) {
    // 与单版「缺陷边」一致：灰模 + 只画缺陷边；四格也走同一判据。
    sc.add(new THREE.Mesh(g, twoSidedNormals(new THREE.MeshStandardMaterial({
      color: 0x9aa3ad, roughness: .85, metalness: 0, flatShading: true, side: THREE.DoubleSide }))));
    const h = g.boundingBox ? (g.boundingBox.getSize(new THREE.Vector3()).y || 1) : 1;
    const rad = h * 0.006;
    if (js.defect_edges.nm?.length) sc.add(makeDefectTube(g, js.defect_edges.nm, 0xe5484d, rad));
    if (js.defect_edges.flip?.length) sc.add(makeDefectTube(g, js.defect_edges.flip, 0xff4fd8, rad * .8));
    return sc;
  }
  const col = new Float32Array(n * 3);
  const ok = new THREE.Color(0x3a5c46), bad = new THREE.Color(SUS_COLOR);
  for (let i = 0; i < n; i++) {
    const cc = js.suspect?.[i] ? bad : ok;
    col[i * 3] = cc.r; col[i * 3 + 1] = cc.g; col[i * 3 + 2] = cc.b;
  }
  g.setAttribute('color', new THREE.BufferAttribute(col, 3));
  sc.add(new THREE.Mesh(g, twoSidedNormals(new THREE.MeshStandardMaterial({
    vertexColors: true, roughness: .85, metalness: 0, flatShading: true, side: THREE.DoubleSide }))));
  return sc;
}
function exitQuad() {
  ++_quadSeq;
  $('quadBtn').disabled = _vGateState.quad === false;
  if (!quadOn) return;
  quadOn = false;
  $('viewport').classList.remove('quad-on');
  $('v3dSummary').innerHTML = quadMeta.length ? '已退出对比。点「3D」tab 看单版。' : '—';
  const rb = resBadge(D?.resolution);            // 单版分辨率行随单版视图回来
  $('vResTag').style.display = rb.hidden ? 'none' : '';
  $('vResTag').innerHTML = rb.html;
  disposeQuad();
  if (renderer) renderer.setScissorTest(false);
  requestAnimationFrame(resize);
}
async function toggleQuad() {
  if (quadOn) return exitQuad();
  const dir = curAsset?.dir;
  if (!dir) return toast('先在顶栏选资产');
  const seq = ++_quadSeq, outfit = curOutfit, generation = curGen;
  const active = () => seq === _quadSeq && curTab === 'variant' && vTab === 'quad'
    && dir === curAsset?.dir && outfit === curOutfit && generation === curGen;
  const pm = await partmap(dir);
  if (!active()) return;
  const gen = (curAsset?.generations || []).find(g => g.name === curGen);
  const { playable } = variantPool(pm, gen?.dir);
  const vs = playable.slice(0, 4);
  if (playable.length > 4) toast(`登记 ${playable.length} 版，同框取前 4 版；其余在「概览」逐版看`);   // 静默丢第 5 版→明说
  // 门控失败时如果当前还停在「多模同框」，不能把用户干留在空 2×2：
  // 落到单版 3D（再由 setVariantTab 的门控决定是否能进），并保留 toast 说明原因。
  const leaveQuadTo3D = () => { if (vTab === 'quad') setVariantTab('3d'); };
  if (_vGateState.quad === false) {
    toast('当前生成源不足 2 版，无法多模同框');
    leaveQuadTo3D();
    return;
  }
  if (!vs.length) {
    toast('没有已登记的白模变体（先跑 variant_scan）');
    leaveQuadTo3D();
    return;
  }
  $('quadBtn').disabled = true;
  toast(`正在加载 ${vs.length} 版白模…`);
  try {
    const jsons = await Promise.all(vs.map(v => {
      const url = `/api/obj-three?dir=${encodeURIComponent(dir)}&obj=${encodeURIComponent(v.name)}`;
      return cachedJson('objthree', url, url);   // 取不到给 null：makeQuadScene 自己有「无读数就空场景」的分支
    }));
    // 共享缓存请求可能在换页之后才完成，旧任务不能再接管视口。
    if (!active()) return;
    disposeQuad();
    jsons.forEach((j, i) => { quadScenes.push(makeQuadScene(j, vs[i])); quadMeta.push(vs[i]); });
    $('quadLabels').innerHTML = vs.map(v => `<div class="qlabel">${esc(stemOf(v.name))}
      <small>连通块 ${v.n_parts ?? '—'} · 可疑 ${v.n_suspect ?? 0} · ${(v.verts ?? 0).toLocaleString()}v</small></div>`).join('');
    camera.position.set(2.2, .55, 3.0); controls.target.set(0, 0, 0); controls.update();
    quadOn = true;
    borrow3DToVariant();
    $('viewport').classList.add('quad-on');
    $('vResTag').style.display = 'none';         // 单版分辨率行不属于四版对比，退出时恢复
    $('v3dSummary').innerHTML = `<b style="color:var(--tx)">多模同框</b><br>${vs.length} 版并排 · 同步转/缩<br>
      <span style="color:var(--dim)">每版独立归一化取景；${vMode === 'edge' ? '灰模 + 红/品红缺陷边（与单版同口径）' : '颜色 = part_peek suspect（不新算指标）'}；分辨率/面数判词只随单版看，点「3D」回单版。</span>`;
    requestAnimationFrame(resize);
    toast(`${vs.length} 版已同框，拖动任一模型同步旋转`);
  } catch (e) {
    if (!active()) return;
    vlog('quad', false, String(e));
    toast('多模同框失败：' + String(e).slice(0, 60));
  } finally { if (seq === _quadSeq) $('quadBtn').disabled = _vGateState.quad === false; }  // 恢复门控态，别把能力禁用抹掉
}


/* window.__V 是给脚本和测试的结构化出口，别删。 */
function snapshot() {
  const ownership = dataOwnership();
  return {
    ready: !!window.__viewerReady,
    three_rev: String(THREE.REVISION || '?'),
    asset: curAsset ? curAsset.dir : null,
    asset_status: curAsset ? curAsset.status : null,
    outfit: curOutfit || null,
    data_outfit: ownership.outfit,
    data_cross_outfit: ownership.crossOutfit,
    gen: curGen || null,
    tab: curTab,
    vtab: curTab === 'variant' ? vTab : null,
    utab: curTab === 'uv' ? pageTabs.active() : null,
    dtab: curTab === 'defect' ? dTab : null,
    vmode: curTab === 'variant' && vTab === '3d' ? vMode : null,
    dmode: curTab === 'defect' ? effDMode() : null,
    data: DATA || null,
    data_owner: ownership.owner,
    data_foreign: ownership.foreign,
    caliber: 'diagnostic',
    g2: (window.__G2 && curAsset && window.__G2.asset === curAsset.dir) ? window.__G2 : null,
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
    g1_evidence: D.g1_evidence ? {
      verdict: D.g1_evidence.verdict,
      usable: !!D.g1_finding,
      src_sha: D.g1_evidence.src_sha || null,
      face_count: D.g1_evidence.face_count ?? null,
      faces: D.g1_finding ? D.g1_finding.where.faces : [],
      reason: D.g1_evidence.local_reason || D.g1_evidence.reason || '',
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
    meshVisible: mesh ? !!mesh.visible : null,
    edgeVisible: edgeLines ? !!edgeLines.visible : null,
    data: DATA, verts: D.n_verts || 0, gate,
  }),
  sampleDef: () => current.filter(r => r.type === 'deform').slice(0, 3)
    .map(r => ({ a: r.a, b: r.b, mm: r.mm,
      pa: [...pos.slice(r.a * 3, r.a * 3 + 3)], pb: [...pos.slice(r.b * 3, r.b * 3 + 3)] })),
  switchData,
  renderCalls: () => (renderer ? renderer.info.render.calls : 0),
  gpuInfo: () => (renderer ? {calls: renderer.info.render.calls, triangles: renderer.info.render.triangles,
    geometries: renderer.info.memory.geometries, textures: renderer.info.memory.textures} : null),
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
  // P1 高亮的脚本出口：给契约测试与自动化用，不暴露内部对象
  highlight: (f) => {
    toggleFindingHighlight(f);
    const t = $('hlTrace');
    return { hidden: !!t?.hidden, text: t?.textContent || '', points: hlPts ? hlPts.geometry.attributes.position.count : 0 };
  },
  clearHighlight: () => { clearFindingHighlight(); return { hidden: !!$('hlTrace')?.hidden }; },
  vcorr: () => ({ glb: D && D.glb, vms: D && D.vertex_mapping_safe, verdict: D && D.vcorr && D.vcorr.verdict, reason: D && D.vcorr && D.vcorr.reason, key: _vcorrKey }),
  g1Evidence: () => (D.g1_evidence ? {
    verdict: D.g1_evidence.verdict, usable: !!D.g1_finding,
    src_sha: D.g1_evidence.src_sha || null,
    face_count: D.g1_evidence.face_count ?? null,
    faces: D.g1_finding ? D.g1_finding.where.faces : [],
    reason: D.g1_evidence.local_reason || D.g1_evidence.reason || '',
  } : null),
  g1Highlight: () => {
    if (!hlPts || !hlPts.geometry || !hlPts.geometry.attributes.position) return null;
    return { isMesh: hlPts.isMesh === true, count: hlPts.geometry.attributes.position.count,
      positions: Array.from(hlPts.geometry.attributes.position.array) };
  },
  evidenceLocate: () => (evidenceLocateState ? {...evidenceLocateState} : null),
  stageState: () => ({..._stageState(), render_held: _stageHold !== null,
    preview_visible: _stagePreviewSeq !== null && $('v3dCheapPreview')?.hidden === false,
    preview_url: _stagePreviewUrl}),
  sceneDiag: () => sceneDiag(),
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
function wire3DFold(btnId, hostId, label = '左栏') {
  const btn = $(btnId), host = $(hostId);
  if (!btn || !host) return;
  const apply = fold => {
    host.classList.toggle('d3d-folded', fold);
    btn.textContent = fold ? `展开${label} ⟩` : `收起${label} ⟨`;
    btn.setAttribute('aria-pressed', String(fold));
  };
  btn.onclick = () => apply(!host.classList.contains('d3d-folded'));
  apply(false);
}
wire3DFold('dFoldBtn', 'dViewStage');
wire3DFold('vFoldBtn', 'v3dHost', '诊断');
function wireWorkbenchRail({ dockId, toggleId, bodyId, panelBtnId, modeName, layersBtnId }) {
  const dock = $(dockId), btn = $(toggleId);
  if (!dock || !btn) return;
  const body = $(bodyId);
  const apply = open => {
    dock.classList.toggle('open', open);
    btn.setAttribute('aria-expanded', String(open));
    btn.setAttribute('aria-label', open ? '收起工具轨' : '展开工具轨');
    btn.title = open ? '收起工具轨' : '展开工具轨';
    btn.textContent = open ? '›' : '‹';
    if (body) {
      body.inert = !open;
      body.setAttribute('aria-hidden', String(!open));
    }
    requestAnimationFrame(resize);
  };
  btn.onclick = () => apply(!dock.classList.contains('open'));
  dock.querySelectorAll('[data-rail-action]').forEach(actionBtn => {
    actionBtn.onclick = () => {
      const action = actionBtn.dataset.railAction;
      if (action === 'panel') {
        $(panelBtnId)?.click();
        requestAnimationFrame(resize);
        return;
      }
      apply(true);
      if (action === 'mode') {
        const modes = dock.querySelectorAll(`input[name="${modeName}"]`);
        ([...modes].find(m => m.checked) || modes[0])?.focus();
        return;
      }
      const layerBtn = $(layersBtnId);
      const layerBody = layerBtn?.getAttribute('aria-controls') ? $(layerBtn.getAttribute('aria-controls')) : null;
      if (layerBody?.hidden) layerBtn?.click();
      const section = [...dock.querySelectorAll('details')].find(d => {
        const title = d.querySelector('summary')?.textContent || '';
        return action === 'legend' ? title.includes('图例') : (title.includes('显示') || title.includes('图层'));
      });
      if (section) {
        section.open = true;
        section.scrollIntoView({ block: 'nearest' });
        section.querySelector('summary')?.focus();
      } else {
        layerBtn?.focus();
      }
    };
  });
  dock.addEventListener('keydown', e => {
    if (e.key === 'Escape' && dock.classList.contains('open')) {
      e.stopPropagation();
      apply(false);
      btn.focus();
    }
  });
  apply(false);
}
wireWorkbenchRail({ dockId: 'dDock', toggleId: 'dRailToggle', bodyId: 'dRailBody',
  panelBtnId: 'dFoldBtn', modeName: 'dmode', layersBtnId: 'dDockBtn' });
wireWorkbenchRail({ dockId: 'vDock', toggleId: 'vRailToggle', bodyId: 'vRailBody',
  panelBtnId: 'vFoldBtn', modeName: 'vMode', layersBtnId: 'vDockBtn' });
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
