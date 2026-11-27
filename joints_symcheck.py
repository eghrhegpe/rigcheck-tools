"""批量校验同批 tripo 资产 joints.json 的左右对称性（只查不改）。
判据：每个 left_*/right_* 关节对，x镜像和(L.x+R.x)应≈0，z差(R.z-L.z)应≈0。
超标对 = ARP 关节定位可疑（侧偏特征挡深度检测）。
"""
import json
import glob
import os

PAIRS = [
    ("left_shoulder", "right_shoulder"),
    ("left_elbow", "right_elbow"),
    ("left_wrist", "right_wrist"),
    ("left_hand_tip", "right_hand_tip"),
    ("left_thigh", "right_thigh"),
    ("left_knee", "right_knee"),
    ("left_ankle", "right_ankle"),
]

CANDIDATES = [
    "千恋万花-丛雨/.work/tripo_redo/joints.json",
    "千恋万花-常陆茉子/.work/tripo_redo/joints.json",
    "千恋万花-常陆茉子/.work/smart/joints.json",
    "千恋万花-鞍马小春/.work/tripo_redo/joints.json",
    "千恋万花-马庭芦花/.work/tripo_redo/joints.json",
]

X_TOL = 0.03   # 镜像和阈值（3cm，给肩部镜像误差留量）
Z_TOL = 0.03   # z差阈值（3cm）

ROOT = r"D:\GameDev\assets-3d-model"
for rel in CANDIDATES:
    path = os.path.join(ROOT, rel)
    asset = rel.split("/")[0]
    if not os.path.exists(path):
        print("MISS", asset, rel)
        continue
    j = json.load(open(path, encoding="utf-8"))["joints"]
    print("===", asset, "===")
    bad = 0
    for L, R in PAIRS:
        if L not in j or R not in j:
            print("  %-14s 缺关节" % L[5:])
            continue
        l, r = j[L], j[R]
        xs = l[0] + r[0]
        zd = r[2] - l[2]
        flag = ""
        if abs(xs) > X_TOL:
            flag += " ★X镜像偏%.1fcm" % (xs * 100)
        if abs(zd) > Z_TOL:
            flag += " ★Z差%.1fcm" % (zd * 100)
        if flag:
            bad += 1
        print("  %-14s x镜像和=%+.4f z差=%+.4f%s" % (L[5:], xs, zd, flag))
    print("  →", ("★%d 对可疑，需修" % bad) if bad else "全部对称 PASS")
    print()
