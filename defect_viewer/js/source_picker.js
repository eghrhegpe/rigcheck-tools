/* 数据源下拉的分桶、排序和标签：纯判断，不碰 DOM。 */

export const KIND_TAG = { overlay: '轮廓对照', intake: '进门体检', misc: '读数' };

export function groupSources(metas, opts = {}) {
  const { curAssetDir, curOutfit } = opts;
  const mine = [], other = [], inert = [], otherOutfit = [];
  for (const m of metas || []) {
    if (m.error || (m.kind && m.kind !== 'defect')) inert.push(m);
    else if (curAssetDir && m.asset === curAssetDir) {
      if (curOutfit && m.outfit && m.outfit !== curOutfit) otherOutfit.push(m);
      else mine.push(m);
    } else other.push(m);
  }
  mine.sort((a, b) => (b.mtime || 0) - (a.mtime || 0));
  other.sort((a, b) => String(a.asset || '').localeCompare(String(b.asset || ''))
    || (b.mtime || 0) - (a.mtime || 0));
  return { mine, other, otherOutfit, inert };
}

export function sourceTag(m) {
  if (m.error) return '⚠ 数据损坏';
  if (m.kind && m.kind !== 'defect') return `〔${KIND_TAG[m.kind] || '读数'}·不可渲染〕`;
  const kind = `${m.poses || 0}姿态·最坏${m.sev_max ?? '?'}mm`;
  const outfit = m.outfit
    ? `·${m.outfit}${m.outfit_inferred ? '?' : ''}`
    : '·归属未登记';
  return kind + outfit;
}

export function groupLabel(text, n, tail = '') {
  return n > 0 ? `${text} · ${n} 份${tail}` : '';
}

export function sourceCard(m, opts = {}) {
  const { gate, curAssetDir, sevCss, esc, when, fmt } = opts;
  const e = esc || (x => String(x ?? ''));
  const td = m.tex_dims;
  const texInfo = td ? ` · 贴图 ${td.w}×${td.h}${td.pow2 ? '' : ' <span class="warn">⚠ 非2的幂</span>'}` : '';
  const kindTag = m.kind && m.kind !== 'defect' ? `<b>[${KIND_TAG[m.kind] || '读数'}]</b> ` : '';
  const metaHtml = m.error
    ? `<span class="warn">⚠ ${e(String(m.error).slice(0, 80))}</span>`
    : m.kind && m.kind !== 'defect'
      ? `${m.poses || 0}姿态 · ${m.kb}KB · <span style="color:var(--dim)">非缺陷导出，点开无网格可渲</span>`
      : `${m.poses || 0}姿态 · ${m.uv ? `${fmt ? fmt(m.uv) : m.uv} UV` : '无UV'} · ${m.textures || 0}贴图${texInfo}`
        + ` · <b style="color:${sevCss ? sevCss(m.sev_max, m.gate_mm || gate) : ''}">${m.sev_max ?? '?'}mm</b> · ${m.kb}KB`;
  const whoHtml = `<span style="color:var(--dim)">归属 ${e(m.asset || '未知')}`
    + `${m.outfit ? ` · ${e(m.outfit)}${m.outfit_inferred ? '（推定）' : ''}` : ''} ｜ 源件 ${e(m.src_name || '—')}`
    + (m.mode ? ` ｜ 模式 ${e(m.mode)}` : '')
    + ` ｜ 探针 ${e(m.probe_name || '无')}${m.skips ? ` <span class="warn">跳过 ${m.skips}</span>` : ''}`
    + ` ｜ ${when ? when(m.mtime) : ''}</span>`;
  return {
    kindTag,
    metaHtml,
    whoHtml,
    bad: m.error ? 1 : 0,
    kind: m.kind || 'defect',
    isMine: !!(m.asset && m.asset === curAssetDir),
  };
}
