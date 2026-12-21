// finding_highlight.js — 把 finding.where.verts 变成 3D 高亮点云（纯函数，node 可测）。
//
// 三条硬约束（来自 P0 对拍与 P1 评审）：
// ① 索引是 GLB 全局号，前端不重算 primitive 偏移；
// ② 越界即拒绝，且 vertex_mapping_safe === false 直接禁高亮（true/缺省才放行，
//   缺省在追溯块里明写「未固化」，不冒充已对拍）；
// ③ 只产出点云坐标，不碰原网格的 position / UV / 法线 / 材质——高亮是叠加层。

import { validId } from './selection.js';

export const HL_STYLE = {
  UNWEIGHTED_VERTS: { hex: 0xff3b5c, name: '无权重顶点', tip: '这些点钉在原地' },
  WEIGHT_SUM: { hex: 0xffa63f, name: '权重和异常', tip: '形变会缩小或拉偏' },
  MAX_INFLUENCES: { hex: 0xc678ff, name: '超骨影响', tip: '引擎会截断到 4 骨' },
};
export const HL_FALLBACK = { hex: 0x59c3ff, name: '未配色的判词', tip: '' };

export function hlStyle(code) {
  return HL_STYLE[code] || HL_FALLBACK;
}

/** 点云构造结果：{ok, points?: Float32Array, count?, reason?}。 */
export function buildHighlightPoints(positions, nVerts, verts, mappingSafe) {
  if (positions?.length % 3) return { ok: false, reason: '顶点坐标表不完整' };
  if (!positions || !positions.length) return { ok: false, reason: '3D 几何未加载（先选数据源）' };
  if (mappingSafe === false) {
    return { ok: false, reason: '顶点映射对拍判 REJECT：号空间不同，禁止按索引涂色' };
  }
  if (!Array.isArray(verts) || !verts.length) {
    return { ok: false, reason: '该判词没有 where.verts（闸门未给出定位）' };
  }
  const n = positions.length / 3;
  if (nVerts && nVerts !== n) {
    return { ok: false, reason: `舞台顶点数 ${n} 与读数 n_verts ${nVerts} 不一致` };
  }
  const bad = verts.filter(i => !validId(i, n));
  if (bad.length) {
    return { ok: false, reason: `越界索引 ${bad.slice(0, 4).join(', ')}${bad.length > 4 ? ' …' : ''}` };
  }
  const pts = new Float32Array(verts.length * 3);
  for (let k = 0; k < verts.length; k++) {
    const vi = verts[k];
    pts[k * 3] = positions[vi * 3];
    pts[k * 3 + 1] = positions[vi * 3 + 1];
    pts[k * 3 + 2] = positions[vi * 3 + 2];
  }
  return { ok: true, points: pts, count: verts.length, georef: 'GLB 全局顶点索引' };
}

/** 面片构造结果：{ok, positions?, count?, reason?}。face 号 = 三角化序（self_intersect._tri_fan 同序）。 */
export function buildHighlightFaces(positions, trisFlat, faces, faceMappingSafe) {
  if (positions?.length % 3) return { ok: false, reason: '顶点坐标表不完整' };
  if (!positions || !positions.length) return { ok: false, reason: '3D 几何未加载（先选数据源）' };
  if (trisFlat?.length % 3) return { ok: false, reason: '三角形表不完整' };
  if (!trisFlat || !trisFlat.length) return { ok: false, reason: '3D 几何未加载（无三角形表）' };
  if (faceMappingSafe === false) {
    return { ok: false, reason: '面映射对拍判 REJECT：三角形表不同序，禁止按面号涂色' };
  }
  if (!Array.isArray(faces) || !faces.length) {
    return { ok: false, reason: '该判词没有面定位（evidence 未给出 face_a/face_b）' };
  }
  const n = trisFlat.length / 3;
  const nVerts = positions.length / 3;
  const badVert = trisFlat.filter(i => !validId(i, nVerts));
  if (badVert.length) {
    return { ok: false, reason: `三角形表引用越界顶点 ${badVert.slice(0, 4).join(', ')}${badVert.length > 4 ? ' …' : ''}` };
  }
  const bad = faces.filter(i => !validId(i, n));
  if (bad.length) {
    return { ok: false, reason: `越界面号 ${bad.slice(0, 4).join(', ')}${bad.length > 4 ? ' …' : ''}` };
  }
  const pts = new Float32Array(faces.length * 9);
  for (let k = 0; k < faces.length; k++) {
    for (let c = 0; c < 3; c++) {
      const vi = trisFlat[faces[k] * 3 + c];
      pts[k * 9 + c * 3] = positions[vi * 3];
      pts[k * 9 + c * 3 + 1] = positions[vi * 3 + 1];
      pts[k * 9 + c * 3 + 2] = positions[vi * 3 + 2];
    }
  }
  return { ok: true, positions: pts, count: faces.length, georef: '舞台三角化序面号' };
}

