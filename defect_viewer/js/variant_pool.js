/* 变体池唯一筛选入口：卡片、chip、3D 首版、四模共用。
   以前 7 处各写一遍过滤，改一处其余不跟，就出现「chip 有、舞台没有」。只筛不画。 */
const normDir = dir => String(dir || '').replace(/\\/g, '/');

export function variantPool(pm, genDir = null, opts = {}) {
  const all = Array.isArray(pm?.variants) ? pm.variants : [];
  const genScoped = genDir ? all.filter(v => normDir(v.dir) === normDir(genDir)) : all;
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

export function strictVariantTarget(pm, asset, ref) {
  if (!ref || ref.invalid || ref.asset !== asset?.dir) return null;
  const exact = variantPool(pm).all.filter(v => v.model_ref === ref.model);
  if (exact.length !== 1 || !exact[0].registered || exact[0].broken) return null;
  const model = exact[0], gens = asset.generations || [];
  const owners = gens.filter(g => g.dir && normDir(g.dir) === normDir(model.dir));
  if (!gens.length) return {model, gen:null, outfit:null};
  if (owners.length !== 1) return {model, unresolvedScope:true};
  const {name:gen, outfit} = owners[0];
  if (!gen || gens.filter(g => g.name === gen).length !== 1
      || (outfit && !(asset.outfits || []).some(o => o.name === outfit))) {
    return {model, unresolvedScope:true};
  }
  return {model, gen, outfit:outfit || null};
}
