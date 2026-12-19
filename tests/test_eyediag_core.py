# AI生成
"""test_eyediag_core.py — eyediag 判据的注入矩阵（纯 stdlib，不开 Blender）。

测试方式（"构造"的部分）：不依赖真资产，也不靠"跑一遍看看"——
把 `readings` 当输入契约，用手工构造的读数逐条模拟缺陷，断言**恰好**该出现的码与
**不该**出现的码。这样判据改动会在秒级被拦住，而不是等下一次开场景 35s 才发现。

覆盖的注入面：
  1. 正常件（只剩 INFO）
  2. 骨没驱动（move_px ≈ 0）→ BONE_CHANNEL_DEAD，且不再叠 BONE_TRANSLATE_LOCKED
  3. 骨转得动推不动（shift ≈ 0）→ BONE_TRANSLATE_LOCKED
  4. 行程不够（gap_max + shift < 0.3mm）→ TRAVEL_SHORT
  5. 没件 / 没骨
  6. 阈值边界（正好 0.5 不算死）
  7. schema 校验（缺字段 / px 非二元组）
  8. 凸包（<=2 点原样、4 点去内点）
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import rigcheck_util  # noqa: E402
rigcheck_util.ensure_utf8_stdio()
from eye import eye_diag_core as core  # noqa: E402


def _reading(part="eyelid_L", bone="eye.L", move_px=29.0, shift=4.5,
             gap_max=-1.6, connected=False, **kw):
    r = {
        "part": part, "bone": bone, "faces": 43, "verts": 35,
        "gap_min": -2.5, "gap_max": gap_max, "gap_mean": -1.98,
        "bone_move_mm": 6.53, "bone_move_px": move_px,
        "shift_mm": shift, "connected": connected,
        "pts": [{"gap_mm": -2.0, "px": [10.0, 20.0]}],
    }
    r.update(kw)
    return r


def _codes(cls):
    return [c["code"] for c in cls["codes"]]


def _fails(cls):
    return [c["code"] for c in cls["codes"] if c["level"] == "FAIL"]


class TestClassify(unittest.TestCase):

    def test_normal_part_only_info(self):
        cls = core.classify([_reading()], 20.0, 4.5)
        self.assertTrue(cls["ok"])
        self.assertEqual(cls["verdict"], "EYEDIAG_OK")
        self.assertEqual(_fails(cls), [])
        self.assertIn("PART_BURIED_REST", _codes(cls))
        self.assertAlmostEqual(cls["emerge"]["eyelid_L"], 2.9, places=2)

    def test_dead_bone_not_double_reported(self):
        """骨完全没驱动时只报 DEAD，不要再叠一条 TRANSLATE_LOCKED（否则读数互相掩盖）。"""
        cls = core.classify([_reading(move_px=0.0, shift=0.0)], 20.0, 4.5)
        self.assertFalse(cls["ok"])
        self.assertEqual(_fails(cls), ["BONE_CHANNEL_DEAD"])
        self.assertNotIn("BONE_TRANSLATE_LOCKED", _codes(cls))

    def test_translate_locked(self):
        cls = core.classify([_reading(move_px=29.0, shift=0.0)], 20.0, 4.5)
        self.assertEqual(_fails(cls), ["BONE_TRANSLATE_LOCKED"])

    def test_travel_short(self):
        # 静止 max -0.6，行程 0.5 → 净 -0.1 < 0.3
        cls = core.classify([_reading(gap_max=-0.6, shift=0.6)], 20.0, 4.5)
        self.assertIn("TRAVEL_SHORT", _fails(cls))
        self.assertAlmostEqual(cls["emerge"]["eyelid_L"], 0.0, places=2)

    def test_travel_enough(self):
        cls = core.classify([_reading(gap_max=-1.51, shift=4.5)], 20.0, 4.5)
        self.assertTrue(cls["ok"])
        self.assertAlmostEqual(cls["emerge"]["eyelid_L"], 2.99, places=2)

    def test_no_parts(self):
        cls = core.classify([], 20.0, 4.5)
        self.assertFalse(cls["ok"])
        self.assertEqual(_fails(cls), ["EYE_PARTS_NONE"])

    def test_bone_unresolved(self):
        cls = core.classify([_reading(bone=None, move_px=None)], 20.0, 4.5)
        self.assertIn("BONE_UNRESOLVED", _codes(cls))
        self.assertEqual(_fails(cls), [], "没骨是 WARN，不该把整件判 FAIL")
        self.assertNotIn("TRAVEL_SHORT", _codes(cls), "没骨时不该叠行程码")

    def test_threshold_boundary(self):
        # 正好压线 0.5px / 0.5mm：按 >= 口径不算缺陷
        cls = core.classify([_reading(move_px=core.MIN_MOVE_PX, shift=core.MIN_SHIFT_MM,
                                      gap_max=0.4)], 20.0, 4.5)
        self.assertEqual(_fails(cls), [])

    def test_shift_from_payload_overrides_cfg(self):
        """落盘读数里的 shift_mm 优先于命令行 cfg（回放旧读数时口径不被覆盖）。"""
        cls = core.classify([_reading(shift=None)], 20.0, 4.5)
        self.assertTrue(cls["ok"])
        self.assertAlmostEqual(cls["emerge"]["eyelid_L"], 2.9, places=2)


class TestKnownAnswer(unittest.TestCase):
    """防幻觉的底线：几何有解析解时，工具必须给出解析答案。

    这些用例不碰 Blender、不碰资产——平面 + 已知偏移就是标准答案。
    只要符号/缩放/单位写错一处，这里立刻红。
    """

    def test_plane_exact(self):
        # 平面 y=0，点在 y=-0.002，法线 +Y → -2.0mm（精确，不是"约等于"）
        self.assertAlmostEqual(core.signed_depth_mm((0, -0.002, 0), (0, 0, 0), (0, 1, 0)),
                               -2.0, places=6)

    def test_plane_outside(self):
        self.assertAlmostEqual(core.signed_depth_mm((0, 0.0015, 0), (0, 0, 0), (0, 1, 0)),
                               1.5, places=6)

    def test_normal_flip_flips_sign(self):
        q, hit = (0, -0.002, 0), (0, 0, 0)
        self.assertEqual(core.signed_depth_mm(q, hit, (0, 1, 0)),
                         -core.signed_depth_mm(q, hit, (0, -1, 0)))

    def test_translation_invariance(self):
        # 点和面同时平移，深度必须不变（单位/坐标口径没混）
        a = core.signed_depth_mm((0.1, -0.002, 0.7), (0.1, 0, 0.7), (0, 1, 0))
        b = core.signed_depth_mm((0, -0.002, 0), (0, 0, 0), (0, 1, 0))
        self.assertAlmostEqual(a, b, places=6)

    def test_unit_is_mm(self):
        # 1mm 偏移必须读 1.0，不能读 0.001（米/毫米混了就是这个量级）
        self.assertAlmostEqual(core.signed_depth_mm((0, -0.001, 0), (0, 0, 0), (0, 1, 0)),
                               -1.0, places=6)

    def test_method_disagreement_warns(self):
        r = _reading(ray_diff_max=1.6)
        cls = core.classify([r], 20.0, 4.5)
        self.assertIn("DEPTH_METHOD_DISAGREE", _codes(cls))

    def test_method_agreement_quiet(self):
        r = _reading(ray_diff_max=0.4)
        cls = core.classify([r], 20.0, 4.5)
        self.assertNotIn("DEPTH_METHOD_DISAGREE", _codes(cls))

    def test_onset_first_crossing(self):
        sweep = [{"offset_mm": -3.0, "cover": 0.0}, {"offset_mm": 0.0, "cover": 0.02},
                 {"offset_mm": 1.5, "cover": 0.08}, {"offset_mm": 3.0, "cover": 0.31}]
        self.assertEqual(core.onset_offset(sweep, 0.05), 1.5)

    def test_onset_out_of_order(self):
        sweep = [{"offset_mm": 3.0, "cover": 0.31}, {"offset_mm": 1.5, "cover": 0.08}]
        self.assertEqual(core.onset_offset(sweep, 0.05), 1.5)

    def test_onset_none(self):
        sweep = [{"offset_mm": 6.0, "cover": 0.01}]
        self.assertIsNone(core.onset_offset(sweep, 0.05))

    def test_sweep_no_onset_is_fail(self):
        r = _reading(sweep=[{"offset_mm": 0.0, "cover": 0.0}, {"offset_mm": 6.0, "cover": 0.01}])
        cls = core.classify([r], 20.0, 4.5)
        self.assertIn("SWEEP_NO_ONSET", _fails(cls))

    def test_low_reliability_warns(self):
        cls = core.classify([_reading(reliable_pct=0.35)], 20.0, 4.5)
        self.assertIn("DEPTH_LOW_RELIABILITY", _codes(cls))

    def test_reliability_quiet_when_high(self):
        cls = core.classify([_reading(reliable_pct=0.95)], 20.0, 4.5)
        self.assertNotIn("DEPTH_LOW_RELIABILITY", _codes(cls))

    def test_depth_unavailable_is_fail(self):
        r = _reading(gap_min=None, gap_max=None, gap_mean=None)
        cls = core.classify([r], 20.0, 4.5)
        self.assertEqual(_fails(cls), ["DEPTH_UNAVAILABLE"])


class TestSchema(unittest.TestCase):

    def _payload(self):
        return {
            "rev": "t", "ok": True, "verdict": "EYEDIAG_OK", "codes": [],
            "stats": {"head": "h", "armature": "a", "parts": 1, "pose_deg": 20.0,
                      "cam": {"ortho": 0.28, "res": [900, 700], "z": 0.895}},
            "readings": [_reading()],
        }

    def test_good_payload(self):
        self.assertEqual(core.validate(self._payload()), [])

    def test_missing_top_key(self):
        p = self._payload()
        p.pop("verdict")
        self.assertIn("缺字段 verdict", core.validate(p))

    def test_bad_px(self):
        p = self._payload()
        p["readings"][0]["pts"][0]["px"] = [1.0]
        self.assertTrue(any("px 不是二元组" in x for x in core.validate(p)))

    def test_real_readout_if_present(self):
        """有落盘读数就顺带验 schema；没有就跳过（不硬依赖某资产）。"""
        import os
        path = os.environ.get("EYEDIAG_JSON", "")
        if not path or not Path(path).is_file():
            self.skipTest("没有 EYEDIAG_JSON，跳过真实读数 schema 校验")
        bad = core.validate(json.loads(Path(path).read_text(encoding="utf-8")))
        self.assertEqual(bad, [])


class TestCoverAndHit(unittest.TestCase):
    """P0 追加：覆盖量与"谁在挡"的纯函数（先红后绿，用来钉口径而不是钉实现）。"""

    def test_cover_zero_hull(self):
        self.assertEqual(core.cover_ratio(10, 0), 0.0)

    def test_cover_clamped(self):
        self.assertEqual(core.cover_ratio(50, 40), 1.0)
        self.assertEqual(core.cover_ratio(10, 40), 0.25)

    def test_dominant_hit_share(self):
        d = core.dominant_hit({"head": 30, "hair_long_L": 60, "eye.L": 10})
        self.assertEqual(list(d)[0], "hair_long_L")
        self.assertAlmostEqual(d["hair_long_L"], 0.6, places=3)
        self.assertEqual(len(d), 3)

    def test_dominant_hit_empty(self):
        self.assertEqual(core.dominant_hit({}), {})


class TestHull(unittest.TestCase):

    def test_two_points_passthrough(self):
        self.assertEqual(core.hull2d([[1, 1], [2, 2]]), [(1.0, 1.0), (2.0, 2.0)])

    def test_drop_interior_point(self):
        self.assertEqual(len(core.hull2d([[0, 0], [10, 0], [0, 10], [5, 5]])), 3)

    def test_collinear(self):
        h = core.hull2d([[0, 0], [1, 1], [2, 2]])
        self.assertEqual(h[0], (0.0, 0.0))
        self.assertEqual(h[-1], (2.0, 2.0))


if __name__ == "__main__":
    unittest.main(verbosity=2)   # 失败时 unittest 自身退出码 1（toollint test-exit）
