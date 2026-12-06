/* 统一的 JSON 请求：超时一定抛错，不让页面永远停在“加载中”。 */
export const FETCH_TIMEOUT_MS = 15000;

/**
 * fetch + 超时 + JSON 解析。返回解析后的 body；HTTP 非 2xx 与超时都抛出
 * 带人话 message 的 Error，调用方现有的 catch/空态就能显示原因。
 * opts 里的 timeout 不传给 fetch（fetch 只认 signal/headers/method/body 等）。
 */
export async function fetchJson(url, opts = {}) {
  const { timeout = FETCH_TIMEOUT_MS, ...init } = opts;
  const ctrl = new AbortController();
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
      const label = timeout < 1000 ? `${timeout}ms` : `${Math.round(timeout / 1000)}s`;
      throw new Error(`请求超时（${label}）`);
    }
    throw e;
  } finally {
    if (timer) clearTimeout(timer);
  }
}
