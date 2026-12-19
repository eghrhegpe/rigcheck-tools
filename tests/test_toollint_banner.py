# -*- coding: utf-8 -*-
"""toollint 规则 25（banner-visible）：判词横幅必须落在台账 digest 里。

口径（2026-12-09）：`run.py` 的 keep 摘要只放行 `rigcheck_tools.TOOLS[名].digest`
里的关键词，横幅首字面量不在名单 → 子进程打了，终端看不到（`AUTOSEC` 实撞）。
"""
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import toollint  # noqa: E402


def _dir_with(text):
    """夹具按台账里的真实相对路径造：TOOLS['bind_gate'].file 已是 bind/bind_gate.py，
    写扁平文件会让 check_visible_banner 的 is_file() 为假、整条静默跳过。"""
    d = pathlib.Path(tempfile.mkdtemp())
    f = d / "bind" / "bind_gate.py"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    return d


def case_visible_prefix():
    """`GATE ` 在 digest 里 → 不报。"""
    d = _dir_with('print("GATE  section ok")\n')
    return toollint.check_visible_banner(d) == []


def case_unknown_prefix():
    """`AUTOSEC ` 不在 digest 里 → 必须报。"""
    d = _dir_with('print("AUTOSEC try x")\n')
    return len(toollint.check_visible_banner(d)) == 1


def case_stderr_exempt():
    """`file=sys.stderr` 的横幅不进 keep，也不该报。"""
    d = _dir_with('print("FOO_BAR err", file=sys.stderr)\n')
    return toollint.check_visible_banner(d) == []


def case_multiline_stmt_scope():
    """多行 print 的收口用括号配平，不能被后面某行的 stderr 顺手豁免。"""
    d = _dir_with('print("FOO_BAR %d" % (len(x),\n              "tail"))\n'
                  'print("log", file=sys.stderr)\n')
    return len(toollint.check_visible_banner(d)) == 1


def case_stock_matches_tree():
    """冻结名单必须与盘上实际计数一致（只减不增；实际<允许时名单虚高）。"""
    from infrastructure.lint import toollint_rules_baseline as b
    from collections import Counter
    hits = toollint.check_visible_banner(HERE)
    got = Counter(h[0] for h in hits)
    want = dict(b.STOCK.get("banner-visible") or {})
    return dict(got) == want


def case_ledger_files_exist():
    """台账 file 必须真的存在——check_visible_banner 对不存在的 file 是静默 skip，
    搬族时漏改一条，规则 25 就整条不检查它（今天实测 0 缺失，锁住这个数）。"""
    import rigcheck_tools as RT
    miss = [(k, v.get("file")) for k, v in RT.TOOLS.items()
            if v.get("file") and not (HERE / v["file"]).is_file()]
    if miss:
        print("    file 不存在:", miss[:5])
    return not miss


CASES = [("可见前缀不报", case_visible_prefix),
         ("未知前缀必报", case_unknown_prefix),
         ("stderr 豁免", case_stderr_exempt),
         ("多行语句按括号收口", case_multiline_stmt_scope),
         ("冻结名单与盘上一致", case_stock_matches_tree),
         ("台账 file 都在盘上", case_ledger_files_exist)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        ok = fn()
        print(("  OK " if ok else "  FAIL ") + name)
        bad += 0 if ok else 1
    print("toollint banner-visible 判据 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
