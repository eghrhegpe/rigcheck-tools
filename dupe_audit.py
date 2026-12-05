# -*- coding: utf-8 -*-
"""dupe_audit.py — 找「同一段逻辑抄了多份」的窗口（纯 python，不开 Blender）

    python3 _rigcheck/dupe_audit.py [--min 6] [--top 15] [--dir .]

为什么不是「函数名重复」：仓里真正咬人的重复是**函数体里的那 6–15 行**——
`evaluated_get(dg)→foreach_get("co")`、`scene.render.engine="BLENDER_WORKBENCH"`、
`u=clip(p@d/L2)` 这类。同名不同体、异名同体，按函数名查不出来。

口径：把每行去缩进、去行尾注释、压缩空白；空行与纯括号行不参与匹配（否则任何
函数尾都能凑出「相同窗口」）。对每个文件取长度 `--min` 的连续窗口做哈希，
同一哈希出现在 ≥2 个文件里才算候选；再丢掉被更长窗口完全覆盖的（只报最长的那个）。

输出只是候选清单，不是判词：同一段代码在「库 / CLI / 测试」三类里重复，处置不同
（收进库 / 合并 / 测试夹具就该自己写）。所以按 (长度 × 份数) 排序，人工挑。
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

SKIP = {"dupe_audit.py"}
BRACKETS = {")", "}", "]", "):", "})", "])", "},", "),", "]):"}


def norm_lines(path: Path):
    """(行号, 归一化文本) —— 去掉注释/空行/纯括号行"""
    out = []
    for no, raw in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
        t = raw.strip()
        if not t or t.startswith("#"):
            continue
        t = re.sub(r"\s+#.*$", "", t)          # 行尾注释（粗口径，字符串里的 # 会误伤，只影响匹配不影响判读）
        t = re.sub(r"\s+", " ", t)
        if t in BRACKETS or t.startswith(("else:", "try:", "finally:")) and len(t) < 8:
            continue
        out.append((no, t))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min", type=int, default=6)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--dir", default=".")
    a = ap.parse_args()

    here = Path(a.dir).resolve()
    files = [p for p in sorted(here.glob("*.py")) if p.name not in SKIP and not p.name.startswith("test_")]
    seqs = {p.name: norm_lines(p) for p in files}

    buckets = defaultdict(list)                 # hash → [(file, start_no, [lines])]
    for name, seq in seqs.items():
        for i in range(len(seq) - a.min + 1):
            win = [t for _, t in seq[i:i + a.min]]
            h = hashlib.sha1("\n".join(win).encode()).hexdigest()
            buckets[h].append((name, seq[i][0], seq[i:i + a.min]))

    clusters = []
    for h, occ in buckets.items():
        if len({o[0] for o in occ}) < 2:
            continue
        clusters.append(occ)

    # 去覆盖：同一组位置里，若某窗口落在另一个更长窗口内部，丢掉短的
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

    keep.sort(key=lambda occ: -(len(occ[0][2]) * len(occ)))
    print(f"dupe_audit：{len(files)} 文件 / {len(keep)} 组重复窗口（min={a.min} 行）")
    for occ in keep[:a.top]:
        files_in = sorted({o[0] for o in occ})
        head = occ[0][2][0][:76]
        print(f"\n× {len(occ[0][2])} 行 × {len(occ)} 处 / {len(files_in)} 文件：{head}")
        for name, no, _ in occ[:6]:
            print(f"    {name}:{no}")
        if len(occ) > 6:
            print(f"    …… 另 {len(occ) - 6} 处")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
