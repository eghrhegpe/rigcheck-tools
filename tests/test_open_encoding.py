"""test_open_encoding.py — 规则 30：文本 open 无 encoding（locale 依赖）。"""
import sys, tempfile, unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.lint import toollint_rules as T


class OpenEncoding(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def w(self, name, text):
        (self.root / name).write_text(text, encoding="utf-8")

    def test_text_open_without_encoding_flagged(self):
        self.w("a.py", "def f(p):\n    return open(p).read()\n")
        self.assertEqual([h[0] for h in T.open_no_encoding(self.root)], ["a.py"])

    def test_with_encoding_clean(self):
        self.w("b.py", "def f(p):\n    return open(p, encoding='utf-8').read()\n")
        self.assertEqual(T.open_no_encoding(self.root), [])

    def test_binary_mode_clean(self):
        self.w("c.py", "def f(p):\n    return open(p, 'rb').read()\n")
        self.assertEqual(T.open_no_encoding(self.root), [])

    def test_mode_kwarg_respected(self):
        self.w("d.py", "def f(p):\n    return open(p, mode='rt')\n")
        self.assertEqual(len(T.open_no_encoding(self.root)), 1)


if __name__ == "__main__":
    unittest.main()
