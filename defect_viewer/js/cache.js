// defect_viewer 前端缓存层（拆分第四批，2026-11-30）——从 app.js 原样外提，行为零改动。
// R13-F8 口径：原先四份手写缓存三种失效策略（参考图在晋升时删、变体/UV/逐件从不删），
// ⟳ 也不清它们，且页面不露出「看的是缓存还是现值」——统一成一份带拉取时刻的表，
// ⟳ 整体清空、各页页头显时点。表是模块私有状态，外部只走这五个函数。
const _CACHES = {};                                                 // {表名: {键: {at, val}}}
export const cacheGet = (n, k) => _CACHES[n]?.[k]?.val;
export const cacheSet = (n, k, v) => { (_CACHES[n] ??= {})[k] = { at: Date.now(), val: v }; return v; };
export const cacheAge = (n, k) => {
  const t = _CACHES[n]?.[k]?.at;
  return t ? new Date(t).toTimeString().slice(0, 8) : null;
};
export const clearCaches = () => { for (const n of Object.keys(_CACHES)) delete _CACHES[n]; };
export const cacheDel = (n, k) => { if (_CACHES[n]) delete _CACHES[n][k]; };

// 值缓存的唯一取法：命中即返，未命中才 fetch；失败（含 JSON 解析不了）返回 null 且不写表，下次自然重试。
// 刻意不判 `r.ok`：后端有端点回 200+ok:false（147 §三 记录在案），判读留给各页看字段。
// 名字别缩回 loadJson：app.js:55 已有顶层 `loadJson(url)`（把 defect 读数装进 D），同名会撞成
// ES module 顶层重复绑定 → 整个模块初始化中断、页面全空且无报错（2026-12-01 实测踩过）。
// 注意 `partmap` / `uv` 两张表仍存 Promise——它们要在并发渲染里去重同一个请求，
// 且页头 hdrAge 读的是它们，语义与这里的值缓存不同，别顺手统一。
const _PENDING = {};                                                    // {"表名\u0000键": [Promise, 清场函数]}
export async function cachedJson(n, k, url) {
  const hit = cacheGet(n, k);
  if (hit) return hit;
  const pk = n + "\u0000" + k;
  const inflight = _PENDING[pk];                                        // R28-F14：值缓存此前不去重，
  if (inflight) return inflight[0];                                     // 并发首发把同一 URL 各发一遍（CDP 实测 2 次）
  let settle;
  const p = fetch(url).then(r => r.json()).catch(() => null)
    .then(v => { if (v) cacheSet(n, k, v); settle && settle(); return v; });
  const drop = () => { if (_PENDING[pk] && _PENDING[pk][0] === p) delete _PENDING[pk]; };
  settle = drop;
  _PENDING[pk] = [p, drop];
  return p;
}
