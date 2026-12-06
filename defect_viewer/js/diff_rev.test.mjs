// diffWorse 的 node 单测：口径换过的键不许当恶化展示。
// 跑法：node js/diff_rev.test.mjs（doctor 的 viewer_js_tests 会串跑）。
import { diffWorse, METRIC_REV } from './diff_rev.js';

let pass = 0, fail = 0;
const eq = (actual, want, label) => {
  const a = JSON.stringify(actual), w = JSON.stringify(want);
  if (a === w) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}\n    got:  ${a}\n    want: ${w}`); }
};

const rows = [
  { key: 'sheet_comps', worse: true, delta: 2, label: '薄片块' },
  { key: 'boundary_edges', worse: true, delta: 9, label: '边界边' },
];

// 旧文件：没有 metric_rev，薄片那列含义不同，必须被挡掉
const old = diffWorse({ metrics: rows });
eq(old.stale, ['sheet_comps'], '旧 Δ 只挡薄片键');
eq(old.worse.map(m => m.key), ['boundary_edges'], '旧 Δ 仍保留其他恶化行');

// 新文件：两列都可用
const fresh = diffWorse({ metric_rev: METRIC_REV, metrics: rows });
eq(fresh.stale, [], '新 Δ 不挡任何键');
eq(fresh.worse.map(m => m.key), ['sheet_comps', 'boundary_edges'], '新 Δ 两行都留');

// 缺 metrics 时不许抛
eq(diffWorse({}).worse, [], '空 Δ 返回空列表');

console.log(`diff_rev: ${pass} 通过 / ${fail} 失败`);
process.exit(fail ? 1 : 0);
