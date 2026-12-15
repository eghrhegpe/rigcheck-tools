#!/usr/bin/env python3
"""check_entry_convention 的 `only=` 窄化与默认全量（2026-12-15）。

回归背景：`only=` 是后加的（提交期只读新增件），但函数签名一度没跟上，
于是全量 toollint 在规则 4 上 `NameError: name 'only' is not defined`——
`--fast` 只判 2 个文件，这条路根本没被走到。本测试同时钉住两件事：

1. 不传 `only` 时按全量跑（旧语义）；
2. 传 `only` 时只判列表里的文件，且判据一致（同一个坏文件两种调法都命中）。
"""
import sys
import tempfile
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import toollint  # noqa: E402

BAD = '''#!/usr/bin/env python3
import sys


def main():
    print(sys.argv[1])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

GOOD = '''#!/usr/bin/env python3


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

GOOD = GOOD.replace("import sys\n", "")
GOOD = "import sys\n\n" + GOOD


def make_tree():
    d = pathlib.Path(tempfile.mkdtemp(prefix="toollint_entry_"))
    (d / "run.py").write_text("# entry\n", encoding="utf-8")
    (d / "bad_tool.py").write_text(BAD, encoding="utf-8")
    (d / "good_tool.py").write_text(GOOD, encoding="utf-8")
    return d


def main():
    fails = 0
    d = make_tree()

    # 1) 不传 only —— 旧语义，必须不炸且判出坏件
    try:
        hits = toollint.check_entry_convention(d)
    except NameError as e:
        print("FAIL 不传 only 时抛 NameError: %s" % e)
        return 1
    if "bad_tool.py" not in hits:
        print("FAIL 全量未命中 bad_tool.py：%r" % (hits,))
        fails += 1
    if "good_tool.py" in hits:
        print("FAIL 全量误命中 good_tool.py：%r" % (hits,))
        fails += 1

    # 2) only 窄化 —— 只判列表内文件
    hits = toollint.check_entry_convention(d, only=["good_tool.py"])
    if hits:
        print("FAIL only 窄化仍命中：%r" % (hits,))
        fails += 1
    hits = toollint.check_entry_convention(d, only=["bad_tool.py"])
    if "bad_tool.py" not in hits:
        print("FAIL only 窄化漏判坏件：%r" % (hits,))
        fails += 1

    # 3) 空列表 —— 判 0 件，不是回退全量
    hits = toollint.check_entry_convention(d, only=[])
    if hits:
        print("FAIL only=[] 应判 0 件，实际 %r" % (hits,))
        fails += 1

    # 4) 无 run.py —— 仍走 Skipped
    e = pathlib.Path(tempfile.mkdtemp(prefix="toollint_entry_norun_"))
    r = toollint.check_entry_convention(e)
    if type(r).__name__ != "Skipped":
        print("FAIL 无 run.py 应 Skipped，实际 %r" % (r,))
        fails += 1

    print("test_toollint_entry_only：%s" % ("FAIL" if fails else "OK"))
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())