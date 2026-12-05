# -*- coding: utf-8 -*-
"""test_split_audit.py — 拆件判据的单元与源码守卫（docs/789）"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import split_audit as sa  # noqa: E402

FAIL = []


def truth(name, cond):
    if not cond:
        FAIL.append(name)


def eq(name, a, b):
    if a != b:
        FAIL.append(f"{name}: {a!r} != {b!r}")


# ── 1. 判定分档
eq("单件单材质 → MONOLITH", sa.verdict(1, 1, 0.21), "MONOLITH")
eq("四件三材质低占比 → SPLIT_OK", sa.verdict(5, 4, 0.30), "SPLIT_OK")
eq("两件两材质 → PARTIAL", sa.verdict(2, 2, 0.55), "PARTIAL")
eq("四件但只有 1 材质 → PARTIAL", sa.verdict(4, 1, 0.55), "PARTIAL")
eq("多件但单件占八成 → 不 OK", sa.verdict(6, 4, 0.85), "MONOLITH" if False else "PARTIAL")

# ── 2. 部位命名
truth("Body 认作部位件", sa.named_part("Body"))
truth("Fangnai_Sym_Body 认作部位件", sa.named_part("Fangnai_Sym_Body"))
truth("tripo_part_0 不算部位件", not sa.named_part("tripo_part_0"))
truth("WGT 辅助件不算部位件", not sa.named_part("WGT-RIG-Metarig_ui"))

# ── 3. 源码守卫
src = (Path(__file__).resolve().parent / "split_audit.py").read_text(encoding="utf-8")
truth("必须排除 WGT 辅助件", "WGT-" in src and "startswith(WGT_PREFIX)" in src)
truth("必须量最大连通壳占比", "max_shell_share" in src and "shell_sizes" in src)
truth("必须跨件去重材质", "material_names" in src and "set()" in src)
truth("必须有 MONOLITH 档", "MONOLITH" in src and "SPLIT_OK" in src)

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print("PASS 13 项")
