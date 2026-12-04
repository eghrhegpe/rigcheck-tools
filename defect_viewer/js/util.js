// defect_viewer 纯工具层（拆分第一批，docs/166 后续）——从 app.js 原样外提，行为零改动。
// 准入标准：不读模块顶层可变状态（D/stat/gate/curAsset…）、无副作用。
// 依赖状态的函数（sevCss/assetVisual/loadJson/paintStamp…）留在 app.js，别顺手搬进来。
// 边界细则（R38-F32）：状态**包装层**留 app.js，**纯本体**可以下移——sevCss 仍读闭包 gate，
// 但它只是 `sevHex(mm, g)` 的一层默认参数包装，档位/色值只有 util 这一处。
// 注意本文件的 import 图：只允许依赖浏览器全局（document/fetch）与 js/configs.js 的只读表，
// 不得反向 import app.js（configs.js 不 import 本文件，无环）。

import { SEV_HEX } from './configs.js';

// 文本一律过 esc() 再进 innerHTML（R13-F9）：资产名/文件名/探针原文里出现引号或尖括号时，
// 拼串版本会静默截断 DOM 或把文本当标签吃掉。
export const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
// 数值呈现统一到 0.01mm：探针给多少位就存多少位，界面不该把 20.736934591136905mm 原样吐出来
// （动作帧导出没有 round，静态姿态扫描已 round 到 0.01——两种读数在同一页看着像两种精度）。
export const fmtMm = v => (typeof v === 'number' ? String(Math.round(v * 100) / 100) : (v ?? '—'));
// 骨名两种形态：静态姿态扫描的 bones 是字符串数组（'DEF-spine'），
// 动作帧导出的是对象数组（{bone, acc_mm, edges, bbox}，anim_defect_export）。
// 只认一种就会在另一种读数上渲染出「[object Object]」或「undefinedmm/undefined边」。
export const boneName = b => (typeof b === 'string' ? b : (b && b.bone) || '');
// 图层开关 id 全集：URL 的 ?off= 与状态快照的 layers 都按这张表走（改开关清单只改这里）。
// 顺序 = index.html 里的勾选顺序，读数与快照都稳定。
// 744：tHeat/tComp/tSus 退出——表面着色改 dmode 单选组（?dmode= 承载，util 不读可变状态，
// 单选的读写留在 app.js），「未勾选快照」语义表达不了互斥单选；layers 只收真复选框。
export const TOGGLE_IDS = ['tMesh', 'tWire', 'tDef', 'tSeam', 'tXray', 'tPosed', 'tAll'];
// 着色单选值全集（与 index.html name=dmode 的 radio 一一对应；app.js setDMode 按它校验）
export const D_MODES = ['clay', 'heat', 'comp', 'sus'];

// 数据时点：读数/缓存的拉取时刻统一格式化，别让用户猜「这是刚跑的还是早上的」
// 用本地时间（toISOString 是 UTC，和 status 的 +08:00 差八小时，看着像昨天的数）
export const when = t => {
  if (!t) return '—';
  const d = new Date(t * 1000), p = n => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
};

// 非 defect 导出（体检/轮廓对照等 B 层读数）没有网格键，全补缺省——后面 geometry 代码才不会炸
export function normalizeD(d) {
  d.poses = d.poses || [];            // 缺 poses 键的旧/坏数据归一化，防 TypeError 白屏
  for (const k of ['positions', 'triangles', 'edges', 'uvs', 'severity', 'components', 'textures']) {
    if (d[k] == null) d[k] = [];
  }
  // pose 级字段同口径补缺省：旧/外来源读数缺 over 会让 `worst.over.toLocaleString()` 抛 TypeError
  // （整页半成品无报错）。max_mm 不补 0——「缺字段」要和「真 0mm」分得开，显示层走 fmtMm/ratioOf 给「—」。
  for (const p of d.poses) {
    if (p.over == null) p.over = 0;
    if (p.seam == null) p.seam = [];
    if (p.bones == null) p.bones = [];
  }
  // 195/F18：老读数缺 mode 字段（存量 defect_congyu_textured 数据显示「—」）：按 poses 数兜底
  // 判结构/形变。新导出器（defect_export.py:296 / anim_defect_export.py:214）恒带 mode，此处只为宽容旧件。
  if (d.mode == null) d.mode = d.poses.length ? 'deform' : 'structure';
  return d;
}

