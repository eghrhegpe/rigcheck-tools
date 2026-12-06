/* 统一的 JSON 请求：超时一定抛错，不让页面永远停在“加载中”。 */
export const FETCH_TIMEOUT_MS = 15000;

/** fetch + 超时 + JSON 解析：HTTP 非 2xx 和超时都抛错，调用方的 catch 直接显示原因。 */
export async function fetchJson(url, opts = {}) {
  const { timeout = FETCH_TIMEOUT_MS, signal: outer, ...init } = opts;
  const ctrl = new AbortController();
  let cancelledByCaller = false;
  const onAbort = () => { cancelledByCaller = true; ctrl.abort(); };
  if (outer) {
    if (outer.aborted) onAbort();
    else outer.addEventListener('abort', onAbort, { once: true });
  }
  const timer = timeout > 0
    ? setTimeout(() => ctrl.abort(), timeout)
    : null;
  try {
    const r = await fetch(url, { ...init, signal: ctrl.signal });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    return await r.json();
  } catch (e) {
    // AbortController 的中止在 Chrome 里表现为 AbortError；别把用户引到信号量。
    if (e?.name === 'AbortError') {
      if (cancelledByCaller) throw new Error('请求已取消');
      const label = timeout < 1000 ? `${timeout}ms` : `${Math.round(timeout / 1000)}s`;
      throw new Error(`请求超时（${label}）`);
    }
    throw e;
  } finally {
    if (timer) clearTimeout(timer);
    outer?.removeEventListener?.('abort', onAbort);
  }
}
