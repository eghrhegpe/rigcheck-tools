/* 数据层：单份 defect JSON 的取数、缓存、归一化与错误态；页面渲染仍归 app.js。 */
import { fetchJson } from './fetch_json.js';
import { cacheGet, cacheSet, cacheEpoch } from './cache.js';
import { esc } from './util.js';

export function createDataLoader(ctx) {
  const { $, statsEmpty, getToken, getAsset, getMetas, getD, setD,
    normalizeD, emptyD } = ctx;

  return async function loadJson(url, token = null, signal = null, preview = null) {
    const current = () => (token === null || token === getToken()) && (preview?.current?.() ?? true);
    if (!current()) return false;
    if (!url) {
      setD(Object.assign(emptyD(), { no_source: true }));
      const e = statsEmpty({ D: getD(), DATA: '', curAsset: getAsset(), metas: getMetas() });
      if (e) $('stats').textContent = e.text;
      return true;
    }
    if (!preview) $('stats').textContent = '正在加载数据…（defect json 可达数 MB）';
    const epoch = cacheEpoch();
    try {
      const cachable = url.startsWith('/_rigcheck/reports/');
      const hit = cachable && cacheGet('defect', url);
      if (hit) {
        if (!current() || epoch !== cacheEpoch()) return false;
        if (preview?.accept && !preview.accept(hit)) return false;
        setD(normalizeD(hit));
        return true;
      }
      const doc = await fetchJson(url, { timeout: 20000, signal });
      if (!current() || epoch !== cacheEpoch()) return false;
      if (preview?.accept && !preview.accept(doc)) return false;
      if (cachable) cacheSet('defect', url, doc);
      setD(normalizeD(doc));
      return true;
    } catch (e) {
      if (preview || !current() || epoch !== cacheEpoch() || signal?.aborted) return false;
      setD(Object.assign(emptyD(), { load_error: String(e) }));
      const em = statsEmpty({ D: getD(), DATA: url, curAsset: getAsset(), metas: getMetas(), esc });
      if (em) $('stats').textContent = em.text;
      return true;
    }
  };
}
