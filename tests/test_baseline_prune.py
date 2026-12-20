"""`toollint._prune_text`：三份基线的剪枝器（2026-12-11，census §十七 校准后落地）。

这条工具的坑很具体：`name_lint_baseline` 里既有「一行一条」的多行块，也有
`"diagnostics/probes/repack_scale_probe.py": {"莲·常服": 1},` 这种**单行内联块**，还有「块里只有一条、
前后都没有逗号」的形态。第一版只认一行一条 ⇒ 计划剪 6 条、实际一条没落地，
靠人眼看 lint 读数才发现——所以现在剪不到必须返回 False，由调用方报「计划了但没剪到」。

用法: python3 tests/test_baseline_prune.py
"""
import contextlib
import io
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import toollint as T

fails = []


def check(cond, msg):
    if not cond:
        fails.append(msg)


# ① 平铺集合：整行删除
src = 'FROZEN = frozenset(\n[\n    "a",\n    "gone",\n    "b",\n])\n'
new, ok = T._prune_text(src, None, "gone", None)
check(ok and '"gone"' not in new and '"a"' in new and '"b"' in new, "平铺集合没剪对：%r" % (new,))

# ② 多行块里的一项（带后逗号）
src = 'X = {\n    "f.py": {"k1": 1,\n             "k2": 2},\n}\n'
new, ok = T._prune_text(src, "f.py", "k1", None)
check(ok and '"k1"' not in new and '"k2": 2' in new, "多行块没剪对：%r" % (new,))

# ③ 块里只剩这一项（前后都没逗号）⇒ 整块删掉
src = 'X = {\n    "f.py": {"only": 1},\n    "g.py": {"keep": 1},\n}\n'
new, ok = T._prune_text(src, "f.py", "only", None)
check(ok and "f.py" not in new and "g.py" in new, "单条目块没整块删：%r" % (new,))

# ④ 计数下调（不是删）
src = 'X = {\n    "f.py": {"k": 14, "j": 2},\n}\n'
new, ok = T._prune_text(src, "f.py", "k", 3)
check(ok and '"k": 3' in new and '"j": 2' in new, "计数没下调：%r" % (new,))

# ⑤ 没这条 ⇒ 必须返回 False（否则就是静默 no-op）
_, ok = T._prune_text('X = {\n    "f.py": {"k": 1},\n}\n', "f.py", "absent", None)
check(ok is False, "找不到的条目被报成成功——又回到静默 no-op")

# ⑥ 剪完仍是合法 Python
src = 'X = {\n    "f.py": {"k": 1},\n}\n'
new, ok = T._prune_text(src, "f.py", "k", None)
try:
    compile(new, "<prune>", "exec")
except SyntaxError as e:
    fails.append("剪出语法错误：%s\n%r" % (e, new))

# ⑦ 无 status.json 时不得把 name_lint 全量冻结当成「字面量消失」
with tempfile.TemporaryDirectory() as td:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        T.prune_baselines(td, write=False)
    out = buf.getvalue()
    check("name_lint_baseline 跳过" in out and "name_lint_baseline:" not in out,
          "无 status.json 仍在剪 name_lint_baseline：\n" + out[:500])
    rep = os.path.join(td, "reports")
    os.makedirs(rep, exist_ok=True)
    with open(os.path.join(rep, "status.json"), "w", encoding="utf-8") as fh:
        json.dump({"assets": [{"dir": "foo-bar", "asset_id": "x"}]}, fh)
    buf2 = io.StringIO()
    with contextlib.redirect_stdout(buf2):
        T.prune_baselines(td, write=False)
    out2 = buf2.getvalue()
    check("name_lint_baseline 跳过" not in out2,
          "有 status.json 时仍跳过 name_lint_baseline 判据")

# ⑧ 顶层按文件计数基线：删除 / 下调 / 缺项返回 False
src = "FROZEN = {\n    'a.py': 1,\n    'b.py': 3,\n}\n"
new, ok = T._prune_text(src, "<counts>", "a.py", None)
check(ok and "a.py" not in new and "'b.py': 3" in new, "计数基线删除没剪对：%r" % (new,))
new, ok = T._prune_text(src, "<counts>", "b.py", 1)
check(ok and "'b.py': 1" in new and "a.py" in new, "计数基线下调没剪对：%r" % (new,))
_, ok = T._prune_text(src, "<counts>", "absent.py", None)
check(ok is False, "计数基线缺项被报成成功")

# ⑨ 无 status.json 时，规则 25 的检视必须是「无法判（None）」，不能把空命中报成「58 条可收紧」
with tempfile.TemporaryDirectory() as td:
    check(T.name_lint_scan(__import__("pathlib").Path(td)) is None,
          "无 status.json 时 name_lint_scan 仍返回结果，可能误报全量名单可收紧")

from infrastructure.lint import baseline_prune as _bp
check(T._prune_text is _bp.prune_text and T.prune_baselines is _bp.prune_baselines,
      "toollint 与 baseline_prune 的入口别名不一致")
print("tests/test_baseline_prune.py: %s" % ("FAIL %d" % len(fails) if fails else "OK"))
for f in fails:
    print("  - " + f)
raise SystemExit(1 if fails else 0)
