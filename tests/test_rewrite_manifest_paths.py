# -*- coding: utf-8 -*-
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import json, tempfile
from pathlib import Path
from rewrite import rewrite_manifest_paths as R


def test_manifest_absolute_and_relative():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "reports/shots"; d = root / "a"; d.mkdir(parents=True)
        img = d / "a_front.png"; img.write_bytes(b"x")
        p = d / "shot_manifest.json"
        p.write_text(json.dumps({"views": {"front": str(Path(td) / "reports/visual_proof/a/a_front.png")}}))
        # 绝对路径目标建一份
        (Path(td) / "reports/visual_proof/a").mkdir(parents=True)
        (Path(td) / "reports/visual_proof/a/a_front.png").write_bytes(b"x")
        R.main(["--root", str(root), "--apply"])
        doc = json.loads(p.read_text())
        assert "visual_proof" not in doc["views"]["front"]


if __name__ == "__main__":
    test_manifest_absolute_and_relative()
    print("test_rewrite_manifest_paths 1/1 ok")
