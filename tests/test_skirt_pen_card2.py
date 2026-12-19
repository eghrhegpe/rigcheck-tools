"""test_skirt_pen_card2.py — 第二资产（card2）穿透证据回归钉子（真 Blender 子进程）

钉什么（baselines/skirt_pen_card2.json）：
    rest(f1) 10.632mm / 2 点；peak 17.972mm@f34 / 15 点；Δ 7.340mm。
    与 miko 基线（23.525/4.473）并列跑，用来证明「同骨架体系、不同几何」下
    读数确实不同——不是脚本漂了，是资产不同。

失败语义（A1 明确要求，不许把缺件变成通过）：
    资产不存在        → SKIP（打印原因，退出码 0，只代表「没测」）
    Blender 找不到    → SKIP（缺环境不是判据红）
    资产存在但 sha256 与基线记录不符 → FAIL（同路径换件 —— 基线不能继续宣称覆盖它）
    测量跑不起来/无输出/rc≠0 → FAIL
    读数漂出 ±0.15mm 或帧号漂   → FAIL

怎么跑：
    python3 tests/test_skirt_pen_card2.py
    显式指定资产：RK_MIKO_CARD2_BLEND=/path/to/card2_chain_skirt.blend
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
BASE = json.loads((HERE / "baselines" / "skirt_pen_card2.json").read_text(encoding="utf-8"))
TOL = float(BASE["tolerance_mm"])


def _blend():
    env = os.environ.get("RK_MIKO_CARD2_BLEND")
    if env:
        return Path(env)
    p = ROOT / BASE["asset"]
    return p if p.is_file() else None


def _blender():
    # 路径唯一来源是 blender_path.py（toollint/blender-path 规则）；找不到就 SKIP
    sys.path.insert(0, str(HERE))
    from infrastructure.registry import blender_path
    return blender_path.try_find()


def _sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Card2PenEvidence(unittest.TestCase):
    def test_pen_gate_record(self):
        """card2 必须在标定域里、且判据返回 UNVERIFIED（证据冻结 ≠ 判据通过）。"""
        sys.path.insert(0, str(HERE / "skirt"))
        import skirt_thresholds as TH
        g = TH.pen_gate()
        self.assertIn(BASE["asset_id"], g.calibrated_for)
        rec = g.asset(BASE["asset_id"])
        self.assertEqual(rec.rest_ref_mm, BASE["rest_ref"]["depth_mm"])
        self.assertEqual(rec.peak_mm, BASE["peak"]["depth_mm"])
        self.assertEqual(rec.asset_sha256, BASE["asset_fingerprint"]["sha256"])
        self.assertEqual(rec.status, "evidence_frozen_only")
        j = g.judge(BASE["asset_id"])
        self.assertEqual(j["overall"], "UNVERIFIED",
                         "阈值未标定时不许给出 PASS/FAIL：%s" % j)
        self.assertEqual(g.coverage(), {"assets": 2, "calibrated": 1, "skeletons": 1},
                         "覆盖率口径变了：%s" % g.coverage())

    def test_fingerprint(self):
        blend = _blend()
        if blend is None:
            self.skipTest("资产不在本机（_archive 不入 git）：%s" % BASE["asset"])
        want = BASE["asset_fingerprint"]["sha256"]
        got = _sha256(blend)
        self.assertEqual(got, want,
                         "资产指纹不符：基线记录的几何已被替换（%s… vs %s…）。"
                         "要重新标定就必须新建记录，不许沿用旧基线。" % (got[:12], want[:12]))

    def test_rest_and_peak(self):
        blend = _blend()
        if blend is None:
            self.skipTest("资产不在本机（_archive 不入 git）：%s" % BASE["asset"])
        bl = _blender()
        if not bl:
            self.skipTest("blender_path.try_find() 没找到 Blender")
        names = BASE["invocation"]
        objs = names[names.index("--objs") + 1]
        legs = names[names.index("--legs") + 1]
        legbones = names[names.index("--legbones") + 1]
        with tempfile.TemporaryDirectory() as td:
            cmd = [bl, "-b", str(blend), "--factory-startup",
                   "-P", str(HERE / "skirt" / "skirt_pose_frames.py"), "--",
                   "card2_%d" % os.getpid(), "THRESH=%.1f" % BASE["measurement_params"]["thresh_mm"],
                   "--objs", objs, "--legs", legs, "--legbones", legbones]
            r = subprocess.run(cmd, cwd=td, capture_output=True, text=True, timeout=900)
            rows_p = Path(td) / ("dep_card2_%d.json" % os.getpid())
            self.assertTrue(rows_p.is_file(),
                            "测量没有产出 dep json（rc=%d）：%s" % (
                                r.returncode,
                                ((r.stdout or "")[-400:] + (r.stderr or "")[-400:])))
            rows = json.loads(rows_p.read_text(encoding="utf-8"))
            self.assertEqual(len(rows), BASE["measurement_params"]["frames_sampled"],
                             "采样帧数变了：%d" % len(rows))

        peak = max(rows, key=lambda x: x["depth"])
        rest = [x for x in rows if x["f"] == BASE["rest_ref"]["f"]][0]
        self.assertEqual(peak["f"], BASE["peak"]["f"], "峰值帧漂了：%s vs %s" % (peak, BASE["peak"]))
        self.assertLessEqual(abs(peak["depth"] - BASE["peak"]["depth_mm"]), TOL,
                             "峰值深度漂了：%.3f vs %.3f±%.2f" % (
                                 peak["depth"], BASE["peak"]["depth_mm"], TOL))
        self.assertEqual(peak["n"], BASE["peak"]["over_thresh_points"],
                         "峰值帧超阈点数漂了：%s" % peak)
        self.assertLessEqual(abs(rest["depth"] - BASE["rest_ref"]["depth_mm"]), TOL,
                             "静止读数漂了：%s vs %s" % (rest, BASE["rest_ref"]))
        # Δ 只是派生量：两条读数都对，Δ 自然对；仍显式断言一次，防止有人改基线里的 delta 而不改读数
        self.assertLessEqual(abs((peak["depth"] - rest["depth"]) - BASE["delta_mm"]), 2 * TOL,
                             "Δ 与基线不符：%.3f vs %.3f" % (peak["depth"] - rest["depth"], BASE["delta_mm"]))
        # 非单调事实：全段最小值不在 f1，防止有人误把最小值当 rest
        low = min(rows, key=lambda x: x["depth"])
        self.assertNotEqual(low["f"], BASE["rest_ref"]["f"],
                            "全段最小值出现在 rest 帧，与基线记录的非单调现象矛盾：%s" % low)


if __name__ == "__main__":
    unittest.main(verbosity=2)
