"""repose 的骨架拉直与角度对齐：合成两臂骨架，不碰真实资产。"""
try:  # bpy 是 Blender 侧运行时：干净 runner / 本机没装时 discover 记 SKIP（真跑见 ci.yml bpy-bind）
    import bpy  # noqa: F401
except ImportError:  # pragma: no cover
    import unittest as _u
    raise _u.SkipTest("缺 bpy：本机没有 Blender 侧运行时（见 bpy_tests.txt）")

import math
import unittest

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import bpy
from mathutils import Vector

from bind import bind_repose as repose  # 收集阶段绑定：别的测试会清 sys.modules，运行期再 import 会丢 mathutils


def _arm():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ad = bpy.data.armatures.new("A")
    ob = bpy.data.objects.new("A", ad)
    bpy.context.scene.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    ebs = ad.edit_bones
    for side, sgn in (("L", 1.0), ("R", -1.0)):
        up = ebs.new(f"DEF-upper_arm.{side}")
        up.head = (sgn * 0.02, 0, 1.0)
        up.tail = (sgn * 0.05, 0, 1.0)
        fa = ebs.new(f"DEF-forearm.{side}")
        fa.head = up.tail
        fa.tail = (sgn * 0.19, 0, 0.92)          # 肘弯 ~40°
        fa.parent = up
        hd = ebs.new(f"DEF-hand.{side}")
        hd.head = fa.tail
        hd.tail = (sgn * 0.25, 0, 0.83)          # 腕再折一笔
        hd.parent = fa
    bpy.ops.object.mode_set(mode="OBJECT")
    return ob