// 「最坏姿态」判据归显示层，不再假设 poses[0]（导出器目前按 max_mm 降序，但旧线/外来源不保证）。
// 返回 null 表示无姿态或全部缺 max_mm。
export const worstPose = ps => (ps || []).reduce(
  (m, p) => (typeof p?.max_mm === 'number' && (!m || p.max_mm > m.max_mm) ? p : m), null);

// mm/gate 比值呈现：缺 max_mm/gate 的读数不给 NaN×gate（defect_export 总是给，但历史读数未必）
export const ratioOf = (mm, g) => (typeof mm === 'number' && g ? (mm / g).toFixed(1) : '—');

/* mm/gate 四档色阶的本体（R38-F32）。**gate 是显式入参**，不是闭包变量：
   旧形态只有 app.js 里的 sevCss(mm)，阈值取自模块级 gate——同一行出现「数据来自 A、阈值来自 B」
   时无从分辨，而且闭包变量让它根本没法单测（这正是 F32 能活这么久的原因）。
   现在调用方必须自己选阈值：形变页/姿态列表传当前读数自己的 gate，
   动作页（数据来自指针 asset.json）与数据源卡（跨资产读数）传各自的 gate。
   返回 -1 表示无读数或无有效阈值，由调用方决定占位色（app.js 的 sevCss 给 var(--dim)）。
   口径收紧一处：非数值不再靠隐式转换上色——旧形态里 `"12"` 这类字符串按数值比较、
   `"abc"` 这种 NaN 会一路落到顶档红（把坏数据画成最坏）。盘上实测 0 份字符串型读数，
   这里按「非数值 = 无读数」给灰，别把解析失败伪装成最高危。 */
export const sevBand = (mm, g) => (typeof mm !== 'number' || !g) ? -1
  : mm < g * 2 ? 0 : mm < g * 4 ? 1 : mm < g * 8 ? 2 : 3;
export const sevHex = (mm, g) => { const b = sevBand(mm, g); return b < 0 ? null : SEV_HEX[b]; };
export const emptyD = () => normalizeD({ poses: [], positions: [], triangles: [], edges: [],
  severity: [], components: [], textures: [], seam_pairs_total: 0, gate_mm: null });

export const RENDER_ROLE = { cover: 'cover', basis: 'design_basis' };
// 180：台账「超线边」原先取自 asset.json 的 worst[:5] 求和（manifest 截断），实测低报 3.6~16 倍。
// status_scan 现在带 over（探针 all_poses 全量真值）/ over_worst5 / over_src——这里只按字段给数与口径，
// 存量 asset.json 没固化 over_total 时返回 total:false，由界面标「最坏 N 姿态合计」而不是冒充总数。
export const deformOver = ds => !ds ? null
  : ds.over != null ? { n: ds.over, total: true }
  : ds.over_worst5 != null ? { n: ds.over_worst5, total: false } : null;
// 12-01 同族审计：探针的 worst 按「超线边数」排序截断，所以 worst[0].max_mm 是
// 「撕边最多那个姿态的峰值」，不是全量峰值（8 件实测 7 件低报，芳乃 64.87 vs 真 139.31）。
// status_scan 现在带 peak_*（all_poses 按 max_mm 取最大）；存量件没补时退回 worst[0] 并标 src，
// 界面按 src 决定是否打「未取全量峰值」的标注，别把退回值冒充峰值。
export const deformPeak = ds => !ds ? null
  : ds.peak_mm != null ? { mm: ds.peak_mm, bone: ds.peak_bone, full: true }
  : ds.worst_mm != null ? { mm: ds.worst_mm, bone: ds.worst_bone, full: false } : null;
// 「超线姿态 N/M」：probe 的字段名叫 failed_poses，语义是 gt_edge>0 的姿态数（不是跑失败）。
// status_scan 另带了同名异义的清晰键 over_line_poses，界面只认后者，缺则不显示。
export const overLinePoses = ds => (ds && ds.over_line_poses != null && ds.poses_run)
  ? { n: ds.over_line_poses, m: ds.poses_run, pct: Math.round(ds.over_line_poses / ds.poses_run * 100) }
  : null;
