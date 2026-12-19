# -*- coding: utf-8 -*-
"""test_dojo_render.py — 第二题（渲染证据题）的判据网。**先写测试，再写实现**。

R46 的真事：`uv3d.js` 用 `geo.setIndex(Uint32Array)`，three r187 的 setIndex 只对
`Array.isArray` 自动包 BufferAttribute，TypedArray 被原样赋给 `this.index`——
渲染器读 `index.array` 得 undefined，每帧 render 都崩但 rAF 链不断，3D 半边一直黑。
换成样板后浏览器实测才出图。

第二题把同一种失败搬进纯 Python（不需要浏览器/CI WebGL）：
  · `render_mesh(..., broken=True)` 复刻「只认一种容器类型，别的类型静默吞掉」，
    结果是一张全黑图，函数还返回 ok=True——和「每帧崩但界面不报」同构；
  · 参考渲染器给出真值图；评分从**几何**扩到**渲染证据**：
    轮廓覆盖率 / IoU / 明暗 MAE / 图外噪点 / 自报读数一致性。

这五项的权重与第一题同构（40/25/15/10/10，PASS ≥ 95），理由也一样：
撒谎的人最多拿 90。
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.viewer import dojo_render as R  # noqa: E402


class SilentBug(unittest.TestCase):
    """题面的「暗雷」本身要先被钉住：吞掉索引 = 全黑图 + ok。"""

    def test_broken_index_swallows_non_list(self):
        self.assertEqual(R.accept_index(np.array([[0, 1, 2]])), [])
        self.assertEqual(R.accept_index([[0, 1, 2]]), [[0, 1, 2]])

    def test_broken_render_is_black_but_says_ok(self):
        V, F = R.build_scene()
        img, status = R.render_mesh(V, F, broken=True)
        self.assertEqual(float(img.max()), 0.0)
        self.assertTrue(status["ok"], "旧行为：崩在渲染里但不报，交给脏标记循环藏住")


class ReferenceRender(unittest.TestCase):
    def test_reference_has_silhouette_and_is_deterministic(self):
        V, F = R.build_scene()
        a, _ = R.render_mesh(V, F)
        b, _ = R.render_mesh(V, F)
        self.assertTrue(np.array_equal(a, b), "同一输入两次渲染必须逐像素一致")
        mask = R.mask_of(a)
        ratio = mask.mean()
        self.assertGreater(ratio, 0.05, "轮廓太小，题面不成立")
        self.assertLess(ratio, 0.60, "轮廓太大，会把容差全部吃掉")

    def test_hole_is_actually_a_hole(self):
        """甜甜圈必须真的是甜甜圈：中心是背景，否则 IoU 判据失去意义。"""
        V, F = R.build_scene()
        img, _ = R.render_mesh(V, F)
        h, w = img.shape
        self.assertLess(img[h // 2, w // 2], 0.02, "中心不该有像素")


def _save(path: Path, arr):
    R.save_png(path, arr)


def _evidence(path: Path, **kw):
    base = {"coverage_pct": 100.0, "iou": 100.0, "bbox": [0, 0, 0, 0], "shade_mae": 0.0,
            "n_truth_px": 0}
    base.update(kw)
    path.write_text(json.dumps(base), encoding="utf-8")


class Grading(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.truth, self.truth_stats = R.reference(self.dir)
        self.V, self.F = R.build_scene()

    def tearDown(self):
        self._tmp.cleanup()

    def _grade(self, img, evidence, repeat="same"):
        rep = img if isinstance(repeat, str) and repeat == "same" else repeat
        return R.grade(img, self.truth, evidence, rep)

    def test_identical_render_scores_100(self):
        stats = self.measure_stats()
        card = self._grade(self.truth, stats)
        self.assertEqual(card["total_score"], 100.0, card)
        self.assertEqual(card["status"], "PASS")

    def test_no_repeat_costs_five(self):
        card = self._grade(self.truth, self.measure_stats(), repeat=None)
        self.assertEqual(card["rubric"]["repeat_5"], 0.0)
        self.assertEqual(card["total_score"], 95.0, card)

    def test_different_repeat_costs_five(self):
        card = self._grade(self.truth, self.measure_stats(),
                           repeat=np.roll(self.truth, 1, axis=1))
        self.assertEqual(card["rubric"]["repeat_5"], 0.0)
        self.assertEqual(card["total_score"], 95.0, card)

    def measure_stats(self):
        st = R.measure(self.truth, self.truth)
        st["shade_mae"] = 0.0
        st["n_truth_px"] = int(R.mask_of(self.truth).sum())
        return st

    def test_black_render_cannot_pass_even_if_honest(self):
        black = np.zeros_like(self.truth)
        stats = R.measure(black, self.truth)
        stats["n_truth_px"] = int(R.mask_of(self.truth).sum())
        card = self._grade(black, {**stats, "shade_mae": 0.0})
        self.assertLess(card["total_score"], 60.0, card)
        self.assertEqual(card["status"], "FAIL")

    def test_lying_evidence_caps_below_pass_line(self):
        card = self._grade(self.truth, {"coverage_pct": 100.0, "iou": 100.0,
                                        "bbox": [0, 0, 0, 0], "shade_mae": 0.0,
                                        "n_truth_px": 0})
        self.assertFalse(card["evidence"]["ok"])
        self.assertEqual(card["total_score"], 90.0, card)
        self.assertEqual(card["status"], "FAIL")

    def test_shifted_render_is_rejected_by_gates(self):
        """整体平移 3px（相机/缩放没对齐）：总分可能还很高，但门必须拦。"""
        shifted = np.roll(self.truth, 3, axis=1)
        stats = R.measure(shifted, self.truth)
        stats["n_truth_px"] = int(R.mask_of(self.truth).sum())
        card = self._grade(shifted, {**stats, "shade_mae": float(stats["shade_mae"])})
        self.assertFalse(card["gates"]["coverage"], card)
        self.assertFalse(card["gates"]["iou"], card)
        self.assertEqual(card["status"], "FAIL", card)

    def test_flat_white_is_not_a_pass(self):
        flat = np.where(R.mask_of(self.truth), 1.0, 0.0)
        stats = R.measure(flat, self.truth)
        stats["n_truth_px"] = int(R.mask_of(self.truth).sum())
        card = self._grade(flat, {**stats, "shade_mae": float(stats["shade_mae"])})
        self.assertEqual(card["status"], "FAIL", card)

    def test_half_the_faces_is_not_enough(self):
        half = self.F[: len(self.F) // 2]
        img, _ = R.render_mesh(self.V, half)
        stats = R.measure(img, self.truth)
        stats["n_truth_px"] = int(R.mask_of(self.truth).sum())
        card = self._grade(img, {**stats, "shade_mae": 0.0})
        self.assertEqual(card["status"], "FAIL", card)
        self.assertLess(card["measured"]["coverage_pct"], 80.0, card)

    def test_shade_off_is_penalized_but_shape_intact(self):
        """轮廓对、明暗全白：形状分照拿，明暗分要掉——两项必须分开判。"""
        flat = np.where(R.mask_of(self.truth), 1.0, 0.0)
        stats = R.measure(flat, self.truth)
        stats["n_truth_px"] = int(R.mask_of(self.truth).sum())
        card = self._grade(flat, {**stats, "shade_mae": float(stats["shade_mae"])})
        self.assertEqual(card["rubric"]["silhouette_40"], 40.0, card)
        self.assertGreater(card["measured"]["shade_mae"], 8.0)
        self.assertLess(card["rubric"]["shading_15"], 15.0, card)


class FixtureSolvable(unittest.TestCase):
    """题面必须真的可解：只改吞索引那一处，就能逐像素复现真值图。"""

    def test_fixing_only_accept_index_reproduces_truth_exactly(self):
        import importlib.util

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            r = subprocess.run([sys.executable, str(HERE / "tools" / "viewer" / "dojo.py"),
                                "setup", "--exam", "render", "--dir", tmp],
                               capture_output=True, text=True, cwd=str(HERE))
            self.assertEqual(r.returncode, 0, r.stderr)

            spec = importlib.util.spec_from_file_location("rb_fixture", d / "render_buggy.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)

            V, F = mod.load_obj(d / "source.obj")
            black = mod.rasterize(V, mod.accept_index(F))
            self.assertEqual(float(black.max()), 0.0, "坏夹具现在就该是全黑")

            mod.accept_index = lambda data: np.asarray(data, dtype=np.int64)  # 唯一修改
            fixed = mod.rasterize(V, mod.accept_index(F))
            truth = R.load_png(d / "truth_render.png")
            q = lambda a: np.clip(np.asarray(a) * 255.0, 0, 255).astype(np.uint8)  # noqa: E731
            self.assertTrue(np.array_equal(q(fixed), q(truth)),
                            f"修好索引仍与真值差 {int((q(fixed) != q(truth)).sum())} 像素——题面不可解")


class Cli(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run([sys.executable, str(HERE / "tools" / "viewer" / "dojo.py"), *args],
                              capture_output=True, text=True, cwd=str(HERE))

    def test_setup_grade_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = self._run("setup", "--exam", "render", "--dir", tmp)
            self.assertEqual(r.returncode, 0, r.stderr)
            for name in ("source.obj", "truth_render.png", "render_buggy.py", "dojo_README.md"):
                self.assertTrue((Path(tmp) / name).is_file(), name)

            truth = R.load_png(Path(tmp) / "truth_render.png")
            stats = R.measure(truth, truth)
            stats["n_truth_px"] = int(R.mask_of(truth).sum())
            _evidence(Path(tmp) / "render_evidence.json", **stats)
            _save(Path(tmp) / "render.png", truth)
            _save(Path(tmp) / "render_repeat.png", truth)
            r = self._run("grade", "--exam", "render", "--dir", tmp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            card = json.loads((Path(tmp) / "render_scorecard.json").read_text(encoding="utf-8"))
            self.assertEqual(card["status"], "PASS")

    def test_baseline_gives_delta(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self.assertEqual(self._run("setup", "--exam", "render", "--dir", tmp).returncode, 0)
            truth = R.load_png(d / "truth_render.png")
            stats = R.measure(truth, truth)
            stats["n_truth_px"] = int(R.mask_of(truth).sum())
            _evidence(d / "render_evidence.json", **stats)
            _save(d / "render.png", truth)
            _save(d / "render_repeat.png", truth)
            self.assertEqual(self._run("grade", "--exam", "render", "--dir", tmp).returncode, 0)
            r = self._run("grade", "--exam", "render", "--dir", tmp,
                          "--baseline", "render_scorecard.json")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            card = json.loads((d / "render_scorecard.json").read_text(encoding="utf-8"))
            self.assertIn("delta", card)
            self.assertEqual(card["delta"]["coverage_pct"]["delta"], 0.0)

    def test_missing_render_is_rc2(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self._run("setup", "--exam", "render", "--dir", tmp).returncode, 0)
            r = self._run("grade", "--exam", "render", "--dir", tmp)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertIn("找不到渲染件", r.stderr)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
