// finding_glossary 的 node 单测：契约是「每个码都必须给得出 what + act，未知码必须老实说不知道」。
// 跑法：node js/finding_glossary.test.mjs（doctor 的 viewer_js_tests 会串跑）。
import { findingHuman, findingParts, FINDING_TEXT } from './finding_glossary.js';

let pass = 0, fail = 0;
const ok = (cond, label, extra = '') => {
  if (cond) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}${extra ? `\n    ${extra}` : ''}`); }
};

// ① 码表本身：每条都得有两段，且不许是空话（长度下限挡住占位符）
for (const [code, v] of Object.entries(FINDING_TEXT)) {
  ok(!!v.what && v.what.length >= 8, `${code} 有「出了什么事」`, JSON.stringify(v));
  ok(!!v.act && v.act.length >= 8, `${code} 有「下一步动作」`, JSON.stringify(v));
  ok(!('要' in v), `${code} 没有遗留占位键`, JSON.stringify(v));
}

// ② 判定器抓到的码必须全在表里——漏一个，页面上就是裸 code
const GATE_CODES = [
  'PARSE', 'RIG_NO_SKIN', 'RIG_NO_WEIGHTS', 'RIG_NO_JOINTS', 'RIG_EMPTY_SKIN',
  'JOINT_INDEX_OOR', 'UNWEIGHTED_VERTS', 'WEIGHT_SUM', 'ANIM_CONSTANT',
  'SPLIT_NOT_ACCEPTED', 'TRI_BUDGET', 'VERT_BUDGET', 'JOINT_PALETTE',
  'JOINTS_1', 'MAX_INFLUENCES', 'MULTI_SKIN_ANATOMY', 'WEIGHTS_SPARSE_SKIPPED',
  'EMPTY_CHAIN', 'TWIST_FED', 'TOO_DOMINANT',
];
for (const c of GATE_CODES) ok(!!findingHuman(c), `闸门码 ${c} 已收录`);

// ③ 未知码不硬翻：返回 null，让调用方保留原始 msg
ok(findingHuman('SOME_NEW_CODE') === null, '未知码 → null');
ok(findingHuman('') === null, '空码 → null');
ok(findingHuman(undefined) === null, 'undefined → null');

// ④ findingParts：带原始读数（数字不能被翻译吃掉）
{
  const p = findingParts('WEIGHT_SUM', '32 行权重和偏离 1.0 超过 0.01');
  ok(p && p.what.includes('权重和') && p.act.includes('归一化'), 'WEIGHT_SUM 人话+动作');
  ok(p && p.raw === '32 行权重和偏离 1.0 超过 0.01', '原始 msg 原样保留');
  ok(findingParts('SOME_NEW_CODE', 'x') === null, '未知码 parts → null');
}

console.log(`\nfinding_glossary：${pass} 过 / ${fail} 红`);
process.exit(fail ? 1 : 0);
