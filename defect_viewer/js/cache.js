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