// 台账报警：status_scan 的 flags 决定退出码（红=阻塞、黄=可疑），原先只进 CLI 不进界面
// ——「卡片看着干净、status.json 里挂着 STALE_FREEZE」是显示层丢信息。这里只做分拣，
// 具体渲染在 app.js（要写 DOM，不进纯工具层）。
export const flagsBy = (a, level) => ((a && a.flags) || []).filter(f => f.level === level);
export function renderOf(a, role) {
  return ((a?.renders) || []).find(r => r.role === role && r.available) || null;
}
export function imgTag(entry, alt, extra = '') {
  if (!entry?.url) return '';
  return `<img src="${encodeURI(entry.url)}" alt="${esc(alt)}" ${extra}
    onerror="this.style.display='none'">`;
}
export function statusClass(st) {
  st = (st || '').toUpperCase();
  if (st === 'PASS') return 'pass';
  if (st === 'PASS_WITH_LIMITS' || st === 'MISSING') return 'warn';
  if (st === 'BLOCKED' || st === 'FAIL') return 'fail';
  return '';
}
export function statusLabel(st) {
  return ({PASS:'通过',PASS_WITH_LIMITS:'超标带限制',BLOCKED:'阻断',FAIL:'失败',MISSING:'缺文件'})[(st || '').toUpperCase()] || st || '未知';
}

// v3：model_dirs.objs 可能是相对子路径（智能网格/x.obj）——stem 一律取文件名，
// 与读数文件名契约 <件名>_parts.json 同口径（2026-11-30 契约修复）。
export const stemOf = n => (n || '').split('/').pop().split('\\').pop().replace(/\.obj$/i, '');

/* ---------- 资产级判定块（R24 / docs/703）：骨位体检、接缝错位、结构闸门明细。
   数据源 = status.json 三字段（status_scan R24 搬运，单一真源）：
   - bone_axis      = asset.json 已固化的 checks.deform_probe.bone_axis_outside（J2「骨在不在肢体里」，
                      manifest 已过滤 outside>0，列表非空 = 有越轴骨）
   - seam_slip      = reports/*_seam*.json 按 source 资产目录段归属（不猜文件名），
                      worst[] 按 max_mm 降序取前 20，worst[0] = 全姿态最坏一行
   - glb_gate_brief = asset.json checks.glb_gate 的 verdict+findings 摘要
   三条都是**报告项，不进 pass/fail**（docs/149 §一 定案）：空态必须显形「无读数」，
   不许静默成绿。纯函数只返回 HTML，渲染与否由 app.js 定。 ---------- */

// R24-F1：骨位体检。outside/stations = 骨轴 5 个采样站上落在网格外部的数量（probe_deform bone_axis_report），
// max_dist_mm = 最远那个站到网格表面的距离。越大越像「闸门全过但骨悬空」（docs/129 小春 347mm 教训）。
// 外层恒 .dlvl-sec + 固定 testid，内部按「有越轴骨 / 无」切 .dlvl-main / .dlvl-ok，testid 落点不漂移。
export function boneAxisHtml(ba) {
  ba = ba || [];
  if (!ba.length)
    return `<div class="dlvl-sec" data-testid="vw-rigframe"><span class="dlvl-sec-k">骨位体检（J2 · 报告项）</span>`
    + `<div class="dlvl-ok">固化读数里无越轴骨——探针量过的骨轴采样站全在网格内</div></div>`;
  const rows = ba.map(b =>
    `<tr class="row"><td class="lbl">${esc(b.bone)}</td>`
    + `<td class="bad">${b.outside}/${b.stations} 站越轴</td>`
    + `<td class="bad">${fmtMm(b.max_dist_mm)} mm</td></tr>`).join('');
  return `<div class="dlvl-sec" data-testid="vw-rigframe"><span class="dlvl-sec-k">骨位体检（J2 · 报告项）</span>`
    + `<div class="dlvl-main"><b class="bad">${ba.length} 根骨越轴</b> · 骨轴采样站落在网格外侧，疑似悬空/离轴</div>`
    + `<table class="dlvl-tab"><thead><tr><th>骨</th><th>越轴站</th><th>最远距</th></tr></thead><tbody>${rows}</tbody></table>`
    + `<div class="dlvl-note">口径：asset.json 固化的 bone_axis_outside（manifest 取 outside>0 前 6 条）；判据细节 docs/129 J1–J4</div>`;
}

