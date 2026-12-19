"""test_sheet.py — 拼图画布（tools/viewer/sheet.py）：数据卡路径、图片格路径、输出尺寸。

来自两个真 bug：数据卡没有 path 导致 KeyError；spec 里 panels 键重复把数据卡覆盖掉。
"""
import json, os, subprocess, sys, tempfile, unittest
from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestPreviewSheet(unittest.TestCase):
    def test_sheet_with_text_card(self):
        with tempfile.TemporaryDirectory() as td:
            for n in ("a", "b", "c"):
                p = os.path.join(td, n + ".png")
                Image.new("RGB", (120, 160), (30, 30, 34)).save(p)
            spec = {"title": "T", "cols": 2,
                    "panels": [{"path": os.path.join(td, "a.png"), "label": "front"},
                               {"path": os.path.join(td, "b.png"), "label": "side"},
                               {"path": os.path.join(td, "c.png"), "label": "back"},
                               {"type": "text", "title": "读数", "label": "数据卡",
                                "lines": ["asset x.blend", "sha16 abcdef"]}],
                    "footer": ["f1", "f2"]}
            sp = os.path.join(td, "s.json")
            json.dump(spec, open(sp, "w"), ensure_ascii=False)
            out = os.path.join(td, "sheet.png")
            r = subprocess.run([sys.executable, os.path.join(HERE, "tools/viewer/sheet.py"),
                                "--spec", sp, "--out", out],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(os.path.isfile(out))
            im = Image.open(out)
            self.assertGreater(im.width, 240)
            self.assertGreater(im.height, 160)


if __name__ == "__main__":
    r = unittest.main(exit=False, verbosity=2).result      # 显式给失败码，别让 selftest 零判别
    sys.exit(0 if r.wasSuccessful() else 1)
