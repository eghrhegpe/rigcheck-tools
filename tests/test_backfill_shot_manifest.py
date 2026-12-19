# -*- coding: utf-8 -*-
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import json, tempfile
from pathlib import Path
from PIL import Image
from shot import shot_backfill_manifest as B


def _png(p):
    Image.new("RGB", (8, 8), "gray").save(p)


def test_verified_and_order():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td) / "reports/shots/a"; d.mkdir(parents=True)
        for v in ("front", "left", "right", "back"):
            _png(d / f"asset_{v}.png")
        (d / "selfcheck.json").write_text(json.dumps({"generated": "2026-12-08T00:00:00"}))
        B.main(["--root", str(Path(td) / "reports"), "--apply"])
        doc = json.loads((d / "shot_manifest.json").read_text())
        assert doc["status"] == "verified"
        assert doc["view_order"] == ["front", "left", "right", "back"]
        assert len(doc["views"]) == 4


def test_partial_and_skip_empty_and_no_overwrite():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "reports/shots"
        d = root / "b"; d.mkdir(parents=True); _png(d / "b_front.png")
        empty = root / "empty"; empty.mkdir()
        B.main(["--root", str(Path(td) / "reports"), "--apply"])
        doc = json.loads((d / "shot_manifest.json").read_text())
        assert doc["status"] == "partial"
        assert not (empty / "shot_manifest.json").exists()
        (d / "shot_manifest.json").write_text('{"sentinel":1}')
        B.main(["--root", str(Path(td) / "reports"), "--apply"])
        assert json.loads((d / "shot_manifest.json").read_text()) == {"sentinel": 1}


if __name__ == "__main__":
    test_verified_and_order(); test_partial_and_skip_empty_and_no_overwrite()
    print("test_backfill_shot_manifest 2/2 ok")
