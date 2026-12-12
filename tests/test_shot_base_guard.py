# -*- coding: utf-8 -*-
"""test_shot_base_guard.py — 空图/裁边图绝不能进基线（docs/1165 §5）。

基线是「冻结副本 + 指纹」，一旦把空图冻进去，后续 check 永远在比「空的漂移」，
而且退出码 0 会让整条链看起来是绿的。所以守卫必须发生在 accept，不是 check。
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
from PIL import Image

from shot import shot_base as B


def _png(path, mode):
    a = np.zeros((120, 90, 3), dtype=np.uint8) + 64      # 背景 0.25
    if mode == "good":
        a[25:95, 18:72] = 180                            # 居中方块
    elif mode == "edge":
        a[0:60, 0:40] = 180                              # 贴上边/左边
    Image.fromarray(a).save(path)


def test_空图与裁边拒绝冻结():
    with tempfile.TemporaryDirectory() as d:
        shots = Path(d) / "shots"
        shots.mkdir()
        _png(shots / "good.png", "good")
        _png(shots / "blank.png", "blank")
        _png(shots / "edge.png", "edge")
        r = B.accept(str(shots), "g1", store=str(Path(d) / "store"))
        assert r.get("error") == "frame_unhealthy", r
        names = {b["file"] for b in r["bad"]}
        assert names == {"blank.png", "edge.png"}, names
        assert not (Path(d) / "store" / "g1").exists(), "拒绝时不得留下半份基线"


def test_关掉守卫才允许进基线():
    with tempfile.TemporaryDirectory() as d:
        shots = Path(d) / "shots"
        shots.mkdir()
        _png(shots / "blank.png", "blank")
        r = B.accept(str(shots), "g2", store=str(Path(d) / "store"), guard=False)
        assert r.get("ok"), r
        assert r["frames"] == 1


def test_特写白名单跳过体检():
    """文件名带 detail/close/crop/probe/zoom 的帧是故意裁边，不该被拦。"""
    with tempfile.TemporaryDirectory() as d:
        shots = Path(d) / "shots"
        shots.mkdir()
        _png(shots / "hair_detail.png", "edge")
        _png(shots / "good.png", "good")
        r = B.accept(str(shots), "g3", store=str(Path(d) / "store"))
        assert r.get("ok"), r


if __name__ == "__main__":
    import traceback
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    bad = []
    for fn in fns:
        try:
            fn()
            print("ok   %s" % fn.__name__)
        except BaseException:
            bad.append(fn.__name__)
            print("FAIL %s" % fn.__name__)
            traceback.print_exc()
    print("PASS %d/%d" % (len(fns) - len(bad), len(fns)))
    sys.exit(1 if bad else 0)
