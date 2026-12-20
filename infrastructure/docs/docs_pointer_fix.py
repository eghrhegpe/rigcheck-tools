#!/usr/bin/env python3
"""docs_pointer_fix.py — 把 docs 里指向「已搬进族目录」的旧指针改成真实路径。

为什么需要它：分层搬家是「族目录放一份 + 根上旧件不删」的机械动作，一天搬了
anim/uv/hair/part/pmx/weight/shot/pose 八族；每搬一族，docs 里就有几十处
`_rigcheck/foo.py` 变成死指针，docs_lint 判红，后面的账本/回归全被 skip。
红一次改一次 1000 处文本不是治理，是重复劳动——指针对得上文件表这件事应当是命令。

用法（在 _rigcheck 里跑，root 给主仓）：
    python3 infrastructure/docs/docs_pointer_fix.py /home/user/dev/AI-3d-model-library --check
    python3 infrastructure/docs/docs_pointer_fix.py /home/user/dev/AI-3d-model-library --write

只改**确实搬走**的模块（族目录里存在、根上不存在）；根上还在的、reports/ 路径、
C++/第三方名字一律不动。生成块（auto:xxx）由 `run.py table --write` 负责，本工具也改，
但改完要再跑一次 table --write 让生成块自洽。
"""
import re
import subprocess
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parents[1]
for _p in (str(_ROOT), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import run_capture, git_argv  # noqa: E402
from paths import tool_logical  # noqa: E402
from paths_hash import LOGICAL_TOOL_PREFIX_SLASH  # noqa: E402

HERE = TOOL_REPO_ROOT


def table(root: Path = HERE) -> dict:
    """→ {stem: 族内相对路径}，只收「根上没有、族目录里有」的 .py。"""
    try:
        out = run_capture(git_argv(str(root), "ls-tree", "-r", "--name-only", "HEAD"),
                          text=False, check=True).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return {}
    names = [n for n in out.splitlines() if n.endswith(".py")]
    roots = {n for n in names if "/" not in n}
    moved = {}
    for n in sorted(names):
        if "/" not in n:
            continue
        stem = n.rsplit("/", 1)[-1]
        if stem.startswith("__"):          # __init__.py 之类：出现在散文里也不能当路径替换
            continue
        if stem[:-3] + ".py" in roots:
            continue
        moved.setdefault(stem, n)
    return moved


# 块级生成块的真实约定（docgen._BLOCK，2026-12-12 实读 docs/016）：
#   `<!-- auto:NAME -->` 独占一行 … `<!-- /auto -->` 独占一行（收尾**不带名字**）。
# 旧正则按 `<!-- /auto:NAME -->` 写，与仓库里 0 个真块匹配 → 生成块被当散文，
# 于是「改完 docs 再 table --write 又回裸名」的循环被误判成 docgen 的锅。
AUTO_BLOCK = re.compile(r"(?ms)^[ \t]*<!--\s*auto:[\w.-]+\s*-->[ \t]*\n.*?^[ \t]*<!--\s*/auto(?::[\w.-]+)?\s*-->[^\n]*$")


def prose(text: str) -> str:
    """去掉生成块（auto:xxx）：块里的文件名是**标签列**，不是路径；它过期由
    `run.py table --check` 管，不该由指针闸重复报（会形成"修完又被重生成覆盖"的死循环）。"""
    return AUTO_BLOCK.sub("", text)


# 名字**含扩展名**（moved 的键就是 `glb_probe.py` 这种形态），所以必须允许点号分段
_PAT: dict = {}


def _patterns(moved: dict):
    """一次编译两条合并正则（裸名 / `_rigcheck/` 前置）。

    2026-12-15 实测：原实现对 1132 个名字各跑一次 `re.search` 且 `_rigcheck/{stem} in text`
    ——599 篇文档 ⇒ 68 万次正则，`re` 的 512 条模式缓存被击穿，实际 122s 且通常 0 处改动。
    合并成一条 alternatively 的正则后每篇只扫两遍，语义不变（边界与前置前缀都照旧）。
    """
    key = (len(moved), tuple(sorted(moved)))
    if key in _PAT:
        return _PAT[key]
    alt = "|".join(re.escape(s) for s in sorted(moved, key=len, reverse=True))
    pats = (re.compile(rf"(?<![\w/])(?:{alt})(?![\w])"),
            re.compile(rf"_rigcheck/(?:{alt})(?![\w])"))
    _PAT[key] = pats
    return pats


def stale(text: str, moved: dict) -> list:
    """→ 该文本里还指向旧位置的模块名（去重，按出现顺序）。"""
    out: list = []
    text = prose(text)
    if not moved:
        return out
    bare, under = _patterns(moved)
    for m in bare.finditer(text):
        stem = m.group(0)
        if stem not in out:
            out.append(stem)
    for m in under.finditer(text):
        stem = m.group(0)[len(LOGICAL_TOOL_PREFIX_SLASH):]
        if stem not in out:
            out.append(stem)
    return out


def rewrite(text: str, moved: dict) -> str:
    """只改生成块**之外**的文本：块内是标签列，改了下次重生成又回去（白改）。"""
    def fix(seg: str) -> str:
        for stem, real in moved.items():
            seg = seg.replace(tool_logical(stem), tool_logical(real))
            seg = re.sub(rf"(?<![\w/]){re.escape(stem)}(?![\w])", real, seg)
        return seg

    out, last = [], 0
    for m in AUTO_BLOCK.finditer(text):
        out.append(fix(text[last:m.start()]))
        out.append(m.group(0))
        last = m.end()
    out.append(fix(text[last:]))
    return "".join(out)


def run(docs: Path, moved: dict, write: bool) -> tuple:
    """→ (需要改的文件数, 旧指针处数)。没有可替换目标的（模块已整体删除）不计入，
    那种情况要人决定把那句话改成什么，工具只负责"搬走"这一类机械修复。"""
    files = 0
    occ = 0
    for p in sorted(docs.rglob("*.md")):
        s = p.read_text(encoding="utf-8", errors="replace")
        gone = stale(s, moved)
        if not gone:
            continue
        new = rewrite(s, moved)
        if new == s:
            continue
        files += 1
        occ += len(gone)
        if write:
            p.write_text(new, encoding="utf-8")
        elif occ <= 10:   # 检查模式也点名：CI 上只有汇总行时，无法知道是哪几处
            for stem in gone:
                print(f"  · {p.relative_to(docs.parent).as_posix()}：{stem} → {moved[stem]}")
    return files, occ


def main(argv=None) -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(argv[0]) if argv and not argv[0].startswith("-") else Path.cwd().parent
    docs = root / "docs"
    if not docs.is_dir():
        print("找不到 %s（root 给主仓根，不是 _rigcheck）" % docs)
        return 2
    moved = table()
    changed, occ = run(docs, moved, write="--write" in argv)
    if "--write" in argv:
        print("docs 指针：改了 %d 个文件（%d 处旧指针）" % (changed, occ))
        print("接着跑 `python3 run.py table %s --write` 让生成块自洽" % root)
        return 0
    print("docs 指针：%d 个文件仍指向旧位置（%d 处）→ --write 修" % (changed, occ))
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
