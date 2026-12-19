# -*- coding: utf-8 -*-
"""test_composite_verdict.py — 复合判决的纯判据回归（系统 python，无 bpy）

规则必须钉死：任一层 FAIL → FAIL；缺层 → UNTESTED（不许冒充 PASS）。
"""
import sys, tempfile, json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
from PIL import Image

from tools.viewer import composite_verdict as cv

OK, BAD = 0, []


def check(name, cond, detail=""):
    global OK
    if cond:
        OK += 1
    else:
        BAD.append((name, detail))


def png(path, blobs):
    """白底(240) + 黑色块；blobs=[(x0,y0,w,h)]"""
    a = np.full((200, 200, 3), 240, dtype=np.uint8)
    for x, y, w, h in blobs:
        a[y:y + h, x:x + w] = 20
    Image.fromarray(a).save(path)


tmp = Path(tempfile.mkdtemp())
main = [(40, 40, 120, 120)]
png(tmp / "a.png", main)
png(tmp / "b.png", main)
png(tmp / "c.png", main + [(10, 10, 6, 6)])     # 远端小块：离主体 ≥20px、面积 <1%
png(tmp / "d.png", main + [(10, 10, 18, 18)])   # 面积 >1% 主体：应报「疑似散件」不算碎屑

L = cv.image_layers(str(tmp / "a.png"), str(tmp / "b.png"))
check("同图 → 同帧 OK", L["V1_same_frame"] == "OK", L)
check("同图 → 连通 OK", L["V2_connectivity"] == "OK")
check("同图 → 无碎屑", L["debris_after"] == 0)
check("同图 → IoU 1.0", abs((L["silhouette_iou"] or 0) - 1.0) < 1e-6)

L2 = cv.image_layers(str(tmp / "a.png"), str(tmp / "c.png"))
check("加远端小块 → 碎屑 1", L2["debris_after"] == 1, L2)
check("加远端小块 → V2 FAIL", L2["V2_connectivity"] == "FAIL", L2)

L3 = cv.image_layers(str(tmp / "a.png"), str(tmp / "d.png"))
check("大块散件不算碎屑（>1% 主体）", L3["debris_after"] == 0, L3)

rd = {"rows": {"cloth_top": {"p999": 1.86, "spikes_gt10mm": 13, "edges": 26218}}}
num = cv.numeric_layers(rd, "cloth_top", 3.0, 0.005)
check("1.86x / 0.05% → 数值 OK", num["V3_numeric"] == "OK", num)
rd2 = {"rows": {"cloth_top": {"p999": 5.65, "spikes_gt10mm": 285, "edges": 26218}}}
num2 = cv.numeric_layers(rd2, "cloth_top", 3.0, 0.005)
check("5.65x / 1.09% → 数值 FAIL", num2["V3_numeric"] == "FAIL", num2)
check("缺件 → 数值 UNTESTED", cv.numeric_layers(rd, "nope", 3.0, 0.005)["V3_numeric"] == "UNTESTED")

pass_layers = {"V1_same_frame": "OK", "V2_connectivity": "OK", "V3_numeric": "OK"}
check("三层 OK + 闸 OK → PASS", cv.decide(pass_layers, "OK")[0] == "PASS")
check("闸 FAIL → FAIL", cv.decide(pass_layers, "FAIL")[0] == "FAIL")
check("闸缺 → UNTESTED", cv.decide(pass_layers, "SKIP")[0] == "UNTESTED")
check("数值缺 → UNTESTED", cv.decide({**pass_layers, "V3_numeric": "UNTESTED"}, "OK")[0] == "UNTESTED")
check("V2 FAIL → FAIL", cv.decide({**pass_layers, "V2_connectivity": "FAIL"}, "OK")[0] == "FAIL")

if BAD:
    print("FAIL %d 项：" % len(BAD))
    for n, d in BAD:
        print("  -", n, d)
    sys.exit(1)
print("OK %d 项（复合判决：同帧/碎屑/数值/缺层）" % OK)
