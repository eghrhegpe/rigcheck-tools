#!/usr/bin/env python3
"""defect_inv 判据自检（2026-12-08）。

两条底线：
  ① 干净闭合体必须 render/print 双 PASS——判词不能把正常件也判负；
  ② 少一个面的开口盒必须 print FAIL、render PASS——两轴不能互相绑架。
"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from defect import defect_inv as D  # noqa: E402


def _write(mesh, name):
    import trimesh
    d = tempfile.mkdtemp()
    p = os.path.join(d, name)
    mesh.export(p)
    return p


class TestDefectInv(unittest.TestCase):
    def test_closed_box_passes_both(self):
        import trimesh
        p = _write(trimesh.creation.box(extents=(1.0, 1.0, 1.0)), "box.obj")
        r = D.measure(p, selfint=False)
        self.assertEqual(r["verdict"]["render"], "PASS")
        self.assertEqual(r["verdict"]["print"], "PASS")
        self.assertEqual(r["verdict"]["continuity"], "PASS", "小件不该撞碎片阈值")
        self.assertEqual(r["topology"]["flip_edges"], 0)

    def test_open_box_fails_print_not_render(self):
        import trimesh
        base = trimesh.creation.box(extents=(1.0, 1.0, 1.0))
        m = trimesh.Trimesh(vertices=base.vertices.copy(), faces=base.faces[:-2].copy(),
                            process=True)      # 去掉两个三角 → 开口
        p = _write(m, "open.obj")
        r = D.measure(p, selfint=False)
        self.assertEqual(r["verdict"]["render"], "PASS")   # 开口不影响渲染
        self.assertEqual(r["verdict"]["print"], "FAIL")
        self.assertGreater(r["topology"]["boundary_edges"], 0)

    def test_flip_detected(self):
        import trimesh
        base = trimesh.creation.box(extents=(1.0, 1.0, 1.0))
        f = base.faces.copy()
        f[0] = f[0][::-1]                       # 反一个面 → 绕向不一致
        m = trimesh.Trimesh(vertices=base.vertices.copy(), faces=f, process=True)
        p = _write(m, "flip.obj")
        r = D.measure(p, selfint=False)
        self.assertGreater(r["topology"]["flip_edges"], 0, "翻转面必须被数出来")
        self.assertEqual(r["verdict"]["render"], "FAIL")


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    sys.exit(0 if unittest.main(exit=False, verbosity=2).result.wasSuccessful() else 1)
