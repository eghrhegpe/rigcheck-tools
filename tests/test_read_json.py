"""test_read_json.py — `read_json` 取代 `json.load(open(p))`（2026-12-12）。"""
import json, sys, tempfile, unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from rigcheck_util import read_json


class ReadJson(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_utf8_chinese_roundtrip(self):
        p = self.d / "a.json"
        p.write_text(json.dumps({"部位": "裙摆"}, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(read_json(p)["部位"], "裙摆")

    def test_missing_raises_by_default(self):
        with self.assertRaises(FileNotFoundError):
            read_json(self.d / "none.json")

    def test_missing_returns_explicit_default(self):
        self.assertEqual(read_json(self.d / "none.json", default={}), {})

    def test_truncated_json_raises(self):
        p = self.d / "bad.json"
        p.write_text('{"a": 1', encoding="utf-8")
        with self.assertRaises(json.JSONDecodeError):
            read_json(p)


if __name__ == "__main__":
    unittest.main()
