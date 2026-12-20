#!/usr/bin/env python3
"""跑表前硬前置：截图判据链的回归全绿才算“可跑表”。

    python3 preflight.py            # 快检：自洽/截图/台账/提交通道 + manifest 金样
    python3 preflight.py --full     # 加全量 test_regression（~60s）

金样（TestManifestBuildGolden）必须在这里跑：12-07 它红了三周没人发现，`--outfit`
分支的 NameError 一直带病。凡是“平时没人跑”的测试，都挂到这个入口。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import run_capture, py_argv  # noqa: E402

import subprocess
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT
FAST = [
    ("自洽判据", py_argv("test_view_selfcheck.py")),
    ("截图基线", py_argv("test_shot_base.py")),
    ("台账自洽块", py_argv("test_manifest_selfcheck.py")),
    ("提交期旁路", py_argv("test_precommit_paths.py")),
    ("manifest 金样", py_argv("test_regression.py", "TestManifestBuildGolden")),
]
FULL = [("全量回归", py_argv("test_regression.py"))]


def run(jobs):
    bad = []
    for name, cmd in jobs:
        r = run_capture(cmd, cwd=str(HERE), encoding="utf-8")
        ok = r.returncode == 0
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
        if not ok:
            tail = "\n".join((r.stdout or r.stderr or "").strip().splitlines()[-6:])
            print(f"      {tail}")
            bad.append(name)
    return bad


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    jobs = FAST + (FULL if "--full" in argv else [])
    bad = run(jobs)
    print(f"preflight: {'全绿' if not bad else '红 ' + ' / '.join(bad)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
