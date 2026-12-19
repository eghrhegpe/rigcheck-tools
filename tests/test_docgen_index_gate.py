"""`auto:tool-index` 闸门只比名字集合（2026-12-12）。

起因：这张表的「在用(N)」按 `_usage_counts` 的 docstring 只是导航（「不进闸门」），
但 `table --check` 比的是整块文本 → 每加一个测试件、每篇文档多提一次某个脚本，
016 就「过期」，CI 红在「跑 table --write」，而真问题是闸门口径与 docstring 不一致。

这里钉三件事：
  ① 只有「在用(N)」不同 → 过；
  ② 少一个脚本 → 红；
  ③ 多一个脚本 → 红。
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from infrastructure.docs import docgen

fails = []

HEAD = "| 工具 | 形态 | 能力域 | 在用 | 用途 |\n|---|---|---|---|---|\n"


def table(rows):
    return HEAD + "\n".join(rows) + "\n| （共 %d 个） | — | — | — | 生成 |" % len(rows)


A = "| `a.py` | cli | 其他 | 在用(4) | A |"
B = "| `b.py` | cli | 其他 | 备用(1) | B |"


def check(name, have, want, same):
    got = docgen._index_names(have) == docgen._index_names(want)
    if got != same:
        fails.append("%s：期望 names 相等=%s，实得 %s" % (name, same, got))


def main():
    check("仅计数不同", table([A, B]), table([A.replace("在用(4)", "在用(9)"), B]), True)
    check("少一件", table([A]), table([A, B]), False)
    check("多一件", table([A, B]), table([A]), False)
    check("摘要变了", table([A, B]), table([A, B.replace("| B |", "| B 改了 |")]), True)
    if fails:
        print("FAIL %d" % len(fails))
        for f in fails:
            print(" -", f)
        return 1
    print("PASS 4")
    return 0


if __name__ == "__main__":
    sys.exit(main())
