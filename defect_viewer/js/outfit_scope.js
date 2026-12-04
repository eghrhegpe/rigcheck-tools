// 服装收敛单一前端判据（2026-12-04）：后端每条读数已带 outfit 水印，
// 这里只按顶栏服装过滤 + 出提示，不再让各页自己猜文件名/mtime。
// 「挂错图比没图更糟」：没有 outfit 字段的旧缓存行一律算隐藏，不冒充当前服装。
import { esc } from './util.js';

export function scopeRows(rows, outfit) {
  const all = Array.isArray(rows) ? rows : [];
  if (!outfit) return { rows: all, hidden: 0, total: all.length };
  const own = all.filter(x => x && x.outfit === outfit);
  return { rows: own, hidden: all.length - own.length, total: all.length };
}

export function outfitTag(row) {
  if (!row || !row.outfit) return '归属未登记';
  return row.outfit_inferred ? `${row.outfit}（推定）` : row.outfit;
}

export function scopeNote(hidden, label, outfit, testid = 'vw-outfit-hidden') {
  if (!hidden) return '';
  return `<div class="outfit-scope-note" data-testid="${esc(testid)}" `
    + `title="读数自带归属水印；这里不跨服装借用，避免挂错图">`
    + `已隐藏 ${hidden} 份其他服装/未归属的${esc(label || '读数')}`
    + `（当前服装：${esc(outfit || '未选')}）。切顶栏服装查看那一套。</div>`;
}
