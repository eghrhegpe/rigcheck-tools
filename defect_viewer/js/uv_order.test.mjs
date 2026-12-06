// UV 选版顺序（2026-12-06）：S3.5 先定产物，再判这一版。
// 锁住两件事：全服装 GLB 读数表只在源选版的 picker；判读页只留当前判读件条。
// 跑法：node defect_viewer/js/uv_order.test.mjs（run.py viewer_js_tests 自动收录）
import fs from 'node:fs';

const src = fs.readFileSync(new URL('./uv.js', import.meta.url), 'utf8');
let pass = 0, fail = 0;
const ok = (cond, label) => {
  if (cond) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}`); }
};

const pickStart = src.indexOf('function renderThreeqPicker');
const pickEnd = src.indexOf('function bindUvExtras', pickStart);
const pick = pickStart >= 0 && pickEnd > pickStart ? src.slice(pickStart, pickEnd) : '';
ok(pick.includes('data-testid="vw-uv-table"'), '① 源选版 picker 含全服装读数表');
ok(pick.includes('data-testid="vw-uv-row"'), '① 源选版 picker 含可点选行');

const readStart = src.indexOf('const r = rs[_uvSel]');
const readEnd = src.indexOf('\n  function renderUVHot', readStart);  // 代码锚点：注释会被文本整理动到
const read = readStart >= 0 && readEnd > readStart ? src.slice(readStart, readEnd) : '';
ok(read.includes('data-testid="vw-uv-current"'), '② 判读页有当前判读件条');
ok(read.includes('data-testid="vw-uv-goto-source"'), '② 判读页有换版入口');
// 只看"画出来的标记"，不看事件绑定：绑定时按 testid 查行是正常的，不算并列产物
ok(!read.includes('<table class="pt uv-tbl" data-testid="vw-uv-table"'), '② 判读页不再并排列全部产物');
ok(!read.includes('<tr data-testid="vw-uv-row"'), '② 判读页不再有选版表行');
ok(src.includes('class="uv-metrics'), '③ 三问卡用指标块而不是一行数字');
ok(src.includes('data-testid="vw-uv-density-gauge"'), '③ 质量卡带密度尺');

console.log(`\n${pass} 通过 / ${fail} 失败`);
process.exit(fail ? 1 : 0);
