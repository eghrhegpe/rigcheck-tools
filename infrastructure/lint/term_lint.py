# -*- coding: utf-8 -*-
"""term_lint.py — 术语歧义 lint：裸「岛」/ 裸 canonical / 指针件 / 裸「利用率」/ 「UV 块」只拦新增行（017 / 1069 的机检落地）。

为什么存在：`docs/017-GLOSSARY.md` 定了规范词与别名映射，`docs/1069` 写了「壳 / UV 岛」
的写作规则，但两张表都只是文档——新写的句子照样会把「UV 岛」写成裸「岛」、把
「朝向轴合规 / 左右标注」写成裸 canonical，读者按自己的默认理解就能读出另一个数
（1069 实测：同一份独角兽网格，边连通算 426 壳、顶点连通算 355 壳，差 71）。

本工具只做能用上下文判定的高危规则：

  · 岛      → 写「UV 岛」（UV 单位）或「壳」（几何单位）；孤岛/半岛/岛屿等词与引号内引用除外
  · canonical → 写「朝向轴合规」（facing_spec_ok）、「左右标注」（l_side）或「绕序归一」；
                `canonical_facing` 等标识符不算（UV 层 canonical_* 是绕序归一，见 017 §七）
  · 指针件  → 写「交付指针」（asset.json 的 files.glb / files.blend）；旧别名（017 §一）
  · 利用率  → 写「UV 利用率」/「图集利用率」/「面板 Utilization」/「xatlas 利用率」（017 §十二）
  · UV 块   → 写「UV 岛」；只拦带 UV 限定的「UV 块」「UV 块数」（017 §十一/§十三），
                裸「块」跨壳（连通块）/诊断色块/代码块，不拦

为什么不拦 覆盖率 / 密度 / 合法（2026-12-19 实测）：它们跨义项太散（现役 51 / 69 / 61 处、
37 / 30 / 26 个文件），限定词是开放集合，词形规则会成误报机；UV 指标口径由 uv_terms 别名表管。
翻面 / 接缝 / 指纹 / 块数同样只做口径登记（017 §十三），不上整词机检。

口径（学本项目既有棘轮，不做全仓一次性改写——历史文档 = 证据快照，017 用法明确不改）：
  · `--staged`         只判本次 staged 的 md `+` 行：有命中即报，rc=1
  · 默认 `--check`     全量按「文件 × 规则」计数对比 `termlint_baseline.json`（与脚本同目录）：
                       超出 = 新增 → rc=1；低于 = 「可下调」提示；持平 = 通过
  · `--write-baseline` 重新冻结当前计数（只该随清理变小）
  · 围栏代码块、行内反引号内容不判（示例/标识符不是叙述）；引号包住的「岛」按引用放过

跑法：
  python _rigcheck/term_lint.py . --staged
  python _rigcheck/term_lint.py .
  python _rigcheck/term_lint.py . --write-baseline
"""
from __future__ import annotations
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import argparse
import re
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT
from core.docs_scope import corpus_files  # noqa: E402
from proc_io import read_json_dict, write_json, git_text, git_argv  # noqa: E402

BASELINE_PATH = HERE / "termlint_baseline.json"

# 规则单源：id / 命中展示 / 提示。加规则先过单测的负例（1069 的「壳 / 岛」同款纪律）。
RULES = {
    "island": {
        "label": "岛",
        "hint": "写「UV 岛」（UV 单位）或「壳」（几何单位）；裸「岛」读不出是哪个（1069 §四）",
    },
    "canonical": {
        "label": "canonical",
        "hint": "写「朝向轴合规」（facing_spec_ok）、「左右标注」（l_side）或「绕序归一」；裸 canonical 分不清三个同名量（017 §七）",
    },
    "pointer_alias": {
        "label": "指针件",
        "hint": "写「交付指针」（asset.json 的 files.glb / files.blend）；指针件是旧别名（017 §一）",
    },
    "utilization": {
        "label": "利用率",
        "hint": "写「UV 利用率」（打包/图集）或「面板 Utilization」/「xatlas 利用率」；裸「利用率」读不出是哪把尺子（017 §十二）",
    },
    "uv_block": {
        "label": "UV 块",
        "hint": "写「UV 岛」；「UV 块」「UV 块数」是旧写法，读不出是 UV 岛还是几何连通块（017 §十三）",
    },
}

