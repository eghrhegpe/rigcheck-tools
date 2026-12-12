"""test_readout_hostile.py — 拿恶意/破损读数攻击读写两端（2026-12-12）。

攻击面：NaN/Infinity（非合法 JSON）、截断、BOM、重复键、超长数字、空文件、二进制垃圾、
非 UTF-8 字节、路径是目录、超深嵌套。要求：**要么读对，要么大声失败**，不许静默给半份。
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from rigcheck_util import read_json, write_json


class WriteSide(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_nan_refused_by_default(self):
        with self.assertRaises(ValueError):
            write_json(self.d / "nan.json", {"gap": float("nan")})

    def test_infinity_refused_by_default(self):
        with self.assertRaises(ValueError):
            write_json(self.d / "inf.json", {"gap": float("inf")})

    def test_nan_opt_in_still_writes_invalid_json(self):
        p = self.d / "nan_ok.json"
        write_json(p, {"gap": float("nan")}, allow_nan=True)
        self.assertIn("NaN", p.read_text(encoding="utf-8"))

    def test_normal_numbers_and_none_fine(self):
        p = self.d / "ok.json"
        write_json(p, {"a": 1e308, "b": None, "c": -0.0, "d": 2**63})
        self.assertEqual(read_json(p)["d"], 2**63)


class ReadSide(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def _w(self, name, data):
        p = self.d / name
        if isinstance(data, bytes):
            p.write_bytes(data)
        else:
            p.write_text(data, encoding="utf-8")
        return p

    def test_truncated_raises(self):
        p = self._w("t.json", '{"a": [1, 2')
        with self.assertRaises(json.JSONDecodeError):
            read_json(p)

    def test_empty_file_raises(self):
        p = self._w("e.json", "")
        with self.assertRaises(json.JSONDecodeError):
            read_json(p)

    def test_bom_is_tolerated_or_loud(self):
        p = self._w("bom.json", b"\xef\xbb\xbf" + b'{"a": 1}')
        try:
            self.assertEqual(read_json(p)["a"], 1)
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass          # 明确抛也算合格：不许静默给空

    def test_binary_garbage_loud(self):
        p = self._w("bin.json", bytes(range(256)))
        with self.assertRaises((UnicodeDecodeError, json.JSONDecodeError)):
            read_json(p)

    def test_duplicate_keys_last_wins(self):
        p = self._w("dup.json", '{"a": 1, "a": 2}')
        self.assertEqual(read_json(p)["a"], 2)     # Python 语义；记录在案，不当作缺陷

    def test_deep_nesting_does_not_hang(self):
        # 900 层：C 加速的 json 能解析（实测），关键是不许**卡住**。
        # 深度再大就会 RecursionError——那也是合格行为，只要不挂。
        p = self._w("deep.json", "[" * 900 + "]" * 900)
        t0 = time.time()
        try:
            out = read_json(p)
            self.assertIsInstance(out, list)
        except (RecursionError, json.JSONDecodeError):
            pass
        self.assertLess(time.time() - t0, 2.0, "深层嵌套解析耗时异常")

    def test_directory_path_loud(self):
        d = self.d / "adir"
        d.mkdir()
        with self.assertRaises((IsADirectoryError, PermissionError, OSError)):
            read_json(d)


if __name__ == "__main__":
    unittest.main()
