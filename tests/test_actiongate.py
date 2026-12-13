"""core/actiongate 的负控：守卫必须拒绝的六种情形，逐条断言。

用法: python3 _rigcheck/tests/test_actiongate.py
（纯 numpy，不启 blender；<1s）

设计原则：**证明错误动作现在真的执行不了**，而不是证明报告文字变了。
每条用例都跑到 `safe_delete` 的返回值上，不看 reason 的措辞。
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from core import actiongate as ag  # noqa: E402
from core.verdict import emit_rc  # noqa: E402

FAIL = []


def ck(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not cond:
        FAIL.append(name)


# ---- 夹具：水密立方体（8 顶点 / 6 四边面）----
CUBE_V = 8
CUBE_F = [
    (0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1),
    (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0),
]

# ---- 夹具：开口薄片（两个相邻四边面，共一条边，外圈全是边界）----
SHEET_V = 6
SHEET_F = [(0, 1, 4, 3), (1, 2, 5, 4)]

# ---- 夹具：非流形（一条边被 3 个面共用）----
NM_V = 6
NM_F = [(0, 1, 2), (1, 0, 3), (0, 1, 4)]

# ---- 夹具：两片薄片只靠一个面相连（删这个面会把 1 个壳劈成 2 个）----
BRIDGE_V = 8
BRIDGE_F = [
    (0, 1, 2, 3),        # 壳 A
    (4, 5, 6, 7),        # 壳 B
    (3, 0, 4, 7),        # 桥：唯一把 A B 连起来的面 —— 删它壳数 1→2
]

# 1. 水密 + 针 → 禁止
snap = ag.snapshot(CUBE_V, CUBE_F)
ok, final, why = ag.resolve_action(snap, "删面重建")
ck("水密件：resolve_action 拒绝", ok is False, why)
ck("水密件：降级为翻回/重建", final == ag.DOWNGRADE, final)
ok2, _, _ = ag.safe_delete(CUBE_V, CUBE_F, [0])
ck("水密件：safe_delete 不提交", ok2 is False)

# 2. 非水密薄片 + 针 → 允许
snap = ag.snapshot(SHEET_V, SHEET_F)
ok, final, why = ag.resolve_action(snap, "删面重建")
ck("开口薄片：resolve_action 放行", ok is True, why)
ok2, why2, cand = ag.safe_delete(SHEET_V, SHEET_F, [0])
ck("开口薄片：safe_delete 提交", ok2 is True, why2)
ck("开口薄片：确实少一个面", cand is not None and len(cand) == 1)

# 3. 非流形 → 禁止
snap = ag.snapshot(NM_V, NM_F)
ck("非流形夹具本身识别出非法边", snap is not None and snap["nonmanifold"] > 0,
   str(snap and snap["nonmanifold"]))
ok, final, why = ag.resolve_action(snap, "删面重建")
ck("非流形件：拒绝", ok is False, why)

# 4. 状态不可读 → 保守降级
ok, final, why = ag.resolve_action(None, "删面重建")
ck("空快照：拒绝", ok is False, why)
ok, final, why = ag.resolve_action(ag.snapshot(SHEET_V, SHEET_F), "删面重建",
                                   reader_error="OSError: obj 读不动")
ck("读图异常：拒绝", ok is False, why)

# 5. 非破坏性动作不受守卫影响
for a in ("局部重试", "翻回或删重叠半"):
    ok, final, _ = ag.resolve_action(None, a)   # 连快照都没有也放行
    ck(f"非破坏性动作 {a} 原样通过", ok is True and final == a, final)

# 6. 删面导致壳数增加 → 回滚
snap = ag.snapshot(BRIDGE_V, BRIDGE_F)
ck("桥接夹具：删前是 1 个壳", snap["components"] == 1, str(snap))
ok, why, cand = ag.safe_delete(BRIDGE_V, BRIDGE_F, [2])
ck("删桥面：拒绝提交（壳会 1→2）", ok is False, why)
ck("删桥面：未返回新网格", cand is None)
ok, why, cand = ag.safe_delete(BRIDGE_V, BRIDGE_F, [0])
ck("删非桥面：允许（壳数不变）", ok is True, why)

# 7. 越界与空集：不许静默通过
ok, why, _ = ag.safe_delete(SHEET_V, SHEET_F, [])
ck("空 drop_ids：拒绝", ok is False, why)
ok, why, _ = ag.safe_delete(SHEET_V, SHEET_F, [99])
ck("面号越界：拒绝", ok is False, why)

# 8. 全删光：拒绝
ok, why, _ = ag.safe_delete(SHEET_V, SHEET_F, [0, 1])
ck("删空网格：拒绝", ok is False, why)

print()
if FAIL:
    print(f"{len(FAIL)} 条失败：{FAIL}")
raise SystemExit(emit_rc(1 if FAIL else 0))
