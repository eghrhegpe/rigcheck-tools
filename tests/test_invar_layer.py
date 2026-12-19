"""test_invar_layer.py — 分层判定网（2026-12-03，纯 stdlib）。

资产拆成「不变量层（参考图 + 生成源）」与「工作层（绑定件）」两个物理根之后，
status 必须在两个根上给出不同、但都不撒谎的结论：

1. **full**：交付指针缺 = 红 `DELIVERABLE_MISSING`（工作树丢件仍是事故）。
2. **invar**（仓根有 `.invar-only`）：交付指针缺 = 分层定义，不报红，只记 `out_of_layer`，
   交付列显示「层外」。判据靠标记文件，不靠路径猜测。
3. **invar 不许变成静音**：生成源指针缺仍然是红 `GEN_SRC_MISSING`——豁免只给交付件。
4. **invar 下 `说明.md` 指向交付目录不算悬空**；同一份文档在 full 下算悬空。

第 2 与第 3 条是一对反向断言：只测「红变少」会放过「把整套判据关掉」的假修复。

跑法：python _rigcheck\\run.py selftest --only invar_layer
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.registry import status_scan  # noqa: E402

ASSET = "测试资产"


def _tree(marker: bool):
    """一个最小资产：有生成源 obj、asset.json 指交付件、说明.md 指交付件。"""
    td = tempfile.TemporaryDirectory()
    root = Path(td.name)
    a = root / ASSET
    (a / "三视图").mkdir(parents=True)
    gen = a / "主服装" / "生成源（tripo3d-p2）"
    gen.mkdir(parents=True)
    (gen / "a.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
    (a / "asset.json").write_text(json.dumps({
        "asset": "t", "status": "S5",
        "files": {"glb": "绑定成品/t_school_v4.glb",
                  "gen_obj": "主服装/生成源（tripo3d-p2）/a.obj"},
    }, ensure_ascii=False), encoding="utf-8")
    (a / "说明.md").write_text("# 测试资产\n\n- 成品：绑定成品/t_school_v4.glb\n", encoding="utf-8")
    if marker:
        (root / status_scan.INVAR_MARK).write_text("", encoding="utf-8")
    return td, root


def _codes(doc):
    return [f["code"] for a in doc["assets"] for f in a["flags"]]


class T1_Full层交付缺失是红(unittest.TestCase):
    def test_red(self):
        td, root = _tree(marker=False)
        with td:
            doc = status_scan.scan_tree(root)
        self.assertFalse(doc["invar"])
        self.assertIn("DELIVERABLE_MISSING", _codes(doc))
        self.assertEqual(doc["red"], 1)
        self.assertEqual(doc["assets"][0]["out_of_layer"], 0)


class T2_不变量层不报交付红(unittest.TestCase):
    def test_no_red(self):
        td, root = _tree(marker=True)
        with td:
            doc = status_scan.scan_tree(root)
        self.assertTrue(doc["invar"])
        codes = _codes(doc)
        self.assertNotIn("DELIVERABLE_MISSING", codes)
        self.assertEqual(doc["red"], 0, codes)
        self.assertEqual(doc["assets"][0]["out_of_layer"], 1)
        # 交付列必须说「层外」，不能显示成「缺」（那是让人去修一个不该存在的件）
        text = status_scan.render(doc)
        self.assertIn("不变量层", text)
        self.assertIn("层外", text)


class T3_豁免只给交付件(unittest.TestCase):
    def test_gen_src_still_red(self):
        td, root = _tree(marker=True)
        with td:
            (root / ASSET / "主服装" / "生成源（tripo3d-p2）" / "a.obj").unlink()
            doc = status_scan.scan_tree(root)
        codes = _codes(doc)
        self.assertIn("GEN_SRC_MISSING", codes)
        self.assertEqual(doc["red"], 1, codes)


class T4_说明md指向交付目录(unittest.TestCase):
    def test_dangling_by_layer(self):
        td, root = _tree(marker=True)
        with td:
            invar_md = status_scan.scan_md_pointers(root, invar=True)
            full_md = status_scan.scan_md_pointers(root, invar=False)
        self.assertEqual([ref for d in invar_md for ref in
                          [m["ref"] for m in d["misses"]] if "绑定成品" in ref], [])
        self.assertTrue(any("绑定成品" in m["ref"]
                            for d in full_md for m in d["misses"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
