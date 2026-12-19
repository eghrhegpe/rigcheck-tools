"""test_g1_pick.py — 选版指标卡的区分力审计（纯 stdlib，不开 Blender）

钉的是「指标会不会在该报警的时候报警」——不是「函数能不能跑」。

2026-12-15 的教训有两层：v2 的「最大件占比 34.1% 最低」被当成拆得干净，实际是**身体断腰**；
而第一版判据用「定点取最近顶点」在腰高采到了体外的裙子，把正常的 v3 也判成断腰。
两次都是**判据没有区分力**，不是数字算错。所以这里每个失败模式各造一个夹具，逐条证明它会红：

1. 正常件（身体连续 + 脚独立 + 手在身上）→ H1/H2/H3 全绿；
2. 脚与身体焊一件 → 只有 H2 红（不许连坐 H1/H3）；
3. 身体在腰线断成两件 → 只有 H1 红；
4. 手是浮件（身体之外另有一个壳） → 只有 H3 红；
5. 支配关系：真支配要判出、打平不许判成支配、NA 不参与比较；
6. 环状时 tiebreak 按「返工代价」出唯一胜者。

夹具做法：把「身体」造成上下贯通的棱柱（每 5% 高一层环），这样每条高度带里都有顶点——
这正是定点法踩坑的地方，带统计才有东西可数。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import rigcheck_util  # noqa: E402

rigcheck_util.ensure_utf8_stdio()
from tools.gate import g1_pick  # noqa: E402

STEPS = 20          # 每条棱柱从 y0 到 y1 分 20 段
RING = 8            # 每层环 8 个顶点（矩形）


def _ring(y, hx, hz):
    return [(hx, y, hz), (-hx, y, hz), (-hx, y, -hz), (hx, y, -hz),
            (hx * 0.5, y, hz * 0.5), (-hx * 0.5, y, hz * 0.5),
            (-hx * 0.5, y, -hz * 0.5), (hx * 0.5, y, -hz * 0.5)]


def _tube(verts, y0, y1, hx, hz):
    """加一根闭合棱柱，返回 (首个顶点号, 顶点数)。顶点号与面号都从 1 起算，接在既有表后面。"""
    base = len(verts)
    for i in range(STEPS + 1):
        verts.extend(_ring(y0 + (y1 - y0) * i / STEPS, hx, hz))
    faces = []
    for i in range(STEPS):
        a, b = base + i * RING, base + (i + 1) * RING
        for j in range(RING):
            k = (j + 1) % RING
            faces.append((a + j + 1, a + k + 1, b + k + 1, b + j + 1))
    # 两端封口（扇形）
    top = base + STEPS * RING
    for j in range(1, RING - 1):
        faces.append((base + 1, base + j + 1, base + j + 2))
        faces.append((top + 1, top + j + 2, top + j + 1))
    return base + 1, len(verts) - base, faces


def _write_obj(path, verts, faces):
    lines = ["v %.5f %.5f %.5f" % v for v in verts]
    lines += ["f " + " ".join(str(i) for i in f) for f in faces]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _mesh(tmp, name="m.obj", parts=()):
    """parts: [(y0,y1,hx,hz), ...] —— 每项一根独立的棱柱（互不连通 = 各自一件）。"""
    verts, faces = [], []
    for (y0, y1, hx, hz) in parts:
        _, _, f = _tube(verts, y0, y1, hx, hz)
        faces.extend(f)
    p = Path(tmp) / name
    _write_obj(p, verts, faces)
    return str(p)


class TestStructureHardCuts(unittest.TestCase):
    """H1/H2/H3 三条硬裁各自的失败模式（各造一个夹具，逐条证明会红）。"""

    def _st(self, parts):
        with tempfile.TemporaryDirectory() as t:
            path = _mesh(t, parts=parts)
            return g1_pick.structure_of(path)

    def test_all_green_when_body_continuous_foot_loose_hand_on_body(self):
        st = self._st([(0.10, 1.00, 0.10, 0.45), (0.00, 0.09, 0.08, 0.06)])
        self.assertTrue(st["H1_body_whole"], "身体贯通却判断腰")
        self.assertTrue(st["H2_foot_loose"], "脚是独立件却判粘连")
        self.assertTrue(st["H3_hand_on_body"], "手在身上却判浮件")

    def test_foot_welded_to_body_fails_only_H2(self):
        st = self._st([(0.00, 1.00, 0.10, 0.45)])
        self.assertFalse(st["H2_foot_loose"], "脚与身体同壳必须判不独立")
        self.assertTrue(st["H1_body_whole"], "H2 的病不该连坐 H1")
        self.assertTrue(st["H3_hand_on_body"], "H2 的病不该连坐 H3")

    def test_waist_split_fails_only_H1(self):
        st = self._st([(0.10, 0.50, 0.10, 0.45), (0.50, 1.00, 0.09, 0.12), (0.00, 0.09, 0.08, 0.06)])
        self.assertFalse(st["H1_body_whole"], "上下身分件必须判断腰")
        self.assertTrue(st["H2_foot_loose"], "H1 的病不该连坐 H2")

    def test_floating_hand_fails_only_H3(self):
        st = self._st([(0.10, 1.00, 0.10, 0.45), (0.70, 0.78, 0.06, 0.06), (0.00, 0.09, 0.08, 0.06)])
        # 第三件挂在 z 方向更远处 → 指尖落在它上面
        verts, faces = [], []
        for spec in [(0.10, 1.00, 0.10, 0.45), (0.70, 0.78, 0.06, 0.06), (0.00, 0.09, 0.08, 0.06)]:
            _, _, f = _tube(verts, *spec)
            faces.extend(f)
        far = []
        for i in range(STEPS + 1):
            y = 0.70 + 0.08 * i / STEPS
            far.extend([(0.9, y, 0.06), (0.9, y, -0.06), (1.0, y, -0.06), (1.0, y, 0.06)])
        base = len(verts)
        verts.extend(far)
        for i in range(STEPS):
            a, b = base + i * 4, base + (i + 1) * 4
            for j in range(4):
                k = (j + 1) % 4
                faces.append((a + j + 1, a + k + 1, b + k + 1, b + j + 1))
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "m.obj"
            _write_obj(p, verts, faces)
            st = g1_pick.structure_of(str(p))
        self.assertFalse(st["H3_hand_on_body"], "手是另一件壳必须判浮件")
        self.assertTrue(st["H1_body_whole"], "H3 的病不该连坐 H1")


class TestDominance(unittest.TestCase):
    """支配分析：真支配要判出、打平不算、NA 不参与。"""

    BASE = {"same": 100, "deep_cross": 20, "bowtie": 10, "flipped": 5, "singular": 40,
            "area_p95": 6.0, "quad_pct": 70.0, "largest_share": 40.0}

    def _v(self, **kw):
        d = dict(self.BASE)
        d.update(kw)
        return d

    def test_strictly_better_on_one_axis_dominates(self):
        self.assertTrue(g1_pick.dominated(self._v(), self._v(quad_pct=75.0)))

    def test_worse_on_one_axis_does_not_dominate(self):
        self.assertFalse(g1_pick.dominated(self._v(), self._v(quad_pct=75.0, bowtie=12)))

    def test_identical_rows_do_not_dominate(self):
        self.assertFalse(g1_pick.dominated(self._v(), self._v()), "打平不许判成支配")

    def test_na_axis_is_ignored_not_counted_as_equal(self):
        a = self._v()
        a["same"] = None
        self.assertTrue(g1_pick.dominated(a, self._v(quad_pct=75.0)))


class TestTiebreak(unittest.TestCase):
    """环状互不支配时，按返工代价顺序出唯一胜者。"""

    def _row(self, stem, **kw):
        d = {"stem": stem, "same": 100, "deep_cross": 20, "bowtie": 10, "flipped": 5,
             "singular": 40, "area_p95": 6.0, "quad_pct": 70.0}
        d.update(kw)
        return d

    def test_first_axis_decides(self):
        rows = [self._row("A", same=200), self._row("B", same=50, quad_pct=60.0)]
        self.assertEqual(g1_pick._tiebreak(rows), "B", "自卷更少的一版必须先出")

    def test_falls_through_to_later_axis(self):
        rows = [self._row("A", same=50, area_p95=9.0), self._row("B", same=50, area_p95=5.0)]
        self.assertEqual(g1_pick._tiebreak(rows), "B")

    def test_fully_tied_reports_undecidable(self):
        rows = [self._row("A"), self._row("B")]
        self.assertEqual(g1_pick._tiebreak(rows), "无法裁决")


class TestMeasureSmoke(unittest.TestCase):
    """measure() 与 topo_flow 同源跑通：键齐、四边占比是数、结构三项在里面。"""

    def test_measure_returns_full_row(self):
        with tempfile.TemporaryDirectory() as t:
            p = _mesh(t, parts=[(0.10, 1.00, 0.10, 0.45), (0.00, 0.09, 0.08, 0.06)])
            m = g1_pick.measure(p)
        for k in ("stem", "quad_pct", "largest_share", "body_part", "band_parts",
                  "H1_body_whole", "H2_foot_loose", "H3_hand_on_body", "bowtie", "singular"):
            self.assertIn(k, m)
        self.assertIsInstance(m["quad_pct"], float)
        self.assertTrue(m["H1_body_whole"])

    def test_joint_axes_are_present_or_explicitly_na(self):
        """关节带两列：要么有数（0–1 / 0–1），要么是 None（定位失败）——不许静默变成 0。"""
        with tempfile.TemporaryDirectory() as t:
            p = _mesh(t, parts=[(0.10, 1.00, 0.10, 0.45), (0.00, 0.09, 0.08, 0.06)])
            m = g1_pick.measure(p)
        for k in ("joint_quad_min", "joint_thru_min"):
            self.assertIn(k, m)
            v = m[k]
            self.assertTrue(v is None or 0.0 <= v <= 1.0, "%s=%r 既不是 NA 也不在 0–1" % (k, v))


if __name__ == "__main__":
    unittest.main(verbosity=2)