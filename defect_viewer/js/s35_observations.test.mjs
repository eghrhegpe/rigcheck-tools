// s35_observations 单测（2026-12-06）：S3.5 桥接的 AI 观察只读数据。
// 锁三件事：只收 fv_*、观察不因坏数据变成裁定、证据路径不许越界。
import { normalizeS35Observations, groupS35Observations, obsNoteFor,
  obsViewLabel, obsConfLabel } from './s35_observations.js';

let pass = 0, fail = 0;
const eq = (actual, want, label) => {
  if (JSON.stringify(actual) === JSON.stringify(want)) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}\n    got: ${JSON.stringify(actual)}\n    want: ${JSON.stringify(want)}`); }
};

// ---- ① 只收 fv_*，且 finding 必须非空 ----
{
  const out = normalizeS35Observations([
    { check_id: 'fv_crosstalk', finding: '左肩疑似串白', view: 'front', region: '左肩', confidence: 'medium' },
    { check_id: 'utilization', finding: '非观感项，不收' },
    { check_id: 'fv_seam_slip', finding: '   ' },
    { check_id: 'fv_bad id', finding: '带空格，不收' },
  ]);
  eq(out.length, 1, '只保留 fv_* 且 finding 非空的观察');
  eq(out[0].check_id, 'fv_crosstalk', '保留 check_id');
}

// ---- ② view / confidence 归一到安全默认，不把未知值直接塞进 UI ----
{
  const out = normalizeS35Observations([
    { check_id: 'fv_color_shift', finding: '右袖颜色偏暖', view: 'unknown', confidence: 'certain' },
  ]);
  eq(out[0].view, '', '未知视角 → 空（UI 显示未标视角）');
  eq(out[0].confidence, 'unknown', '未知置信度 → unknown');
  eq(obsViewLabel(out[0].view), '未标视角', '视角文案有兜底');
  eq(obsConfLabel(out[0].confidence), '未标', '置信度文案有兜底');
}

// ---- ③ 证据只接受资产内相对路径，拒绝绝对路径/盘符/.. ----
{
  const out = normalizeS35Observations([
    { check_id: 'fv_seam_slip', finding: '袖口疑似错位', evidence: '.work/viewcompare/front.png' },
    { check_id: 'fv_seam_slip', finding: '绝对路径', evidence: '/tmp/x.png' },
    { check_id: 'fv_seam_slip', finding: '盘符', evidence: 'C:\\tmp\\x.png' },
    { check_id: 'fv_seam_slip', finding: '越界', evidence: '.work/../secret.png' },
  ]);
  eq(out.map(x => x.evidence), ['.work/viewcompare/front.png', '', '', ''], '只保留资产内相对证据路径');
}

// ---- ④ 截断与上限：finding 180 字、最多 12 条 ----
{
  const long = normalizeS35Observations([{ check_id: 'fv_blur_area', finding: 'x'.repeat(300) }]);
  eq(long[0].finding.length, 180, 'finding 截到 180 字');
  const many = normalizeS35Observations(Array.from({ length: 20 }, (_, i) => ({
    check_id: 'fv_fourview_consist', finding: `观察 ${i}`,
  })));
  eq(many.length, 12, '最多保留 12 条观察');
}

// ---- ⑤ 非数组/空对象不抛错 ----
{
  eq(normalizeS35Observations(null), [], 'null → []');
  eq(normalizeS35Observations({}), [], '对象 → []');
  eq(normalizeS35Observations([null, 1, 'x']), [], '非对象元素 → []');
}

// ---- ⑥ 同一检查项多条观察收组，主行按置信度取第一条 ----
{
  const list = normalizeS35Observations([
    { check_id: 'fv_crosstalk', finding: '低置信线索', confidence: 'low' },
    { check_id: 'fv_crosstalk', finding: '高置信线索', confidence: 'high' },
    { check_id: 'fv_crosstalk', finding: '中置信线索', confidence: 'medium' },
    { check_id: 'fv_seam_slip', finding: '袖口接缝', confidence: 'medium' },
  ]);
  const groups = groupS35Observations(list);
  eq(groups.map(g => g.check_id), ['fv_crosstalk', 'fv_seam_slip'], '组按首次出现排序');
  eq(groups[0].items.map(x => x.confidence), ['high', 'medium', 'low'], '组内按置信度排序');
  eq(groups[0].items[0].finding, '高置信线索', '主行取置信度最高的一条');
}

// ---- ⑦ 备注合并去重并限长，避免多条观察把 prompt 默认值刷屏 ----
{
  eq(obsNoteFor([
    { finding: '疑似串白', region: '左肩' },
    { finding: '疑似串白', region: '左肩' },
    { finding: '接缝错位', region: '左袖' },
  ]), '疑似串白（左肩）；接缝错位（左袖）', '同项多条合并去重');
  const capped = obsNoteFor([{ finding: 'x'.repeat(180) }, { finding: 'y'.repeat(180) }], 60);
  eq(capped.length, 60, '备注限长 60');
  eq(capped.endsWith('…'), true, '超长备注以省略号收尾');
}

// ---- ⑧ 接线锁：观察带不混进三态，且 snapshot 外露 observations ----
{
  const fs = await import('node:fs');
  const src = fs.readFileSync(new URL('./uv.js', import.meta.url), 'utf8');
  const ok = (cond, label) => { if (cond) { pass++; console.log(`  ok ${label}`); } else { fail++; console.error(`  FAIL ${label}`); } };
  ok(src.includes('data-testid="vw-s35-obs"'), '桥卡有观察带容器');
  ok(src.includes('data-obs-note'), '观察带提供“预填备注”');
  ok(src.includes('dataset.obsNote'), '预填备注只写 row dataset，不直接写 verdict');
  ok(src.includes('observations: obs'), 'snapshot 外露 observations');
  ok(!src.includes('data-obs-state'), '观察不带三态 state（不伪装成裁定）');
  ok(src.includes("['complete', '没问题']"), '三态首项是“没问题”不是“完整”');
  ok(src.includes('data-testid="vw-s35-decision"'), '贴图前决策有独立按钮');
  ok(src.includes("['on', '开'"), '去光照决策提供开/关/两版');
  ok(src.includes("['2k', '2K'"), '分辨率决策提供 2K/4K/8K');
  ok(src.includes("id === 'pbr_set'"), 'PBR 缺件用缺件语义，不再统称待补');
}

console.log(`\n${pass} 通过 / ${fail} 失败`);
process.exit(fail ? 1 : 0);
