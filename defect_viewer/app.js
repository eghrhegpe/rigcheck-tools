// defect_viewer 主模块——从 index.html 内联抽出（2026-11-29，docs/105b：内联语法错误=整页假死无报错）
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const q = new URLSearchParams(location.search);
const DATA = q.get('data') || '/_rigcheck/reports/defect_congyu_textured.json';
const $ = id => document.getElementById(id);

// DATA 容错：404/坏 json 不再白屏——降级为空数据 + 在缺陷页 stats 里写明
let D;
try {
  $('stats').textContent = '正在加载数据…（defect json 可达数 MB）';
  const r = await fetch(DATA);
  if (!r.ok) throw new Error('HTTP ' + r.status);
  D = await r.json();
} catch (e) {
  D = { poses: [], positions: [], triangles: [], edges: [], severity: [], components: [],
        seam_pairs_total: 0, gate_mm: 9, load_error: String(e) };
  $('stats').textContent = `⚠ 数据加载失败：${DATA}（${e}）。请到「数据源」选可用项。`;
}
const gate = D.gate_mm;
D.poses = D.poses || [];            // 缺 poses 键的旧/坏数据归一化，防 TypeError 白屏
// 非 defect 导出（体检/轮廓对照等 B 层读数）没有网格键，全补缺省——后面 geometry 代码才不会炸
for (const k of ['positions', 'triangles', 'edges', 'uvs', 'severity', 'components', 'textures']) {
  if (D[k] == null) D[k] = [];
}
// mm/gate 四档色阶（与热力条同语义），文字侧/数据源卡共用
const sevCss = mm => mm == null ? 'var(--dim)'
  : mm < gate*2 ? '#ffd23f' : mm < gate*4 ? '#ff8c42' : mm < gate*8 ? '#e5484d' : '#ff7bd5';
// datasources 与 DATA 并行拉（原先串行多等一次 RTT）
const _metasP = fetch('/api/datasources').then(r => r.ok ? r.json() : null).catch(() => null);

