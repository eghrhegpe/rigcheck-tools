"""test_g1gate_discrimination.py — 白模闸门的「区分力」审计：用合成件去对付每一条判据。

不是再验一遍闸门写得对不对（那是 `test_g1gate_structure.py` 的事），而是问三件更难听的问题：

  ① **它能红吗**（有负控吗）——一条永远不红/永远红的判据，等于没有判据；
  ② **它红对人了吗**（有没有假红/结构盲区）——几何退化、轴对齐、内含壳这类；
  ③ **它红得准吗**（分级还是二值）——0.1 mm 接触和 5 cm 深穿都算同一档，就分不了责任。

做法：纯 stdlib 写几个几十面的合成件，`g1gate.gate()` 直接吃（g1gate 链路不依赖 Blender）。
**约定**：`@unittest.expectedFailure` 的那些是「闸门宣称能判，但实测判不出/判过严」的已知洞；
哪天补上，这行会变成 `unexpected success`，正好提醒来改本文与矩阵。

清单（2026-12-15 审计，对应矩阵 L2-04 / L3-01 与 §五）：
  T1 面骨比在 S3 只是 tri÷常数，与 TRI_BUDGET 共线 → 不是独立判据
  T2 单轴错位（共面/边贴边）→ trans=0 是**对的**；真正的盲区是「埋进体内的夹墙」
  T3 双轴错位与旋转互穿都能报出 → 证明 T2 不是阈值问题，是构型问题（自测纠错）
  T5b 重复壳（同坐标面片写两遍）→ DUP_SHELL 阻断
  T4b 内含闭合壳 → INNER_SHELL 提醒
  T4b/T5b 盒中盒、重合壳 → INNER_SHELL / DUP_SHELL（本轮已转正）
  T6a 开放片横穿闭合盒（两端都在体外）→ BURIED_SHEET 报出面积占比
  T6b 开放片整个在盒内 → 100% 面积；T6c 片在盒外 → 不报
  T6 单面翻向只报数不阻断 → 翻转不是出口条件
  T7 零 UV 不阻断 → 矩阵 L3-01 写「硬」，闸门实际 rc=0
  T8 完美立方体 + 结构严格模式 → BLOCKED：结构层对几何零检查
  T9 「判不出」的行没标 UNVERIFIED → 下游读起来像「已验证」
  T10 si_split 能把同件自卷/跨件层叠分开（这一件是能用的）
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import rigcheck_util  # noqa: E402

rigcheck_util.ensure_utf8_stdio()
from tools.gate import g1gate  # noqa: E402
from core import buried_sheet as bs  # noqa: E402

BOX_V = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
         (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
BOX_F = [(1, 4, 3, 2), (5, 6, 7, 8), (1, 2, 6, 5), (2, 3, 7, 6), (3, 4, 8, 7), (4, 1, 5, 8)]


def _box(path, s=0.1, off=(0.0, 0.0, 0.0), rot=0.0, flip=0, uv=False):
    c, sn = math.cos(rot), math.sin(rot)
    lines, faces = [], [list(q) for q in BOX_F]
    if flip:
        faces[flip - 1] = list(reversed(faces[flip - 1]))
    for x, y, z in BOX_V:
        X, Y = x * s, y * s
        X, Y = X * c - Y * sn, X * sn + Y * c
        lines.append("v %.6f %.6f %.6f" % (X + off[0], Y + off[1], z * s + off[2]))
    if uv:                     # 6 面各占一块 UV 岛（做「有 UV」正控用）
        for i in range(6):
            u, v = (i % 3) * 0.33, (i // 3) * 0.5
            lines += ["vt %.4f %.4f" % (u, v), "vt %.4f %.4f" % (u + 0.33, v),
                      "vt %.4f %.4f" % (u + 0.33, v + 0.5), "vt %.4f %.4f" % (u, v + 0.5)]
    for i, q in enumerate(faces):
        if uv:
            b = i * 4
            lines.append("f " + " ".join("%d/%d" % (vi, b + k + 1) for k, vi in enumerate(q)))
        else:
            lines.append("f " + " ".join(str(vi) for vi in q))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _box_uv_split(path, collapse=0, s=0.1):
    """逐三角切开 UV 的盒：每个三角三个角点各给独立 UV 坐标（岛数≈三角数）。

    collapse>0 时把前 N 个三角的三个角点都压到同一点 —— 这就是「3D 有面积、UV 塌成一条线」，
    贴图在这些面上没有任何纹素。
    """
    lines = ["v %.6f %.6f %.6f" % (x * s, y * s, z * s) for x, y, z in BOX_V]
    tris = []
    for f in BOX_F:
        a, b, c, d = (i - 1 for i in f)
        tris += [[a, b, c], [a, c, d]]
    uv = []
    for ti, tri in enumerate(tris):
        u, v = (ti % 4) / 4.0, (ti // 4) / 4.0
        for k, _ in enumerate(tri):
            if ti < collapse:
                uv.append((0.0, 0.0))          # 三角压成一点：3D 有面积、UV 无面积
            else:
                uv.append((u + (0.01, 0.08, 0.01)[k], v + (0.0, 0.01, 0.08)[k]))
    lines += ["vt %.6f %.6f" % p_ for p_ in uv]
    for ti, tri in enumerate(tris):
        lines.append("f " + " ".join("%d/%d" % (vi + 1, ti * 3 + k + 1) for k, vi in enumerate(tri)))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _two_boxes(path, rot=0.0, off=(0.05, 0.0, 0.0), s1=0.1, s2=0.1):
    """一个 OBJ 里两个连通件；rot=0 时是「轴对齐退化构型」，rot≠0 是普通构型。"""
    tmp_a, tmp_b = path + ".a", path + ".b"
    _box(tmp_a, s=s1)
    _box(tmp_b, s=s2, off=off, rot=rot)
    la = Path(tmp_a).read_text(encoding="utf-8").strip().splitlines()
    lb = Path(tmp_b).read_text(encoding="utf-8").strip().splitlines()
    nv = sum(1 for x in la if x.startswith("v "))
    out = list(la)
    for ln in lb:
        if ln.startswith("v "):
            out.append(ln)
        elif ln.startswith("f "):
            idx = [int(t) + nv for t in ln.split()[1:]]
            out.append("f " + " ".join(str(i) for i in idx))
    Path(path).write_text("\n".join(out) + "\n", encoding="utf-8")
    os.remove(tmp_a)
    os.remove(tmp_b)


class DiscriminationAudit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="g1gate_disc_")

    def _gate(self, name):
        return g1gate.gate(os.path.join(self.tmp, name))

    def _row(self, r, code):
        for c in r["checks"]:
            if c["code"] == code:
                return c
        self.fail("缺 %s 行" % code)

    # ── T1 面骨比在 S3 不是独立判据 ───────────────────────────────
    def test_T1_face_bone_ratio_is_tri_over_constant(self):
        """面骨比 = tri ÷ BONES_MIN：白模没有骨，这一行是面数的另一种写法。"""
        p = os.path.join(self.tmp, "b.obj")
        _box(p)
        r = self._gate("b.obj")
        got = self._row(r, "FACE_BONE_RATIO")
        self.assertIn("预测", got["detail"])           # 自己承认是预测值
        expect = 12 / float(rigcheck_util.BONES_MIN)
        self.assertIn("%d" % round(expect, 2) if expect >= 0.01 else "0", got["detail"])

    def test_T1b_ratio_cannot_fire_before_tri_budget(self):
        """可证：面骨比第一次转 WARN 需要 tri > 2000×BONES_MIN = 120,000，

        而 pc 档预算 80,000 就先 BLOCKED 了——**白模阶段这一行永远不会先红**。
        也就是说它不是第二条防线，是面数那条的复述（@150 骨那档更远：tri > 300,000）。
        等 U2 有真骨数走「实测」分支，这条才重新有意义。
        """
        u = rigcheck_util
        first_warn = u.RATIO_BAND_DOABLE * u.BONES_MIN
        for tier in ("pc", "mobile", "vrchat-pc", "quest"):
            self.assertGreater(first_warn, u.BUDGET_TIERS[tier]["tri"],
                               "%s 档预算先红，面骨比才有独立意义" % tier)
        first_warn_at_pc_bones = u.RATIO_BAND_DOABLE * u.BUDGET_TIERS["pc"]["bones"]
        self.assertGreater(first_warn_at_pc_bones, u.BUDGET_TIERS["pc"]["tri"])

    # ── T2 / T3 自交：构型问题，不是漏报（自测纠错） ──────────────
    def test_T2_single_axis_offset_has_no_transverse_by_construction(self):
        """两盒只在一个轴上错位、另两轴等长 → 面共面、边贴边，**几何上确实没有横向穿模**。

        2026-12-15 曾把这一条当成「轴对齐漏报」报出去，复核后撤回：`self_intersect`
        报 contact 40 / coplanar 12 / trans 0 是对的。真正的缺口是「被埋进另一件体内的
        夹墙」，它由 T4b（内含壳）与 known_limits 承担，不是自交的锅。
        """
        _two_boxes(os.path.join(self.tmp, "ax.obj"), rot=0.0)
        r = self._gate("ax.obj")
        self.assertNotEqual(self._row(r, "SELF_INTERSECT")["level"], "BLOCKED")
        self.assertIn("接触", self._row(r, "SELF_INTERSECT")["detail"])

    def test_T3_two_axis_offset_is_detected(self):
        """两个轴都错位（面真的互相穿过）→ 立刻 TRANSVERSE；转角只是加速退化的手段。"""
        _two_boxes(os.path.join(self.tmp, "xy.obj"), rot=0.0, off=(0.05, 0.03, 0.0))
        r = self._gate("xy.obj")
        self.assertEqual(self._row(r, "SELF_INTERSECT")["level"], "BLOCKED")

    def test_T3b_rotated_overlap_is_detected(self):
        _two_boxes(os.path.join(self.tmp, "rt.obj"), rot=math.radians(30))
        r = self._gate("rt.obj")
        self.assertEqual(self._row(r, "SELF_INTERSECT")["level"], "BLOCKED",
                         self._row(r, "SELF_INTERSECT")["detail"])

    # ── T4 / T5 内含壳与重复壳 ───────────────────────────────────
    def _nested(self, name, outer=0.2, inner=0.05):
        p = os.path.join(self.tmp, name)
        big, small = p + ".a", p + ".b"
        _box(big, s=outer)
        _box(small, s=inner)
        la = Path(big).read_text(encoding="utf-8").strip().splitlines()
        lb = Path(small).read_text(encoding="utf-8").strip().splitlines()
        nv = sum(1 for x in la if x.startswith("v "))
        out = list(la) + [ln if ln.startswith("v ") else
                          "f " + " ".join(str(int(t) + nv) for t in ln.split()[1:]) for ln in lb]
        Path(p).write_text("\n".join(out) + "\n", encoding="utf-8")
        return name

    def test_T4b_fully_nested_shell_is_flagged(self):
        """盒中盒：小盒完全包在大盒体积里 → INNER_SHELL 必须报出来（本轮新增判据）。"""
        n = self._nested("nest.obj")
        r = self._gate(n)
        row = self._row(r, "INNER_SHELL")
        self.assertIn("内含壳候选 1 件", row["detail"])
        self.assertIn("仅测试顶点均值", row["detail"])
        self.assertNotIn("整个在", row["detail"])
        self.assertNotIn("就删", row["action"])

    def test_T5_coincident_duplicate_shell_is_blocked(self):
        """两个完全重合的壳 → DUP_SHELL 阻断；同时留一句「自交看不见它」（面贴面没有穿透）。"""
        _two_boxes(os.path.join(self.tmp, "dup.obj"), rot=0.0, off=(0.0, 0.0, 0.0))
        r = self._gate("dup.obj")
        self.assertEqual(self._row(r, "DUP_SHELL")["level"], "BLOCKED")
        self.assertIn("重复面", self._row(r, "DUP_SHELL")["detail"])
        self.assertNotEqual(self._row(r, "SELF_INTERSECT")["level"], "BLOCKED",
                            "自交按定义不该抓重合壳——这一条是 DUP_SHELL 存在的理由")

    # ── T6 开放片穿进闭合体（夹墙）：自交看不见、内含壳也不管 ──────
    def _sheet_in_box(self, name, quad, off=(0.0, 0.0, 0.0), s=0.1):
        """闭合盒（件 0）+ 一张开放四边片（件 1，不与盒子共享顶点）。"""
        p = os.path.join(self.tmp, name)
        box = p + ".box"
        _box(box, s=s)
        lb = Path(box).read_text(encoding="utf-8").strip().splitlines()
        nv = sum(1 for x in lb if x.startswith("v "))
        out = list(lb)
        for x, y, z in quad:
            out.append("v %.6f %.6f %.6f" % (x, y, z))
        out.append("f %d %d %d %d" % (nv + 1, nv + 2, nv + 3, nv + 4))
        Path(p).write_text("\n".join(out) + "\n", encoding="utf-8")
        return name

    def test_T6a_sheet_through_box_reports_area_fraction(self):
        """片横穿盒、两端都在体外：自交只报接触，内含壳要求整件被包（不成立）。

        这是「两端全开放的体内夹墙」——本轮新增 BURIED_SHEET 判据的对象。
        """
        # z 只取 ±0.05（盒的 z 半宽 0.1）→ 体内面积 = 0.2×0.1 / 0.6×0.1 = 33%
        # 早先取了 ±0.25 时读 13%，是工具对的（盒同时限制了 z），不是漏报
        q = [(-0.3, 0.0, -0.05), (0.3, 0.0, -0.05), (0.3, 0.0, 0.05), (-0.3, 0.0, 0.05)]
        n = self._sheet_in_box("cut.obj", q)
        r = self._gate(n)
        row = self._row(r, "BURIED_SHEET")
        self.assertEqual(row["level"], "PASS_WITH_LIMITS")
        self.assertIn("件 #1", row["detail"])
        # 盒 x 半宽 0.1 / 片 x 跨 0.6 → 真值 33.3%；抽样分辨率 1/512，实测落在 30–37%
        import re
        pct = float(re.search(r"([0-9.]+)%", row["detail"]).group(1))
        self.assertGreaterEqual(pct, 30.0, row["detail"])
        self.assertLessEqual(pct, 37.0, row["detail"])

    def test_T6b_sheet_inside_box_is_full_coverage(self):
        q = [(-0.05, 0.0, -0.05), (0.05, 0.0, -0.05), (0.05, 0.0, 0.05), (-0.05, 0.0, 0.05)]
        n = self._sheet_in_box("inside.obj", q)
        r = self._gate(n)
        self.assertIn("100%", self._row(r, "BURIED_SHEET")["detail"])

    def test_T6c_sheet_outside_box_is_quiet(self):
        q = [(-0.3, 0.5, -0.25), (0.3, 0.5, -0.25), (0.3, 0.5, 0.25), (-0.3, 0.5, 0.25)]
        n = self._sheet_in_box("out.obj", q)
        r = self._gate(n)
        row = self._row(r, "BURIED_SHEET")
        self.assertEqual(row["level"], "PASS", row["detail"])

    def test_buried_sheet_in_concave_notch_is_outside(self):
        # Three closed cells form an L. The absent southwest cell is outside,
        # even though rays in +X and +Y each reach a wall.
        cells = {(-1, 0), (0, 0), (0, -1)}
        steps = [None, None, (0, -1), (1, 0), (0, 1), (-1, 0)]
        vertices = {}
        faces = []
        for i, j in sorted(cells):
            box = [(0.05*(2*i+1+x), 0.05*(2*j+1+y), 0.05*z) for x, y, z in BOX_V]
            for face, off in zip(BOX_F, steps):
                if off is not None and (i+off[0], j+off[1]) in cells:
                    continue
                faces.append(tuple(vertices.setdefault(box[k-1], len(vertices)+1) for k in face))
        lines = [f"v {x:.6f} {y:.6f} {z:.6f}" for x, y, z in vertices]
        for shift, expected in ((0.0, "PASS"), (0.1, "PASS_WITH_LIMITS")):
            p = Path(self.tmp) / "notch.obj"
            sheet = [(-.08, -.08), (-.02, -.08), (-.02, -.02), (-.08, -.02)]
            added = [f"v {x+shift:.6f} {y:.6f} 0.025" for x, y in sheet]
            ids = tuple(range(len(vertices)+1, len(vertices)+5))
            text = lines + added + ["f " + " ".join(map(str, f)) for f in faces + [ids]]
            p.write_text("\n".join(text) + "\n")
            row = self._row(self._gate(p.name), "BURIED_SHEET")
            self.assertEqual(row["level"], expected, row["detail"])

    def test_buried_sheet_needs_consistent_winding_but_not_outward_normals(self):
        sheet = [(-.05, 0., -.05), (.05, 0., -.05), (.05, 0., .05), (-.05, 0., .05)]
        p = Path(self.tmp) / self._sheet_in_box("orientation.obj", sheet)
        lines = p.read_text().splitlines()
        face_ids = [i for i, line in enumerate(lines) if line.startswith("f ")][:6]
        for subset, expected in ((face_ids[:1], "UNVERIFIED"), (face_ids, "OK")):
            copy = list(lines)
            for i in subset:
                copy[i] = "f " + " ".join(reversed(copy[i].split()[1:]))
            p.write_text("\n".join(copy) + "\n")
            row = self._row(self._gate(p.name), "BURIED_SHEET")
            self.assertEqual(row["exec"], expected, row["detail"])
            if expected == "OK":
                self.assertIn("100%", row["detail"])

    def test_buried_nonoverlapping_sheet_skips_triangulation(self):
        import numpy as np

        for box, overlaps in (([2, 3, 2, 3, 2, 3], False),
                              ([-1, 1, -1, 1, -1, 1], True)):
            with self.subTest(overlaps=overlaps):
                checks = []
                mesh = ([(0, 0, 0)], [0], [
                    dict(boundary_edges=1, bbox=[0, 0.5, 0, 0.5, 0, 0.5]),
                    dict(boundary_edges=0, volume=1, flip_edges=0, nonmanifold_edges=0, bbox=box),
                ], [], {0: True, 1: True})
                sheet = np.array([[[0, 0, 0], [0.5, 0, 0], [0, 0.5, 0]],
                                  [[0.5, 0, 0], [0.5, 0.5, 0], [0, 0.5, 0]]])
                with patch.object(bs, "_part_tris", side_effect=[sheet, np.zeros((4, 3, 3))]) as tris, \
                     patch.object(bs, "_points_in_closed_shell", side_effect=lambda points, *_:
                                  np.ones(len(points), dtype=bool)):
                    g1gate.buried_sheet_rows(mesh, checks)
                self.assertEqual(tris.call_count, 2 if overlaps else 0)
                self.assertEqual(checks[0]["level"], "PASS_WITH_LIMITS" if overlaps else "PASS")

    def test_buried_area_does_not_depend_on_face_order_above_budget(self):
        # 面和顶点完全相同；构造一个旧索引采样只会取到盒外的面序。
        import re
        import numpy as np

        p = Path(self.tmp) / "order.obj"
        _box(p)
        box = p.read_text()
        n = g1gate.BURIED_MAX_SAMPLES
        assert n % 3 == 0
        strips = []
        for i in range(n + 1):
            for z in (-0.05, 0.05):
                strips.append(f"v {(-0.3 + 0.6 * i / n):.8f} 0 {z}")
        tri = [(i, f"f {a} {b} {c}") for i in range(n)
               for a, b, c in ((9+2*i, 11+2*i, 12+2*i), (9+2*i, 12+2*i, 10+2*i))]
        outside = [k for k, (i, _) in enumerate(tri) if not n // 3 <= i < 2 * n // 3]
        marked = set(np.linspace(0, len(tri) - 1, n).astype(int))
        chosen = set(outside[:n])
        a = iter(outside[:n])
        b = iter(k for k in range(len(tri)) if k not in chosen)
        adversarial = [next(a) if i in marked else next(b) for i in range(len(tri))]
        self.assertEqual(sorted(adversarial), list(range(len(tri))))
        for order in (range(len(tri)), adversarial):
            p.write_text(box + "\n".join(strips + [tri[k][1] for k in order]) + "\n")
            row = self._row(self._gate(p.name), "BURIED_SHEET")
            self.assertEqual(row["level"], "PASS_WITH_LIMITS", row["detail"])
            pct = int(re.search(r"(\d+)% 面积在", row["detail"])[1])
            self.assertAlmostEqual(pct, 100 / 3, delta=1.0)

    def test_stratified_buried_thresholds_do_not_depend_on_area_units(self):
        # Isolate gate arithmetic from winding and geometry: use the real 600-stratum
        # sampler, with a controlled inside mask one sample either side of each line.
        import numpy as np

        n = g1gate.BURIED_MAX_SAMPLES
        triangle = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]])
        box = [-1., 1.] * 3
        mesh = ([(0., 0., 0.)], [0], [
            dict(boundary_edges=3, bbox=box),
            dict(boundary_edges=0, volume=1, flip_edges=0, nonmanifold_edges=0, bbox=box),
        ], [], {0: True, 1: True})
        for scale in (0.001, 0.1, 1.0, 10.0, 1000.0):
            sheet = np.repeat(triangle[None, :, :] * scale, n * 2, axis=0)
            for hits, sig in ((29, 0), (30, 0), (31, 0), (179, 0), (180, 1), (181, 1)):
                with self.subTest(scale=scale, hits=hits):
                    checks = []
                    hit = np.arange(n) < hits
                    with patch.object(bs, "_part_tris", side_effect=[sheet, sheet[:4]]), \
                         patch.object(bs, "_points_in_closed_shell", return_value=hit):
                        g1gate.buried_sheet_rows(mesh, checks)
                    row = next(c for c in checks if c["code"] == "BURIED_SHEET")
                    self.assertEqual(hits >= 30, row["level"] == "PASS_WITH_LIMITS", row["detail"])
                    if hits >= 30:
                        self.assertIn(f"显著 {sig} 对", row["detail"])

    def test_under_budget_buried_samples_keep_unequal_area_weights(self):
        import numpy as np

        triangles = np.array([[[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]],
                              [[2., 0., 0.], [5., 0., 0.], [2., 1., 0.]]])
        centers, weights, _total = g1gate._buried_sheet_samples(triangles)
        self.assertLess(len(centers), g1gate.BURIED_MAX_SAMPLES)
        self.assertEqual(0.25, float(weights[centers[:, 0] < 2].sum()) / float(weights.sum()))

    def test_single_triangle_geometry_matrix(self):
        import itertools
        import numpy as np
        import trimesh
        from tools.part import part_peek

        # 单片三角按截面相似比可手算；跨入段长度占一半/十分之一，面积为 25%/1%。
        cases = (
            ("inside", (0., .05, .05), 100),
            ("outside", (.12, .2, .2), 0),
            ("touch", (.1, .2, .2), 0),
            ("quarter", (0., .2, .2), 25),
            ("under_limit", (.08, .28, .28), 1),
        )
        for (name, xs, pct), axis in itertools.product(cases, range(3)):
            path = Path(self.tmp) / f"{name}_{axis}.obj"
            _box(str(path))
            sheet = np.roll(np.array(list(zip(xs, (0., 0., 0.), (0., -.05, .05)))), axis, axis=1)
            with path.open("a") as out:
                for point in sheet:
                    out.write("v %.6f %.6f %.6f\n" % tuple(point))
                out.write("f 9 10 11\n")
            _, coords, polygons = part_peek.load_obj(str(path))
            faces = [[p[0] - 1, p[i] - 1, p[i + 1] - 1]
                     for p in polygons for i in range(1, len(p) - 1)]
            trimesh.Trimesh(vertices=list(zip(*coords)), faces=faces, process=False).export(str(path.with_suffix(".glb")))
            for fmt in (".obj", ".glb"):
                with self.subTest(name=name, axis=axis, fmt=fmt):
                    got = self._row(self._gate(path.with_suffix(fmt).name), "BURIED_SHEET")
                    self.assertEqual(got["exec"], "OK", got)
                    if pct < 5:
                        self.assertEqual(got["level"], "PASS", got)
                    else:
                        self.assertEqual(got["level"], "PASS_WITH_LIMITS", got)
                        self.assertIn(f"{pct}% 面积", got["detail"])
                        self.assertIn("开放片包围盒中心", got["action"])
                        self.assertNotIn("suspect_render", got["action"])
                        if pct >= 30:
                            self.assertIn("优先目检", got["action"])
                        else:
                            self.assertIn("不要仅按面积比例返工", got["action"])

    def test_rotated_closed_wall_contact_is_not_buried_on_either_side(self):
        path = Path(self.tmp) / "rotated-contact.obj"
        _box(path)
        box_lines = path.read_text().splitlines()
        def vline(point):
            x, y, z = point
            return f"v {x-y:.8f} {x+y:.8f} {z:.8f}"
        original = [vline(map(float, ln.split()[1:])) if ln.startswith("v ") else ln
                    for ln in box_lines]
        for sign in (-1., 1.):
            for distance in (0., 0.0001):
                with self.subTest(sign=sign, distance=distance):
                    x = sign * (0.1 - distance)
                    sheet = [vline((x, y, z)) for y, z in ((-.04, -.04), (.04, -.04), (0., .05))]
                    path.write_text("\n".join(original + sheet + ["f 9 10 11"]) + "\n")
                    row = self._row(self._gate(path.name), "BURIED_SHEET")
                    self.assertEqual(row["level"], "PASS_WITH_LIMITS" if distance else "PASS", row)
                    self.assertEqual(row["exec"], "OK", row)

    def test_collinear_single_triangle_does_not_gain_area_during_subdivision(self):
        import numpy as np

        face = np.array([[[0., -.04, -.03], [0., 0., 0.], [0., .04, .03]]])
        _, bad, _b = g1gate._buried_sheet_samples(face)
        self.assertEqual(len(bad), 0)
        face[0, 1, 2] += .0001
        _, good, _g = g1gate._buried_sheet_samples(face)
        self.assertGreater(float(good.sum()), 0.)

    def test_single_triangle_cli_writes_self_intersection_report(self):
        import json
        import subprocess

        path = Path(self.tmp) / "lone.obj"
        written = Path(self.tmp) / "report.json"
        path.write_text("v 0 0 0\nv 0.1 0 0\nv 0 0.1 0\nf 1 2 3\n", encoding="utf-8")
        proc = subprocess.run([sys.executable, str(HERE / "run.py"), "g1gate",
                               str(path), "--json", str(written)],
                              capture_output=True, text=True, timeout=30)
        self.assertTrue(written.is_file(), proc.stderr)
        report = json.loads(written.read_text(encoding="utf-8"))
        self.assertEqual(proc.returncode, report["rc"])
        row = self._row(report, "SELF_INTERSECT")
        self.assertEqual(row["level"], "PASS")
        self.assertIn("0/0", row["detail"])

    def test_missing_pair_counts_on_larger_mesh_is_unverified(self):
        from tools.geometry import self_intersect
        checks = []
        with patch.object(self_intersect, "check_file", return_value=dict(status="PASS", triangles=2)):
            g1gate.self_intersect_row("unused.obj", checks)
        self.assertEqual(checks[0]["exec"], "UNVERIFIED")

    def test_self_intersection_exception_is_unverified(self):
        from tools.geometry import self_intersect
        _box(os.path.join(self.tmp, "exception.obj"))
        with patch.object(self_intersect, "check_file", side_effect=RuntimeError("negative control")):
            report = self._gate("exception.obj")
        self.assertIn("SELF_INTERSECT", report["unverified"])
        self.assertEqual(self._row(report, "SELF_INTERSECT")["exec"], "UNVERIFIED")

    def test_self_intersection_over_budget_is_unverified(self):
        from tools.geometry import self_intersect
        _box(os.path.join(self.tmp, "overflow.obj"))
        raw = {"triangles": 12, "candidate_overflow": True, "candidate_pairs_total": 5000000}
        with patch.object(self_intersect, "check_file", return_value=raw):
            report = self._gate("overflow.obj")
        self.assertIn("SELF_INTERSECT", report["unverified"])

    def test_shell_controls_match_in_obj_and_glb(self):
        import trimesh
        from tools.part import part_peek

        outside = [(-0.3, 0.5, -0.05), (0.3, 0.5, -0.05), (0.3, 0.5, 0.05), (-0.3, 0.5, 0.05)]
        across = [(x, 0.0, z) for x, _, z in outside]
        _two_boxes(os.path.join(self.tmp, "both_dup.obj"), off=(0.0, 0.0, 0.0))
        fixtures = (
            ("both_dup.obj", "DUP_SHELL", "BLOCKED"),
            (self._nested("both_nested.obj"), "INNER_SHELL", "PASS_WITH_LIMITS"),
            (self._sheet_in_box("both_across.obj", across), "BURIED_SHEET", "PASS_WITH_LIMITS"),
            (self._sheet_in_box("both_out.obj", outside), "BURIED_SHEET", "PASS"),
        )
        for name, rule, level in fixtures:
            with self.subTest(name=name, rule=rule):
                _, xyz, polygons = part_peek.load_obj(os.path.join(self.tmp, name))
                tris = [[p[0] - 1, p[i] - 1, p[i + 1] - 1]
                        for p in polygons for i in range(1, len(p) - 1)]
                m = trimesh.Trimesh(vertices=list(zip(*xyz)), faces=tris, process=False)
                tri_obj = name.replace(".obj", "_tri.obj")
                tri_glb = name.replace(".obj", "_tri.glb")
                m.export(os.path.join(self.tmp, tri_obj))
                m.export(os.path.join(self.tmp, tri_glb))
                for exported in (tri_obj, tri_glb):
                    row = self._row(self._gate(exported), rule)
                    self.assertEqual(row["level"], level, (exported, row))

    # ── T7 穿透深度四档（2/5/20 mm，矩阵 L2-04）───────────────
    def test_T7_band_classifier_counts_exactly(self):
        """档位是闭开区间：[20,∞) 深 / [5,20) 中 / [2,5) 浅 / [0,2) 接触级。

        边界值最容易写错，所以逐个钉：1.9 落 touch、2.0 落 shallow、5.0 落 mid、20.0 落 deep。
        单位是米（模型 1.0 = 1 m，四版 diag 1330 mm 印证），所以 evidence 里写 0.0019 = 1.9 mm。
        """
        r = {"evidence": [
            {"face_a": i, "face_b": i + 1, "type": "TRANSVERSE", "depth": d}
            for i, d in enumerate([0.0019, 0.0020, 0.0049, 0.0050, 0.0199, 0.0200])
        ], "evidence_truncated": False}
        b = g1gate._si_depth_bands(r)
        self.assertEqual(b["touch"], 1, b)      # 1.9mm
        self.assertEqual(b["shallow"], 2, b)    # 2.0 / 4.9mm
        self.assertEqual(b["mid"], 2, b)        # 5.0 / 19.9mm
        self.assertEqual(b["deep"], 1, b)       # 20.0mm
        self.assertAlmostEqual(b["max_mm"], 20.0, places=6)

    def test_T7b_deep_pair_blocks_and_names_the_count(self):
        _two_boxes(os.path.join(self.tmp, "deep.obj"), rot=0.0, off=(0.15, 0.15, 0.0))
        r = self._gate("deep.obj")
        row = self._row(r, "SELF_INTERSECT")
        self.assertEqual(row["level"], "BLOCKED")
        self.assertIn("深穿", row["detail"])
        self.assertIn("≥20mm", row["detail"])


    # ── T6 / T7 翻向与零 UV 不阻断 ───────────────────────────────
    def test_T6_flipped_face_reports_but_does_not_block(self):
        p = os.path.join(self.tmp, "flip.obj")
        _box(p, flip=1)
        r = self._gate("flip.obj")
        row = self._row(r, "FLIP_SHEET")
        self.assertIn("绕向冲突边", row["detail"])
        self.assertNotIn("<", row["detail"])           # 4 条冲突边，已数出来
        self.assertNotEqual(row["level"], "BLOCKED")

    def test_T7_zero_uv_does_not_block(self):
        """矩阵 L3-01 写「硬」，闸门实测只给 PASS_WITH_LIMITS —— 两处口径不一致，以闸门为准记录。"""
        p = os.path.join(self.tmp, "nouv.obj")
        _box(p)
        r = self._gate("nouv.obj")
        self.assertEqual(self._row(r, "UV_ABSENT")["level"], "PASS_WITH_LIMITS")
        self.assertEqual(r["rc"], 0)

    def test_T7b_has_uv_positive_control(self):
        """有 UV 时该行不再报「零 vt」——证明 T7 不是「永远报同一句」。"""
        p = os.path.join(self.tmp, "uv.obj")
        _box(p, uv=True)
        r = self._gate("uv.obj")
        self.assertNotIn("零 vt", self._row(r, "UV_ABSENT")["detail"]
                         if any(c["code"] == "UV_ABSENT" for c in r["checks"]) else "")


    # ── T11/T12 源 UV 两行（2026-12-16 新增，G1GATE_REV=4）────────────────
    def test_T11_per_face_uv_split_is_named_as_such(self):
        """逐三角切开的 UV 不能只报「岛数超线」——那是两件事，处置完全不同。

        岛数≈三角数 = 每条边都是接缝（采样取色逐面漏色，padding 补不了）；
        岛数超线但远小于三角数 = 缝多（padding 能补）。判据只看比值。
        """
        p = os.path.join(self.tmp, "split.obj")
        _box_uv_split(p, collapse=0)
        row = self._row(self._gate("split.obj"), "UV_GATE")
        self.assertIn("逐面切开", row["detail"])
        self.assertIn("比值", row["detail"])

    def test_T11b_clean_unwrap_is_not_called_split(self):
        """反控：正常 atlas（岛数远小于三角数）不许被扣上「逐面切开」。"""
        p = os.path.join(self.tmp, "uvok.obj")
        _box(p, uv=True)
        row = self._row(self._gate("uvok.obj"), "UV_GATE")
        self.assertNotIn("逐面切开", row["detail"])

    def test_T12_collapsed_uv_faces_warn_but_do_not_block(self):
        """UV 塌陷面超线 → PASS_WITH_LIMITS（不 BLOCKED）：塌陷能不能接受取决于用途。"""
        p = os.path.join(self.tmp, "collapse.obj")
        _box_uv_split(p, collapse=2)          # 2/12 = 16.7% ≫ 0.1%
        r = self._gate("collapse.obj")
        row = self._row(r, "UV_DEGENERATE")
        self.assertEqual(row["level"], "PASS_WITH_LIMITS")
        self.assertIn("塌陷面 2/12", row["detail"])
        self.assertNotIn("12/12", row["detail"])
        self.assertEqual(r["rc"], 0)
        self.assertAlmostEqual(r["readouts"]["uv_degenerate"]["ratio"], 2 / 12, places=4)

    def test_T12b_no_collapse_reads_zero_not_missing(self):
        """没有塌陷时必须显式报 0，不能整行缺席——缺席和 0 在下游长得一样。"""
        p = os.path.join(self.tmp, "nocollapse.obj")
        _box_uv_split(p, collapse=0)
        row = self._row(self._gate("nocollapse.obj"), "UV_DEGENERATE")
        self.assertEqual(row["level"], "PASS")
        self.assertIn("塌陷面 0/12", row["detail"])

    def test_T12c_zero_vt_is_skipped_not_ok(self):
        """零 vt 的 UV_ABSENT 必须是 exec=SKIPPED：白模不是「UV 通过」，是没有 UV 可查。"""
        p = os.path.join(self.tmp, "nouv2.obj")
        _box(p)
        row = self._row(self._gate("nouv2.obj"), "UV_ABSENT")
        self.assertEqual(row["exec"], "SKIPPED")

    # ── T8 结构层对几何零检查 ────────────────────────────────────
    def test_T8_structure_gate_is_geometry_blind(self):
        """完美立方体 + --require-structure 也 BLOCKED：它查的是「有没有签字」，不是几何。"""
        p = os.path.join(self.tmp, "perfect.obj")
        _box(p)
        r = self._gate("perfect.obj")
        before = r["verdict"]
        g1gate._escalate_structure(r, "")
        after = "BLOCKED"
        for c in r["checks"]:
            after = g1gate._escalate(after, c["level"]) if hasattr(g1gate, "_escalate") else after
        self.assertNotEqual(before, "BLOCKED")
        self.assertEqual(r["verdict"], "BLOCKED", "结构严格模式没生效")

    # ── T9 「判不出」与「预测」必须可区分于「已验证」 ─────────────
    def test_T9_unjudgeable_rows_are_marked_unverified(self):
        """8 个顶点的件：FACING / JOINT_LOOPS 明确写「判不出」→ exec 必须是 UNVERIFIED。

        （2026-12-15 审计先测出这条是红的，随后把 g1gate 的 rigfit 映射改成按文案判
        exec=UNVERIFIED，本条由 expectedFailure 转正——这就是审计闭环的样子。）
        """
        p = os.path.join(self.tmp, "tiny.obj")
        _box(p)
        r = self._gate("tiny.obj")
        hit = 0
        for code in ("FACING", "JOINT_LOOPS"):
            row = self._row(r, code)
            if "判不出" in row["detail"]:
                hit += 1
                self.assertEqual(row["exec"], "UNVERIFIED",
                                 "%s 判不出却记 exec=%s" % (code, row["exec"]))
        self.assertGreater(hit, 0, "这件本应触发「判不出」，判据口径变了要重看")
        self.assertIn("FACING", r["unverified"])

    def test_T9b_predicted_rows_are_marked_unverified(self):
        """面骨比写「预测」→ 不能记成已验证（白模没有骨数，这是算术不是测量）。"""
        p = os.path.join(self.tmp, "pred.obj")
        _box(p)
        r = self._gate("pred.obj")
        row = self._row(r, "FACE_BONE_RATIO")
        self.assertIn("预测", row["detail"])
        self.assertEqual(row["exec"], "UNVERIFIED")
        self.assertIn("FACE_BONE_RATIO", r["unverified"])

    # ── T10 si_split 这件是能用的 ────────────────────────────────
    def test_T10_si_split_separates_same_from_cross(self):
        import contextlib
        import io
        from si import si_split
        p = os.path.join(self.tmp, "sp.obj")
        _two_boxes(p, rot=math.radians(30))
        out = os.path.join(self.tmp, "sp.json")
        with contextlib.redirect_stdout(io.StringIO()):
            si_split.main([p, "--json", out])
        j = json.loads(Path(out).read_text(encoding="utf-8"))
        self.assertGreater(j["cross"], 0)
        self.assertEqual(j["same"], 0)
        self.assertTrue(0.0 <= j["depth_rel_p50"] <= j["depth_rel_rel_max"])


    def test_optional_buried_recheck_keeps_obj_and_glb_gate_unchanged(self):
        import trimesh
        from tools.part import part_peek
        name = self._sheet_in_box("probe.obj", [(0., 0., -.05), (2.6, 0., -.05),
                                                (2.6, 0., .05), (0., 0., .05)])
        p = Path(self.tmp) / name
        _, coords, polygons = part_peek.load_obj(str(p))
        faces = [[x[0] - 1, x[i] - 1, x[i + 1] - 1] for x in polygons for i in range(1, len(x)-1)]
        trimesh.Trimesh(vertices=list(zip(*coords)), faces=faces, process=False).export(str(p.with_suffix(".glb")))
        for path in (p, p.with_suffix(".glb")):
            with self.subTest(ext=path.suffix):
                baseline = g1gate.gate(str(path))
                observed = g1gate.gate(str(path), buried_area_recheck=True)
                diag = observed.pop("buried_area_recheck")
                self.assertEqual(baseline, observed)
                self.assertEqual(diag["candidates"], 1)
                self.assertEqual(diag["pairs"][0]["status"], "below")
                self.assertEqual(diag["pairs"][0]["target_shell_assurance"], "topology_only")
                self.assertEqual(self._row(baseline, "BURIED_SHEET")["level"], "PASS")

    def test_optional_buried_recheck_is_bounded_and_fails_open_for_gate(self):
        import numpy as np
        import core.buried_recheck as br

        tri = np.zeros((12, 3, 3))
        near = [(0.031+j*.001, j, 99, 1.) for j in range(10)]
        with patch.object(br, "recheck", side_effect=ValueError("unreliable")):
            d = g1gate._buried_area_recheck_report(near, lambda _: tri, "OK")
        self.assertEqual(d["candidates"], 10)
        self.assertEqual(d["omitted_pairs"], 2)
        self.assertEqual(d["exec"], "UNVERIFIED")
        self.assertEqual(d["pairs"][0]["source_part"], 9)
        self.assertTrue(all(p["status"] == "measurement_error" for p in d["pairs"]))
        target = np.array([[BOX_V[q[k]-1] for k in (0,i,i+1)] for q in BOX_F for i in (1,2)], dtype=float)
        source = np.array([[[0.,0.,0.],[.5,0.,0.],[0.,.5,0.]]])
        with patch.object(g1gate, "BURIED_RECHECK_MAX_WORK", 0):
            d = g1gate._buried_area_recheck_report(near, lambda i: target if i == 99 else source, "OK")
        self.assertEqual(d["budget_skipped"], 8)
        self.assertEqual(d["work_used"], 0)
        self.assertEqual(d["exec"], "UNVERIFIED")

    def test_buried_budget_only_charges_samples_that_reach_winding(self):
        import numpy as np

        target = np.array([[BOX_V[q[k]-1] for k in (0,i,i+1)] for q in BOX_F for i in (1,2)], dtype=float)
        points = np.array([[0.,0.,0.], [8.,0.,0.], [-5.,-8.,0.]])
        charged = []
        result = g1gate._points_in_closed_shell(points, target, reserve=charged.append)
        np.testing.assert_array_equal(result, [True, False, False])
        self.assertEqual(charged, [len(target)])

    def test_buried_recheck_preserves_first_estimate_when_stage_two_exceeds_budget(self):
        from core import buried_recheck as br

        first = dict(frac=.05, low=.04, high=.06)
        with patch.object(br, "estimate", side_effect=[first, br.BudgetExceeded()]):
            result = br.recheck(None, None, None, .05)
        self.assertEqual(result["status"], "budget_skipped")
        self.assertEqual(result["budget_stage"], 2)
        self.assertEqual(result["first"], first)
        self.assertNotIn("second", result)

    def test_target_audit_flags_self_intersections_and_is_reused(self):
        import numpy as np
        from tools.geometry import self_intersect
        from core import buried_recheck as br

        target = np.array([[BOX_V[q[k]-1] for k in (0,i,i+1)] for q in BOX_F for i in (1,2)], dtype=float)
        source = target[:1]
        near = [(0.047, 0, 99, 1.), (0.048, 1, 99, 2.), (0.049, 2, 88, 1.)]
        sample = dict(status="above", first=dict(frac=.055, low=.052, high=.058))
        real_audit = self_intersect.check_mesh
        def audit(v, t, **kwargs):
            value = real_audit(v, t, **kwargs)
            if audit.calls == 0:
                value.update(status="FAIL", intersection_pairs=7)
            audit.calls += 1
            return value
        audit.calls = 0
        with patch.object(br, "recheck", return_value=sample), \
             patch.object(self_intersect, "check_mesh", side_effect=audit):
            d = g1gate._buried_area_recheck_report(near, lambda i: target if i > 10 else source, "OK")
        self.assertEqual(d["exec"], "UNVERIFIED")
        self.assertEqual(audit.calls, 2)
        self.assertEqual(d["target_audits"], 2)
        self.assertEqual([p["status"] for p in d["pairs"]], ["target_unverified", "above", "above"])
        self.assertEqual(d["pairs"][0]["sampling_status"], "above")
        self.assertEqual(d["pairs"][0]["target_audit"]["intersection_pairs"], 7)
        self.assertEqual(d["pairs"][0]["first"], sample["first"])

    def test_target_audit_never_calls_unbounded_broad_phase(self):
        from tools.geometry import self_intersect

        for budget, stage in ((0, "bucket_memberships"), (100, "bucket_pair_visits")):
            with self.subTest(stage=stage):
                r = self_intersect.check_mesh(BOX_V, BOX_F, max_broad_work=budget)
                self.assertEqual(r["status"], "UNVERIFIED")
                self.assertTrue(r["candidate_overflow"])
                self.assertEqual(r["broad_limit_stage"], stage)
                self.assertEqual(r["candidate_pairs_tested"], 0)
                self.assertFalse(r["candidate_counts_complete"])
        self.assertEqual(self_intersect.check_mesh(BOX_V, BOX_F),
                         self_intersect.check_mesh(BOX_V, BOX_F, max_broad_work=250_000))

    def test_target_audit_rejects_status_without_complete_evidence(self):
        import numpy as np
        from tools.geometry import self_intersect

        target = np.zeros((12,3,3))
        for raw in (dict(status="PASS"), dict(status="UNVERIFIED", candidate_overflow=True)):
            with self.subTest(raw=raw), patch.object(self_intersect, "check_mesh", return_value=raw):
                self.assertEqual(g1gate._buried_target_audit(target)["exec"], "UNVERIFIED")

    def test_optional_buried_resampling_is_deterministic_at_model_scale(self):
        import numpy as np
        from core.buried_recheck import draw, wilson

        tris = np.array([[[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]],
                         [[9., 0., 0.], [15., 0., 0.], [9., 3., 0.]]])
        bbox = np.array([[-2., -2., -2.], [2., 2., 2.]])
        pts, share = draw(tris, bbox, 100, 13)
        q, share_reordered = draw(tris[::-1, ::-1] * 2, bbox * 2, 100, 13)
        np.testing.assert_array_equal(pts * 2, q)
        self.assertEqual(share, share_reordered)
        self.assertAlmostEqual(share, 1 / 19)
        self.assertLessEqual(wilson(100, 100, share)[1], share)

    def test_optional_buried_recheck_cli_writes_additive_json(self):
        import subprocess
        p = Path(self.tmp) / self._sheet_in_box("cli-probe.obj", [
            (0.,0.,-.05), (2.6,0.,-.05), (2.6,0.,.05), (0.,0.,.05)])
        out = Path(self.tmp) / "gate.json"
        proc = subprocess.run([sys.executable, str(HERE / "run.py"), "g1gate", str(p),
                               "--buried-area-recheck", "--json", str(out)],
                              capture_output=True, encoding="utf-8", timeout=25)
        self.assertEqual(proc.returncode, g1gate.gate(str(p))["rc"], proc.stderr)
        data = json.loads(out.read_text())
        self.assertIn("buried_area_recheck", data)
        self.assertEqual(data["buried_area_recheck"]["candidates"], 1)
        self.assertIn("只读", proc.stdout)

    def test_part_triangle_queries_index_polygons_once_and_preserve_fan_order(self):
        import numpy as np

        class CountedFaces(list):
            scans = 0

            def __iter__(self):
                self.scans += 1
                return super().__iter__()

        coords = [(i, i * i, 0) for i in range(8)]
        vc = [0] * 4 + [1] * 4
        raw = [[5, 6, 7], [1, 2, 3, 4], [0, 99, 5, 7, 8], [1, 4, 2]]
        counted = CountedFaces(raw)
        _, _, _, faces, _ = g1gate._mesh_parts(dict(vertex_comp=vc, coords=coords), counted)
        self.assertEqual(0, counted.scans, "不需要三角形时无需分桶")
        for part, fan in [(1, [[4, 5, 6], [4, 6, 7]]),
                          (0, [[0, 1, 2], [0, 2, 3], [0, 3, 1]]),
                          (1, [[4, 5, 6], [4, 6, 7]])]:
            expected = np.asarray(coords)[fan]
            np.testing.assert_array_equal(expected, g1gate._part_tris(faces, coords, vc, part))
        self.assertIsNone(g1gate._part_tris(faces, coords, vc, 8))
        self.assertEqual(1, counted.scans, "多个件不能反复扫描整个模型")

    def test_truncated_self_intersection_never_rules_out_hidden_deep_pair(self):
        # 当前顺序首对约 16 mm，第三对约 68 mm；全量几何不变，只改证据容量。
        _two_boxes(os.path.join(self.tmp, "depth_cap.obj"), s1=.035, s2=.035,
                   rot=.4, off=(.01, .01, .01))
        from tools.geometry import self_intersect
        path = os.path.join(self.tmp, "depth_cap.obj")
        for cap, level, state in ((1, "PASS_WITH_LIMITS", "UNVERIFIED"),
                                  (3, "BLOCKED", "OK"), (1000, "BLOCKED", "OK")):
            raw = self_intersect.check_file(path, max_report=cap)
            with self.subTest(cap=cap), patch.object(g1gate, "SELF_INTERSECT_MAX_EV", cap), \
                    patch.object(self_intersect, "check_file", return_value=raw):
                report = self._gate("depth_cap.obj")
                row = self._row(report, "SELF_INTERSECT")
                self.assertEqual((row["level"], row["exec"]), (level, state), row)
                if cap == 1:
                    self.assertIn("无法排除", row["detail"])
                    self.assertIn("SELF_INTERSECT", report["unverified"])
                    self.assertTrue(row["evidence"])
                elif cap == 3:
                    self.assertIn("至少", row["detail"])
                    self.assertIn("证据被截断", row["detail"])
                else:
                    self.assertNotIn("证据被截断", row["detail"])

    def test_full_depth_summary_survives_small_evidence_budget(self):
        from tools.geometry import self_intersect
        path = os.path.join(self.tmp, "full_bands.obj")
        _two_boxes(path, s1=.035, s2=.035, rot=.4, off=(.01, .01, .01))
        with patch.object(g1gate, "SELF_INTERSECT_MAX_EV", 1000):
            full = self._row(self._gate("full_bands.obj"), "SELF_INTERSECT")
        for cap in (0, 1, 3):
            with self.subTest(cap=cap), patch.object(g1gate, "SELF_INTERSECT_MAX_EV", cap):
                row = self._row(self._gate("full_bands.obj"), "SELF_INTERSECT")
                self.assertEqual(row, full)
        legacy = self_intersect.check_file(path, max_report=1)
        self.assertNotIn("depth_summary", legacy)
        with patch.object(self_intersect, "check_file", return_value=legacy):
            row = self._row(self._gate("full_bands.obj"), "SELF_INTERSECT")
        self.assertEqual(row["exec"], "UNVERIFIED")

    def test_missing_candidate_counts_or_unknown_status_are_unverified(self):
        from tools.geometry import self_intersect

        path = os.path.join(self.tmp, "unexpected.obj")
        _box(path)
        for status in ("PASS", "NEW_UNHANDLED_STATE"):
            raw = {"status": status, "triangles": 12}
            with self.subTest(status=status), patch.object(self_intersect, "check_file", return_value=raw):
                report = self._gate("unexpected.obj")
            row = self._row(report, "SELF_INTERSECT")
            self.assertEqual((row["level"], row["exec"]), ("PASS_WITH_LIMITS", "UNVERIFIED"))


if __name__ == "__main__":
    unittest.main(verbosity=2)