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

import json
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
from tools.geometry import orient_audit as OA  # noqa: E402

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

def _grid(n, m, z=0.0, step=1.0):
    """n×m 四边面网格（开放片），顶点按行优先，面绕序统一为 +Z。"""
    v, f = [], []
    for j in range(m + 1):
        for i in range(n + 1):
            v.append((i * step, j * step, z))
    for j in range(m):
        for i in range(n):
            a = j * (n + 1) + i
            f.append((a, a + 1, a + n + 2, a + n + 1))
    return v, f


class OrientAuditFixtures(unittest.TestCase):
    """T9–T13：这一组不是四分类的口径题，而是**这套读数能不能被信**的题。

    起因：v4 报出 777 面倒置、5 块连片，而它的闭合壳「里朝外」是 0。要么是整片反绕，
    要么是判据在开放片上不成立。要分辨，只能拿已知真值的夹具把判据本身按住。
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="oaf_")

    def _audit(self, verts, faces, name="t.obj"):
        _write(os.path.join(self.tmp, name), verts, faces)
        return OA.audit(os.path.join(self.tmp, name))

    def test_T9_seed_order_never_changes_the_answer(self):
        """面序/顶点序换一遍，结论必须逐位相同——种子由「faces[0]」定，但规范化只能认体积。

        这条防的是最阴的一类误报：倒置块占到壳的 44% 时，播种落在块内还是块外，
        传播出来的「翻哪边」正好相反；若没有体积兜底，读数会随文件里面的排列漂移。
        """
        f = [tuple(reversed(x)) for x in CUBE_F[1:]] + [CUBE_F[0]]   # 5 面反 + 1 面正
        base = self._audit(CUBE_V, f, "a.obj")
        rot = f[3:] + f[:3]                                          # 换种子
        rot = [tuple(list(x)[k:] + list(x)[:k]) for k, x in enumerate(rot)]  # 换面内起点
        other = self._audit(CUBE_V, rot, "b.obj")
        self.assertEqual(base["classes"][OA.C_INVERT], other["classes"][OA.C_INVERT])
        self.assertEqual(base["classes"][OA.C_INVERT], 5, base["classes"])
        self.assertEqual(base["shell_inside_out_count"], other["shell_inside_out_count"])

    def test_T10_open_sheet_block_reversal_is_counted_exactly(self):
        """开放片里翻一块（3×3 于 6×6）：必须正好 9 面，且判据只能给「相对」结论。

        这是 v4 那种形态的等价夹具：整片不是闭合壳，绝对朝向无定义，
        能说的只有「这 9 面与同片其余面相反」。9 面必须是 9，不能是「整片 36 面」。
        """
        v, f = _grid(6, 6)
        for j in range(1, 4):
            for i in range(1, 4):
                k = j * 6 + i
                f[k] = tuple(reversed(f[k]))
        r = self._audit(v, f, "sheet.obj")
        self.assertEqual(r["classes"][OA.C_INVERT], 9, r["classes"])
        self.assertEqual(r["inverted_patches"]["max"], 9, r["inverted_patches"])
        self.assertEqual(r["shell_inside_out_count"], 0)
        self.assertEqual(r["coverage_ratio"], 1.0)

    def test_T11_consistent_open_sheet_has_zero_inverted(self):
        v, f = _grid(6, 6)
        r = self._audit(v, f, "ok.obj")
        self.assertEqual(r["classes"][OA.C_INVERT], 0, r["classes"])
        self.assertEqual(r["classes"][OA.C_VALID], 36)

    def test_T12_exact_half_is_unresolved_not_majority(self):
        """开放片 2 面里 1 面反：多数票没有意义，必须判不了，而不是随便挑一边。"""
        v, f = _grid(2, 1)
        f[0] = tuple(reversed(f[0]))
        r = self._audit(v, f, "half.obj")
        self.assertEqual(r["classes"][OA.C_UNRESOLVED], 2, r["classes"])
        self.assertEqual(r["classes"][OA.C_INVERT], 0)
        self.assertEqual(r["coverage_ratio"], 0.0)

    def test_T13_closed_shell_with_fin_keeps_volume_judgement(self):
        """已知缺口：闭合壳带非流形鳍片 + 整壳反绕 → 当前读不出来（钉现状）。

        为什么明知有缺口还保留降级：交汇点上的面「哪面是参考」不唯一（用户裁决），
        让体积判据覆盖它们会把 AT_JUNC 改判成 INVERTED（T4 实测误转 5 面）。
        两条诉求冲突，3A 取保守侧；3B 要的是「先按件剔掉交汇面，再对余下纯流形子壳
        算体积」——那才是既不错判也不漏判的写法。
        """
        v = list(CUBE_V) + [(2, 0, 0), (2, 1, 0), (2, 1, 1), (2, 0, 1)]      # 8..11 鳍片
        f = [tuple(reversed(x)) for x in CUBE_F]                              # 整壳反绕
        f += [(1, 2, 9, 8), (2, 6, 10, 9), (6, 5, 11, 10), (5, 1, 8, 11), (8, 9, 10, 11)]
        r = self._audit(v, f, "fin.obj")
        self.assertGreater(r["nonmanifold_edges"], 0, r)
        # 已知缺口（3B 待办，不是合格证明）：闭合壳一旦碰非流形边就降级成多数票，
        # 于是「整壳反绕」会被读成「多数正常」。这里把现状钉住，等哪天补上体积判据，
        # 这条会红——红才是进步。
        self.assertEqual(r["classes"][OA.C_INVERT], 0, r["classes"])
        self.assertEqual(r["shell_inside_out_count"], 0, r)

class OrientAuditSubshell(unittest.TestCase):
    """T14–T19：3B（先摘交汇面、再按纯流形子壳定参考）的验收条件。

    与 3A 的区别只有一处，但它在根上：3A 的「件」把交汇面也算进去，带非流形边的闭合壳
    只能降级成多数票（T13 缺口）；3B 把交汇面整件摘掉，剩下的纯流形子壳闭合的才用体积。
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="oas_")

    def _audit(self, verts, faces, name="t.obj"):
        _write(os.path.join(self.tmp, name), verts, faces)
        return OA._audit_subshell(os.path.join(self.tmp, name))

    def test_T14_reversed_closed_shell_is_global(self):
        """闭合壳整体反绕 + 远处一张独立鳍片：壳判"整壳里朝外"，鳍片单独判，互不牵连。"""
        v = list(CUBE_V) + [(5, 0, 0), (6, 0, 0), (6, 1, 0), (5, 1, 0)]
        f = [tuple(reversed(x)) for x in CUBE_F] + [(8, 9, 10, 11)]
        r = self._audit(v, f)
        self.assertEqual(r["shell_inside_out_count"], 1, r)
        self.assertEqual(r["classes"][OA.C_INVERT], 6, r["classes"])
        self.assertEqual(r["junction_candidate_count"], 0)
        self.assertEqual(r["verdict"], "MEASURED_ONLY")

    def test_T15_open_patch_five_of_six_never_says_shell_inside_out(self):
        """开放片 5 面反、1 面正：只能按多数票报那 1 面，绝不能报「整壳反向」。"""
        v, f = _grid(6, 1)
        for k in range(5):
            f[k] = tuple(reversed(f[k]))
        r = self._audit(v, f, "open.obj")
        self.assertEqual(r["shell_inside_out_count"], 0, r)
        self.assertEqual(r["classes"][OA.C_INVERT], 1, r["classes"])

    def test_T16_tie_is_unresolved_not_valid_not_inverted(self):
        """参考方向平局（开放片 2 面各占一半）→ FLIP_UNRESOLVED。

        它是「判不了」，既不许算正常，也不许算倒置。合成夹具暂时只能造平局，
        真实冲突样本用 v4（84 处参考冲突）做集成核对，见矩阵 §5.4c。
        """
        v, f = _grid(2, 1)
        f[0] = tuple(reversed(f[0]))
        r = self._audit(v, f, "tie.obj")
        self.assertEqual(r["classes"][OA.C_UNRESOLVED], 2, r["classes"])
        self.assertEqual(r["classes"][OA.C_INVERT], 0)
        self.assertEqual(r["classes"][OA.C_VALID], 0)

    def test_T17_distance_is_not_junction(self):
        """两壳相距 0.05 mm 但无共享顶点：junction 计数必须为 0，第二壳的倒置照样报。"""
        v = list(CUBE_V) + [(x + 2.00005, y, z) for x, y, z in CUBE_V]
        f = list(CUBE_F)
        f2 = [(a + 8, b + 8, c + 8, d + 8) for a, b, c, d in CUBE_F]
        f2[0] = tuple(reversed(f2[0]))
        r = self._audit(v, f + f2, "near.obj")
        self.assertEqual(r["junction_candidate_count"], 0, r)
        self.assertEqual(r["classes"][OA.C_INVERT], 1, r["classes"])

    def test_T18_junction_faces_are_isolated_not_converted(self):
        """立方体带一张鳍片（非流形边）：交汇面必须被摘成 AT_JUNC，不许转成 INVERTED。

        3A 的老写法让体积判据覆盖带非流形边的件，实测把 5 面误转成 INVERTED（T4）；
        3B 先摘后判，这里要求 INVERTED 归零、交汇面留下计数。
        """
        v = list(CUBE_V) + [(2, 0, 0), (2, 1, 0), (2, 1, 1), (2, 0, 1)]
        f = [tuple(reversed(x)) for x in CUBE_F]
        f += [(1, 2, 9, 8), (2, 6, 10, 9), (6, 5, 11, 10), (5, 1, 8, 11), (8, 9, 10, 11)]
        r = self._audit(v, f, "fin.obj")
        self.assertGreater(r["nonmanifold_edges"], 0, r)
        self.assertGreaterEqual(r["classes"][OA.C_AT_JUNC], 4, r["classes"])
        self.assertEqual(r["classes"][OA.C_INVERT], 0, r["classes"])
        self.assertEqual(r["shell_inside_out_count"], 0, r)

    def test_T19_bowtie_still_caught_in_subshell_mode(self):
        """蝴蝶结面在 3B 下仍靠 3×3 采样抓到，不因「换个管线」漏掉几何折面。"""
        v = [(0, 0, 0), (1, 1, 0), (1, 0, 0), (0, 1, 0)]
        r = self._audit(v, [(0, 1, 2, 3)], "bow.obj")
        self.assertEqual(r["jacobian"]["folded_quads"], 1, r["jacobian"])

    # ── T22 公开契约：face_codes() 的返回体不许悄悄变形 ──
    def test_T22_face_codes_contract(self):
        """`face_codes()` 是跨文件契约（orient_components 吃它分块）。

        钉三件事：① 必带 face_codes，长度等于面数（码位错位会让块边界整体位移，比抛错危险）；
        ② 字符集只许 V/I/J/U（码表改了而契约没跟 = 下游静默读错）；③ 带 orient_rev，
        口径一升版，下游能拒绝旧快照而不是「拿新代码解释旧数」。
        """
        v = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
        path = os.path.join(self.tmp, "cube_contract.obj")
        _write(path, v, CUBE_F)
        r = OA.face_codes(path)
        self.assertEqual(len(r["face_codes"]), r["faces"])
        self.assertTrue(set(r["face_codes"]) <= set(OA.CODE_OF_CLASS.values()))
        self.assertEqual(r["orient_rev"], OA.ORIENT_REV)
        self.assertEqual(r["verdict"], "MEASURED_ONLY")
        # 码表与类名一一对应，反向表不许漏项
        self.assertEqual(set(OA.CLASS_OF_CODE.values()), set(OA.CLASSES))

    # ── T23 参考强度：覆盖率 ≠ 绝对参考覆盖 ──
    def test_T23_absolute_reference_ratio_separates_volume_from_majority(self):
        """闭合壳能给绝对朝向，开放片只能给相对一致——这两个数必须分开报。

        起因：四版 coverage_ratio 都在 99.7%，读者会以为「几乎全部有绝对参考」；
        实测只有 7.7–12.2% 的面拿到体积参考。把两个数合成一个就是这次要防的事。
        """
        v = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
        path = os.path.join(self.tmp, "cube_ref.obj")
        _write(path, v, CUBE_F)
        r = OA.face_codes(path)
        self.assertEqual(r["absolute_reference_face_ratio"], 1.0, r["reference_faces"])
        self.assertEqual(r["reference_faces"]["volume"], 6)

        q = os.path.join(self.tmp, "quad_ref.obj")
        _write(q, [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [(0, 1, 2, 3)])
        r2 = OA.face_codes(q)
        self.assertEqual(r2["absolute_reference_face_ratio"], 0.0)
        self.assertEqual(r2["reference_faces"]["majority"], 1)

    def test_T24_reference_scope_marks_relative_only(self):
        """绝对参考占比为 0 时结论强度必须降为 RELATIVE_ONLY。

        实测背景：丛雨校服/神刀服、茉子校服 4 都是 0.000（一个闭合纯流形子壳都没有），
        特莉波卡四版 0.0766–0.1220。0 的件里「倒置 0 个」只能读成「没有线索」，
        不能读成「朝向正确」——所以这个标签不是修饰，它决定结论能怎么写。
        """
        q = os.path.join(self.tmp, "open_scope.obj")
        _write(q, [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [(0, 1, 2, 3)])
        r = OA.face_codes(q)
        self.assertEqual(r["reference_scope"], "RELATIVE_ONLY")
        v = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
        c = os.path.join(self.tmp, "closed_scope.obj")
        _write(c, v, CUBE_F)
        self.assertEqual(OA.face_codes(c)["reference_scope"], "ABSOLUTE_AVAILABLE")

    def test_T25_faces_json_path_is_really_written(self):
        """`--faces-json out.json` 必须真的写出那个文件。

        曾经的实现只把参数当布尔开关（逐面码跟着 `--json` 落盘），名字写着路径、行为是布尔。
        这类「名不副实」在 CLI 上最贵：脚本里写完就去读文件，读到的是上一次的旧内容。
        """
        v = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
        src = os.path.join(self.tmp, "cube_cli.obj")
        _write(src, v, CUBE_F)
        full = os.path.join(self.tmp, "full.json")
        codes = os.path.join(self.tmp, "codes.json")
        rc = OA.main([src, "--subshell", "--json", full, "--faces-json", codes])
        self.assertEqual(rc, 0)
        d = json.loads(Path(codes).read_text(encoding="utf-8"))
        self.assertEqual(len(d["face_codes"]), d["faces"])
        self.assertEqual(d["orient_rev"], OA.ORIENT_REV)
        self.assertEqual(set(d["face_codes"]) <= set(OA.CODE_OF_CLASS.values()), True)

    def test_T26_intersect_counts_only_agreed_faces(self):
        """`intersect=True` 只数两口径都判倒置的面。

        背景：v4 的 3A 777 / 3B 773 差 4，交集却只有 475——302 平反 + 298 新判对冲。
        所以「硬证据」必须按交集算，不能按任一总数算。
        """
        v = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
        path = os.path.join(self.tmp, "cube_flip1.obj")
        _write(path, v, [tuple(reversed(CUBE_F[0]))] + CUBE_F[1:])
        r = OA.face_codes(path, intersect=True)
        d = r["inverted_by_confidence_faces"]
        self.assertEqual(d["both"], 1, d)                 # 单面反绕两口径都该看到
        self.assertEqual(r["inverted_intersect_faces"], 1)
        self.assertAlmostEqual(r["inverted_intersect_ratio"], 1 / 6, places=5)
        self.assertEqual(d["both"] + d["only_3a"] + d["only_3b"],
                         max(r["classes"][OA.C_INVERT], 0) + d["only_3a"])

    def test_T22b_codes_match_classes(self):
        """逐面码与 classes 计数必须自洽：I 的个数 == classes['INVERTED_FACE']。"""
        v = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
        path = os.path.join(self.tmp, "cube_codes.obj")
        _write(path, v, [tuple(reversed(CUBE_F[0]))] + CUBE_F[1:])
        r = OA.face_codes(path)
        self.assertEqual(r["face_codes"].count("I"), r["classes"][OA.C_INVERT])
        self.assertEqual(r["face_codes"].count("V"), r["classes"][OA.C_VALID])


if __name__ == "__main__":
    unittest.main(verbosity=2)