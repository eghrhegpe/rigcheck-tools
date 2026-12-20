# -*- coding: utf-8 -*-
"""test_code_index.py — 符号/引用反查的判据（R44-F2/F3 落地）

**它钉什么**：
  ① `symbols` 能在 AST 层找到「函数在哪」（`cmd_brief` 命中的是 run.py 且带行号）；
  ② `refs` 能答「谁 import 了我」（uv_peek 的 import 边含 flowcheck）、
     「谁只是字符串提到我」与「哪些 docs 引我」分开报；
  ③ run.py 模块 import 驱动的脚本（code_index 自己）不被误报成「无入口」；
  ④ 输出路径是仓内相对（可换机），不是绝对路径；
  ⑤ 非法正则退化为字面量搜，不崩；
  ⑥ `run.py symbols/refs` 子命令接线可用（--json 顶层 list/dict）。

跑法：`python _rigcheck\\test_code_index.py`（或 `run.py selftest --only code_index`）
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent.parent
PY = sys.executable
sys.path.insert(0, str(HERE))
from infrastructure.registry import code_index  # noqa: E402

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


def check_true(name, cond, detail=""):
    if not cond:
        FAILS.append(f"{name}: 条件不成立 {detail}")


def run_subprocess(*argv):
    return subprocess.run([PY, str(HERE / "run.py")] + list(argv),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


MODS = code_index.scan_modules(HERE)

# ── ① symbols：函数定位 ──
hits = code_index.search(MODS, r"^cmd_brief$")
check("cmd_brief 命中数", len(hits), 1)
if hits:
    check("cmd_brief 文件", hits[0]["file"], "run.py")
    check("cmd_brief 类型", hits[0]["kind"], "def")
    check_true("cmd_brief 行号>0", hits[0]["line"] > 0)
    check_true("cmd_brief 带 docstring", "单资产简报" in hits[0]["doc"])

# 模块自身也能被搜到；test_* 默认不出现
check("默认不含 test_*", any(h["file"].startswith("test_") for h in
                             code_index.search(MODS, "test_", limit=0)), False)
check_true("--tests 含 test_*", any(h["file"].startswith("test_") for h in
                                    code_index.search(MODS, "test_", include_tests=True, limit=0)))

# 中文 docstring 搜（--doc）
zh = code_index.search(MODS, "超线", in_doc=True, limit=0)
check_true("docstring 中文可搜", len(zh) > 0)

# ⑤ 非法正则退化
rx, warn = code_index._compile("(")
check_true("非法正则给告警", bool(warn))
check_true("非法正则仍可编译", rx is not None)

# 族目录不是写死名单：任何「顶层目录 + __init__.py」都算（weight/ shot/ 都是后加的）
# HERE 就是工具仓根；仓内跑工具会产出同名空壳 `_rigcheck/_rigcheck/`（只有 reports），
# 不能拿它的存在当「当前在主仓根」的判据，否则族目录变 []。直接扫 HERE。
_fams = code_index.families(HERE)
check_true("族目录自动发现（含 tools/anim/shot；分层族在 tools/*）",
           {"tools", "anim", "shot"} <= set(_fams), _fams)

# ── ② refs：import 边 / 字符串提及 / docs 三分 ──
_ref_root = HERE if not (HERE / "docs").is_dir() else code_index.ROOT
ref_uv = code_index.references("uv_peek", MODS, root=_ref_root)
check_true("uv_peek 找到", ref_uv.get("found"))
# 2026-12-12 分层后真源在族目录：索引必须扫进去，否则 refs/symbols 对半个仓失明
check_true("族目录进索引（tools/uv/uv_peek.py）",
           str((MODS.get("uv_peek") or {}).get("path", "")).replace("\\", "/").endswith("tools/uv/uv_peek.py"),
           str((MODS.get("uv_peek") or {}).get("path")))
# 2026-12-12：uv_peek 已分层到 uv/，flowcheck 不再 import 它（旧断言的事实起源消失了）。
# 改成一条**结构稳定**的边：tools/uv/uv_verdict.py 里确实 `import uv_swap_core`，看反查能不能抓到。
_ref_core = code_index.references("uv_swap_core", MODS)
check_true("uv_swap_core 被 uv_verdict import",
           "uv_verdict" in _ref_core.get("importers", []), _ref_core.get("importers"))
check_true("uv_peek 有字符串提及", len(ref_uv["mentions"]) > 0)
# 独立 worktree 没有主仓 docs/：docs 引用是环境事实，缺料时显式跳过而不是假红。
if (_ref_root / "docs").is_dir():
    check_true("uv_peek 被 docs 引用", ref_uv["docs_total"] > 0)
else:
    print("  SKIP uv_peek 被 docs 引用：当前布局无主仓 docs/（独立 worktree）")
check_true("refs 文件路径是仓内相对", ref_uv["file"].startswith("_rigcheck/"), ref_uv["file"])

# ③ run.py 模块 import 驱动的不算无入口
with patch.object(code_index, "_tools_entry", wraps=code_index._tools_entry) as read_tools:
    ref_ci = code_index.references("code_index", MODS)
check("一次反查只读一遍工具台账", read_tools.call_count, 1)
check_true("code_index 被 run.py import", ref_ci.get("imported_by_run"))
check_true("code_index 不是 TOOLS 台账件", not ref_ci.get("in_tools"))

# 未知名有候选、不抛
ref_x = code_index.references("uv_peek_zzz", MODS)
check("未知目标 found", ref_x.get("found"), False)
check_true("未知目标给相近候选", isinstance(ref_x.get("candidates"), list))

# 进了 TOOLS 台账但 run.py 不直接调（entry=None）的一次性工具：不冒充子命令
ref_bs = code_index.references("shot_batch_backfill", MODS)
check_true("台账件识别", ref_bs.get("in_tools"))
check_true("entry=None 与通用 raw 都不算专属子命令",
           not ref_bs.get("entry") or ref_bs.get("entry") == "raw", ref_bs.get("entry"))

# ── ⑥ 子命令接线 ──
p = run_subprocess("symbols", "cmd_refs", "--json")
check("symbols rc", p.returncode, 0)
try:
    arr = json.loads(p.stdout)
    check_true("symbols --json 是 list", isinstance(arr, list) and len(arr) >= 1)
except json.JSONDecodeError:
    FAILS.append(f"symbols --json 不是 JSON：{p.stdout[:120]}")

# Keep an actual subprocess for symbols. For refs, exercise the same public
# parser and dispatcher in-process; only reuse the real, already-built index.
import run as runner

with patch.object(code_index, "scan_modules", return_value=MODS), \
        patch.dict(os.environ, {"RIGCHECK_NO_NUDGE": "1"}), \
        contextlib.redirect_stdout(io.StringIO()) as ref_out, \
        contextlib.redirect_stderr(io.StringIO()):
    ref_rc = runner.main(["refs", "uv_peek", "--json"])
    with contextlib.redirect_stdout(io.StringIO()):
        missing_rc = runner.main(["refs", "no_such_script_zzz"])
check("refs rc", ref_rc, 0)
try:
    obj = json.loads(ref_out.getvalue())
    check_true("refs --json 是 dict 且 found", isinstance(obj, dict) and obj.get("found"))
except json.JSONDecodeError:
    FAILS.append(f"refs --json 不是 JSON：{ref_out.getvalue()[:120]}")

check("未知脚本 rc=2", missing_rc, 2)

# 文本结果截断不应影响 AST 导入边，即使真正的消费者排在所有提及之后。
with tempfile.TemporaryDirectory() as d:
    fixture = Path(d)
    target = "test_index_target_example"
    (fixture / f"{target}.py").write_text("def target_fn(): pass\n", encoding="utf-8")
    (fixture / "a_notes.py").write_text(f"# {target}\n" * (code_index._MAX_MENTIONS + 1),
                                       encoding="utf-8")
    (fixture / "z_consumer.py").write_text(f"import {target}\n", encoding="utf-8")
    (fixture / "docs").mkdir()
    (fixture / "docs" / "ref.md").write_text(f"See {target}.\n", encoding="utf-8")
    fixture_mods = code_index.scan_modules(fixture)
    for order in (fixture_mods, dict(reversed(list(fixture_mods.items())))):
        limited = code_index.references(target, order, root=fixture)
        check("文本封顶不截断后置 AST 导入者", limited["importers"], ["z_consumer"])
        check("文本提及仍封顶", len(limited["mentions"]), code_index._MAX_MENTIONS)
        check("文档引用独立", limited["docs"], ["ref.md"])

# 根级已有 test_* 时，CLI 仍要显式把 tests/ 纳入；不带 --tests 则保持隔离。
with tempfile.TemporaryDirectory() as d:
    fixture = Path(d)
    (fixture / "tests").mkdir()
    (fixture / "test_root_index.py").write_text("def first_test_probe(): pass\n", encoding="utf-8")
    (fixture / "tests" / "test_root_index.py").write_text("def shadow_test_probe(): pass\n",
                                                         encoding="utf-8")
    (fixture / "producer.py").write_text("def producer(): pass\n", encoding="utf-8")
    (fixture / "tests" / "test_nested_index.py").write_text("def nested_index_probe(): pass\n",
                                                           encoding="utf-8")
    with patch.object(code_index, "HERE", fixture), \
            patch.dict(os.environ, {"RIGCHECK_NO_NUDGE": "1"}):
        for flags, expected_rc in (([], 2), (["--tests"], 0)):
            with contextlib.redirect_stdout(io.StringIO()) as captured:
                rc = runner.main(["symbols", "^nested_index_probe$", *flags, "--json"])
            check(f"CLI tests/ 范围 {flags}", rc, expected_rc)
            rows = json.loads(captured.getvalue())
            check(f"CLI tests/ 真实命中 {flags}",
                  [row["name"] for row in rows], ["nested_index_probe"] if flags else [])

    # 现成的主索引不需要重新解析非测试件。默认 API 命中和扫描优先顺序保持。
    index_without_tests = {k: v for k, v in code_index.scan_modules(fixture).items()
                           if not k.startswith("test_")}
    with patch.object(code_index, "HERE", fixture), \
            patch.object(code_index.ast, "parse", wraps=code_index.ast.parse) as parse:
        selected = code_index.search(index_without_tests, "^(nested_index|first_test|shadow_test)_probe$",
                                     include_tests=True)
    check("测试索引扩展只重解析测试件", parse.call_count, 2)
    check("测试索引扩展命中且保留根级同名优先", sorted(row["name"] for row in selected),
          ["first_test_probe", "nested_index_probe"])


if FAILS:
    for f in FAILS:
        print("✗ " + f)
    print(f"test_code_index：{len(FAILS)} 项未过")
    sys.exit(1)
print("test_code_index：全部通过")