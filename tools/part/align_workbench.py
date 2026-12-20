#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/part/align_workbench.py — 生成「分件对位工牌·图版」单文件 HTML（免 OBJ 兜底）。

用法:
    python3 _rigcheck/align_workbench.py --config cfg.json --out out.html [--max-ref-h 1400]

配置 JSON（换资产只换这份 + 四张同机位 plate）:
{
  "title": "分件对位工牌·图版",
  "subtitle": "免 OBJ：三视图内嵌，拖头对位 → 导出坐标卡",
  "asset": "koharu_split_bind",
  "plate": {"w":800,"h":1120,"ppm":722.5806,"center_z":0.60,"ortho":1.55},
  "anchor": {"name":"neck","y":0.0,"z":0.861},
  "base":   {"s":0.505,"dz_mm":655.2,"label":"v13"},
  "geo":    {"crown_z":1.1605,"head_neck_z":0.861,"body_neck_z":0.897,"foot_z":0.0008},
  "precision_mm": 1.4,
  "plates": {"front_head":"head_f.png","side_head":"head_s.png",
             "front_body":"body_f.png","side_body":"body_s.png"},
  "refs": [{"name":"权威立绘","file":"illust.jpg","scale":0.266,"opacity":0.32},
           {"name":"T-pose","file":"tpose.png","scale":0.55,"opacity":0.30}]
}

约定：plate 一律正交、同 ppm、同中心，四张同机位；ppm = 图幅 px / 正交高(m)。
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
# path bootstrap: repo root + script dir (moved into tools/part)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = str(TOOL_REPO_ROOT)
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)),):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
from pathlib import Path
import argparse, base64, io, json, os, sys
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from rigcheck_util import read_json  # noqa: E402

TPL = os.path.join(_rc_ROOT, "templates", "align_workbench.html")


def _load_ref(path, max_h):
    """读参考图，必要时缩高;返回 RGB Image。"""
    from PIL import Image
    im = Image.open(path).convert("RGB")
    if im.height > max_h:
        im = im.resize((max(1, int(im.width * max_h / im.height)), max_h), Image.LANCZOS)
    return im


def _key_white(im, lo=8.0, hi=26.0):
    """把近白底打成透明（软阈值），返回 RGBA。"""
    import numpy as np
    from PIL import Image
    a = np.asarray(im).astype(np.float32)
    d = np.sqrt(((255.0 - a) ** 2).mean(axis=2))      # 到纯白的均方距离
    alpha = np.clip((d - lo) / (hi - lo), 0, 1) * 255.0
    rgba = np.dstack([a, alpha]).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


def _head_w(im, top, band_px, thr=12):
    """在 [top, top+band_px] 行内量最大水平跨度（像素）。"""
    import numpy as np
    al = np.asarray(im)[:, :, 3]
    best = 0
    for r in range(int(top), int(min(al.shape[0], top + band_px))):
        xs = np.where(al[r] > thr)[0]
        if len(xs):
            best = max(best, int(xs.max() - xs.min() + 1))
    return best


def _bbox(im, thr=18):
    import numpy as np
    if getattr(im, "mode", None) != "RGBA":
        im = im.convert("RGBA")            # RGB refs（key_bg != white）没有 alpha 通道
    al = np.asarray(im)[:, :, 3]
    ys, xs = np.where(al > thr)
    if len(xs) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def _uri(path):
    """plate 原样内嵌（PNG 保透明）。"""
    data = Path(path).read_bytes()
    mime = "image/png" if path.lower().endswith(".png") else "image/jpeg"
    return "data:%s;base64,%s" % (mime, base64.b64encode(data).decode())


