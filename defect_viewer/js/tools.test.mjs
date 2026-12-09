// tools.js 的 node 单测（docs/1110 第 4 步）：只测纯函数，不碰 DOM / 不连服务。
// 锁三件事：①计数只数有效行、cap 按数量降序 ②过滤三条件互相独立且能叠加
// ③搜的是文件名与用途，不分大小写；空输入不误伤。
import { toolsSummary, toolsFilter } from './tools.js';

let pass = 0, fail = 0;
const ok = (c, l) => { if (c) { pass++; console.log('  ok ' + l); } else { fail++; console.error('  FAIL ' + l); } };
const row = (o = {}) => ({ file: 'a.py', kind: 'cli', cap: '其他', use: '备用', refs: 2, purpose: '—', ...o });

// ---- ① 汇总 ----
{
  const s = toolsSummary([row({ cap: '形变' }), row({ cap: '形变', registered: true, entry: 'gate' }), row({ cap: '测试', use: '回归网' }), null]);
  ok(s.total === 3, 'null 行不计入 total');
  ok(s.registered === 1, 'registered 只数台账已登记行');
  ok(s.caps[0][0] === '形变' && s.caps[0][1] === 2, 'cap 按数量降序，第一名是 2');
  ok(s.caps.length === 2, 'cap 去重后只有 2 类');
  ok(s.uses.find(u => u[0] === '回归网')?.[1] === 1, 'uses 也计数');
  ok(toolsSummary([]).total === 0, '空输入不炸');
}
// ---- ② 过滤 ----
{
  const rows = [row({ file: 'bind_gate.py', cap: '绑权', use: '在用', purpose: '形变超线即拦' }),
                row({ file: 'shot_diff.py', cap: '形变', use: '在用', purpose: '截图画差' }),
                row({ file: 'glb_morph_peek.py', cap: '表情', use: '备用', purpose: '数形态键' })];
  ok(toolsFilter(rows, {}).length === 3, '空条件全放行');
  ok(toolsFilter(rows, { q: 'BIND' }).length === 1, 'q 不分大小写，命中文件名');
  ok(toolsFilter(rows, { q: '形态键' }).length === 1, 'q 也能命中用途');
  ok(toolsFilter(rows, { cap: '形变' }).length === 1, 'cap 精确匹配');
  ok(toolsFilter(rows, { cap: '形变', use: '备用' }).length === 0, 'cap+use 叠加取交集');
  ok(toolsFilter(rows, { q: '  ' }).length === 3, '纯空格当没搜');
  ok(toolsFilter(rows, { q: 'zzz' }).length === 0, '无命中返回空数组');
}
console.log(`${pass}/${pass + fail}`);
process.exit(fail ? 1 : 0);