/** where/evidence 定位标签：where 词表同 glb_gate.add()；faces 同三角化序（g1gate face_a/face_b）。 */
const WHERE_LABEL = {
  verts: ['where.verts', 'GLB 全局'],
  rows: ['where.rows', 'GLB 全局'],
  joint: ['where.joint', 'skin.joints 索引'],
  bones: ['where.bones', '骨骼名'],
  family: ['where.family', '骨族名（rig_families）'],
  faces: ['where.faces', '舞台三角化序'],
};

/** 面定位判词：where.faces 列表，或 evidence 的 face_a/face_b 成对形态。 */
export function hasFaceLoc(w) {
  const x = w || {};
  return Array.isArray(x.faces) || Number.isInteger(x.face_a);
}

/** 证据里成对穿模面（face_a/face_b）→ 面号去重升序；face_b=None（退化面）跳过。 */
export function facesFromEvidence(evidence) {
  const seen = new Set();
  for (const e of evidence || []) {
    if (Number.isInteger(e?.face_a)) seen.add(e.face_a);
    if (Number.isInteger(e?.face_b)) seen.add(e.face_b);
  }
  return [...seen].sort((a, b) => a - b);
}

/** finding.where 的面号列表：where.faces 直接取，face_a/face_b 形态退回去重。 */
export function facesFromWhere(w) {
  const x = w || {};
  if (Array.isArray(x.faces)) return [...new Set(x.faces)];
  return facesFromEvidence([x]);
}

/** Hash the actual stage index sequence using the detector's u32le-v1 encoding. */
export async function g1StageFaceOrder(indices) {
  if (!indices.length || indices.length % 3 || !globalThis.crypto?.subtle) return null;
  const bytes = new DataView(new ArrayBuffer(indices.length * 4));
  for (let i = 0; i < indices.length; i++) {
    const v = indices[i];
    if (!Number.isInteger(v) || v < 0 || v > 0xffffffff) return null;
    bytes.setUint32(i * 4, v, true);
  }
  const hash = new Uint8Array(await globalThis.crypto.subtle.digest("SHA-256", bytes.buffer));
  return Array.from(hash, b => b.toString(16).padStart(2, '0')).join('');
}

/** A finished digest is still invalid if the caller has switched models. */
export async function resolveG1Stage(report, stage, isCurrent) {
  if (!isCurrent()) return null;
  const indices = stage.triangles ?? [];
  const order = report?.face_mapping_safe === true ? await g1StageFaceOrder(indices) : null;
  if (!isCurrent()) return null;
  return g1EvidenceFinding(report, indices.length / 3, stage.stage_source_sha256, order ?? '');
}