def _uri_png(im):
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def build(cfg_path, out_path, max_ref_h=1400):
    cfg = read_json(cfg_path)
    base_dir = os.path.dirname(os.path.abspath(cfg_path))

    def rp(p):
        return p if os.path.isabs(p) else os.path.join(base_dir, p)

    P = cfg["plate"]
    P.setdefault("cx", P["w"] / 2)
    P.setdefault("cy", P["h"] / 2)
    P.setdefault("ortho", round(P["h"] / P["ppm"], 4))

    img = {}
    masks = {}
    for k, p in cfg["plates"].items():
        img[k] = _uri(rp(p))
        try:
            from PIL import Image
            masks[k] = Image.open(rp(p)).convert("RGBA")
        except Exception:
            masks[k] = None
    if masks.get("front_head") is not None:
        v0 = P["cy"] + (P["center_z"] - cfg["geo"]["crown_z"]) * P["ppm"]
        chin = cfg["geo"].get("chin_z", cfg["geo"]["head_neck_z"])
        v1 = P["cy"] + (P["center_z"] - chin) * P["ppm"]
        hw = _head_w(masks["front_head"], v0, v1 - v0)
        if hw:
            cfg["geo"]["head_w_mm"] = round(hw / P["ppm"] * 1000, 1)
    refs = []
    crown, foot = cfg["geo"]["crown_z"], cfg["geo"]["foot_z"]
    target_h = (crown - foot) * P["ppm"]
    for i, r in enumerate(cfg.get("refs", [])):
        key = "ref%d" % i
        im = _load_ref(rp(r["file"]), max_ref_h)
        if r.get("key_bg", "white") == "white":
            im = _key_white(im)
        img[key] = _uri_png(im)
        bb = _bbox(im)
        rr = {k2: v for k2, v in r.items() if k2 not in ("file", "key_bg")}
        rr["key"] = key
        rr.setdefault("opacity", 0.3)
        if bb and r.get("auto", True):
            bw, bh = bb[2] - bb[0] + 1, bb[3] - bb[1] + 1
            cx_img, cy_img = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
            rs = target_h / bh
            rr["scale"] = round(rs, 4)
            rr["bh"] = int(bh)
            rr["dx"] = round(rs * (P["cx"] - cx_img), 1)
            z_mid = (crown + foot) / 2
            v_target = P["cy"] + (P["center_z"] - z_mid) * P["ppm"]
            rr["dy"] = round(v_target - rs * cy_img - P["cy"] * (1 - rs), 1)
        try:
            from PIL import Image
            m = im.convert("RGBA")
            hw = _head_w(m, bb[1] if bb else 0, (bb[3]-bb[1]) * 0.18 if bb else 0)
            if hw and rr.get("scale"):
                rr["head_w_mm"] = round(hw * rr["scale"] / P["ppm"] * 1000, 1)
        except Exception as e:
            print("HEAD_W_SKIP %s" % e)
        rr.setdefault("scale", 1.0)
        rr.setdefault("dx", 0)
        rr.setdefault("dy", 0)
        refs.append(rr)
    P.setdefault("center_z", 0.0)
    cfg["refs"] = refs

    tpl = Path(TPL).read_text(encoding="utf-8")
    repl = {
        "{{TITLE}}": cfg.get("title", "分件对位工牌·图版"),
        "{{SUBTITLE}}": cfg.get("subtitle", ""),
        "{{FRONT_AXIS_H}}": (cfg.get("axes") or {}).get("front", "+Y"),
        "{{SIDE_AXIS_H}}": (cfg.get("axes") or {}).get("side", "+X"),
        "{{BASE_LABEL}}": (cfg.get("base") or {}).get("label", "base"),
        "{{PRECISION_MM}}": str(cfg.get("precision_mm", 1.4)),
        "{{CONFIG}}": json.dumps(cfg, ensure_ascii=False, separators=(",", ":")),
        "{{IMG}}": json.dumps(img, ensure_ascii=False, separators=(",", ":")),
    }
    for k, v in repl.items():
        tpl = tpl.replace(k, v)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as _wf_out:
        _wf_out.write(tpl)
    return out_path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-ref-h", type=int, default=1400)
    a = ap.parse_args()
    p = build(a.config, a.out, a.max_ref_h)
    print("OK %s  %.2f MB" % (p, os.path.getsize(p) / 1e6))


if __name__ == "__main__":
    main()
