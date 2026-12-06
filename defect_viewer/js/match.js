/* 资产和它的形变读数怎么对上：先认显式声明，再看目录名，最后按生成源近似。纯函数，好单测。 */
import { glbStemOf, jsonStemOf } from './configs.js';

export function matchAssetDefect(a, prefix, metas) {
  if (!Array.isArray(metas)) throw new Error('matchAssetDefect: metas 必须是数组（调用点漏传?）');
  if (!a) return { meta: null, how: 'no-asset' };
  const own = metas.filter(m => (m.name || '').startsWith(prefix) && m.asset === a.dir && !m.error)
    .sort((x, y) => y.mtime - x.mtime);
  const want = glbStemOf(a).toLowerCase();
  const srcStem = m => (((m?.src_name || m?.src || m?.glb || m?.source || '')).split(/[\\/]/).pop() || '')
    .replace(/\.[^.]+$/, '').toLowerCase();
  const exact = want && own.filter(m => srcStem(m) === want || jsonStemOf(m.name, prefix).toLowerCase() === want);
  const seamHasFull = m => m.seam_worst_mm != null && m.mode !== 'structure';
  const newer = (x, y) => {
    const gx = Date.parse(x.generated || '') || 0, gy = Date.parse(y.generated || '') || 0;
    if (gx !== gy) return gy - gx;
    if ((x.poses || 0) !== (y.poses || 0)) return (y.poses || 0) - (x.poses || 0);
    return String(x.file || '').localeCompare(String(y.file || ''));
  };
  if (exact && exact.length) {
    const full = exact.filter(seamHasFull);
    const pick = full.length ? full.sort((x, y) => y.mtime - x.mtime || newer(x, y))[0] : exact[0];
    return { meta: pick, how: 'exact' };
  }
  if (own.length) {
    const full = own.filter(seamHasFull);
    return { meta: full.length ? full.sort((x, y) => y.mtime - x.mtime || newer(x, y))[0] : own[0], how: 'older' };
  }
  return { meta: null, how: want ? 'none' : 'no-glb' };
}
