// 每页 3D 模式闸（2026-12-06）：白模页不许出现 UV 密度，UV 预览只开素模/UV 密度。
// 跑法：node defect_viewer/js/viewer_stage_modes.test.mjs（run.py viewer_js_tests 自动收录）
import { V_STAGE_MODES, vModeAllowed } from './configs.js';

let pass = 0, fail = 0;
const ok = (cond, label) => {
  if (cond) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}`); }
};

// ① 白模：五个自有模式都开，UV 密度必须关
for (const m of ['clay', 'comp', 'sus', 'flags', 'band'])
  ok(vModeAllowed('variant', m), `① 白模允许 ${m}`);
ok(!vModeAllowed('variant', 'uvdensity'), '① 白模禁止 uvdensity');

// ② UV 就地预览：素模看几何 / UV 密度看热区；白模判据色不许进来
ok(vModeAllowed('uv', 'clay'), '② UV 允许 clay');
ok(vModeAllowed('uv', 'uvdensity'), '② UV 允许 uvdensity');
for (const m of ['comp', 'sus', 'flags', 'band'])
  ok(!vModeAllowed('uv', m), `② UV 禁止 ${m}`);

// ③ 唯一硬约束：uvdensity 只在 UV；白模判据色不进 UV（clay 可共用）
ok(!V_STAGE_MODES.variant.includes('uvdensity'), '③ 白模表不含 uvdensity');
ok(!V_STAGE_MODES.uv.some(m => ['comp', 'sus', 'flags', 'band'].includes(m)), '③ UV 表不含白模判据色');

// ④ 未知页/未知模式都不放行
ok(vModeAllowed('typo', 'sus'), '④ 未知页回落白模表');
ok(!vModeAllowed('typo', 'uvdensity'), '④ 未知页也不放 UV');
ok(!vModeAllowed('variant', 'typo'), '④ 未知模式拒绝');
ok(!vModeAllowed('uv', undefined), '④ 缺模式拒绝');

console.log(`\n${pass} 通过 / ${fail} 失败`);
process.exit(fail ? 1 : 0);
