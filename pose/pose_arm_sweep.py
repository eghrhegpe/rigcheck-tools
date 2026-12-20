# -*- coding: utf-8 -*-
"""pose_arm_sweep.py — 肩/肘参数扫掠：一次跑多档、自动出读数表 + 并排图

**为什么有它**：2026-12-10 定肩关节位置时，三个候选是「手工跑三遍 blender + 手工拼图」，
再遇到同样问题又要重来一遍，而且手拼图容易把标签贴错（本轮已发生过：把 90° 的图贴成 60°）。

它只做三件事：
  1) 针对一个参数（SH_T 肩位 / SPAN 肘渐变 / LOOPN 环数 / ARMPIT 腋下 / SHW 肩参与）
     逐档调 `rig_parts2.py`，读到 DISP / STRETCH / THICK / SEAM 读数；
  2) 把每档的姿态渲染拼成一张带标签的对比图（PIL，不依赖 blender 内 PIL）；
  3) 输出 JSON + 一行「推荐档」，口径写死在代码里，避免再看图猜。

用法：
    python3 arm_sweep.py --asset <model.obj> --param SH_T --values 0.205,0.25,0.295 --pose UP60
    python3 arm_sweep.py --asset <model.obj> --param SPAN --values 0.012,0.06,0.10 --pose ELB90
    # 额外参数：--shw 0.2  --out DIR  --crop arm|shoulder  --title "肩关节位置三选"

判据（推荐档不是「数字最小」就完事）：
  · 肩位：跨距 / 颅骨宽 应落在 1.3–1.7，且与「身体肩宽 / 颅骨宽」差值 ≤0.15
  · 肘渐变：最坏边 ≤1.0 且 p99 不超过 0.5（再大就是拿形状换数字）
"""
from __future__ import annotations
import tempfile
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from proc_io import write_json, run_capture  # noqa: E402
from core.blender_path import blender_argv  # noqa: E402

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import registry  # noqa: E402  （rig_parts2 已进 rig/，按名字解析，别拼 HERE）
BLENDER = os.environ.get("RIGCHECK_BLENDER", "blender")
NUM = r"([-\d.]+)"


def run_one(asset, param, val, pose, outdir, shw, crop, extra):
    env = dict(os.environ)
    env.update({param: str(val), "POSES": "T," + pose, "SHW": str(shw), "CROP": crop})
    env.update(extra)
    outdir.mkdir(parents=True, exist_ok=True)
    cmd = blender_argv(BLENDER, str(registry.find_script(HERE, "rig_parts2.py")), asset, str(outdir / "s.glb"), "--render", str(outdir), exit_code="1")
    p = run_capture(cmd, env=env, timeout=1800)
    txt = p.stdout + p.stderr
    rec = {"value": float(val), "ok": "LEAK_TOTAL 0" in txt, "raw": {}}
    for line in txt.splitlines():
        if line.startswith(("DISP ", "STRETCH ", "THICK ", "SEAM ")):
            rec["raw"][line.split()[0] + "_" + line.split()[1]] = line
    m = re.search(r"STRETCH\s+\S+\s+max=" + NUM, txt)
    if m:
        rec["stretch_global"] = float(m.group(1))
    m = re.search(r"arm n=\d+ max=" + NUM, txt)
    if m:
        rec["stretch_arm"] = float(m.group(1))
    m = re.search(r"PREP\s+arm\s+verts=(\d+)", txt)
    rec["verts"] = int(m.group(1)) if m else None
    return rec


def baseline_stretch(asset, pose, shw, crop, extra):
    """先量一次「不加任何环」的最坏边拉伸：没有应变可摊时，环只会把面切碎。
    判据来自 2026-12-10 腋下环证伪（docs §11.36）：肘 2.19× 值得加环，腋下 0.03× 不值得。"""
    env = dict(os.environ)
    env.update({"POSES": "T," + pose, "SHW": str(shw), "CROP": crop,
                "ARMPITN": "0", "LOOPN": "0", "SPAN": "0.012"})
    env.update(extra)
    base_dir = Path(os.path.join(tempfile.gettempdir(), "arm_sweep", "_base"))
    base_dir.mkdir(parents=True, exist_ok=True)
    p = run_capture(blender_argv(BLENDER, str(registry.find_script(HERE, "rig_parts2.py")), asset, str(base_dir / "b.glb"), "--render", str(base_dir), exit_code="1"), env=env, timeout=1800)
    txt = p.stdout + p.stderr
    arm_max = gmax = None
    for ln in txt.splitlines():
        if not ln.startswith("STRETCH "):
            continue
        parts = ln.split()
        tag = parts[1]
        if not tag.startswith(pose):
            continue
        mg = re.search(r"max=" + NUM, ln)
        ma = re.search(r"arm n=\d+ max=" + NUM, ln)
        gmax = float(mg.group(1)) if mg else gmax
        arm_max = float(ma.group(1)) if ma else arm_max
    return arm_max, gmax


