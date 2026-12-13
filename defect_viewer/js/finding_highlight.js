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

/** 追溯块文案：说清「显示几个 / 实际几个 / 索引口径 / 数据哪来 / 映射判据」。 */
export function traceHtml(finding, meta = {}) {
  const f = finding || {};
  const w = f.where || {};
  const style = hlStyle(f.code);
  const shown = Array.isArray(w.verts) ? w.verts.length : (Array.isArray(w.rows) ? w.rows.length : 0);
  const total = w.count != null ? w.count : shown;
  const mapSafe = meta.mappingSafe;
  const mapText = mapSafe === true ? '已对拍 SAFE'
    : (mapSafe === false ? '对拍 REJECT（高亮已禁用）' : '未固化（仅越界保护）');
  const trunc = total > shown ? `当前显示前 ${shown} 个样本` : `样本已全部显示（${shown} 个）`;
  return `<div class="hl-t-head" style="color:#${style.hex.toString(16).padStart(6, '0')}">`
    + `<b>${escLite(f.code || '?')}</b> · ${escLite(style.name)}</div>`
    + `<div class="hl-t-row">读数：${escLite(f.msg || '')}</div>`
    + `<div class="hl-t-row">${trunc} · 实际异常数量：<b>${total}</b></div>`
    + `<div class="hl-t-row">索引口径：${escLite(meta.georef || 'GLB 全局顶点索引（where.verts）')}</div>`
    + `<div class="hl-t-row">数据来源：${escLite(meta.source || 'asset.json · glb_gate_brief')}</div>`
    + `<div class="hl-t-row">映射判据：${mapText}</div>`
    + `<div class="hl-t-row dim">再点一次取消高亮</div>`;
}

const escLite = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
