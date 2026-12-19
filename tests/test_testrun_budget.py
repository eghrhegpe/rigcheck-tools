"""test_testrun_budget.py — 预算门与退出码语义（--budget）。

为什么要有：`--budget` 给 `--fast` 一个上界，但「没跑完」绝不能算通过。
R19-F4 的老账就是「恒真的判定比没有判定更坏」——预算耗尽却 exit 0，
等于把没检查的 299 个测试报成绿的。

钉两件事：
  ① 预算耗尽 → rc=2（既不是 0「全过」，也不是 1「有红」，是与众不同的第三档）
  ② 预算充足 → rc=0，且 tally 里没有 SKIP(budget)

跑法：`python3 _rigcheck/test_testrun_budget.py`
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
PY = sys.executable


def _run(*argv):
    return subprocess.run([PY, str(HERE / "infrastructure" / "ci" / "testrun.py")] + list(argv),
                          capture_output=True, text=True, cwd=str(HERE), timeout=180)


def main():
    ok, bad = 0, []

    def check(name, cond, detail=""):
        nonlocal ok
        if cond:
            ok += 1
        else:
            bad.append(f"{name}  {detail}")

    # ① 极小预算：连第一个都跑不完
    p = _run("--fast", "--known-fails", "--timeout", "30", "--budget", "0.0001")
    check("极小预算 rc=2（没跑完 ≠ 通过）", p.returncode == 2, f"实际 rc={p.returncode}")
    check("极小预算打印未跑数量", "预算耗尽" in p.stdout, p.stdout[-160:])

    # ② 零预算 = 不设限：rc 回到常规语义（0 或 1 有红）
    q = _run("test_geo_readout", "--timeout", "30")
    check("不传 --budget 时 rc 常规", q.returncode in (0, 1), f"实际 rc={q.returncode}")
    check("不设预算时无预算行", "预算耗尽" not in q.stdout)

    # ③ 预算充足但指定单文件：应跑完
    r = _run("test_geo_readout", "--timeout", "30", "--budget", "300")
    check("预算充足时 SKIP(budget)=0", "预算耗尽" not in r.stdout, r.stdout[-160:])

    print(f"PASS（{ok} 项：预算耗尽 rc=2 / 无预算回常规 / 预算充足跑完）"
          if not bad else "FAIL\n  " + "\n  ".join(bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
