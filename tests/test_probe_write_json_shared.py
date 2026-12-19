# -*- coding: utf-8 -*-
"""探针报告写盘复用 proc_io.write_json：防再抄手写 open+makedirs+json.dump。"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import proc_io  # noqa: E402


def test_scripts_bind_canonical_writer():
    for name in ("nonmanifold_vertex", "quad_orient"):
        mod = (__import__("mesh.mesh_nonmanifold_vertex", fromlist=["_"]) if name == "nonmanifold_vertex"
               else __import__("mesh.mesh_quad_orient", fromlist=["_"]))
        assert getattr(mod, "write_probe_results") is proc_io.write_probe_results, name
    for name in ("g1_pick", "si_split"):
        mod = __import__("g1_pick") if name == "g1_pick" else __import__("si.si_split", fromlist=["_"])
        assert getattr(mod, "write_json") is proc_io.write_json, name
    for name in ("nonmanifold_vertex", "quad_orient", "g1_pick", "si_split"):
        rel = ("mesh/mesh_" + name + ".py" if name == "nonmanifold_vertex" else
               "mesh/mesh_quad_orient.py" if name == "quad_orient" else
               "si/si_split.py" if name == "si_split" else name + ".py")
        src = (HERE / rel).read_text(encoding="utf-8")
        assert "json.dump(" not in src, name


def test_probe_payload_single_and_multi():
    with tempfile.TemporaryDirectory() as td:
        p1 = Path(td) / "one.json"
        proc_io.write_probe_results(p1, "det", 3, [{"a": 1}])
        assert json.loads(p1.read_text(encoding="utf-8")) == {"a": 1}
        p2 = Path(td) / "many.json"
        proc_io.write_probe_results(p2, "det", 3, [{"a": 1}, {"b": 2}])
        assert json.loads(p2.read_text(encoding="utf-8")) == {
            "detector_id": "det", "revision": 3, "results": [{"a": 1}, {"b": 2}]}


def test_writer_creates_parent_and_indented_utf8():
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "nested" / "report.json"
        proc_io.write_json(out, {"名字": "测试", "n": 1}, indent=1)
        raw = out.read_text(encoding="utf-8")
        assert "名字" in raw and "\n " in raw
        assert json.loads(raw) == {"名字": "测试", "n": 1}


CASES = [("四脚本绑定同一写盘函数", test_scripts_bind_canonical_writer),
         ("单条平铺/多条包层", test_probe_payload_single_and_multi),
         ("创建父目录与 UTF-8 缩进", test_writer_creates_parent_and_indented_utf8)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("probe write_json 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
