// sevBand/sevHex 的 node 单测（R38-F32）：纯函数、gate 显式入参，直接
// `node js/sev.test.mjs` 跑，无 DOM / 无服务 / 无 Blender（doctor 的 viewer_js_tests 串跑）。
//
// 锁的是 F32 那个病根：同一行里「颜色档」和「×gate 倍数」用了两套阈值时，谁都不会报错——
// 两套都是合法数值，页面照常出数，只有人拿两种口径对读才发现。所以这里钉两件事：
//   ① 档位边界（2/4/8×gate）与「非数值 = 无读数」的降级；
//   ② 换 gate 必须换档位——证明「显式传哪个 gate」是真有后果的，不是装饰。
import { sevBand, sevHex } from './util.js';

let pass = 0, fail = 0;
const eq = (actual, want, label) => {
  const a = JSON.stringify(actual), w = JSON.stringify(want);
  if (a === w) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}\n    got:  ${a}\n    want: ${w}`); }
};

// ---- ① 档位边界：<2× 0 档、<4× 1 档、<8× 2 档、其余 3 档（与热力条 1/2/4/8× 同语义）----
{
  const g = 10;
  const cases = [[0, 0], [19.99, 0], [20, 1], [39.99, 1], [40, 2], [79.99, 2], [80, 3], [5000, 3]];
  for (const [mm, want] of cases) eq(sevBand(mm, g), want, `gate=10 · ${mm}mm → ${want} 档`);
  // 边界是「半开区间」：恰好 2×gate 落进 1 档，不是 0 档（旧实现的 `<` 语义，别在重写时改成 `<=`）
  eq(sevBand(20, 10), 1, '恰好 2×gate 归 1 档（半开区间）');
}

// ---- ② 无读数/无阈值 → -1，且不落到顶档红 ----
{
  eq(sevBand(null, 9), -1, 'null mm → -1');
  eq(sevBand(undefined, 9), -1, 'undefined mm → -1');
  eq(sevBand(12, 0), -1, 'gate=0 → -1（除零不上色）');
  eq(sevBand(12, null), -1, 'gate 缺失 → -1');
  // 旧形态里字符串数字靠隐式比较上色、'abc' 这种 NaN 会一路落到顶档红（把坏数据画成最坏）
  eq(sevBand('12', 9), -1, "字符串 '12' 不再当数值上色");
  eq(sevBand('abc', 9), -1, "NaN 不再落顶档红");
  eq(sevHex(null, 9), null, 'sevHex(null) → null（调用方给占位色）');
}

// ---- ③ 换 gate 必须换档位：这就是 F32 的后果面 ----
// 同一个 20mm：指针件 gate=9（20 ≥ 18 → 1 档）vs 一份旧读数 gate=12（20 < 24 → 0 档）。
// 若颜色走错 gate，页面会在同一行里把 2.2× 的倍数画成「安全色」——数字和颜色互相打脸。
{
  eq(sevBand(20, 9), 1, '20mm @ gate 9 → 1 档');
  eq(sevBand(20, 12), 0, '20mm @ gate 12 → 0 档（同一读数换阈值换档位）');
  eq(sevHex(20, 9) !== sevHex(20, 12), true, '两套 gate 的色值必须不同');
}

// ---- ④ 色值只来自 configs.SEV_HEX（不手抄）：四档各不相同且都是 #rrggbb ----
{
  const real = [sevHex(1.5, 1), sevHex(2.5, 1), sevHex(4.5, 1), sevHex(9, 1)];  // gate=1 下 0/1/2/3 档
  eq(new Set(real).size, 4, '四档色值互不相同');
  eq(real.every(h => /^#[0-9a-f]{6}$/.test(h)), true, '色值都是 #rrggbb（由 STOPS 派生，非手抄）');
}

console.log(`\nsev.test：${pass} pass / ${fail} fail`);
process.exit(fail ? 1 : 0);
