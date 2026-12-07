# -*- coding: utf-8 -*-
"""test_shot_track.py — 两目录截图的配对与汇总（系统 python + PIL，不需要 Blender）"""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import numpy as np
from PIL import Image
import shot_track as T

FAIL, N = [], [0]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


def save(path, block=True, dx=0):
    a = np.zeros((20, 20, 4), np.uint8)
    a[..., 3] = 255
    if block:
        a[6:10, 6 + dx:10 + dx, :3] = 255
    Image.fromarray(a, "RGBA").save(path)
    return str(path)


with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    prev, new = td / "prev", td / "new"
    prev.mkdir()
    new.mkdir()

    save(prev / "m_front.png", dx=0)
    save(new / "m_front.png", dx=0)          # 同图 → ok
    save(prev / "m_side.png", dx=0)
    save(new / "m_side.png", dx=2)           # 移 2px → INVALID
    save(prev / "m_grid.png", dx=0)
    save(new / "m_grid.png", dx=0)           # 拼图：必须跳过
    save(new / "extra.png", dx=0)            # 只有本次有 → missing

    pairs, missing = T.match(str(new), str(prev))
    names = [p[0] for p in pairs]
    ok("grid skipped", "m_grid.png" not in names, names)
    ok("two pairs", len(pairs) == 2, names)
    ok("missing listed", missing == ["extra.png"], missing)

    res = T.compare_dirs(str(new), str(prev))
    c = res["counts"]
    ok("counts ok", c["ok"] == 1, c)
    ok("counts invalid", c["invalid"] == 1, c)
    ok("counts pairs", c["pairs"] == 2, c)
    heat = [r["report"].get("heatmap") for r in res["pairs"]]
    ok("heatmaps written", all(h and Path(h).is_file() for h in heat), heat)

    t = T.text(res)
    ok("text reports invalid", "INVALID_FRAME" in t, t)
    ok("text lists missing", "MISSING extra.png" in t, t)

    empty = td / "empty"
    empty.mkdir()
    res2 = T.compare_dirs(str(empty), str(prev))
    ok("empty new -> no pairs", res2["counts"]["pairs"] == 0, res2["counts"])


def main() -> int:
    for f in FAIL:
        print("FAIL " + f)
    print("%d/%d" % (N[0] - len(FAIL), N[0]))
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
