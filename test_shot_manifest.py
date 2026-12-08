# -*- coding: utf-8 -*-
import tempfile
from pathlib import Path
from PIL import Image
import shot_manifest as SM


def _png(p): Image.new("RGB", (8, 8), "gray").save(p)


def test_order_and_verified():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td) / "a"; d.mkdir()
        for v in ("back", "front", "right", "left"):
            _png(d / f"asset_{v}.png")
        (d / "selfcheck.json").write_text("{}")
        doc = SM.build(d, "asset", 8, {"generated": "t"}, {})
        assert doc["view_order"] == ["front", "left", "right", "back"]
        assert doc["status"] == "verified"
        assert doc["legacy"] is False


def test_partial_and_legacy():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td) / "b"; d.mkdir(); _png(d / "b_front.png")
        doc = SM.build(d, "b", 8, {}, {}, status="partial", legacy=True)
        assert doc["status"] == "partial" and doc["legacy"] is True
        assert doc["views"] == {"front": str(d / "b_front.png")}


if __name__ == "__main__":
    test_order_and_verified(); test_partial_and_legacy()
    print("test_shot_manifest 2/2 ok")
