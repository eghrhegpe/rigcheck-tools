"""test_skirt_pen_baseline.py — miko 裙穿透峰值回归钉子（真 Blender 子进程）

钉什么（baselines/skirt_pen_miko.json）：
    f26 峰值 23.525mm / 17 点；f60 静止 4.473mm / 0 点（摆腿口径）。
    这两条读数覆盖「几何核 + 名字覆盖 + 门槛」整条链：任何一处口径分叉，
    峰值会先漂。

怎么跑：
    python3 tests/test_skirt_pen_baseline.py
    资产在 _archive（不入 git）——找不到就 SKIP 并以 0 退出，不假绿；
    显式指定：RK_MIKO_BLEND=/path/to/card1_chain_skirt.blend
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # _rigcheck/
ROOT = HERE.parent
BASE = json.loads((HERE / "baselines" / "skirt_pen_miko.json").read_text(encoding="utf-8"))


def _blend():
    env = os.environ.get("RK_MIKO_BLEND")
    if env:
        return Path(env)
    p = ROOT / BASE["asset"]
    return p if p.is_file() else None


def _blender():
    sys.path.insert(0, str(HERE))
    try:
        import blender_path
        p = blender_path.try_find()
        if p:
            return str(p)
    except Exception:
        pass
    for c in ("/home/user/dev/_tools/blender-5.2.5-linux-x64/blender", "blender"):
        if c.startswith("/") and Path(c).is_file():
            return c
        if not c.startswith("/"):
            return c
    return None


class PenBaseline(unittest.TestCase):
    def test_miko_peak(self):
        blend = _blend()
        if blend is None:
            self.skipTest("资产不在本机（_archive 不入 git）：%s" % BASE["asset"])
        bl = _blender()
        self.assertTrue(bl, "找不到 Blender 可执行")
        with tempfile.TemporaryDirectory() as td:
            cmd = [bl, "-b", str(blend), "--factory-startup",
                   "-P", str(HERE / "skirt" / "skirt_pose_frames.py"), "--",
                   "bl_" + str(os.getpid()), "THRESH=10.0",
                   "--objs", ",".join(BASE["names"]["skirt_objects"]),
                   "--legs", ",".join(BASE["names"]["leg_objects"]),
                   "--legbones", ",".join(BASE["names"]["leg_bones"])]
            r = subprocess.run(cmd, cwd=td, capture_output=True, text=True, timeout=900)
            rows_p = Path(td) / ("dep_bl_%d.json" % os.getpid())
            self.assertTrue(rows_p.is_file(), "没产出 dep json：rc=%d\n%s" % (
                r.returncode, (r.stdout or "")[-400:] + (r.stderr or "")[-400:]))
            rows = json.loads(rows_p.read_text())
        peak = max(rows, key=lambda x: x["depth"])
        tol = float(BASE["peak_tolerance_mm"])
        self.assertEqual(peak["f"], BASE["peak"]["f"], "峰值帧漂了：%s vs %s" % (peak, BASE["peak"]))
        self.assertLessEqual(abs(peak["depth"] - BASE["peak"]["depth_mm"]), tol,
                             "峰值深度漂了：%.3f vs %.3f±%.2f" % (
                                 peak["depth"], BASE["peak"]["depth_mm"], tol))
        self.assertEqual(peak["n"], BASE["peak"]["over_thresh_points"],
                         "峰值帧超阈点数漂了：%s" % peak)
        rest = [x for x in rows if x["f"] == BASE["rest"]["f"]][0]
        self.assertLessEqual(abs(rest["depth"] - BASE["rest"]["depth_mm"]), tol, "静止读数漂了：%s" % rest)


if __name__ == "__main__":
    unittest.main(verbosity=2)
