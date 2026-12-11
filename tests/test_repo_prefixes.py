"""规则 13 的**前缀表**不许收相对形态（2026-12-11，defect_census §十六）。

踩过的坑：`_repo_prefixes(Path(".."))` 把 `"../"` 当仓根前缀，于是读数里每条
`"../.work/x.blend"`（合法的仓内相对路径）都被判成「仓内绝对路径」——
同一棵树，直接以相对根调用命中 88 份，lint（传绝对根）只 3 份。
判据口径不该取决于调用方怎么传 root。本文件锁住这件事。

用法: python3 tests/test_repo_prefixes.py
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import toollint as T

fails = []


def check(cond, msg):
    if not cond:
        fails.append(msg)


slash, roots = T._repo_prefixes("..")
for p in slash + roots:
    check(p.startswith("/") or (len(p) > 2 and p[1] == ":"),
          "相对形态混进前缀表：%r" % (p,))
check("../" not in slash, "`../` 仍是前缀 → 相对路径会被误判成绝对路径")

abs_slash, abs_roots = T._repo_prefixes(os.path.dirname(HERE))
check(all(p.startswith("/") for p in abs_slash),
      "绝对形态的前缀丢了：%r" % (abs_slash,))
check(len(abs_slash) >= 1 and abs_slash[0].endswith("/"),
      "带斜杠前缀缺失：%r" % (abs_slash,))
check(len(abs_roots) >= 1 and not abs_roots[0].endswith("/"),
      "仓根整值缺失：%r" % (abs_roots,))

# 相对根与绝对根指向同一处时，前缀表必须一致（只留绝对形态）
os.chdir(HERE)
check(set(T._repo_prefixes(".")[0]) == set(T._repo_prefixes(HERE)[0]),
      "同一仓根：相对调用与绝对调用给出不同前缀表")

print("tests/test_repo_prefixes.py: %s" % ("FAIL %d" % len(fails) if fails else "OK"))
for f in fails:
    print("  - " + f)
raise SystemExit(1 if fails else 0)
