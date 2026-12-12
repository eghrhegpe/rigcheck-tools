# -*- coding: utf-8 -*-
"""test_shot_meta.py — 抬头信息行契约：缺项跳过、时间/sha 在尾部、页脚只加高不裁内容"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from shot import shot_meta as M    # noqa: E402


class MetaLine(unittest.TestCase):

    def test_fields_are_structured_and_line_is_derived_from_them(self):
        f = M.meta_fields(asset="a", verdict="PASS", key="5 images", sha="0123456789abcdef",
                          tool="t", rev="7", when="12-09 21:10")
        self.assertEqual(f["sha8"], "01234567")          # 结构字段也只留 8 位
        self.assertEqual(f["when"], "12-09 21:10")
        line = M.meta_line(asset="a", verdict="PASS", key="5 images",
                           sha="0123456789abcdef", tool="t", rev="7", when="12-09 21:10")
        self.assertIn("sha 01234567", line)
        self.assertEqual(line, "a · PASS · 5 images · sha 01234567 · t rev7 · 12-09 21:10")

    def test_tool_without_rev_is_not_rendered_as_dangling_word(self):
        self.assertEqual(M.meta_line(asset="a", tool="eyediag"),
                         "a · eyediag · %s" % M.when_string())   # 工具在、rev 不悬空
    def test_full_order(self):
        s = M.meta_line(asset="鞍马小春", verdict="WARN", key="max 22.2mm",
                        sha="8ba8cc77deadbeef", tool="shot_turnaround", rev="5",
                        when="12-09 20:12")
        assert s.split(" · ")[:4] == ["鞍马小春", "WARN", "max 22.2mm", "sha 8ba8cc77"]
        self.assertIn("shot_turnaround rev5", s)
        self.assertTrue(s.endswith("12-09 20:12"))

    def test_missing_parts_are_skipped_not_faked(self):
        s = M.meta_line(asset="x", verdict="", key="", sha="", tool="", rev="")
        # 时间恒在（图离开会话后「什么时候渲的」是必需信息），其余缺项不许占位
        self.assertEqual(len(s.split(" · ")), 2)
        self.assertNotIn("sha", s)          # 没有 sha 就不许出现 sha 字样
        self.assertNotIn("rev", s)

    def test_short_sha_is_truncated(self):
        self.assertTrue(M.meta_line(sha="abcdef0123456789").startswith("sha abcdef01"))

    def test_sha8_missing_file_is_empty(self):
        self.assertEqual(M.sha8("/no/such/file.bin"), "")


class Footer(unittest.TestCase):
    def test_footer_grows_height_and_keeps_pixels(self):
        from PIL import Image
        src = Image.new("RGB", (64, 48), (255, 255, 255))
        out = M.footer(src, "甲 · PASS", "乙 · rev5")
        self.assertEqual(out.width, 64)
        self.assertGreater(out.height, 48)
        self.assertEqual(out.getpixel((5, 5)), (255, 255, 255))

    def test_empty_text_returns_same(self):
        from PIL import Image
        src = Image.new("RGB", (16, 16))
        self.assertIs(M.footer(src, "", ""), src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