// R24-F2：接缝错位（seam_slip 汇总，「边长增量看不见、错开 mm 的那种坏」）。
// 数必须成对读：max_mm（最坏）+ p95（大面积 vs 少数点）+ 超线对数（in_over/cross_over）；
// over_gate 是**姿态级**（max_mm>gate 的姿态行数），别和「对数」混。
export function seamSlipHtml(s, extra) {
  if (!s)
    return `<div class="dlvl-sec" data-testid="vw-seam-slip"><span class="dlvl-sec-k">接缝错位（seam_slip · 报告项）</span>`
    + `<div class="dlvl-none">无归属读数：本资产没有 seam_slip 测量（source 段对不上的已拒认，不猜文件名）。`
    + `补跑：blender -b --factory-startup -P seam_slip.py -- --glb &lt;指针件.glb&gt; --out reports/&lt;名&gt;_seam_slip.json</div></div>`;
  const w = (s.worst || [])[0] || {};
  const mm = w.max_mm;
  const big = typeof mm === 'number' && s.gate_mm && mm > s.gate_mm;
  const src = s.pointer_match ? '指针件' : `旧线 ${esc(s.source_basename || '?')}（≠指针件，勿当交付判读）`;
  return `<div class="dlvl-sec" data-testid="vw-seam-slip"><span class="dlvl-sec-k">接缝错位（seam_slip · 报告项）</span>`
    + `<div class="dlvl-main"><b class="${big ? 'bad' : ''}">${fmtMm(mm)} mm</b> 最坏滑移`
    + ` · p95 ${fmtMm(w.p95_mm)} · 同壳/跨件 ${fmtMm(w.in_mm)}/${fmtMm(w.cross_mm)}`
    + ` · 超线对 ${((w.in_over || 0) + (w.cross_over || 0)).toLocaleString()} · 超线姿态 ${s.over_gate}/${s.poses || '?'} · ${src}</div>`
    + (extra && extra.length
      ? `<div class="dlvl-note">另有 ${extra.map(x => esc(x)).join('、')} 未采用（指针匹配优先，同组按 mtime）</div>` : '')
    + `<div class="dlvl-note">口径：同壳=同一网格内两根骨的缝（必是可见裂口），跨件=分件间的缝（可能被穿插盖住，要配图看）；读数 ${esc(s.file)}</div>`;
}

// R24-F3：结构闸门明细（glb_gate findings）。verdict 之外，PASS_WITH_LIMITS 与 PASS 的差别
// 原来全靠 asset.json 手写 known_limits 文字——findings 明细在此透出（摘要口径，非全量原文）。
export function glbGateBriefHtml(gg) {
  if (!gg)
    return `<div class="dlvl-sec" data-testid="vw-glbgate"><span class="dlvl-sec-k">结构闸门（glb_gate）</span>`
    + `<div class="dlvl-none">未固化：asset.json 没有 checks.glb_gate（需重跑 deliver 搬运），结构病（RIG_NO_SKIN/UNWEIGHTED_VERTS/…）无从查起</div></div>`;
  const bad = (gg.findings || []).filter(f => f.level !== 'INFO');
  if (!bad.length)
    return `<div class="dlvl-sec" data-testid="vw-glbgate"><span class="dlvl-sec-k">结构闸门（glb_gate · ${esc(gg.verdict || '?')}）</span>`
    + `<div class="dlvl-ok">无 FAIL/WARN findings</div></div>`;
  const rows = bad.map(f =>
    `<tr class="row"><td class="lbl ${f.level === 'FAIL' ? 'bad' : ''}">${esc(f.level)} · ${esc(f.code || '')}</td><td>${esc(f.msg || '')}</td></tr>`).join('');
  return `<div class="dlvl-sec" data-testid="vw-glbgate"><span class="dlvl-sec-k">结构闸门（glb_gate · ${esc(gg.verdict || '?')}）</span>`
    + `<table class="dlvl-tab"><tbody>${rows}</tbody></table>`
    + `<div class="dlvl-note">结构病不进形变判词但决定引擎侧可用性（RIG_NO_SKIN = 引擎里是静态模型）；明细口径见 glb_gate.py</div>`;
}

/* ---------- 锐评销账队列（196）：纯派生叶子，零模块状态、无副作用（docs/169 准入线）。
   服务端已按「先做哪条」排好（critique_log.api_view 的 open_by_age），本文件只提供：
   队列行内再筛的排序键（与服务端同口径，防止本地筛选后顺序漂移）、
   挂起天数的呈现与色阶、计划摘要、销账命令生成。 ---------- */

