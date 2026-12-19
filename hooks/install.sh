#!/bin/sh
# 装 pre-commit / pre-push（不覆盖别人已有的 hook；已有则备份成 .bak）。
#
# 2026-12-13 事故：本仓 `core.hooksPath=.githooks`，而本脚本硬编码 `.git/hooks`
# ⇒ pre-push 装到了 git **根本不会读**的目录，闸看着装好了、其实没接上。
# push 直接放行，跟没装一模一样。所以现在先问 git 要落点，拿不到才退回 .git/hooks。
set -e
here=$(cd "$(dirname "$0")" && pwd)
root=$(git rev-parse --show-toplevel)

# 落点解析**只在 hook_integrity_check.py 一处**——sh 里再抄一遍解析规则，
# 就是「清单多处手抄」那个病根的第 N 次复发。
hdir=$(python3 "$root/infrastructure/lint/hook_integrity_check.py" --root "$root" --print-dir 2>/dev/null || true)
[ -n "$hdir" ] || hdir="$root/.git/hooks"   # python 不可用时退回默认，但会走静态自检报警
mkdir -p "$hdir"

if [ "$(cd "$(dirname "$here")" && pwd)" != "$root" ] && [ ! -f "$root/_rigcheck/hooks/pre-commit" ]; then
  echo "找不到 precommit_paths.py 的落点：$root" ; exit 1
fi

install_hook() {   # $1=源 hook 名  $2=判重标记  $3=放行变量说明
  src="$here/$1"; dst="$hdir/$1"
  # For the tool repo, both installation modes use the same forwarding hook.
  if [ "$(dirname "$here")" = "$root" ] && [ -f "$root/.githooks/$1" ]; then
    src="$root/.githooks/$1"
  fi
  [ -f "$src" ] || return 0
  if [ -f "$dst" ] && ! grep -qF "$2" "$dst"; then
    mv "$dst" "$dst.bak"
    echo "已备份原 hook → $dst.bak"
  fi
  [ "$src" = "$dst" ] || cp "$src" "$dst"
  chmod +x "$dst"
  echo "已安装：$dst（$3）"
}

install_hook pre-commit "precommit_paths.py" "清单 .session_paths，放行 SKIP_PRECOMMIT=1"
# push 侧：契约 fast 层。失败**阻止** push。
install_hook pre-push "toollint.py" "--tier fast，放行 SKIP_PREPUSH=1（留痕）"

# 装完自检：git 到底认不认这个文件
if [ -f "$hdir/pre-push" ]; then
  if git -C "$root" help -a 2>/dev/null | grep -q "hook run"; then
    echo "落点确认：core.hooksPath=${hdir#$root/}（git hook run pre-push 可直接验）"
  fi
fi
