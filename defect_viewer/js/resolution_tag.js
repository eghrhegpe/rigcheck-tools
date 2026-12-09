// 分辨率封顶标记（ADR-009 §二十.53）：three.json 的 resolution 字段 → 3D 页一行提示。
// 只描述分辨率，不描述缺陷；措辞里别出现「缺陷/破面」这类词，免得被当成质量判词。
export function resBadge(res) {
  if (!res || !res.gen || res.gen === 'unknown') return { hidden: true, html: '' };
  const mm = res.detail_mm == null ? '—' : String(res.detail_mm);
  const rule = res.rule ? ` <span style="color:#8a94a6">${esc(res.rule)}</span>` : '';
  if (res.capped) {
    return { hidden: false, html: `<span style="color:#e0a030">▲ 分辨率封顶 · 细节 ${mm}mm</span>${rule}` };
  }
  return { hidden: false, html: `<span style="color:#7bd88f">分辨率 ${mm}mm · 自适应</span>${rule}` };
}
function rule_text(s) { return String(s).replace(/[<>&]/g, c => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;' }[c])); }
function esc(s) { return rule_text(s); }
