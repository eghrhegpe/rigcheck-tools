// defect_viewer 主模块——从 index.html 内联抽出（2026-11-29，docs/105b：内联语法错误=整页假死无报错）
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

let q = new URLSearchParams(location.search);   // syncUrl() 会随就地换数据/切资产重建（R13-F7）
const $ = id => document.getElementById(id);
// 文本一律过 esc() 再进 innerHTML（R13-F9）：资产名/文件名/探针原文里出现引号或尖括号时，
// 拼串版本会静默截断 DOM 或把文本当标签吃掉。
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
// 数据时点：读数/缓存的拉取时刻统一格式化，别让用户猜「这是刚跑的还是早上的」
// 用本地时间（toISOString 是 UTC，和 status 的 +08:00 差八小时，看着像昨天的数）
const when = t => {
  if (!t) return '—';
  const d = new Date(t * 1000), p = n => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
};

// status 提前并行拉：gate 要认「当前资产指针件」的阈值，不能等到页面后半段（R13-F4）
const _statP = fetch('/api/status').then(r => r.ok ? r.json() : null).catch(() => null);

// DATA 容错：404/坏 json 不再白屏——降级为空数据 + 在缺陷页 stats 里写明
// R13-F3：默认值不再硬编码某件 defect 读数（原先写死 congyu_textured = 旧线件），
// 没选数据源就老老实实空着，避免把别人的数字当本件判读。
// R13-F7：DATA / D / gate 由 const 改成可重赋——换读数走 switchData() 就地重建数据层，
// 不再 `location.search = ...` 把整个页面（含 THREE 场景与数 MB json）重载一遍。
let DATA = q.get('data') || '';

// 非 defect 导出（体检/轮廓对照等 B 层读数）没有网格键，全补缺省——后面 geometry 代码才不会炸
function normalizeD(d) {
  d.poses = d.poses || [];            // 缺 poses 键的旧/坏数据归一化，防 TypeError 白屏
  for (const k of ['positions', 'triangles', 'edges', 'uvs', 'severity', 'components', 'textures']) {
    if (d[k] == null) d[k] = [];
  }
  return d;
}
const emptyD = () => normalizeD({ poses: [], positions: [], triangles: [], edges: [],
  severity: [], components: [], textures: [], seam_pairs_total: 0, gate_mm: null });

let D = emptyD(), gate = 9, gateSrc = '缺省';

async function loadJson(url) {
  if (!url) {
    D = Object.assign(emptyD(), { no_source: true });
    $('stats').textContent = '未选数据源：到「数据源」页挑一件 defect 读数，或从资产卡点「缺陷定位」。';
    return;
  }
  $('stats').textContent = '正在加载数据…（defect json 可达数 MB）';
  try {
    const r = await fetch(url);
    if (!r.ok) throw new Error('HTTP ' + r.status);
    D = normalizeD(await r.json());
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
// mm/gate 四档色阶（与热力条同语义），文字侧/数据源卡共用
const sevCss = mm => mm == null ? 'var(--dim)'
  : mm < gate*2 ? '#ffd23f' : mm < gate*4 ? '#ff8c42' : mm < gate*8 ? '#e5484d' : '#ff7bd5';
// datasources 与 DATA 并行拉（原先串行多等一次 RTT）
const _metasP = fetch('/api/datasources').then(r => r.ok ? r.json() : null).catch(() => null);
let metas = await _metasP;
const apiOK = metas !== null;

/* ---------- 编排 2.0（142/E4：rail=阶段轴 + 置灰 + 台账子页；A+B 骨架沿用） ---------- */
let curAsset = null, curNext = '', curTab = 'overview', ledSec = 'assets';
const PANESET = ['overview', 'refimg', 'variant', 'part', 'defect', 'anim', 'uv', 'ledger'];
const PAGE_META = {
  overview: ['资产工作台', '当前资产', '先看资产现状、关键读数与下一步，再进入具体阶段检查。'],
  refimg: ['S0 · 素材', '参考图与输入素材', '检查原始立绘、四视图、手办图与线稿是否齐全，并确认权威登记。'],
  variant: ['S1 · 变体', '白模变体', '全量保留生成端变体，逐件登记并比较拓扑、焊接健康与设计差异。'],
  part: ['S1–S2 · 分件', '分件预期', '按部件查看高度带、拓扑健康与可疑标记，为绑骨路线提供依据。'],
  defect: ['S2–S3 · 形变', '缺陷定位', '在 3D 快照上查看单骨形变超线边、接缝错位与主导骨归因。'],
  anim: ['S4 · 动作', '动作验收', '查看动画段、逐帧最坏形变与超线边，并进入 3D 复核撕裂位置。'],
  uv: ['S5 · 贴图', '贴图与 UV', '检查 UV 岛数、texel 密度、贴图尺寸与 UV 预览。'],
  ledger: ['数据 · 台账', '资产与读数台账', '查看全库状态、进门分析、数据来源与验收口径。'],
};
function showPane(k) {
  curTab = k;
  document.querySelectorAll('#rail button[data-tab]').forEach(x => x.classList.toggle('active', x.dataset.tab === k));
  for (const p of PANESET) {
    const el = $('pane-' + p);
    if (el) el.style.display = (p === k) ? (p === 'ledger' ? 'flex' : (p === 'defect' ? 'flex' : 'block')) : 'none';
  }
  renderPageHeader();
  renderInspector();
  if (k === 'defect') requestAnimationFrame(resize);
}
function renderPageHeader() {
  const meta = PAGE_META[curTab] || PAGE_META.overview;
  $('pageEyebrow').textContent = meta[0];
  $('pageTitle').textContent = meta[1];
  $('pageDesc').textContent = curAsset ? `${curAsset.dir} · ${meta[2]}` : meta[2];
  const labels = {
    overview: curAsset ? (matchAssetDefect(curAsset, 'defect_').meta ? '进入缺陷定位' : '查看参考图') : '打开资产库',
    refimg: '打开资产库', variant: '打开资产库', part: '打开资产库',
    defect: '选择数据源', anim: '查看动作缺陷', uv: '查看数据源', ledger: '刷新状态',
  };
  $('pageAction').textContent = labels[curTab] || '打开资产库';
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
  if (a.art) return `<img src="${a.art}" alt="${esc(a.dir)}" onerror="this.style.display='none'">`;
  const tok = (a.asset_id || '').split('_')[0];
  const shot = (stat?.shots_dirs || []).find(s => s.includes(tok) || s.includes((a.dir || '').split('-').pop()));
  return shot ? `<img src="/_rigcheck/reports/${shot}/${shot.replace(/^shots_/, '')}_grid.png" alt="${esc(a.dir)}" onerror="this.style.display='none'">` : '';
}
function statusClass(st) {
  st = (st || '').toUpperCase();
  if (st === 'PASS') return 'pass';
  if (st === 'PASS_WITH_LIMITS' || st === 'MISSING') return 'warn';
  if (st === 'BLOCKED' || st === 'FAIL') return 'fail';
  return '';
}
function statusLabel(st) {
  return ({PASS:'通过',PASS_WITH_LIMITS:'超标带限制',BLOCKED:'阻断',FAIL:'失败',MISSING:'缺文件'})[(st || '').toUpperCase()] || st || '未知';
}
function updateAssetStatus() {
  const el = $('assetStatus');
  el.className = 'status-badge ' + (curAsset ? statusClass(curAsset.status) : '');
  el.textContent = curAsset ? `${statusLabel(curAsset.status)} · S${curAsset.pointer ?? '—'}` : '未选择资产';
}
function ledTab(sec) {
  ledSec = sec;
  document.querySelectorAll('.ltabs button').forEach(b => b.classList.toggle('on', b.dataset.sec === sec));
  document.querySelectorAll('.lsec').forEach(s => s.style.display = (s.id === 'tab-' + sec) ? '' : 'none');
}
document.querySelectorAll('.ltabs button').forEach(b => b.onclick = () => ledTab(b.dataset.sec));

// F8 置灰：页起始阶段 > a.pointer → 灰 + tooltip 给原因与下一步（141 红线⑤显示原因不报错）
const STAGE_MIN = { variant: 1, part: 1, defect: 2, anim: 4, uv: 5 };
// R12-F2：每页给解锁命令，别让用户去底栏猜（底栏是资产级 action，不是本页入口）
const STAGE_CMD = {
  variant: 'python _rigcheck\\run.py status .   # 变体登记见 docs/119 §五',
  part:    'python _rigcheck\\part_peek.py <obj 路逐件登记>',
  defect:  'python _rigcheck\\run.py deliver --asset X --blend x.blend --glb x.glb --out 资产\\asset.json --poses',
  anim:    'python _rigcheck\\anim_defect_export.py <指针 glb> --out reports/defect/<资产>/animdefect_<名>.json',
  uv:      'python _rigcheck\\glb_uv_peek.py <指针 glb> --out reports/uv/<资产>/...',
};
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
      else if (ptr < STAGE_MIN[k]) why = `指针 S${ptr} ＜ S${STAGE_MIN[k]}：本页要 S${STAGE_MIN[k]} 后的读数。解锁：${STAGE_CMD[k] || '先推进阶段指针'}`;
    }
    b.disabled = !!why;
    b.dataset.tip = why ? `⛔ ${k === 'defect' ? '形变' : '此页'}灰：${why}` : _tip0[k];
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
  part: () => renderPart(), anim: () => renderAnim(), uv: () => renderUVPane() };
