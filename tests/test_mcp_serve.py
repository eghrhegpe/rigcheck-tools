# -*- coding: utf-8 -*-
"""mcp_serve 的回归：工具检索 / evidence 表查询 / 出图转调 / 桥转调 / 内存 MCP 客户端。

负控重点：
  · 空关键词 / 无命中要给用法而不是抛错；
  · 缺列的表头要拒答（不能把「列名不对」当成 0 对命中悄悄放行）；
  · 阈值是严格大于（>13 不含 13.000）；
  · 未知 bridge 子命令与断连路径都返回可读文字，不抛 traceback。
"""
import asyncio
import csv
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import mcp_serve as M  # noqa: E402


def _write_csv(d, rows, name="pairs.csv"):
    p = os.path.join(d, name)
    cols = ["pair", "part_a", "part_b", "face_a", "face_b", "old_depth_mm", "true_depth_w_mm"]
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for i, r in enumerate(rows):
            w.writerow([i] + list(r))
    return p


_ROWS = [
    # part_a, part_b, face_a, face_b, old, w
    (4, 0, 10, 11, 22.0, 21.5),
    (0, 4, 12, 13, 8.0, 18.5),
    (1, 6, 14, 15, 9.0, 13.0),   # 正好 13 → min_w_mm=13 不含
    (15, 0, 16, 17, 14.0, 3.5),
]


class TestToolsSearch(unittest.TestCase):
    def test_hit(self):
        out = M.tools_search("mesh_figure", limit=5)
        self.assertIn("mesh_figure", out.splitlines()[1])

    def test_and_tokens(self):
        out = M.tools_search("截面 高亮", limit=5)
        self.assertIn("mesh_figure", out)

    def test_empty_and_miss(self):
        self.assertIn("用法", M.tools_search(""))
        self.assertIn("无命中", M.tools_search("绝不存在的词条zzz"))


class TestClearancePairs(unittest.TestCase):
    def test_filter_and_percentiles(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            p = _write_csv(d, _ROWS)
            o = json.loads(M.clearance_pairs(p, part=4, min_w_mm=13.0, limit=5))
            self.assertEqual(o["matched_pairs"], 2)
            self.assertAlmostEqual(o["w_max_mm"], 21.5)
            self.assertEqual(o["top"][0]["face_a"], 10)
            o2 = json.loads(M.clearance_pairs(p, part=None, min_w_mm=13.0, limit=5))
            self.assertEqual(o2["matched_pairs"], 2)   # 13.0 被严格大于排除
            o3 = json.loads(M.clearance_pairs(p, part=0, min_w_mm=0.0, limit=5))
            self.assertEqual(o3["matched_pairs"], 3)

    def test_missing_file_and_columns(self):
        self.assertIn("找不到", M.clearance_pairs("/no/such/file.csv"))
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "bad.csv")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("a,b\n1,2\n")
            self.assertIn("表头缺列", M.clearance_pairs(p))


class TestTransitive(unittest.TestCase):
    def test_mesh_figure_usage(self):
        self.assertIn("用法", M.mesh_figure(""))

    def test_bridge_unknown(self):
        self.assertIn("未知", M.blender_bridge("nope"))

    def test_bridge_down(self):
        out = M.blender_bridge("ping", timeout=0.3)
        self.assertTrue(("连不上" in out) or ("status" in out))


class TestMcpInMemory(unittest.TestCase):
    def test_list_and_call(self):
        try:
            from fastmcp import Client
        except Exception:
            self.skipTest("fastmcp 不可用")
        srv = M.build_server()

        async def run():
            async with Client(srv) as c:
                names = sorted(t.name for t in await c.list_tools())
                self.assertEqual(names, ["rigcheck_blender_bridge", "rigcheck_clearance_pairs",
                                         "rigcheck_mesh_figure", "rigcheck_tools_search"])
                r = await c.call_tool("rigcheck_tools_search", {"keyword": "mesh_figure", "limit": 3})
                self.assertIn("mesh_figure", str(r.content))
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()