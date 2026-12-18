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

print("run_capture 全过")
