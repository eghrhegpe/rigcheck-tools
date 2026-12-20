# -*- coding: utf-8 -*-
"""dupe_audit.py — 找「同一段逻辑抄了多份」的窗口（纯 python，不开 Blender）

    python3 _rigcheck/dupe_audit.py [--dir .] [--min 6] [--top 12] [--mode both] [--json out.json]

为什么不是「函数名重复」：仓里真正咬人的重复是**函数体里的那 6–15 行**——
`evaluated_get(dg)→foreach_get("co")`、`scene.render.engine="BLENDER_WORKBENCH"`、
`u=clip(p@d/L2)` 这类。同名不同体、异名同体，按函数名查不出来。

**为什么不直接用现成工具**（2026-12-06 联网核对）：

- `pylint --enable=duplicate-code` / `symilar`：按**行**比，有 `--ignore-imports/--ignore-docstrings`，
  但认不出「把 `co` 改成 `p`、`names` 改成 `gs`」的克隆（Type-2），且必须先装 pylint；
- PMD CPD / jscpd：token 级、质量高，但要 Java / Node 运行时，且按「文件片段」报，
  不区分「库 / CLI / 测试」三类处置；
- `find-dup-defs` / `pychase`：alpha-renamed AST，正是 Type-2 的正解，但都是 pip 依赖，
  会把「公开分发的工具体」绑到第三方包版本上。

所以自写，但借它们的**口径**：① 忽略 import/docstring（symilar 的开关）；② alpha-rename
后再比一遍（find-dup-defs 的核心）；③ 只报候选、按「长度×份数」排序让人挑（CPD 的
philosophy：能不能合是人的判断）。零依赖的另一个好处是这个文件能跟工具体一起分发，
`--json` 也方便别的脚本消费。

口径：每行去缩进、去行尾注释、压空白；空行/纯括号行/`import`/`from` 行不参与匹配。
`--mode raw` 只认逐字克隆（Type-1）；`--mode renamed` 把标识符按首次出现顺序换成 `V0/V1…`
再比（Type-2）；`both`（默认）两遍都跑、按位置合并。
"""
from __future__ import annotations

import argparse
import builtins
import io
import json
import keyword
import re
import sys
import tokenize
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from proc_io import write_json  # noqa: E402
from paths_hash import text_digest  # noqa: E402  摘要唯一实现
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

SKIP = {"dupe_audit.py"}
BRACKETS = {")", "}", "]", "):", "})", "])", "},", "),", "]):"}
BUILTIN = set(dir(builtins)) | {"self", "cls"}
# 收尾/说明性样板：不参与判读（`if __name__ == "__main__"` + `raise SystemExit(main())`
# 凑满 6 行就会被当成重复，实际改它没有收益）。docstring 行同理。
BOILER = re.compile(
    r'^(?:"""|\'\'\')'
    r'|^if __name__ == .__main__.:$'
    r'|^(?:raise SystemExit|sys\.exit)\(main\(\)\)$'
    r'|^main\(\)$|^return (?:0|1)$|^def main\(\)(?: -> int)?:$'
    r'|^try:$|^except Exception:$|^pass$'
    r'|^sys\.stdout\.reconfigure\(encoding=.utf-8.\)$'
    r'|^run\(\)$')
KW = set(keyword.kwlist) | {"match", "case", "_"}


def _strip_line(raw: str) -> str:
    t = raw.strip()
    if not t or t.startswith("#"):
        return ""
    t = re.sub(r"\s+#.*$", "", t)
    t = re.sub(r"\s+", " ", t)
    if t in BRACKETS or t.startswith(("import ", "from ")):
        return ""
    return t


def _drop_docstrings(lines):
    """去掉跨行 docstring 的行，返回 [(原行号, 文本)]。

    不做 AST，只做「三引号开/关」状态机；误伤（字符串里恰好出现三引号）只会少报，
    不会误报——扫描器的方向本该如此。
    """
    out, inside = [], None
    for no, raw in enumerate(lines, 1):
        t = raw.strip()
        if inside:
            if inside in t:
                inside = None
            continue
        if t.startswith(('"""', "'''")):
            q = t[:3]
            if t.count(q) >= 2:          # 单行 docstring
                continue
            inside = q
            continue
        out.append((no, raw))
    return out


def norm_lines(path: Path):
    """(行号, 归一化文本) —— 去掉注释/空行/纯括号/import 行/docstring"""
    out = []
    for no, raw in _drop_docstrings(path.read_text(encoding="utf-8", errors="ignore").splitlines()):
        t = _strip_line(raw)
        if t:
            out.append((no, t))
    return out


