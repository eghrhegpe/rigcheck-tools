# -*- coding: utf-8 -*-
"""test_mesh_topo.py — 并查集判据（纯 python）

    python3 _rigcheck/test_mesh_topo.py

钉住：① 同一条边的两点同根；② 两块互不相连不能并；③ 边表为空时每点自成一块。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mesh.mesh_topo import component_labels, lazy_union_find, union_find  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()


def main() -> int:
    bad = 0
    # 0-1-2 一串，3-4 一串，5 孤立
    edges = [(0, 1), (1, 2), (3, 4)]
    roots = component_labels(6, edges)
    cases = [
        ("同边同根", roots[0] == roots[2], True),
        ("跨块不同根", roots[0] == roots[3], False),
        ("两块共 2 个根", len(set(roots[:5].tolist())), 2),
        ("孤立点独立", roots[5] in (roots[0], roots[3]), False),
    ]
    find, union = union_find(3)
    union(0, 1)
    cases += [("union 返回是否合并", (union(0, 1), union(1, 2)), (False, True))]

    # 惰性版（UV 角键：键集合边扫边建）——pmx_peek / uv_conncomp / uv_peek / glb_uv_peek 共用
    lfind, lunion, lcount = lazy_union_find()
    for a, b in [(0, 1), (1, 2), (7, 8)]:
        lunion(a, b)
    lfind(9)                                   # 只 find 不 union：自己一块
    cases += [
        ("惰性：同链同根", lfind(0) == lfind(2), True),
        ("惰性：异链不同根", lfind(0) == lfind(7), False),
        ("惰性：孤立点自成一块", lfind(9) == lfind(7), False),
        ("惰性：块数 = 3（0-1-2 / 7-8 / 9）", lcount(), 3),
    ]
    for name, got, want in cases:
        if got != want:
            bad += 1
            print(f"  [FAIL] {name}: got={got!r} want={want!r}")
        else:
            print(f"  [OK] {name}")

    # 2026-12-17：component_labels 内联后必须与旧「union_find 逐边 union」逐位一致（根编号是调用方的键）
    import random
    rnd = random.Random(20261217)

    def _ref(n, ed):
        find, union = union_find(n)
        for a, b in ed:
            union(a, b)
        return [find(i) for i in range(n)]

    same = True
    for n in (2, 7, 40, 300):
        ed = [(rnd.randrange(n), rnd.randrange(n)) for _ in range(n * 2)]
        if component_labels(n, ed).tolist() != _ref(n, ed):
            same = False
    for name, got, want in [("内联后根编号逐位等于旧 union_find 逐边 union", same, True)]:
        if got != want:
            bad += 1
            print(f"  [FAIL] {name}: got={got!r} want={want!r}")
        else:
            print(f"  [OK] {name}")
    print(f"判词: {'MESHTOPO_FAIL' if bad else 'MESHTOPO_OK'} ({len(cases) - bad}/{len(cases)})")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
