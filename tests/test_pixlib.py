# -*- coding: utf-8 -*-
"""test_pixlib.py — 纯 numpy 掩膜判据（系统 python 直接跑，不需要 Blender / PIL）

钉住四件：
  1. `iou_geom` 空并集 = 0.0，`iou_fg` 空前景 = None —— 两种用途不许再混成一个 iou；
  2. `components` 的 px/bbox/w/h/fill/长宽比，按 px 降序；
  3. `seam_candidates` 只认「细长条」：1px×61 裂缝入选，1px×1 噪点、40×40 实心块落选；
  4. `bbox_delta` 任一侧为空 = None（不许拿 0 冒充「同帧」）。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import numpy as np
from tools.part import pixlib as P
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

FAIL, N = [], [0]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


# 1) 两种 IoU 语义
empty = np.zeros((6, 6), bool)
full = np.ones((6, 6), bool)
ok("iou_geom empty is 0.0", P.iou_geom(empty, empty) == 0.0, P.iou_geom(empty, empty))
ok("iou_fg empty is None", P.iou_fg(empty, empty) is None, P.iou_fg(empty, empty))
ok("iou_fg one side empty is None", P.iou_fg(empty, full) is None)
half = np.zeros((6, 6), bool)
half[:, :3] = True
ok("iou_fg half is 0.5", abs(P.iou_fg(half, full) - 0.5) < 1e-9, P.iou_fg(half, full))

# 2) 连通块与形状
m = np.zeros((100, 100), bool)
m[10:40, 5] = True          # 1px × 30 竖条（过 24px 门槛）
m[40, 40] = True            # 单点
m[50:60, 50:60] = True      # 10×10 实心
doc = P.components(m)
ok("components n", doc["n"] == 3, doc["n"])
ok("components sorted by px", doc["components"][0]["px"] == 100, doc["components"][0])
block = [c for c in doc["components"] if c["px"] == 100][0]
ok("block fill 1.0", block["fill"] == 1.0, block["fill"])
ok("block elongation 1.0", block["elongation"] == 1.0, block["elongation"])
strip = [c for c in doc["components"] if c["w"] == 1 and c["h"] == 30][0]
ok("strip elongation 30", strip["elongation"] == 30.0, strip["elongation"])

# 3) 裂缝候选：细长条入选、噪点/实心块落选
seams = P.seam_candidates(doc)
ok("seam only strip", len(seams) == 1, seams)
if seams:
    ok("seam axis v", seams[0]["axis"] == "v", seams[0])
    ok("seam len/width", (seams[0]["len_px"], seams[0]["width_px"]) == (30, 1), seams[0])
# 短于 24 的条不算（避免把描边/睫毛当裂缝）
short = np.zeros((40, 40), bool)
short[5:25, 3] = True       # 1px × 20
ok("short strip not seam", P.seam_candidates(P.components(short)) == [])

# 4) bbox / bbox_delta
b = P.bbox(m)
ok("bbox", b == [5, 10, 59, 59], b)
ok("bbox_delta none", P.bbox_delta(None, b) is None)
ok("bbox_delta zero", P.bbox_delta(b, b) == 0)

for f in FAIL:
    print("FAIL " + f)
print("%d/%d" % (N[0] - len(FAIL), N[0]))
raise SystemExit(emit_rc(1 if FAIL else 0))
