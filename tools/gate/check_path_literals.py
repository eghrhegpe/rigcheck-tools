# -*- coding: utf-8 -*-
"""源码路径字面量告警：reports/shots、reports/visual_proof、reports/vrt。

默认只告警；--strict 才返回 1。paths.py 本身是解析层，唯一白名单。
"""
import argparse
import re
from pathlib import Path
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ROOT = TOOL_REPO_ROOT
PAT = re.compile(r"reports/(?:shots|visual_proof|vrt)")
ALLOW = {"paths.py", "check_path_literals.py"}


def scan(root=ROOT):
    """扫描全部规范脚本（根级 + 族目录 + 分层）；旧 root.glob 分类后只剩 10 件。"""
    root = Path(root)
    try:
        import registry
        paths = registry.script_paths(root)
    except Exception:  # noqa: BLE001
        paths = sorted(root.glob("*.py"))
    hits = []
    for p in sorted(paths):
        if p.name in ALLOW:
            continue
        for i, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if PAT.search(line):
                try:
                    rel = p.relative_to(root).as_posix()
                except Exception:  # noqa: BLE001
                    rel = p.name
                hits.append({"file": rel, "line": i, "text": line.strip()[:160]})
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
