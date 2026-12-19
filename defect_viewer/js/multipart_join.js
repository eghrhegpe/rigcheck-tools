/* 分件预期：拆件读数与成品件读数对齐；件号只作显示，顶点数不等就明说没对上。 */
import { FLAG_NAME, FLAG_COLOR, partTerm } from './configs.js';

export function flagChipsHtml(flags) {
  return (flags || []).map(f => {
    const name = (f === 'IMAGE_SIZE_UNKNOWN' ? '尺寸未验证' : FLAG_NAME[f]) || f;
    const color = FLAG_COLOR[f] || '#ffb347';
    return `<span class="mp-flag" style="background:${color}22;border:1px solid ${color}66;color:${color}" title="${name}">${name}</span>`;
  }).join('');
}

export function multipartRow(pmParts, mpParts, i) {
  const p = pmParts?.[i] ?? null;
  const m = mpParts?.[i] ?? null;
  const aligned = !!(p && m) && p.verts === m.verts;
  const slots = Object.entries(m?.slots || {});
  const base = m?.slots?.baseColor;
  const baseTex = !base ? '—' : base.external ? '外链' : base.ok === false ? '文件缺失'
    : !(base.w > 0 && base.h > 0) ? '尺寸未验证'
      : `${base.w}×${base.h}${base.pot === false ? ' 非POT' : ''}`;
  return {
    aligned,
    verts: m?.verts ?? p?.verts ?? 0,
    islands: m?.islands ?? null,
    uvLayers: (m?.uv_layers || []).length,
    materialName: m?.material_name || '',
    baseTex,
    flags: m?.flags || [],
    slotCount: slots.length,
    vramKb: m?.texels ? Math.round(m.texels * 4 / 1024) : 0,
  };
}

export function semTargetIndex(pmParts, mpParts, i) {
  if (i == null || i < 0) return -1;
  const p = pmParts?.[i], m = mpParts?.[i];
  return (p && m && p.verts === m.verts) ? i : -1;
}

export function multipartSummaryHtml(mp) {
  const s = mp?.summary || {};
  const codes = (mp?.codes || []).map(c => {
    const color = FLAG_COLOR[c] || '#ffb347';
    return `<span class="mp-code" style="background:${color}22;border:1px solid ${color}66;color:${color}">${c}</span>`;
  }).join(' ');
  const l0 = mp?.l0 || {};
  const l0txt = l0.ok ? `L0 OK（警告 ${l0.n_warnings ?? 0}）` : `L0 ERROR ${l0.n_errors ?? 0}`;
  return `${partTerm('semantic')} <b>${s.n_parts ?? '—'}</b> · draw call <b>${s.n_drawcalls ?? '—'}</b> · 岛 <b>${s.n_islands ?? '—'}</b>
    · 已知尺寸估算 <b>${s.vram_mb ?? '—'} MiB</b>${s.n_unknown_size ? ` · 尺寸未验证 <b>${s.n_unknown_size}</b> 件` : ''} · <span style="color:${l0.ok ? '#7bd88f' : '#ff6b6b'}">${l0txt}</span>
    ${codes || '<span class="mp-code ok-tx">PASS</span>'}
    <div style="color:var(--dim);font-size:10px;margin-top:2px">
    rev ${mp?.rev ?? '—'} · 源 ${mp?.file ?? '—'}（multipart_audit 直读 ${mp?.format === 'obj' ? 'OBJ/MTL' : 'GLB'}，未转格式）</div>`;
}