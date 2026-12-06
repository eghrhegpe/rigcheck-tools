// Δ 的口径版本：含义变了的指标不能跨版本比大小（sheet_comps 在 rev2 从「对原点的体积≈0」改成「最小主轴厚度<0.1mm」）。
export const METRIC_REV = 2;

const CHANGED_KEYS = { sheet_comps: 2 };

// 返回可用的恶化行，以及被口径变化挡掉的键；旧文件没有 metric_rev，一律当 rev0。
export function diffWorse(dd) {
  const rev = dd?.metric_rev || 0;
  const stale = Object.keys(CHANGED_KEYS).filter(k => rev < CHANGED_KEYS[k]);
  const worse = (dd?.metrics || []).filter(m => m.worse && !stale.includes(m.key));
  return { worse, stale };
}
