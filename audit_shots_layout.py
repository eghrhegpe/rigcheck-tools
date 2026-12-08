# -*- coding: utf-8 -*-
"""兼容入口：layout 体检已并入 shot_audit.audit_root。

保留本文件是为了 `prune_compat_links` / 旧命令 `audit_shots_layout.py` 不中断；
新代码请直接 `import shot_audit`。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import paths
from shot_audit import _load, audit_root

REPORTS = paths.REPORTS


def audit(reports: Path, root: Path | None = None):
    return audit_root(Path(reports), root)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="")
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    rep = audit(Path(a.root) if a.root else REPORTS)
    text = json.dumps(rep, ensure_ascii=False, indent=1)
    print(text)
    if a.json:
        Path(a.json).write_text(text, encoding="utf-8")
    return 1 if rep["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