/* ---------- 编排（A+B 融合：rail 切换 + topbar 徽章/选择器 + 抽屉 + 底栏） ---------- */
let curAsset = null, curNext = '';
const PANESET = ['assets', 'intake', 'defect', 'src', 'refimg', 'help'];
function showPane(k) {
  document.querySelectorAll('#rail button').forEach(x => x.classList.toggle('active', x.dataset.tab === k));
  for (const p of PANESET) $('pane-' + p).style.display = (p === k) ? '' : 'none';
}
document.querySelectorAll('#rail button').forEach(b => b.onclick = () => {
  showPane(b.dataset.tab);
  if (b.dataset.tab === 'refimg') renderRefImg();
});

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
const _riCache = {};    // {dir: refimgs} 同页刷新时复用，避免每次切资产重扫盘
let _riOutfit = null;   // 当前选中服装 tab（切资产时复位）
let _riLastDir = null;  // 记录 _riOutfit 所属资产：同资产点 tab 不复位，换资产才回主服装
async function renderRefImg() {
  const dir = curAsset?.dir || $('gasset').value;
  $('refimgAsset').textContent = dir && !dir.startsWith('—') ? dir : '未选资产（顶栏选一个）';
  const grid = $('refimgGrid');
  if (!dir || dir.startsWith('—')) { grid.innerHTML = '<div class="irep">先在顶栏选择资产。</div>'; return; }
  let g = _riCache[dir];
  if (!g) {
    g = await fetch('/api/refimgs?dir=' + encodeURIComponent(dir)).then(r => r.json()).catch(() => null);
    if (g) _riCache[dir] = g;
  }
  if (!g) { grid.innerHTML = '<div class="irep">⚠ 参考图接口不可达。</div>'; return; }
  if (_riLastDir !== dir) { _riOutfit = null; _riLastDir = dir; }   // 切资产时复位；点 tab（同资产）不复位
  const outfits = Object.keys(g.auth || {});
  // 主服装 = 有原始立绘的那套；单服装存量归「默认」
  const primary = g.primary || outfits[0];
  const active = _riOutfit || primary || outfits[0];
  const a = active ? (g.auth[active] || {}) : {};
  const item = (it, role, promote, outfitTag) =>
    `<figure style="margin:0; min-width:150px">
      <img src="${it.url}" style="width:100%; height:150px; object-fit:contain; background:#0b0d10; border-radius:4px"
        onerror="this.style.borderColor='#e5484d'">
      <figcaption style="font-size:10px; color:var(--dim); margin-top:2px; display:flex; justify-content:space-between; gap:4px">
        <span style="overflow:hidden; text-overflow:ellipsis; white-space:nowrap" title="${it.rel}">${it.name}</span>
        ${promote ? `<button onclick="window.promoteRef('${dir}','${role}','${it.rel.replace(/'/g,"\\'")}',this,'${(outfitTag||'').replace(/'/g,"\\'")}')"
          style="font-size:10px; padding:0 4px; background:#2b3948; color:#9fc0e8; border:1px solid #3a4656; border-radius:3px; cursor:pointer"
          title="晋升为权威登记（写 asset.json ${outfitTag ? 'refs.outfits' : 'refs'}${g.has_asset_json ? '' : '，该资产暂无 asset.json 只拷图'}）">⇡</button>` : ''}
      </figcaption></figure>`;
  const slot = (role) => {
    const [label, hint] = ROLE_LABEL[role];
    const aArr = a[role] || [], gu = g.guess ? (g.guess[role] || []) : [];
    const aHtml = aArr.map(it => item(it, role, false)).join('');
    const gHtml = gu.map(it => item(it, role, true, active)).join('');
    const missing = !aArr.length && !gu.length;
    return `<div style="flex:1; min-width:170px">
      <div style="font-size:12px; color:${aArr.length ? '#7bd88f' : gu.length ? '#9fc0e8' : 'var(--dim)'}; margin-bottom:4px">
        ${label}${missing ? '（缺）' : ''}${aArr.length ? ` · 权威 ${aArr.length}` : ''}${gu.length ? ` · 推测 ${gu.length}` : ''}</div>
      <div style="display:flex; gap:8px; flex-wrap:wrap">
        ${aHtml}${gHtml}
        ${missing ? `<div style="color:#5a4a2a; font-size:11px; padding:8px; border:1px dashed #3a3320; border-radius:4px; width:100%">${hint}</div>` : ''}
      </div></div>`;
  };
  const tabs = outfits.length > 1 ?
    `<div style="display:flex; gap:6px; margin-bottom:8px; flex-wrap:wrap">
      ${outfits.map(o => {
        const hasArt = ((g.auth[o]||{}).art||[]).length > 0;
        const on = o === active;
        return `<button onclick="_riPickOutfit('${o}')"
          style="font-size:11px; padding:2px 10px; cursor:pointer; border-radius:10px;
                 background:${on?'#2b3948':'#1a2029'}; color:${on?'#9fc0e8':'var(--dim)'};
                 border:1px solid ${on?'#3a4656':'#262d38'}">
          ${o}${hasArt?' ·主':''}</button>`;
      }).join('')}
      <span style="color:var(--dim); font-size:10px; align-self:center">服装层（refs.outfits，docs/138）</span></div>` : '';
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
    `<div style="margin-bottom:10px; padding:8px; background:#12161c; border:1px solid #232a35; border-radius:6px">
       <div style="font-size:11px; color:#7bd88f; margin-bottom:6px">主服装指针（顶层 refs${g.has_outfits ? '，overlay 用它做轮廓对照底' : ''}）</div>
       <div style="display:flex; gap:8px; flex-wrap:wrap">${REF_ORDER.map(r => (topList[r]||[]).map(it => item(it, r, false)).join('')).join('')}</div>
     </div>` : '';
  grid.innerHTML =
    `${tabs}${top}` +
    `<div style="display:flex; gap:8px; flex-wrap:wrap; margin-bottom:6px">${REF_ORDER.map(slot).join('')}</div>` +
    `<div style="color:var(--dim); font-size:11px; margin-top:8px">
      权威 = <b style="color:#7bd88f">asset.json.refs${g.has_outfits ? '.outfits.&lt;服装&gt;' : ''}</b>（绿）· 推测 = <b style="color:#9fc0e8">文件名启发式</b>（蓝，点 ⇡ 晋升登记）·
      ${g.has_asset_json ? '该资产已有 asset.json' : '<span class="warn">该资产无 asset.json（推测图晋升只拷图，需先绑定出库建 asset.json 再落 refs）</span>'}</div>`;
}
window._riPickOutfit = (o) => { _riOutfit = o; _riLastDir = curAsset?.dir || $('gasset').value; renderRefImg(); };
window.promoteRef = async (dir, role, rel, btn, outfit) => {
  // 推测图晋升：outfit 有 → 拷入 <outfit>/参考图/<固定槽位>/ 写 refs.outfits（docs/138）；无 → 顶层 refs 存量行为
  const out = $('anaout');
  if (out) { out.style.display = 'block'; out.textContent = '登记中：' + rel + (outfit ? ' → ' + dir + '/' + outfit + '/参考图/' : ' → ' + dir + '/参考图/'); }
  const r = await fetch('/api/ref-art', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ dir, role, rel, outfit: outfit || '' }) }).then(x => x.json()).catch(e => ({ error: String(e) }));
  if (out) out.textContent = (r.ok ? '✓ ' : '⚠ ') + (r.note || r.error || r.rel);
  delete _riCache[dir];
  renderRefImg();
};