def alpha_lines(path: Path):
    """alpha-renamed 版本：标识符按首次出现换成 V0/V1…（属性名/关键字/内置名不动）。

    Type-2 克隆（改名不改结构）就靠这个捞。字符串/注释里的内容不参与替换（按 token 位置改）。
    """
    src = path.read_text(encoding="utf-8", errors="ignore")
    mapping = {}
    edits = defaultdict(list)          # 行号 → [(起始列, 结束列, 新文本)]
    prev = ""
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            ttype, text, (srow, scol), (_, ecol), _ = tok
            if ttype == tokenize.NAME and text not in KW and text not in BUILTIN:
                if prev in (".", "import", "from", "as", "@") or prev.endswith("."):
                    prev = text
                    continue
                if text not in mapping:
                    mapping[text] = f"V{len(mapping)}"
                edits[srow].append((scol, ecol, mapping[text]))
            prev = text
    except (tokenize.TokenError, IndentationError):
        return norm_lines(path)

    edited = []
    for no, raw in enumerate(src.splitlines(), 1):
        for scol, ecol, new in sorted(edits.get(no, []), reverse=True):
            raw = raw[:scol] + new + raw[ecol:]
        edited.append(raw)
    out = []
    for no, raw in _drop_docstrings(edited):
        t = _strip_line(raw)
        if t:
            out.append((no, t))
    return out


def windows(seq, size):
    for i in range(len(seq) - size + 1):
        yield seq[i][0], seq[i:i + size]


def scan(files, size, mode):
    buckets = defaultdict(list)
    for p in files:
        seq = norm_lines(p) if mode == "raw" else alpha_lines(p)
        for start, win in windows(seq, size):
            h = text_digest("\n".join(t for _, t in win), "sha1")
            buckets[h].append((p.name, start, win))
    clusters = [occ for occ in buckets.values() if len({o[0] for o in occ}) >= 2]
    # 整窗都是样板/说明 → 不算「同一段逻辑」
    return [occ for occ in clusters
            if not all(BOILER.match(t) for t in (x[1] for x in occ[0][2]))]


def dedupe_covered(clusters):
    spans = []
    for occ in clusters:
        for name, no, win in occ:
            spans.append((name, no, len(win), win))
    keep = []
    for occ in clusters:
        name, no, win = occ[0]
        covered = any(
            n2 == name and no2 < no and no2 + l2 >= no + len(win)
            for n2, no2, l2, w2 in spans
            if l2 > len(win) and w2[:3] == win[:3] and w2[-2:] == win[-2:]
        )
        if not covered:
            keep.append(occ)
    return keep


def _source_files(here: Path) -> list[Path]:
    """规范脚本（根级 + 族目录 + 分层）；无 registry 的普通目录退回根级 glob。"""
    try:
        import registry
        return [p for p in registry.script_paths(here) if p.is_file()]
    except Exception:  # noqa: BLE001
        return sorted(here.glob("*.py"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min", type=int, default=6)
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--dir", default=".")
    ap.add_argument("--mode", choices=["raw", "renamed", "both"], default="both")
    ap.add_argument("--json", default="")
    a = ap.parse_args()

    here = Path(a.dir).resolve()
    files = [p for p in _source_files(here)
             if p.name not in SKIP and not p.name.startswith("test_")]

    merged = {}
    for mode in (["raw", "renamed"] if a.mode == "both" else [a.mode]):
        for occ in dedupe_covered(scan(files, a.min, mode)):
            key = tuple(sorted({(o[0], o[1]) for o in occ}))
            if key in merged:
                merged[key]["types"].add(mode)
            else:
                merged[key] = {"occ": occ, "types": {mode}}

    groups = sorted(merged.values(), key=lambda g: -(len(g["occ"][0][2]) * len(g["occ"])))
    print(f"dupe_audit：{len(files)} 文件 / {len(groups)} 组重复窗口（min={a.min}，mode={a.mode}）")
    rows = []
    for g in groups[:a.top]:
        occ, types = g["occ"], g["types"]
        kind = "T1+T2" if len(types) == 2 else ("T1" if "raw" in types else "T2")
        lines = len(occ[0][2])
        head = occ[0][2][0][1][:72]
        print(f"\n× {lines} 行 × {len(occ)} 处 / {len({o[0] for o in occ})} 文件 [{kind}]：{head}")
        for name, no, _ in occ[:6]:
            print(f"    {name}:{no}")
        if len(occ) > 6:
            print(f"    …… 另 {len(occ) - 6} 处")
        rows.append({"lines": lines, "type": kind, "head": head,
                     "sites": [{"file": o[0], "line": o[1]} for o in occ]})
    if a.json:
        write_json(Path(a.json), rows, indent=1)
        print(f"\njson → {a.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
