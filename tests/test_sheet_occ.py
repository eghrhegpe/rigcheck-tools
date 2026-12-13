# -*- coding: utf-8 -*-
"""协作表写入的 OCC 负控（2026-12-13）

本轮三次真实事故（按行号盲写）：
    ① 覆盖 #6 drop 门行；② 把表头「依赖/阻塞」写成「需用户点头」；③ #10 被挤掉。
本文件逐条造出这些形状，证明「主键寻址 + 列级 CAS」会拒写并点名，而不是静默覆盖。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from core import sheet_occ as O  # noqa: E402

HEADER = ["#", "摸排项", "优先级", "成本", "状态", "依赖/阻塞"]
ROWS = [
    HEADER,
    ["1", "45° 改判", "高", "低", "待裁决", "需用户点头"],
    ["2", "历史否决复核", "高", "中", "已完成", "无"],
    ["3", "全动作族", "高", "高", "阻塞", "缺动作素材"],
    ["6", "drop 门口径", "中", "低", "未开始", "需用户定口径"],
    ["7", "拉伸判据重构", "高", "中", "已完成", "剩余：回填"],
    ["10", "穿零门", "中", "低", "未开始", "工具已就绪"],
]


def snap(rows, rid, cols="ABCDEF"):
    idx, _ = O.index_by_id(rows)
    _, row = idx[rid]
    return O.row_hash(O._pick(row, cols))


class TestIndex(unittest.TestCase):
    def test_ids_are_stable_across_row_shift(self):
        """别人在我上面插了一行：行号变了，主键寻址仍落对行。"""
        grown = ROWS[:2] + [["", "", "", "", "", ""]] + ROWS[2:]
        idx, _ = O.index_by_id(grown)
        self.assertEqual(idx["2"][0], 4, "插入行后 #2 应挪到第 4 行")
        self.assertEqual(idx["2"][1][1], "历史否决复核", "定位到的内容必须是 #2")

    def test_duplicate_id_is_conflict(self):
        rows = ROWS + [["2", "重复的 #2", "高", "中", "未开始", ""]]
        idx, dup = O.index_by_id(rows)
        self.assertEqual(dup, ["2"])


class TestPlanCas(unittest.TestCase):
    def test_write_with_matching_hash(self):
        edits = [{"id": "7", "cols": ["E", "F"], "values": ["已完成（22 例）", "剩余：回填"]}]
        expect = {"7": snap(ROWS, "7", cols="EF")}
        p = O.plan(ROWS, edits, expect)
        self.assertTrue(p["ok"], p["conflicts"])
        self.assertEqual(p["targets"]["7"], 6)

    def test_someone_else_changed_same_cells_blocks(self):
        """事故形状 ②：我读到后有人改了同一行 → 必须拒写，不许覆盖。"""
        rows2 = [list(r) for r in ROWS]
        rows2[5][4] = "别人刚改成了进行中"
        edits = [{"id": "7", "cols": ["E"], "values": ["已完成"]}]
        p = O.plan(rows2, edits, {"7": snap(ROWS, "7")})
        self.assertFalse(p["ok"])
        self.assertIn("已被他人改动", p["conflicts"][0]["why"])

    def test_other_column_change_does_not_block(self):
        """别人改了 B 列不挡我改 E 列——列级 CAS，不是行级。"""
        rows2 = [list(r) for r in ROWS]
        rows2[5][1] = "拉伸判据重构（改名）"
        edits = [{"id": "7", "cols": ["E"], "values": ["已完成"]}]
        p = O.plan(rows2, edits, {"7": snap(ROWS, "7", cols="E")})
        self.assertTrue(p["ok"], p["conflicts"])

    def test_deleted_row_blocks(self):
        """事故形状 ①：主键被删 → 拒写（不许把内容写到别人身上）。"""
        rows2 = [r for r in ROWS if r[0] != "6"]
        edits = [{"id": "6", "cols": ["E"], "values": ["未开始"]}]
        p = O.plan(rows2, edits, {"6": "whatever"})
        self.assertFalse(p["ok"])
        self.assertIn("主键不存在", p["conflicts"][0]["why"])

    def test_missing_expect_blocks(self):
        p = O.plan(ROWS, [{"id": "1", "cols": ["F"], "values": ["需用户点头"]}], {})
        self.assertFalse(p["ok"])
        self.assertIn("没带期望哈希", p["conflicts"][0]["why"])

    def test_header_is_not_an_id(self):
        """表头行没有 ID，任何按 ID 的写入都不会落到表头上（事故形状 ②）。"""
        p = O.plan(ROWS, [{"id": "依赖/阻塞", "cols": ["F"], "values": ["需用户点头"]}], {"依赖/阻塞": "x"})
        self.assertFalse(p["ok"])
        self.assertEqual(p["targets"], {})


class TestApplyAndVerify(unittest.TestCase):
    def _io(self, rows):
        state = {"rows": [list(r) for r in rows], "writes": []}

        def reader():
            return [list(r) for r in state["rows"]]

        def writer(row_idx, values, cols):
            state["writes"].append((row_idx, values, cols))
            for k, v in enumerate(values):
                state["rows"][row_idx - 1][O.col_indexes(cols)[k]] = v

        return state, reader, writer

    def test_apply_success_then_verify(self):
        state, rd, wr = self._io(ROWS)
        expect = {"7": snap(ROWS, "7", cols="EF")}
        res = O.apply_expect(rd, wr, [{"id": "7", "cols": ["E", "F"], "values": ["已完成", "剩余：回填"]}], expect)
        self.assertTrue(res["ok"], res)
        self.assertEqual(state["writes"][0][0], 6)

    def test_conflict_writes_nothing(self):
        state, rd, wr = self._io(ROWS)
        rows2 = [list(r) for r in ROWS]
        rows2[5][4] = "进行中"
        state["rows"] = rows2
        res = O.apply_expect(rd, wr, [{"id": "7", "cols": ["E"], "values": ["已完成"]}],
                             {"7": snap(ROWS, "7", cols="E")})
        self.assertFalse(res["ok"])
        self.assertEqual(state["writes"], [], "冲突时不许有半笔写入")

    def test_verify_catches_writer_lying(self):
        """write 接口说成功但内容没落（比如写错了 sheet）→ 写后校验必须报。"""
        rows = [list(r) for r in ROWS]
        state = {"rows": rows}

        def reader(): return [list(r) for r in state["rows"]]
        def writer(row_idx, values, cols): pass     # 什么都不做

        res = O.apply_expect(reader, writer,
                             [{"id": "7", "cols": ["E"], "values": ["已完成（22 例）"]}],
                             {"7": snap(ROWS, "7", cols="E")})
        self.assertFalse(res["ok"])
        self.assertIn("与预期不一致", res["verify"][0]["why"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
