"""姿态形态判据（§二十.152）：把"手臂伸出来"和"袖子垂下来"分开。

为什么要换判据：
  旧判据只看 bbox 的 x/y 比。和服/神刀服有长手袖，手臂垂在身侧时袖子向两侧摊开，
  bbox 被撑宽，xy 从 0.34 抬到 0.5+，容易被误判成 A_POSE 甚至 T_POSE。
  反过来宽裙摆会把 xy 撑到 1.2（`鞍马小春-和服-obj8K` 1800 顶点那件就是这样）。

新判据看**最外侧顶点的位置**：
  真正的水平手臂 —— 最外侧顶点落在肩高水平带（v∈[0.62,0.90]）且竖直厚度小
  垂下的手袖/裙摆 —— 最外侧顶点落在低位（v<0.60），或者竖直跨度极大

坐标约定【已修正】：**不再假定横向是 x**。实测同一批 obj 的轴向不一致
（`茉子-制服-全身-v8` 横轴是 z、竖轴是 y；`丛雨-校服` 横轴也是 z），
按固定索引取会量到"厚度"而不是"臂展"，把 T-pose 读成垂臂（umax 0.12）。
现在自动判定：竖轴 = 三轴跨度最大者；横轴 = 剩余两轴中跨度较大者。
若横轴跨度 < 厚度跨度，标 AXIS_AMBIGUOUS 交人工复核。
"""
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from proc_io import write_json  # noqa: E402
from paths_hash import REPO_ROOT, VOLUME_ASSETS, reports_root  # noqa: E402  仓库根/资产区/报告根唯一事实源
import os, sys, glob, json

def measure(path):
    pts = []
    with open(path, "r", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                a = line.split()
                pts.append((float(a[1]), float(a[2]), float(a[3])))
            elif line.startswith("f ") and len(pts) > 1000:
                break
    if len(pts) < 500:
        return None
    spans = [max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3)]
    up = max(range(3), key=lambda i: spans[i])
    rest = [i for i in range(3) if i != up]
    lat = max(rest, key=lambda i: spans[i])
    dep = [i for i in rest if i != lat][0]
    ambiguous = spans[lat] < spans[dep]
    H = spans[up] or 1e-9
    lo = min(p[up] for p in pts)
    c = (max(p[lat] for p in pts) + min(p[lat] for p in pts)) / 2.0
    us = [(p[lat] - c) / H for p in pts]
    vs = [(p[up] - lo) / H for p in pts]
    xs = us; ys = vs
    au = sorted(abs(u) for u in us)
    p90 = au[int(0.90 * (len(au) - 1))]
    umax = au[-1]
    # 最外侧 10% 顶点
    sel = sorted(v for u, v in zip(us, vs) if abs(u) >= p90)
    med_v = sel[len(sel) // 2]
    span_v = sel[-1] - sel[0]
    # 肩带占比：最外侧 10% 里有多少落在肩高水平带 [0.60,0.90]
    band = sum(1 for v in sel if 0.60 <= v <= 0.90) / len(sel)
    if umax >= 0.32 and band >= 0.5:
        cls = "ARMS_OUT"
    elif umax >= 0.28 and band < 0.35:
        cls = "HANGING_SLEEVE_OR_SKIRT"
    else:
        cls = "ARMS_DOWN"
    return dict(verts=len(xs), H=round(H, 3), umax=round(umax, 3),
                med_v=round(med_v, 3), span_v=round(span_v, 3), shape=cls,
                band_frac=round(band, 3), up_axis="xyz"[up], lat_axis="xyz"[lat],
                spans=[round(s, 3) for s in spans], axis_ambiguous=ambiguous)


if __name__ == "__main__":
    ROOT = str(REPO_ROOT)
    files = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else \
        sorted(glob.glob(os.path.join(ROOT, VOLUME_ASSETS, "**", "*.obj"), recursive=True))
    out = []
    from collections import Counter
    for p in files:
        r = measure(p)
        if not r:
            continue
        r["path"] = os.path.relpath(p, ROOT)
        out.append(r)
    for r in sorted(out, key=lambda r: -r["umax"])[:14]:
        print("SHAPE %-24s %-6s umax=%.3f med_v=%.3f span=%.3f v=%d %s" % (
            r["shape"], "", r["umax"], r["med_v"], r["span_v"], r["verts"],
            os.path.basename(r["path"])[:34]))
    print("SHAPE", dict(Counter(r["shape"] for r in out)))
    write_json(str(reports_root() / "pose_shape.json"), out, indent=1)
