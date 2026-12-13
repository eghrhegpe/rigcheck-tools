// finding_highlight.js — 把 finding.where.verts 变成 3D 高亮点云（纯函数，node 可测）。
//
// 三条硬约束（来自 P0 对拍与 P1 评审）：
// ① 索引是 GLB 全局号，前端不重算 primitive 偏移；
// ② 越界即拒绝，且 vertex_mapping_safe === false 直接禁高亮（true/缺省才放行，
//   缺省在追溯块里明写「未固化」，不冒充已对拍）；
// ③ 只产出点云坐标，不碰原网格的 position / UV / 法线 / 材质——高亮是叠加层。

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
  const bad = verts.filter(i => !Number.isInteger(i) || i < 0 || i >= n);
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

/** HUD 卡片文案：三段式（顶栏语义码 / KPI 读数 / 键值溯源）+ 姿态底边栏。 */
export function traceHtml(finding, meta = {}) {
  const f = finding || {};
  const w = f.where || {};
  const style = hlStyle(f.code);
  const shown = Array.isArray(w.verts) ? w.verts.length : (Array.isArray(w.rows) ? w.rows.length : 0);
  const total = w.count != null ? w.count : shown;
  const mapSafe = meta.mappingSafe;
  const gate = mapSafe === true ? ['safe', '映射已固化 · SAFE']
    : (mapSafe === false ? ['reject', '映射错位 · 已拦截'] : ['unverified', '未固化 · 越界保护']);
  const trunc = total > shown ? `抽样前 ${shown} 个` : `全部 ${shown} 个`;
  return `<header class="hud-head">`
    + `<span class="hud-dot"></span><code class="hud-code">${escLite(f.code || '?')}</code>`
    + `<span class="hud-title">${escLite(style.name)}</span>`
    + `<button class="hud-close" data-testid="vw-hl-close" title="取消高亮 (Esc)">×</button></header>`
    + `<div class="hud-kpi-row"><div class="hud-kpi"><strong class="mono-num">${total}</strong>`
    + `<span>处异常顶点</span><em class="hud-sample-chip">${trunc}</em></div>`
    + `<span class="hud-gate-pill" data-gate="${gate[0]}" data-testid="vw-hl-gate">${gate[1]}</span></div>`
    + `<dl class="hud-meta-grid">`
    + `<dt>读数</dt><dd title="${escLite(f.msg || '')}">${escLite(f.msg || '')}</dd>`
    + `<dt>实际异常数量</dt><dd>${total} 处</dd>`
    + `<dt>索引口径</dt><dd><code>where.verts</code> · ${escLite(meta.georef || 'GLB 全局')}</dd>`
    + `<dt>数据来源</dt><dd><code>${escLite(meta.source || 'asset.json')}</code> · glb_gate_brief</dd>`
    + `</dl><footer class="hud-pose-bar" data-testid="vw-hl-pose"></footer>`;
}

const escLite = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
