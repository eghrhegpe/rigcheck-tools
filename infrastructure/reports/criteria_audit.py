# -*- coding: utf-8 -*-
"""criteria_audit.py — 判据外置的「剩多少」账本（棘轮，只减不增）。

为什么要这本账：
    把阈值搬进 criteria/*.json 是分批做的，做完一批没人知道还剩多少，
    「100% 重构」就退化成口号。这里只做一件笨事：数出**还写在 if 链里的判据**，
    按文件记数，跟基线比——**新增即红，减少则要求同步下调基线**。

判据的识别口径（刻意保守，宁可漏报不可乱报）：
    · 一行里既有数字字面量比较（>= 3 / < 0.05 / > 30 …），
    · 且同一行或上下 2 行内出现 WARN / FAIL 判词，
    · 且不在 archive/ / tests/ / criteria*.py / toollint* / 本文件里。
    不算：`range(0, 3)`、`[1:]`、索引、`%` 格式化、纯 assert 里的 pytest 自测。

用法（在工具仓根）：
    python3 infrastructure/reports/criteria_audit.py            # 打印明细 + 总计
    python3 infrastructure/reports/criteria_audit.py --check    # 与 baselines/criteria_audit.json 比，新增即 rc=1
    python3 infrastructure/reports/criteria_audit.py --write    # 重写基线（减少后同步）
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json, run_capture, write_json, git_argv  # noqa: E402

import json
import re
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT
BASE = HERE / "baselines" / "criteria_audit.json"
SKIP_DIRS = {"archive", "tests", "vendor", "node_modules", "__pycache__", ".git",
             "reports"}          # reports/ 是账仓（另一棵 git 树），不是工具代码
SKIP_FILES = {"criteria.py", "criteria_audit.py", "toollint.py",
              "toollint_rules_baseline.py"}

CMP_RE = re.compile(r"(>=|<=|==|!=|>|<)\s*-?\d+(?:\.\d+)?")
VERDICT_RE = re.compile(r"WARN|FAIL")
# 「读结论」≠「产出结论」：`verdict in ("WARN", "BLOCKED")` / `== "FAIL"` 只是把
# 已有判词转发成显示分支或退出码，里面没有阈值，不该记成「又写死一条判据」。
# 2026-12-13 实测：core/quickcheck.py 的渲染分支就是这么被误记成新增 1 行的。
VERDICT_CMP_RE = re.compile(r"(?:in\s*\(\s*|==\s*|!=\s*)[\"'](?:WARN|FAIL|BLOCKED)[\"']")
WINDOW = 2


STR_RE = re.compile(r'"[^"]*"|\'[^\']*\'')


def _code_only(ln: str) -> str:
    """把字符串字面量抠掉再判——`print(f"{x:<4}")` 里的 `<4` 是格式位，不是阈值。"""
    code = ln.split(" #")[0]                  # 行尾注释里写的「>10mm」是说明，不是判据
    return STR_RE.sub('""', code)


def _doc_lines(lines: list) -> set:
    """docstring 行号集合：文档里写「>1.6 视为」不是判据，是说明。"""
    out, quote = set(), None
    for i, ln in enumerate(lines):
        if quote:
            out.add(i)
            if quote in ln:
                quote = None
            continue
        for tok in ('"""', "'''"):
            if ln.count(tok) % 2 == 1:
                quote, _ = tok, out.add(i)
                break
    return out


def scan_file(path: Path, lines=None) -> list:
    """→ [行号]，判据字面量所在行。给了 lines 就用它（提交树内容），否则读盘。"""
    if lines is None:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
    docs = _doc_lines(lines)
    hits = []
    for i, ln in enumerate(lines):
        code = _code_only(ln)
        if i in docs or ln.lstrip().startswith("#") or not CMP_RE.search(code):
            continue
        if re.search(r"[!=]=\s*[01]\b", code):
            continue                      # ==0 / !=1 是布尔与退出码判断，不是阈值
        lo, hi = max(0, i - WINDOW), min(len(lines), i + WINDOW + 1)
        if not any(VERDICT_RE.search(VERDICT_CMP_RE.sub('""', lines[j]))
                   for j in range(lo, hi)):
            continue
        hits.append(i + 1)
    return hits


