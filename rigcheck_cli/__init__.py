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


def main(argv=None) -> int:
    tools = Path(__file__).resolve().parent.parent      # _rigcheck/
    run_py = tools / "run.py"
    if not run_py.is_file():
        # This path runs before the normal CLI configures UTF-8 streams.
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
        print(f"× 找不到 run.py：{run_py}\n"
              f"  请在工具仓根目录执行可编辑安装。\n"
              "  From the rigcheck-tools checkout, run pip install -e .", file=sys.stderr)
        return 2
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [str(tools)] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    args = sys.argv[1:] if argv is None else argv
    # 安装入口只能依赖标准库；run.py 启动后才进入源码导入环境。
    return subprocess.call([sys.executable, str(run_py), *map(str, args)], env=env)


if __name__ == "__main__":
    sys.exit(main())
