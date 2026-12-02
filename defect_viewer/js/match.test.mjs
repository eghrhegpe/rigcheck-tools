// matchAssetDefect 的 node 单测（2026-12-02 评审 L6）：match.js 是纯函数（metas 显式入参），
// 直接 node js/match.test.mjs 跑，无 DOM / 无服务 / 无 Blender。
// 锁四条评审刚修的复现路径：①E1/E2-#1 structure 恒写 0.0 不冒充全量；②R27-F2 同 stem 全量件优先；
// ③R26-F2 同资产回退先全量后 mtime；④L4 同 mtime 双全量的 generated→poses→file 次级键。
import { matchAssetDefect } from './match.js';

let pass = 0, fail = 0;
const eq = (actual, want, label) => {
  const a = JSON.stringify(actual), w = JSON.stringify(want);
  if (a === w) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}\n    got:  ${a}\n    want: ${w}`); }
};
const asset = { dir: '千恋万花-丛雨', files: { glb: { raw: '绑定成品/congyu_sym_animated.glb' } } };
const P = 'defect_';

// ---- ① structure 模式 seam_worst_mm=0.0 不冒充全量（E1/E2-#1，mtime 新）----
// 同 stem 双件：新件 structure 0.0（mode 守卫识破）、旧件 deform 全量真值。
{
  const metas = [
    { name: 'defect_congyu_sym_animated.json', asset: asset.dir, mtime: 200, src: 'congyu_sym_animated.glb', mode: 'structure', seam_worst_mm: 0.0, poses: 0, file: 'newer_structure.json' },
    { name: 'defect_congyu_sym_animated_old.json', asset: asset.dir, mtime: 100, src: 'congyu_sym_animated.glb', mode: 'deform', seam_worst_mm: 242.1, poses: 8, file: 'old_full.json' },
  ];
  const r = matchAssetDefect(asset, P, metas);
  eq([r.how, r.meta.file], ['exact', 'old_full.json'], '① 同 stem structure 0.0 被识破，全量真值件胜');
}

// ---- ② R27-F2 同 stem：旧 sample-only（无 seam 字段）不抢占新全量真值件 ----
{
  const metas = [
    { name: 'defect_unicorn.json', asset: '碧蓝航线-独角兽', mtime: 300, src: 'unicorn_pose.glb', poses: 4, file: 'sample_only.json' }, // 无 seam_worst_mm
    { name: 'defect_unicorn_animated.json', asset: '碧蓝航线-独角兽', mtime: 100, src: 'unicorn_animated.glb', mode: 'deform', seam_worst_mm: 448.3, poses: 12, file: 'full_truth.json' },
  ];
  const a = { dir: '碧蓝航线-独角兽', files: { glb: { raw: '绑定成品/unicorn_animated.glb' } } };
  const r = matchAssetDefect(a, P, metas);
  eq([r.how, r.meta.file], ['exact', 'full_truth.json'], '② 同 stem mtime 更旧的样本-only 件不抢占全量真值');
}

// ---- ③ R26-F2 同资产回退（exact 落空）：全量件优先于 mtime 更新的 sample-only ----
// 指针 stem 是 congyu_sym_animated，两件 src 都不是 → exact 落空进 older 回退。
{
  const metas = [
    { name: 'defect_renamed.json', asset: asset.dir, mtime: 300, src: 'other_stem.glb', poses: 3, file: 'new_sample.json' },
    { name: 'defect_oldline.json', asset: asset.dir, mtime: 50, src: 'different_stem.glb', mode: 'deform', seam_worst_mm: 85.9, poses: 9, file: 'full_old.json' },
  ];
  const r = matchAssetDefect(asset, P, metas);
  eq([r.how, r.meta.file], ['older', 'full_old.json'], '③ 回退路径全量件压过 mtime 更新的 sample-only');
}

// ---- ④ L4 次级键：mtime 打平的双全量件，generated 新者胜 → poses 多者胜 → file 兜底 ----
{
  const metas = [
    { name: 'defect_x_a.json', asset: asset.dir, mtime: 500, src: 'congyu_sym_animated.glb', mode: 'deform', seam_worst_mm: 10, poses: 8, generated: '2026-12-01T10:00:00+08:00', file: 'a.json' },
    { name: 'defect_x_b.json', asset: asset.dir, mtime: 500, src: 'congyu_sym_animated.glb', mode: 'deform', seam_worst_mm: 10, poses: 8, generated: '2026-12-01T16:40:42+08:00', file: 'b.json' },
  ];
  eq([matchAssetDefect(asset, P, metas).meta.file], ['b.json'], '④a generated 新者胜（mtime 相同）');
  // generated 打平（都缺）→ poses 多者
  const m2 = metas.map(m => ({ ...m, generated: undefined }));
  m2[1].poses = 12;
  eq([matchAssetDefect(asset, P, m2).meta.file], ['b.json'], '④b generated 缺失时 poses 多者胜');
  // poses 也打平 → file 字典序兜底（确定性）
  const m3 = metas.map(m => ({ ...m, generated: undefined }));
  eq([matchAssetDefect(asset, P, m3).meta.file], ['a.json'], '④c 全打平时 file 字典序兜底');
}

// ---- ⑤ 漏传 metas 显式炸（拆分风险条：静默降级 → 显式错误）----
{
  let threw = false;
  try { matchAssetDefect(asset, P, undefined); } catch (e) { threw = true; }
  eq([threw], [true], '⑤ metas 缺参显式抛错，不静默 no-asset');
}

// ---- ⑥ 空态口径 ----
{
  eq([matchAssetDefect(asset, P, []).how], ['none'], '⑥a 无本资产读数 → none');
  eq([matchAssetDefect(null, P, []).how], ['no-asset'], '⑥b 无资产 → no-asset');
  const noGlb = { dir: 'x', files: { glb: null } };
  eq([matchAssetDefect(noGlb, P, []).how], ['no-glb'], '⑥c 无指针 GLB → no-glb');
}

console.log(`\n${pass} pass / ${fail} fail`);
process.exit(fail ? 1 : 0);