class StraightenTest(unittest.TestCase):
    def setUp(self):
        self.arm = _arm()

    def tearDown(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def _angles(self, side):
        sgn = 1.0 if side == "L" else -1.0
        b = self.arm.data.bones
        up, fa, hd = (b[f"DEF-{n}.{side}"] for n in ("upper_arm", "forearm", "hand"))
        d1 = (up.tail_local - up.head_local).normalized()
        d2 = (fa.tail_local - fa.head_local).normalized()
        d3 = (hd.tail_local - hd.head_local).normalized()
        return (math.degrees(d1.angle(Vector((sgn, 0, 0)))),
                math.degrees(d1.angle(d2)), math.degrees(d2.angle(d3)))

    def test_mirrored_side_does_not_double_angle(self):
        """镜像侧叉积反号：不加方向自检会把肘弯角翻倍。"""
        bpy.context.view_layer.objects.active = self.arm
        bpy.ops.object.mode_set(mode="EDIT")
        for side, sgn in (("L", 1.0), ("R", -1.0)):
            repose.straighten(self.arm.data.edit_bones, side, sgn)
        bpy.ops.object.mode_set(mode="OBJECT")
        for side in ("L", "R"):
            pitch, elbow, wrist = self._angles(side)
            self.assertLess(pitch, 0.5, f"{side} 上臂没抬平 {pitch:.1f}")
            self.assertLess(elbow, 0.5, f"{side} 肘没直 {elbow:.1f}")
            self.assertLess(wrist, 0.5, f"{side} 腕没直 {wrist:.1f}")

    def test_no_straighten_keeps_bent(self):
        for side in ("L", "R"):
            _, elbow, _ = self._angles(side)
            self.assertGreater(elbow, 20.0, f"{side} 初始就该是弯的")




class HashInvariantTest(unittest.TestCase):
    """A 类（skeleton-only）的全部卖点就是「网格与权重一字不动」，这条哈希是唯一硬证据。"""

    def setUp(self):
        from bind import bind_repose as repose
        self.rp = repose
        bpy.ops.wm.read_factory_settings(use_empty=True)
        me = bpy.data.meshes.new("M")
        me.from_pydata([(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)], [], [(0, 1, 2, 3)])
        self.ob = bpy.data.objects.new("Body", me)
        bpy.context.scene.collection.objects.link(self.ob)
        g = self.ob.vertex_groups.new(name="DEF-spine")
        g.add([0, 1], 1.0, "REPLACE")

    def test_hash_stable_under_unrelated_change(self):
        h, w = self.rp.mesh_hash([self.ob]), self.rp.weight_hash([self.ob])
        self.ob.location.x = 0.0  # 无操作
        self.assertEqual(self.rp.mesh_hash([self.ob]), h)
        self.assertEqual(self.rp.weight_hash([self.ob]), w)

    def test_hash_detects_mesh_edit(self):
        h = self.rp.mesh_hash([self.ob])
        self.ob.data.vertices[0].co.x = 0.001  # 1mm
        self.assertNotEqual(self.rp.mesh_hash([self.ob]), h, "1mm 位移必须被哈希抓到")

    def test_hash_detects_weight_edit(self):
        w = self.rp.weight_hash([self.ob])
        self.ob.vertex_groups[0].add([2], 0.5, "REPLACE")
        self.assertNotEqual(self.rp.weight_hash([self.ob]), w, "多一个权重顶点必须被哈希抓到")

    def test_tmesh_ratio_separates_t_from_posed(self):
        """T 姿（臂沿 ±X 展开）比值高，垂手比值低——阈值 0.30 的依据。"""
        me = bpy.data.meshes.new("T")
        verts = [(-0.4, 0, 0.0), (0.4, 0, 0.0), (-0.4, 0, 1.0), (0.4, 0, 1.0)]  # 高 1m，臂展 0.4
        me.from_pydata(verts, [], [(0, 1, 2), (1, 3, 2)])
        t = bpy.data.objects.new("T", me)
        bpy.context.scene.collection.objects.link(t)
        me2 = bpy.data.meshes.new("A")
        verts2 = [(-0.2, 0, 0.0), (0.2, 0, 0.0), (-0.2, 0, 1.0), (0.2, 0, 1.0)]  # 同高，半展 0.2
        me2.from_pydata(verts2, [], [(0, 1, 2), (1, 3, 2)])
        a = bpy.data.objects.new("A", me2)
        bpy.context.scene.collection.objects.link(a)
        self.assertGreater(self.rp.tmesh_ratio([t])[0], 0.30)
        self.assertLess(self.rp.tmesh_ratio([a])[0], 0.30)


class ShimTest(unittest.TestCase):
    #: shim 的 shebang 是 bpyenv 的解释器，它 `import bpy` —— 拿 sys.executable 起必然
    #: ModuleNotFoundError（系统 python 没 bpy；blender 内的 sys.executable 指向的
    #: 解释器也不带 bpy）。2026-12-11 实测：这条用例此前从没真跑过，跑起来当场红。
    BPY_PYTHON = (_os.environ.get("BPY_PYTHON")
                  or _os.path.expanduser("~/bpyenv/bin/python"))

    def test_exit_code_and_argv(self):
        import subprocess
        import tempfile
        from pathlib import Path
        if not self.BPY_PYTHON or not _os.path.exists(self.BPY_PYTHON):
            self.skipTest("没有带 bpy 的解释器；设 BPY_PYTHON 指向带 bpy 的 python")
        shim = Path(__file__).resolve().parent.parent / "blender_shim.py"
        with tempfile.TemporaryDirectory() as d:
            s = Path(d) / "s.py"
            s.write_text("import sys; print('ARGV', sys.argv)\n"
                         "raise SystemExit(7)\n", encoding="utf-8")
            r = subprocess.run([self.BPY_PYTHON, str(shim), "-b", "--python-exit-code", "2",
                                "--python", str(s), "--", "--foo", "1"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 7, r.stderr)
            self.assertIn("--foo", r.stdout)


if __name__ == "__main__":
    # 在 blender -b --python 下跑时 sys.argv 是**完整 blender argv**，
    # unittest.main() 会拿它去走 argparse → "unrecognized arguments" + rc=2，一个都不跑。
    # argv=[prog] 等价于「不解析命令行」，全量跑本文件所有 TestCase。
    unittest.main(argv=[_sys.argv[0]])
