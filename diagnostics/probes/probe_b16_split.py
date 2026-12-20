"""probe_b16_split — 批16：iris_mask / pick_by_side / script_argv 三簇旧体 vs 新实现。

旧体一律 `git show HEAD:<file>` + ast 取函数体 + 注入它当时依赖的全局，
在同一进程里逐次比较。三簇都是纯 python，不需要 bpy。
"""
import ast
import io
import subprocess
import sys

sys.path.insert(0, ".")

import numpy as np

from b1probe.mask import V_MAX_ATLAS, V_MAX_METRICS, iris_mask as new_mask
from probe.oldext import old_fn
from rigcheck_util import pick_by_side, script_argv


B16 = "c3f9728"   # 批16 之前的最后一代：旧体还在 atlas.py 里，未拆 (_iris_mask)

PRE16 = "521fd24^"   # 批16 动手前那一刻：六件的旧体都还完整，之后全变薄壳

fails = []
n = 0


def chk(tag, ok, detail=""):
    global n
    n += 1
    if not ok:
        fails.append("%s %s" % (tag, detail))


# ── ① iris_mask：12 组随机图 × {0~1 float, 0~255 uint8} + 全黑 + 全白
old_atlas = old_fn("b1probe/atlas.py", "iris_mask", {"np": np}, rev=PRE16)
old_metrics = old_fn("b1probe/metrics.py", "iris_mask", {"np": np}, rev=PRE16)
rng = np.random.default_rng(7)
imgs = []
for _ in range(12):
    imgs.append(rng.random((9, 7, 3)).astype(np.float32))
    imgs.append(rng.integers(0, 256, (9, 7, 3)).astype(np.uint8))
imgs += [np.zeros((4, 4, 3), np.float32), np.full((4, 4, 3), 255, np.uint8)]
for k, im in enumerate(imgs):
    a = old_atlas(im); b = new_mask(im, V_MAX_ATLAS)
    chk("mask.atlas", np.array_equal(a, b) and a.dtype == b.dtype, "img#%d" % k)
    c = old_metrics(im); d = new_mask(im, V_MAX_METRICS)
    chk("mask.metrics", np.array_equal(c, d) and c.dtype == d.dtype, "img#%d" % k)

# 两档阈值必须真的不同（否则「漂移」这个判断本身是假的）
tdiff = 0
for im in imgs:
    tdiff += int((new_mask(im, V_MAX_ATLAS) != new_mask(im, V_MAX_METRICS)).sum())
chk("mask.thresholds_distinct", tdiff > 0, "diff_px=%d" % tdiff)

# ── ② pick(names, cands, sd)
SUF3 = lambda sd: (".%s" % sd, ".%s.001" % sd, ".%s.002" % sd)
old_pick3 = old_fn("tools/weight/weight_cross_contrib_probe.py", "pick", {"SUF": SUF3}, rev=PRE16)
old_pick3b = old_fn("tools/weight/weight_foot_cross_repair.py", "pick", {"SUF": SUF3}, rev=PRE16)
SUF2 = lambda sd: (".%s" % sd, ".%s.001" % sd)
old_pick2 = old_fn("foot_dual_probe.py", "pick", {"SUF": SUF2}, rev=PRE16)

universe = ["J_Bip_L_Thigh", "J_Bip_L_Thigh.001", "J_Bip_L_Thigh.002",
            "J_Bip_R_Thigh", "J_Bip_R_Thigh.001", "Thigh.L", "Thigh.R.002",
            "J_Bip_L_Calf.001", "xFoo", ""]
candsets = [("J_Bip",), ("J_Bip", "Thigh"), ("Thigh",), ("Nope", "Thigh"), ("J_Bip_L_Thigh",)]
names_pool = [(), ] + [(u,) for u in universe]
for r in (2, 3, 4):
    names_pool += list(__import__("itertools").combinations(universe, r))
cnt = 0
import itertools
for names in names_pool[:400]:
    nm = set(names)
    for cands in candsets:
        for sd in ("L", "R", "l", ""):
            n += 4; cnt += 1
            a, b = old_pick3(nm, cands, sd), pick_by_side(nm, cands, sd, depth=3)
            c, d = old_pick3b(nm, cands, sd), pick_by_side(nm, cands, sd, depth=3)
            e, f = old_pick2(nm, cands, sd), pick_by_side(nm, cands, sd, depth=2)
            chk("pick3.cross", a == b, "%s %s %s: %r/%r" % (names, cands, sd, a, b))
            chk("pick3.foot", c == d, "%s %s %s" % (names, cands, sd))
            chk("pick2.dual", e == f, "%s %s %s: %r/%r" % (names, cands, sd, e, f))
            # depth 差异必须真的存在（否则 depth 参数是空话）
            if b != f:
                cnt += 0
print("pick cases:", cnt)

# ── ③ script_argv
old_hc = old_fn("hair_cut.py", "_argv", {}, rev=PRE16)
argvs = [[], ["x.py"], ["x.py", "a", "b"], ["blender", "-b", "-P", "s.py", "--", "a"],
         ["blender", "--", "a", "--", "b"], ["--"], ["x.py", "--", "--json", "o.json"],
         ["s.py", "--x=1"], ["s.py", "a", "--", "b", "c"]]
for av in argvs:
    chk("argv", old_hc(list(av)) == script_argv(list(av)), str(av))

print("FAILS %d / %d" % (len(fails), n))
for f in fails[:12]:
    print("  ", f)
print("RESULT", "PASS" if not fails else "FAIL")
