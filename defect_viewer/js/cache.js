/* 前端缓存：一张表记拉取时刻，刷新清空，页头显示数据是什么时候的。 */
import { fetchJson } from './fetch_json.js';
const _CACHES = {};                                                 // {表名: {键: {at, val}}}
export const cacheGet = (n, k) => _CACHES[n]?.[k]?.val;
export const cacheSet = (n, k, v) => { (_CACHES[n] ??= {})[k] = { at: Date.now(), val: v }; return v; };
export const cacheAge = (n, k) => {
  const t = _CACHES[n]?.[k]?.at;
  return t ? new Date(t).toTimeString().slice(0, 8) : null;
};
export const clearCaches = () => { for (const n of Object.keys(_CACHES)) delete _CACHES[n]; };
export const cacheDel = (n, k) => { if (_CACHES[n]) delete _CACHES[n][k]; };

const _PENDING = {};                                                    // {"表名\u0000键": [Promise, 清场函数]}
export async function cachedJson(n, k, url) {
  const hit = cacheGet(n, k);
  if (hit) return hit;
  const pk = n + "\u0000" + k;
  const inflight = _PENDING[pk];
  if (inflight) return inflight[0];                                     // 并发首发把同一 URL 各发一遍（CDP 实测 2 次）
  let settle;
  const p = fetchJson(url, { timeout: 15000 }).catch(() => null)
    .then(v => { if (v) cacheSet(n, k, v); settle && settle(); return v; });
  const drop = () => { if (_PENDING[pk] && _PENDING[pk][0] === p) delete _PENDING[pk]; };
  settle = drop;
  _PENDING[pk] = [p, drop];
  return p;
}
