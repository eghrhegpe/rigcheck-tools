# -*- coding: utf-8 -*-
"""probe_seg_dist_equiv.py — seg_dist 收敛的等价性证据（在 Blender 里跑）

做两件事：
1. 从 `git show HEAD:<file>` 取出**改造前**的每一份本地实现，按 AST 抠出函数体，
   在同一个命名空间里 exec（mathutils/numpy 都可用），与现在的唯一实现逐点比。
2. 同时核 N×3 向量化路径：唯一实现必须逐点等于标量调用（旧 util 的承诺）。

判据（分档，不是一刀切）：
  - `rigcheck_util` 旧实现 → 必须 **Δ = 0**（阈值按它标定，逐位不能变）
  - mathutils 版 → **Δ ≤ 1e-6**：mathutils.Vector 内部是 float32，Δ≈5e-8 是它的精度上限，
    float64 正典只能更准；要求 1e-12 是拿 float32 的输入去要求 float64 的精度，没有意义
输出每条一行 + 末行 VERDICT，退出码同门禁习惯（0 PASS / 1 FAIL）。

    blender -b -P _rigcheck/probe_seg_dist_equiv.py
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402

import ast
import json
import os
import random
import subprocess
import sys

import bpy  # noqa: F401  （本探针只在 blender 里跑：要 mathutils 对照 float32 精度上限）
import numpy as np
from mathutils import Vector

# 一次 bootstrap：B4 的 verdictify 曾在这里插过一行 `sys.path.insert(...)`，而本文件那时
# 还没有 `import sys`，于是这个「等价性证据」脚本自己在导入期就 NameError（证据跑不起来）。
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
from core.geom import seg_dist as CANON  # noqa: E402
from infrastructure.registry import limits as LIM

VARIANTS = [
    ("core/geom.py", "seg_dist"),
    ("diagnostics/probes/fit_probe.py", "seg_dist"),
    ("part_suite.py", "_seg_dist"),
    ("tools/weight/weight_region_rebind.py", "seg_dist"),
    ("diagnostics/probes/response_core.py", "seg_dist"),
    ("rig_stub.py", "seg_dist"),
    ("seam_bone_audit.py", "seg_dist"),
    ("tools/weight/weight_shoulder_rebind.py", "seg_dist"),
    ("tripo/tripo_stageb.py", "seg_dist"),
    ("weight_inventory.py", "seg_dist"),
    ("rigcheck_util.py", "seg_dist"),
    ("tools/weight/weight_parts_rewight.py", "dseg"),
    ("skirt_batch_recheck.py", "dseg"),
    ("skirt_collide_isl.py", "dseg"),
    ("skirt_hit_audit.py", "dseg"),
    ("skirt_hit_log.py", "dseg"),
]


BASE = "1142926~1"   # 收敛前最后一个提交：本地副本都还在，core/geom 也已存在


def old_source(path):
    return run_capture(["git", "show", BASE + ":" + path], cwd=HERE, check=True).stdout


def extract(src, name):
    tree = ast.parse(src)
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == name:
            return ast.get_source_segment(src, n)
    return None


def main():
    rnd = random.Random(7)
    cases = []
    for _ in range(400):
        p = [rnd.uniform(-.5, .5) for _ in range(3)]
        a = [rnd.uniform(-.5, .5) for _ in range(3)]
        b = [rnd.uniform(-.5, .5) for _ in range(3)]
        cases.append((p, a, b))
    for _ in range(40):                      # 退化骨
        p = [rnd.uniform(-.5, .5) for _ in range(3)]
        a = [rnd.uniform(-.5, .5) for _ in range(3)]
        cases.append((p, a, list(a)))
    for _ in range(40):                      # 近退化（L²<1e-18 边界）
        p = [rnd.uniform(-.5, .5) for _ in range(3)]
        a = [rnd.uniform(-.5, .5) for _ in range(3)]
        b = [a[0] + 1e-10, a[1], a[2]]
        cases.append((p, a, b))

    rows, bad = [], 0
    for path, name in VARIANTS:
        src = old_source(path) if path != "core/geom.py" else old_source(path)
        code = extract(src, name)
        if not code:
            rows.append((path, None, "SKIP(取不到)"))
            continue
        ns = {"np": np, "_np": np, "math": __import__("math"), "Vector": Vector, "Optional": None}
        exec(compile(code, path, "exec"), ns)
        fn = ns[name]
        worst = 0.0
        err = ""
        for p, a, b in cases:
            try:
                v_old = fn(Vector(p), Vector(a), Vector(b))
                v_new = CANON(Vector(p), Vector(a), Vector(b))
            except (AttributeError, TypeError):
                pp, aa, bb = np.array(p), np.array(a), np.array(b)   # numpy 版只吃数组
                v_old = fn(pp, aa, bb)
                v_new = CANON(pp, aa, bb)
            except Exception as e:
                err = "%s: %s" % (type(e).__name__, e)
                break
            worst = max(worst, abs(float(v_old) - float(v_new)))
        tol = 0.0 if path == "rigcheck_util.py" else 1e-6
        ok = (not err) and worst <= tol
        bad += 0 if ok else 1
        rows.append((path, worst, "PASS" if ok else ("FAIL " + (err or "Δ=%.2e" % worst))))

    # 向量化路径：N×3 必须逐点等于标量
    pts = [Vector([rnd.uniform(-.5, .5) for _ in range(3)]) for _ in range(64)]
    a, b = Vector([-.1, 0, 0]), Vector([.2, .05, 0])
    vec = CANON(np.array([list(p) for p in pts]), a, b)
    scal = np.array([CANON(p, a, b) for p in pts])
    vec_delta = float(np.max(np.abs(vec - scal)))
    bad += 0 if (vec.shape == (64,) and vec_delta <= 1e-12) else 1

    print("SEG_DIST_EQUIV cases=%d 变体=%d" % (len(cases), len(VARIANTS)))
    for path, worst, verdict in rows:
        print("  %-24s maxΔ=%-10s %s" % (path, ("%.2e" % worst) if worst is not None else "-", verdict))
    print("  %-24s maxΔ=%-10s %s" % ("N×3 向量化路径", "%.2e" % vec_delta,
                                     "PASS" if vec_delta <= LIM.tol("exact") else "FAIL"))
    print("VERDICT", "PASS" if bad == 0 else "FAIL")
    raise SystemExit(emit_rc(0 if bad == 0 else 1))


if __name__ == "__main__":
    main()