document.querySelectorAll('#rail button[data-tab]').forEach(b => b.onclick = () => {
  const t = b.dataset.tab;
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
  const _t0 = q.get('tab');
  showPane(_t0 && PANESET.includes(_t0) ? _t0 : 'overview');
}

/* ---------- 参考图页：一个角色的全套输入图，按 Tripo 四框语义归位 ---------- */
const ROLE_LABEL = {
  art: ['原始立绘', '设定基准图。refs.character_art 指向它；overlay 轮廓对照也用它当底'],
  figma: ['手办图', '贴图投影喂图：去描边、部件单色、无杂阴影（教程 405 炼图）'],
  lineart: ['生成线稿', '喂 Tripo 生成网格：clean lineart + flat colors + 浅灰底（教程 107）'],
  front: ['正面', 'Tripo 输入框「前」'],
  left: ['左侧', 'Tripo 输入框「左」（含「侧面」名）'],
  right: ['右侧', 'Tripo 输入框「右」'],
  back: ['背面', 'Tripo 输入框「后」（含「后视图」名）'],
  tpose: ['T 姿', 'T-pose 参考（生成端摆位用，不进四框）'],
};
const REF_ORDER = ['art', 'front', 'left', 'right', 'back', 'figma', 'lineart', 'tpose'];
/* ---------- 前端缓存（R13-F8）：原先四份手写缓存三种失效策略（参考图在晋升时删、
   变体/UV/逐件从不删），⟳ 也不清它们，且页面不露出「看的是缓存还是现值」——
   重跑读数后切回页面仍是旧表。统一成一份带拉取时刻的表，⟳ 整体清空、各页页头显时点。 ---------- */
const _CACHES = {};                                                 // {表名: {键: {at, val}}}
const cacheGet = (n, k) => _CACHES[n]?.[k]?.val;
const cacheSet = (n, k, v) => { (_CACHES[n] ??= {})[k] = { at: Date.now(), val: v }; return v; };
const cacheAge = (n, k) => {
  const t = _CACHES[n]?.[k]?.at;
  return t ? new Date(t).toTimeString().slice(0, 8) : null;
};
const clearCaches = () => { for (const n of Object.keys(_CACHES)) delete _CACHES[n]; };
const cacheDel = (n, k) => { if (_CACHES[n]) delete _CACHES[n][k]; };
// 跨块前向声明（R13-F9）：这些原先挂 window 是为了为内联 onclick 服务，
// 而 index.html 早已没有内联 handler——模块内互相引用不需要全局命名空间。
// 实体在 apiOK 块里赋值（没 /api 时保持空函数，调用点不炸）。
let setAsset = () => {}, gotoDefect = () => {}, openRefImg = () => {}, postPath = () => {};
let refreshStatHook = null;   // 模块级写操作（立绘晋升）回调 apiOK 块里的重渲染
let renderSourcesHook = () => {};   // 同上：renderSources 定义在 if (apiOK) {} 块里，块作用域，模块级 switchData 够不着
let _riOutfit = null;   // 当前选中服装 tab（切资产时复位）
let _riLastDir = null;  // 记录 _riOutfit 所属资产：同资产点 tab 不复位，换资产才回主服装
async function renderRefImg() {
  const dir = curAsset?.dir || $('gasset').value;
  const hdr = t => $('refimgAsset').textContent = t;
  hdr(dir && !dir.startsWith('—') ? dir : '未选资产（顶栏选一个）');
  const grid = $('refimgGrid');
  if (!dir || dir.startsWith('—')) { grid.innerHTML = '<div class="irep">先在顶栏选择资产。</div>'; return; }
  let g = cacheGet('refimgs', dir);
  if (!g) {
    g = await fetch('/api/refimgs?dir=' + encodeURIComponent(dir)).then(r => r.json()).catch(() => null);
    if (g) cacheSet('refimgs', dir, g);
  }
  const age = cacheAge('refimgs', dir);
  if (age) hdr(`${dir} ｜ 参考图读数 @ ${age}`);      // 数据时点上屏，过期一眼可见
  if (!g) { grid.innerHTML = '<div class="irep">⚠ 参考图接口不可达。</div>'; return; }
  if (_riLastDir !== dir) { _riOutfit = null; _riLastDir = dir; }   // 切资产时复位；点 tab（同资产）不复位
  const outfits = Object.keys(g.auth || {});
  // 主服装 = 有原始立绘的那套；单服装存量归「默认」
  const primary = g.primary || outfits[0];
  const active = _riOutfit || primary || outfits[0];
  const a = active ? (g.auth[active] || {}) : {};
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
    const aArr = a[role] || [], gu = g.guess ? (g.guess[role] || []) : [];
    const aHtml = aArr.map(it => item(it, role, false)).join('');
    const gHtml = gu.map(it => item(it, role, true, active)).join('');
    const missing = !aArr.length && !gu.length;
    return `<div class="ref-slot${missing ? ' missing' : ''}">
      <div class="ref-slot-head"><span>${label}</span><span class="${aArr.length ? 'ok' : (gu.length ? 'guess' : '')}">${aArr.length ? `权威 ${aArr.length}` : gu.length ? `推测 ${gu.length}` : '缺失'}</span></div>
      <div class="ref-figures">${aHtml}${gHtml}${missing ? `<div class="ref-empty">${hint}</div>` : ''}</div>
    </div>`;
  };
  const tabs = outfits.length > 1 ?
    `<div class="ref-tabs">
      ${outfits.map(o => {
        const hasArt = ((g.auth[o]||{}).art||[]).length > 0;
        const on = o === active;
        return `<button class="chipbtn${on ? ' on' : ''}" data-outfit-tab="${esc(o)}">
          ${esc(o)}${hasArt ? ' · 主服装' : ''}</button>`;
      }).join('')}
      <span class="hint">服装层（refs.outfits，docs/138）</span></div>` : '';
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
  grid.innerHTML =
    `${tabs}${top}` +
    `<div class="ref-slots">${REF_ORDER.map(slot).join('')}</div>` +
    `<div class="ref-legend">
      权威 = <b style="color:var(--green)">asset.json.refs${g.has_outfits ? '.outfits.&lt;服装&gt;' : ''}</b> · 推测 = <b style="color:#7dd3fc">文件名启发式</b>（点「晋升」登记）·
      ${g.has_asset_json ? '该资产已有 asset.json' : '<span class="warn">该资产无 asset.json（推测图晋升只拷图，需先绑定出库建 asset.json 再落 refs）</span>'}</div>`;
  renderInspector();
  // R13-F9：内联 onclick 拼字符串（服装名/图片路径带撇号即断）换成 data-* + 事件绑定
  grid.querySelectorAll('[data-outfit-tab]').forEach(b => b.onclick = () => {
    _riOutfit = b.dataset.outfitTab; _riLastDir = dir; renderRefImg();
  });
  grid.querySelectorAll('[data-promote]').forEach(b => b.onclick = () =>
    promoteRef(dir, b.dataset.role, b.dataset.promote, b, b.dataset.outfit));
}
const promoteRef = async (dir, role, rel, btn, outfit) => {
  // 推测图晋升：outfit 有 → 拷入 <outfit>/参考图/<固定槽位>/ 写 refs.outfits（docs/138）；无 → 顶层 refs 存量行为
  const out = $('anaout');
  if (out) { out.style.display = 'block'; out.textContent = '登记中：' + rel + (outfit ? ' → ' + dir + '/' + outfit + '/参考图/' : ' → ' + dir + '/参考图/'); }
  const r = await fetch('/api/ref-art', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ dir, role, rel, outfit: outfit || '' }) }).then(x => x.json()).catch(e => ({ error: String(e) }));
  if (out) out.textContent = (r.ok ? '✓ ' : '⚠ ') + (r.note || r.error || r.rel);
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
      .then(r => r.json()).catch(() => ({ error: '接口不可达' }))
      .then(v => { cacheSet('partmap', dir, v); return v; }));
  return cacheGet('partmap', dir);
}
const hdrAge = (id, dir, table, key) => {
  const age = cacheAge(table, key);
  $(id).textContent = dir ? (age ? `${dir} ｜ 读数 @ ${age}` : dir) : '未选资产';
};
const noAsset = (el, id) => { el.innerHTML = `<div class="irep">先在顶栏/抽屉选择资产。</div>`; $(id).textContent = '未选资产'; };