def _tracked(root: Path) -> list:
    """git 里的 .py（没有 git 就退回 rglob）。

    为什么以 git 为准：2026-12-12 实测，按盘扫会把**兄弟会话未提交的件**也算进基线，
    而 CI 只认提交后的树 → 同一份基线在两边对不上（CI 报 0→N 的「新增」，
    其实是本地多出来的未跟踪文件）。账本要对得上，就必须只数「提交过的东西」。
    """
    import subprocess
    try:
        # 只数**已提交**的树（HEAD），不读 index：兄弟会话把重命名暂存但没提交时，
        # ls-files 会返回新路径，基线就写成「新布局」，而 CI 只看提交后的旧布局 → 对不上。
        out = run_capture(git_argv(str(root), "ls-tree", "-r", "-z", "--name-only", "HEAD"), text=False, check=True).stdout
        names = [n for n in out.decode("utf-8", "replace").split("\0") if n.endswith(".py")]
        if names:
            return [root / n for n in names]
    except (OSError, subprocess.SubprocessError):
        pass
    return sorted(root.rglob("*.py"))


_HEAD_LINES: dict = {}
_HEAD_LOADED: set = set()


def _load_head(root: Path) -> None:
    """一次 `git cat-file --batch` 读完整棵 HEAD 的 .py，替代逐文件 git show。

    旧实现每个文件起一次子进程，千级脚本要 60s+；批处理只起一次进程（~0.2s）。
    """
    import subprocess
    key = str(Path(root).resolve())
    if key in _HEAD_LOADED:
        return
    _HEAD_LOADED.add(key)
    try:
        out = run_capture(git_argv(key, "ls-tree", "-r", "-z", "--name-only", "HEAD"),
                          text=False, check=True).stdout
        names = [n for n in out.decode("utf-8", "replace").split("\0") if n.endswith(".py")]
        if not names:
            return
        # 工作树与 HEAD 一致的文件直接读盘（快）；只有脏文件才回落到 git 对象。
        dirty_out = subprocess.run(git_argv(key, "diff", "--name-only", "-z", "HEAD", "--", "*.py"),
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True).stdout
        dirty = {n for n in dirty_out.decode("utf-8", "replace").split("\0") if n}
        need_git = []
        for name in names:
            p = Path(key) / name
            if name not in dirty and p.is_file():
                try:
                    _HEAD_LINES[(key, name)] = p.read_text(encoding="utf-8", errors="replace").splitlines()
                    continue
                except OSError:
                    pass
            need_git.append(name)
        if not need_git:
            return
        payload = "".join(f"HEAD:{n}\n" for n in need_git).encode("utf-8")
        raw = subprocess.run(git_argv(key, "cat-file", "--batch"), input=payload,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True).stdout
        pos = 0
        for name in need_git:
            nl = raw.index(b"\n", pos)
            header = raw[pos:nl].decode("utf-8", "replace")
            pos = nl + 1
            if header.endswith(" missing"):
                continue
            parts = header.split()
            if len(parts) < 3:
                continue
            size = int(parts[2])
            _HEAD_LINES[(key, name)] = raw[pos:pos + size].decode("utf-8", "replace").splitlines()
            pos += size + 1
    except (OSError, ValueError, subprocess.SubprocessError):
        pass


def _src(root: Path, rel: str) -> list:
    """读**提交树里的内容**（不是工作树的）。

    2026-12-12 第二次事故：本地把 uv_verdict.py `git mv` 到 uv/ 但没提交，
    工作树里根上那份已经被删；CI 检出的是提交树，两份都在，
    于是 CI 多算出根上那 5 行 → 本地永远绿、CI 永远红。
    判据要看的是"这份提交里有哪些阈值"，内容就必须也来自 HEAD。
    """
    root = Path(root)
    _load_head(root)
    key = (str(root.resolve()), rel)
    if key in _HEAD_LINES:
        return _HEAD_LINES[key]
    p = root / rel
    if p.is_file():
        return p.read_text(encoding="utf-8", errors="replace").splitlines()
    return []


TOL_MAX = 1e-3


