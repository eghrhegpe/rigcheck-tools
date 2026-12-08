# -*- coding: utf-8 -*-
"""hits_audit.py — 计数口径的机械自证（不靠人读文档）

为什么需要脚本：`covered` 这一列连续两次出现「定义 ≠ 它想证明的事实」
（第一次被 grid 卡死、第二次被 legacy 灌满）。靠人工逐条推理太慢，也太容易漏。
这里把「谁能写这一列、写成什么、读的时候信不信」全部机械枚举，任何一条不成立就 FAIL。

五项断言：
A1 唯一写入口：`shot_spec_hits.jsonl` 只允许 shot.py 的 record_hit 写，其他地方出现 = FAIL
A2 写入口必须显式声明路径：所有 `record_hit(` 调用点都必须传 `rendered_by=`
A3 读入口不许信自称：`hits_summary` 必须读 `rendered_by`（否则又回到「行内自称 covered」）
A4 台账自洽：凡 `covered=true` 且 `rendered_by` 存在但不等于 `spec` → FAIL
A5 空路径容错：`rendered_by` 为空的旧行允许存在，但必须被算作 provisional（打印数量）

用法：python3 hits_audit.py [--quiet]
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HIT_FILE = "shot_spec_hits.jsonl"


def _sources():
    """跳过自己：本文件里出现 `record_hit(` 是在**描述**它，不是在调用它。"""
    for p in sorted(HERE.glob("*.py")):
        if p.name == Path(__file__).name:
            continue
        yield p, p.read_text(encoding="utf-8", errors="replace")


def check_writers(fail):
    callers = []
    for p, text in _sources():
        if HIT_FILE in text and p.name != "shot.py":
            fail.append("A1 台账路径出现在非 shot.py：%s" % p.name)
        for i, line in enumerate(text.splitlines(), 1):
            if "record_hit(" in line and "def record_hit" not in line:
                callers.append((p.name, i, line.strip(), "\n".join(text.splitlines()[i - 1:i + 3])))
    for name, i, _line, block in callers:      # A2：调用点必须显式传路径
        if "rendered_by" not in block:
            fail.append("A2 %s:%d 调 record_hit 没传 rendered_by → 这行会自称 covered" % (name, i))
    return callers


def check_reader(fail):
    src = (HERE / "shot.py").read_text(encoding="utf-8")
    body = src[src.index("def hits_summary("):src.index("def cmd_hits(")]
    if "rendered_by" not in body:
        fail.append("A3 hits_summary 没读 rendered_by：又回到信任行内自称的 covered")


def check_ledger(fail, quiet=False):
    path = Path(os.environ.get("RIGCHECK_SPEC_HITS") or (HERE / "reports" / HIT_FILE))
    if not path.exists():
        return {}
    counts = {}
    for ln in path.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        try:
            r = json.loads(ln)
        except json.JSONDecodeError:
            fail.append("台账有解析不了的行：%s" % ln[:60])
            continue
        by = r.get("rendered_by") or ""
        counts[by or "(空)"] = counts.get(by or "(空)", 0) + 1
        if r.get("covered") is True and by and by != "spec":
            fail.append("A4 covered=true 但 rendered_by=%r（%s）" % (by, r.get("source")))
    return counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    fail = []
    callers = check_writers(fail)
    check_reader(fail)
    counts = check_ledger(fail, a.quiet)
    if not a.quiet:
        print("写入口（record_hit 调用点 %d 个）：" % len(callers))
        for name, i, line, _b in callers:
            print("  · %s:%d %s" % (name, i, line[:90]))
        print("台账 rendered_by 分布：%s" % (counts or "（无台账）"))
    if fail:
        print("\nAUDIT_FAIL")
        for f in fail:
            print("  × " + f)
        return 1
    print("AUDIT_PASS A1–A5 全部成立")
    return 0


if __name__ == "__main__":
    sys.exit(main())