const metas = await _metasP;
const apiOK = metas !== null;
if (apiOK) {
  const sel = $('srcsel');
  const fmt = n => n >= 1e6 ? (n/1e6).toFixed(1)+'M' : n >= 1e4 ? (n/1e3).toFixed(1)+'k' : (n??0).toLocaleString();
  sel.innerHTML = metas.map(m => {
    // 下拉只留「名字 + 状态」，详情看数据源卡片页（原生 option 不换行，长串会溢出）
    // 非 defect 导出（体检/轮廓对照等 B 层读数）标明类型，别用误导的「0姿态·最坏0mm」
    const KIND_TAG = { overlay: '轮廓对照读数', intake: '进门体检读数', misc: '读数' };
    const tag = m.error ? '⚠ 数据损坏'
      : m.kind && m.kind !== 'defect' ? `〔${KIND_TAG[m.kind] || '读数'}·不可渲染〕`
      : `${m.poses||0}姿态·最坏${m.sev_max??'?'}mm`;
    return `<option value="${m.file}" ${m.file===DATA?'selected':''}>${m.name}（${tag}）</option>`;
  }).join('');
  sel.onchange = () => { location.search = '?data=' + sel.value + (curAsset ? '&asset=' + encodeURIComponent(curAsset.dir) : ''); };
  // 数据源 rail 页：最坏 mm 上色阶色，坏数据源可点但带警告
  $('srcGrid').innerHTML = metas.length ? metas.map(m => {
    const td = m.tex_dims;
    const texInfo = td ? ` · 贴图 ${td.w}×${td.h}${td.pow2 ? '' : ' <span class="warn">⚠ 非2的幂</span>'}` : '';
    const KIND_TAG = { overlay: '轮廓对照', intake: '进门体检', misc: '读数' };
    const kindTag = m.kind && m.kind !== 'defect' ? `<b>[${KIND_TAG[m.kind] || '读数'}]</b> ` : '';
    const meta = m.error ? `<span class="warn">⚠ ${m.error.slice(0,80)}</span>`
      : m.kind && m.kind !== 'defect'
        ? `${m.poses||0}姿态 · ${m.kb}KB · <span style="color:var(--dim)">非缺陷导出，点开无网格可渲</span>`
      : `${m.poses||0}姿态 · ${m.uv?fmt(m.uv)+' UV':'无UV'} · ${m.textures||0}贴图${texInfo} · <b style="color:${sevCss(m.sev_max)}">${m.sev_max??'?'}mm</b> · ${m.kb}KB`;
    return `<div class="irep" style="cursor:pointer" data-f="${m.file}" data-bad="${m.error?1:0}" data-kind="${m.kind||'defect'}">
      <div class="ih">${kindTag}${m.name}</div><span style="color:var(--dim)">${meta}</span></div>`;
  }).join('') : '<div class="irep">暂无 defect 数据。先到「进门分析」粘 .glb 路径跑「出 defect 数据」。</div>';
  $('srcGrid').querySelectorAll('.irep').forEach(el => el.onclick = () => {
    if (el.dataset.bad === '1') { el.querySelector('.ih').textContent += '（⚠ 已损坏，加载会失败）'; return; }
    if (el.dataset.kind && el.dataset.kind !== 'defect' && !confirm('这不是缺陷导出（无网格快照），3D 视口会是空白。仍要打开吗？')) return;
    location.search = '?data=' + el.dataset.f + (curAsset ? '&asset=' + encodeURIComponent(curAsset.dir) : '');
  });

  const out = $('anaout');
  const show = (txt, warn) => { out.style.display = 'block';
    out.innerHTML = txt.split('\n').map(l => l.startsWith('⚠') ? `<span class="warn">${l}</span>` : l).join('\n'); };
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
      show('✓ 已生成 ' + r.out + '\n' + r.log);
      const owner = (stat?.assets || []).find(a => a.files?.glb?.path?.toLowerCase() === path().toLowerCase());
      location.search = '?data=' + r.out +
        (owner ? '&asset=' + encodeURIComponent(owner.dir) : '');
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
      show('✓ 已生成 ' + r.out + '\n' + r.log);
      const owner = (stat?.assets || []).find(a => a.files?.glb?.path?.toLowerCase() === path().toLowerCase());
      location.search = '?data=' + r.out +
        (owner ? '&asset=' + encodeURIComponent(owner.dir) : '');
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
      if (r.ok) { $('refartpath').value = ''; const f = await fetch('/api/status?force=1'); await f.json(); }
    } catch (e) { show('⚠ 请求失败：' + e); }
  };

  async function loadIntake() {
    const items = await (await fetch('/api/intake')).json();
    $('intakeGrid').innerHTML = items.map(m => {
      const warns = m.text.split('\n').filter(l => l.startsWith('⚠'));
      const first = m.text.split('\n')[0] || m.name;
      return `<div class="irep" data-t="${encodeURIComponent(m.text.slice(0, 8000))}">
        <div class="ih">${first.replace('intake 进门分析: ', '').slice(0, 80)}
          ${warns.length ? `<span class="warn">⚠${warns.length}</span>` : '✓'}</div>
        ${warns.map(w => w.replace(/</g,'&lt;')).join('<br>') || '<span style="color:#7bd88f">无风险</span>'}
      </div>`;
    }).join('');
    $('intakeGrid').querySelectorAll('.irep').forEach(el => el.onclick = () => {
      if (!el.classList.contains('open')) { el.classList.add('open'); return; }  // 先展开，再点才全文到输出框
      show(decodeURIComponent(el.dataset.t));
    });
  }
  loadIntake();

  /* ---- 资产总览 pane（run.py status 机读数据直出）+ topbar 徽章/选择器 + 抽屉 + 底栏 ---- */
  const stat = await fetch('/api/status').then(r => r.json()).catch(() => null);
  const ag = $('assetGrid');
  if (stat && stat.assets) {
    const bySt = k => stat.assets.filter(a => (a.status || 'MISSING').toUpperCase() === k).length;
    $('pill-p').innerHTML = `PASS <b>${bySt('PASS')}</b>`;
    $('pill-w').innerHTML = `超标 <b>${bySt('PASS_WITH_LIMITS')}</b>`;
    $('pill-m').innerHTML = `缺文件 <b>${bySt('MISSING')}</b>`;
    $('pill-r').innerHTML = `红 <b>${bySt('BLOCKED') + bySt('FAIL')}</b>`;
    $('statGen').textContent = 'status @ ' + stat.generated.slice(5, 19);   // 徽章数据时点露出，防过期误读
    $('astatus').innerHTML =
      `${stat.assets.length} 资产 ｜ 红 ${stat.red?.length ?? stat.red ?? 0} 黄 ${stat.yellow?.length ?? stat.yellow ?? 0}` +
      ` ｜ status.json ${stat.generated}` +
      ((stat.md_dangling || []).length
        ? `<br><span class="warn">⚠ 文档悬空引用 ${stat.md_dangling.length} 处（run.py status 可看明细）</span>` : '');
    const cardOf = a => {
      const st = (a.status || 'MISSING').toUpperCase();
      const glb = a.files?.glb?.exists ? `GLB ${a.files.glb.mb}MB` : 'GLB 缺';
      const meta = `${a.tri ? a.tri.toLocaleString()+' tri' : ''}${a.joints ? ' · '+a.joints+' joints' : ''}\n${glb}${a.known_limits_n ? ' · known_limits ' + a.known_limits_n : ''}`;
      const acts = (a.actions || []).join('\n');
      // 「缺陷定位」按钮只指向 defect 类数据（overlay/体检读数不是渲染对象）
      const match = metas.find(m => (m.kind || 'defect') === 'defect' && (() => {
        const nm = m.name.replace('defect_', '').replace('.json', '');
        return nm.includes(a.asset_id) || a.asset_id.includes(nm) ||
               nm.includes(a.asset_id.split('_')[0]);
      })());
      const tok = a.asset_id.split('_')[0];      // congyu_tripo → congyu
      const shot = (stat.shots_dirs || []).find(s => s.includes(tok) || s.includes(a.dir.split('-').pop()));
      // 富化块: deform 摘要行 + anim sparkline + known_limits/reasons/版本链折叠
      const ds = a.deform_summary;
      const dsum = ds ? `<div class="dsum">形变 <b>${ds.poses_run}</b> 跑 · 最坏 <b>${ds.worst_bone}</b> <b>${ds.worst_mm}</b>mm</div>` : '';
      const anim = a.anim_summary || {};
      const spark = Object.keys(anim).length ? `<div class="spark">${Object.values(anim)
          .map(v => `<i style="height:${Math.max(8, Math.round(v.max_mm / (gate||9) * 10))}px" title="最坏帧 ${v.worst_frame} · ${v.max_mm}mm · ${v.frames}帧"></i>`).join('')}
        </div><div class="spark-l">动作超标概览（柱高=max_mm/gate）· 最坏 <b>${Math.max(...Object.values(anim).map(v=>v.max_mm)).toFixed(1)}mm</b></div>` : '';
      const vers = (a.versions || []).map(v =>
        `<div>S${v.stage} ${v.name}${v.referenced ? ' <span style="color:#7bd88f">在链</span>' : ''}</div>`).join('');
      const det = (a.known_limits?.length || a.reasons?.length || vers) ? `<details>
        <summary>体检详情（known_limits / 超标原因 / 版本链）</summary>
        ${(a.reasons||[]).map(r => `<div class="lim" style="color:#ffb347">${r.replace(/</g,'&lt;')}</div>`).join('')}
        ${(a.known_limits||[]).map(l => `<div class="lim">${String(l).replace(/</g,'&lt;')}</div>`).join('')}
        ${vers}
      </details>` : '';
      return `<div class="acard" data-dir="${a.dir}">
        <h3>${a.dir}</h3>
        <span class="st ${st}">${({PASS:'● 通过',PASS_WITH_LIMITS:'▲ 超标',BLOCKED:'■ 阻断',FAIL:'■ 失败',MISSING:'○ 缺文件'})[st] || st}</span>
        <span style="color:var(--dim);font-size:11px;">指针 S${a.pointer ?? '—'}</span>
        <div class="meta">${meta}</div>
        ${dsum}${spark}
        ${acts ? `<div class="next">${acts.replace(/</g,'&lt;')}</div>` : ''}
        ${det}
        <div class="abtns">
          ${match ? `<button data-d="${match.file}" data-dir="${a.dir}" onclick="window.gotoDefect(this.dataset.d,this.dataset.dir)">缺陷定位</button>` : ''}
          ${a.files?.glb?.exists ? `<button data-p="${a.files.glb.path}" onclick="postPath(this)">进门分析</button>` : ''}
          <button onclick="window.openRefImg('${a.dir.replace(/'/g,"\\'")}')">▣ 参考图页</button>
        </div>
        ${a.art
          ? `<img class="art" src="${a.art}" style="display:block; object-fit:contain; height:120px; background:#0b0d10; cursor:pointer"
               title="${a.art_reg ? '基准立绘（已登记 refs.character_art）' : '三视图目录启发式找到的立绘（未登记，可在「进门分析」登记）'} · 点开参考图页"
               onclick="window.openRefImg('${a.dir.replace(/'/g,"\\'")}')"
               onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'ph',textContent:'立绘文件丢失'}))">`
          : shot ? `<img src="/_rigcheck/reports/${shot}/${shot.replace(/^shots_/, '')}_grid.png" title="模型三视图渲图（该资产未登记基准立绘）" onerror="this.style.display='none'" onload="this.style.display='block'">`
          : '<div class="ph">无立绘</div>'}
      </div>`;
    };
    ag.innerHTML = stat.assets.map(cardOf).join('');
    // 右栏抽屉：缩略图网格，点选 = 选中资产（底栏/全局选择器联动；有 defect 数据则载入）
    const shrink = s => { s = s.replace('千恋万花-', '').replace('永不枯萎的世界与终焉之花-', '');
      return s.length > 12 ? s.slice(0, 7) + '…' + s.slice(-4) : s; };
    $('drawerGrid').innerHTML = stat.assets.map(a => {
      const tok = a.asset_id.split('_')[0];
      const shot = (stat.shots_dirs || []).find(s => s.includes(tok) || s.includes(a.dir.split('-').pop()));
      return `<div class="ditem" data-dir="${a.dir}" title="${a.dir}（S${a.pointer ?? '—'}·${a.status}）">
        ${shot ? `<img src="/_rigcheck/reports/${shot}/${shot.replace(/^shots_/, '')}_grid.png" onerror="this.remove()" onload="this.style.display='block'">` : '<div class="ph">无图</div>'}
        ${shrink(a.dir)}<br><span style="font-size:10px">S${a.pointer ?? '—'}</span></div>`;
    }).join('');
    // 全局资产选择器
    $('gasset').innerHTML = '<option>— 选择资产 —</option>' +
      stat.assets.map(a => `<option value="${a.dir}">${a.dir}（S${a.pointer ?? '—'}·${a.status}）</option>`).join('');
    const findAsset = dir => stat.assets.find(a => a.dir === dir);
    window.setAsset = (dir, jump) => {
      curAsset = findAsset(dir);
      if (!curAsset) return;
      $('bbAsset').textContent = `当前资产：${dir} · S${curAsset.pointer ?? '—'} · ${curAsset.status}`;
      const acts = curAsset.actions || [];
      curNext = acts[0] || '';
      $('bbNext').textContent = curNext ||
        (acts.length ? '' : (curAsset.status || '').startsWith('PASS') ? '（PASS：无待办命令）' : '（无 actions）');
      $('bbNext').dataset.more = acts.length > 1 ? `+${acts.length - 1} 条` : '';
      $('gasset').value = dir;
      document.querySelectorAll('.ditem').forEach(d => d.classList.toggle('sel', d.dataset.dir === dir));
      document.querySelectorAll('.acard').forEach(c => c.classList.toggle('sel', c.dataset.dir === dir));
      // 精确匹配优先，首段前缀只作回退（防同前缀跨资产串味）；只在 defect 类里找——
      // overlay/animdefect/体检读数不是渲染对象，混进来就是「下拉与 3D 打架」
      const nm = curAsset.asset_id;
      const defectMetas = metas.filter(m => (m.kind || 'defect') === 'defect');
      const exact = defectMetas.find(m => m.name.replace('defect_', '').replace('.json', '') === nm);
      const match = exact || defectMetas.find(m => {
        const k = m.name.replace('defect_', '').replace('.json', '');
        return k.includes(nm) || nm.includes(k) || k.includes(nm.split('_')[0]);
      });
      // srcsel 如实反映当前加载的 DATA，永不偷换——资产匹配只在 jump='defect' 时导航
      const curMeta = metas.find(m => m.file === DATA);
      if (curMeta) $('srcsel').value = curMeta.file;
      if (jump === 'defect') {
        if (match && match.file !== DATA)
          location.search = '?data=' + match.file + '&asset=' + encodeURIComponent(dir);
        else {
          showPane('defect');
          if (!match) $('bbNext').dataset.noDefect =
            $('stats').textContent = `当前资产无 defect 数据；3D 显示的是 ${DATA.split('/').pop()}`;
        }
      } else if ($('pane-refimg') && $('pane-refimg').style.display !== 'none') renderRefImg();
      if (jump === 'reload') location.search =
        '?data=' + DATA + '&asset=' + encodeURIComponent(dir);
    };
    $('drawerGrid').querySelectorAll('.ditem').forEach(d =>
      d.onclick = () => window.setAsset(d.dataset.dir, 'defect'));
    $('gasset').onchange = e => window.setAsset(e.target.value, 'reload');
    // URL 带了 asset 参数（刷新/跳转后恢复底栏上下文）
    const preDir = q.get('asset');
    if (preDir && findAsset(preDir)) window.setAsset(preDir, null);
    window.gotoDefect = (f, dir) => location.search =
      '?data=' + f + (dir ? '&asset=' + encodeURIComponent(dir) : '');
    // 立绘缩略图点击 → 进该角色的参考图页（设计意图整页视图），不换 3D 数据
    window.openRefImg = (dir) => {
      if (findAsset(dir)) window.setAsset(dir, null);
      showPane('refimg');
      renderRefImg();
    };
    $('btnDrawer').onclick = () => {
      const d = $('drawer'); d.classList.toggle('closed');
      $('btnDrawer').textContent = d.classList.contains('closed') ? '资产库 ◂' : '收起 ▸';
    };
    $('drawerToggle').onclick = () => $('btnDrawer').onclick();
    $('btnCopy').onclick = async () => {
      if (!curNext) { $('bbNext').textContent = '该资产无下一步命令（PASS 或待生成）'; return; }
      try { await navigator.clipboard.writeText(curNext); }
      catch { const ta = document.createElement('textarea'); ta.value = curNext;
        document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove(); }
      $('btnCopy').textContent = '✓ 已复制'; setTimeout(() => $('btnCopy').textContent = '📋 复制下一步命令', 1500);
    };
  } else {
    $('astatus').textContent = stat?.error || 'status 数据不可用（裸 http.server 无 /api）';
    for (const id of ['pill-p', 'pill-w', 'pill-m', 'pill-r']) $(id).innerHTML = '—';
    $('statGen').textContent = '';
  }
  window.postPath = btn => {
    showPane('intake');
    $('anapath').value = btn.dataset.p;
    $('btnQuick').click();
  };
} else {
  $('astatus').textContent = '裸 http.server 模式：仅缺陷定位可用；正式启动请用 python _rigcheck\\viewer_serve.py';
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
scene.background = new THREE.Color(0x14171c);
const camera = new THREE.PerspectiveCamera(45, 1, 0.05, 50);
const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
scene.add(new THREE.HemisphereLight(0xdfe8f2, 0x2a2622, 1.1));
const sun = new THREE.DirectionalLight(0xffffff, 1.4);
sun.position.set(1.5, 2.5, 1.2);
scene.add(sun);
const grid = new THREE.GridHelper(2, 20, 0x2a323d, 0x20262e);
scene.add(grid);

/* ---------- 快照网格（positions/triangles 由探针导出，坐标 = glTF Y-up 世界系） ---------- */
const pos = new Float32Array(D.positions.flat());
const posAttr = new THREE.BufferAttribute(pos, 3);
const geo = new THREE.BufferGeometry();
geo.setAttribute('position', posAttr);
geo.setIndex(D.triangles.flat());
geo.computeVertexNormals();
geo.computeBoundingBox();
const bb = geo.boundingBox, center = bb.getCenter(new THREE.Vector3());
const radius = bb.getSize(new THREE.Vector3()).length() / 2;

// 顶点热力色（severity：导出姿态里的最大边长增量）
const sevArr = D.severity;
const heat = new Float32Array(sevArr.length * 3);
for (let i = 0; i < sevArr.length; i++) {
  const c = sevArr[i] <= gate ? new THREE.Color(0x3a5c46) : sevColor(sevArr[i]);
  heat[i * 3] = c.r; heat[i * 3 + 1] = c.g; heat[i * 3 + 2] = c.b;
}
const heatAttr = new THREE.BufferAttribute(heat, 3);
geo.setAttribute('color', heatAttr);

const matClay = new THREE.MeshStandardMaterial({ color: 0x9aa3ad, roughness: .85, metalness: 0, flatShading: true,
  polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2 });
const matHeat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: .85, metalness: 0, flatShading: true,
  polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2 });
const mesh = new THREE.Mesh(geo, matClay);
scene.add(mesh);

// ---- UV+贴图 面板 (2026-11-29 补: 贴图底 + UV 三角线框按连通块着色) ----
const uvChk = document.getElementById('tUv'), uvPanel = document.getElementById('uvpanel');
let uvReady = false;
uvChk.addEventListener('change', () => {
  uvPanel.style.display = uvChk.checked ? 'block' : 'none';
  if (uvChk.checked && !uvReady) drawUV();
});
function drawUV() {
  const cv = document.getElementById('uvcv'), ctx = cv.getContext('2d');
  ctx.fillStyle = '#0b0d10'; ctx.fillRect(0, 0, cv.width, cv.height);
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

// 连通块着色（structure 模式主视图；碎块诊断 = 每块一色）
let compAttr = null;
if (D.components && D.components.length === D.n_verts) {
  const cc = new Float32Array(D.components.length * 3);
  const tmp = new THREE.Color();
  for (let i = 0; i < D.components.length; i++) {
    tmp.setHSL((D.components[i] * 0.618033988749895) % 1, .5, .6);
    cc[i * 3] = tmp.r; cc[i * 3 + 1] = tmp.g; cc[i * 3 + 2] = tmp.b;
  }
  compAttr = new THREE.BufferAttribute(cc, 3);
}
if (!compAttr) $('tComp').disabled = true;

// 真实拓扑线框：edges 是 me.edges——四边面源不含对角线，四边形显示为四边形
const wireGeo = new THREE.BufferGeometry();
wireGeo.setAttribute('position', posAttr);
wireGeo.setIndex(D.edges.flat());
const wire = new THREE.LineSegments(wireGeo,
  new THREE.LineBasicMaterial({ color: 0x5a6673, transparent: true, opacity: .5 }));
wire.visible = false;
scene.add(wire);

// ---- 变形形态层（2026-11-29 补）：最坏前 N 姿态的变形位置快照，与 rest 同一套
//      edges 索引 + 顶点序，只换 position 属性 → 无朝向/顺序错位；纯渲染不算指标。----
const posedPos = new Float32Array(pos);   // 默认与 rest 同位（防止空快照时画错位）
const posedGeo = new THREE.BufferGeometry();
posedGeo.setAttribute('position', new THREE.BufferAttribute(posedPos, 3));
posedGeo.setIndex(D.edges.flat());
const posed = new THREE.LineSegments(posedGeo,
  new THREE.LineBasicMaterial({ color: 0x7ec8e3, transparent: true, opacity: .85 }));
posed.visible = false;
scene.add(posed);
let posedSrc = -1;                         // 当前 posed 位置对应的姿态索引（-1=rest）
let linePosArr = pos;                      // 叠加线的位置源：变形层开时跟随快照，否则 rest
function setPosed(i) {
  if (i >= 0 && i < D.poses.length && D.poses[i].posed_positions) {
    const arr = new Float32Array(D.poses[i].posed_positions.flat());
    posedGeo.setAttribute('position', new THREE.BufferAttribute(arr, 3));
    linePosArr = arr;
    posedSrc = i;
  } else {
    posedGeo.setAttribute('position', posAttr);
    linePosArr = pos;
    posedSrc = -1;
  }
}

/* ---------- 姿态记录展平（列表项 → 线段记录） ---------- */
/* 动作模式（anim_defect_export）自带 label（"动作名 · 帧12"），优先用它 */
const poseLabel = p => p.label ? p.label
                              : p.pose ? `${p.pose} ${p.axis}${p.deg > 0 ? '+' : ''}${p.deg}°`
                              : `${p.bone} ${p.axis}${p.deg > 0 ? '+' : ''}${p.deg}°`;
const allRecords = [];   // {a,b,mm,domA,domB,type,pose,same}
for (const p of D.poses) {
  for (const [a, b, mm, dA, dB] of p.edges)
    allRecords.push({ a, b, mm, domA: dA, domB: dB, type: 'deform', pose: p });
  for (const [a, b, mm, same, dA, dB] of p.seam)
    allRecords.push({ a, b, mm, domA: dA, domB: dB, type: 'seam', pose: p, same });
}

/* ---------- 叠加层构建 ---------- */
let defLines = null, seamLines = null, current = [];
function rebuildOverlay() {
  for (const l of [defLines, seamLines]) if (l) { scene.remove(l); l.geometry.dispose(); }
  const selAll = $('tAll').checked;
  const pick = selAll ? allRecords
    : allRecords.filter(r => r.pose === D.poses[selPose]);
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
  if (defLines) scene.add(defLines);
  if (seamLines) scene.add(seamLines);
}

/* ---------- UI ---------- */
const seamMms = allRecords.filter(r => r.type === 'seam').map(r => r.mm);
const seamWorst = seamMms.length ? Math.max(...seamMms).toFixed(1) + 'mm' : '—';
if (D.load_error) {
  $('stats').textContent = `⚠ 数据加载失败：${DATA}。请到「数据源」选可用项。`;
} else if (!D.positions || !D.positions.length) {
  // 非缺陷导出（体检/轮廓对照等 B 层读数被直接打开）：无网格快照，别给一屏 NaN
  $('stats').innerHTML = `<div class="row"><span>数据</span><b style="font-weight:400">${DATA.split('/').pop()}</b></div>` +
    `<span class="warn">⚠ 这不是缺陷导出（无网格/姿态快照），3D 视口与 UV 面板无内容。缺陷数据 = 数据源页带「姿态·最坏 mm」的项。</span>`;
} else {
  // 网格行 label/value：数字走白，单位走 dim，扫读不再逐字找
  const row = (k, v, u) => `<div class="row"><span>${k}</span><b>${v}${u ? `<i> ${u}</i>` : ''}</b></div>`;
  $('stats').innerHTML =
    `<div class="row"><span>数据</span><b style="font-weight:400">${(D.glb || D.source || '').split(/[\\/]/).pop()}${D.mode === 'structure' ? '（结构模式）' : ''}</b></div>` +
    row('gate', gate, 'mm（身高 ' + D.height_m + 'm × 0.9%）') +
    row('顶点', D.n_verts.toLocaleString()) +
    row('连通块', D.component_count ?? '—') +
    row('接缝对（静息）', D.seam_pairs_total.toLocaleString()) +
    row('最坏滑移', seamWorst) +
    row('变形快照', D.poses.filter(p => p.posed_positions).length, '姿态（变形形态层）') +
    (D.poses.length
      ? row('导出姿态', `${D.poses.length}｜最坏 <span style="color:${sevCss(D.poses[0].max_mm)}">${D.poses[0].max_mm}</span>`,
            'mm / ' + D.poses[0].over + ' 边')
      : `<div class="row"><span>导出姿态</span><b style="font-weight:400">无（结构模式）</b></div>`);
}

let selPose = 0;
const list = $('list');
D.poses.forEach((p, i) => {
  const r = p.max_mm / gate;
  const bg = r < 2 ? '#3a331d' : r < 4 ? '#3d2417' : r < 8 ? '#3a1d1d' : '#3a1430';
  const fg = r < 2 ? '#ffd23f' : r < 4 ? '#ff8c42' : r < 8 ? '#e5484d' : '#ff7bd5';
  const div = document.createElement('div');
  div.className = 'pose';
  const topBone = (p.bones && p.bones.length) ? ` · 主骨 ${p.bones[0].bone}` : '';
  const seamTxt = (p.seam && p.seam.length) ? ` · 缝${p.seam.length}` : '';
  div.innerHTML = `<b>${poseLabel(p)}</b> <span class="m">${p.max_mm}mm<span class="r" style="background:${bg};color:${fg}">${r.toFixed(1)}×</span></span> <span class="o">· ${p.over} 边${seamTxt}${topBone}</span>`;
  div.onclick = () => { selPose = i; markSel(); if (!$('tAll').checked) rebuildOverlay(); focusWorst(p);
    // 变形形态层跟随选中姿态（无快照退 rest，不画错形）
    if ($('tPosed').checked) { setPosed(p.posed_positions ? i : -1); rebuildOverlay(); } };
  list.appendChild(div);
});
function markSel() { [...list.children].forEach((el, i) => el.classList.toggle('sel', i === selPose)); }
markSel();

function focusWorst(p) {
  const rec = p.edges[0];
  if (!rec) return;
  const mid = new THREE.Vector3((pos[rec[0] * 3] + pos[rec[1] * 3]) / 2,
    (pos[rec[0] * 3 + 1] + pos[rec[1] * 3 + 1]) / 2, (pos[rec[0] * 3 + 2] + pos[rec[1] * 3 + 2]) / 2);
  const dir = camera.position.clone().sub(controls.target).normalize();
  controls.target.copy(mid);
  camera.position.copy(mid).add(dir.multiplyScalar(radius * .55));
}

/* ---------- 开关 ---------- */
$('tMesh').onchange = e => mesh.visible = e.target.checked;
function applySurface() {
  const useComp = $('tComp').checked && compAttr;
  geo.setAttribute('color', useComp ? compAttr : heatAttr);
  mesh.material = ($('tHeat').checked || useComp) ? matHeat : matClay;
}
$('tHeat').onchange = applySurface;
$('tComp').onchange = applySurface;
$('tWire').onchange = e => wire.visible = e.target.checked;
$('tDef').onchange = $('tSeam').onchange = () => rebuildOverlay();
$('tAll').onchange = () => rebuildOverlay();
// 变形形态：有快照的姿态自动切过去，无快照的资产禁用开关
const hasPosed = D.poses.some(p => p.posed_positions);
if (!hasPosed) $('tPosed').disabled = true;
$('tPosed').onchange = e => {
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
    m.transparent = e.target.checked; m.opacity = e.target.checked ? .3 : 1;
    m.depthWrite = !e.target.checked; m.needsUpdate = true;
  }
  grid.visible = !e.target.checked;
};

/* ---------- 拾取：屏幕空间最近叠加边 ---------- */
const tip = $('tip');
const marker = new THREE.Mesh(new THREE.SphereGeometry(radius * .012, 12, 8),
  new THREE.MeshBasicMaterial({ color: 0xffffff }));
marker.visible = false;
scene.add(marker);
let downXY = null;
canvas.addEventListener('pointerdown', e => downXY = [e.clientX, e.clientY]);
canvas.addEventListener('pointerup', e => {
  if (!downXY || Math.hypot(e.clientX - downXY[0], e.clientY - downXY[1]) > 4) return;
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
  if (!best) { tip.style.display = 'none'; marker.visible = false; return; }
  const r = best.r;
  marker.position.set((pos[r.a * 3] + pos[r.b * 3]) / 2, (pos[r.a * 3 + 1] + pos[r.b * 3 + 1]) / 2,
    (pos[r.a * 3 + 2] + pos[r.b * 3 + 2]) / 2);
  marker.visible = true;
  const poseTag = poseLabel(r.pose);
  const attrib = (r.pose.bones && r.pose.bones.length)
    ? '<div class="warn">本帧骨归因：' + r.pose.bones.slice(0, 4)
        .map(b => `<b>${b.bone}</b> ${b.acc_mm}mm/${b.edges}边`).join(' · ') + '</div>' : '';
  tip.innerHTML = r.type === 'deform'
    ? `<div class="t">形变超线边 ${r.mm}mm（${(r.mm / gate).toFixed(1)}×gate）</div>`
      + `姿态：${poseTag}<br>两端主导骨：<b>${r.domA || '—'}</b> | <b>${r.domB || '—'}</b>`
      + (r.domA !== r.domB ? `<div class="warn">两端不同骨 → 错绑/边界嫌疑</div>` : '')
      + attrib
    : `<div class="t">接缝滑移 ${r.mm}mm · ${r.same ? '同壳（可见裂口）' : '跨件'}</div>`
      + `姿态：${poseTag}<br>两侧主导骨：<b>${r.domA || '—'}</b> | <b>${r.domB || '—'}</b>`;
  tip.style.display = 'block';
  tip.style.left = Math.min(e.clientX + 14, innerWidth - 300) + 'px';
  tip.style.top = (e.clientY + 14) + 'px';
});

/* ---------- 相机取景 & 循环 ---------- */
camera.position.copy(center).add(new THREE.Vector3(radius * 1.1, radius * .35, radius * 1.5));
controls.target.copy(center);
function resize() {
  const h = innerHeight - 60;   // topbar 34 + bottombar 26
  renderer.setSize(innerWidth - 56, h, false);   // 左 rail 56px
  camera.aspect = (innerWidth - 56) / h;
  camera.updateProjectionMatrix();
}
addEventListener('resize', resize); resize();
rebuildOverlay();
renderer.setAnimationLoop(() => { controls.update(); renderer.render(scene, camera); });
window.__V = {
  counts: () => ({
    records: current.length,
    def: defLines ? defLines.geometry.attributes.position.count / 2 : 0,
    seam: seamLines ? seamLines.geometry.attributes.position.count / 2 : 0,
    defVisible: defLines ? defLines.visible : null,
    seamVisible: seamLines ? seamLines.visible : null,
  }),
  sampleDef: () => current.filter(r => r.type === 'deform').slice(0, 3)
    .map(r => ({ a: r.a, b: r.b, mm: r.mm,
      pa: [...pos.slice(r.a * 3, r.a * 3 + 3)], pb: [...pos.slice(r.b * 3, r.b * 3 + 3)] })),
};
console.log('defect data:', DATA, D);
