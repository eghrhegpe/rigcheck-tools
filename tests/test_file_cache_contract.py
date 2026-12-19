"""文件缓存契约：同进程「读 → 改文件 → 再读」必须拿到新结论（2026-12-13）。

为什么单独立一个文件：这类缺陷不会让任何生产路径崩，只会让**测试假绿**——
`_TREES` 曾让"改完文件再扫仍是旧结果"，`test_baseline_only_blocks_increase` 因此红；
反过来，任何"先扫后改再扫"的用例都会静默通过。尺子自己撒谎比判据错更危险。

契约三条：
  A. 按文件元数据或内容摘要缓存，AST 必须识别保留时间戳的等长编辑；
  B. 读不到的文件**不许写负缓存**（否则文件后来出现永远读不到）；
  C. 不得只按路径做 key（本条由 A 的行为用例反证，不做 AST 扫描，避免误报）。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import toollint as T          # noqa: E402
from infrastructure.lint import toollint_rules as R    # noqa: E402


class BpyCache(unittest.TestCase):
    """toollint._BPY_CACHE / _BPY_TOP_CACHE（本轮补的两处，此前漏在清单外）。"""

    def test_missing_then_created(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.py"
            self.assertFalse(T._imports_bpy(p))        # 不存在
            p.write_text("import bpy\n", encoding="utf-8")
            self.assertTrue(T._imports_bpy(p), "负缓存把'文件后来出现'挡住了")

    def test_content_change_invalidates(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.py"
            p.write_text("import bpy\n", encoding="utf-8")
            self.assertTrue(T._imports_bpy(p))
            p.write_text("import os\n", encoding="utf-8")
            self.assertFalse(T._imports_bpy(p), "改成非 bpy 后仍返回旧值")

    def test_top_variant_same_contract(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.py"
            p.write_text("def f():\n    import bpy\n", encoding="utf-8")
            self.assertFalse(T._imports_bpy_top(p))    # 函数内延迟 import 不算顶层
            p.write_text("import bpy\n", encoding="utf-8")
            self.assertTrue(T._imports_bpy_top(p))

    def test_no_negative_cache_entry(self):
        with tempfile.TemporaryDirectory() as d:
            before = len(T._BPY_CACHE)
            T._imports_bpy(Path(d) / "nope.py")
            self.assertEqual(len(T._BPY_CACHE), before, "读不到的文件被记进了缓存")


class TreeCache(unittest.TestCase):
    """toollint_rules._tree_of：先扫、改、再扫。"""

    def test_equal_length_edit_with_restored_timestamp(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "probe.py"
            p.write_text("open('x')", encoding="utf-8")
            before = p.stat()
            self.assertEqual(len(R.open_without_with(p.parent)), 1)
            p.write_text("read('x')", encoding="utf-8")
            os.utime(p, ns=(before.st_atime_ns, before.st_mtime_ns))
            self.assertEqual(R.open_without_with(p.parent), [])

    def test_tree_refreshed_after_edit(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.py"
            p.write_text("def f():\n    try:\n        g()\n    except KeyError:\n        pass\n",
                         encoding="utf-8")
            self.assertEqual(len(R.except_pass(Path(d))), 1)
            p.write_text("def f():\n    try:\n        g()\n    except KeyError:\n        pass\n"
                         "    try:\n        h()\n    except KeyError:\n        pass\n",
                         encoding="utf-8")
            self.assertEqual(len(R.except_pass(Path(d))), 2, "第二次扫拿到旧 AST")


class CriteriaCache(unittest.TestCase):
    """判据 json 缓存（anim_verdict / skirt_* / limits / repair_router 同型）。"""

    def test_limits_crit_reloads(self):
        import json
        from infrastructure.registry import limits
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "probe.json"
            p.write_text(json.dumps({"params": {}, "rules": {}}), encoding="utf-8")
            limits.crit("probe", str(p))
            p.write_text(json.dumps({"params": {"x": 1}, "rules": {}}), encoding="utf-8")
            got = limits.crit("probe", str(p))
            self.assertEqual(dict(getattr(got, "params", {}) or {}), {"x": 1},
                             "改判据文件后仍读到旧对象")

    def test_repair_router_reloads(self):
        import json
        from tools.weight import repair_router
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "routes.json"
            p.write_text(json.dumps({"signatures": {}, "routes": []}), encoding="utf-8")
            repair_router.table(str(p))
            p.write_text(json.dumps({"signatures": {"s": [{"id": "r"}]}, "routes": [{"id": "r"}]}),
                         encoding="utf-8")
            self.assertEqual(repair_router.route_ids("s", str(p)), ["r"],
                             "改路由表后仍读到旧表")


if __name__ == "__main__":
    unittest.main()