/** Formal gate result is independent of permission to locate its faces. */
export function g1EvidenceFinding(report, nTris, stageSha = '', stageOrder = '') {
  const bad = reason => ({ ok: false, reason });
  if (!report || report.ok !== true || report.verdict !== 'SAFE') {
    return bad(report?.reason || 'G1 证据未通过服务端来源核验');
  }
  if (report.face_mapping_safe !== true || report.checked !== 'OK') {
    return bad('G1 未确认执行或未通过来源核验，禁止按面号高亮');
  }
  const wantFaces = report.face_count;
  if (!Number.isInteger(wantFaces) || wantFaces < 1) return bad('G1 证据缺有效 face_count');
  if (nTris !== wantFaces) return bad('当前舞台三角面数与 G1 不一致');
  const order = report.face_order;
  if (order?.encoding !== 'u32le-v1' || !/^[a-f0-9]{64}$/.test(stageSha)
      || stageSha !== order.source_sha256) {
    return bad('当前舞台与 G1 的完整源件指纹缺失或不同');
  }
  if (!/^[a-f0-9]{64}$/.test(stageOrder) || stageOrder !== order.indices_sha256) {
    return bad('当前舞台与 G1 的面序缺证明或不同');
  }
  const evidence = Array.isArray(report.evidence) ? report.evidence : [];
  if (!evidence.length) return bad('G1 SELF_INTERSECT 没有 face_a/face_b 证据');
  for (let i = 0; i < evidence.length; i++) {
    const e = evidence[i] || {};
    const a = e.face_a, b = e.face_b;
    if (!Number.isInteger(a) || a < 0 || a >= wantFaces) {
      return bad(`evidence[${i}].face_a=${a} 越界（0..${wantFaces - 1}）`);
    }
    if (b !== null && b !== undefined && (!Number.isInteger(b) || b < 0 || b >= wantFaces)) {
      return bad(`evidence[${i}].face_b=${b} 越界（0..${wantFaces - 1}）`);
    }
  }
  const faces = facesFromEvidence(evidence);
  if (!faces.length) return bad('G1 evidence 未解析出可定位面号');
  return {
    ok: true,
    finding: {
      code: 'SELF_INTERSECT',
      msg: report.msg || 'G1 自相交证据',
      where: { faces },
      evidence: evidence.map(e => ({ ...e })),
      origin: 'g1gate',
      source: 'asset.json.checks.g1gate',
    },
  };
}

/** 非顶点定位的 KPI 行：faces/joint/bones/family 没有「异常顶点数」，不能借顶点模板显示 0。 */
function kpiHtml(w, total, shown, trunc, compact = false) {
  if (hasFaceLoc(w)) {
    const n = facesFromWhere(w).length;
    return `<div class="hud-kpi"><strong class="mono-num">${n}</strong>`
      + `<span>${compact ? '个涉及面' : '处涉及面'}</span><em class="hud-sample-chip">穿模面对</em></div>`;
  }
  if (typeof w.family === 'string' && w.family) {
    return `<div class="hud-kpi"><strong class="mono-num">${escLite(w.family)}</strong>`
      + `<span>失能骨族</span><em class="hud-sample-chip">${Array.isArray(w.bones) ? w.bones.length : 0} 根骨</em></div>`;
  }
  if (Array.isArray(w.bones) && w.bones.length) {
    return `<div class="hud-kpi"><strong class="mono-num">${w.bones.length}</strong>`
      + `<span>根涉及骨骼</span><em class="hud-sample-chip">${escLite(w.bones.slice(0, 4).join(', '))}`
      + `${w.bones.length > 4 ? ' …' : ''}</em></div>`;
  }
  if (Number.isInteger(w.joint)) {
    return `<div class="hud-kpi"><strong class="mono-num">${w.joint}</strong>`
      + `<span>越界骨骼索引</span><em class="hud-sample-chip">skin.joints</em></div>`;
  }
  return `<div class="hud-kpi"><strong class="mono-num">${total}</strong>`
    + `<span>处异常顶点</span><em class="hud-sample-chip">${trunc}</em></div>`;
}

/** 该 finding 有没有可点云的顶点定位（app.js 据此决定建不建 Points 叠加层）。
 *  faces 定位走面片叠加层，不算顶点云。 */
export function hasVertexLoc(w) {
  return Array.isArray((w || {}).verts) || Array.isArray((w || {}).rows);
}

