# -*- coding: utf-8 -*-
"""toollint.run 冻结类规则表（STOCK_RULE_SPECS + _emit_stock_rules）的约束测试。

锁住三件事：
1. 规格表顺序/键名/对应 check_* 函数仍在（新增规则只加表，不改执行器）；
2. 输出模板逐行与重构前手写块一致（新增/收紧/摘要三种形态）；
3. mixed-return / exit-in-library 结果里虽带 shrunk 字段，但按旧口径不播报。
"""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import toollint  # noqa: E402
from infrastructure.lint import toollint_rules  # noqa: E402


def test_specs_shape_and_check_functions_exist():
    keys = [s["key"] for s in toollint.STOCK_RULE_SPECS]
    assert keys == ["open-ww", "json-atomic", "except-pass", "dead-defs",
                    "open-encoding", "mixed-return", "exit-in-library"], keys
    assert len(keys) == len(set(keys))
    for spec in toollint.STOCK_RULE_SPECS:
        assert callable(getattr(toollint_rules, spec["check"])), spec


def test_emit_output_matches_legacy_template():
    fakes = {
        "open-ww": {"new": [("a.py", 3, "open(x)")], "shrunk": ["a.py", "b.py"],
                    "debt": 5, "files": 4},
        "json-atomic": {"new": [], "shrunk": [], "debt": 2, "files": 1},
        "except-pass": {"new": [], "shrunk": ["c.py"], "debt": 10, "files": 5},
        "dead-defs": {"new": [("d.py", 7, "dup")], "debt": 1, "files": 1},
        "open-encoding": {"new": [], "shrunk": [], "debt": 0, "files": 0},
        "mixed-return": {"new": [], "shrunk": ["do_not_print.py"], "debt": 3, "files": 3},
        "exit-in-library": {"new": [], "shrunk": ["x.py"], "debt": 10, "files": 2},
    }
    saved = {s["check"]: getattr(toollint_rules, s["check"])
             for s in toollint.STOCK_RULE_SPECS}
    try:
        for spec in toollint.STOCK_RULE_SPECS:
            res = fakes[spec["key"]]
            setattr(toollint_rules, spec["check"], lambda here, _r=res: _r)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = toollint._emit_stock_rules(Path("."), 0)
        out = buf.getvalue().splitlines()
    finally:
        for name, fn in saved.items():
            setattr(toollint_rules, name, fn)

    want = [
        "× open() 不在 with 里：新增 1 处（冻结口径见 open_ww_baseline.py 头注）：",
        "   - a.py:3  open(x)",
        "· 冻结清单可收紧 2 个文件（存量已减少，跑 --prune 或手删）：a.py b.py",
        "toollint/open-ww：新增 1 / 存量 5（4 个文件） / 待收紧 2",
        "toollint/json-atomic：新增 0 / 存量 2（1 个文件） / 待收紧 0",
        "· except-pass 清单可收紧 1 个文件：c.py",
        "toollint/except-pass：新增 0 / 存量 10（5 个文件） / 待收紧 1",
        "× 重复 def / return 后的死代码：1 处：",
        "   - d.py:7  dup",
        "toollint/dead-defs：1 处（1 个文件）",
        "toollint/open-encoding：新增 0 / 存量 0（0 个文件） / 待收紧 0",
        "toollint/mixed-return：新增 0 / 存量 3（3 个文件）",
        "toollint/exit-in-library：新增 0 / 存量 10（2 个文件）",
    ]
    assert out == want, "\n".join(out)
    assert rc == 1


def test_no_hits_keeps_rc_and_summaries():
    saved = {s["check"]: getattr(toollint_rules, s["check"])
             for s in toollint.STOCK_RULE_SPECS}
    try:
        for spec in toollint.STOCK_RULE_SPECS:
            setattr(toollint_rules, spec["check"],
                    lambda here, _k=spec["key"]: {"new": [], "debt": 0, "files": 0})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = toollint._emit_stock_rules(Path("."), 0)
        out = buf.getvalue().splitlines()
    finally:
        for name, fn in saved.items():
            setattr(toollint_rules, name, fn)
    assert rc == 0
    assert len(out) == len(toollint.STOCK_RULE_SPECS), out
    assert out[-1] == "toollint/exit-in-library：新增 0 / 存量 0（0 个文件）"


def test_moved_probe_contract_matches_checked_in_viewer():
    expected = (HERE / toollint.VIEWER_CONTRACT).read_text(encoding="utf-8")
    assert toollint.render_viewer_contract(HERE) == expected


def test_probe_source_forwarding_is_static_and_missing_rev_still_fails():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "core").mkdir()
        (root / "fixture.py").write_text(
            'from core.unrelated import TOOL\nfrom core.fixture import (\n    REV,\n)\n"WRAPPER_ONLY"\n', encoding="utf-8")
        (root / "core" / "unrelated.py").write_text('TOOL = True\n', encoding="utf-8")
        source = root / "core" / "fixture.py"
        source.write_text(
            'from core.version import REV\nraise RuntimeError("MUST_NOT_EXECUTE")\n'
            'def main(): pass\n'
            '"REAL_CODE"\n', encoding="utf-8")
        revision = root / "core" / "version.py"
        revision.write_text('REV = "sample-rev"\n', encoding="utf-8")
        assert "REAL_CODE" in toollint._peek_codes(root, "fixture.py")
        assert "WRAPPER_ONLY" not in toollint._peek_codes(root, "fixture.py")
        assert toollint._peek_rev(root, "fixture.py") == "sample-rev"
        revision.write_text('"""\nREV = "fake-docstring-rev"\n"""\n', encoding="utf-8")
        try:
            toollint._peek_rev(root, "fixture.py")
        except SystemExit as exc:
            assert "fixture.py 缺 REV 常量" in str(exc), exc
        else:
            raise AssertionError("missing REV must not pass")


CASES = [("规格表形状", test_specs_shape_and_check_functions_exist),
         ("输出模板逐行一致", test_emit_output_matches_legacy_template),
         ("零命中保 rc", test_no_hits_keeps_rc_and_summaries),
         ("迁移探针契约不漂移", test_moved_probe_contract_matches_checked_in_viewer),
         ("静态跟随转发且缺失 REV 仍拒绝",
          test_probe_source_forwarding_is_static_and_missing_rev_still_fails)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except (Exception, SystemExit) as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("toollint 规则表 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)