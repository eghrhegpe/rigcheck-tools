// 部件口径单测（2026-12-06，docs/1025）——把「连通块 / 语义部件 / 绑定级部件」
// 钉成单一来源，防止 UI 回退到单字「件」或三种口径互换。
// 直接跑：node defect_viewer/js/part_terms.test.mjs
import { PART_TERMS, partTerm } from './configs.js';

let pass = 0, fail = 0;
const eq = (actual, want, label) => {
  const a = JSON.stringify(actual), w = JSON.stringify(want);
  if (a === w) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}\n    got:  ${a}\n    want: ${w}`); }
};

// ① 三种口径都在，且互不重名
eq(Object.keys(PART_TERMS).sort(), ['binding', 'component', 'semantic'], '① 三种口径齐全');
const shorts = Object.values(PART_TERMS).map(t => t.short);
eq(new Set(shorts).size, shorts.length, '① short 互不重名');
eq(shorts.includes('件'), false, '① 不再吐单字「件」');

// ② 名称与兄弟会话定的流程一致（G2 拆分→补全 语义 / U1 绑定）
eq(PART_TERMS.component.short, '连通块', '② 拓扑壳 = 连通块');
eq(PART_TERMS.semantic.short, '语义部件', '② G2 拆分→补全 产物 = 语义部件');
eq(PART_TERMS.binding.short, '绑定级部件', '② U1 产物 = 绑定级部件');

// ③ 未知口径回落连通块，不静默变 undefined / 单字件
eq(partTerm('component'), '连通块', '③ 正常取值');
eq(partTerm('typo'), '连通块', '③ 未知口径回落连通块');
eq(partTerm(undefined), '连通块', '③ 缺参回落连通块');

console.log(`\n${pass} 通过 / ${fail} 失败`);
process.exit(fail ? 1 : 0);
