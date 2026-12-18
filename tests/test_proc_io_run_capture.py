# -*- coding: utf-8 -*-
"""test_proc_io_run_capture.py — run_capture 的 UTF-8/替换字符/返回值/check 行为。"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from proc_io import run_capture  # noqa: E402


cp = run_capture([sys.executable, "-c",
                  "import sys; sys.stdout.write('裙摆\\n'); sys.stderr.write('err\\n'); sys.exit(3)"])
assert cp.returncode == 3, cp.returncode
assert cp.stdout == "裙摆\n", repr(cp.stdout)
assert cp.stderr == "err\n", repr(cp.stderr)

bad = run_capture([sys.executable, "-c",
                   "import sys; sys.stdout.buffer.write(b'ok\\xff\\n')"])
assert bad.returncode == 0, bad.returncode
assert bad.stdout == "ok\ufffd\n", repr(bad.stdout)

with tempfile.TemporaryDirectory() as td:
    cp_cwd = run_capture([sys.executable, "-c", "import os; print(os.getcwd())"], cwd=Path(td))
    assert os.path.realpath(cp_cwd.stdout.strip()) == os.path.realpath(td), cp_cwd.stdout

try:
    run_capture([sys.executable, "-c", "import sys; sys.exit(7)"], check=True)
    raise AssertionError("check=True should raise")
except subprocess.CalledProcessError as exc:
    assert exc.returncode == 7, exc.returncode

raw = run_capture([sys.executable, "-c",
                   "import sys; sys.stdout.buffer.write(b'\\xff\\x00ok')"], text=False)
assert raw.stdout == b"\xff\x00ok", raw.stdout

merged = run_capture([sys.executable, "-c",
                      "import sys; print('out'); sys.stderr.write('err')"],
                     stderr=subprocess.STDOUT)
assert "out" in merged.stdout and "err" in merged.stdout, merged.stdout
assert merged.stderr is None, merged.stderr

quiet = run_capture([sys.executable, "-c", "print('x')"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
assert quiet.stdout is None and quiet.stderr is None

print("run_capture 全过")


# AST 守卫：已导入 run_capture 的活跃脚本不得再出现简单 capture_output+text True 的 subprocess.run
import ast

ROOT_DIR = ROOT
bad = []
for fp in ROOT_DIR.rglob("*.py"):
    rel = fp.relative_to(ROOT_DIR).as_posix()
    if (rel.startswith(("tests/", "reports/", "archive/", "_archive/")) or "/tests/" in rel
            or "/reports/" in rel or "/archive/" in rel or "/_archive/" in rel or "egg-info" in rel
            or rel.startswith(".")):
        continue
    try:
        src = fp.read_text(encoding="utf-8")
        tree = ast.parse(src)
    except Exception:
        continue
    imports_run = any(
        isinstance(n, ast.ImportFrom) and n.module in ("proc_io", "rigcheck_util")
        and any((a.asname or a.name) == "run_capture" for a in n.names)
        for n in tree.body
    )
    if not imports_run:
        continue
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "run" and isinstance(n.func.value, ast.Name)
                and n.func.value.id == "subprocess"):
            continue
        kws = {k.arg: k for k in n.keywords if k.arg}
        if "capture_output" in kws and "text" in kws:
            if (isinstance(kws["capture_output"].value, ast.Constant)
                    and kws["capture_output"].value.value is True
                    and isinstance(kws["text"].value, ast.Constant)
                    and kws["text"].value.value is True):
                bad.append(f"{rel}:{n.lineno}")
assert not bad, "仍有脚本导入 run_capture 但保留简单 subprocess.run 捕获: " + ", ".join(bad)
print("run_capture AST 守卫通过")


# AST 守卫 2：活跃脚本不得再用 subprocess.check_output / 带捕获或重定向参数的 subprocess.run
bad2 = []
for fp in ROOT.rglob("*.py"):
    rel = fp.relative_to(ROOT).as_posix()
    if (rel.startswith(("tests/", "reports/", "archive/", "_archive/")) or "/tests/" in rel
            or "/reports/" in rel or "/archive/" in rel or "/_archive/" in rel or "egg-info" in rel
            or rel.startswith(".")):
        continue
    try:
        tree2 = ast.parse(fp.read_text(encoding="utf-8"))
    except Exception:
        continue
    for n in ast.walk(tree2):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and isinstance(n.func.value, ast.Name) and n.func.value.id == "subprocess"):
            continue
        if n.func.attr == "check_output":
            bad2.append(f"{rel}:{n.lineno}")
            continue
        if n.func.attr == "run":
            kws = {k.arg for k in n.keywords if k.arg}
            if kws & {"capture_output", "stdout", "stderr"}:
                bad2.append(f"{rel}:{n.lineno}")
assert not bad2, "仍有直调 subprocess 捕获/重定向: " + ", ".join(bad2)
print("subprocess 捕获统一 AST 守卫通过")
