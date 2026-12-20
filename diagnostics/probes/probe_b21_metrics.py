"""probe_b21_metrics — 批21：边长/应变度量收进 core.metrics 后逐位对数。

纯 python（无 bpy）：旧体一律 `git show HEAD:<file>` + ast 取函数体 + 注入其当时的全局。
覆盖三份 edge_lengths（measure_metrics / core/topo / riglib）+ measure_metrics 全部读数函数。
"""
import ast
import subprocess
import sys

import numpy as np

sys.path.insert(0, ".")

import core.metrics as CM
import core.topo as TOPO
import measure_metrics as MM
import riglib
from probe.oldext import old_fn


BASE = "ebfd8b8"   # 旧体基线：批20 提交，尚未动过长/应变

fails, n = [], 0


def chk(tag, ok, detail=""):
    global n
    n += 1
    if not ok:
        fails.append("%s %s" % (tag, detail))


rng = np.random.default_rng(11)

# ── 载体
V64 = rng.random((60, 3))
V32 = V64.astype(np.float32)
E = rng.integers(0, 60, (50, 2))
E_dup = np.vstack([E, E[:5]])              # 重复边
E_empty = np.zeros((0, 2), np.int64)
V_deg = V64.copy()
V_deg[3] = V_deg[4]                        # 退化边（长度 0）

old_mm_el = old_fn("measure_metrics.py", "edge_lengths",
                   {"np": np, "__builtins__": __builtins__}, rev=BASE)
old_topo_el = old_fn("core/topo.py", "edge_lengths",
                     {"_np": np, "__builtins__": __builtins__}, rev=BASE)
old_rig_el = old_fn("riglib.py", "edge_lengths",
                    {"np": np, "__builtins__": __builtins__}, rev=BASE)

cases = [("f64", V64, E), ("f32", V32, E), ("dup", V64, E_dup), ("empty", V64, E_empty),
         ("degenerate", V_deg, E)]
for tag, V, EE in cases:
    a, b = old_mm_el(V, EE), CM.edge_lengths(V, EE)
    chk("mm." + tag, np.array_equal(a, b) and a.dtype == b.dtype, "%s/%s" % (a.dtype, b.dtype))
    c = old_topo_el(V, EE)
    d = TOPO.edge_lengths(V, EE)
    chk("topo." + tag, np.array_equal(c, d) and c.dtype == d.dtype, "%s/%s" % (c.dtype, d.dtype))
    e, f = old_rig_el(V, EE), riglib.edge_lengths(V, EE)
    chk("riglib." + tag, np.array_equal(e, f) and e.dtype == f.dtype, "%s/%s" % (e.dtype, f.dtype))

# 扁平边：旧 measure_metrics / riglib 会崩，新实现是放宽 —— 记下来，不假装"等价"
for tag, fn in (("mm", old_mm_el), ("riglib", old_rig_el)):
    try:
        fn(V64, E.ravel())
        raised = False
    except Exception:
        raised = True
    chk("flat.%s.old_raised" % tag, raised, "旧实现本该崩")
chk("flat.new_ok", CM.edge_lengths(V64, E.ravel()).shape == (50,))

# ── measure_metrics 全套读数：p99.9 / ELS / 尖刺 / union / 排序
l0 = old_mm_el(V64, E)
l1 = old_mm_el(V64 * 1.02, E)
for name, args in (("keep_mask", (l0,)), ("ratios", (l0, l1)), ("spike_rate", (l0, l1)),
                   ("score", (l0, l1)), ("els", (l0, l1)), ("abs_stretch_mm", (l0, l1)),
                   ("report", (l0, l1)), ("rank_score", (1.5, 0.004)),
                   ("abs_pass", (1.5, 0.004))):
    old = old_fn("measure_metrics.py", name,
                 {"np": np, "MIN_EDGE": 0.002, "P999_Q": 0.999, "SPIKE_RATIO": 2.5,
                  "SPIKE_ABS_MM": 10.0, "SPIKE_RATE_MAX": 0.005, "ABS_P999_MAX": 3.0,
                  "keep_mask": CM.keep_mask, "ratios": CM.ratios,
                  "spike_rate": CM.spike_rate, "__builtins__": __builtins__}, rev=BASE)
    new = getattr(CM, name)
    ao, an = old(*args), new(*args)
    same = (np.array_equal(ao, an) if isinstance(ao, np.ndarray)
            else (ao == an if not isinstance(ao, dict)
                  else all(ao[k] == an[k] and type(ao[k]) is type(an[k]) for k in ao)))
    chk("reading." + name, same, "%r vs %r" % (ao, an))

old_union = old_fn("measure_metrics.py", "union_metrics",
                   {"np": np, "MIN_EDGE": 0.002, "P999_Q": 0.999, "SPIKE_RATIO": 2.5,
                    "SPIKE_ABS_MM": 10.0, "keep_mask": CM.keep_mask,
                    "__builtins__": __builtins__}, rev=BASE)
pairs = [(l0, l1), (l0[:20], l1[:20] * 1.3), (np.zeros(0), np.zeros(0))]
uo, un = old_union(pairs), CM.union_metrics(pairs)
chk("reading.union_metrics", uo == un, "%r vs %r" % (uo, un))

# ── 随机扫：200 组 (N,E,dtype) 三份口径全比
for k in range(200):
    nv = int(rng.integers(2, 120))
    ne = int(rng.integers(0, 200))
    dt = np.float32 if k % 3 == 0 else np.float64
    V = rng.random((nv, 3)).astype(dt)
    EE = rng.integers(0, nv, (ne, 2)) if ne else np.zeros((0, 2), np.int64)
    chk("sweep.mm", np.array_equal(old_mm_el(V, EE), CM.edge_lengths(V, EE)))
    chk("sweep.topo", np.array_equal(old_topo_el(V, EE), TOPO.edge_lengths(V, EE)))
    chk("sweep.riglib", np.array_equal(old_rig_el(V, EE), riglib.edge_lengths(V, EE)))
    if ne:
        l0, l1 = CM.edge_lengths(V, EE), CM.edge_lengths(V * (1 + 0.01 * rng.standard_normal(3)), EE)
        chk("sweep.report", CM.report(l0, l1) == old_fn("measure_metrics.py", "report",
            {"np": np, "MIN_EDGE": 0.002, "P999_Q": 0.999, "SPIKE_RATIO": 2.5,
             "SPIKE_ABS_MM": 10.0, "keep_mask": CM.keep_mask,
             "__builtins__": __builtins__}, rev=BASE)(l0, l1))

print("FAILS %d / %d" % (len(fails), n))
for f in fails[:10]:
    print("  ", f)
print("RESULT", "PASS" if not fails else "FAIL")
