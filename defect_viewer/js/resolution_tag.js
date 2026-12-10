// 分辨率档位标记（ADR-009 §二十.53–55）：three.json 的 resolution 字段 → 3D 页一行提示。
// 三档：remesh-capped（贴顶带，细节到毫米级就没了）/ high-density（h3.1 那类高精度源）/ adaptive。
// 只描述分辨率，不描述缺陷；措辞里别出现「缺陷/破面」，免得被当成质量判词。
export function resBadge(res) {
  if (!res || !res.gen || res.gen === 'unknown') return { hidden: true, html: '' };
  // 尺度出带优先：读出来的世界尺寸都不对，别在同一行再谈「分辨率档位」（ADR-009 §二十.57）
  if (res.scale && res.scale !== 'ok') {
    const bb = res.bbox_mm == null ? '—' : String(res.bbox_mm);
    const why = res.scale === 'unit-suspect' ? '疑似 100× 单位错乱' : '疑似过小/贴片件';
    return { hidden: false, html: `<span style="color:#e05a5a">尺度异常 · bbox ${bb}mm（${why}）</span>` };
  }
  const pct = res.detail_rel_pct == null ? '—' : String(res.detail_rel_pct);
  const mm = res.detail_mm == null ? null : String(res.detail_mm);
  const rule = res.rule ? ` <span style="color:#8a94a6">${esc(res.rule)}</span>` : '';
  const size = res.tris ? `（${Number(res.tris).toLocaleString()} 面）` : '';
  if (res.capped) {
    return { hidden: false, html: `<span style="color:#e0a030">▲ 分辨率封顶 · 细节 ${pct}% 身高</span>${rule}` };
  }
  if (res.gen === 'high-density') {
    return { hidden: false, html: `<span style="color:#7fb2e5">高密度源 ${size} · 细节 ${pct}%</span>${rule}` };
  }
  return { hidden: false, html: `<span style="color:#7bd88f">自适应 · 细节 ${pct}%${mm ? `（约 ${mm}mm）` : ''}</span>${rule}` };
}
function esc(s) { return String(s).replace(/[<>&]/g, c => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;' }[c])); }
