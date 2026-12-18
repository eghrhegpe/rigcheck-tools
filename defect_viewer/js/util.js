/* 通用小工具：格式化、判词、色阶、判定块与销账队列，都是纯函数。 */

import { SEV_HEX } from './configs.js';
import { findingParts } from './finding_glossary.js';

export const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
export const fmtMm = v => (typeof v === 'number' ? String(Math.round(v * 100) / 100) : (v ?? '—'));
export const boneName = b => (typeof b === 'string' ? b : (b && b.bone) || '');
export const TOGGLE_IDS = ['tMesh', 'tWire', 'tDef', 'tSeam', 'tXray', 'tPosed', 'tAll', 'tTwoSided'];
export const D_MODES = ['clay', 'heat', 'comp', 'sus'];

export const when = t => {
  if (!t) return '—';
  const d = new Date(t * 1000), p = n => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
};

export function normalizeD(d) {
  d.poses = d.poses || [];            // 缺 poses 键的旧/坏数据归一化，防 TypeError 白屏
  for (const k of ['positions', 'triangles', 'edges', 'uvs', 'severity', 'components', 'textures']) {
    if (d[k] == null) d[k] = [];
  }
  for (const p of d.poses) {
    if (p.over == null) p.over = 0;
    if (p.seam == null) p.seam = [];
    if (p.bones == null) p.bones = [];
  }
  if (d.mode == null) d.mode = d.poses.length ? 'deform' : 'structure';
  return d;
}

export const worstPose = ps => (ps || []).reduce(
  (m, p) => (typeof p?.max_mm === 'number' && (!m || p.max_mm > m.max_mm) ? p : m), null);

export const ratioOf = (mm, g) => (typeof mm === 'number' && g ? (mm / g).toFixed(1) : '—');

/* mm 对 gate 的倍数分四档上色；gate 由调用方传，不藏全局。 */
export const sevBand = (mm, g) => (typeof mm !== 'number' || !g) ? -1
  : mm < g * 2 ? 0 : mm < g * 4 ? 1 : mm < g * 8 ? 2 : 3;
export const sevHex = (mm, g) => { const b = sevBand(mm, g); return b < 0 ? null : SEV_HEX[b]; };
export const emptyD = () => normalizeD({ poses: [], positions: [], triangles: [], edges: [],
  severity: [], components: [], textures: [], seam_pairs_total: 0, gate_mm: null });

export const RENDER_ROLE = { cover: 'cover', basis: 'design_basis' };
export const deformOver = ds => !ds ? null
  : ds.over != null ? { n: ds.over, total: true }
  : ds.over_worst5 != null ? { n: ds.over_worst5, total: false } : null;
export const deformPeak = ds => !ds ? null
  : ds.peak_mm != null ? { mm: ds.peak_mm, bone: ds.peak_bone, full: true }
  : ds.worst_mm != null ? { mm: ds.worst_mm, bone: ds.worst_bone, full: false } : null;
export const overLinePoses = ds => (ds && ds.over_line_poses != null && ds.poses_run)
  ? { n: ds.over_line_poses, m: ds.poses_run, pct: Math.round(ds.over_line_poses / ds.poses_run * 100) }
  : null;
export const flagsBy = (a, level) => ((a && a.flags) || []).filter(f => f.level === level);

/* 信息级警告：已知历史、存量普遍缺、不是坏件——降对比度，不抢视觉焦点 */
const INFO_LEVEL_CODES = new Set([
  'RULE_REV_UNKNOWN',           // 判据版本未记，存量件普遍缺
  'S3GATE_NOT_FROZEN',          // G1 白模出口体检缺机器证据，存量件普遍缺
  'S35_CHECK_ABSENT',            // G2 贴图观感未登记，零 UV 直出贴图可忽略
  'DEFORM_SOURCE_UNRECORDED',   // 形变段没记读数出处，修改器栈不导出的历史件
]);
export const flagLevel = (f) => f.level === 'red' ? 'red' : (INFO_LEVEL_CODES.has(f.code) ? 'info' : f.level);

/* 同代码警告分组：N 个相同 code 收成一张芯片（×N），明细进 tooltip。
   保持首现顺序，level 取组内首条——6 个相同 code 平铺就是满屏警报。 */
export const groupFlags = (flags) => {
  const out = [];
  const byCode = new Map();
  for (const f of (flags || [])) {
    const key = f.code;
    if (byCode.has(key)) {
      const g = byCode.get(key); g.n++; g.msgs.push(f.msg || '');
    } else {
      const g = { code: key, level: flagLevel(f), n: 1, msgs: [f.msg || ''] };
      byCode.set(key, g); out.push(g);
    }
  }
  return out;
};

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

export const stemOf = n => (n || '').split('/').pop().split('\\').pop().replace(/\.obj$/i, '');

