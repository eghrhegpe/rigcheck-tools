// 数据源选择器的判据（拆分第十四批，2026-12-06）——P3 试点第四步（docs/1028）。
// 准入线（docs/169）：纯函数，不碰 DOM；sevCss / 格式化由调用方注入。
//
// 抽它的理由：`renderSources()` 里「分四桶 + 两套排序 + 三种标签」是纯判断，
// 却和 `<optgroup>` / `data-*` / onclick 混在一起。四条判据此前只能靠肉眼在浏览器里点：
//   ① 四个桶（本资产本服装 / 本资产其他服装 / 其他资产 / 不可渲染）的分界
//   ② 本资产按 mtime 倒序、其他资产按资产名再 mtime 的两套排序
//   ③ 读数标签（数据损坏 / 不可渲染 / N 姿态·最坏 X mm·服装）
//   ④ 贴图"非 2 的幂"的黄色警示
// 现在它们由 source_picker.test.mjs 钉住。

// R13-F9：下拉「轮廓对照读数」与卡片「轮廓对照」曾是两份文案，收成一份表。
export const KIND_TAG = { overlay: '轮廓对照', intake: '进门体检', misc: '读数' };

// 四个桶。`curAssetDir` 缺省（未选资产）时，所有可用读数都进「其他资产」——
// 与旧实现一致：没有当前资产就没有「本资产」可言，不能默默把它们当自己的。
/**
 * @param {Array<Record<string, any>>} metas
 * @param {{curAssetDir?: string|null, curOutfit?: string|null}} [opts]
 */
export function groupSources(metas, { curAssetDir, curOutfit } = {}) {
  const mine = [], other = [], inert = [], otherOutfit = [];
  for (const m of metas || []) {
    if (m.error || (m.kind && m.kind !== 'defect')) inert.push(m);
    else if (curAssetDir && m.asset === curAssetDir) {
      // 同资产但别的服装：不混进本套判读，单列一组（能查、能切、不默认混入）
      if (curOutfit && m.outfit && m.outfit !== curOutfit) otherOutfit.push(m);
      else mine.push(m);
    } else other.push(m);
  }
  mine.sort((a, b) => (b.mtime || 0) - (a.mtime || 0));
  other.sort((a, b) => String(a.asset || '').localeCompare(String(b.asset || ''))
    || (b.mtime || 0) - (a.mtime || 0));
  return { mine, other, otherOutfit, inert };
}

// 下拉里的读数标签（`〔…〕`/`N姿态…` 那一截）。
export function sourceTag(m) {
  if (m.error) return '⚠ 数据损坏';
  if (m.kind && m.kind !== 'defect') return `〔${KIND_TAG[m.kind] || '读数'}·不可渲染〕`;
  const kind = `${m.poses || 0}姿态·最坏${m.sev_max ?? '?'}mm`;
  const outfit = m.outfit
    ? `·${m.outfit}${m.outfit_inferred ? '?' : ''}`
    : '·归属未登记';
  return kind + outfit;
}

// 下拉分组标题：带计数，空组不出标题（与旧实现 `grp()` 同义）。
export function groupLabel(text, n, tail = '') {
  return n > 0 ? `${text} · ${n} 份${tail}` : '';
}

// 资产卡的读数摘要（`<span style="color:var(--dim)">` 那一截 + 归属行）。
// 为什么它进模块：这里四条判据以前只能靠肉眼看浏览器——
//   ① 色阶必须用**每份读数自己的 gate**（m.gate_mm），拿当前资产的 gate 给别人的读数上色 = 一屏两口径
//   ② 贴图非 2 的幂要黄标
//   ③ 损坏读数只露错误前 80 字（防一屏堆栈）
//   ④ 服装是推定的加「（推定）」
// esc / when / fmt / sevCss 全部注入：模块不引 app.js 的状态。
/**
 * @param {Record<string, any>} m
 * @param {{gate?: number|null, curAssetDir?: string|null, sevCss?: Function,
 *   esc?: Function, when?: Function, fmt?: Function}} [opts]
 */
export function sourceCard(m, { gate, curAssetDir, sevCss, esc, when, fmt } = {}) {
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
