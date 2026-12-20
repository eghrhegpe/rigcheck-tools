# -*- coding: utf-8 -*-
"""test_part_table.py — 逐件表的列名与格式只能有一份定义（docs/1092）

原来表头 `件 顶点 面 边界 非流形 绕向 带 部位 标记` 是渲染处手写的字符串，和 `_METRICS`
里的全名（边界边/非流形边/绕向冲突）各记一套。现在列序在 `_COLS`、短名在 `_METRICS`，
这个测试钉住：改指标键不修改渲染就当场红，且输出与改前逐字一致。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import part_peek as pp    # noqa: E402  （实现已下沉 core；tools.part.part_peek 是转发壳）
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

FAIL, N = [], [0]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


def eq(name, a, b):
    ok(name, a == b, f"{a!r} != {b!r}")


# 1) 列序里的每个指标键都必须在 _METRICS 里（改键名就红）
keys = {m[0] for m in pp._METRICS}
col_keys = [k for k, _w in pp._COLS if k not in ("件", "带", "部位", "标记")]
ok("列序里的键都在指标表", set(col_keys) <= keys, f"多出 {set(col_keys) - keys}")
ok("顶点与面进表", {"verts", "faces"} <= set(col_keys), str(col_keys))

# 2) 表头逐字快照：格式是契约（终端里对过齐的）
hdr = "".join(pp._pad(pp._HEAD.get(k, k), w) for k, w in pp._COLS)
ok("表头逐字不变",
   hdr == "件   顶点     面      边界   非流形  绕向   带    部位   标记",
   hdr)

# 3) 单元格格式取自指标表：顶点/面带千分位，边数是纯数字
part = {"verts": 12345, "faces": 6789, "boundary_edges": 7,
        "nonmanifold_edges": 0, "flip_edges": 3}
eq("顶点带千分位", pp._cell(part, "verts"), "12,345")
eq("边数纯数字", pp._cell(part, "boundary_edges"), "7")

# 4) 指标表与换义表的 since 列对得上（第 6 项）
ok("since 在第 6 列", all(len(m) == 6 for m in pp._METRICS), str([len(m) for m in pp._METRICS]))
ok("换义表键来自 since",
   set(pp.SEMANTIC_REVS) == {m[5] for m in pp._METRICS if m[5] > 1},
   str(pp.SEMANTIC_REVS))

if FAIL:
    print(f"FAIL {len(FAIL)}/{N[0]}")
    for x in FAIL:
        print("  ×", x)
    sys.exit(1)
print(f"PASS {N[0]} 项")

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
