# -*- coding: utf-8 -*-
"""proc_io.read_json_dict：文档 lint 基线 tolerant loader 共享实现。"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import proc_io  # noqa: E402


def test_read_json_dict_cases():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        assert proc_io.read_json_dict(d / "missing.json") == {}
        bad = d / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        assert proc_io.read_json_dict(bad) == {}
        arr = d / "arr.json"
        arr.write_text("[1, 2]", encoding="utf-8")
        assert proc_io.read_json_dict(arr) == {}
        ok = d / "ok.json"
        ok.write_text(json.dumps({"a": 1}), encoding="utf-8")
        assert proc_io.read_json_dict(ok) == {"a": 1}


def test_doc_lints_bind_shared_loader():
    import doc_scale
    import term_lint
    assert doc_scale.read_json_dict is proc_io.read_json_dict
    assert term_lint.read_json_dict is proc_io.read_json_dict


CASES = [("缺失/坏 JSON/非对象/正常", test_read_json_dict_cases),
         ("doc_scale 与 term_lint 绑定单源", test_doc_lints_bind_shared_loader)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("read_json_dict 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
