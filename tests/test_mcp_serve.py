# -*- coding: utf-8 -*-
"""mcp_serve 的回归：工具检索 / evidence 表查询 / 出图转调 / 桥转调 / 注解与结构化输出 / 内存 MCP 客户端。

负控重点：
  · 空关键词 / 无命中 / 缺文件 / 缺列都要 ok=False + error 文案（MCP 层转成 ToolError），不抛裸异常；
  · 阈值是严格大于（>13 不含 13.000）；
  · 分页 offset 与 truncated 一致；
  · 四个工具都带注释且 readOnlyHint 与「会不会写盘/改场景」一致（前两个只读，mesh_figure 只写 --out，桥可改场景）；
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
from agent import agent_api as A  # noqa: E402
from tools.rig import mcp_serve as SRV  # noqa: E402


def _write_csv(d, rows, name="pairs.csv"):
    p = os.path.join(d, name)
    cols = ["pair", "part_a", "part_b", "face_a", "face_b", "old_depth_mm", "true_depth_w_mm"]
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for i, r in enumerate(rows):
            w.writerow([i] + list(r))
    return p


_V = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0), (0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10)]
_Q = [(1, 4, 3, 2), (5, 6, 7, 8), (1, 2, 6, 5), (2, 3, 7, 6), (3, 4, 8, 7), (4, 1, 5, 8)]


def _write_two_cube_obj(d):
    """两个相交立方体（错位 5mm）：两个壳 → si_split 应给出 cross>0。"""
    p = os.path.join(d, "two.obj")
    with open(p, "w", encoding="utf-8") as fh:
        for off in ((0, 0, 0), (5, 5, 5)):
            for x, y, z in _V:
                fh.write("v %.6f %.6f %.6f\n" % ((x + off[0]) * 0.001, (y + off[1]) * 0.001, (z + off[2]) * 0.001))
        for base in (0, 8):
            for q in _Q:
                fh.write("f " + " ".join(str(i + base) for i in q) + "\n")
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
        o = A.tools_search("mesh_figure", limit=5)
        self.assertTrue(o["ok"])
        self.assertEqual(o["hits"][0]["name"], "mesh_figure")

    def test_and_tokens(self):
        o = A.tools_search("截面 高亮", limit=5)
        self.assertTrue(o["ok"])
        self.assertIn("mesh_figure", [h["name"] for h in o["hits"]])

    def test_empty_and_miss(self):
        o = A.tools_search("")
        self.assertFalse(o["ok"])
        self.assertIn("用法", o["error"])
        o2 = A.tools_search("绝不存在的词条zzz")
        self.assertFalse(o2["ok"])
        self.assertIn("无命中", o2["error"])

    def test_synonym_negation_family_docs(self):
        # 同义词扩展 + 排除词：穿模→clearance/intersect；-层叠 滤掉层叠相关
        o = A.tools_search("穿模 -层叠", limit=10)
        self.assertTrue(o["ok"])
        self.assertIn("self_intersect", [h["name"] for h in o["hits"]])
        self.assertTrue(all("层叠" not in h["purpose"] for h in o["hits"]))
        # 文档标题也进检索面（docs 字段）
        self.assertTrue(o.get("docs"))
        self.assertTrue(all(d["path"].endswith(".md") for d in o["docs"]))
        # family 限定族
        o2 = A.tools_search("cluster", family="skirt", limit=30)
        self.assertTrue(o2["ok"])
        self.assertTrue(all(h["file"].startswith("skirt/") for h in o2["hits"]))
        # 防干扰：短 ASCII 'py' 不再把全仓 .py 工具全召回
        o3 = A.tools_search("py", limit=100)
        if o3["ok"]:
            self.assertLess(o3["total"], 100)

    def test_pagination(self):
        o = A.tools_search("mesh", limit=2, offset=0)
        self.assertTrue(o["ok"])
        self.assertLessEqual(o["shown"], 2)
        self.assertEqual(o["truncated"], o["shown"] < o["total"])
        if o["total"] > 2:
            o2 = A.tools_search("mesh", limit=2, offset=2)
            self.assertEqual(o2["offset"], 2)
            self.assertNotEqual(o["hits"][0]["name"], o2["hits"][0]["name"])


class TestClearancePairs(unittest.TestCase):
    def test_filter_and_percentiles(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_csv(d, _ROWS)
            o = A.clearance_pairs(p, part=4, min_w_mm=13.0, limit=5)
            self.assertTrue(o["ok"])
            self.assertEqual(o["matched_pairs"], 2)
            self.assertAlmostEqual(o["w_max_mm"], 21.5)
            self.assertEqual(o["top"][0]["face_a"], 10)
            o2 = A.clearance_pairs(p, part=None, min_w_mm=13.0, limit=5)
            self.assertEqual(o2["matched_pairs"], 2)   # 13.0 被严格大于排除
            o3 = A.clearance_pairs(p, part=0, min_w_mm=0.0, limit=5)
            self.assertEqual(o3["matched_pairs"], 3)
            o4 = A.clearance_pairs(p, min_w_mm=0.0, limit=1, offset=2)
            self.assertEqual(o4["offset"], 2)
            self.assertEqual(len(o4["top"]), 1)
            self.assertTrue(o4["truncated"])

    def test_missing_file_and_columns(self):
        o = A.clearance_pairs("/no/such/file.csv")
        self.assertFalse(o["ok"])
        self.assertIn("找不到", o["error"])
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "bad.csv")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("a,b\n1,2\n")
            o2 = A.clearance_pairs(p)
            self.assertFalse(o2["ok"])
            self.assertIn("表头缺列", o2["error"])


class TestTransitive(unittest.TestCase):
    def test_mesh_figure_usage(self):
        o = A.mesh_figure("")
        self.assertFalse(o["ok"])
        self.assertIn("用法", o["error"])

    def test_mesh_figure_help(self):
        o = A.mesh_figure("--help")
        self.assertIn("rc", o)

    def test_bridge_unknown(self):
        o = A.blender_bridge("nope")
        self.assertFalse(o["ok"])
        self.assertIn("未知", o["error"])

    def test_bridge_down(self):
        o = A.blender_bridge("ping", timeout=0.3)
        self.assertFalse(o["ok"])
        self.assertIn("连不上", o["error"])


class TestSiTools(unittest.TestCase):
    def test_si_split_cross_positive(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_two_cube_obj(d)
            o = A.si_split(p)
            self.assertTrue(o["ok"], o.get("error"))
            self.assertEqual(o["rc"], 0)
            self.assertGreater(o["summary"].get("cross", 0), 0)
            self.assertIn("top_pairs", o["summary"])

    def test_si_cluster_structure(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_two_cube_obj(d)
            out = os.path.join(d, "out")
            o = A.si_cluster(p, outdir=out)
            self.assertTrue(o["ok"], o.get("error"))
            self.assertEqual(o["outdir"], out)
            for k in ("raw_pairs", "clusters", "part_pairs", "unclassified"):
                self.assertIn(k, o["summary"])
            self.assertTrue(os.path.exists(os.path.join(out, "cluster_evidence.json")))

    def test_missing_obj(self):
        o = A.si_split("/no/such.obj")
        self.assertFalse(o["ok"])
        self.assertIn("找不到 OBJ", o["error"])
        o2 = A.si_cluster("/no/such.obj")
        self.assertFalse(o2["ok"])


class TestRunAndEvidence(unittest.TestCase):
    def test_run_whitelist_reject(self):
        for bad in ("deliver", "gate", "g1gate", "serve"):
            o = A.run_subcmd(bad)
            self.assertFalse(o["ok"])
            self.assertIn("白名单", o["error"])

    def test_run_subcmd_readonly(self):
        o = A.run_subcmd("symbols", "mesh_figure --json")
        self.assertTrue(o["ok"])
        self.assertEqual(o["rc"], 0)
        self.assertIn("mesh_figure", o["stdout"])

    def test_evidence_index(self):
        # 用临时 rigcheck-assets 树测口径（CI 资源区是 --sparse 只落 说明.md，没有 .work）
        import shutil
        from pathlib import Path
        root = tempfile.mkdtemp()
        old = A.ROOT
        try:
            d = os.path.join(root, "rigcheck-assets", "char", ".work", "s3_probe_demo")
            os.makedirs(d)
            for n in ("a.csv", "b.json", "c.png", "d.md", "e.txt"):
                with open(os.path.join(d, n), "w", encoding="utf-8") as fh:
                    fh.write("x")
            os.makedirs(os.path.join(root, "rigcheck-assets", "char", ".work", "unrelated"))
            A.ROOT = Path(root)
            o = A.evidence_index()
        finally:
            A.ROOT = old
            shutil.rmtree(root, ignore_errors=True)
        self.assertTrue(o["ok"])
        self.assertEqual(o["count"], 1)
        for e in o["entries"]:
            self.assertIn("dir", e)
            self.assertEqual(e["counts"], {"csv": 1, "json": 1, "png": 1, "md": 1})
            self.assertEqual(e["key_files"], ["a.csv", "b.json", "d.md"])


class TestSpecsAndServer(unittest.TestCase):
    def test_annotations_shape(self):
        specs = A.tool_specs()
        self.assertEqual(len(specs), 8)
        for s in specs:
            for k in ("title", "readOnlyHint", "openWorldHint"):
                self.assertIn(k, s["annotations"])
        by = {s["name"]: s["annotations"] for s in specs}
        self.assertTrue(by["rigcheck_tools_search"]["readOnlyHint"])
        self.assertTrue(by["rigcheck_clearance_pairs"]["readOnlyHint"])
        self.assertFalse(by["rigcheck_mesh_figure"]["readOnlyHint"])
        self.assertFalse(by["rigcheck_mesh_figure"]["destructiveHint"])
        self.assertFalse(by["rigcheck_blender_bridge"]["readOnlyHint"])
        self.assertTrue(by["rigcheck_blender_bridge"]["destructiveHint"])

    def test_ledger_resource_is_json(self):
        import json
        d = json.loads(A.ledger_resource())
        self.assertGreater(d["count"], 500)
        s = json.loads(A.ledger_summary())
        self.assertEqual(s["count"], d["count"])

    def test_in_memory_client(self):
        try:
            from fastmcp import Client
        except Exception:
            self.skipTest("fastmcp 未安装（可选本地依赖 requirements-local，CI 没装）")
        srv = SRV.build_server()

        async def run():
            async with Client(srv) as c:
                tools = await c.list_tools()
                self.assertEqual(sorted(t.name for t in tools),
                                 ["rigcheck_blender_bridge", "rigcheck_clearance_pairs",
                                  "rigcheck_docs_search", "rigcheck_mesh_figure",
                                  "rigcheck_run", "rigcheck_si_cluster",
                                  "rigcheck_si_split", "rigcheck_tools_search"])
                byname = {t.name: t for t in tools}
                self.assertTrue(byname["rigcheck_tools_search"].annotations.readOnlyHint)
                self.assertFalse(byname["rigcheck_blender_bridge"].annotations.readOnlyHint)
                self.assertTrue(byname["rigcheck_tools_search"].outputSchema)
                r = await c.call_tool("rigcheck_tools_search", {"keyword": "mesh_figure", "limit": 3})
                self.assertIn("mesh_figure", str(r.structured_content))
                self.assertIn("mesh_figure", str(r.content))
                # 失败路径：应抛 ToolError（isError），不是空结果
                with self.assertRaises(Exception) as ctx:
                    await c.call_tool("rigcheck_clearance_pairs", {"csv_path": "/no/such.csv"})
                self.assertIn("找不到", str(ctx.exception))
                res = await c.list_resources()
                self.assertIn("rigcheck://ledger/summary", [str(x.uri) for x in res])
                self.assertIn("rigcheck://evidence/index", [str(x.uri) for x in res])
                pr = await c.list_prompts()
                self.assertIn("clearance_review", [x.name for x in pr])
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()