# 岛 的合法复合词 / 已带限定写法（落在这些 span 内的「岛」不判）
_ALLOW_ISLAND = re.compile(r"UV ?岛|孤岛|半岛|岛屿|岛链|岛国|岛民|海岛|冰岛|群岛|安全岛|人工岛")
_ALLOW_UTILIZATION = re.compile(r"UV ?利用率|图集利用率|信息利用率|xatlas ?(?:自报)?利用率|面板 ?Utilization")
_INLINE_CODE = re.compile(r"`[^`\n]*`")
_CANONICAL = re.compile(r"(?<![A-Za-z0-9_])canonical(?![A-Za-z0-9_])")
_POINTER_ALIAS = re.compile(r"指针件")
_UV_BLOCK = re.compile(r"UV ?块")
_QUOTES_OPEN = "「『“\"'‘"
_QUOTES_CLOSE = "」』”\"'’"

# 判哪些文件：docs 现役（_archive 是归档桶，按 017 不改写）+ skill references + 三份入口


def _strip_inline_code(line: str) -> str:
    """反引号内容换成等长空格：列号不变，示例/标识符不参与判定。"""
    return _INLINE_CODE.sub(lambda m: " " * len(m.group(0)), line)


def _quoted(text: str, start: int, end: int) -> bool:
    before = text[start - 1] if start > 0 else ""
    after = text[end] if end < len(text) else ""
    return before in _QUOTES_OPEN or after in _QUOTES_CLOSE


def scan_line(line: str) -> list[dict]:
    """单行命中列表（列号 1-based）：[{"rule", "term", "col"}]。纯函数，单测入口。"""
    masked = _strip_inline_code(line)
    hits = []

    allow_spans = [(m.start(), m.end()) for m in _ALLOW_ISLAND.finditer(masked)]

    def _in_allow(pos: int) -> bool:
        return any(a <= pos < b for a, b in allow_spans)

    for m in re.finditer("岛", masked):
        if _in_allow(m.start()) or _quoted(masked, m.start(), m.end()):
            continue
        hits.append({"rule": "island", "term": "岛", "col": m.start() + 1})
    util_spans = [(m.start(), m.end()) for m in _ALLOW_UTILIZATION.finditer(masked)]
    for m in re.finditer("利用率", masked):
        if any(a <= m.start() < b for a, b in util_spans) or _quoted(masked, m.start(), m.end()):
            continue
        hits.append({"rule": "utilization", "term": "利用率", "col": m.start() + 1})
    for m in _CANONICAL.finditer(masked):
        if _quoted(masked, m.start(), m.end()):
            continue
        hits.append({"rule": "canonical", "term": "canonical", "col": m.start() + 1})
    for m in _POINTER_ALIAS.finditer(masked):
        if _quoted(masked, m.start(), m.end()):
            continue
        hits.append({"rule": "pointer_alias", "term": "指针件", "col": m.start() + 1})
    for m in _UV_BLOCK.finditer(masked):
        if _quoted(masked, m.start(), m.end()):
            continue
        hits.append({"rule": "uv_block", "term": m.group(0), "col": m.start() + 1})
    hits.sort(key=lambda h: h["col"])
    return hits


def scan_text(text: str) -> list[dict]:
    """整篇扫描：返回 [{"line"(1-based), "rule", "term", "col", "text"}]；跳过围栏代码块。"""
    out = []
    in_fence = False
    for i, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for h in scan_line(line):
            out.append({"line": i, **h, "text": line.strip()[:160]})
    return out


def corpus(root: Path) -> list[Path]:
    return corpus_files(root, skip_docs_readme=True)


def _rel(root: Path, p: Path) -> str:
    return Path(p).resolve().relative_to(Path(root).resolve()).as_posix()


def count_corpus(root: Path) -> dict:
    """全量计数：{相对路径: {rule_id: 次数}}（只记非零项，便于基线可读）。"""
    out = {}
    for p in corpus(root):
        text = p.read_text(encoding="utf-8", errors="ignore")
        per = {}
        for h in scan_text(text):
            per[h["rule"]] = per.get(h["rule"], 0) + 1
        if per:
            out[_rel(root, p)] = dict(sorted(per.items()))
    return dict(sorted(out.items()))


def _in_scope(rel: str) -> bool:
    if rel in ("AGENTS.md", "ACTIVE.md"):
        return True
    if rel.startswith("docs/") and rel.endswith(".md") and not rel.startswith("docs/_archive/"):
        return True
    return rel.startswith(".agents/skills/") and rel.endswith(".md")


def _git(root: Path, *args: str) -> str:
    """原文（不 strip）：下面按 `\0` 切路径、按行切 diff，尾部空白是数据的一部分。"""
    return git_text(root, *args, default="", strip=False)


