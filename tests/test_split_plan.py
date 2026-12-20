# -*- coding: utf-8 -*-
"""test_split_plan.py — 通用拆分测绘/抽函数草案脚本的边界回归。"""
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.inventory import split_plan as SP  # noqa: E402
from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def _write(td, name, body):
    p = Path(td) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")
    return p


BIG_SRC = """
def small(x):
    return x + 1


def giant(a, b):
    out = []
    for i in range(a):
        if i > 3:
            for j in range(b):
                out.append(i + j)
        else:
            out.append(i)
    return out
"""


def t_scan_ranks_large_and_flags_shape():
    with tempfile.TemporaryDirectory() as td:
        p = _write(td, "mod.py", BIG_SRC)
        res = SP.scan([str(p)], min_lines=8)
        assert res["schema"] == SP.SCHEMA_SCAN
        assert res["count"] == 1, res
        row = res["candidates"][0]
        assert row["function"] == "giant"
        assert row["length"] >= 8 and row["branches"] >= 2, row
        assert row["file"].endswith("mod.py")
        assert res["errors"] == []


def t_scan_accepts_directory_and_skips_dunder_init():
    with tempfile.TemporaryDirectory() as td:
        _write(td, "pkg/a.py", "def a():\n" + "    x = 1\n" * 12 + "    return x\n")
        _write(td, "pkg/__init__.py", "def z():\n" + "    y = 1\n" * 12 + "    return y\n")
        res = SP.scan([str(Path(td) / "pkg")], min_lines=10)
        assert len(res["files"]) == 1, res
        assert any(c["function"] == "a" for c in res["candidates"])


def t_extract_params_returns_and_call():
    src = (
        "def pipeline(alpha, beta):\n"
        "    setup = alpha + 1\n"
        "    total = 0\n"
        "    for item in beta:\n"
        "        if item > 0:\n"
        "            total += item\n"
        "    result = total * setup\n"
        "    return result\n"
    )
    with tempfile.TemporaryDirectory() as td:
        p = _write(td, "pipe.py", src)
        start = src[:src.index("    for item in beta:")].count("\n") + 1
        end = src[:src.index("    result = total * setup")].count("\n")
        res = SP.extract(str(p), "pipeline", start, end)
        assert res["schema"] == SP.SCHEMA_EXTRACT
        assert res["params"] == ["beta", "total"], res
        assert res["returns"] == ["total"], res
        assert "def _pipeline_step(beta, total):" in res["proposal"], res
        assert res["call"] == "total = _pipeline_step(beta, total)", res
        assert "item" not in res["returns"]
        assert res["blocking_risks"] == []


def t_extract_marks_control_flow_risks():
    src = (
        "def scan(items):\n"
        "    seen = 0\n"
        "    for x in items:\n"
        "        if not x:\n"
        "            continue\n"
        "        seen += 1\n"
        "    return seen\n"
    )
    with tempfile.TemporaryDirectory() as td:
        p = _write(td, "cf.py", src)
        start = src[:src.index("    for x in items:")].count("\n") + 1
        end = src[:src.index("    return seen")].count("\n")
        res = SP.extract(str(p), "scan", start, end)
        assert "break_continue" in res["risks"], res
        assert "break_continue" in res["blocking_risks"], res


def t_extract_missing_function_or_empty_span_raises():
    with tempfile.TemporaryDirectory() as td:
        p = _write(td, "x.py", "def f(a):\n    return a + 1\n")
        try:
            SP.extract(str(p), "nope", 1, 2)
        except ValueError as exc:
            assert "找不到函数" in str(exc)
        else:
            raise AssertionError("missing function should raise")
        try:
            SP.extract(str(p), "f", 2, 1)
        except ValueError as exc:
            assert "没有顶层语句" in str(exc), str(exc)
        else:
            raise AssertionError("倒置区间应报错")


def t_cli_scan_writes_json():
    with tempfile.TemporaryDirectory() as td:
        p = _write(td, "cli.py", "def f():\n" + "    x = 1\n" * 12 + "    return x\n")
        out = Path(td) / "out.json"
        rc = SP.main(["scan", str(p), "--min-lines", "10", "--json", str(out)])
        assert rc == 0
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["schema"] == SP.SCHEMA_SCAN and data["candidates"][0]["function"] == "f"


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))