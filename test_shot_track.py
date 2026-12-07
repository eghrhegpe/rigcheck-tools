# -*- coding: utf-8 -*-
"""test_shot_track.py — 两目录截图的配对与汇总（系统 python + PIL，不需要 Blender）"""
import json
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
    rows = {r["name"]: r["report"] for r in res["pairs"]}
    h_ok = rows["m_front.png"].get("heatmap")
    ok("heatmap written for ok pair", h_ok and Path(h_ok).is_file(), h_ok)
    ok("no heatmap for invalid pair", "heatmap" not in rows["m_side.png"], rows["m_side.png"].get("heatmap"))

    t = T.text(res)
    ok("text reports invalid", "INVALID_FRAME" in t, t)
    ok("text lists missing", "MISSING extra.png" in t, t)

    # 清单血缘：同一份 blend/机位/姿势 → 输入可比；改机位 → CAM 不可比
    def man(path, cam_z=1.0, sha="aa"):
        doc = {"entries": [
            {"file": "m_front.png", "blend": {"path": "/x.blend", "sha": sha},
             "cam": {"ortho_scale": 1.0, "loc": [0.0, 0.0, cam_z], "rot": [0.0, 0.0, 0.0]},
             "pose": "as-saved"},
            {"file": "m_side.png", "blend": {"path": "/x.blend", "sha": sha},
             "cam": {"ortho_scale": 1.0, "loc": [0.0, 0.0, 1.0], "rot": [0.0, 0.0, 0.0]},
             "pose": "as-saved"},
        ]}
        (path / "manifest.json").write_text(json.dumps(doc), encoding="utf-8")

    man(prev)
    man(new)
    res3 = T.compare_dirs(str(new), str(prev))
    ok("same provenance", res3["counts"]["invalid_input"] == 0, res3["counts"])

    man(new, cam_z=1.1)
    res4 = T.compare_dirs(str(new), str(prev))
    ok("cam mismatch counted", res4["counts"]["invalid_input"] == 1, res4["counts"])
    row = [r for r in res4["pairs"] if r["name"] == "m_front.png"][0]
    ok("cam mismatch flagged", row["input_mismatch"] == ["CAM"], row)
    ok("cam mismatch in text", "输入不可比:CAM" in T.text(res4), T.text(res4))

    man(new, sha="bb")
    res5 = T.compare_dirs(str(new), str(prev))
    row = [r for r in res5["pairs"] if r["name"] == "m_front.png"][0]
    ok("blend mismatch flagged", row["input_mismatch"] == ["BLEND"], row)

    empty = td / "empty"
    empty.mkdir()
    res2 = T.compare_dirs(str(empty), str(prev))
    ok("empty new -> no pairs", res2["counts"]["pairs"] == 0, res2["counts"])

    # 9) 改导出名（v3.glb → v3_fix.glb）：按文件名整批配不上，清单键（view/pose/机位）兜底
    def shot_dir(path, names, view="front"):
        path.mkdir()
        doc = {"entries": []}
        for i, n in enumerate(names):
            save(path / n, dx=0)
            doc["entries"].append({
                "file": n, "view": view, "pose": "as-saved",
                "cam": {"ortho_scale": 1.0, "loc": [0.0, 0.0, 1.0], "rot": [0.0, 0.0, 0.0]}})
        (path / "manifest.json").write_text(json.dumps(doc), encoding="utf-8")
        return path

    p2 = shot_dir(td / "p2", ["v3_front.png"])
    n2 = shot_dir(td / "n2", ["v3fix_front.png"])
    r6 = T.compare_dirs(str(n2), str(p2))
    ok("rename pairs by manifest key", r6["counts"]["pairs"] == 1, r6["counts"])
    ok("rename pair uses new name",
       [x["name"] for x in r6["pairs"]] == ["v3fix_front.png"],
       [x["name"] for x in r6["pairs"]])
    ok("rename no missing", r6["missing"] == [], r6["missing"])
    ok("rename text has 可比", "可比" in T.text(r6), T.text(r6))

    # 10) 键不唯一就不猜：上一轮两张图同 view/pose/机位 → 不配、记 missing
    p3 = shot_dir(td / "p3", ["v3_front.png", "v3_front_copy.png"])
    n3 = shot_dir(td / "n3", ["v3fix_front.png"])
    r7 = T.compare_dirs(str(n3), str(p3))
    ok("ambiguous key not paired", r7["counts"]["pairs"] == 0, r7["counts"])
    ok("ambiguous key -> missing", r7["missing"] == ["v3fix_front.png"], r7["missing"])

    # 11) 帧漂：bbox 只差 1px（默认门槛放过），质心差 1.000px → 标签「疑漂」
    e1, e2 = td / "e1", td / "e2"
    e1.mkdir(); e2.mkdir()
    save(e1 / "m_front.png", dx=0)
    save(e2 / "m_front.png", dx=1)
    r8 = T.compare_dirs(str(e2), str(e1))
    ok("drift counted", r8["counts"]["drift"] == 1, r8["counts"])
    ok("drift tag in text", "[疑漂]" in T.text(r8), T.text(r8))


def main() -> int:
    for f in FAIL:
        print("FAIL " + f)
    print("%d/%d" % (N[0] - len(FAIL), N[0]))
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
