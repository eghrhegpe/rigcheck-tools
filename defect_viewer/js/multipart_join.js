// 分件预期 tab 的 multipart 读数 join（2026-12-04，docs/751）：
// 「白模能拆成几件」(part_peek *_parts.json) 与「既成件每件的 UV/贴图好不好用」
// (multipart_audit *_multipart.json / *_obj_multipart.json) 是两套判词体系，件序都不保证
// 对齐——multipart parts[] 按节点/OBJ `o` 出现序编号，part_peek parts[] 按扫描序编号。
// 这里不硬 join：件号只作显示对齐，真正的跨表关联必须带顶点数守卫（本件顶点数相等才算
// 对齐，否则显式「件序未对齐」）——跨表拿错行的代价是读错判词，宁缺勿错（docs/712 口径）。
// 准入标准同 match.js：纯函数、不读模块顶层可变状态、无副作用；import 图只许依赖 configs.js。
import { FLAG_NAME, FLAG_COLOR, partTerm } from './configs.js';

/** multipart parts[].flags → 判词 chip HTML（未登记 flag 退化为原样码，不吞）。 */
export function flagChipsHtml(flags) {
  return (flags || []).map(f => {
    const name = FLAG_NAME[f] || f;
    const color = FLAG_COLOR[f] || '#ffb347';
    return `<span class="mp-flag" style="background:${color}22;border:1px solid ${color}66;color:${color}" title="${name}">${name}</span>`;
  }).join('');
}

/**
 * 逐件行：白模 part（part_peek）+ multipart part 按件号对齐组装。
 * @param {Array} pmParts  part_peek parts[]（白模逐件，可空）
 * @param {Array} mpParts  multipart parts[]（可空）
 * @param {number} i       件号（显示下标，两套读数同序展示）
 * @returns {object} 平铺行对象；aligned=false 表示两侧顶点数对不上，跨表行不可信——
 *   调用方必须按此显示提示，别把别件的 UV/贴图当本件的读。
 */
export function multipartRow(pmParts, mpParts, i) {
  const p = pmParts?.[i] ?? null;
  const m = mpParts?.[i] ?? null;
  const aligned = !!(p && m) && p.verts === m.verts;
  const slots = Object.entries(m?.slots || {});
  const base = m?.slots?.baseColor;
  return {
    aligned,
    verts: m?.verts ?? p?.verts ?? 0,
    islands: m?.islands ?? null,
    uvLayers: (m?.uv_layers || []).length,
    materialName: m?.material_name || '',
    baseTex: base ? `${base.w}×${base.h}${base.pot ? '' : ' 非POT'}` : '—',
    flags: m?.flags || [],
    slotCount: slots.length,
    vramKb: m?.texels ? Math.round(m.texels * 4 / 1024) : 0,
  };
}

/** 语义部件定位：只认「同号 + 顶点数相等」的旧守卫；返回 -1 = 不能跨表定位。
    3D 摘要点「语义部件」时用它决定高亮哪一行——绝不按顶点数全表搜索，
    同顶点数的对称件很多，搜出来就是另一件（与 multipartRow 的 aligned 同口径）。 */
export function semTargetIndex(pmParts, mpParts, i) {
  if (i == null || i < 0) return -1;
  const p = pmParts?.[i], m = mpParts?.[i];
  return (p && m && p.verts === m.verts) ? i : -1;
}

/** 汇总头：multipart summary + 判词 chips + L0 计数（无 multipart 时调用方不该进这里）。 */
export function multipartSummaryHtml(mp) {
  const s = mp?.summary || {};
  const codes = (mp?.codes || []).map(c => {
    const color = FLAG_COLOR[c] || '#ffb347';
    return `<span class="mp-code" style="background:${color}22;border:1px solid ${color}66;color:${color}">${c}</span>`;
  }).join(' ');
  const l0 = mp?.l0 || {};
  const l0txt = l0.ok ? `L0 OK（警告 ${l0.n_warnings ?? 0}）` : `L0 ERROR ${l0.n_errors ?? 0}`;
  return `${partTerm('semantic')} <b>${s.n_parts ?? '—'}</b> · draw call <b>${s.n_drawcalls ?? '—'}</b> · 岛 <b>${s.n_islands ?? '—'}</b>
    · 显存 <b>${s.vram_mb ?? '—'} MB</b> · <span style="color:${l0.ok ? '#7bd88f' : '#ff6b6b'}">${l0txt}</span>
    ${codes || '<span class="mp-code" style="color:#7bd88f">PASS</span>'}
    <div style="color:var(--dim);font-size:10px;margin-top:2px">
    rev ${mp?.rev ?? '—'} · 源 ${mp?.file ?? '—'}（multipart_audit 直读 ${mp?.format === 'obj' ? 'OBJ/MTL' : 'GLB'}，未转格式）</div>`;
}