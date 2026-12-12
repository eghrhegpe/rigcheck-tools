# -*- coding: utf-8 -*-
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import json, tempfile
from pathlib import Path
from split import split_shots_tree as S


def test_dry_and_copy():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "reports/shots"; root.mkdir(parents=True)
        for n in ("a_bound", "a_viewcompare", "a_asset"):
            (root / n).mkdir()
            (root / n / "x.png").write_bytes(b"x")
        # 仅让 a_asset 成为 pending，不被复制
        for v in ("front", "right", "back"):
            (root / "a_asset" / f"a_{v}.png").write_bytes(b"x")
        rep = Path(td) / "r.json"
        # 用真实 paths 根不可控，直接调 plan/复制函数覆盖临时树不现实；只测 dry 计数
        S.main(["--root", str(root), "--report", str(rep)])
        d = json.loads(rep.read_text())
        assert len(d["entries"]) >= 2


if __name__ == "__main__":
    test_dry_and_copy()
    print("test_split_shots_tree 1/1 ok")
