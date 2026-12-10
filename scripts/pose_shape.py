"""姿态形态判据（§二十.152）：把"手臂伸出来"和"袖子垂下来"分开。

为什么要换判据：
  旧判据只看 bbox 的 x/y 比。和服/神刀服有长手袖，手臂垂在身侧时袖子向两侧摊开，
  bbox 被撑宽，xy 从 0.34 抬到 0.5+，容易被误判成 A_POSE 甚至 T_POSE。
  反过来宽裙摆会把 xy 撑到 1.2（`鞍马小春-和服-obj8K` 1800 顶点那件就是这样）。

新判据看**最外侧顶点的位置**：
  真正的水平手臂 —— 最外侧顶点落在肩高水平带（v∈[0.62,0.90]）且竖直厚度小
  垂下的手袖/裙摆 —— 最外侧顶点落在低位（v<0.60），或者竖直跨度极大

坐标约定：obj 是 Y-up，取 a[1]=x(横向) a[2]=y(向上) a[3]=z(前后)。
"""
import os, sys, glob, json

def measure(path):
    xs = []; ys = []
    with open(path, "r", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                a = line.split()
                xs.append(float(a[1])); ys.append(float(a[2]))
            elif line.startswith("f ") and len(xs) > 1000:
                break
    if len(xs) < 500:
        return None
    y0, y1 = min(ys), max(ys)
    H = (y1 - y0) or 1e-9
    xc = (max(xs) + min(xs)) / 2.0
    us = [(x - xc) / H for x in xs]
    vs = [(y - y0) / H for y in ys]
    au = sorted(abs(u) for u in us)
    p90 = au[int(0.90 * (len(au) - 1))]
    umax = au[-1]
    # 最外侧 10% 顶点
    sel = [v for u, v in zip(us, vs) if abs(u) >= p90]
    sel.sort()
    med_v = sel[len(sel) // 2]
    span_v = sel[-1] - sel[0]
    if umax > 0.30 and 0.62 <= med_v <= 0.90 and span_v < 0.18:
        cls = "ARMS_OUT"
    elif umax > 0.28 and med_v < 0.60:
        cls = "HANGING_SLEEVE_OR_SKIRT"
    elif umax > 0.22 and span_v > 0.30:
        cls = "HANGING_SLEEVE_OR_SKIRT"
    else:
        cls = "ARMS_DOWN"
    return dict(verts=len(xs), H=round(H, 3), umax=round(umax, 3),
                med_v=round(med_v, 3), span_v=round(span_v, 3), shape=cls)


if __name__ == "__main__":
    ROOT = "/home/user/dev/AI-3d-model-library"
    files = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else \
        sorted(glob.glob(ROOT + "/rigcheck-assets/**/*.obj", recursive=True))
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
    json.dump(out, open("/home/user/dev/AI-3d-model-library/_rigcheck/reports/pose_shape.json", "w"),
              ensure_ascii=False, indent=1)
