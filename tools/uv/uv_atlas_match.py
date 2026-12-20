#!/usr/bin/env python3
"""uv_atlas_match.py — 判"这份 UV 和这张图集是不是一对"。

动机：UV 几何判据（本仓 uv_verdict）只看缝长/畸变/翻面，一个 UV 可以在**几何上满分**，
却和手上的图集完全不对应——把贴图渲上去才发现满身黑斑与错色。本件补这一维。

做法：把 UV 三角形栅格化到 N×N，得到"被 UV 覆盖的像素集 U"；图集里"被画过的像素集 P"
（RGB 全黑视为未画，tripo/hy3d 的填充底色就是纯黑）。报两个覆盖率：

- cover = |U ∩ P| / |U|  ← 岛内有多少像素有内容（低 = 岛压在未画的空白上）
- fill  = |U ∩ P| / |P|  ← 画过的内容有多少被岛用上（低 = 画了却没用，正常会有一些边距）
- shrink：把 U 腐蚀 r 像素后再算 cover（`--erode`，默认 2），避免岛边 1–2px 的抗锯齿把读数撑高。

判码：cover ≥ `--min-cover`（默认 0.97）且 fill ≥ `--min-fill`（默认 0.55）→ `MATCH`，
否则 `MISMATCH`。阈值取自实测控制线：原件 glb（自身 UV + 自身 basecolor）cover≈1.00 / fill≈0.7；
交付件 head 与手上图集 cover 明显偏低。

用法：
  python3 uv_atlas_match.py --obj head.obj --atlas tex.png [--res 1024] [--json out.json]
  python3 uv_atlas_match.py --selftest
"""

import argparse
import json
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from core import uv_obj_io as _obj_io  # noqa: E402
from core import uv_params as _uv_params  # noqa: E402
from PIL import Image, ImageDraw
from scipy import ndimage as ndi


# 单源 adapter：uv_obj_io.contract_vt_polygons
read_obj_uv = _obj_io.contract_vt_polygons


def uv_coverage(vt, faces, res):
    img = Image.new("1", (res, res), 0)
    d = ImageDraw.Draw(img)
    for f in faces:
        pts = [(vt[i][0] * res, (1.0 - vt[i][1]) * res) for i in f]
        d.polygon(pts, fill=1)
    return np.array(img, dtype=bool)


def painted_mask(atlas_path, res, black=8):
    im = Image.open(atlas_path).convert("RGB")
    if im.size != (res, res):
        im = im.resize((res, res), Image.BILINEAR)
    a = np.array(im)
    return a.max(2) >= black, a


_MATCH_DEFAULTS = {"res": 1024, "erode": 2, "min_cover": 0.97, "min_fill": 0.55}
_MATCH_LEGACY_KEYS = ("res", "erode", "min_cover", "min_fill")
normalize_match_params = _uv_params.make_param_normalizer(_MATCH_DEFAULTS, "match")


def match(obj, atlas, *legacy, **options):
    bad = [key for key in options if key != "params" and key not in _MATCH_LEGACY_KEYS]
    if bad:
        raise TypeError("match() got an unexpected keyword argument '%s'" % bad[0])
    if len(legacy) > len(_MATCH_LEGACY_KEYS):
        raise TypeError("match() takes from 2 to 6 positional arguments but %d were given"
                        % (len(legacy) + 2))
    cfg = _uv_params.bind_legacy_options(
        normalize_match_params, _MATCH_LEGACY_KEYS, legacy, options, "match")
    res, erode = cfg["res"], cfg["erode"]
    min_cover, min_fill = cfg["min_cover"], cfg["min_fill"]
    vt, faces = read_obj_uv(obj)
    if not vt:
        return {"verdict": "NO_UV", "obj": obj}
    U = uv_coverage(vt, faces, res)
    P, arr = painted_mask(atlas, res)
    inter = U & P
    cover = inter.sum() / max(1, U.sum())
    fill = inter.sum() / max(1, P.sum())
    Ue = ndi.binary_erosion(U, iterations=erode) if erode else U
    cover_e = (Ue & P).sum() / max(1, Ue.sum())
    r = {"obj": obj, "atlas": atlas, "res": res, "erode": erode,
         "uv_px_ratio": round(U.mean(), 4), "painted_px_ratio": round(P.mean(), 4),
         "cover": round(float(cover), 4), "cover_eroded": round(float(cover_e), 4),
         "fill": round(float(fill), 4),
         "uv_over_painted": round(float(U.sum() / max(1, P.sum())), 3)}
    r["verdict"] = "MATCH" if (r["cover_eroded"] >= min_cover and r["fill"] >= min_fill) else "MISMATCH"
    # 可视化：U 洋红 / P 绿 / 交集白
    vis = np.zeros((res, res, 3), dtype=np.uint8)
    vis[P] = (0, 90, 0)
    vis[U] = (90, 0, 90)
    vis[inter] = (255, 255, 255)
    r["_vis"] = Image.fromarray(vis)
    return r