def kind(ln: str) -> str:
    """把一行判据分三类，便于判断「还剩的到底是不是阈值」。

    tolerance  —— 1e-3 以下的浮点容差（量具精度）
    threshold  —— 带小数、或行内有 mm/px/deg/%%/× 的量（物理/比例门限）
    structural —— 剩下的：len()/count/rc/索引这类结构判断（本来就不该进 criteria）
    """
    code = _code_only(ln)
    if re.search(r"\d(?:\.\d+)?e-\d", code):
        return "tolerance"                    # 1e-6 这类科学计数法直接算容差
    nums = [float(m) for m in re.findall(r"[<>]=?\s*(-?\d+(?:\.\d+)?)", code)]
    nums += [float(x) for x in re.findall(r"(?<![\d.])1e-\d+", code)]
    nums = [abs(n) for n in nums if n != 0.0]   # 负阈值取绝对值；`<= 0.0` 是零守卫，不是容差
    if nums and max(nums) <= TOL_MAX:
        return "tolerance"
    body = ln.split(" #")[0]                 # 单位只在代码里找：注释里的「>10mm」不算
    if re.search(r"\d+\.\d", code) or re.search(r"mm|px|deg|%%|×", body):
        return "threshold"
    return "structural"


def scan(root: Path = HERE) -> dict:
    """→ {"files": {relpath: [行号…]}, "total": n}"""
    out = {}
    root = Path(root)
    for p in _tracked(root):
        rel = p.relative_to(root) if isinstance(p, Path) else Path(p)
        parts = rel.parts
        # 顶层 reports/ 是独立账仓（另一棵 git 树）；infrastructure/reports/ 是工具代码层。
        in_ledger_repo = bool(parts) and parts[0] == "reports"
        if (in_ledger_repo or (set(parts) & (SKIP_DIRS - {"reports"}))
                or rel.name in SKIP_FILES):
            continue
        hits = scan_file(root / rel, lines=_src(root, rel.as_posix()))
        if hits:
            out[rel.as_posix()] = hits
    return {"files": out, "total": sum(len(v) for v in out.values())}


def diff(base: dict, cur: dict) -> dict:
    """→ {"worse": [...], "better": [...]}：新增=红；减少=提示同步基线（不算红）。"""
    worse, better = [], []
    bf, cf = base.get("files") or {}, cur["files"]
    for name, lines in cf.items():
        old = len(bf.get(name, []))
        if len(lines) > old:
            worse.append("+%s %d→%d 行" % (name, old, len(lines)))
        elif len(lines) < old:
            better.append("-%s %d→%d 行（可 --write 对齐）" % (name, old, len(lines)))
    for name in bf:
        if name not in cf:
            better.append("-%s 文件消失（基线虚高，请 --write）" % name)
    return {"worse": worse, "better": better}


def _kinds(root: Path, cur: dict) -> dict:
    out = {}
    for name, lines in cur["files"].items():
        src = _src(root, name)
        for i in lines:
            k = kind(src[i - 1])
            out[k] = out.get(k, 0) + 1
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    root = HERE
    for i, a in enumerate(argv):
        if a == "--root" and i + 1 < len(argv):
            root = Path(argv[i + 1])
    cur = scan(root)
    kinds = _kinds(root, cur)
    if "--write" in argv:
        write_json(BASE, cur, indent=1, newline=True)
        print("基线已写：%d 文件 / %d 行" % (len(cur["files"]), cur["total"]))
        return 0
    if "--check" in argv:
        base = read_json(BASE)
        d = diff(base, cur)
        for line in (d["worse"] + d["better"])[:20]:
            print("  " + line)
        print("判据外置账本：基线 %d 行 / 现算 %d 行 → %s"
              % (base.get("total", 0), cur["total"], "有新增" if d["worse"] else "未变差"))
        # 账本自己也要报门牌：这份「未变差」是按 HEAD 算的，还是只在本机成立
        from infrastructure.registry import provenance as PR
        print("criteria_audit/provenance：")
        rc = PR.report([BASE], root=root)
        return rc or (1 if d["worse"] else 0)
    if "--kinds" in argv:
        for name, lines in sorted(cur["files"].items(), key=lambda kv: -len(kv[1])):
            src = _src(root, name)
            for i in lines:
                print("%-11s %-38s %4d %s" % (kind(src[i - 1]), name, i, src[i - 1].strip()[:70]))
        print("分类：", kinds)
        return 0
    try:
        for name, lines in sorted(cur["files"].items(), key=lambda kv: -len(kv[1])):
            print("%4d  %s" % (len(lines), name))
        print("合计 %d 行 / %d 文件｜%s" % (cur["total"], len(cur["files"]),
              "，".join("%s=%d" % kv for kv in sorted(kinds.items()))))
    except BrokenPipeError:                   # `| head` 时安静收场
        pass
    return 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    raise SystemExit(main())