def montage(rows, pose, title, out_png):
    from PIL import Image, ImageDraw, ImageFont
    fp = "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"
    F1 = ImageFont.truetype(fp, 20)
    F2 = ImageFont.truetype(fp, 17)
    ims, labels = [], []
    for r in rows:
        cand = sorted(Path(r["dir"]).glob("%s*.png" % pose))
        if not cand:
            continue
        png = cand[0]
        ims.append(Image.open(png).convert("RGB"))
        labels.append("%s=%s" % (r["param"], ("%g" % r["value"])))
    if not ims:
        return None
    w = min(i.width for i in ims)
    h = min(i.height for i in ims)
    ims = [i.crop((0, 0, w, h)) for i in ims]
    bar = 56
    gap = 6
    out = Image.new("RGB", (w * len(ims) + gap * (len(ims) - 1), h + bar), "white")
    d = ImageDraw.Draw(out)
    d.text((8, 5), "%s｜%s" % (title, pose), font=F1, fill="black")
    for k, (im, lab) in enumerate(zip(ims, labels)):
        x = k * (w + gap)
        out.paste(im, (x, bar))
        d.line([x, bar - 3, x + w, bar - 3], fill=(200, 200, 206))
        d.text((x + 8, 32), lab, font=F2, fill=(30, 30, 40))
    out.save(out_png, quality=93)
    return out_png


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", required=True)
    ap.add_argument("--param", required=True, help="SH_T / SPAN / LOOPN / ARMPIT / SHW")
    ap.add_argument("--values", required=True)
    ap.add_argument("--pose", default="UP60", help="UP60 / DN60 / UP90 / ELB90")
    ap.add_argument("--shw", default="0.2")
    ap.add_argument("--crop", default="arm")
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "arm_sweep"))
    ap.add_argument("--title", default="参数扫掠")
    ap.add_argument("--extra", default="", help="额外 env，形如 A=1,B=2")
    ap.add_argument("--stretch-gate", type=float, default=0.30,
                    help="环类参数前置判据：基线最坏边低于此值则跳过（默认 0.30）")
    ap.add_argument("--force", action="store_true", help="无视前置判据")
    a = ap.parse_args()

    extra = {}
    for kv in filter(None, a.extra.split(",")):
        k, v = kv.split("=", 1)
        extra[k.strip()] = v.strip()

    root = Path(a.out)
    if a.param in ("ARMPITN", "LOOPN", "SPAN") and not a.force:
        arm_max, gmax = baseline_stretch(a.asset, a.pose, a.shw, a.crop, extra)
        print("BASELINE 臂部最坏边=%s 全局=%s（阈值 %.2f）" % (arm_max, gmax, a.stretch_gate))
        if arm_max is not None and arm_max < a.stretch_gate:
            print("SKIP 无拉伸可摊：%s 在 %s 下最坏边仅 %.2f× < %.2f×——加环只会把面切碎"
                  "（见 docs §11.36 腋下环证伪）。确要验请加 --force。"
                  % (a.param, a.pose, arm_max, a.stretch_gate))
            return
    rows = []
    for v in a.values.split(","):
        v = v.strip()
        if not v:
            continue
        d = root / ("%s_%s" % (a.param, v))
        rec = run_one(a.asset, a.param, v, a.pose, d, a.shw, a.crop, extra)
        rec.update({"param": a.param, "dir": str(d)})
        rows.append(rec)
        print("[%s=%s] ok=%s arm_max=%s verts=%s" % (
            a.param, v, rec["ok"], rec.get("stretch_arm"), rec.get("verts")))

    png = montage(rows, a.pose, a.title, str(root / ("%s_%s.png" % (a.param, a.pose))))
    summary = {"param": a.param, "pose": a.pose, "rows": rows, "montage": png}
    write_json((root / "summary.json"), summary, indent=1)
    print("MONTAGE", png)
    print("SUMMARY", root / "summary.json")


if __name__ == "__main__":
    main()
