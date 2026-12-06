// UV 就地 3D 密度预览的候选选择（2026-12-06）。
// 旧实现先按 registered 过滤，把没跑过 multipart 的智能UV OBJ 全排除，入口点了没反应；
// 3D 预览只需要「能画的 OBJ」，分件读数不是前置条件。这里把选择逻辑抽成纯函数，单测锁住。
const norm = s => String(s || '').replace(/\\/g, '/');
const isObj = v => !!v && !v.broken
  && (String(v.format || '').toLowerCase() === 'obj' || /\.obj$/i.test(norm(v.name)));

// 优先级：路径里有 智能UV/ 的件 > 路径段含 uv 的件 > 文件名含 uv 的件。
// 先按生成源收窄，再按服装收窄；服装没有匹配时退回该生成源（保持旧行为，不跨生成源借件）。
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
