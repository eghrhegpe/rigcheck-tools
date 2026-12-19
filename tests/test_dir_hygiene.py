#!/usr/bin/env python3
"""dir_hygiene 的自证：三档存活判定不能含糊。

## 为什么要这三档

2026-12-13 第一次跑，311 个根脚本被判「无引用」——全是误报。原因：
本仓的 blender_script 不靠 import，全在 `rigcheck_tools.py` 的台账里以
`{"file": "add_toe_bones.py"}` 注册。只看 import 会把半个仓库判死。

修完再跑又出 0 个，说明「不带引号的裸出现」（多半是注释）也把文件救活了，
那也是误报——注释里提一句文件名，删了没人崩。

所以拆三档，各有各的处置：
- import / 带引号引用  → live，挪位置必断
- 只有裸文本出现       → mention_only，最可能是死文件
- 完全没有             → dead
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from infrastructure.ci import dir_hygiene as DH  # noqa: E402


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def w(self, name, text):
        (self.tmp / name).write_text(text, encoding="utf-8")

    def test_layout_adds_up(self):
        self.w("a.py", "x = 1\n")
        self.w("readme.md", "hi\n")
        (self.tmp / "sub").mkdir()
        L = DH.layout(self.tmp)
        self.assertEqual(3, L["entries"])
        self.assertEqual(2, L["flat_files"])
        self.assertEqual(1, L["flat_py"])
        self.assertEqual(1, L["dirs"])

    def test_name_split_detected_automatically(self):
        for d in ("part", "parts"):
            (self.tmp / d).mkdir()
            (self.tmp / d / "x.py").write_text("x=1\n", encoding="utf-8")
        split = DH.name_split(self.tmp)
        self.assertEqual(1, len(split))
        self.assertEqual(("part", "parts"), (split[0]["single"], split[0]["plural"]))

    def test_three_tiers(self):
        self.w("lib_a.py", "y = 2\n")
        self.w("user_b.py", "from lib_a import y\n")          # lib_a 被 import
        self.w("tbl.py", 'REG = {"file": "quoted_c.py"}\n')   # quoted_c 带引号引用
        self.w("quoted_c.py", "z = 3\n")
        self.w("note_only_d.py", "d = 4\n")
        self.w("mentions.py", "# 见 note_only_d.py 的说明\n")  # 裸出现
        self.w("lonely_e.py", "q = 5\n")                       # 无人提及

        refs, _ = DH.referenced_modules(self.tmp)
        blob = DH.text_blob(self.tmp)
        r = DH.orphans(self.tmp, refs, blob)

        # live 至少含 lib_a(import) / tbl(自己无引用但被别的引用?) — 只断言明确的
        names = {i["file"] for i in r["mention_only"]} | {i["file"] for i in r["dead"]}
        self.assertNotIn("lib_a.py", names, "被 import 的不能算死")
        self.assertNotIn("quoted_c.py", names, "带引号引用的不能算死")
        self.assertIn("note_only_d.py", names, "只有裸文本出现的必须进候选")
        self.assertIn("lonely_e.py", names, "完全无引用的必须进候选")
        self.assertIn("lonely_e.py", {i["file"] for i in r["dead"]})

    def test_self_reference_does_not_count(self):
        """文件里 docstring 写自己的名字，不算被引用。"""
        self.w("selfref_f.py", '"""selfref_f.py — 自己说自己。"""\nx = 1\n')
        refs, _ = DH.referenced_modules(self.tmp)
        r = DH.orphans(self.tmp, refs, DH.text_blob(self.tmp))
        # 它必须出现在候选里，而不是 live
        self.assertIn("selfref_f.py",
                      {i["file"] for i in r["dead"] + r["mention_only"]})

    def test_quoted_reference_from_ledger_keeps_file_live(self):
        """台账写法 `{"file": "blender_x.py"}` 必须能让 blender_x 存活。"""
        self.w("tools.py", 'T = {"x": {"file": "blender_x.py", "runner": "blender_script"}}\n')
        self.w("blender_x.py", "print(1)\n")
        refs, _ = DH.referenced_modules(self.tmp)
        r = DH.orphans(self.tmp, refs, DH.text_blob(self.tmp))
        self.assertNotIn("blender_x.py", {i["file"] for i in r["dead"] + r["mention_only"]})


if __name__ == "__main__":
    unittest.main(verbosity=2)
