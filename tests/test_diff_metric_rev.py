# -*- coding: utf-8 -*-
"""test_diff_metric_rev.py — Δ 表的口径版本守卫（docs/1064）

sheet_comps 在 rev2 换了含义，存量 Δ 文件里的这一列不能拿来和新读数排大小。
这里钉三件事：新 Δ 自带 metric_rev；旧 Δ 被标 stale_keys；worse 过滤后不含旧键。
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.geometry import obj_diff  # noqa: E402

FAIL, N = [], [0]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


def write(p, v, f):
    p.write_text("".join(f"v {a} {b} {c}\n" for a, b, c in v)
                 + "".join("f " + " ".join(map(str, t)) + "\n" for t in f), encoding="utf-8")
    return str(p)


with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    base = write(td / "a.obj", [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)],
                 [(1, 2, 3, 4)])
    more = write(td / "b.obj", [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
                                (2, 2, 2), (3, 2, 2), (2, 3, 2)],
                 [(1, 2, 3, 4), (5, 6, 7)])
    fresh = obj_diff.diff_json(base, more)

# 1) 新 Δ 自带口径版本，且没有被挡的键
ok("新 Δ 带 metric_rev", fresh.get("metric_rev") == obj_diff.METRIC_REV, str(fresh.get("metric_rev")))
ok("新 Δ 无 stale_keys", not obj_diff.mark_stale(dict(fresh))["stale_keys"])
ok("新 Δ 的薄片读数不被 stale 挡",
   "sheet_comps" not in obj_diff.mark_stale(dict(fresh))["stale_keys"]
   and next(m for m in fresh["metrics"] if m["key"] == "sheet_comps")["delta"] == 1,
   str([(m["key"], m["delta"]) for m in fresh["metrics"] if m["key"] == "sheet_comps"]))

# 2) 旧 Δ（无 metric_rev）里薄片键被挡，其他键照旧
old = {"metrics": [{"key": "sheet_comps", "worse": True, "delta": 1},
                   {"key": "boundary_edges", "worse": True, "delta": 2}]}
obj_diff.mark_stale(old)
ok("旧 Δ 标 stale_keys", old["stale_keys"] == ["sheet_comps"], str(old["stale_keys"]))
ok("旧 Δ 只保留别的恶化行",
   [m["key"] for m in obj_diff.usable_worse(old)] == ["boundary_edges"],
   str([m["key"] for m in obj_diff.usable_worse(old)]))

# 3) 变体对照（mode="variant"）只列差异，不许算恶化
with tempfile.TemporaryDirectory() as td2:
    td2 = Path(td2)
    va = write(td2 / "a.obj", [(0, 0, 0), (1, 0, 0), (1, 1, 0)], [(1, 2, 3)])
    vb = write(td2 / "b.obj", [(0, 0, 0), (1, 0, 0), (1, 1, 0), (2, 0, 0)],
               [(1, 2, 3), (2, 4, 3)])
    var = obj_diff.diff_json(va, vb, mode="variant")
ok("变体模式带标记", var.get("mode") == "variant", str(var.get("mode")))
ok("变体模式无 worse", not any(m["worse"] for m in var["metrics"]),
   str([m["key"] for m in var["metrics"] if m["worse"]]))
ok("变体模式仍留 delta", any(m["delta"] for m in var["metrics"]))

# 4) 不原地改坏原始 dict 的其他字段：序列化前后键集合不变
ok("守卫不改 Δ 结构", set(json.loads(json.dumps(fresh))) >= {"metrics", "metric_rev", "tool_rev", "mode"})

if FAIL:
    print(f"FAIL {len(FAIL)}/{N[0]}")
    for x in FAIL:
        print("  ×", x)
    sys.exit(1)
print(f"PASS {N[0]} 项")