let _vSel = new Set();       // 变体勾选（Δ 表选两版）
let _vFocus = null;          // 当前看逐件摘要的版本
let _vAsset = null;          // 以上两个选择态归属资产：换资产即清
// v3：model_dirs.objs 可能是相对子路径（智能网格/x.obj）——stem 一律取文件名，
// 与读数文件名契约 <件名>_parts.json 同口径（2026-11-30 契约修复）。
const stemOf = n => (n || '').split('/').pop().split('\\').pop().replace(/\.obj$/i, '');
async function renderVariant() {
  const dir = curAsset?.dir;
  if (_vAsset !== dir) { _vSel = new Set(); _vFocus = null; _vAsset = dir; }
  $('variantAsset').textContent = dir || '未选资产';
  const grid = $('variantGrid'), dbox = $('variantDiff');
  if (!dir) return noAsset(grid, 'variantAsset');
  const pm = await partmap(dir);
  hdrAge('variantAsset', dir, 'partmap', dir);
  if (!pm || pm.error) return grid.innerHTML = `<div class="irep">⚠ ${pm?.error || '接口失败'}<br>白模登记：python _rigcheck\\variant_scan.py --asset "${dir}"</div>`;
  const vs = pm.variants || [];
  if (!vs.length) return grid.innerHTML =
    `<div class="guide">该资产没有登记到白模目录（<code>obj原始模型*/</code>）。生成件进门后跑：<br>
     <code>python _rigcheck\\variant_scan.py --asset "${dir}"</code>（119 §五：全保留全登记）</div>`;
  const noBlender = !(stat?.env?.blender);
  grid.innerHTML = vs.map(v => {
    const png = (pm.pngs || []).find(p => stemOf(p.in) === stemOf(v.name));
    const cmd = `blender -b -P _rigcheck/part_color.py -- --in "${v.dir}/${v.name}" --outdir _rigcheck/reports/${dir}_parts --tag ${stemOf(v.name)}_p --meta`;
    const img = png?.pngs?.length
      ? `<img src="${png.dir}${png.pngs[0]}" title="part_color ${png.tag}（${png.total_parts} 件）"
           onerror="this.style.display='none'">`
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
    return `<div class="vcard ${_vFocus === v.name ? 'sel' : ''}" data-n="${v.name}">
      ${img}<div class="nm" title="${v.dir}/${v.name}">${v.name}</div>${bg}
      <label style="display:inline-block; margin-top:4px; color:var(--dim)">
        <input type="checkbox" class="vchk" ${_vSel.has(v.name) ? 'checked' : ''}> 选入Δ对比</label>
    </div>`;
  }).join('') + (noBlender ? `<div class="guide" style="grid-column:1/-1">
    ⚠ <b>Blender 未找到 → 分色图渲不了</b>（数字读数不受影响）。配置三选一：
    ① 环境变量 <code>RIGCHECK_BLENDER</code> 指向 blender.exe；
    ② 把 Blender 目录加进 PATH；
    ③ 装到 <code>C:\\Program Files\\Blender Foundation\\</code> 默认位。
    配好后重启 <code>python _rigcheck\\run.py serve</code> 即生效（AI：查 /api/status 的 env.blender）。</div>` : '');
  grid.querySelectorAll('.vcard').forEach(c => {
    c.onclick = e => {
      if (e.target.classList.contains('vchk')) return;
      const copyA = e.target.closest('.copycmd');
      if (copyA) {
        navigator.clipboard?.writeText(copyA.getAttribute('title') || '');
        toast('渲染命令已复制');
        return;
      }
      const rbtn = e.target.closest('.rendobtn'), rbox = c.querySelector('.vrender');
      if (rbtn || rbox) {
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
            if (r.error) { if (st) st.textContent = '⚠ ' + r.error + (r.hint ? ` ｜ ${r.hint}` : ''); rbox.dataset.busy = ''; return; }
            cacheDel('partmap', dir); renderVariant();
            toast('分色图已出：' + (r.total_parts ?? '?') + ' 视角');
          })
          .catch(err => { if (st) st.textContent = '⚠ 接口失败 ' + err; rbox.dataset.busy = ''; });
        return;
      }
      _vFocus = (_vFocus === c.dataset.n) ? null : c.dataset.n; renderVariant();
    };
    c.querySelector('.vchk').onchange = e => {
      e.target.checked ? _vSel.add(c.dataset.n) : _vSel.delete(c.dataset.n);
      if (_vSel.size > 2) _vSel.delete(c.dataset.n), e.target.checked = false;
      renderVariantDiff(pm, dbox);
    };
  });
  renderVariantDiff(pm, dbox);
  renderInspector();
}
async function renderVariantDiff(pm, dbox) {
  const picks = [..._vSel];
  if (picks.length !== 2) { dbox.innerHTML = picks.length === 1
    ? `<div style="color:var(--dim);font-size:11px">再勾一版即可出 objdiff Δ 表</div>` : ''; return; }
  const [A, B] = picks.map(stemOf);
  const hit = (pm.diffs || []).find(d => {
    const da = stemOf(d.a), db = stemOf(d.b);
    return (da === A && db === B) || (da === B && db === A);
  });
  if (!hit) { dbox.innerHTML = `<div class="guide">这两版没有现成 Δ 读数（组合超出登记范围）。补跑：<br>
    <code>python _rigcheck\\run.py objdiff "&lt;A路径&gt;" "&lt;B路径&gt;" --json _rigcheck\\reports\\part\\${pm.asset}\\_diff_${A}__${B}.json</code></div>`; return; }
  const dd = cacheGet('partjson', hit.file) || await fetch(hit.file).then(r => r.json()).catch(() => null);
  if (!dd) return dbox.innerHTML = '<div class="irep">⚠ Δ JSON 打不开：' + esc(hit.file) + '</div>';
  cacheSet('partjson', hit.file, dd);
  const rows = (dd.metrics || []).map(m =>
    `<tr><td>${m.label}</td><td>${typeof m.a === 'number' ? m.a.toLocaleString() : m.a ?? '—'}</td>
     <td>${typeof m.b === 'number' ? m.b.toLocaleString() : m.b ?? '—'}</td>
     <td style="color:${m.worse ? '#ff8c42' : 'var(--dim)'}">${m.delta > 0 ? '+' : ''}${typeof m.delta === 'number' ? m.delta.toLocaleString() : m.delta ?? ''}</td></tr>`).join('');
  dbox.innerHTML = `<div style="color:#fff; font-size:13px; margin-bottom:4px">
      objdiff Δ：${dd.a} ↔ ${dd.b}
      ${dd.same_topology ? '<span class="bg" style="color:#7bd88f">同拓扑</span>' : ''}
      ${dd.axes_swapped ? '<span class="bg warn">⚠ 轴向互换嫌疑（差 90°，非设计差）</span>' : ''}</div>
    <table class="pt"><tr><th>指标</th><th>A</th><th>B</th><th>Δ(B−A)</th></tr>${rows}</table>
    <div style="color:var(--dim); font-size:11px; margin-top:4px">
      尺寸 A ${dd.size_m_a?.join('×')}m ｜ B ${dd.size_m_b?.join('×')}m ｜ Δ 仅呈现，判优看 119 §五（设计级比件清单，拓扑级比焊接健康）</div>`;
}

async function renderPart() {
  const dir = curAsset?.dir;
  $('partAsset').textContent = dir || '未选资产';
  const pick = $('partPick'), body = $('partBody');
  if (!dir) return noAsset(body, 'partAsset');
  const pm = await partmap(dir);
  hdrAge('partAsset', dir, 'partmap', dir);
  const vs = (pm?.variants || []).filter(v => v.registered && !v.broken);
  if (!vs.length) return body.innerHTML =
    `<div class="guide">无已登记的逐件读数。先在「变体」页确认白模进门，再跑
     <code>python _rigcheck\\variant_scan.py --asset "${dir}"</code></div>`;
  if (!_vFocus || !vs.some(v => v.name === _vFocus)) _vFocus = vs[0].name;
  pick.innerHTML = vs.map(v => `<button class="chipbtn${v.name === _vFocus ? ' on' : ''}" data-n="${esc(v.name)}">
    ${esc(v.name)}${v.n_suspect ? ` <span class="warn">⚠${v.n_suspect}</span>` : ''}</button>`).join('');
  pick.querySelectorAll('.pbtn').forEach(b => b.onclick = () => { _vFocus = b.dataset.n; renderPart(); });
  const v = vs.find(x => x.name === _vFocus);
  const full = cacheGet('partjson', v.json) || await fetch(v.json).then(r => r.json()).catch(() => null);
  if (!full) return body.innerHTML = '<div class="irep">⚠ parts JSON 打不开：' + esc(v.json) + '</div>';
  cacheSet('partjson', v.json, full);
  const BAND = b => b >= .85 ? '头/顶' : b >= .70 ? '颈/肩' : b >= .45 ? '胸/腰' : b >= .20 ? '腿/臀' : '脚';
  const png = (pm.pngs || []).find(p => p.in && p.in.replace(/\.obj$/i, '') === v.name.replace(/\.obj$/i, ''));
  const rows = (full.parts || []).map((p, i) =>
    `<tr><td>#${i}</td><td>${p.verts.toLocaleString()}</td><td>${p.faces.toLocaleString()}</td>
     <td>${p.boundary_edges}</td><td>${p.nonmanifold_edges}</td><td>${p.flip_edges}</td>
     <td>${p.y_band} ${BAND(p.y_band)}</td>
     <td style="text-align:left;color:${p.suspect ? '#ffb347' : '#7bd88f'}">${p.suspect || '✓'}</td></tr>`).join('');
  body.innerHTML = `
    <div style="color:var(--dim); font-size:11px; margin-bottom:6px">
      ${v.name} ｜ v=${full.verts.toLocaleString()} f=${full.faces.toLocaleString()} ｜ 焊 0.1mm 后 ${full.raw_components} 块 ｜ 件按顶点数降序（top ${full.parts.length}）</div>
    <div style="display:flex; gap:12px; flex-wrap:wrap; align-items:flex-start">
      <div style="flex:2; min-width:420px; max-height:420px; overflow-y:auto; background:var(--panel);
        border:1px solid var(--line); border-radius:6px; padding:6px 10px">
        <table class="pt"><tr><th>件</th><th>顶点</th><th>面</th><th>边界</th><th>非流形</th><th>绕向</th><th>高度带</th><th style="text-align:left">标记</th></tr>${rows}</table>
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
          跨多骨域的件整件绑死必撕裂。</div>
        <button class="taskcard" style="width:100%; margin-top:6px; background:#2b3948; color:#9fc0e8;
          border:1px solid #3a4656; border-radius:4px; padding:4px 0; cursor:pointer; font-size:11px">📋 复制绑骨任务卡</button>
        <div id="taskPreview" style="font:10px/1.5 Consolas,monospace; color:var(--dim); white-space:pre-wrap;
          background:#0e1116; border:1px solid var(--line); border-radius:4px; padding:6px; margin-top:4px; display:none"></div>
      </div>
    </div>`;
  const card = () => [
    `# 绑骨任务卡 — ${dir} / ${v.name}`,
    `白模：${v.dir}\\${v.name}`,
    `逐件：${full.parts.length} 件（焊后 ${full.raw_components} 块，v=${full.verts} f=${full.faces}）`,
    ...(full.parts || []).filter(p => p.suspect)
      .map((p, i) => `⚠ 件#${i} ${p.verts}v @高度带${p.y_band}：${p.suspect}`),
    `路线：件边界对齐单骨→整件权重1.0；跨关节长壳→heat+吸附（119 §四）`,
    `绑前预检：python _rigcheck\\run.py rigfit "${dir}\\${v.dir}\\${v.name}"`,
  ].join('\n');
  const tp = body.querySelector('#taskPreview');
  body.querySelector('.taskcard').onclick = async () => {
    const t = card(); tp.textContent = t; tp.style.display = 'block';
    try { await navigator.clipboard.writeText(t); toast('绑骨任务卡已复制'); } catch {}
  };
  renderInspector();
}

