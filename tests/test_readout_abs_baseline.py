"""豁免名单的**形状**（2026-12-11，defect_census §十六）。

规则 13 上线「证据类豁免」后，名单本身就成了绕过口：谁都能把自己的绝对路径塞进去。
本文件只锁三件事——名单里的路径真实存在、理由够长、且只能是读数（`reports/`）下的文件。
不锁内容对错：那是评审要看的，机器判不了。

用法: python3 tests/test_readout_abs_baseline.py
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)

from readout import readout_abs_baseline as rab

fails = []
for rel, reason in rab.FROZEN.items():
    if not rel.startswith("_rigcheck/reports/"):
        fails.append("豁免只收读数：%s" % rel)
    # 只在「仓库里有这件」时判存在：读数里有一批是**本机跑出来的**（料不进库，docs/219），
    # CI / 别人 clone 里天然没有。git 认识它才算「进过库」，那时缺了才是真删了。
    # 12-12 CI 实测：anim_check.json 就是这么被误判成「条目指向不存在的文件」。
    _tracked = subprocess.run(["git", "-C", ROOT, "ls-files", "--error-unmatch", rel],
                              capture_output=True, text=True).returncode == 0
    if _tracked and not os.path.isfile(os.path.join(ROOT, rel)):
        fails.append("条目指向已入库但不存在的文件（删掉）：%s" % rel)
    if len(reason.strip()) < 20:
        fails.append("理由太短，等于没写：%s" % rel)
    if "证据" not in reason and "叙述" not in reason and "原文" not in reason:
        fails.append("理由没说清为什么不相对化：%s" % rel)

print("tests/test_readout_abs_baseline.py: %s（%d 条豁免）"
      % ("FAIL %d" % len(fails) if fails else "OK", len(rab.FROZEN)))
for f in fails:
    print("  - " + f)
raise SystemExit(1 if fails else 0)
