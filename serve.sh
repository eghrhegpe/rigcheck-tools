#!/bin/sh
# serve.sh — 资产控制台启动器（POSIX shell）。等价于 serve.cmd 的另一腿：
# 切 UTF-8、回仓库根、跑 run.py serve。python 在 mac/linux 上默认已是 UTF-8，
# 这里显式设一遍是为了管道重定向与 CI（见 docs/143、docs/146 §四-2）。
# 用法：sh _rigcheck/serve.sh [--port 8123]
set -e
cd "$(dirname "$0")/.."
export PYTHONUTF8=1
export PYTHONIOENCODING=utf-8
if command -v python3 >/dev/null 2>&1; then PY=python3; else PY=python; fi
exec "$PY" _rigcheck/run.py serve "$@"