def _staged_map(root: Path) -> dict[str, str | None]:
    """staged 路径 → 旧路径（重命名/复制时）；2026-12-20 纳入 R 状态。"""
    raw = _git(root, "diff", "--cached", "-M", "-z", "--name-status", "--diff-filter=AMCRT")
    toks = [t for t in raw.split("\0") if t != ""]
    out = {}
    i = 0
    while i < len(toks):
        st = toks[i]; i += 1
        if st[:1] in ("R", "C"):
            if i + 1 >= len(toks):
                break
            old, new = toks[i], toks[i + 1]; i += 2
            out[new] = old if st[:1] == "R" else None
        else:
            if i >= len(toks):
                break
            path = toks[i]; i += 1
            out[path] = None
    return out


def _staged_md(root: Path) -> list[str]:
    return [p for p in _staged_map(root) if p.endswith((".md", ".markdown")) and _in_scope(p)
            and (Path(root) / p).is_file()]


def _added_lines(root: Path, rel: str, old: str | None = None) -> list[tuple[int, str]]:
    """单个 staged 文件的 `+` 行（新行号, 行文本）：只判本次引入，存量不连坐。"""
    paths = [rel] + ([old] if old else [])
    diff = _git(root, "diff", "--cached", "-M", "-U0", "--no-color", "--", *paths)
    out, ln, seen_hunk = [], None, False
    for line in diff.splitlines():
        if line.startswith("@@"):
            seen_hunk = True
            try:
                ln = int(line.split("+")[1].split("@@")[0].strip().split(",")[0])
            except (IndexError, ValueError):
                ln = None
            continue
        if not seen_hunk or line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            if ln is not None:
                out.append((ln, line[1:]))
                ln += 1
        elif line.startswith("-"):
            continue
        elif ln is not None:
            ln += 1
    return out


def scan_staged(root: Path) -> list[dict]:
    """只扫 staged 新增行：返回 [{"file", "line", "rule", "term", "col", "text"}]。"""
    out = []
    olds = _staged_map(root)
    for rel in _staged_md(root):
        for ln, text in _added_lines(root, rel, olds.get(rel)):
            for h in scan_line(text):
                out.append({"file": rel, "line": ln, **h, "text": text.strip()[:160]})
    return out


def _load_baseline() -> dict:
    return read_json_dict(BASELINE_PATH)


def _fmt_hit(h: dict) -> str:
    rule = RULES[h["rule"]]
    loc = f"{h.get('file', '')}:{h['line']}:{h['col']}"
    return f"{loc} 裸「{rule['label']}」 → {rule['hint']}\n    原句：{h['text']}"


def _check(root: Path) -> int:
    cur = count_corpus(root)
    base = _load_baseline()
    problems, infos = [], []
    for rel, per in cur.items():
        for rule_id, n in per.items():
            was = int((base.get(rel) or {}).get(rule_id, 0))
            if n > was:
                problems.append(f"{rel} 裸「{RULES[rule_id]['label']}」{was} → {n}（新增 {n - was} 处）"
                                f"：{RULES[rule_id]['hint']}")
    for rel, per in base.items():
        for rule_id, was in per.items():
            n = int((cur.get(rel) or {}).get(rule_id, 0))
            if n < int(was):
                infos.append(f"{rel} 裸「{RULES[rule_id]['label']}」{was} → {n}（可下调基线）")
    for p in problems:
        print("× " + p)
    for i in infos:
        print("· " + i)
    total = sum(sum(per.values()) for per in cur.values())
    print(f"\nterm-lint：{len(problems)} 个新增问题（全量基线内 {total} 处 / {len(cur)} 文件）")
    return 1 if problems else 0


def _write_baseline(root: Path) -> int:
    cur = count_corpus(root)
    write_json(BASELINE_PATH, cur, indent=1, sort_keys=True, newline=True)
    total = sum(sum(per.values()) for per in cur.values())
    print(f"term-lint：基线已冻结 → {BASELINE_PATH.name}（{len(cur)} 文件 / {total} 处）")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="术语歧义 lint（裸「岛」/ 裸 canonical / 指针件 / 裸「利用率」/ 「UV 块」）")
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--staged", action="store_true", help="只判本次 staged 的 md 新增行")
    ap.add_argument("--write-baseline", action="store_true", help="按当前全量重写基线")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()

    if a.write_baseline:
        return _write_baseline(root)
    if a.staged:
        hits = scan_staged(root)
        for h in hits:
            print("× " + _fmt_hit(h))
        print(f"\nterm-lint(staged)：{len(hits)} 处新增命中")
        return 1 if hits else 0
    return _check(root)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio   # 同目录公共层；缺失即环境坏了，该报不该吞
    ensure_utf8_stdio()                          # GBK 控制台/管道下 print ✓ 会抛 UnicodeEncodeError（docs/143）
    raise SystemExit(main())