/* 资产级判定块：骨位、接缝、结构闸门，只报告不判 pass。 */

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
    + `<table class="dlvl-tab"><thead><tr><th scope="col">骨</th><th scope="col">越轴站</th><th scope="col">最远距</th></tr></thead><tbody>${rows}</tbody></table>`
    + `<div class="dlvl-note">口径：asset.json 固化的 bone_axis_outside（manifest 取 outside>0 前 6 条）；判据细节 docs/129 J1–J4</div>`;
}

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

export function glbGateBriefHtml(gg, opts = {}) {
  const gateNotes = [];
  if (opts.stale === 'content_changed')
    gateNotes.push('读数过期：交付件内容已变（冻结指纹不一致），此 PASS 是旧件判词；重跑 glb_gate + manifest --note');
  if (opts.ruleRevUnknown)
    gateNotes.push('判据版本未固化（RULE_REV_UNKNOWN），此判词不能当作当前口径');
  if (opts.resolvedBy === '槽位回找')
    gateNotes.push('指针经槽位回找：声明的 GLB 路径不存在，读数来自同名件的其他服装目录');
  const note = gateNotes.length ? `<div class="dlvl-note warn-tx">${gateNotes.map(esc).join('；')}</div>` : '';
  if (!gg)
    return `<div class="dlvl-sec" data-testid="vw-glbgate"><span class="dlvl-sec-k">结构闸门（glb_gate）</span>`
    + `<div class="dlvl-none">未固化：asset.json 没有 checks.glb_gate（需重跑 deliver 搬运），结构病（RIG_NO_SKIN/UNWEIGHTED_VERTS/…）无从查起</div></div>`;
  const bad = (gg.findings || []).filter(f => f.level !== 'INFO');
  if (!bad.length)
    return `<div class="dlvl-sec" data-testid="vw-glbgate"><span class="dlvl-sec-k">结构闸门（glb_gate · ${esc(gg.verdict || '?')}）</span>`
    + `<div class="dlvl-ok">无 FAIL/WARN findings</div>${note}</div>`;
  const rows = bad.map((f, bi) => {
    const p = findingParts(f.code, f.msg);
    // 白话层在前、原始读数在后：读数里的数字（8 个顶点 / 47.5%）不能被翻译吃掉，
    // 但要先让人看懂「这行红意味着什么、下一步去哪点哪」。
    const body = p
      ? `<b>${esc(p.what)}</b>`
        + (p.raw ? `<div class="dlvl-note">读数：${esc(p.raw)}</div>` : '')
        + `<div class="dlvl-note">→ ${esc(p.act)}</div>`
      : esc(f.msg || '');
    // 带 where 的行可点：点一次在 3D 里高亮对应顶点/骨，再点取消（事件绑定在 app.js）。
    const canHl = !!(p && f.where);
    const attrs = canHl
      ? ` class="row hl-row" data-find-idx="${bi}" title="点这行在 3D 里高亮" tabindex="0"`
      : ' class="row"';
    return `<tr${attrs}><td class="lbl ${f.level === 'FAIL' ? 'bad' : ''}">${esc(f.level)} · ${esc(f.code || '')}</td><td>${body}</td></tr>`;
  }).join('');
  return `<div class="dlvl-sec" data-testid="vw-glbgate"><span class="dlvl-sec-k">结构闸门（glb_gate · ${esc(gg.verdict || '?')}）</span>`
    + `<table class="dlvl-tab"><tbody>${rows}</tbody></table>${note}`
    + `<div class="dlvl-note">结构病不进形变判词但决定引擎侧可用性（RIG_NO_SKIN = 引擎里是静态模型）；明细口径见 glb_gate.py</div>`;
}

/* 锐评销账队列：纯派生、无副作用。 */

export const critQueueSort = list => (list || []).slice().sort((a, b) => {
  const ag = x => (x.age_days != null ? -x.age_days : 1);   // age 大的在前；None 排最后
  const pa = x => ((x.plan || '').trim() ? 0 : 1);           // 有 plan 的在前
  return (ag(a) - ag(b)) || (pa(a) - pa(b))
    || String(a.category || '').localeCompare(String(b.category || ''))
    || String(a.id || '').localeCompare(String(b.id || ''));
});

export const critAgeText = age => (age == null ? '未知' : age + ' 天');
export const critAgeClass = age => {
  if (age == null) return 'age-unknown';
  if (age <= 7)  return 'age-new';
  if (age <= 30) return 'age-mid';
  return 'age-old';
};
export const critPlanSummary = plan => {
  const s = String(plan || '').trim();
  if (!s) return '';
  const m = s.match(/^[^。；;\n]*[。；;]?/);
  return (m ? m[0].replace(/[。；;]+$/, '') : s).slice(0, 60);
};
export function critSettleCmd(f, rootRel = '.') {
  const id = String(f.id || '');
  return `python _rigcheck\\critique_log.py ${rootRel} --set-status ${id} --status 采纳 --note "<填落地说明>"`;
}
/* UV 读数按字段分类，不靠文件后缀猜。 */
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
