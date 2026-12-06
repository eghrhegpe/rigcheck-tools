// empty_stats.js 的 node 单测（2026-12-06，docs/1032）：纯判据，无 DOM / 无服务。
// 锁四件事：①三支判据的先后（no_source > load_error > not_defect > null）
// ②no_source 的三态文案（无资产 / 无指针件带补跑命令 / 有匹配件）
// ③load_error 必须带原因（这是拆前被 renderStats 吞掉的字段）④模板与反斜杠命令逐字符。
import { statsEmpty } from './empty_stats.js';

let pass = 0, fail = 0;
const ok = (cond, label) => {
  if (cond) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}`); }
};

const asset = { dir: '碧蓝航线-独角兽', glb: 'C:/m/unicorn_animated.glb' };
const meta = { name: 'defect_unicorn.json', body: { filename: 'defect_unicorn.json' }, base: 'defect_unicorn', body2: '' };
const hitOf = (how, m) => () => ({ how, meta: m || null });

// ---- ① no_source：无资产 ----
{
  const e = statsEmpty({ D: { no_source: true }, curAsset: null });
  ok(e && e.kind === 'no_source', '空源无资产 → no_source');
  ok(e.text === '未选资产、未选数据源：3D 保持空白。', '空源无资产文案逐字符');
  ok(!e.html, '纯文本支不带 html');
}

// ---- ② no_source：有资产但无指针件 → 补跑命令 ----
{
  const e = statsEmpty({ D: { no_source: true }, curAsset: asset, matchAssetDefect: hitOf('no-glb', null) });
  ok(e.kind === 'no_source' && e.text.startsWith('⛔ 本资产无指针 GLB（指针件 无 GLB）'),
    '无指针件：matchNote(no-glb) + glbStemOf 缺省「无 GLB」');
  ok(e.text.includes('python _rigcheck\\run.py deliver'), '补跑命令带单反斜杠路径（源里 `\\\\` 转义）');
  ok(e.text.includes('--asset 碧蓝航线-独角兽 --blend … --glb …'), '命令带 --asset 与 --blend/--glb 占位');
  ok(e.text.includes('--out 碧蓝航线-独角兽\\asset.json --poses'), '命令带 --out <dir>\\asset.json --poses');
  ok(!e.text.includes('\\\\'), '渲染结果里没有双反斜杠（转义没漏）');
}

// ---- ③ no_source：有匹配件 → 引导点开 ----
{
  const e = statsEmpty({ D: { no_source: true }, curAsset: asset, matchAssetDefect: hitOf('exact', meta) });
  ok(e.text === '本资产匹配到 defect_unicorn.json（指针件精确匹配）——到「数据源」点它载入 3D。',
    '有匹配件：点名 + 匹配方式');
  // older 的措辞来自 configs.MATCH_NOTE，不是本模块自造
  const e2 = statsEmpty({ D: { no_source: true }, curAsset: asset, matchAssetDefect: hitOf('older', meta) });
  ok(e2.text.includes('（同资产最新读数（非指针件，先核对版本））'), 'older 用 MATCH_NOTE 原文');
}

// ---- ④ load_error：原因必须留 ----
{
  const e = statsEmpty({ D: { load_error: 'Error: HTTP 503' }, DATA: '/_rigcheck/reports/defect/A/defect_x.json' });
  ok(e.kind === 'load_error', 'load_error 优先于 not_defect（positions 空也算）');
  ok(e.text.includes('（Error: HTTP 503）'), '失败原因带进文案（拆前被抹掉）');
  ok(e.text.startsWith('⚠ 数据加载失败：/_rigcheck/reports/defect/A/defect_x.json'),
    '失败文案带数据路径');
}

// ---- ⑤ 原因截断 120 字 + 转义注入 ----
{
  const long = 'X'.repeat(400);
  const e = statsEmpty({ D: { load_error: long }, DATA: 'd.json' });
  ok(e.text.includes('X'.repeat(120)) && !e.text.includes('X'.repeat(121)), '原因截 120 字');
  const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;');
  const e2 = statsEmpty({ D: { load_error: 'a<b&c' }, DATA: 'd<.json', esc });
  ok(e2.text.includes('（a&lt;b&amp;c）'), '原因过 esc（不注入 HTML）');
}

// ---- ⑥ not_defect：B 层读数被直接打开 ----
{
  const e = statsEmpty({ D: { positions: [] }, DATA: '/x/reports/intake/体检_a.json' });
  ok(e.kind === 'not_defect' && !!e.html && !e.text, '无 positions → not_defect（html 支）');
  ok(e.html.includes('<b style="font-weight:400">体检_a.json</b>'), '只显示文件名不是全路径');
  ok(e.html.includes('这不是缺陷导出（无网格/姿态快照）'), '提示原文逐字符');
  ok(e.html.includes('数据源页带「姿态·最坏 mm」的项'), '尾注给出正确入口');
  const esc = s => String(s).replace(/</g, '&lt;');
  ok(statsEmpty({ D: { positions: [] }, DATA: 'a<b.json', esc }).html.includes('a&lt;b.json'),
    '文件名过 esc');
}

// ---- ⑦ 正常读数 → null（caller 走行表） ----
{
  ok(statsEmpty({ D: { positions: [1, 2, 3] } }) === null, '有 positions → null');
  // 三支都不命中、positions 也空 → not_defect（不是 null），否则会落进行表打出一屏空行
  ok(statsEmpty({ D: {} }).kind === 'not_defect', '空 D（无任何标记）落到 not_defect 而非 null');
}

// ---- ⑧ metas 显式入参（漏传不静默降级） ----
{
  let threw = '';
  try { statsEmpty({ D: { no_source: true }, curAsset: asset, metas: undefined }); }
  catch (e) { threw = String(e && e.message || e); }
  ok(threw.includes('metas 必须是数组'), '漏传 metas 由 match.js 显式抛（不静默 no-asset）');
}

console.log(`\n${fail ? 'FAIL' : 'OK'} — ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