async function renderAnim() {
  const dir = curAsset?.dir, a = curAsset;
  const body = $('animBody');
  if (!dir) return noAsset(body, 'animAsset');
  const anim = a?.anim_summary || {};
  const keys = Object.keys(anim);
  const hit = matchAssetDefect(a, 'animdefect_');   // 只认同本资产的逐帧读数（R13-F3）
  const ads = hit.meta ? [hit.meta] : [];
  // gate 单源（R13-F4）：本页倍数用「本资产指针件」的阈值，不用当前 json 的 gate
  const agate = a?.gate_mm || gate;
  $('animAsset').textContent = `${dir} · gate ${agate ?? '—'}mm（${a?.gate_mm ? '指针件 身高×0.9%' : '缺省'}）｜ ${matchNote(hit.how, '动作逐帧')}`;
  body.innerHTML =
    (keys.length ? `<table class="pt" style="max-width:560px"><tr><th>动作段</th><th>帧</th><th>最坏 mm</th><th>最坏帧</th><th>vs gate</th></tr>
      ${keys.map(k => `<tr><td>${esc(k)}</td><td>${anim[k].frames ?? '—'}</td>
        <td style="color:${sevCss(anim[k].max_mm)}">${anim[k].max_mm}</td>
        <td>${esc(anim[k].worst_frame ?? '—')}</td>
        <td>${agate ? (anim[k].max_mm / agate).toFixed(1) + '×' : '—'}</td></tr>`).join('')}</table>
      <div style="color:var(--dim); font-size:11px; margin-top:4px">gate = ${agate}mm（${a?.gate_mm ? '本资产指针件 身高×0.9%，status_scan 从探针带出' : '缺省——本件无 deform 探针读数'}）；段数按指针 asset.json 现读——003 §S4 同规则</div>`
      : `<div class="guide">该资产 ${a?.files?.glb?.exists ? '尚无 anim_probe 读数' : '还没有指针 GLB'}。
         ${a?.files?.glb?.exists ? '' : '先走 S2 绑定出库：'}<code>python _rigcheck\\run.py deliver --asset … --poses</code><br>
         出库后动画验收：<code>blender -b --python _rigcheck\\anim_probe.py</code>（打 FK 键前先设 IK_FK=1.0，死路表）</div>`) +
    (ads.length ? `<div style="margin-top:10px">${ads.map(m =>
      `<button class="adb chipbtn" data-f="${esc(m.file)}">
        ◇ ${esc(m.name)}（${m.poses || '?'}帧 · 最坏 <b style="color:${sevCss(m.sev_max)}">${m.sev_max ?? '?'}</b>mm · ${m.kb}KB）</button>`).join('')}
      <div style="color:var(--dim); font-size:11px">${esc(matchNote(hit.how, '动作逐帧'))} · 点开 = 载入「形变」页逐帧 3D 看撕裂位置与骨归因（506）</div></div>`
      : `<div style="color:var(--dim); font-size:11px; margin-top:8px">${esc(matchNote(hit.how, '动作逐帧'))}。要 3D 复核撕裂：
        台账→进门分析→「出动作 defect 数据」。</div>`);
  body.querySelectorAll('.adb').forEach(b => b.onclick = () => gotoDefect(b.dataset.f, dir));
  renderInspector();
}

async function renderUVPane() {
  const dir = curAsset?.dir;
  $('uvAsset').textContent = dir || '未选资产';
  const body = $('uvBody');
  if (!dir) return noAsset(body, 'uvAsset');
  if (!cacheGet('uv', dir)) cacheSet('uv', dir, fetch('/api/uv?dir=' + encodeURIComponent(dir))
    .then(r => r.json()).catch(() => ({ error: '接口不可达' }))
    .then(v => { cacheSet('uv', dir, v); return v; }));
  const uv = await cacheGet('uv', dir);
  hdrAge('uvAsset', dir, 'uv', dir);
  const rs = uv.reports || [];
  const isPow2 = s => { const w = +(s || 0).split('x')[0]; return w > 0 && (w & (w - 1)) === 0; };
  body.innerHTML = (uv.error ? `<div class="irep">⚠ ${uv.error}</div>` : '') +
    (rs.length ? `<table class="pt" style="max-width:980px"><tr>
      <th>GLB</th><th>vt</th><th>UV岛</th><th>texel中位</th><th>最糊岛</th><th>&lt;500岛</th><th>贴图</th><th>2的幂</th><th style="text-align:left">判词</th></tr>
      ${rs.map(r => `<tr><td><a href="${r.file?.startsWith('/') ? r.file : '/_rigcheck/reports/uv/' + encodeURIComponent(dir) + '/' + (r.file || '').replace(/\.glb$/i, '') + '_uv.json'}" target="_blank" style="color:#9fc0e8">${r.file || '?'}</a></td>
        <td>${(r.vt ?? 0).toLocaleString()}</td>
        <td style="color:${(r.uv_islands ?? 0) > 200 ? '#ffb347' : '#7bd88f'}">${r.uv_islands ?? '—'}</td>
        <td>${r.texel_density_px_per_m?.median ?? '—'}</td>
        <td style="color:${(r.island_density?.worst ?? 9e9) < 500 ? '#ff8c42' : 'var(--tx)'}">${r.island_density?.worst ?? '—'}</td>
        <td>${r.island_density?.blurred_lt500 ?? '—'}</td>
        <td>${r.tex_desc || '—'}</td>
        <td>${r.tex_desc ? (isPow2(r.tex_desc) ? '✓' : '<span class="warn">⚠</span>') : '—'}</td>
        <td style="text-align:left; white-space:normal; max-width:280px; color:${/超标|禁/.test(r.verdict || '') ? '#ffb347' : '#7bd88f'}">${(r.verdict || '—').replace(/</g, '&lt;')}</td></tr>`).join('')}</table>`
      : `<div class="guide">该资产指针 GLB 尚无 UV 读数。登记：<br>
         <code>python _rigcheck\\variant_scan.py --asset "${dir}"</code>（认 files.glb 指针跑 glb_uv_peek --json）<br>
         白模/零 UV 件属正常——贴图等生成端（602/119），本页等 GLB 交付件。</div>`) +
    `<div style="color:var(--dim); font-size:11px; margin-top:6px">
      下方大预览用<b>当前 defect 数据</b>（${(D.uvs || []).length ? '已载入 ' + DATA.split('/').pop() : '未载入——到台账→数据源选一件 defect'}）：贴图底 + 连通块着色 UV。<b>连通块≠UV岛</b>，岛数以上表 uv_peek 读数为准。</div>`;
  drawUV();
  renderInspector();
}

/* ---------- 资产 ↔ defect/animdefect 匹配（R13-F2/F3 重写） ----------
   旧判据把 asset_id 词元（unicorn_ijn→unicorn、congyu_tripo→congyu）喂进「精确」档，
   实测三件资产点「形变」载到的是别的资产/旧线的读数，还打成最可信的「按指针GLB前缀匹配」标签
   （战舰少女 hit defect_unicorn.json：卡 93.81 vs 3D 127.93；丛雨 hit 旧线 textured：85.98 vs 242.07）。
   新判据两级：① 归属——后端按读数里 glb/source 的**路径段**判定它属于哪个资产（文件名不参与）；
   ② 同资产内只认「完整指针 GLB stem」精确命中，落空退到同资产最新一版并如实标注。
   连同资产读数都没有 → null，调用方走空态给补跑命令（AGENTS：文件名不等于指针，宁空勿错）。 */
const glbStemOf = a => (((a?.files || {}).glb || {}).raw || '')
  .split(/[\\/]/).pop().replace(/\.[^.]+$/, '');
