// uvReadKind 的 node 单测（2026-12-04）：判读页归口从「后缀/rev」改成「读数字段」的回归锁。
// 样本取自芳乃私服四档真实落盘读数（智能UV / 2K / 2Kpbr / 4K / 4Kpbr）+ 旧 uv_peek OBJ 读数。
// 锁的病根：按 .endsWith('.glb')||!!rev 分类时，4Kpbr 的旧 .obj 读数（带贴图）被当白模隐去——
// 分类依据必须是字段本身，不是文件名，否则下次命名错串又重演。
import { uvReadKind } from './util.js';

let pass = 0, fail = 0;
const eq = (actual, want, label) => {
  if (actual === want) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}\n    got: ${actual}\n    want: ${want}`); }
};

// ---- ① 芳乃五档真实读数字段：带贴图档与智能UV 都要进判读页 ----
{
  const samples = [
    [{ file: '朝武芳乃-私服-v4-2k.glb', rev: '2026-12-01b', textures: 1, tex_desc: '2048x2048', total_texels: 4194304, verdict_code: 'PASS' }, '2K 带贴图 GLB'],
    [{ file: '朝武芳乃-私服-v4_2K.glb', rev: '2026-12-01b', textures: 3, tex_desc: '2048x2048', total_texels: 12582912, verdict_code: 'PASS' }, '2Kpbr 三图 GLB'],
    [{ file: '朝武芳乃-私服-v4-4k.glb', rev: '2026-12-01b', textures: 1, tex_desc: '4096x4096', total_texels: 16777216, verdict_code: 'PASS' }, '4K 带贴图 GLB'],
    [{ file: '朝武芳乃-居家服-v4_4K.glb', rev: '2026-12-01b', textures: 3, tex_desc: '4096x4096', total_texels: 50331648, verdict_code: 'PASS' }, '4Kpbr（文件名残留居家服）'],
    [{ file: '朝武芳乃-私服-v4-uv.glb', rev: '2026-12-01b', textures: 0, tex_desc: '无', total_texels: 0, verdict_code: 'PASS' }, '智能UV（真 UV 无贴图）'],
  ];
  for (const [x, label] of samples) eq(uvReadKind(x), 'threeq', label + ' → threeq');
}

// ---- ② 旧 uv_peek 源读数：只有 vt/岛数/文字 verdict，没有三问字段 → source ----
{
  eq(uvReadKind({ file: '朝武芳乃-私服-v4-2k.obj', vt: 33199, uv_islands: 1615, verdict: '未焊件：原始 1615 岛…' }), 'source', '旧 OBJ 带 UV 读数 → source');
  eq(uvReadKind({ file: '朝武芳乃-私服-v4.obj', vt: 0, verdict: '零 UV → 不能进贴图阶段' }), 'source', '纯白模 OBJ → source');
  eq(uvReadKind({ file: '朝武芳乃-居家服-v4_4K.obj', vt: 33199, uv_islands: 1615 }), 'source', '4Kpbr 旧 .obj 口径 → source（不靠后缀翻案）');
}

// ---- ③ 后缀不是判据：.obj 带贴图字段也算 threeq，.glb 无字段仍是 source ----
{
  eq(uvReadKind({ file: 'x.obj', tex_desc: '2048x2048', total_texels: 4194304 }), 'threeq', '.obj + 贴图字段 → threeq（后缀不否决）');
  eq(uvReadKind({ file: 'x.glb', vt: 100, uv_islands: 5 }), 'source', '.glb + 无三问字段 → source（后缀不保送）');
}

// ---- ④ 边界：0 是有效读数（智能UV 无贴图），null/undefined 是缺字段 ----
{
  eq(uvReadKind({ total_texels: 0 }), 'threeq', 'total_texels=0 → threeq（有字段，值为 0）');
  eq(uvReadKind({ textures: 0 }), 'threeq', 'textures=0 → threeq');
  eq(uvReadKind({ total_texels: null }), 'source', 'total_texels=null → source（字段缺失）');
  eq(uvReadKind(null), 'source', 'null → source');
  eq(uvReadKind(undefined), 'source', 'undefined → source');
  eq(uvReadKind('x.glb'), 'source', '非对象 → source');
}

// ---- ⑤ rev 只是工具 schema 版本，非三问产物的不能进判读页 ----
// 2026-12-04 全模型 12 资产实扫：10 条 eye_px/face_crop/cut_head/uv_conncomp 读数带 rev=1/2
// 却无 verdict/密度/texel/贴图字段，旧判据把它们混进三问表 → 3D 报「找不到 GLB」。
{
  eq(uvReadKind({ file: 'eye_px_4k.json', tool: 'eye_px.py', rev: 1 }), 'source', 'eye_px rev=1 → source');
  eq(uvReadKind({ file: 'eye_px_unicorn_facecrop.json', tool: 'eye_px.py', rev: 2 }), 'source', 'eye_px rev=2 → source');
  eq(uvReadKind({ file: 'face_crop.obj', tool: 'face_crop.py', rev: 1 }), 'source', 'face_crop rev=1 → source');
  eq(uvReadKind({ file: 'cut_head.json', tool: 'cut_head.py', rev: 1 }), 'source', 'cut_head rev=1 → source');
  eq(uvReadKind({ file: 'uv_ab.json', tool: 'uv_peek.py + uv_island_stats.py', rev: 1 }), 'source', 'uv_peek 组合 rev=1 → source');
  eq(uvReadKind({ file: 'export_0.obj', rev: 1 }), 'source', '裸 rev=1 → source（无三问产物）');
  eq(uvReadKind({ file: 'x.glb', rev: '2026-12-01b', worst_islands_world: [{ xyz: [1, 2, 3] }] }), 'threeq', 'rev + world 热区 → threeq');
}

console.log(`uv_kind: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
