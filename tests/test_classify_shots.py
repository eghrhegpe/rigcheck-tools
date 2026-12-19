# -*- coding: utf-8 -*-
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import json, tempfile
from pathlib import Path
from shot import shot_classify as C


def test_boundaries():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "shots"; root.mkdir()
        for n in ("viewcompare_x", "bound_x", "matsuri_x", "empty"):
            (root / n).mkdir()
        # 三视图真实资产
        for v in ("front", "right", "back"):
            (root / "matsuri_x" / f"matsuri_{v}.png").write_bytes(b"x")
        out = Path(td) / "r.json"
        C.main(["--root", str(root), "--json", str(out)])
        d = json.loads(out.read_text())
        t = {r["name"]: r["target"] for r in d["rows"]}
        assert t["viewcompare_x"] == "analysis"
        assert t["bound_x"] == "fixture"
        assert t["matsuri_x"] == "asset_pending_left"
        assert t["empty"] == "legacy"


if __name__ == "__main__":
    test_boundaries()
    print("test_classify_shots 1/1 ok")