const jsonStemOf = (name, prefix) => (name || '').replace(prefix, '').replace(/\.json$/, '');
function matchAssetDefect(a, prefix) {
  if (!a) return { meta: null, how: 'no-asset' };
  const own = (metas || []).filter(m => (m.name || '').startsWith(prefix) && m.asset === a.dir)
    .sort((x, y) => y.mtime - x.mtime);
  const want = glbStemOf(a).toLowerCase();
  const exact = want && own.find(m => jsonStemOf(m.name, prefix).toLowerCase() === want);
  if (exact) return { meta: exact, how: 'exact' };
  if (own.length) return { meta: own[0], how: 'older' };
  return { meta: null, how: want ? 'none' : 'no-glb' };
}
const MATCH_NOTE = {
  exact: '指针件精确匹配',
  older: '同资产最新读数（非指针件，先核对版本）',
  none: '本资产无{kind}读数',
  'no-glb': '本资产无指针 GLB',
  'no-asset': '未选资产',
  foreign: '跨资产读数（勿据此判读本资产）',
  unknown: '归属未知（读数里认不出资产目录）',
};
const matchNote = (how, kind = 'defect') => (MATCH_NOTE[how] || how).replace('{kind}', kind);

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
    $('homeOpenDrawer').onclick = () => $('btnDrawer').click();
    // 空状态 = 最想建资产的时刻（docs/142/E6 出生权原先只藏在抽屉里，首页没入口）
    $('homeNew').onclick = () => {
      if ($('drawer').classList.contains('closed')) $('btnDrawer').click();
      $('btnNew').click();
      $('newName')?.focus();
    };
    renderInspector();
    return;
  }
  const a = curAsset;
  const ds = a.deform_summary || {};
  const anim = a.anim_summary || {};
  const clips = Object.keys(anim);
  const worstAnim = clips.length ? Math.max(...clips.map(k => anim[k].max_mm || 0)) : null;
  const hit = matchAssetDefect(a, 'defect_');
  const visual = assetVisual(a);
  const limits = a.known_limits || [];
  const stage = a.pointer ?? 0;
  body.innerHTML = `<div class="home-hero">
    <div class="hero-visual">${visual || '<div class="hero-placeholder"><strong>暂无立绘或三视图</strong>可进入「素材」页检查参考图登记。</div>'}
      <div class="hero-caption"><div><h2>${esc(a.dir)}</h2><p>${a.files?.glb?.exists ? `指针 GLB · ${a.files.glb.mb}MB` : '指针 GLB 缺失'} · ${a.tri ? a.tri.toLocaleString() + ' tri' : '面数未知'}</p></div>
      <span class="status-badge ${statusClass(a.status)}">${statusLabel(a.status)}</span></div>
    </div>
    <div class="hero-info">
      <div class="hero-status panel-card"><div><div class="big">S${stage} · ${statusLabel(a.status)}</div><div class="sub">${a.gate_mm ? `gate ${a.gate_mm}mm（身高 × 0.9%）` : '暂无 gate 读数'}${hit.meta ? ` · ${matchNote(hit.how)}` : ''}</div></div></div>
      <div class="home-metrics">
        <div class="home-metric"><span>形变最坏</span><strong>${ds.worst_mm != null ? ds.worst_mm + '<small style="font-size:10px;color:var(--dim)"> mm</small>' : '—'}</strong></div>
        <div class="home-metric"><span>超线边</span><strong>${ds.over != null ? ds.over.toLocaleString() : '—'}</strong></div>
        <div class="home-metric"><span>动作最坏</span><strong>${worstAnim != null ? worstAnim.toFixed(1) + '<small style="font-size:10px;color:var(--dim)"> mm</small>' : '—'}</strong></div>
      </div>
      <div class="panel-card" style="padding:14px;flex:1;">
        <div class="section-title"><h3>阶段进度</h3><span>指针来自说明.md</span></div>
        <div class="stage-road">${[...Array(7).keys()].map(s => `<div class="road-step ${s === stage ? 'now' : (s < stage ? 'done' : '')}"><b>S${s}</b>${['素材','变体','分件','绑定','动作','贴图','交付'][s]}</div>`).join('')}</div>
      </div>
      <div class="home-actions">
        <button id="homeRef">查看素材</button>
        <button class="primary" id="homeDefect">${hit.meta ? '进入缺陷定位' : '查看阶段状态'}</button>
      </div>
    </div>
  </div>
  <div class="home-lower">
    <div class="panel-card" style="padding:16px;">
      <div class="section-title"><h3>读数摘要</h3><span>峰值与超线边成对读</span></div>
      <table class="pt"><thead><tr><th>检查</th><th>结果</th><th>说明</th></tr></thead><tbody>
        <tr><td>结构 / 绑定</td><td>${a.files?.glb?.exists ? '<span style="color:var(--green)">指针件存在</span>' : '<span class="warn">缺指针 GLB</span>'}</td><td>${a.joints ? a.joints + ' joints' : '骨数未知'}</td></tr>
        <tr><td>形变</td><td>${ds.worst_mm != null ? ds.worst_mm + ' mm' : '—'}</td><td>${ds.worst_bone ? esc(ds.worst_bone) : '暂无探针读数'}</td></tr>
        <tr><td>动作</td><td>${worstAnim != null ? worstAnim.toFixed(1) + ' mm' : '—'}</td><td>${clips.length} 个动作段</td></tr>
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
  renderInspector();
}

function renderInspector() {
  const body = $('inspectorBody');
  if (!body) return;
  if (!curAsset) {
    body.innerHTML = '<div class="inspector-empty"><strong>未选择资产</strong>选择资产后，这里会显示当前阶段的检查上下文。</div>';
    return;
  }
  const a = curAsset;
  const ds = a.deform_summary || {};
  const anim = a.anim_summary || {};
  const clips = Object.keys(anim);
  let html = `<div class="inspector-section"><h3>当前资产</h3>
    <div class="inspector-card"><div class="k">${esc(a.dir)}</div><div class="v">S${a.pointer ?? '—'} · ${statusLabel(a.status)}</div><div class="s">${a.files?.glb?.exists ? '指针 GLB 存在' : '指针 GLB 缺失'}${a.gate_mm ? ` · gate ${a.gate_mm}mm` : ''}</div></div></div>`;
  if (curTab === 'defect') {
    const dm = (metas || []).find(m => m.file === DATA) || {};
    const worst = D.poses?.[0];
    html += `<div class="inspector-section"><h3>3D 读数</h3><div class="metric-grid">
      <div class="inspector-card"><div class="k">最坏形变</div><div class="v">${worst?.max_mm ?? '—'}<small style="font-size:10px"> mm</small></div><div class="s">${worst ? esc(worst.label || worst.pose || worst.bone || '姿态') : '无姿态'}</div></div>
      <div class="inspector-card"><div class="k">超线边</div><div class="v">${worst?.over ?? '—'}</div><div class="s">与峰值成对读</div></div>
      <div class="inspector-card"><div class="k">接缝最坏</div><div class="v">${seamWorst}</div><div class="s">同壳 / 跨件</div></div>
      <div class="inspector-card"><div class="k">gate</div><div class="v">${gate}<small style="font-size:10px"> mm</small></div><div class="s">${esc(gateSrc)}</div></div>
    </div></div>
    <div class="inspector-section"><h3>数据溯源</h3><div class="inspector-card"><div class="k">${esc(dm.name || (DATA.split('/').pop() || '未选数据源'))}</div><div class="s">归属 ${esc(dm.asset || '未知')} · ${dm.probe_name ? esc(dm.probe_name) : '无探针名'}${dm.mtime ? ' · ' + when(dm.mtime) : ''}</div></div></div>`;
  } else if (curTab === 'anim') {
    const worst = clips.length ? Math.max(...clips.map(k => anim[k].max_mm || 0)) : null;
    html += `<div class="inspector-section"><h3>动作摘要</h3><div class="metric-grid">
      <div class="inspector-card"><div class="k">动作段</div><div class="v">${clips.length}</div><div class="s">指针 asset.json</div></div>
      <div class="inspector-card"><div class="k">最坏帧</div><div class="v">${worst != null ? worst.toFixed(1) : '—'}</div><div class="s">mm</div></div>
    </div></div>
    <div class="inspector-section"><h3>动作段</h3>${clips.length ? clips.map(k => `<div class="check-row"><span class="check-dot ${(anim[k].max_mm || 0) > (a.gate_mm || gate) ? 'warn' : 'ok'}"></span><span>${esc(k)}<br><span style="color:var(--dim);font-size:10px">${anim[k].frames ?? '—'} 帧 · ${anim[k].max_mm ?? '—'} mm</span></span></div>`).join('') : '<div class="inspector-card"><div class="s">暂无 anim_probe 读数。</div></div>'}</div>`;
  } else if (curTab === 'uv') {
    const uv = cacheGet('uv', a.dir);
    const rs = uv?.reports || [];
    html += `<div class="inspector-section"><h3>UV 摘要</h3><div class="metric-grid">
      <div class="inspector-card"><div class="k">读数文件</div><div class="v">${rs.length}</div><div class="s">GLB UV 报告</div></div>
      <div class="inspector-card"><div class="k">最多 UV 岛</div><div class="v">${rs.length ? Math.max(...rs.map(r => r.uv_islands || 0)).toLocaleString() : '—'}</div><div class="s">采样型取色闸门 200</div></div>
    </div></div>`;
  } else if (curTab === 'variant' || curTab === 'part') {
    const pm = cacheGet('partmap', a.dir);
    const vs = pm?.variants || [];
    const focus = vs.find(v => v.name === _vFocus) || vs[0];
    html += `<div class="inspector-section"><h3>变体 / 分件</h3><div class="metric-grid">
      <div class="inspector-card"><div class="k">登记变体</div><div class="v">${vs.length}</div><div class="s">全保留全登记</div></div>
      <div class="inspector-card"><div class="k">当前件数</div><div class="v">${focus?.n_parts ?? '—'}</div><div class="s">${focus ? esc(focus.name) : '未选择'}</div></div>
    </div></div>`;
    if (focus) html += `<div class="inspector-section"><h3>当前变体</h3><div class="inspector-card"><div class="k">${esc(focus.name)}</div><div class="s">${(focus.verts ?? 0).toLocaleString()} 顶点 · ${(focus.faces ?? 0).toLocaleString()} 面 · 焊后 ${focus.raw_components ?? '—'} 块${focus.n_suspect ? ` · <span class="warn">可疑 ${focus.n_suspect}</span>` : ''}</div></div></div>`;
  } else if (curTab === 'refimg') {
    const g = cacheGet('refimgs', a.dir);
    const outfits = Object.keys(g?.auth || {});
    const active = _riOutfit || g?.primary || outfits[0];
    const roles = g?.auth?.[active] || {};
    const filled = REF_ORDER.filter(r => (roles[r] || []).length || (g?.guess?.[r] || []).length).length;
    html += `<div class="inspector-section"><h3>素材完整性</h3><div class="metric-grid">
      <div class="inspector-card"><div class="k">已覆盖槽位</div><div class="v">${filled}<small style="font-size:10px"> / ${REF_ORDER.length}</small></div><div class="s">权威 + 推测</div></div>
      <div class="inspector-card"><div class="k">服装层</div><div class="v">${outfits.length || '—'}</div><div class="s">${active ? esc(active) : '默认'}</div></div>
    </div></div>`;
  }
  html += `<div class="inspector-section"><h3>阶段检查</h3>
    ${['refimg','variant','part','defect','anim','uv'].map((k, i) => {
      const min = STAGE_MIN[k] ?? 0;
      const ok = (a.pointer ?? 0) >= min && (k !== 'defect' || a.files?.glb?.exists);
      return `<div class="check-row"><span class="check-dot ${ok ? 'ok' : 'warn'}"></span><span>${['素材','变体','分件','形变','动作','贴图 UV'][i]}<br><span style="color:var(--dim);font-size:10px">${ok ? '阶段已解锁' : `需 S${min}${k === 'defect' ? ' 与指针 GLB' : ''}`}</span></span></div>`;
    }).join('')}</div>`;
  body.innerHTML = html;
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
    return '·' + matchNote(jsonStemOf(m.name, 'defect_').toLowerCase() === glbStemOf(curAsset).toLowerCase()
      ? 'exact' : 'older');
  };
  function renderSources() {
    // 下拉只留「名字 + 状态」，详情看数据源卡片页（原生 option 不换行，长串会溢出）
    // 没载数据时给一条占位项：否则浏览器把列表第一项显示成「已选」，看着像已加载了它的读数
    sel.innerHTML = (DATA ? '' : '<option value="" disabled selected>— 未选数据源 —</option>') + metas.map(m => {
      const tag = m.error ? '⚠ 数据损坏'
        : m.kind && m.kind !== 'defect' ? `〔${KIND_TAG[m.kind] || '读数'}·不可渲染〕`
        : `${m.poses||0}姿态·最坏${m.sev_max??'?'}mm`;
      return `<option value="${esc(m.file)}" ${m.file===DATA?'selected':''}>${esc(m.name)}（${tag}${m.file===DATA ? srcNoteFor(DATA) : ''}）</option>`;
    }).join('');
    // 数据源 rail 页：归属/源件/探针/时点全部露出（R13-F2/F5/F8——认错源与读旧数都从这里可查）
    $('srcGrid').innerHTML = metas.length ? metas.map(m => {
      const td = m.tex_dims;
      const texInfo = td ? ` · 贴图 ${td.w}×${td.h}${td.pow2 ? '' : ' <span class="warn">⚠ 非2的幂</span>'}` : '';
      const kindTag = m.kind && m.kind !== 'defect' ? `<b>[${KIND_TAG[m.kind] || '读数'}]</b> ` : '';
      const meta = m.error ? `<span class="warn">⚠ ${esc(String(m.error).slice(0,80))}</span>`
        : m.kind && m.kind !== 'defect'
          ? `${m.poses||0}姿态 · ${m.kb}KB · <span style="color:var(--dim)">非缺陷导出，点开无网格可渲</span>`
        : `${m.poses||0}姿态 · ${m.uv?fmt(m.uv)+' UV':'无UV'} · ${m.textures||0}贴图${texInfo} · <b style="color:${sevCss(m.sev_max)}">${m.sev_max??'?'}mm</b> · ${m.kb}KB`;
      const who = `<span style="color:var(--dim)">归属 ${esc(m.asset || '未知')} ｜ 源件 ${esc(m.src_name || '—')}`
        + (m.mode ? ` ｜ 模式 ${esc(m.mode)}` : '')
        + ` ｜ 探针 ${esc(m.probe_name || '无')}${m.skips ? ` <span class="warn">跳过 ${m.skips}</span>` : ''}`
        + ` ｜ ${when(m.mtime)}</span>`;
      return `<div class="irep" style="cursor:pointer" data-f="${esc(m.file)}" data-bad="${m.error?1:0}" data-kind="${m.kind||'defect'}">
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
    try {
      const r = await (await fetch('/api/defect', {method:'POST',
        headers:{'Content-Type':'application/json'},
        body: JSON.stringify({path: path(), mode: 'anim', step: 2, top_frames: 30, top_edges: 120})})).json();
      if (r.error || r.ok === false) {
        show('⚠ 动作 defect 导出失败\n' + (r.log || r.error || ''));
        return;
      }
      show('✓ 已生成 ' + r.out + (r.asset ? `\n归属 ${r.asset}` : '\n⚠ 归属未知（读数里的源件路径认不出资产目录）') + '\n' + r.log);
      const owner = (stat?.assets || []).find(a => a.files?.glb?.path?.toLowerCase() === path().toLowerCase());
      if (owner && owner.dir !== curAsset?.dir) setAsset(owner.dir, null);
      switchData(r.out, { tab: 'defect', fresh: true });   // fresh=新文件先进数据源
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
      if (r.ok) { $('refartpath').value = ''; await refreshStat(); }   // R13-F7：原先把 force 响应丢掉，
      // stat 是 const 快照 → a.art 永不重渲染，「登记成功但卡片还是没图」只能手动重载才见效
    } catch (e) { show('⚠ 请求失败：' + e); }
  };

  async function loadIntake() {
    // 142/E3 结构化：flags=真风险、neutral=中性说明（白模零UV 等）、asset=归属目录——按资产分组，F7
    const items = await (await fetch('/api/intake')).json();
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
      for (const id of ['pill-p', 'pill-w', 'pill-m', 'pill-r']) $(id).innerHTML = '—';
      $('statGen').textContent = '';
      return;
    }
    const bySt = k => stat.assets.filter(a => (a.status || 'MISSING').toUpperCase() === k).length;
    $('pill-p').innerHTML = `PASS <b>${bySt('PASS')}</b>`;
    $('pill-w').innerHTML = `超标 <b>${bySt('PASS_WITH_LIMITS')}</b>`;
    $('pill-m').innerHTML = `缺文件 <b>${bySt('MISSING')}</b>`;
    $('pill-r').innerHTML = `红 <b>${bySt('BLOCKED') + bySt('FAIL')}</b>`;
    // 徽章数据时点 + 服务版本露出（R13-F10）：改了后端没重启，这里直接看得见
    const v = stat.viewer;
    $('statGen').textContent = 'status @ ' + String(stat.generated).slice(5, 19)
      + (v ? ` ｜ viewer ${v.sha} @ ${when(v.started)}` : '');
    $('astatus').innerHTML =
      `${stat.assets.length} 资产 ｜ 红 ${stat.red?.length ?? stat.red ?? 0} 黄 ${stat.yellow?.length ?? stat.yellow ?? 0}` +
      ` ｜ status.json ${esc(stat.generated)}` +
      (v && v.sha !== undefined ? ` ｜ 服务 ${esc(v.sha)}` : '') +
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
      const overTag = ds && ds.over != null ? ` · 超线边 <b>${ds.over.toLocaleString()}</b>` : '';
      const dsum = ds ? `<div class="dsum">形变 <b>${ds.poses_run}</b> 跑 · 最坏 <b>${esc(ds.worst_bone)}</b> <b>${ds.worst_mm}</b>mm${overTag}${gateTag}${ds.worst_mm != null && a.gate_mm ? `（${ds.worst_mm > a.gate_mm ? '⌈' : '✓'}${(ds.worst_mm / a.gate_mm).toFixed(1)}× gate）` : ''}</div>` : '';
      const anim = a.anim_summary || {};
      const spark = Object.keys(anim).length ? `<div class="spark">${Object.values(anim)
          .map(x => `<i style="height:${Math.max(8, Math.round(x.max_mm / (a.gate_mm || gate) * 10))}px" title="最坏帧 ${esc(x.worst_frame)} · ${x.max_mm}mm · ${x.frames}帧"></i>`).join('')}
        </div><div class="spark-l">动作超标概览（柱高=max_mm/gate，本件 gate ${a.gate_mm ?? '—'}mm）· 最坏 <b>${Math.max(...Object.values(anim).map(x=>x.max_mm)).toFixed(1)}mm</b></div>` : '';
      const vers = (a.versions || []).map(x =>
        `<div>S${x.stage} ${esc(x.name)}${x.referenced ? ' <span style="color:#7bd88f">在链</span>' : ''}</div>`).join('');
      const det = (a.known_limits?.length || a.reasons?.length || vers) ? `<details>
        <summary>体检详情（known_limits / 超标原因 / 版本链）</summary>
        ${(a.reasons||[]).map(r => `<div class="lim" style="color:#ffb347">${esc(r)}</div>`).join('')}
        ${(a.known_limits||[]).map(l => `<div class="lim">${esc(l)}</div>`).join('')}
        ${vers ? `<div style="color:var(--dim); margin-top:4px">版本链</div>${vers}` : ''}
      </details>` : '';
      return `<div class="acard" data-dir="${esc(a.dir)}">
        <h3>${esc(a.dir)}</h3>
        <span class="st ${st}">${({PASS:'● 通过',PASS_WITH_LIMITS:'▲ 超标',BLOCKED:'■ 阻断',FAIL:'■ 失败',MISSING:'○ 缺文件'})[st] || st}</span>
        <span style="color:var(--dim);font-size:11px;">指针 S${a.pointer ?? '—'}</span>
        <div class="meta">${esc(meta)}</div>
        ${dsum}${spark}
        ${acts ? `<div class="next">${esc(acts)}</div>` : ''}
        ${det}
        <div class="abtns">
          ${hit.meta ? `<button class="chipbtn" data-d="${esc(hit.meta.file)}" data-dir="${esc(a.dir)}" title="${esc(matchNote(hit.how))}">缺陷定位</button>` : ''}
          ${a.files?.glb?.exists ? `<button class="chipbtn" data-p="${esc(a.files.glb.path)}">进门分析</button>` : ''}
          <button class="chipbtn" data-refimg="${esc(a.dir)}">▣ 参考图页</button>
        </div>
        ${a.art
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
    ag.querySelectorAll('[data-d]').forEach(b => b.onclick = e => {
      e.stopPropagation();
      gotoDefect(b.dataset.d, b.dataset.dir);
    });
    ag.querySelectorAll('.acard').forEach(c => c.onclick = () => setAsset(c.dataset.dir, null));
    // 右栏抽屉：缩略图网格，点选 = 选中资产（底栏/全局选择器联动；有 defect 数据则载入）
    $('drawerGrid').innerHTML = stat.assets.map(a => {
      const tok = (a.asset_id || '').split('_')[0];
      const shot = (stat.shots_dirs || []).find(s => s.includes(tok) || s.includes((a.dir || '').split('-').pop()));
      return `<div class="ditem" data-dir="${esc(a.dir)}" title="${esc(a.dir)}（S${a.pointer ?? '—'}·${esc(a.status)}）">
        ${shot ? `<img src="/_rigcheck/reports/${shot}/${shot.replace(/^shots_/, '')}_grid.png" alt="" onerror="this.remove()" onload="this.style.display='block'">` : '<div class="ph">无图</div>'}
        <div><div class="dname">${esc(a.dir)}</div><div class="dmeta">${statusLabel(a.status)} · ${a.tri ? a.tri.toLocaleString() + ' tri' : '面数未知'}</div></div>
        <div class="dstage">S${a.pointer ?? '—'}</div></div>`;
    }).join('');
    // 全局资产选择器
    $('gasset').innerHTML = '<option>— 选择资产 —</option>' +
      stat.assets.map(a => `<option value="${esc(a.dir)}">${esc(a.dir)}（S${a.pointer ?? '—'}·${esc(a.status)}）</option>`).join('');
    $('drawerGrid').querySelectorAll('.ditem').forEach(d =>
      d.onclick = () => {
        setAsset(d.dataset.dir, 'defect');
        if (!$('drawer').classList.contains('closed')) $('btnDrawer').click();
      });
    if (curAsset) curAsset = findAsset(curAsset.dir) || curAsset;
    document.querySelectorAll('.ditem').forEach(d => d.classList.toggle('sel', d.dataset.dir === curAsset?.dir));
    document.querySelectorAll('.acard').forEach(c => c.classList.toggle('sel', c.dataset.dir === curAsset?.dir));
    paintBottomBar(); renderStepper(); applyGating(); updateAssetStatus(); renderPageHeader();
    const search = $('drawerSearch');
    if (search && !search.dataset.bound) {
      search.dataset.bound = '1';
      search.oninput = () => {
        const q = search.value.trim().toLowerCase();
        $('drawerGrid').querySelectorAll('.ditem').forEach(d => {
          d.style.display = d.textContent.toLowerCase().includes(q) ? '' : 'none';
        });
      };
    }
  }

  setAsset = (dir, jump) => {
    curAsset = findAsset(dir);
    if (!curAsset) return;
    paintBottomBar();
    $('gasset').value = dir;
    document.querySelectorAll('.ditem').forEach(d => d.classList.toggle('sel', d.dataset.dir === dir));
    document.querySelectorAll('.acard').forEach(c => c.classList.toggle('sel', c.dataset.dir === dir));
    renderStepper(); applyGating(); updateAssetStatus(); renderPageHeader();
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
  };
  $('gasset').onchange = e => setAsset(e.target.value, 'reload');
  // URL 带 asset 参数（刷新/跳转后恢复底栏上下文）；tab 参数恢复阶段轴位置（138 教训：切页不丢状态）
  renderOverview();
  const preDir = q.get('asset');
  // 深链只带 asset+tab=defect（没有 ?data=）时，等价于点了一次「形变」rail：自动挑本资产匹配到的读数
  if (preDir && findAsset(preDir)) setAsset(preDir,
    !DATA && q.get('tab') === 'defect' ? 'defect' : null);
  const startTab = q.get('tab') || 'overview';
  if (PANESET.includes(startTab)) {
    showPane(startTab);
    if (startTab === 'ledger') ledTab(ledSec);
    else if (startTab === 'defect') renderStats();
    else TABFN[startTab]?.();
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
  $('btnDrawer').onclick = () => {
    const d = $('drawer'); d.classList.toggle('closed');
    $('btnDrawer').textContent = d.classList.contains('closed') ? '资产库' : '收起资产库';
  };
  $('drawerToggle').onclick = () => $('btnDrawer').click();
  $('btnInspector').onclick = () => $('inspector').classList.toggle('closed');
  $('btnInspectorClose').onclick = () => $('inspector').classList.add('closed');
  $('pageAction').onclick = () => {
    if (curTab === 'overview') {
      if (!curAsset) return $('btnDrawer').click();
      const hit = matchAssetDefect(curAsset, 'defect_');
      hit.meta ? gotoDefect(hit.meta.file, curAsset.dir) : showPane('refimg');
    } else if (curTab === 'defect' || curTab === 'uv') {
      showPane('ledger'); ledTab('src');
    } else if (curTab === 'anim') {
      const first = document.querySelector('.adb');
      first ? first.click() : (showPane('ledger'), ledTab('intake'));
    } else if (curTab === 'ledger') {
      $('btnRailRefresh').click();
    } else {
      $('btnDrawer').click();
    }
  };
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
      const ms = await (await fetch('/api/datasources')).json();
      if (Array.isArray(ms)) metas = ms;
      clearCaches();
      const g0 = gate;
      recomputeGate();
      renderSources(); renderOverview(); loadIntake();
      if (g0 !== gate) applyData();   // 只有阈值真变了才重铺热力色/姿态列表（省一次数 MB 重建）
      renderStats();
      if (curTab !== 'defect') TABFN[curTab]?.();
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
  $('btnNew').onclick = () => newForm.style.display = (newForm.style.display === 'block' ? '' : 'block');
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

/* ---------- 调色：mm/gate 比值 → 颜色（对数标尺，1×黄 8×紫） ---------- */
const STOPS = [[1, 0xffd23f], [2, 0xff8c42], [4, 0xe5484d], [8, 0xc81e6e]];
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

/* ---------- 场景 ---------- */
const canvas = $('c');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(devicePixelRatio);
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0d1117);
const camera = new THREE.PerspectiveCamera(45, 1, 0.05, 50);
const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
scene.add(new THREE.HemisphereLight(0xdfe8f2, 0x2a2622, 1.1));
const sun = new THREE.DirectionalLight(0xffffff, 1.4);
sun.position.set(1.5, 2.5, 1.2);
scene.add(sun);
const grid = new THREE.GridHelper(2, 20, 0x2a323d, 0x20262e);
scene.add(grid);

/* ---------- 数据依赖件（R13-F7 热替换）----------
   换读数只重建这一层：几何 / 叠加线 / 姿态列表 / UV 画布跟着 D 走；
   renderer、scene、camera、controls、灯光、地面网格、材质留在模块级。
   原先换一份读数是 `location.search = ...` = 整个页面（含 THREE 场景与数 MB json）重来一遍。 */
let matClay = null, matHeat = null;
let pos = null, posAttr = null, geo = null, heatAttr = null, compAttr = null;
let mesh = null, wire = null, posed = null, posedGeo = null, marker = null;
let defLines = null, seamLines = null, current = [];
let allRecords = [], seamWorst = '—', radius = 1, center = new THREE.Vector3();
let posedSrc = -1, linePosArr = null, selPose = 0, uvReady = false;

// gate 的「当前资产」= 底栏选中的件，退回深链 ?asset=（R13-F4 单源，热替换后必须可重算）
const gateAsset = () => curAsset || _urlAsset;

function recomputeGate() {
  const a = gateAsset();
  gate = a?.gate_mm || D.gate_mm || 9;
  gateSrc = a?.gate_mm ? '资产指针件' : (D.gate_mm ? '当前 defect json' : '缺省');
}

function dropDataObjects() {
  for (const o of [mesh, wire, posed, defLines, seamLines]) {
    if (!o) continue;
    scene.remove(o);
    o.geometry.dispose();
  }
  mesh = wire = posed = defLines = seamLines = null;
}

/* ---------- 叠加层构建（超线边 / 接缝）---------- */
function rebuildOverlay() {
  for (const l of [defLines, seamLines]) if (l) { scene.remove(l); l.geometry.dispose(); }
  defLines = seamLines = null;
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
  defLines = mk(pick.filter(r => r.type === 'deform'), r => sevColor(r.mm));
  seamLines = mk(pick.filter(r => r.type === 'seam'),
    r => new THREE.Color(r.same ? 0xff5d5d : 0xffa63f).multiplyScalar(r.mm > gate ? 1 : .45));
  // 开关要真的管住图层：原先只重建成什么样、从不读 tDef/tSeam，取消勾选仍全画（__V.counts 的 visible 恒 true）
  if (defLines) { defLines.visible = $('tDef').checked; scene.add(defLines); }
  if (seamLines) { seamLines.visible = $('tSeam').checked; scene.add(seamLines); }
}

function setPosed(i) {
  if (posedGeo && i >= 0 && i < D.poses.length && D.poses[i].posed_positions) {
    const arr = new Float32Array(D.poses[i].posed_positions.flat());
    posedGeo.setAttribute('position', new THREE.BufferAttribute(arr, 3));
    linePosArr = arr;
    posedSrc = i;
  } else {
    if (posedGeo && posAttr) posedGeo.setAttribute('position', posAttr);
    linePosArr = pos;
    posedSrc = -1;
  }
}

function applySurface() {
  if (!mesh) return;
  const useComp = $('tComp').checked && compAttr;
  geo.setAttribute('color', useComp ? compAttr : heatAttr);
  mesh.material = ($('tHeat').checked || useComp) ? matHeat : matClay;
}

/* 复选框 → 图层状态：换数据后按当前勾选重铺一遍（初始态即 index.html 的默认值） */
function applyToggles() {
  if (mesh) mesh.visible = $('tMesh').checked;
  if (wire) wire.visible = $('tWire').checked;
  const canPosed = !!(posed && D.poses.some(p => p.posed_positions));
  if (posed) posed.visible = $('tPosed').checked && canPosed;
  setPosed(posed && posed.visible && D.poses[selPose]?.posed_positions ? selPose : -1);
  applySurface();
}

/* ---------- 姿态列表（换数据要重画，选中态归零） ---------- */
function renderPoseList() {
  const list = $('list');
  list.innerHTML = '';
  D.poses.forEach((p, i) => {
    const r = p.max_mm / gate;
    const bg = r < 2 ? '#3a331d' : r < 4 ? '#3d2417' : r < 8 ? '#3a1d1d' : '#3a1430';
    const fg = r < 2 ? '#ffd23f' : r < 4 ? '#ff8c42' : r < 8 ? '#e5484d' : '#ff7bd5';
    const div = document.createElement('div');
    div.className = 'pose';
    const topBone = (p.bones && p.bones.length) ? ` · 主骨 ${p.bones[0].bone}` : '';
    const seamTxt = (p.seam && p.seam.length) ? ` · 缝${p.seam.length}` : '';
    div.innerHTML = `<b>${esc(poseLabel(p))}</b> <span class="m">${p.max_mm}mm<span class="r" style="background:${bg};color:${fg}">${r.toFixed(1)}×</span></span> <span class="o">· ${p.over} 边${seamTxt}${esc(topBone)}</span>`;
    div.onclick = () => { selPose = i; markSel(); if (!$('tAll').checked) rebuildOverlay(); focusWorst(p);
      // 变形形态层跟随选中姿态（无快照退 rest，不画错形）
      if ($('tPosed').checked) { setPosed(p.posed_positions ? i : -1); rebuildOverlay(); } };
    list.appendChild(div);
  });
  markSel();
}

function markSel() { [...$('list').children].forEach((el, i) => el.classList.toggle('sel', i === selPose)); }

function frameCamera() {
  if (!geo) return;
  camera.position.copy(center).add(new THREE.Vector3(radius * 1.1, radius * .35, radius * 1.5));
  controls.target.copy(center);
}

/* ---------- UV 预览（142/E4：从 defect 浮层迁到「贴图UV」主屏；D1 豁免见 142 §四） ---------- */
function drawUV() {
  const cv = document.getElementById('uvcv');
  if (!cv) return;
  const ctx = cv.getContext('2d');
  ctx.fillStyle = '#0b0d10'; ctx.fillRect(0, 0, cv.width, cv.height);
  uvReady = false;
  const draw = (img) => {
    if (img) ctx.drawImage(img, 0, 0, cv.width, cv.height);
    if (!D.uvs || !D.uvs.length || !D.triangles) return;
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
    uvReady = true;
  };
  const tex = (D.textures || []).find(t => t.b64);
  if (tex) {
    // 贴图边长 2 的幂检查（mipmap 口径，014 教程）
    fetch('/api/datasources').then(r => r.ok ? r.json() : null).then(ms => {
      const m = (ms || []).find(x => x.file === DATA);
      const td = m?.tex_dims;
      $('uvtex').textContent = td ? `贴图 ${td.w}×${td.h}${td.pow2 ? '（2 的幂 ✓）' : '（⚠ 非 2 的幂，mipmap 不生效）'}` : '';
    }).catch(() => {});
    const im = new Image();
    im.onload = () => draw(im);
    im.onerror = () => draw(null);
    // JPEG b64 以 "/9" 开头——按头一次定 mime、单次赋 src（原二次赋值靠浏览器取消兜底，2026-11-29 修）
    im.src = (tex.b64[0] === '/' && tex.b64[1] === '9' ? 'data:image/jpeg;base64,' : 'data:image/png;base64,') + tex.b64;
  } else draw(null);
}

/* ---------- 换数据主入口（R13-F7）：拉 json → 重算口径 → 重建数据层 → 就地重画 ---------- */
async function switchData(url, opts = {}) {
  const next = url || '';
  if (opts.fresh) {   // 刚跑完 defect 导出：新文件要先进数据源，否则下拉与归属都对不上
    const ms = await (await fetch('/api/datasources')).json();
    if (Array.isArray(ms)) metas = ms;
  }
  if (next === DATA && !opts.force) {
    // 同一份读数重复点：只切页，不重拉数 MB json
    if (opts.tab) showPane(opts.tab);
    return;
  }
  DATA = next;
  await loadJson(DATA);
  recomputeGate();
  applyData();
  renderStats();
  renderSourcesHook();
  syncUrl(opts);
  if (opts.tab) showPane(opts.tab);
  console.log('defect data:', DATA, D);
}

function syncUrl(opts = {}) {
  const p = new URLSearchParams(location.search);
  if (DATA) p.set('data', DATA); else p.delete('data');
  const dir = opts.dir ?? (curAsset && curAsset.dir);
  if (dir) p.set('asset', dir);
  const tab = opts.tab ?? curTab;
  if (tab) p.set('tab', tab);
  history.replaceState(null, '', '?' + p.toString());
  q = new URLSearchParams(p);   // 深链判据（q）跟着 URL 走，别停在首次加载的参数上（URLSearchParams 没有 clear()）
}

/* ---------- 快照网格 + 叠加层重建 ---------- */
function applyData() {
  dropDataObjects();
  compAttr = null;
  selPose = 0; posedSrc = -1;
  if (!matClay) {
    matClay = new THREE.MeshStandardMaterial({ color: 0x9aa3ad, roughness: .85, metalness: 0, flatShading: true,
      polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2 });
    matHeat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: .85, metalness: 0, flatShading: true,
      polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2 });
  }
  if (!D.positions || !D.positions.length) {
    // 非缺陷导出（体检/轮廓对照等 B 层读数）没有网格快照：清空视口，别留上一件的形
    pos = new Float32Array(0); linePosArr = null; posAttr = null; geo = null; heatAttr = null;
    allRecords = []; current = []; seamWorst = '—';
    $('list').innerHTML = '';
    $('tComp').disabled = $('tPosed').disabled = true;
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
  const sevArr = D.severity;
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
  $('tComp').disabled = !compAttr;

  // 真实拓扑线框：edges 是 me.edges——四边面源不含对角线，四边形显示为四边形
  const wireGeo = new THREE.BufferGeometry();
  wireGeo.setAttribute('position', posAttr);
  wireGeo.setIndex(D.edges.flat());
  wire = new THREE.LineSegments(wireGeo,
    new THREE.LineBasicMaterial({ color: 0x5a6673, transparent: true, opacity: .5 }));
  scene.add(wire);

  // 变形形态层（2026-11-29 补）：最坏前 N 姿态的变形位置快照，与 rest 同一套
  // edges 索引 + 顶点序，只换 position 属性 → 无朝向/顺序错位；纯渲染不算指标。
  posedGeo = new THREE.BufferGeometry();
  posedGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(pos), 3));
  posedGeo.setIndex(D.edges.flat());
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
  const seamMms = allRecords.filter(r => r.type === 'seam').map(r => r.mm);
  seamWorst = seamMms.length ? Math.max(...seamMms).toFixed(1) + 'mm' : '—';

  // 拾取标记球的尺寸跟模型半径走
  if (marker) { marker.geometry.dispose(); marker.geometry = new THREE.SphereGeometry(radius * .012, 12, 8); }

  renderPoseList();
  applyToggles();
  rebuildOverlay();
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
function renderStats() {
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
} else if (D.load_error) {
  $('stats').textContent = `⚠ 数据加载失败：${DATA}。请到「数据源」选可用项。`;
} else if (!D.positions || !D.positions.length) {
  // 非缺陷导出（体检/轮廓对照等 B 层读数被直接打开）：无网格快照，别给一屏 NaN
  $('stats').innerHTML = `<div class="row"><span>数据</span><b style="font-weight:400">${esc((DATA || '').split('/').pop())}</b></div>` +
    `<span class="warn">⚠ 这不是缺陷导出（无网格/姿态快照），3D 视口与 UV 面板无内容。缺陷数据 = 数据源页带「姿态·最坏 mm」的项。</span>`;
} else {
  // 网格行 label/value：数字走白，单位走 dim，扫读不再逐字找
  const row = (k, v, u) => `<div class="row"><span>${esc(k)}</span><b>${v}${u ? `<i> ${esc(u)}</i>` : ''}</b></div>`;
  const gateDiff = _ga?.gate_mm && D.gate_mm && Math.abs(_ga.gate_mm - D.gate_mm) > 0.05;
  $('stats').innerHTML =
    `<div class="row"><span>数据</span><b style="font-weight:400">${esc((D.glb || D.source || '').split(/[\\/]/).pop())}${D.mode === 'structure' ? '（结构模式）' : ''}</b></div>` +
    row('归属', `<b style="color:${_dm.asset === curAsset?.dir ? '#7bd88f' : '#ffb347'}">${esc(_dm.asset || '未知')}</b>${_dm.asset === curAsset?.dir ? '' : ' ⚠ 与当前资产不一致'}`) +
    row('gate', gate, `mm（${gateSrc}·身高 ${_ga?.height_m ?? D.height_m ?? '?'}m × 0.9%）`) +
    (gateDiff ? `<div class="row"><span>口径差</span><b class="warn">本 json gate ${D.gate_mm}mm ≠ 指针件 ${_ga.gate_mm}mm</b></div>` : '') +
    row('探针', `${_dm.probe_name ? esc(_dm.probe_name) : '无'}${_dm.skips ? ` <span class="warn">跳过 ${_dm.skips}</span>` : ''}`) +
    row('顶点', D.n_verts.toLocaleString()) +
    row('连通块', D.component_count ?? '—') +
    row('接缝对（静息）', D.seam_pairs_total.toLocaleString()) +
    row('最坏滑移', seamWorst) +
    row('变形快照', D.poses.filter(p => p.posed_positions).length, '姿态（变形形态层）') +
    (D.poses.length
      ? row('导出姿态', `${D.poses.length}｜最坏 <span style="color:${sevCss(D.poses[0].max_mm)}">${D.poses[0].max_mm}</span>`,
            'mm / ' + D.poses[0].over + ' 边')
      : `<div class="row"><span>导出姿态</span><b style="font-weight:400">${_dm.poses_selected
          ? `<span class="warn">清单 ${_dm.poses_selected} 条却 0 跑成（探针骨架与本件骨名对不上，空读数≠无超线）</span>`
          : '无（结构模式）'}</b></div>`) +
    `<div class="row"><span>读数时点</span><b style="font-weight:400">${_dm.mtime ? when(_dm.mtime) : '—'}</b></div>`;
  $('poseCount').textContent = String(D.poses.length);
  renderInspector();
}
}

function focusWorst(p) {
  const rec = p.edges[0];
  if (!rec || !pos || !pos.length) return;
  const mid = new THREE.Vector3((pos[rec[0] * 3] + pos[rec[1] * 3]) / 2,
    (pos[rec[0] * 3 + 1] + pos[rec[1] * 3 + 1]) / 2, (pos[rec[0] * 3 + 2] + pos[rec[1] * 3 + 2]) / 2);
  const dir = camera.position.clone().sub(controls.target).normalize();
  controls.target.copy(mid);
  camera.position.copy(mid).add(dir.multiplyScalar(radius * .55));
}

/* ---------- 开关（一次注册：闭包读的是 let 绑定，换数据后自动指向新件） ---------- */
$('tMesh').onchange = e => { if (mesh) mesh.visible = e.target.checked; };
$('tHeat').onchange = applySurface;
$('tComp').onchange = applySurface;
$('tWire').onchange = e => { if (wire) wire.visible = e.target.checked; };
$('tDef').onchange = () => { if (defLines) defLines.visible = $('tDef').checked; };
$('tSeam').onchange = () => { if (seamLines) seamLines.visible = $('tSeam').checked; };
$('tAll').onchange = () => rebuildOverlay();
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
};
$('tXray').onchange = e => {
  for (const m of [matClay, matHeat]) {
    if (!m) continue;
    m.transparent = e.target.checked; m.opacity = e.target.checked ? .3 : 1;
    m.depthWrite = !e.target.checked; m.needsUpdate = true;
  }
  grid.visible = !e.target.checked;
};

/* ---------- 拾取：屏幕空间最近叠加边 ---------- */
const tip = $('tip');
let downXY = null;
canvas.addEventListener('pointerdown', e => downXY = [e.clientX, e.clientY]);
canvas.addEventListener('pointerup', e => {
  if (!downXY || Math.hypot(e.clientX - downXY[0], e.clientY - downXY[1]) > 4) return;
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
    ? '<div class="warn">本帧骨归因：' + r.pose.bones.slice(0, 4)
        .map(b => `<b>${esc(b.bone)}</b> ${b.acc_mm}mm/${b.edges}边`).join(' · ') + '</div>' : '';
  tip.innerHTML = r.type === 'deform'
    ? `<div class="t">形变超线边 ${r.mm}mm（${(r.mm / gate).toFixed(1)}×gate）</div>`
      + `姿态：${esc(poseTag)}<br>两端主导骨：<b>${esc(r.domA || '—')}</b> | <b>${esc(r.domB || '—')}</b>`
      + (r.domA !== r.domB ? `<div class="warn">两端不同骨 → 错绑/边界嫌疑</div>` : '')
      + attrib
    : `<div class="t">接缝滑移 ${r.mm}mm · ${r.same ? '同壳（可见裂口）' : '跨件'}</div>`
      + `姿态：${esc(poseTag)}<br>两侧主导骨：<b>${esc(r.domA || '—')}</b> | <b>${esc(r.domB || '—')}</b>`;
  tip.style.display = 'block';
  tip.style.left = Math.min(e.clientX + 14, innerWidth - 300) + 'px';
  tip.style.top = (e.clientY + 14) + 'px';
});

/* ---------- 相机取景 & 循环 ---------- */
function resize() {
  const rect = canvas.parentElement.getBoundingClientRect();
  const w = Math.max(120, Math.floor(rect.width));
  const h = Math.max(120, Math.floor(rect.height));
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
addEventListener('resize', resize); resize();

window.__V = {
  counts: () => ({
    records: current.length,
    def: defLines ? defLines.geometry.attributes.position.count / 2 : 0,
    seam: seamLines ? seamLines.geometry.attributes.position.count / 2 : 0,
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
renderSourcesHook();   // 首屏的 renderSources 跑在 loadJson 之前，DATA/归属注记要按真数据重画一次（R13-F7）
renderer.setAnimationLoop(() => { controls.update(); renderer.render(scene, camera); });
console.log('defect data:', DATA, D);
