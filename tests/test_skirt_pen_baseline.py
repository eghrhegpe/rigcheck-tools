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
import hashlib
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
    # 路径唯一来源是 blender_path.py（toollint/blender-path 规则）；找不到就 SKIP
    sys.path.insert(0, str(HERE))
    from infrastructure.registry import blender_path
    return blender_path.try_find()


class PenBaseline(unittest.TestCase):
    def test_fingerprint(self):
        blend = _blend()
        if blend is None:
            self.skipTest("资产不在本机（_archive 不入 git）：%s" % BASE["asset"])
        want = BASE["asset_fingerprint"]["sha256"]
        h = hashlib.sha256()
        with open(blend, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        got = h.hexdigest()
        self.assertEqual(got, want, "资产指纹不符：同路径换件后基线不能继续宣称覆盖（%s… vs %s…）"
                         % (got[:12], want[:12]))

    def test_miko_peak(self):
        blend = _blend()
        if blend is None:
            self.skipTest("资产不在本机（_archive 不入 git）：%s" % BASE["asset"])
        bl = _blender()
        if not bl:
            self.skipTest("blender_path.try_find() 没找到 Blender")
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
        tol = float(BASE["tolerance_mm"])
        self.assertEqual(peak["f"], BASE["peak"]["f"], "峰值帧漂了：%s vs %s" % (peak, BASE["peak"]))
        self.assertLessEqual(abs(peak["depth"] - BASE["peak"]["depth_mm"]), tol,
                             "峰值深度漂了：%.3f vs %.3f±%.2f" % (
                                 peak["depth"], BASE["peak"]["depth_mm"], tol))
        self.assertEqual(peak["n"], BASE["peak"]["over_thresh_points"],
                         "峰值帧超阈点数漂了：%s" % peak)
        rest = [x for x in rows if x["f"] == BASE["rest_ref"]["f"]][0]
        self.assertLessEqual(abs(rest["depth"] - BASE["rest_ref"]["depth_mm"]), tol, "静止读数漂了：%s" % rest)


if __name__ == "__main__":
    unittest.main(verbosity=2)
