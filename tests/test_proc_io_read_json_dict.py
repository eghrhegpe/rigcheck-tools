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
    from infrastructure.docs import doc_scale
    from infrastructure.lint import term_lint
    assert doc_scale.read_json_dict is proc_io.read_json_dict
    assert term_lint.read_json_dict is proc_io.read_json_dict


def test_read_json_options():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        dup = d / "dup.json"
        dup.write_text('{"a": 1, "a": 2}', encoding="utf-8")
        seen = []
        got = proc_io.read_json(dup, object_pairs_hook=lambda pairs: (seen.append(pairs), dict(pairs))[1])
        assert got == {"a": 2} and seen[0] == [("a", 1), ("a", 2)]
        raw = d / "raw.json"
        raw.write_bytes(b'{"a": "\xff"}')
        assert proc_io.read_json(raw, errors="replace")["a"] == "\ufffd"
        try:
            proc_io.read_json(raw)
            assert False
        except UnicodeDecodeError:
            pass


def test_read_jsonl_cases():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        p = d / "rows.jsonl"
        p.write_text('{"a": 1}\n\n# c\n{"a": 2}\n{bad\n', encoding="utf-8")
        assert proc_io.read_jsonl(p, skip_bad=True) == [{"a": 1}, {"a": 2}]
        assert proc_io.read_jsonl(p, skip_comments=True, skip_bad=True) == [{"a": 1}, {"a": 2}]
        try:
            proc_io.read_jsonl(p, skip_comments=True)
            assert False
        except ValueError:
            pass
        q = d / "blank.jsonl"
        q.write_text('\n{"a": 1}\n', encoding="utf-8")
        try:
            proc_io.read_jsonl(q, skip_blank=False)
            assert False
        except ValueError:
            pass


def test_canonical_json_hash():
    import hashlib
    obj = {"b": 1, "a": "中"}
    assert proc_io.canonical_json(obj) == '{"a":"中","b":1}'
    assert proc_io.canonical_json(obj, compact=False) == '{"a": "中", "b": 1}'
    raw = '{"a":"\\u4e2d","b":1}'
    assert proc_io.json_sha256(obj, ensure_ascii=True) == hashlib.sha256(raw.encode()).hexdigest()
    assert proc_io.json_sha16(obj) == proc_io.json_sha256(obj)[:16]
    assert len(proc_io.json_sha256(obj)) == 64


CASES = [("缺失/坏 JSON/非对象/正常", test_read_json_dict_cases),
         ("doc_scale 与 term_lint 绑定单源", test_doc_lints_bind_shared_loader),
         ("read_json 透传 errors/object_pairs_hook", test_read_json_options),
         ("read_jsonl 空行/注释/容错", test_read_jsonl_cases),
         ("canonical_json / json_sha256 / json_sha16", test_canonical_json_hash)]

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
