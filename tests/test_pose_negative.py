"""test_pose_negative.py — 负向用例：判据自己必须先抓得住「已知的坏」

为什么要有（2026-12-11，用户原话「要人工审核还是太吃力了」）：
  这一轮 6 个错误结论里，没有一个是被机器拦住的，全是用户三次质疑挖出来的。
  根因不是没有判据，而是**判据没被证明过能红**：一个永远返回 PASS 的检查，看起来和好检查一样。

三个负向用例，每个都故意做坏一件小事，要求判据必须 FAIL：
  1. **轴错**：绕世界 X 转 45°（= 侧抬），方向不变量必须判它「不朝前」；
  2. **碰撞体过粗**：头球 0.05 → 0.12（发根距离 65–75mm），物理静止必须判发 FAIL；
  3. **基准漂移**：把基准读数乘 1.5，对账必须报漂移。

用法：python3 _rigcheck/test_pose_negative.py      （需要 blender）
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import registry
from infrastructure.registry import blender_path
BLENDER = blender_path.find()
GOOD = "/home/user/Doubao/chats/38459387452649218/lian_tpose/ship_faithful/LIN_rigged_spring.blend"
GOLDEN = os.path.join(HERE, "fixtures", "pose", "golden_lian.json")

WRONG_AXIS = r'''
import bpy, sys, math
from mathutils import Matrix, Vector
sys.path.insert(0, r"__HERE__")
from tools.geometry import facing as F
arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]
th = [b for b in arm.pose.bones if 'thigh' in b.name.lower() and not 'twist' in b.name.lower()
      and ('.L' in b.name or b.name.startswith('L_'))][0]
for pb in arm.pose.bones:
    pb.rotation_mode = 'QUATERNION'; pb.rotation_quaternion = (1, 0, 0, 0)
MW = arm.matrix_world.copy(); hw = MW @ th.head.copy()
M = MW @ th.matrix.copy()
R = Matrix.Rotation(math.radians(-45), 4, 'X')          # 故意绕世界 X
th.matrix = MW.inverted() @ (Matrix.Translation(hw) @ R @ Matrix.Translation(-hw) @ M)
bpy.context.view_layer.update()
fi = F.detect_facing(arm); front = Vector((fi["facing_vec"][0], fi["facing_vec"][1], 0.0))
lat = Vector((0, 0, 1)).cross(front)
calf = [b for b in arm.pose.bones if ('calf' in b.name.lower() or 'shin' in b.name.lower())
        and not 'twist' in b.name.lower() and ('.L' in b.name or b.name.startswith('L_'))][0]
d = (MW @ calf.head.copy()) - hw
print("WRONGAXIS forward=%.1f lateral=%.1f" % (d.dot(front) * 1000, d.dot(lat) * 1000))
'''.replace("__HERE__", HERE)

FAT_COLL = r'''
import bpy, addon_utils, sys
addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
bpy.ops.wm.open_mainfile(filepath=sys.argv[sys.argv.index("--") + 1])
arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]
sb = arm.data.vrm_addon_extension.spring_bone1
head = [c for c in sb.colliders if c.name == "coll_head"][0]
head.shape.sphere.radius = 0.12          # 0.05 → 0.12：大于发根到 Head 的距离
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[sys.argv.index("--") + 2])
print("MUTATED coll_head r=0.12")
'''


def sh(args):
    return subprocess.run(args, capture_output=True, text=True)


@unittest.skipUnless(os.path.exists(BLENDER) and os.path.exists(GOOD), "缺 blender 或样件")
class TestNegative(unittest.TestCase):
    def test_wrong_axis_is_caught(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "wa.py")
            open(p, "w", encoding="utf-8").write(WRONG_AXIS)
            r = sh([BLENDER, "-b", "--python-exit-code", "1", GOOD, "-P", p])
            line = [l for l in r.stdout.splitlines() if l.startswith("WRONGAXIS")]
            self.assertTrue(line, r.stdout[-800:] + r.stderr[-400:])
            fwd, lat = [float(x.split("=")[1]) for x in line[-1].split()[1:]]
            # 绕世界 X 在这件（facing +X）上是侧抬：前后分量≈0、侧向分量很大
            self.assertLess(abs(fwd), 30.0, "绕世界 X 不该有大的前后分量: %.1f" % fwd)
            self.assertGreater(abs(lat), 80.0, "绕世界 X 应产生明显侧向位移: %.1f" % lat)

    def test_fat_collider_breaks_static(self):
        with tempfile.TemporaryDirectory() as d:
            mut = os.path.join(d, "fat.py")
            bad = os.path.join(d, "bad.blend")
            open(mut, "w", encoding="utf-8").write(FAT_COLL)
            r = sh([BLENDER, "-b", "--python-exit-code", "1", "-P", mut, "--", GOOD, bad])
            self.assertTrue(os.path.exists(bad), r.stdout[-600:] + r.stderr[-400:])
            out = os.path.join(d, "out")
            r2 = sh([BLENDER, "-b", "--python-exit-code", "1", bad, "-P", str(registry.find_script(HERE, "pose_canonical.py")),
                     "--", "--spring", "--only", "rest", "--out", out])
            self.assertEqual(r2.returncode, 1, "加粗碰撞体后静止检查必须 FAIL\n" + r2.stdout[-800:])
            self.assertIn("FAIL", r2.stdout)

    def test_golden_drift_is_caught(self):
        self.assertTrue(os.path.exists(GOLDEN), "缺基准文件 %s" % GOLDEN)
        with tempfile.TemporaryDirectory() as d:
            g = json.load(open(GOLDEN, encoding="utf-8"))
            name = next(iter(g["poses"]))
            key = next(iter(g["poses"][name]))
            g["poses"][name][key] = g["poses"][name][key] * 1.5
            gp = os.path.join(d, "golden.json")
            json.dump(g, open(gp, "w", encoding="utf-8"), ensure_ascii=False)
            r = sh([BLENDER, "-b", "--python-exit-code", "1", GOOD, "-P", str(registry.find_script(HERE, "pose_canonical.py")),
                    "--", "--only", name, "--golden", gp])
            self.assertEqual(r.returncode, 1, "基准对不上必须 FAIL\n" + r.stdout[-800:])
            self.assertIn("漂移", r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
