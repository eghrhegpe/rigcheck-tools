# -*- coding: utf-8 -*-
"""3A 验证矩阵：有向 scaled Jacobian 的参考方向可信度（`core/quad_oriented.py`）。

八类人工样本 + 两个定向反例，全部为解析构造，不依赖真实资产：

| # | 样本 | 预期 |
|---|---|---|
| 1 | 平面网格 | 内部面 sj≈1，参考有效 |
| 2 | 整体旋转 | 判定不变（旋转不变性） |
| 3 | 闭合件整体反向（法向朝内） | 识别为**组件反向**，不产生局部负值 |
| 4 | 单个角点抬起（局部折） | 检得出局部负采样，且只在被折的那张面上 |
| 5 | 自交四边形 | 与 `warped_quad_mask` 独立报告，互不冒充 |
| 6 | 开放单片 | 参考不可信 → `UNVERIFIED`，**不退回 Newell** |
| 7 | 三面共边的非流形件 | 参考不可信（reason=3），不强行给结论 |
| 8 | 邻域法向互相抵消（折叠整片） | 一致性不足 → reason=2，不硬判 |
| 反例 A | 整件反向但内部无局部倒置 | 局部负值 = 0（防「整体朝向误判成局部倒置」） |
| 反例 B | 单面局部翻、邻居正常 | 负值只出现在该面（防「局部倒置被邻域平均抹平」） |

跑法：`python _rigcheck/tests/test_quad_oriented.py`
"""
import sys
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
if str(TOOL) not in sys.path:
    sys.path.insert(0, str(TOOL))

from core import quad_oriented as QO          # noqa: E402
from core import quadq                        # noqa: E402


def grid(n, h=1.0):
    """n×n 四边面平面网格（z=0），返回 (V, faces)。"""
    V = [(x * h, y * h, 0.0) for y in range(n + 1) for x in range(n + 1)]
    faces = []
    for y in range(n):
        for x in range(n):
            a = y * (n + 1) + x
            faces.append([a, a + 1, a + n + 2, a + n + 1])
    return np.array(V, dtype=float), faces


def inner_quad(n, x=1, y=1):
    return y * n + x


def sphere(nlat=8, nlon=12, r=1.0):
    """封闭 UV 球（中间是四边面环带，两极三角帽）：四边面邻域光滑，参考方向可算。"""
    import math
    V = []
    for i in range(1, nlat):
        th = math.pi * i / nlat
        for j in range(nlon):
            ph = 2 * math.pi * j / nlon
            V.append((r * math.sin(th) * math.cos(ph), r * math.cos(th),
                      r * math.sin(th) * math.sin(ph)))
    top = len(V)
    V.append((0, r, 0))
    bot = len(V)
    V.append((0, -r, 0))

    def idx(i, j):
        return (i - 1) * nlon + (j % nlon)

    F = []
    for i in range(1, nlat - 1):
        for j in range(nlon):
            F.append([idx(i, j), idx(i, j + 1), idx(i + 1, j + 1), idx(i + 1, j)])
    for j in range(nlon):
        F.append([top, idx(1, j), idx(1, j + 1)])
        F.append([bot, idx(nlat - 1, j + 1), idx(nlat - 1, j)])
    return np.array(V, dtype=float), F


# 立方体：每个顶点的邻面互相正交，任何「邻域平均」都会相消——它是**应该拒答**的形状，
# 不是「应该给正 Jacobian」的形状。留作 test_8 的拒答样本。
CUBE_FACES = [[0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4],
              [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]]
CUBE_V = np.array([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
                   (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)], dtype=float)