/** HUD 卡片文案：三段式（顶栏语义码 / KPI 读数 / 键值溯源）+ 姿态底边栏。 */
export function traceHtml(finding, meta = {}) {
  const f = finding || {};
  const w = f.where || {};
  const style = hlStyle(f.code);
  const shown = Array.isArray(w.verts) ? w.verts.length : (Array.isArray(w.rows) ? w.rows.length : 0);
  const total = w.count != null ? w.count : shown;
  const mapSafe = meta.mappingSafe;
  const isVerts = Array.isArray(w.verts) || Array.isArray(w.rows);
  const isFaces = hasFaceLoc(w);
  const gate = isFaces
    ? (meta.faceMappingSafe === true ? ['safe', meta.compactEvidence ? '面序已核验' : '面映射已固化 · SAFE']
    : (meta.faceMappingSafe === false ? ['reject', '面映射错位 · 已拦截'] : ['unverified', '未固化 · 越界保护']))
    : (!isVerts ? ['n/a', '无需顶点映射']
    : (mapSafe === true ? ['safe', '映射已固化 · SAFE']
    : (mapSafe === false ? ['reject', '映射错位 · 已拦截'] : ['unverified', '未固化 · 越界保护'])));
  const trunc = total > shown ? `抽样前 ${shown} 个` : `全部 ${shown} 个`;
  const wl = isFaces ? WHERE_LABEL.faces
    : (typeof w.family === 'string' && WHERE_LABEL.family)
    || (Array.isArray(w.bones) && WHERE_LABEL.bones) || (Number.isInteger(w.joint) && WHERE_LABEL.joint)
    || (Array.isArray(w.verts) && WHERE_LABEL.verts) || (Array.isArray(w.rows) && WHERE_LABEL.rows)
    || ['where', '—'];
  const source = meta.source || 'asset.json';
  const sourceLabel = meta.sourceLabel || 'glb_gate_brief';
  const evidence = Array.isArray(meta.evidence) ? meta.evidence
    : (Array.isArray(f.evidence) ? f.evidence : []);
  const evHtml = evidence.slice(0, 3).map(e => {
    const bits = [`F${e?.face_a ?? '?'}×${e?.face_b == null ? '—' : e.face_b}`];
    if (e?.type) bits.push(String(e.type));
    if (e?.depth_mm != null) bits.push(`depth ${e.depth_mm} mm`);
    if (e?.pen_mm != null) bits.push(`pen ${e.pen_mm} mm`);
    if (e?.out_mm != null) bits.push(`out ${e.out_mm} mm`);
    if (Array.isArray(e?.position) && e.position.length === 3) {
      bits.push(`pos [${e.position.join(', ')}]`);
    }
    return bits.map(escLite).join(' · ');
  }).join('<br>');
  const compact = meta.compactEvidence;
  return `<header class="hud-head">`
    + `<button class="hud-fold" data-testid="vw-hl-fold" title="折叠 / 展开追溯卡 (F)" aria-expanded="true" aria-label="折叠或展开追溯卡">⤢</button>`
    + `<span class="hud-dot"></span>` + (compact ? "" : `<code class="hud-code">${escLite(f.code || '?')}</code>`)
    + `<span class="hud-title">${escLite(meta.label || style.name)}</span>`
    + `<button class="hud-close" data-testid="vw-hl-close" title="取消高亮 (Esc)">×</button></header>`
    + `<div class="hud-kpi-row">${kpiHtml(w, total, shown, trunc, compact)}`
    + `<span class="hud-gate-pill" data-gate="${gate[0]}" data-testid="vw-hl-gate">${gate[1]}</span></div>`
    + (compact ? `<details class="hud-technical"><summary>技术细节</summary>` : "")
    + `<dl class="hud-meta-grid">`
    + `<dt>读数</dt><dd title="${escLite(f.msg || '')}">${escLite(f.msg || '')}</dd>`
    + `<dt>索引口径</dt><dd><code>${escLite(wl[0])}</code> · ${escLite(meta.georef || wl[1])}</dd>`
    + `<dt>数据来源</dt><dd><code>${escLite(source)}</code> · ${escLite(sourceLabel)}</dd>`
    + (evHtml ? `<dt>证据</dt><dd class="hud-evidence">${evHtml}</dd>` : '')
    + (compact && meta.srcTag ? `<dt>源件指纹</dt><dd><code>${escLite(meta.srcTag)}</code></dd>` : "")
    + `</dl>` + (compact ? `</details>` : `<footer class="hud-pose-bar" data-testid="vw-hl-pose"></footer>`);
}

const escLite = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
