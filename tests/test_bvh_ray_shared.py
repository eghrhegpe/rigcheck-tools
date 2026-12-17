# -*- coding: utf-8 -*-
"""core.bvh 射线投票/穿深共享实现（假 mathutils/bmesh/BVH 纯 Python 测）。"""
from __future__ import annotations

import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


class _V:
    def __init__(self, x, y=None, z=None):
        if isinstance(x, _V): self.x, self.y, self.z = x.x, x.y, x.z
        elif y is None: self.x, self.y, self.z = x
        else: self.x, self.y, self.z = x, y, z
    def __add__(self, o): return _V(self.x + o.x, self.y + o.y, self.z + o.z)
    def __mul__(self, k): return _V(self.x * k, self.y * k, self.z * k)
    __rmul__ = __mul__
    def normalized(self):
        n = (self.x * self.x + self.y * self.y + self.z * self.z) ** 0.5
        return _V(self.x / n, self.y / n, self.z / n)


class _Tree:
    """按方向统计 ray_cast 调用次数：前 hits[dir] 次返回 dist=1.0 的命中，之后 miss。"""
    def __init__(self, hits, nearest=0.02):
        self.hits, self.nearest, self.count = hits, nearest, {}
    def ray_cast(self, o, d, dist):
        key = (round(d.x, 3), round(d.y, 3), round(d.z, 3))
        c = self.count.get(key, 0) + 1
        self.count[key] = c
        if c <= self.hits.get(key, 0):
            return (True, None, None, 1.0)
        return (None, None, None, None)
    def find_nearest(self, p):
        return (None, None, None, self.nearest)


def _make_trees():
    from core.bvh import RAY_DIRS
    # 方向0/1 奇数次命中（投票 2/3 过阈），方向2 偶数次
    keys = []
    for dv in RAY_DIRS:
        v = (_V(dv[0], dv[1], dv[2])).normalized()
        keys.append((round(v.x, 3), round(v.y, 3), round(v.z, 3)))
    hits = {keys[0]: 1, keys[1]: 1, keys[2]: 2}
    return [_Tree(hits, 0.01), _Tree(hits, 0.03)]


def _run(fn):
    fm = types.ModuleType("mathutils"); fm.Vector = _V
    fb = types.ModuleType("bvhtree"); fb.BVHTree = object
    fm.bvhtree = fb
    fbmesh = types.ModuleType("bmesh")
    saved = {k: sys.modules.get(k) for k in ("mathutils", "mathutils.bvhtree", "bmesh")}
    sys.modules["mathutils"] = fm
    sys.modules["mathutils.bvhtree"] = fb
    sys.modules["bmesh"] = fbmesh
    try:
        sys.modules.pop("core.bvh", None)
        return fn()
    finally:
        sys.modules.pop("core.bvh", None)
        for k, v in saved.items():
            if v is None: sys.modules.pop(k, None)
            else: sys.modules[k] = v


def test_ray_vote_and_depth():
    def check():
        from core.bvh import RAY_DIRS, ray_inside, inside_depth
        assert ray_inside(_make_trees(), (0.0, 0.0, 0.0), RAY_DIRS) is True
        # 单树最近距离；combine='max' 取最远腿，'min' 取最近面（pen_ruler 口径）
        assert inside_depth(_make_trees(), (0, 0, 0), RAY_DIRS, combine="max") == 0.03
        trees = _make_trees()
        assert inside_depth(trees, (0, 0, 0), RAY_DIRS, combine="min") == 0.01
        # 方向2 也改成奇数命中 → 3 票；若把方向0/1 改偶数只留 1 票 → 不过半
        from core.bvh import RAY_COVER, RAY_STEPS
        assert RAY_STEPS == 48 and RAY_COVER == 60.0
    _run(check)


CASES = [("多向射线投票/穿深", test_ray_vote_and_depth)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try: fn(); print("  OK " + name)
        except Exception as e: print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("bvh_ray 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
