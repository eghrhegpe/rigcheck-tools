"""闸链清单守卫：ci.yml 里六道文档/账本闸不许在合并中悄悄消失。

2026-12-12 实测过一次「判据被覆盖」：兄弟会话用旧快照提交，`docs_pointer_fix` 的
生成块正则与 `registry.tracked_rels` 被整文件换回旧版，代码回到老口径、测试也被换回。
问题不在谁写错，而在**没有任何东西盯着闸链本身**——步骤掉了、命令换了，CI 也只是少跑一步。

这里只钉「命令存在」，不钉顺序与阈值（那些随判据演进）。

用法: python3 tests/test_ci_gate_chain.py
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

WF = HERE / ".github" / "workflows" / "ci.yml"

REQUIRED = [
    ("docs 指针", "docs_pointer_fix.py main"),
    ("docs_lint", "docs_lint.py"),
    ("台账路径", "ledger_paths.py --check"),
    ("判据账本", "criteria_audit.py --check"),
    ("同名模块", "dup_gate.py --check"),
    ("生成块", "run.py table main --check"),
]

fails = []


def main():
    if not WF.is_file():
        print("FAIL 1\n - 找不到 .github/workflows/ci.yml")
        return 1
    text = WF.read_text(encoding="utf-8")
    for name, cmd in REQUIRED:
        if cmd not in text:
            fails.append("%s 闸缺命令：%s" % (name, cmd))
    if "schedule:" not in text:
        fails.append("缺夜间定时：主仓单独提交不触发本仓 CI，文档漂了没人看")
    if fails:
        print("FAIL %d" % len(fails))
        for f in fails:
            print(" -", f)
        return 1
    print("PASS %d" % len(REQUIRED))
    return 0


if __name__ == "__main__":
    sys.exit(main())
