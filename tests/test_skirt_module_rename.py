"""同名不同职：`core/skirt.py` 改名 `core/skirt_bvh.py`（2026-12-13）。

dup_gate 的 3 对真分叉里，`skirt.py` 这对根本不是分叉：
  · `core/skirt_bvh.py`    = 裙层穿模计数（BVH 求交，依赖 bpy）
  · `parts/skirt.py`   = 分件认领类 `Skirt(Part)`
名字撞了，职责毫无交集。合并任何一版都是错的，正确动作是**改名**——
把「计数」那侧叫成它实际在做的事（collide），让 `skirt` 这个名字只归分件。

这里钉四件事：
  ① `core/skirt.py` 不存在，`core/skirt_bvh.py` 在；
  ② 全仓（提交树）没有 `core.skirt` 引用；
  ③ 五个公开函数仍在（改名不是重写）；
  ④ `parts/skirt.py`（兼容壳跟到 `core/parts/skirt.py`）仍是 `Skirt(Part)`，没被误并。

用法: python3 tests/test_skirt_module_rename.py
"""
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

fails = []

API = ["skirt_pairs", "bvh_tris", "collide", "self_overlap", "clear_weights"]


def tracked():
    out = subprocess.run(["git", "-C", str(HERE), "ls-tree", "-r", "HEAD", "--name-only"],
                         capture_output=True, text=True).stdout
    return [n for n in out.splitlines() if n.endswith(".py")]


def check(cond, msg):
    if not cond:
        fails.append(msg)


def main():
    core = HERE / "core"
    check(not (core / "skirt.py").exists(), "core/skirt.py 仍在（应改名 skirt_bvh.py）")
    new = core / "skirt_bvh.py"
    check(new.exists(), "core/skirt_bvh.py 不存在")
    if new.exists():
        src = new.read_text(encoding="utf-8")
        for fn in API:
            check(("def %s(" % fn) in src, "skirt_collide 缺函数 %s" % fn)
        check("def Vector()" not in src, "零元 hack `def Vector()` 仍在（它把 mathutils.Vector 遮住了）")

    stale = []
    for rel in tracked():
        if rel.endswith("test_skirt_module_rename.py"):
            continue                     # 本文件的注释里必然写着旧名（说明为什么改名）
        p = HERE / rel
        if not p.exists():
            continue                     # 工作树缺件（兄弟搬家）不算
        try:
            t = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if re.search(r"\bcore\.skirt\b", t) or "core/skirt.py" in t:
            stale.append(rel)
    check(not stale, "仍有 core.skirt 引用：%s" % stale[:5])

    part = HERE / "parts" / "skirt.py"
    from rigcheck_util import follow_compat_alias
    impl = follow_compat_alias(part)
    check(part.exists() and impl.exists() and "class Skirt(Part)" in impl.read_text(encoding="utf-8"),
          "parts/skirt.py 的 Skirt(Part) 不见了（实际实现：%s）" % impl.relative_to(HERE))

    if fails:
        print("FAIL %d" % len(fails))
        for f in fails:
            print(" -", f)
        return 1
    print("PASS 4")
    return 0


if __name__ == "__main__":
    sys.exit(main())
