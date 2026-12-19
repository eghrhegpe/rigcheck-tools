"""test_facing_tripo.py — facing.py 对 Tripo 口径骨名 / 无趾骨件的回归

背景（2026-12-11）：莲这件（Tripo 导出）骨名是 `L_ToeBase` / `L_Foot`，v19 重绑件只有
`DEF-foot.L` 没有趾骨。两种都被 facing 直接 refused → 「朝向判不出」，于是手搓摆骨时
把世界 X 轴当成前后轴，抬腿变成了侧抬（用户当场看出「腿出错方向」）。

本测试钉住两件事：
  1. `toebase` / `l_foot` 两个模式在名字表里命中（纯字符串，不需要 bpy）；
  2. 两件真 blend 上 `detect_facing` 必须 ok 且有 facing_vec（需要 Blender 子进程）。

用法：python3 _rigcheck/test_facing_tripo.py     （无 Blender 时只跑第 1 组）
"""
import json
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(HERE)
SRC = os.path.join(HERE, "tools/geometry/facing.py")

REAL_BLENDS = [
    "/home/user/Doubao/chats/38459753770237186/v5/lian_v19_skirt.blend",
    "/home/user/Doubao/chats/38459387452649218/lian_tpose/ship_faithful/LIN_rigged_spring.blend",
]


def _pats(name):
    m = re.search(name + r"\s*=\s*\(([^)]*)\)", open(SRC, encoding="utf-8").read())
    return re.findall(r'"([^"]+)"', m.group(1))


class TestPatterns(unittest.TestCase):
    def test_tripo_names_hit_patterns(self):
        toe, foot = _pats("TOE_PATS"), _pats("FOOT_PATS")
        for bone, pats in (("l_toebase", toe), ("r_toebase", toe), ("l_foot", foot), ("r_foot", foot)):
            self.assertTrue(any(p in bone for p in pats), "%s 没有模式命中" % bone)

    def test_def_names_still_hit(self):
        toe, foot = _pats("TOE_PATS"), _pats("FOOT_PATS")
        self.assertTrue(any(p in "def-toe.l" for p in toe))
        self.assertTrue(any(p in "def-foot.l" for p in foot))


@unittest.skipUnless(os.path.exists(REAL_BLENDS[0]), "真 blend 不在本机")
class TestRealRigs(unittest.TestCase):
    def test_facing_resolves(self):
        for b in REAL_BLENDS:
            if not os.path.exists(b):
                continue
            out = subprocess.run([sys.executable, SRC, b, "--json"], capture_output=True, text=True,
                                 env={**os.environ, "PYTHONPATH": HERE})
            data = json.loads([l for l in out.stdout.splitlines() if l.startswith("{")][-1])
            self.assertTrue(data.get("ok"), "%s: %s" % (os.path.basename(b), data.get("reason")))
            self.assertIn(data["facing"], ("+X", "-X", "+Y", "-Y"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
