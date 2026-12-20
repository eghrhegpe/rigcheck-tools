# -*- coding: utf-8 -*-
"""infrastructure/registry/archive.py — 退役候选与归档动作（纯 stdlib）

为什么有它：`toollint` 只罚「未挂索引」，不罚「该退役」。于是每轮实验留下的 probe
只要在 016 有一行就永久合法，266 个脚本里 33 个是「有 main、没人 import、不在 TOOLS、
技能包不提」的孤立件（docs/797 §三）。

本命令不改判定，只给两条路：
    run.py archive --list            # 列候选（只读）
    run.py archive <stem> [<stem>]   # git mv 到 legacy/ 并更新 016 行

判定六条全满足才算候选：
  ① 不在 rigcheck_tools.TOOLS（没有台账）
  ② 不被 run.py 的 _script() 调（没有子命令入口）
  ③ 没被任何其他脚本 import（不是库）
  ④ 不在 .agents/skills/** 里出现（不是操作路径）
  ⑤ 不被 test_*.py 提及（测试钉住的件移走会红——12-06 实测 arp_headless_patch / crop_turnaround）
  ⑥ docs 里没有「命令式引用」，且不落在手册段（≤199）/权威文档——否则文档仍在教人跑它，
     移进 legacy 等于让说明书指向退役件（12-06 实测 14 个候选全部命中此条）
仅列根级可搬脚本，并要求有 __main__。族目录继续参与引用检查，不纳入根级归档。
"""
import os as _os, sys as _sys  # layout bootstrap
_rc_ROOT = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
if _rc_ROOT not in _sys.path:
    _sys.path.insert(0, _rc_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import functools
import re
import subprocess
import sys
from pathlib import Path

from rigcheck_util import ensure_utf8_stdio, run_capture, git_argv, REPO_ROOT

HERE = TOOL_REPO_ROOT
ROOT = REPO_ROOT
LEGACY = HERE / "legacy"


def _files():
    import registry
    return registry.script_paths(HERE)


def _tools():
    import registry
    return registry.registered_stems()


def _entry_keys():
    run = HERE / "run.py"
    if not run.exists():
        return set()
    return set(re.findall(r'_script\("([a-z0-9_]+)"\)', run.read_text(encoding="utf-8")))


def _sources(files):
    """一次读入 {path: text}。`_imported()` 与 `plan()` 原先各读一遍，1131 个文件就是 2262 次读盘。"""
    return {p: p.read_text(encoding="utf-8", errors="ignore") for p in files}


def _imported(files, src=None):
    src = _sources(files) if src is None else src
    out = set()
    for p in files:
        s = src[p]
        # `import a, b as c` 旧正则只抓到 a，漏掉 b 会把仍被调用的库误归档。
        for m in re.finditer(r"^\s*(from\s+([a-z_][a-z0-9_.]*)\s+import|import\s+([^\n#]+))", s, re.M):
            if m.group(2):
                names = [m.group(2).split(".")[0]]
            else:
                names = []
                for part in m.group(3).split(","):
                    nm = part.strip().split()[0].split(".")[0] if part.strip() else ""
                    if re.match(r"^[a-z_][a-z0-9_]*$", nm):
                        names.append(nm)
            for nm in names:
                if (HERE / (nm + ".py")).exists() and nm != p.stem:
                    out.add(nm)
    return out


def _skills_text():
    base = ROOT / ".agents" / "skills"
    if not base.is_dir():
        return ""
    return " ".join(p.read_text(encoding="utf-8", errors="ignore") for p in base.rglob("*.md"))


MANUAL_MAX = 199          # 0–199 是手册/契约段（001 验收判据 / 002 / 003 / 008 / 016 …）


def _authority_docs():
    try:
        from infrastructure.registry.spec import AUTHORITY
        return {m["doc"] for m in AUTHORITY.values()}
    except Exception:
        return set()


@functools.lru_cache(maxsize=1)
def _docs_index():
    """docs/*.md 一次扫完，建「符号 → [(篇号, 全文)]」倒排。

    为什么要有：plan() 对每个候选脚本各调一次 _docs_ops，而旧实现每次重读全部 490 篇。
    1131 个 stem × 490 篇 ≈ 55 万次 read_text（实测 25s，占了快速门禁的 1/4 预算）。
    倒排只读一遍盘，之后每次查询是内存里的短列表遍历。
    """
    idx = {}
    for d in sorted((ROOT / "docs").glob("*.md")):
        t = d.read_text(encoding="utf-8", errors="ignore")
        for sym in set(re.findall(r"[a-z_][a-z0-9_]*", t)):
            idx.setdefault(sym, []).append((d.name[:3], t))
    return idx


@functools.lru_cache(maxsize=None)
def _docs_ops(stem):
    """docs 里是否把这个脚本当「操作指令」：命令式引用，或引用落在手册段/权威文档。"""
    cmd = re.compile(r"(?:python|blender)[^\n]{0,60}" + re.escape(stem) + r"\.py")
    auth = _authority_docs()
    out = []
    for num, t in _docs_index().get(stem, []):
        manual = num.isdigit() and int(num) <= MANUAL_MAX
        if cmd.search(t) or manual or num in auth:
            out.append(num)
    return out


def _test_text():
    return " ".join(p.read_text(encoding="utf-8", errors="ignore")
                    for p in sorted(HERE.glob("test_*.py")))


@functools.lru_cache(maxsize=1)
def _mention_index():
    """skills + tests 里出现过的符号集合。

    plan() 原先对 1131 个 stem 各跑一次正则扫约 4MB 语料（≈4.5GB 扫描）。
    抽成倒排集合后是 O(1) 查表，语义等价：原判据是整词匹配，
    这里按 `[a-z_][a-z0-9_]*` 抽词后精确判成员。
    """
    text = _skills_text() + " " + _test_text()
    return set(re.findall(r"[a-z_][a-z0-9_]*", text))


def plan():
    files = _files()
    src = _sources(files)
    tools, keys, imported = _tools(), _entry_keys(), _imported(files, src)
    mentioned = _mention_index()
    cand = []
    for p in files:
        # move() only supports root scripts; family files still contribute
        # imports/references above, but must not be listed as movable.
        if p.parent != HERE:
            continue
        n = p.stem
        s = src[p]
        if n.startswith("test_") or n in tools or n in keys or n in imported:
            continue
        if '__name__ == "__main__"' not in s:
            continue
        if n in mentioned:
            continue
        if _docs_ops(n):
            continue
        cand.append(n)
    return sorted(cand)


def _doc16():
    hits = sorted((ROOT / "docs").glob("016-*.md"))
    return hits[0] if hits else None


def rewrite_refs(stems):
    """把 docs 里 `_rigcheck/<stem>.py` 改写成 `_rigcheck/legacy/<stem>.py`，防断链。"""
    n = 0
    for d in (ROOT / "docs").glob("*.md"):
        t = d.read_text(encoding="utf-8", errors="ignore")
        new = t
        for stem in stems:
            new = re.sub(r"_rigcheck/(?!" + "legacy/)" + re.escape(stem) + r"\.py",
                         f"_rigcheck/legacy/{stem}.py", new)
            new = re.sub(r"_rigcheck\\(?!" + "legacy\\\\)" + re.escape(stem) + r"\.py",
                         f"_rigcheck\\\\legacy\\\\{stem}.py", new)
        if new != t:
            d.write_text(new, encoding="utf-8")
            n += 1
    return n


def move(stems):
    doc = _doc16()
    LEGACY.mkdir(exist_ok=True)
    done, skipped = [], []
    for n in stems:
        src = HERE / (n + ".py")
        if not src.exists():
            skipped.append((n, "文件不存在"))
            continue
        if n in plan():
            pass
        elif not (HERE / "legacy" / (n + ".py")).exists():
            skipped.append((n, "不满足候选四条（先 --list 确认）"))
            continue
        dst = LEGACY / (n + ".py")
        # git mv 保留历史；非 git 环境退回 rename
        cp = run_capture(git_argv(None, "mv", f"{n}.py", f"legacy/{n}.py"), cwd=HERE)
        if cp.returncode != 0:
            try:
                src.rename(dst)
            except Exception as e:
                skipped.append((n, f"移动失败：{e}"))
                continue
        if doc:
            t = doc.read_text(encoding="utf-8")
            new = re.sub(r"(\|\s*`" + re.escape(n) + r"\.py`\s*\|[^\n]*?)(\s*\|\s*)$",
                         r"\1（已归档 `legacy/`）\2", t, count=1, flags=re.M)
            if new != t:
                doc.write_text(new, encoding="utf-8")
        done.append(n)
    if done:
        rewrite_refs(done)
    return done, skipped


def main(argv=None):
    ensure_utf8_stdio()
    argv = argv if argv is not None else sys.argv[1:]
    if not argv or "--list" in argv:
        cand = plan()
        print(f"归档候选 {len(cand)} 个（非工具/无入口/无人 import/技能包不提）：")
        for c in cand:
            print("  " + c)
        print(f"共 {len(cand)} 个候选（要看全用 --list；要退就点名 stem）")
        return 0
    done, skipped = move([a for a in argv if not a.startswith("-")])
    for d in done:
        print(f"  已归档 {d}.py → _rigcheck/legacy/")
    for n, why in skipped:
        print(f"  跳过 {n}：{why}")
    return 0 if not skipped else 1


if __name__ == "__main__":
    sys.exit(main())
