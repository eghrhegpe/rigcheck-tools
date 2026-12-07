/* Blender 长任务的客户端：提交一次，轮询到 done/error；页面关掉服务端仍继续。 */
/** 作业类型对应的后端处理体；端点盘点据此把同步端点也认作「在用」。 */
export const JOB_ENDPOINTS = {
  analyze: '/api/analyze',
  defect: '/api/defect',
  animdefect: '/api/defect',
  'render-variant': '/api/render-variant',
  'compare-shots': '/api/compare-shots',
};

export const JOB_KIND_LABEL = {
  analyze: '进门快速分析',
  defect: '形变 defect 导出',
  animdefect: '动作逐帧 defect 导出',
  'render-variant': '白模分色渲图',
  'compare-shots': '单版实渲对照',
};

/**
 * @param {{fetchJson: Function, sleep?: (ms: number) => Promise<void>}} deps
 */
export function createJobClient({ fetchJson, sleep }) {
  const sleepFn = sleep || (ms => new Promise(resolve => setTimeout(resolve, ms)));

  async function submit(kind, payload = {}) {
    const r = await fetchJson('/api/jobs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kind, payload }),
      timeout: 15000,
    });
    if (!r || r.error || !r.job) throw new Error(r?.error || '作业提交失败');
    return r.job;
  }

  async function get(id) {
    return fetchJson('/api/jobs/' + encodeURIComponent(id), { timeout: 10000 });
  }

  async function list(opts = {}) {
    const qs = new URLSearchParams();
    if (opts.active) qs.set('active', '1');
    if (opts.limit) qs.set('limit', String(opts.limit));
    const r = await fetchJson('/api/jobs' + (qs.toString() ? '?' + qs.toString() : ''), { timeout: 10000 });
    return Array.isArray(r?.jobs) ? r.jobs : [];
  }

  /**
   * 轮询到终态；onTick 每轮都收到作业快照。返回最后一份快照（不抛业务失败）。
   * @param {string} id
   * @param {{interval?: number, timeout?: number, onTick?: (job: any) => void}} opts
   */
  async function wait(id, opts = {}) {
    const interval = opts.interval ?? 1000;
    const timeout = opts.timeout ?? 0;
    const started = Date.now();
    for (;;) {
      const job = await get(id);
      opts.onTick?.(job);
      if (job.status === 'done' || job.status === 'error') return job;
      if (timeout > 0 && Date.now() - started > timeout) return job;
      await sleepFn(interval);
    }
  }

  return { submit, get, list, wait };
}
