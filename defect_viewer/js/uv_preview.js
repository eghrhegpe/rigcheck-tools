/* UV 就地预览选哪件：能画的 OBJ 就行，分件读数不是前提。 */
const norm = s => String(s || '').replace(/\\/g, '/');
const isObj = v => !!v && !v.broken
  && (String(v.format || '').toLowerCase() === 'obj' || /\.obj$/i.test(norm(v.name)));

export function pickUvPreviewVariant(variants, outfit, genDir) {
  const objs = (variants || []).filter(isObj);
  const inGen = genDir ? objs.filter(v => norm(v.dir) === norm(genDir)) : objs;
  const inOutfit = outfit
    ? inGen.filter(v => {
        const s = norm(v.name);
        return s.startsWith(outfit + '/') || s.includes('/' + outfit + '/');
      })
    : inGen;
  const pool = inOutfit.length ? inOutfit : inGen;
  const uvObj = pool.find(v => /(^|\/)智能UV\//i.test(norm(v.name)))
    || pool.find(v => /(^|\/)[^/]*uv[^/]*\//i.test(norm(v.name)))
    || pool.find(v => /uv/i.test(norm(v.name)))
    || null;
  return { pool, uvObj, scope: inOutfit.length ? 'outfit' : (genDir ? 'gen' : 'all') };
}
