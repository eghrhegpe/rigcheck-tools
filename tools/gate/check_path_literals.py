# -*- coding: utf-8 -*-
"""源码路径字面量告警：reports/shots、reports/visual_proof、reports/vrt。

默认只告警；--strict 才返回 1。paths.py 本身是解析层，唯一白名单。
"""
import argparse
import re
from pathlib import Path
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ROOT = Path(__file__).resolve().parents[2]
PAT = re.compile(r"reports/(?:shots|visual_proof|vrt)")
ALLOW = {"paths.py", "check_path_literals.py"}


def scan(root=ROOT):
    hits = []
    for p in sorted(Path(root).glob("*.py")):
        if p.name in ALLOW:
            continue
        for i, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if PAT.search(line):
                hits.append({"file": p.name, "line": i, "text": line.strip()[:160]})
    return hits


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args(argv)
    hits = scan(a.root)
    for h in hits:
        print(f"{h['file']}:{h['line']}: {h['text']}")
    print(f"path_literals: {len(hits)} 处（paths.py 为唯一解析层）")
    return 1 if a.strict and hits else 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
