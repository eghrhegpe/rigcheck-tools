/* 变体池的唯一筛选入口：卡片、chip、3D 首版、四模同看共用同一份口径。

之前 7 个调用点各写一遍 `(pm.variants||[]).filter(registered && !broken)` + gen/outfit
过滤；任何一处改判据，其余不跟，就会出现「chip 有、舞台没有」或「四模选了另一版」。
这里只做纯筛选，不碰 DOM、不读 curGen。
*/
export function variantPool(pm, genDir = null, opts = {}) {
  const all = Array.isArray(pm?.variants) ? pm.variants : [];
  const genScoped = genDir ? all.filter(v => v.dir === genDir) : all;
  let scoped = genScoped;
  if (opts.outfit) {
    const own = scoped.filter(v => {
      const s = String(v.name || '').replace(/\\/g, '/');
      return s.startsWith(opts.outfit + '/') || s.includes('/' + opts.outfit + '/');
    });
    if (own.length) scoped = own;   // 当前服装有归属件才收窄；跨服装回溯时保留全源
  }
  if (opts.objOnly) {
    scoped = scoped.filter(v => v.format === 'obj' || /\.obj$/i.test(String(v.name || '')));
  }
  return {
    all,
    genScoped,
    scoped,
    healthy: scoped.filter(v => !v.broken),
    playable: scoped.filter(v => v.registered && !v.broken),
    allPlayable: all.filter(v => v.registered && !v.broken),
  };
}
