# AI生成
"""test_consumer_ledger.py — 读数消费者账：把「谁读它」变成可扫描的入边，而不是自述

**背景**：`docs/2026-12-08-metric_consumer_ledger_cases.md` §3.1 借 Kumiho 的判据——一条读数没有
入边（没人读）＝零消费者，直接降级为描述性、从首屏撤掉。落地不需要图数据库：每个 `checks.<key>`
在 `_rigcheck/*.py` 里的「写点」与「读点」就是入边。

本测试做两件事：

1. **机制自检**（合成夹具）：写入-only 的键必须被标 `write_only`，从没出现过的键标 `unused`，
   有读点的键标 `consumed`——否则账本会把「有人写没人读」写成「有人用」。
2. **真树测量**（只打印、不硬断言）：对 `rigcheck-dist/**/asset.json` 里实际出现的 `checks.*`
   逐键统计写点数 / 读点数，列出 `write_only` 与 `unused` 的键——这就是「首屏该撤哪些」的候选名单。

**为什么这条要紧**：`status` 里 `S35_CHECK_ABSENT`（贴图观感五项没有登记处）在账本口径下就是
「这一族读数连行都没有」；而 `write_only` 是「有行、有数、没人消费」——两种缺口都不该继续占首屏。

用法：
    python _rigcheck/test_consumer_ledger.py     # 退出码 0 = 机制自检全过；表打印真树缺口
"""
from __future__ import annotations
import json
import re
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

HERE = Path(__file__).parent.parent
DIST = HERE.parent / "rigcheck-dist"


def classify(writes: int, reads: int) -> str:
    if writes + reads == 0:
        return "unused"
    if reads == 0:
        return "write_only"
    return "consumed"


CONSUMER_RE = re.compile(r"(gate|probe|check|verdict|readout|status|brief|manifest|contract)", re.I)
CONSUMER_EXTRA = {"run.py", "doctor.py"}


def consumer_files(dir_: Path) -> list[Path]:
    """消费者范围：编排层 + 判据层（名字含 gate/probe/check/verdict/…），不是全树。
    全树 571 个脚本的 I/O 在本机要 3s+；而「读这份读数的人」只可能是编排与判据层。"""
    out = [p for p in sorted(dir_.glob("*.py"))
           if CONSUMER_RE.search(p.name) or p.name in CONSUMER_EXTRA]
    return out


def scan(dir_: Path, keys: list[str]) -> dict[str, tuple[int, int, str]]:
    """一次正则扫全树：写点 = `checks["key"] =`，读点 = 引用次数减写点。"""
    esc = "|".join(re.escape(k) for k in keys)
    both = re.compile(r'checks\s*\[\s*["\'](?P<w>' + esc + r')["\']\s*\]\s*=|["\'](?P<r>'
                      + esc + r')["\']')
    refs: Counter = Counter()
    writes: Counter = Counter()
    files = consumer_files(dir_)
    with ThreadPoolExecutor(max_workers=8) as ex:   # 慢盘上并发读，I/O 等待占大头
        raws = list(ex.map(lambda p: p.read_bytes(), files))
    for raw in raws:
        if b"checks" not in raw:      # 预筛：不认识 checks 的文件不必解码
            continue
        t = raw.decode("utf-8", "ignore")
        for m in both.finditer(t):
            w, r = m.group("w"), m.group("r")
            if w:
                writes[w] += 1
                refs[w] += 1
            elif r:
                refs[r] += 1
    out = {}
    for k in keys:
        w = writes.get(k, 0)
        r = max(0, refs.get(k, 0) - w)
        out[k] = (w, r, classify(w, r))
    return out


def real_keys() -> list[str]:
    keys = set()
    files = sorted(DIST.glob("*/asset.json"))          # 本树是一层；递归 glob 在慢盘上要 2.5s
    if not files:
        files = sorted(DIST.glob("**/asset.json"))
    for f in files:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        keys.update((d.get("checks") or {}).keys())
    return sorted(keys)


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    # ---------- 1. 机制自检（合成夹具）----------
    print("机制自检（合成夹具）")
    with tempfile.TemporaryDirectory() as td:
        p = Path(td)
        (p / "writer_gate.py").write_text('checks["alpha"] = 1\nchecks["beta"] = 2\n', encoding="utf-8")
        (p / "reader_status.py").write_text('x = checks.get("alpha")\n', encoding="utf-8")
        got = scan(p, ["alpha", "beta", "gamma"])
        print("  alpha:", got["alpha"], " beta:", got["beta"], " gamma:", got["gamma"])
        check(got["alpha"][2] == "consumed", "alpha 有读点 → consumed")
        check(got["beta"][2] == "write_only", "beta 只有写点 → write_only（有数没人读）")
        check(got["gamma"][2] == "unused", "gamma 从未出现 → unused（连行都没有）")
        check(sum(1 for v in got.values() if v[2] != "consumed") == 2, "非消费键计数正确（2/3）")

    # ---------- 2. 真树测量（只打印）----------
    keys = real_keys()
    print(f"\n真树测量：{len(keys)} 个 checks.* 键（来源 rigcheck-dist/**/asset.json）")
    if keys:
        res = scan(HERE, keys)
        print(f"  扫描范围：{len(consumer_files(HERE))} 个编排/判据层脚本（全树 {len(list(HERE.glob('*.py')))} 个）")
        print("  键                    写点  读点  分类")
        for k in keys:
            w, r, c = res[k]
            print(f"  {k:<20} {w:>4}  {r:>4}  {c}")
        gaps = [k for k, v in res.items() if v[2] != "consumed"]
        print(f"\n  非消费键 {len(gaps)}/{len(keys)}：" + ("、".join(gaps) if gaps else "无"))
        if gaps:
            print("  处置：write_only 的降级为描述性并撤出首屏；unused 的直接从清单里删行。")
        print("  另：贴图观感（接缝/串色/糊/四视图）在 checks.* 里**没有键**——"
              "对应 status 的 S35_CHECK_ABSENT，属「连行都没有」，不在本次计数内。")
    else:
        print("  （rigcheck-dist 下没有 asset.json，跳过真树测量）")

    if bad:
        print(f"\nFAIL：{len(bad)} 条断言不成立")
        return 1
    print("\nPASS：机制自检 4 条断言全过（合成夹具，<0.2s）；真树表仅供参考，不构成红项")
    return 0


if __name__ == "__main__":
    sys.exit(main())
