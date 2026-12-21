/* top_verdict.js 的 node 单测：空资产隐藏、六档状态映射、素材态优先。 */
import { compactAssetLabel, topVerdict } from './top_verdict.js';

let pass = 0, fail = 0;
const ok = (cond, label) => {
  if (cond) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}`); }
};

ok(topVerdict(null).hidden === true, '无资产 → 隐藏');
ok(topVerdict({}).hidden === true, '无状态无素材 → 隐藏');

const passV = topVerdict({ status: 'PASS', gate_verdict: 'PASS' });
ok(passV.hidden === false && passV.cls === 'pass' && passV.label === '通过', 'PASS → 通过/pass');
ok(passV.title.includes('结构闸 PASS'), 'title 带结构闸判词');

const warnV = topVerdict({ status: 'PASS_WITH_LIMITS' });
ok(warnV.cls === 'warn' && warnV.label === '超标带限制', 'PASS_WITH_LIMITS → warn');
ok(topVerdict({ status: 'BLOCKED' }).cls === 'fail', 'BLOCKED → fail');
ok(topVerdict({ status: 'MISSING' }).cls === 'warn', 'MISSING → warn');

const mat = topVerdict({ material: { reason: '色板未定' } });
ok(mat.hidden === false && mat.cls === 'mat' && mat.label === '素材', 'material && !status → 素材');
ok(mat.title.includes('色板未定'), '素材 title 带原因');

ok(compactAssetLabel('永不枯萎的世界与终焉之花-春琉') === '春琉', '窄屏保留角色名而不是长系列名前缀');
ok(compactAssetLabel('千恋万花-芳乃') === '芳乃', '系列前缀只影响视觉短名');
ok(compactAssetLabel('一个很长的其他测试目录甲') !== compactAssetLabel('一个很长的其他测试目录乙'), '同前缀长资产仍能区分别名');
ok(compactAssetLabel('任意的新系列-短发-冬服') === '短发-冬服', '支持新系列，并保留角色侧标签的分隔符');
ok(compactAssetLabel(null) === '选择资产', '未选资产仍有可读占位');

console.log(`\ntop_verdict：${pass} 过 / ${fail} 红`);
process.exit(fail ? 1 : 0);
