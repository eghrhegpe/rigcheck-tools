"""`rc-wording` 判据自身：存量归零后的回归钉（2026-12-11，census §十七）。

规则在说一件事：**rc=2 是「没判成」，不是「有违规」**。
存量两处（`run.py skillnum --strict` / `stages --check` 的帮助文本 + 返回值）已改，
这里两头都钉住：
  · 全仓帮助文本零命中（防止再写回去）；
  · 合成一句「有残留时 rc=2」必须被检出（防止判据退化成恒空壳）。

用法: python3 tests/test_rc_wording.py
"""
import os
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import toollint as T

fails = []

real = T.check_rc_wording(Path(HERE))
if real:
    fails.append("全仓仍有 %d 处把 rc=2 说成有违规：%r" % (len(real), real[:3]))

with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "fake.py"
    p.write_text('ap.add_argument("--strict", help="有残留时 rc=2")\n', encoding="utf-8")
    got = T.check_rc_wording(Path(td))
    if not got:
        fails.append("合成样本没被检出——判据已退化成空壳")

with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "ok.py"
    p.write_text('ap.add_argument("--strict", help="有残留时 rc=1")\n'
                 '# 没判成（缺依赖 / 自己抛异常）才 rc=2\n', encoding="utf-8")
    if T.check_rc_wording(Path(td)):
        fails.append("合规写法被判红（1 有违规 / 2 没判成 应放行）")

print("tests/test_rc_wording.py: %s" % ("FAIL %d" % len(fails) if fails else "OK"))
for f in fails:
    print("  - " + f)
raise SystemExit(1 if fails else 0)
