import assert from 'node:assert/strict';
import { createJobClient, JOB_ENDPOINTS, JOB_KIND_LABEL } from './jobs.js';

let pass = 0, fail = 0;
const test = (name, fn) => {
  try { fn(); pass++; console.log(`ok ${name}`); }
  catch (e) { fail++; console.error(`fail ${name}: ${e.message}`); }
};

test('作业端点映射覆盖三类长任务', () => {
  assert.equal(JOB_ENDPOINTS.defect, '/api/defect');
  assert.equal(JOB_ENDPOINTS.animdefect, '/api/defect');
  assert.equal(JOB_ENDPOINTS['render-variant'], '/api/render-variant');
  assert.ok(JOB_KIND_LABEL.animdefect);
});

test('submit 发 POST /api/jobs 并返回 job', async () => {
  const calls = [];
  const fetchJson = async (url, opts) => {
    calls.push([url, opts]);
    return { ok: true, job: { id: 'job_x', status: 'queued', kind: 'defect' } };
  };
  const c = createJobClient({ fetchJson, sleep: async () => {} });
  const job = await c.submit('defect', { path: 'a.glb' });
  assert.equal(job.id, 'job_x');
  assert.equal(calls[0][0], '/api/jobs');
  assert.equal(calls[0][1].method, 'POST');
  assert.deepEqual(JSON.parse(calls[0][1].body), { kind: 'defect', payload: { path: 'a.glb' } });
});

test('wait 轮询到 done 并回报中间态', async () => {
  const seq = [
    { id: 'job_y', status: 'running', progress: '运行中（已 1s）' },
    { id: 'job_y', status: 'done', progress: '完成', result: { out: 'x.json' } },
  ];
  let i = 0;
  const fetchJson = async () => seq[Math.min(i++, seq.length - 1)];
  const ticks = [];
  const c = createJobClient({ fetchJson, sleep: async () => {} });
  const job = await c.wait('job_y', { interval: 1, onTick: j => ticks.push(j.status) });
  assert.equal(job.status, 'done');
  assert.deepEqual(ticks, ['running', 'done']);
});

test('submit 失败时抛错，不返回假 job', async () => {
  const fetchJson = async () => ({ error: '未知作业类型' });
  const c = createJobClient({ fetchJson, sleep: async () => {} });
  await assert.rejects(() => c.submit('bad', {}), /未知作业类型/);
});

console.log(`\n${pass} 通过 / ${fail} 失败`);
if (fail) process.exit(1);
