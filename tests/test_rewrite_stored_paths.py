# -*- coding: utf-8 -*-
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import json, tempfile
from pathlib import Path
from rewrite import rewrite_stored_paths as R


def test_dry_and_apply_and_missing():
    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "base.json"
        base.write_text(json.dumps({"assets": {"a": {"front": {"h": {"shots_dir": "/x/reports/visual_proof/a"}}}}}))
        shots = Path(td) / "shots/a"; shots.mkdir(parents=True)
        R.main(["--file", str(base), "--shots-root", str(Path(td) / "shots")])
        assert "visual_proof" in json.loads(base.read_text())["assets"]["a"]["front"]["h"]["shots_dir"]
        R.main(["--file", str(base), "--shots-root", str(Path(td) / "shots"), "--apply"])
        doc = json.loads(base.read_text())
        assert doc["assets"]["a"]["front"]["h"]["shots_dir"] == str(shots)
        # 目标不存在时拒绝写入
        base.write_text(json.dumps({"assets": {"b": {"front": {"h": {"shots_dir": "/x/reports/visual_proof/b"}}}}}))
        assert R.main(["--file", str(base), "--shots-root", str(Path(td) / "shots"), "--apply"]) == 2


if __name__ == "__main__":
    test_dry_and_apply_and_missing()
    print("test_rewrite_stored_paths 1/1 ok")
