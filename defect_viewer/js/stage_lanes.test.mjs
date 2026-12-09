// stage_lanes.js 的 node 单测：只测纯函数，不碰 DOM / 不连服务。
// 锁三件事：①生成 G / 台账 S·U 两条车道各自取值 ②旧件只有 pointer 时退成 S<N>
// ③缺字段不硬造 S0，也不把空值拼成「— · —」。
import { stageLanes, stageLabel, uStageNum, pageUnlockedByU } from './stage_lanes.js';

let pass = 0, fail = 0;
const ok = (c, l) => { if (c) { pass++; console.log('  ok ' + l); } else { fail++; console.error('  FAIL ' + l); } };

// ---- ① 双车道 ----
{
  const l = stageLanes({ stage_gen: 'G4', stage_ledger: 'S5', pointer: 5 });
  ok(l.gen === 'G4', '生成侧取 stage_gen');
  ok(l.led === 'S5', '台账优先取 stage_ledger');
  ok(stageLabel({ stage_gen: 'G4', stage_ledger: 'S5' }) === 'G4 · S5', '标题拼两车道');
}
// ---- ② 新号 U / 旧件 pointer 兜底 ----
{
  ok(stageLanes({ stage_gen: 'G4', stage_ledger: 'U2' }).led === 'U2', '新号 U2 原样显示');
  ok(stageLanes({ pointer: 5 }).led === 'S5', '无 stage_ledger 时 pointer 退成 S5');
  ok(stageLanes({ pointer: 3.5 }).led === 'S3.5', '半阶段不丢精度');
  ok(stageLanes({ stage_ledger: 'S4', pointer: 99 }).led === 'S4', 'stage_ledger 优先于 pointer');
}
// ---- ③ 空值不硬造 ----
{
  ok(stageLanes(null).gen === '—' && stageLanes(null).led === '—', 'null 资产两车道都是 —');
  ok(stageLanes({}).led === '—', '无阶段字段返回 —');
  ok(stageLabel({}) === '', '全空标题是空串，不拼 —');
  ok(stageLabel({ stage_gen: 'G4' }) === 'G4', '只有生成侧时标题只拼 G4');
}
// ---- ④ U 车道页门控 ----
{
  ok(uStageNum('U2') === 2, 'U2 解析成 2');
  ok(uStageNum('u4') === 4, '小写 u 也认');
  ok(uStageNum('S4') === null, 'S4 不是 U 台账');
  ok(uStageNum('U9') === null, '越界 U9 不认');
  ok(pageUnlockedByU('defect', 'U1') === false, 'U1 不开形变页');
  ok(pageUnlockedByU('defect', 'U2') === true, 'U2 开形变页');
  ok(pageUnlockedByU('anim', 'U2') === false, 'U2 不开动作页');
  ok(pageUnlockedByU('anim', 'U3') === true, 'U3 开动作页');
  ok(pageUnlockedByU('variant', 'U1') === true, 'U1 开变体页');
  ok(pageUnlockedByU('anim', 'S4') === null, 'S 台账回退旧门，不在这里判');
  ok(pageUnlockedByU('uv', 'U3') === null, 'UV 是生成侧页，不按 U 车道关');
}
console.log(`${pass} 通过 / ${fail} 失败`);
process.exit(fail ? 1 : 0);