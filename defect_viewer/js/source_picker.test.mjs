// source_picker.js 的 node 单测（2026-12-06）：纯判据，无 DOM / 无服务。
// 锁三条：①四桶分界（含「未选资产」与「同资产别服装」两种边界）
// ②两套排序（本资产 mtime 倒序 / 其他资产按资产名再 mtime）③读数标签形态与服装推定问号。
import { groupSources, sourceTag, sourceCard, groupLabel, KIND_TAG } from './source_picker.js';

let pass = 0, fail = 0;
const ok = (cond, label) => {
  if (cond) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}`); }
};
const m = (o = {}) => ({ file: 'f.json', name: 'f', kind: 'defect', poses: 3, sev_max: 12,
  kb: 100, uv: 1000, textures: 2, asset: 'A', outfit: '私服', mtime: 100, ...o });

// ---- ① 四桶 ----
{
  const metas = [
    m({ file: 'a', asset: 'A', outfit: '私服', mtime: 300 }),
    m({ file: 'b', asset: 'A', outfit: '私服', mtime: 100 }),
    m({ file: 'c', asset: 'A', outfit: '和服' }),
    m({ file: 'd', asset: 'B' }),
    m({ file: 'e', error: 'bad json' }),
    m({ file: 'f', kind: 'intake' }),
    m({ file: 'g', asset: 'A', outfit: '私服', mtime: 200 }),
  ];
  const g = groupSources(metas, { curAssetDir: 'A', curOutfit: '私服' });
  ok(g.mine.map(x => x.file).join(',') === 'a,g,b', '本资产本服装按 mtime 倒序');
  ok(g.otherOutfit.map(x => x.file).join(',') === 'c', '同资产别服装单列，不混进 mine');
  ok(g.other.map(x => x.file).join(',') === 'd', '别资产进 other');
  ok(g.inert.map(x => x.file).join(',') === 'e,f', '数据损坏与不可渲染读数进 inert（kind 非 defect）');

  const noAsset = groupSources(metas, {});
  ok(noAsset.mine.length === 0 && noAsset.other.length === 5,
    '未选资产：没有「本资产」可言，可用读数全进 other（不默默当成自己的）');

  const noOutfit = groupSources(metas, { curAssetDir: 'A' });
  ok(noOutfit.otherOutfit.length === 0 && noOutfit.mine.length === 4,
    '未选服装：不做服装切分（与旧实现一致）');

  const sortedOther = groupSources([
    m({ file: 'x', asset: 'B', mtime: 1 }), m({ file: 'y', asset: 'A2', mtime: 9 }),
    m({ file: 'z', asset: 'A2', mtime: 5 }),
  ], {}).other.map(x => x.file).join(',');
  ok(sortedOther === 'y,z,x', 'other 先按资产名、同资产再 mtime 倒序');
}

// ---- ② 标签 ----
{
  ok(sourceTag(m()) === '3姿态·最坏12mm·私服', '正常读数：姿态·最坏·服装');
  ok(sourceTag(m({ outfit_inferred: true })) === '3姿态·最坏12mm·私服?', '服装是推定的带问号');
  ok(sourceTag(m({ outfit: '' })) === '3姿态·最坏12mm·归属未登记', '缺服装写明归属未登记');
  ok(sourceTag(m({ sev_max: null })) === '3姿态·最坏?mm·私服', '缺最坏读数写 ?（服装部分照旧）');
  ok(sourceTag(m({ error: 'x' })) === '⚠ 数据损坏', '损坏读数先判 error');
  ok(sourceTag(m({ kind: 'intake' })) === `〔${KIND_TAG.intake}·不可渲染〕`, '非缺陷导出带类别标注');
  ok(sourceTag(m({ kind: 'weird' })) === '〔读数·不可渲染〕', '未知类别兜底「读数」');
}


// ---- ④ 资产卡摘要：每份读数自己的 gate / 非 2 的幂 / 错误截断 / 推定服装 ----
{
  const seen = [];
  const ctx = { gate: 9, curAssetDir: 'A', esc: x => String(x ?? ''),
    when: () => '12-06 10:00', fmt: n => `${n / 1000}k`, sevCss: (mm, g) => { seen.push([mm, g]); return '#f00'; } };
  const c = sourceCard(m({ gate_mm: 7, tex_dims: { w: 3000, h: 2000, pow2: false } }), ctx);
  ok(seen[0][1] === 7, '色阶用每份读数自己的 gate（不是当前资产的 9）');
  ok(c.metaHtml.includes('3姿态') && c.metaHtml.includes('1k UV') && c.metaHtml.includes('2贴图'), '摘要含姿态/UV/贴图');
  ok(c.metaHtml.includes('⚠ 非2的幂'), '非 2 的幂黄标');
  ok(c.metaHtml.includes('color:#f00') && c.metaHtml.includes('12mm'), '最坏读数按注入色阶上色');
  ok(c.whoHtml.includes('归属 A') && c.whoHtml.includes('源件 —') && c.whoHtml.includes('12-06 10:00'), '归属行含资产/源件/时点');
  ok(c.isMine === true && c.bad === 0 && c.kind === 'defect', '本资产卡标记');

  const err = sourceCard(m({ error: 'x'.repeat(120) }), ctx);
  ok(err.metaHtml.startsWith('<span class="warn">⚠ ') && err.metaHtml.length < 130, '错误摘要截到 80 字并包 warn');
  ok(err.bad === 1, '损坏卡带 bad=1');

  const inact = sourceCard(m({ kind: 'overlay' }), ctx);
  ok(inact.metaHtml.includes('非缺陷导出，点开无网格可渲') && inact.kindTag === '<b>[轮廓对照]</b> ', '不可渲染卡带类别标签');

  const inferred = sourceCard(m({ outfit_inferred: true }), ctx);
  ok(inferred.whoHtml.includes('私服（推定）'), '推定服装带括注');
  ok(sourceCard(m({ outfit: '' }), ctx).whoHtml.includes('归属 A ｜ 源件'), '缺服装不写空括注');
}

// ---- ④ 组标题 ----
{
  ok(groupLabel('本资产 · 私服', 3) === '本资产 · 私服 · 3 份', '组标题带计数');
  ok(groupLabel('本资产 · 私服', 0) === '', '空组不出标题');
  ok(groupLabel('不可渲染读数', 2, '（体检/轮廓对照，无网格快照）') === '不可渲染读数 · 2 份（体检/轮廓对照，无网格快照）',
    '尾注接在计数之后');
}

console.log(`\n${fail ? 'FAIL' : 'OK'} — ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
