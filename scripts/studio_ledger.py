"""绑定工作室入场台账（§二十.151）。

只做三件事，都必须是可重跑的度量而不是人工登记：
  1. 姿态比：x/y（身高归一后），判 T_POSE_CAND / A_POSE / ARMS_DOWN
  2. 袖口粘连风险：服装族（和服系宽袖 vs 西式贴合袖）
  3. 动画污染：fbx 内 AnimStack 段数（>1 即多段动作，不得用于 rest 统计）

输出 bind-studio/SOURCES.json
"""
import os, glob, json, re

# 主仓根 = _rigcheck 的上一级；资产区按“嵌套/平级”两种布局探测，不写死本机绝对路径。
_HERE = os.path.dirname(os.path.abspath(__file__))
_RIGCHECK_ROOT = os.path.dirname(_HERE)
ROOT = os.path.dirname(_RIGCHECK_ROOT)
ASSETS = next(
    (c for c in (os.path.join(ROOT, "rigcheck-assets"), os.path.join(os.path.dirname(ROOT), "rigcheck-assets"))
     if os.path.isdir(c)),
    os.path.join(ROOT, "rigcheck-assets"),
)
OUT = os.path.join(ROOT, "bind-studio", "SOURCES.json")

# 服装族 → 袖口粘连风险
FAMILY = [
    ("和服", "KIMONO_WIDE", "high"), ("神刀服", "KIMONO_WIDE", "high"),
    ("浴衣", "KIMONO_WIDE", "high"), ("刀服", "KIMONO_WIDE", "high"),
    ("忍者服", "FITTED", "low"), ("校服", "FITTED", "low"),
    ("制服", "FITTED", "low"), ("水手服", "FITTED", "low"),
    ("居家服", "LOOSE_HOME", "mid"), ("寝衣", "LOOSE_HOME", "mid"),
    ("私服", "CASUAL", "mid"), ("常服", "CASUAL", "mid"),
    ("甜品店服", "APRON", "mid"), ("幸福乐章", "IDOL_LAYERED", "mid"),
    ("心愿", "IDOL_LAYERED", "mid"), ("魔法少女", "IDOL_LAYERED", "mid"),
]


def family(path):
    for k, fam, risk in FAMILY:
        if k in path:
            return fam, risk
    return "UNKNOWN", "unknown"


sys_path = os.path.join(os.path.dirname(os.path.abspath(__file__)))
if sys_path not in __import__("sys").path:
    __import__("sys").path.insert(0, sys_path)
_RIGCHECK_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _RIGCHECK_ROOT not in __import__("sys").path:
    __import__("sys").path.insert(0, _RIGCHECK_ROOT)
from proc_io import write_json  # noqa: E402


def geom(path):
    xs = []; ys = []
    n = 0
    with open(path, "r", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                a = line.split()
                xs.append(float(a[1])); ys.append(float(a[2])); n += 1
            elif line.startswith("f ") and n > 1000:
                break
    if not n:
        return None
    w = max(xs) - min(xs); h = max(ys) - min(ys) or 1e-9
    return dict(verts=n, xy=round(w / h, 3))


def pose_class(xy):
    if xy >= 0.85:
        return "T_POSE_CAND"
    if xy >= 0.55:
        return "A_POSE"
    return "ARMS_DOWN"


def anim_stacks(fbx):
    """FbxAnimStack 对象数 = 真 take 数；FbxAnimCurveNode 数 = 是否真有曲线数据。
    只用 "AnimStack" 字面计数不可靠：属性名里也含，会虚高 3 倍（已校准）。"""
    with open(fbx, "rb") as f:
        b = f.read()
    return dict(takes=b.count(b"FbxAnimStack"), curves=b.count(b"FbxAnimCurveNode"))


rows = []
for p in sorted(glob.glob(ASSETS + "/**/*.obj", recursive=True)):
    g = geom(p)
    if not g:
        continue
    fam, risk = family(p)
    rel = os.path.relpath(p, ROOT)
    # 姿态以形态判据为准（§二十.152）；xy 只作旁证，不再单独定判
    from pose.pose_shape import measure as shape_measure
    sh = shape_measure(p) or {}
    rows.append(dict(path=rel, kind="obj", family=fam, sleeve_risk=risk,
                     pose_old_xy=pose_class(g["xy"]),
                     pose=sh.get("shape", "UNKNOWN"),
                     umax=sh.get("umax"), band_frac=sh.get("band_frac"),
                     span_v=sh.get("span_v"), up_axis=sh.get("up_axis"),
                     lat_axis=sh.get("lat_axis"), **g))

fbx = []
for p in sorted(glob.glob(ASSETS + "/**/*.fbx", recursive=True)):
    a = anim_stacks(p)
    fam, risk = family(p)
    fbx.append(dict(path=os.path.relpath(p, ROOT), takes=a["takes"], curves=a["curves"],
                    family=fam, sleeve_risk=risk,
                    verdict="ANIM_POLLUTED" if a["curves"] > 0 else "clean_static"))

from collections import Counter
summary = dict(
    objs=len(rows),
    pose=dict(Counter(r["pose"] for r in rows)),
    sleeve=dict(Counter(r["sleeve_risk"] for r in rows)),
    family=dict(Counter(r["family"] for r in rows)),
    fbx_total=len(fbx),
    fbx_anim_polluted=sum(1 for f in fbx if f["curves"] > 0),
)
os.makedirs(os.path.dirname(OUT), exist_ok=True)
write_json(OUT, dict(generated_at="2026-12-11", contract="只有 obj 可入场；fbx 带多段动作不得用于 rest 统计",
               summary=summary, objs=rows, fbx=fbx), indent=1)

print("LED summary", json.dumps(summary, ensure_ascii=False))
print("LED 高袖口风险(和服系) 前 6:")
for r in [x for x in rows if x["sleeve_risk"] == "high"][:6]:
    print("LED   %-14s %-9s xy=%.3f %s" % (r["family"], r["pose"], r["xy"], os.path.basename(r["path"])[:40]))
print("LED 动画污染 fbx:")
for f in fbx:
    if f["curves"] > 0:
        print("LED   takes=%d curves=%d  %s" % (f["takes"], f["curves"], os.path.basename(f["path"])))
