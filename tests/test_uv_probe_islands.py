# -*- coding: utf-8 -*-
"""`tools/uv/uv_probe._islands` 迁移等价测试（B2-7 之后的 E2 首次落地，2026-12-15）。

这站是四站里唯一「纯坐标键 + 无编号身份」的实现，所以整段搬到 `lazy_union_find`。
测试不依赖 Blender：按仓内既有约定（`tests/test_tex_probe.py`）注入假 `bpy`，
让 `uv.uv_probe` 可 import；mesh 用假对象（只提供 `.polygons[].loop_indices`）。

三层证据：
  1. 冻结旧实现（`_legacy_islands`，2026-12-15 之前的内联并查集，逐行照抄）作 oracle；
  2. 8 条夹具逐例比岛数；
  3. 2 条负向控制：`round(u,4)` 写法、省掉「先注册每个 loop 的键」，都必须被抓。

判据写法用 `test_*` 裸 assert（testrun 的 pytest 风格档）：本文件没有模块级副作用，
不能靠 inline 记数，必须真执行。
"""
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if "bpy" not in sys.modules:                     # uv_probe 顶层只有 `import bpy`
    _fake = types.ModuleType("bpy")
    _fake.context = types.SimpleNamespace(scene=None)
    _fake.ops = types.SimpleNamespace()
    sys.modules["bpy"] = _fake

from tools.uv.uv_probe import _islands, uv_key       # noqa: E402


class _Poly:
    def __init__(self, loop_indices):
        self.loop_indices = list(loop_indices)


class _Mesh:
    def __init__(self, loops_per_face):
        self.polygons = [_Poly(l) for l in loops_per_face]


def _legacy_islands(me, uv, eps=1e-4):
    """2026-12-15 之前的实现，**逐行冻结**。不要改它，它就是 oracle。"""
    par = {}

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            par[rb] = ra

    key_of = {}
    for li, (u, v) in enumerate(uv):
        k = (round(float(u) / eps), round(float(v) / eps))
        if k not in key_of:
            key_of[k] = k
            par[k] = k
        union(key_of[k], key_of[k])
    for p in me.polygons:
        ks = []
        for li in p.loop_indices:
            u, v = uv[li]
            k = (round(float(u) / eps), round(float(v) / eps))
            ks.append(k)
            if k not in par:
                par[k] = k
        for k in ks[1:]:
            union(ks[0], k)
    return len({find(k) for k in par})


def _wrong_round4(me, uv, eps=1e-4):
    """错误 1：把 `round(u/eps)` 写成 `round(u,4)`。半格值（0.00005）会挪到邻桶。"""
    from core.topo import lazy_union_find
    find, union, count = lazy_union_find()
    for li in range(len(uv)):
        find((round(float(uv[li][0]), 4), round(float(uv[li][1]), 4)))
    for p in me.polygons:
        ks = [(round(float(uv[li][0]), 4), round(float(uv[li][1]), 4)) for li in p.loop_indices]
        for k in ks[1:]:
            union(ks[0], k)
    return count()


def _wrong_no_preregister(me, uv, eps=1e-4):
    """错误 2：省掉「先注册每个 loop 的键」。没被面引用的 loop 会凭空少一个岛。"""
    from core.topo import lazy_union_find
    find, union, count = lazy_union_find()
    for p in me.polygons:
        ks = [uv_key(uv[li], eps) for li in p.loop_indices]
        if not ks:
            continue
        for k in ks[1:]:
            union(ks[0], k)
    return count()


FIXTURES = [
    # 1. 一条缝：两个三角共享一条 UV 边（不同 loop、同坐标）→ 1 岛
    ("seam_shared_uv", [[0, 1, 2], [3, 4, 5]],
     [(0, 0), (1, 0), (1, 1), (1, 1), (0, 1), (0, 0)]),
    # 2. 两块互不相干 → 2 岛
    ("two_blocks", [[0, 1, 2], [3, 4, 5]],
     [(0, 0), (1, 0), (1, 1), (5, 5), (6, 5), (6, 6)]),
    # 3. 四边形单面 → 1 岛
    ("quad", [[0, 1, 2, 3]], [(0, 0), (1, 0), (1, 1), (0, 1)]),
    # 4. 半格值：0.00005 与 0 在 `round(u/eps)` 下同桶（round(0.5)=0）
    ("eps_half_even", [[0, 1, 2]], [(0.0, 0.0), (0.00005, 0.0), (0.0, 0.00005)]),
    # 5. 邻格：0.00015 → round(1.5)=2，与 3 号夹具不同桶，但同一面内仍并成 1 岛
    ("eps_half_even_split", [[0, 1, 2]], [(0.0, 0.0), (0.00015, 0.0), (0.0, 0.0)]),
    # 6. 负坐标落桶（-0.00005 → round(-0.5)=-0）
    ("eps_negative", [[0, 1, 2]], [(-0.00005, 0.0), (0.0, 0.0), (1.0, 1.0)]),
    # 7. 没有面、只有 loop：旧实现逐个注册节点 → 3 个独立岛
    ("loops_only", [], [(0, 0), (1, 0), (2, 0)]),
    # 8. 空 mesh → 0
    ("empty", [], []),
]


def test_equivalence_on_fixtures():
    for name, loops, uv in FIXTURES:
        me = _Mesh(loops)
        old, new = _legacy_islands(me, uv), _islands(me, uv)
        assert old == new, f"{name}: 旧 {old} ≠ 新 {new}"


def test_half_grid_is_a_real_boundary():
    """自证：半格值确实是两种写法的分界（否则负向控制没有意义）。"""
    assert uv_key((0.00005, 0.0)) == uv_key((0.0, 0.0)) != (round(0.00005, 4), 0.0)


def test_negative_control_round4_variant_is_caught():
    """`round(u,4)` 会拆掉跨面的半格连接：旧 1 岛，错实现 2 岛。"""
    me = _Mesh([[0, 1, 2], [3, 4, 5]])
    uv = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.00005, 0.0), (5.0, 5.0), (6.0, 6.0)]
    assert _legacy_islands(me, uv) == 1, "夹具前提错了：旧实现在这里应是 1 岛"
    assert _wrong_round4(me, uv) == 2, "round4 写法没被区分开，负向控制失效"


def test_negative_control_missing_preregister_is_caught():
    me = _Mesh([])
    uv = [(0, 0), (1, 0), (2, 0)]
    assert _legacy_islands(me, uv) == 3
    assert _wrong_no_preregister(me, uv) == 0, "未预注册没被区分开，负向控制失效"