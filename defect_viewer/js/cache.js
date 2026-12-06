/* 前端缓存：一张表记拉取时刻，刷新清空，页头显示数据是什么时候的。 */
import { fetchJson } from './fetch_json.js';
const _CACHES = {};                                                 // {表名: {键: {at, val}}}
export const cacheGet = (n, k) => _CACHES[n]?.[k]?.val;
export const cacheSet = (n, k, v) => { (_CACHES[n] ??= {})[k] = { at: Date.now(), val: v }; return v; };
export const cacheAge = (n, k) => {
  const t = _CACHES[n]?.[k]?.at;
  return t ? new Date(t).toTimeString().slice(0, 8) : null;
};
let _CACHE_EPOCH = 0;                                                  // 每次清/删缓存递增；在途旧请求不得再写回
export const cacheEpoch = () => _CACHE_EPOCH;
export const clearCaches = () => {
  _CACHE_EPOCH++;
  for (const n of Object.keys(_CACHES)) delete _CACHES[n];
  for (const pk of Object.keys(_PENDING)) delete _PENDING[pk];
};
export const cacheDel = (n, k) => {
  _CACHE_EPOCH++;
  if (_CACHES[n]) delete _CACHES[n][k];
  delete _PENDING[n + "\u0000" + k];
};

/** HTTP 200 也可能是后端错误信封；这种 payload 不能写进缓存，否则一次抖动会钉死到刷新。 */
export const isErrorPayload = v => !!v && typeof v === 'object' && !Array.isArray(v)
  && ((typeof v.error === 'string' && v.error.length > 0) || v.ok === false);

const _PENDING = {};                                                    // {"表名\u0000键": [Promise, 清场函数]}
export async function cachedJson(n, k, url) {
  const hit = cacheGet(n, k);
  if (hit) return hit;
  const pk = n + "\u0000" + k;
  const inflight = _PENDING[pk];
  if (inflight) return inflight[0];                                     // 并发首发把同一 URL 各发一遍（CDP 实测 2 次）
  const epoch = _CACHE_EPOCH;
  let settle;
  const p = fetchJson(url, { timeout: 15000 }).catch(() => null)
    .then(v => {
      const current = _CACHE_EPOCH === epoch && _PENDING[pk]?.[0] === p;
      if (current && v && !isErrorPayload(v)) cacheSet(n, k, v);
      settle && settle();
      return v;
    });
  const drop = () => { if (_PENDING[pk] && _PENDING[pk][0] === p) delete _PENDING[pk]; };
  settle = drop;
  _PENDING[pk] = [p, drop];
  return p;
}
