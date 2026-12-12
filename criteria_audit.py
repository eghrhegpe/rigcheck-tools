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

用法：
    python3 criteria_audit.py            # 打印明细 + 总计
    python3 criteria_audit.py --check    # 与 baselines/criteria_audit.json 比，新增即 rc=1
    python3 criteria_audit.py --write    # 重写基线（减少后同步）
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE / "baselines" / "criteria_audit.json"
SKIP_DIRS = {"archive", "tests", "vendor", "node_modules", "__pycache__", ".git",
             "reports"}          # reports/ 是账仓（另一棵 git 树），不是工具代码
SKIP_FILES = {"criteria.py", "criteria_audit.py", "toollint.py",
              "toollint_rules_baseline.py"}

CMP_RE = re.compile(r"(>=|<=|==|!=|>|<)\s*-?\d+(?:\.\d+)?")
VERDICT_RE = re.compile(r"WARN|FAIL")
WINDOW = 2


STR_RE = re.compile(r'"[^"]*"|\'[^\']*\'')


def _code_only(ln: str) -> str:
    """把字符串字面量抠掉再判——`print(f"{x:<4}")` 里的 `<4` 是格式位，不是阈值。"""
    return STR_RE.sub('""', ln)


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


def scan_file(path: Path) -> list:
    """→ [行号]，判据字面量所在行。"""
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
        if not any(VERDICT_RE.search(lines[j]) for j in range(lo, hi)):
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
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "*.py"],
                             capture_output=True, check=True).stdout
        names = [n for n in out.decode("utf-8", "replace").split("\0") if n]
        if names:
            return [root / n for n in names]
    except (OSError, subprocess.SubprocessError):
        pass
    return sorted(root.rglob("*.py"))


def scan(root: Path = HERE) -> dict:
    """→ {"files": {relpath: [行号…]}, "total": n}"""
    out = {}
    root = Path(root)
    for p in _tracked(root):
        try:
            rel = p.relative_to(root)
        except ValueError:
            continue
        if set(rel.parts) & SKIP_DIRS or rel.name in SKIP_FILES:
            continue
        hits = scan_file(p)
        if hits:
            out[str(rel)] = hits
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


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    root = HERE
    for i, a in enumerate(argv):
        if a == "--root" and i + 1 < len(argv):
            root = Path(argv[i + 1])
    cur = scan(root)
    if "--write" in argv:
        BASE.parent.mkdir(parents=True, exist_ok=True)
        BASE.write_text(json.dumps(cur, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("基线已写：%d 文件 / %d 行" % (len(cur["files"]), cur["total"]))
        return 0
    if "--check" in argv:
        base = json.loads(BASE.read_text(encoding="utf-8"))
        d = diff(base, cur)
        for line in (d["worse"] + d["better"])[:20]:
            print("  " + line)
        print("判据外置账本：基线 %d 行 / 现算 %d 行 → %s"
              % (base.get("total", 0), cur["total"], "有新增" if d["worse"] else "未变差"))
        return 1 if d["worse"] else 0
    try:
        for name, lines in sorted(cur["files"].items(), key=lambda kv: -len(kv[1])):
            print("%4d  %s" % (len(lines), name))
        print("合计 %d 行 / %d 文件" % (cur["total"], len(cur["files"])))
    except BrokenPipeError:                   # `| head` 时安静收场
        pass
    return 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    raise SystemExit(main())
