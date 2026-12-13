// glbGateBriefHtml 的白话层契约：命中码必须出现「人话 + 动作 + 原始读数」三段，
// 未收录码必须原样回落 msg（不硬翻、不吞数字）。node 直跑，无 DOM。
import { glbGateBriefHtml } from './util.js';

let pass = 0, fail = 0;
const ok = (cond, label, extra = '') => {
  if (cond) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}${extra ? `\n    ${extra}` : ''}`); }
};

const gg = (findings) => ({ verdict: 'FAIL', findings });
const html = g => glbGateBriefHtml(g);

// ① 已知码：三段齐全，顺序是「人话 → 读数 → 动作」
{
  const h = html(gg([{ level: 'FAIL', code: 'WEIGHT_SUM', msg: '32 行权重和偏离 1.0 超过 0.01' }]));
  ok(h.includes('权重和不是 1'), '出现人话', h.slice(0, 0));
  ok(h.includes('读数：32 行权重和偏离 1.0 超过 0.01'), '原始读数原样保留');
  ok(h.indexOf('权重和不是 1') < h.indexOf('读数：'), '人话排在读数前');
  ok(h.includes('Normalize All'), '动作里给出可执行落点');
  ok(h.indexOf('读数：') < h.indexOf('Normalize All'), '动作排在读数后');
}

// ② 未收录码：整行回落 msg，不出现「读数：」前缀（那是翻译成功才该有的结构）
{
  const h = html(gg([{ level: 'WARN', code: 'SOME_NEW_CODE', msg: '新码的原始判词' }]));
  ok(h.includes('新码的原始判词'), '回落保留 msg');
  ok(!h.includes('读数：'), '未翻译码不伪造读数段');
}

// ③ 混合：已知 + 未知共存，各自的渲染路径互不影响
{
  const h = html(gg([
    { level: 'FAIL', code: 'UNWEIGHTED_VERTS', msg: '8 个顶点权重全 0' },
    { level: 'WARN', code: 'UNKNOWN_X', msg: '未知判词' },
  ]));
  ok(h.includes('钉在原地'), '已知码走白话');
  ok(h.includes('未知判词'), '未知码仍可见');
}

// ④ 空 findings：仍是「无 FAIL/WARN findings」的绿块，不被白话层带崩
ok(html(gg([])).includes('无 FAIL/WARN findings'), '空 findings 走绿块');

console.log(`\nglbgate_brief：${pass} 过 / ${fail} 红`);
process.exit(fail ? 1 : 0);
