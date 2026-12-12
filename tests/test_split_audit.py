# -*- coding: utf-8 -*-
"""test_split_audit.py — split 已是 splitgate 的薄封装（docs/793 去重）

守卫重点是「不许再长出一套判据」：阈值常量、verdict 三档、自己的 judge 全部必须消失。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from split import split_audit as sa    # noqa: E402

FAIL = []


def truth(name, cond):
    if not cond:
        FAIL.append(name)


src = (Path(__file__).resolve().parent.parent / "split/split_audit.py").read_text(encoding="utf-8")

# 1. 必须转发到 split_gate
truth("必须 import split_gate", "import split_gate" in src)
truth("必须调 probe_blend", "probe_blend" in src)
truth("verdict 必须来自 split_gate", '"verdict": r["verdict"]' in src)

# 2. 不许自带阈值（去重核心）
for bad in ("MIN_PARTS", "MAX_VERT_SHARE", "MIN_MATERIALS", "MAX_TRI_SHARE", "MAX_SHARE_OK"):
    truth(f"不许保留自有阈值 {bad}", bad not in src)
# 旧三档只许出现在注释/说明里，不许是代码常量或字符串字面量
import ast
tree = ast.parse(src)
doc = ast.get_docstring(tree) or ""
code_only = src.replace(doc, "")
for bad in ("SPLIT_OK", "MONOLITH", "PARTIAL"):
    truth(f"不许保留旧三档 {bad}", bad not in code_only.split("#")[0] or False)
for bad in ("SPLIT_OK", "MONOLITH", "PARTIAL"):
    hits = [n for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value == bad]
    truth(f"不许把旧档 {bad} 写进字面量", not hits)

# 3. 命名计数仍可用（人读字段，不参与判定）
truth("Body 认作部位件", sa.named_part("Body"))
truth("tripo_part_0 不算部位件", not sa.named_part("tripo_part_0"))

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print("PASS 12 项")
