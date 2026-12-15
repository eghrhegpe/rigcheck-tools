"""test_orient_audit.py — 面级朝向审计的四分类负控（3A-2 验收条件）。

每条用例回答一个具体问题：这个分类会不会**在该红的时候红、在该判不了的时候判不了**。
合成夹具全部是几十面的小件，纯 stdlib 写 OBJ，`orient_audit.audit()` 直吃。

  ① 正控      完美立方体 → 6 面全 ORIENTED_VALID，覆盖率 100%
  ② 单面翻    一个面反绕 → 恰好 1 面 INVERTED（不是 5 面，也不是 6 面）
  ③ 整壳里朝外 全反绕 → 6 面 INVERTED + shell_inside_out=1（全局缺陷单列）
  ④ 交汇点    两壳共面（非流形边）→ 候选记 FLIP_AT_JUNCTION，**不计入** INVERTED
  ⑤ 距离≠拓扑  两个壳相距 0.05 mm 但无共享顶点 → 不得因为「挨得近」被降级为交汇点
  ⑥ 开放片   单张四边面没有邻面 → FLIP_UNRESOLVED（判不了就说判不了）
  ⑦ 蝴蝶结面  自交四边面 → Jacobian 采点抓到 folded
  ⑧ 覆盖率    判不了的面必须让 coverage_ratio 掉下来（防止「翻转数下降只因排除面积变大」）
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import rigcheck_util  # noqa: E402

rigcheck_util.ensure_utf8_stdio()
import orient_audit as OA  # noqa: E402

CUBE_V = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
          (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
CUBE_F = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]


def _write(path, verts, faces):
    lines = ["v %.6f %.6f %.6f" % tuple(v) for v in verts]
    lines += ["f " + " ".join(str(i + 1) for i in fc) for fc in faces]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


class OrientAudit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="oa_")

    def _p(self, name):
        return os.path.join(self.tmp, name)

    def _audit(self, verts, faces, name="t.obj"):
        _write(self._p(name), verts, faces)
        return OA.audit(self._p(name))

    def test_T1_cube_is_all_valid(self):
        r = self._audit(CUBE_V, CUBE_F)
        self.assertEqual(r["classes"][OA.C_VALID], 6)
        self.assertEqual(r["classes"][OA.C_INVERT], 0)
        self.assertEqual(r["coverage_ratio"], 1.0)
        self.assertEqual(r["shell_inside_out_count"], 0)

    def test_T2_one_reversed_face_is_exactly_one(self):
        f = list(CUBE_F)
        f[0] = tuple(reversed(f[0]))
        r = self._audit(CUBE_V, f)
        self.assertEqual(r["classes"][OA.C_INVERT], 1, r["classes"])
        self.assertEqual(r["classes"][OA.C_VALID], 5)
        self.assertEqual(r["evidence"]["inverted"][0]["face"], 0)

    def test_T3_inward_shell_is_global_not_per_face(self):
        f = [tuple(reversed(x)) for x in CUBE_F]
        r = self._audit(CUBE_V, f)
        self.assertEqual(r["shell_inside_out_count"], 1)
        self.assertEqual(r["classes"][OA.C_INVERT], 6)
        self.assertIn("里朝外", r["evidence"]["inverted"][0]["reason"])

    def test_T4_shared_face_is_junction_not_inverted(self):
        """两个立方体**共用同一张面**（顶点共享）→ 该面四条边各被 4 面共享＝非流形。

        交汇点上的翻转候选记 FLIP_AT_JUNCTION，不计入 INVERTED——这正是 46 条翻转边
        全部落在非流形顶点 0.1 mm 内的那种情形。
        """
        v = list(CUBE_V) + [(3, -1, -1), (3, 1, -1), (3, 1, 1), (3, -1, 1)]   # 8..11
        f = list(CUBE_F)                                                    # 第一个壳
        f += [(1, 2, 6, 5),                                                 # 共用面（复制一份反向）
              (1, 8, 9, 2), (2, 9, 10, 6), (6, 10, 11, 5), (5, 11, 8, 1),
              (8, 11, 10, 9)]
        r = self._audit(v, f)
        self.assertGreater(r["nonmanifold_edges"], 0, r)
        self.assertGreaterEqual(r["junction_touching_faces"], 1)
        self.assertEqual(r["classes"][OA.C_INVERT], 0, r["classes"])

    def test_T5_distance_is_not_topology(self):
        """两个壳相距 0.00005（0.05 mm）但无共享顶点：贴近 ≠ 交汇，真倒置必须照样报。"""
        v = list(CUBE_V) + [(x + 2.00005, y, z) for x, y, z in CUBE_V]
        f = list(CUBE_F)
        f2 = [(a + 8, b + 8, c + 8, d + 8) for a, b, c, d in CUBE_F]
        f2[0] = tuple(reversed(f2[0]))
        r = self._audit(v, f + f2)
        self.assertEqual(r["nonmanifold_edges"], 0)
        self.assertEqual(r["classes"][OA.C_AT_JUNC], 0)
        self.assertEqual(r["classes"][OA.C_INVERT], 1)

    def test_T6_lonely_sheet_is_unresolved(self):
        v = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
        r = self._audit(v, [(0, 1, 2, 3)], name="sheet.obj")
        self.assertEqual(r["classes"][OA.C_UNRESOLVED], 1)
        self.assertEqual(r["coverage_ratio"], 0.0)

    def test_T7_bowtie_quad_is_folded(self):
        """对角交叉的四边形：Newell 法向近似为零，靠采点 Jacobian 才抓得到。"""
        v = [(0, 0, 0), (1, 1, 0), (1, 0, 0), (0, 1, 0)]
        r = self._audit(v, [(0, 1, 2, 3)], name="bow.obj")
        self.assertEqual(r["jacobian"]["folded_quads"], 1, r["jacobian"])

    def test_T8_unresolved_drags_coverage_down(self):
        """一个正常立方体 + 两张孤立片：覆盖率必须 <1 —— 这是防止「少报靠排除」的闸。"""
        v = list(CUBE_V) + [(0, 0, 5), (1, 0, 5), (1, 1, 5), (0, 1, 5),
                            (0, 0, 7), (1, 0, 7), (1, 1, 7), (0, 1, 7)]
        f = list(CUBE_F) + [(8, 9, 10, 11), (12, 13, 14, 15)]
        r = self._audit(v, f)
        self.assertEqual(r["classes"][OA.C_UNRESOLVED], 2)
        self.assertLess(r["coverage_ratio"], 1.0)
        self.assertAlmostEqual(r["coverage_ratio"], 6 / 8, places=6)


if __name__ == "__main__":
    unittest.main(verbosity=2)