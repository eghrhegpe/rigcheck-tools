"""test_pose_canonical.py — 通用动作库的方向不变量回归（莲，Tripo 口径 + v19 重绑口径）

钉住三件事：
 1. 髋屈曲 45° 必须让膝盖朝 front 走约 L·sin45（L=股骨长），反向会立刻失败；
 2. 后踢 −45° 必须读到负值（负向用例，防止「符号翻车也能过」）；
 3. 屈膝 90° 必须让脚踝朝后（ankle_backward 为负）。
本质是防止再次出现 2026-12-11 那次「绕错轴，侧抬当成了前抬」。

用法：python3 _rigcheck/test_pose_canonical.py
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import registry
from infrastructure.registry import blender_path
BLENDER = blender_path.find()
BLENDS = [
    "/home/user/Doubao/chats/38459387452649218/lian_tpose/ship_faithful/LIN_rigged_spring.blend",
    "/home/user/Doubao/chats/38459753770237186/v5/lian_v19_skirt.blend",
]


def run(blend, only, out):
    cmd = [BLENDER, "-b", "--python-exit-code", "1", blend, "-P", str(registry.find_script(HERE, "pose_canonical.py")),
           "--", "--only", only, "--out", out]
    r = subprocess.run(cmd, capture_output=True, text=True)
    path = os.path.join(out, "pose_canonical.json")
    doc = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else None
    return r.returncode, doc, r.stdout + r.stderr


@unittest.skipUnless(os.path.exists(BLENDER), "本机没有 blender")
class TestDirections(unittest.TestCase):
    def test_forward_and_back_and_knee(self):
        for blend in BLENDS:
            if not os.path.exists(blend):
                continue
            with tempfile.TemporaryDirectory() as d:
                rc, doc, log = run(blend, "hipflex.L.30,hipflex.L.45,backkick.L.45,kneeflex.L.90", d)
                self.assertIsNotNone(doc, log[-800:])
                self.assertEqual(rc, 0, log[-800:])
                by = {p["name"]: p for p in doc["poses"]}
                f30 = by["hipflex.L.30"]["checks"][0]["mm"]
                f45 = by["hipflex.L.45"]["checks"][0]["mm"]
                back = by["backkick.L.45"]["checks"][0]["mm"]
                knee = by["kneeflex.L.90"]["checks"][0]["mm"]
                self.assertGreater(f30, 0, "%s 前抬 30° 读数应为正" % blend)
                self.assertGreater(f45, f30 * 1.3, "45° 必须明显大于 30°（角度没生效？）")
                self.assertLess(back, 0, "后踢必须为负——符号翻车时这里必须炸")
                self.assertLess(knee, 0, "屈膝 90° 脚踝必须朝后")


if __name__ == "__main__":
    unittest.main(verbosity=2)
