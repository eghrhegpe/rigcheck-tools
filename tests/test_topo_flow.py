"""topo_flow 判决层的负控：什么样该 fail、什么样该放行。

用法: python3 _rigcheck/tests/test_topo_flow.py
（纯 numpy，不启 blender；约 1s）

为什么单测判决层而不只测 quadq：指标算得对不等于判决判得对。
这里用构造 rep 直接喂 evaluate / verdict_of，钉死「硬项红=FAIL、软项红=条件通过、
纯三角件不因四边面项判死」三条。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import rigcheck_util as util  # noqa: E402
from tools.geometry import topo_flow as tf  # noqa: E402
from core import quadq  # noqa: E402
from core.verdict import emit_rc  # noqa: E402

FAIL = []


def ck(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not cond:
        FAIL.append(name)


def rep_of(**kw):
    """造一个「全干净」的 rep，再按需覆盖。"""
    base = {
        "verts": 100, "faces": 50, "h_mm": 10.0, "edge_length_cv": 0.05,
        "faces_quad": 50, "faces_tri": 0, "faces_ngon": 0, "quad_ratio": 1.0,
        "quad": {"count": 50, "sj_min": 1.0, "sj_p05": 1.0, "flipped": 0,
                 "aspect_p95": 1.0, "ortho_cos_p95": 0.0, "angle_dev_p95": 0.0,
                 "warp_p95": 0.0, "opp_edge_ratio_p95": 1.0},
        "density": {"area_ratio_p95": 1.0, "neighbor_pairs": 80},
        "singular": {"count": 0, "max_cluster": 0, "top_clusters": [], "boundary_verts": 0},
    }
    for k, v in kw.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            base[k].update(v)
        else:
            base[k] = v
    return base


def verdict(rep):
    return tf.verdict_of(tf.evaluate(rep, util), rep["quad"]["count"])


# ---- 1. 全干净 → pass ----
r = rep_of()
g = tf.evaluate(r, util)
ck("干净件 5 道门槛全过", all(x["pass"] in (True, None) for x in g),
   str([(x["gate"], x["pass"]) for x in g]))
ck("干净件 verdict=pass", verdict(r) == "pass")

# ---- 2. 翻转面 → fail（硬项）----
r = rep_of(quad={"flipped": 3, "sj_min": -0.8})
ck("翻转 3 面 → fail", verdict(r) == "fail")

# ---- 3. 只面积比超 → conditional pass（软项）----
r = rep_of(density={"area_ratio_p95": util.AREA_RATIO_P95_MAX * 1.5})
ck("只面积比超 → conditional pass", verdict(r) == "conditional pass", verdict(r))

# ---- 4. 只 CV 超 → conditional pass ----
r = rep_of(edge_length_cv=util.EDGE_LENGTH_CV_MAX + 0.3)
ck("只边长 CV 超 → conditional pass", verdict(r) == "conditional pass", verdict(r))

# ---- 5. 奇异点连片超 → conditional pass ----
r = rep_of(singular={"max_cluster": util.SINGULAR_CLUSTER_MAX + 5})
ck("奇异点连片 40 → conditional pass", verdict(r) == "conditional pass", verdict(r))

# ---- 6. 纯三角件：四边面项判 na，不因它判死 ----
r = rep_of(**{"quad": {"count": 0, "sj_min": None, "sj_p05": None, "flipped": 0,
                       "aspect_p95": None, "ortho_cos_p95": None, "angle_dev_p95": None,
                       "warp_p95": None, "opp_edge_ratio_p95": None},
              "faces_quad": 0, "faces_tri": 50, "quad_ratio": 0.0})
g = tf.evaluate(r, util)
sj = [x for x in g if x["gate"] == "quad.sj_min"][0]
ck("纯三角件 sj_min 判 na（pass=None）", sj["pass"] is None, str(sj["pass"]))
ck("纯三角件 verdict=na（无四边面判据）", verdict(r) == "na", verdict(r))

# ---- 7. 真实件（存在才跑）：v3 应 fail 且必有翻转 ----
obj = os.path.join(os.path.dirname(HERE), "rigcheck-assets", "千恋万花-丛雨", "刀服",
                   "生成源（tripo3d-p2）", "智能网格", "丛雨-神刀服-v3.obj")
if os.path.isfile(obj):
    m = tf.measure(obj, util)
    ck("真实件 v3 verdict=fail", m["verdict"] == "fail", m["verdict"])
    ck("真实件 v3 flipped>0", m["quad"]["flipped"] > 0, str(m["quad"]["flipped"]))
    ck("真实件 v3 面积比 > 门槛", m["density"]["area_ratio_p95"] > util.AREA_RATIO_P95_MAX,
       str(round(m["density"]["area_ratio_p95"], 2)))
    ck("真实件 v3 奇异点连片不超（拓扑本身不碎）",
       m["singular"]["max_cluster"] <= util.SINGULAR_CLUSTER_MAX,
       str(m["singular"]["max_cluster"]))
else:
    print("SKIP 真实件（资产卷不在）")

# ---- 8. 完美四边立方体：门槛不得误杀规则网格 ----
def patch(axis, sign, n=4, s=1.0):
    V = []
    for j in range(n + 1):
        for i in range(n + 1):
            a, b, c = (i / n - 0.5) * s, (j / n - 0.5) * s, sign * 0.5 * s
            V.append((c, a, b) if axis == 0 else (a, c, b) if axis == 1 else (a, b, c))
    F = []
    for j in range(n):
        for i in range(n):
            v0 = j * (n + 1) + i
            v1, v3 = v0 + 1, v0 + (n + 1)
            F.append((v0, v1, v3 + 1, v3) if sign > 0 else (v0, v3, v3 + 1, v1))
    return V, F


V, F, off = [], [], 0
for ax in range(3):
    for sg in (1, -1):
        pv, pf = patch(ax, sg)
        V += pv
        F += [tuple(x + off for x in f) for f in pf]
        off += len(pv)
cube = quadq.summarize(np.asarray(V, float), F)
r = dict(cube)
ck("完美立方体 sz_min=1", abs(cube["quad"]["sj_min"] - 1.0) < 1e-9, str(cube["quad"]["sj_min"]))
ck("完美立方体 verdict 不是 fail", verdict(r) != "fail", verdict(r))

# ---- 9. surface.same_asset：同源判据是软项，超了只降档不判死 ----
r = rep_of(surface={"a_to_b": {"p95_h": 0.02}, "b_to_a": {"p95_h": 0.03, "max_h": 0.2},
                    "uncovered_ratio": 0.0})
g = tf.evaluate(r, util)
sa = [x for x in g if x["gate"] == "surface.same_asset"]
ck("surface 同源（0.03h）→ 门槛 PASS", sa and sa[0]["pass"] is True, str(sa))
ck("surface 同源不影响 verdict=pass", verdict(r) == "pass", verdict(r))

r = rep_of(surface={"a_to_b": {"p95_h": 2.4}, "b_to_a": {"p95_h": 2.4, "max_h": 7.7},
                    "uncovered_ratio": 0.35})
g = tf.evaluate(r, util)
sa = [x for x in g if x["gate"] == "surface.same_asset"]
ck("surface 不同源（2.4h）→ 门槛 FAIL", sa and sa[0]["pass"] is False, str(sa))
ck("surface 不同源只降档成 conditional（不判死）", verdict(r) == "conditional pass", verdict(r))

print(("ALL PASS" if not FAIL else "FAILED: " + ", ".join(FAIL)))
raise SystemExit(emit_rc(1 if FAIL else 0))