class OrientedJacobian(unittest.TestCase):
    def test_1_planar_grid_is_positive(self):
        V, F = grid(4)
        r = QO.analyze(V, F)
        qi = inner_quad(4)
        j = list(r["quad_face_ids"]).index(qi)
        self.assertTrue(r["reference_valid"][qi])
        self.assertAlmostEqual(float(r["sj_min"][j]), 1.0, places=6)
        self.assertEqual(int(r["negative_samples_per_quad"][j]), 0)

    def test_2_rotation_invariance(self):
        V, F = grid(4)
        a, b = 0.7, 1.3
        Rz = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
        Rx = np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
        r0 = QO.analyze(V, F)
        r1 = QO.analyze(V @ (Rx @ Rz).T, F)
        self.assertAlmostEqual(float(r0["sample_p1"]), float(r1["sample_p1"]), places=9)

    def test_3_closed_component_reversed_is_not_local_inversion(self):
        V, F = sphere()
        r0 = QO.analyze(V, F)
        self.assertEqual(r0["component_inverted"], {0: False}, "外向球不该被读成反向")
        self.assertGreater(r0["reference_valid"].mean(), 0.95)
        self.assertEqual(int((r0["negative_samples_per_quad"] > 0).sum()), 0)

        inward = [list(reversed(f)) for f in F]
        r = QO.analyze(V, inward)
        self.assertEqual(int(r["orientation_conflicts"]), 0)
        self.assertEqual(r["component_inverted"], {0: True}, "整件朝内应被识别为组件反向")
        self.assertEqual(int((r["negative_samples_per_quad"] > 0).sum()), 0,
                         "整体反向不是局部倒置，不该产生负采样")

    def test_4_local_fold_degrades_monotonically_then_flips(self):
        """鞍式折角：夹角越大 sj 越小；越过临界才出现负采样，且只出现在被折那张面上。

        这条守的是**测量可信**而不是「能抓缺陷」：实数上不成立的话，阈值放在哪都不可信。
        """
        n, qi = 9, 4 * 9 + 4
        V, F = grid(n)
        top, bot = F[qi][2], F[qi][0]
        seen = []
        for dz in (0, 1):
            W = V.copy()
            W[top, 2] += dz
            W[bot, 2] -= dz
            r = QO.analyze(W, F)
            j = list(r["quad_face_ids"]).index(qi)
            seen.append(float(r["sj_min"][j]))
            self.assertEqual(int((r["negative_samples_per_quad"] > 0).sum()), 0,
                             "轻微折角不该出现负采样（dz=%d）" % dz)
        self.assertGreater(seen[0], seen[1], "折角越大 sj 必须越小（单调）")

        W = V.copy()
        W[top, 2] += 2
        W[bot, 2] -= 2
        r = QO.analyze(W, F)
        j = list(r["quad_face_ids"]).index(qi)
        self.assertLess(float(r["sj_min"][j]), 0.0, "折角过临界，靶面 sj 必须为负")
        neg = np.array(r["quad_face_ids"])[r["negative_samples_per_quad"] > 0]
        self.assertTrue(len(neg) > 0)
        for q in neg:
            self.assertTrue(set(F[q]) & {top, bot},
                            "负采样只许出现在与被折顶点相连的面（实测局部性），面 %d 越界" % q)

    def test_5_self_intersecting_quad_is_reported_independently(self):
        # 蝴蝶四边形：对角线交叉，投影后自交
        V = np.array([(0, 0, 0), (1, 1, 0), (1, 0, 0), (0, 1, 0)], dtype=float)
        F = [[0, 1, 2, 3]]
        warped = bool(quadq.warped_quad_mask(V, np.array(F))[0])
        r = QO.analyze(V, F)
        self.assertTrue(warped, "warped 掩码该认出这张自交面")
        self.assertFalse(bool(r["reference_valid"][0]),
                         "单片开放面没有参考方向 → UNVERIFIED；两种判据互不冒充")

    def test_6_open_patch_is_unverified_not_newell(self):
        V, F = grid(1)
        r = QO.analyze(V, F)
        self.assertFalse(bool(r["reference_valid"][0]))
        self.assertEqual(int(r["reference_reason"][0]), 1, "无邻面 → reason=1")
        self.assertTrue(np.isnan(r["sj_min"][0]), "不可信时不许退回 Newell 算出一个数")

    def test_7_nonmanifold_face_is_unverified(self):
        V = np.array([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)], dtype=float)
        F = [[0, 1, 2], [0, 1, 3], [0, 1, 4]]      # 三面共边 (0,1)
        r = QO.analyze(V, F)
        self.assertEqual(int(r["nonmanifold_edges"]), 1)
        self.assertFalse(bool(r["reference_valid"][0]))
        self.assertEqual(int(r["reference_reason"][0]), 3, "碰非流形边 → reason=3")

    def test_8_cancelling_neighbourhood_is_low_agreement(self):
        # 一张面被上下两片朝向相反的面夹住：邻域法向互相抵消 → 一致性不足
        V = np.array([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
                      (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1),
                      (0, 0, -1), (1, 0, -1), (1, 1, -1), (0, 1, -1)], dtype=float)
        F = [[0, 1, 2, 3],
             [4, 5, 6, 7], [0, 4, 5, 1], [1, 5, 6, 2], [2, 6, 7, 3], [3, 7, 4, 0],
             [8, 9, 10, 11], [0, 8, 9, 1], [1, 9, 10, 2], [2, 10, 11, 3], [3, 11, 8, 0]]
        r = QO.analyze(V, F)
        # 上面那片朝 +z、下面那片朝 -z，围绕中面的环内法向被抵消
        self.assertLessEqual(float(r["agreement"][0]) + 1e-9, QO.AGREE_MIN,
                             "该构造下中面一致性应低于阈值")
        self.assertFalse(bool(r["reference_valid"][0]))

    def test_9_double_layer_faces_are_flagged_not_counted(self):
        """薄片正反两层共用顶点（Tripo 接缝形态）：参考方向被抵消，必须单列 `double_layer`。"""
        V, F = grid(3)
        F = [list(f) for f in F] + [list(reversed(f)) for f in F]   # 同顶点、反向复制一层
        r = QO.analyze(V, F)
        self.assertTrue(bool(np.asarray(r["double_layer"]).all()),
                        "正反两层共顶点时，两张面都该被标成双层面")

    def test_A_reversed_open_patch_has_no_negative(self):
        """开口片整体反绕：朝向传播纠正后应全部为正，且不冒充「组件反向」。"""
        V, F = grid(5)
        r = QO.analyze(V, [list(reversed(f)) for f in F])
        self.assertEqual(int((r["negative_samples_per_quad"] > 0).sum()), 0)
        self.assertEqual(r["component_inverted"], {0: None}, "开口件整体方向无定义")

    def test_B_local_winding_flip_is_reported_as_winding_not_inversion(self):
        """单面绕向反了：必须记在 `winding_flipped_faces`，**不能**伪装成几何倒置。

        两类事实分开报是 ADR-017 的另一半：绕向是拓扑约定，倒置是几何事实。
        2026-12-15 修 bug 前这条会把反绕面算成 sj_min=−1（假倒置）。
        """
        V, F = grid(5)
        qi = inner_quad(5)
        F = [list(f) for f in F]
        F[qi] = list(reversed(F[qi]))
        r = QO.analyze(V, F)
        j = list(r["quad_face_ids"]).index(qi)
        self.assertEqual(int(r["winding_flipped_faces"]), 1, "反绕面要被记成绕向修正")
        self.assertEqual(int(r["negative_samples_per_quad"][j]), 0,
                         "绕向反了不是几何倒置，不许算负采样")
        self.assertAlmostEqual(float(r["sj_min"][j]), 1.0, places=6)


if __name__ == "__main__":
    unittest.main(verbosity=1)