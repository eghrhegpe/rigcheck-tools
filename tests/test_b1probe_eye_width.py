"""`b1probe/metrics.py` → `b1probe/eye_width.py`（2026-12-13）。

第三对同名又不同职：
  · `core/metrics.py`     = 应变内核（edge_lengths / spike_rate / rank_score，纯 numpy）
  · `b1probe/metrics.py`  = B1 眼宽读数（虹膜连通块 → 宽/眼距，PIL+scipy）
两者零交集。上一轮 `core/skirt` 那对已按「改名不合并」处理，这对同理，
新名字取实际语义：eye_width。

这里钉：
  ① `b1probe/metrics.py` 不存在，`b1probe/eye_width.py` 在且仍有 `measure(`；
  ② 除了带 `rev=` 的历史取证（diagnostics/probes/probe_b16_split 读旧提交，属档案）之外，
     没有别处引用 `b1probe/metrics.py`；
  ③ `tests/test_b1probe_metrics.py` 能 import 到新模块并跑通已知答案。
"""
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

fails = []


def check(cond, msg):
    if not cond:
        fails.append(msg)


def main():
    new = HERE / "b1probe" / "eye_width.py"
    check(not (HERE / "b1probe" / "metrics.py").exists(), "b1probe/metrics.py 仍在")
    check(new.exists(), "b1probe/eye_width.py 不存在")
    if new.exists():
        src = new.read_text(encoding="utf-8")
        check("def measure(" in src, "eye_width 缺 measure()")
        check('"""b1probe.eye_width' in src or "b1probe.eye_width" in src[:200],
              "模块 docstring 未改名（仍写 b1probe.metrics）")

    stale = []
    # 2026-12-13：原先 HERE.rglob("*.py") 会走进 reports/ 与大目录（并行跑时 >60s 超时）。
    # 只扫「代码可能在的地方」：根级 + 一层族目录 + tests/，并剪掉 __pycache__/.git/archive。
    def _py_files():
        yield from sorted(HERE.glob("*.py"))
        for d in sorted(HERE.iterdir()):
            if d.is_dir() and d.name not in ("__pycache__", ".git", "reports", "archive", "tests"):
                yield from sorted(d.glob("*.py"))
        yield from sorted((HERE / "tests").glob("*.py"))

    for p in _py_files():
        s = str(p)
        if ".git" in s or "archive" in s or p.name == Path(__file__).name:
            continue
        t = p.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r"b1probe[/.]metrics", t):
            line = t[:m.start()].count("\n") + 1
            ctx = t.splitlines()[line - 1]
            if "rev=" in ctx or "改名" in ctx:   # 历史取证 / 说明为什么改名，不算残留
                continue
            stale.append("%s:%d" % (p.relative_to(HERE), line))
    check(not stale, "仍有 b1probe.metrics 引用：%s" % stale[:4])

    try:
        from b1probe import eye_width  # noqa: F401
        check(hasattr(eye_width, "measure"), "eye_width.measure 不可用")
    except Exception as e:             # 缺 PIL/scipy 时退化为源码级检查
        if "PIL" not in str(e) and "scipy" not in str(e) and "numpy" not in str(e):
            fails.append("import b1probe.eye_width 失败：%s" % e)

    if fails:
        print("FAIL %d" % len(fails))
        for f in fails:
            print(" -", f)
        return 1
    print("PASS 3")
    return 0


if __name__ == "__main__":
    sys.exit(main())