// 队列排序键：与 critique_log.api_view 的 open_by_age 排序**完全同口径**——
// 挂得久在前（无留痕排最后，不猜时点）→ 有 plan 在前 → 同域聚拢 → id。
// 本地按 cat/tier/搜索再筛后必须重排，否则展示顺序与「先做哪条」脱节。
export const critQueueSort = list => (list || []).slice().sort((a, b) => {
  const ag = x => (x.age_days != null ? -x.age_days : 1);   // age 大的在前；None 排最后
  const pa = x => ((x.plan || '').trim() ? 0 : 1);           // 有 plan 的在前
  return (ag(a) - ag(b)) || (pa(a) - pa(b))
    || String(a.category || '').localeCompare(String(b.category || ''))
    || String(a.id || '').localeCompare(String(b.id || ''));
});

// 挂起天数呈现：None（无留痕/迁移前就改状态）不猜，显「未知」；否则「N 天」。
export const critAgeText = age => (age == null ? '未知' : age + ' 天');
// 年龄色阶（纯显示，不参与判定）：拖得越久越红。0=无留痕用灰。
export const critAgeClass = age => {
  if (age == null) return 'age-unknown';
  if (age <= 7)  return 'age-new';
  if (age <= 30) return 'age-mid';
  return 'age-old';
};
// 计划摘要：取第一句（句号/分号/换行截断）。**不自动填 landed**——
// landed 只指已落地，预填没做的方案正是 R7-F15 记录的同款错误。
export const critPlanSummary = plan => {
  const s = String(plan || '').trim();
  if (!s) return '';
  const m = s.match(/^[^。；;\n]*[。；;]?/);
  return (m ? m[0].replace(/[。；;]+$/, '') : s).slice(0, 60);
};
// 销账命令生成：只产出**填好参数的 CLI 命令**供人复制执行（docs/141 红线④ + AGENTS 锐评只读）。
// 绝不自动填 --landed（plan 第一句只是提示，人要自己改成真落地事实）。
// 用字符串直接拼接（值已 esc，路径反斜杠在 Windows 命令行是正解）。
export function critSettleCmd(f, rootRel = '.') {
  const id = String(f.id || '');
  // 命令里不预填 landed；--status 给人改（采纳/拒绝/证伪/挂起 都是合法枚举）。
  return `python _rigcheck\\critique_log.py ${rootRel} --set-status ${id} --status 采纳 --note "<填落地说明>"`;
}
// 资产归属呈现：显式写入（--assets）不标 ⓘ；读时反解的才标「推断」（infer_assets 是建议值，非权威归属）。
/** UV 读数归口：按读数字段分类，不按文件后缀。
 *  为什么（2026-12-04 芳乃四档样本）：后缀已和内容脱钩——「贴图生成（4Kpbr）」的旧读数 file 写 .obj、
 *  岛数还是 uv_peek 的 1615 原始口径；「智能UV」是 .glb 却 textures=0。按 .endsWith('.glb') || !!rev
 *  分类，会把带贴图档当白模隐去。字段自己说话：有三问字段 → 判读页；只有 vt/岛数 → 源选版。
 *
 *  'threeq' = glb_uv_peek 的三问产物字段（verdict/密度/texel/贴图/world 热区/面积）；
 *  'source' = uv_peek 源读数（只有 vt/岛数）及其它工具读数。
 *  rev 只是工具 schema 版本：eye_px/face_crop/cut_head/uv_conncomp 等源工具也写 rev=1/2，
 *  单独拿它当三问证据会让这类读数混进判读页报「找不到 GLB」（2026-12-04 全模型 12 资产实扫，10 条误判）。
 */
export function uvReadKind(x) {
  if (!x || typeof x !== 'object') return 'source';
  const has3q = x.verdict_code != null || x.island_density != null ||
    x.texel_density_px_per_m != null || x.total_texels != null ||
    x.textures != null || x.tex_desc != null ||
    x.worst_islands_world != null || x.uv_area_sum != null;
  return has3q ? 'threeq' : 'source';
}

export const critAssetsInline = (assets, source = 'inferred') => {
  const a = assets || [];
  if (!a.length) return '<span class="crit-asset-none">—</span>';
  const why = source === 'explicit'
    ? '显式归属（--add-finding/--edit-finding --assets 写入）'
    : '推断资产（由证据/落地路径反解，非权威归属）';
  return a.map(x => `<span class="crit-asset" title="${why}">${esc(x)}<i>${source === 'explicit' ? '' : 'ⓘ'}</i></span>`).join(' ');
};