def selftest():
    import os, tempfile
    d = tempfile.mkdtemp()
    # 做一个"自洽对"：方形岛 + 岛内涂白
    obj = os.path.join(d, "a.obj")
    with open(obj, "w", encoding="utf-8") as f:
        f.write("vt 0.2 0.2\nvt 0.8 0.2\nvt 0.8 0.8\nvt 0.2 0.8\n")
        f.write("f 1/1 2/2 3/3\nf 1/1 3/3 4/4\n")
    ok_img = Image.new("RGB", (256, 256), (0, 0, 0))
    ImageDraw.Draw(ok_img).rectangle([52, 52, 204, 204], fill=(200, 180, 170))
    p_ok = os.path.join(d, "ok.png"); ok_img.save(p_ok)
    # 失配：同一 UV，图集内容挪到别处
    bad_img = Image.new("RGB", (256, 256), (0, 0, 0))
    ImageDraw.Draw(bad_img).rectangle([5, 5, 50, 50], fill=(200, 180, 170))
    p_bad = os.path.join(d, "bad.png"); bad_img.save(p_bad)
    a = match(obj, p_ok, 256, 0, 0.9, 0.5)
    b = match(obj, p_bad, 256, 0, 0.9, 0.0)
    print("  self-pair:", a["verdict"], a["cover"], a["fill"])
    print("  shifted  :", b["verdict"], b["cover"], b["fill"])
    assert a["verdict"] == "MATCH", a
    assert b["verdict"] == "MISMATCH", b
    # 掩膜自洽：纯黑图 → cover 应接近 0
    black = os.path.join(d, "k.png"); Image.new("RGB", (256, 256)).save(black)
    c = match(obj, black, 256, 0, 0.9, 0.0)
    print("  black    :", c["verdict"], c["cover"])
    assert c["verdict"] == "MISMATCH" and c["cover"] < 0.01
    print("selftest PASS")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--obj")
    ap.add_argument("--atlas")
    ap.add_argument("--res", type=int, default=1024)
    ap.add_argument("--erode", type=int, default=2)
    ap.add_argument("--min-cover", type=float, default=0.97)
    ap.add_argument("--min-fill", type=float, default=0.55)
    ap.add_argument("--vis", default=None)
    ap.add_argument("--json", default=None)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        return 0
    if not (a.obj and a.atlas):
        ap.error("需要 --obj 与 --atlas（或用 --selftest）")
    r = match(a.obj, a.atlas, a.res, a.erode, a.min_cover, a.min_fill)
    vis = r.pop("_vis", None)
    print("UVATLAS %s vs %s → %s cover=%.3f(eroded) fill=%.3f uv/painted=%.2f" % (
        a.obj.split("/")[-1], a.atlas.split("/")[-1], r["verdict"],
        r["cover_eroded"], r["fill"], r["uv_over_painted"]))
    if vis is not None and a.vis:
        vis.save(a.vis); print("UVATLAS VIS", a.vis)
    if a.json:
        write_json(a.json, r, indent=1)
        print("UVATLAS JSON", a.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
