#!/bin/sh
# 装 pre-commit 旁路提醒（不覆盖别人已有的 hook；已有则备份成 pre-commit.bak）。
set -e
here=$(cd "$(dirname "$0")" && pwd)
root=$(git rev-parse --show-toplevel)
src="$here/pre-commit"
dst="$root/.git/hooks/pre-commit"
if [ "$(cd "$(dirname "$src")/.." && pwd)" != "$root" ] && [ ! -f "$root/_rigcheck/hooks/pre-commit" ]; then
  echo "找不到 precommit_paths.py 的落点：$root" ; exit 1
fi
if [ -f "$dst" ] && ! grep -q "precommit_paths.py" "$dst"; then
  mv "$dst" "$dst.bak"
  echo "已备份原 hook → .git/hooks/pre-commit.bak"
fi
cp "$src" "$dst" && chmod +x "$dst"
echo "已安装：$dst（清单 .session_paths，放行 SKIP_PRECOMMIT=1）"

# push 侧：契约 fast 层（2026-12-13）。失败阻止 push。
psrc="$here/pre-push"
pdst="$root/.git/hooks/pre-push"
if [ -f "$psrc" ]; then
  if [ -f "$pdst" ] && ! grep -q "toollint.py --tier fast" "$pdst"; then
    mv "$pdst" "$pdst.bak"
    echo "已备份原 hook → .git/hooks/pre-push.bak"
  fi
  cp "$psrc" "$pdst" && chmod +x "$pdst"
  echo "已安装：$pdst（tier=fast，放行 SKIP_PREPUSH=1）"
fi
