# -*- coding: utf-8 -*-
"""rigcheck console entry —— `pip install -e _rigcheck` 之后唯一该被用户记住的入口。

只做转发：真正的编排在 `run.py`（不在安装包里再写一份），所以 `rigcheck <子命令>` 与
`python _rigcheck/run.py <子命令>` 行为逐字一致，不存在两套口径。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from proc_io import py_argv  # noqa: E402


def main(argv=None) -> int:
    tools = Path(__file__).resolve().parent.parent      # _rigcheck/
    run_py = tools / "run.py"
    if not run_py.is_file():
        print(f"× 找不到 run.py：{run_py}\n"
              f"  这个入口只支持可编辑安装：pip install -e <仓库>/_rigcheck", file=sys.stderr)
        return 2
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(tools)] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    return subprocess.call(
        py_argv(run_py, *list(argv) if argv is not None else sys.argv[1:]),
        env=env)


if __name__ == "__main__":
    sys.exit(main())
