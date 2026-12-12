"""skirt_waist_profile.py — 上衣/裙的分界到底在哪：逐 z 切片量「结构信号」

    blender -b --factory-startup -P skirt_waist_profile.py -- <blend> <part> <out.png> [ZLO=0.43] [ZHI=0.65]

为什么要这个
  「腰围」能测（最细那圈半径），但「裙子从哪一层开始」不是同一个问题：
  同一件上衣网格是连续的，分界要么来自**结构**（缝/材料/UV 岛/折痕），要么就是人为约定。

本脚本在一条 z 带上每 2mm 切一片，量五个信号，谁先出现台阶谁就是真分界：
  1. `r_p90`   该高度半径 p90 —— 裙是外扩的，躯干是收的，拐点 = 下摆起点；
  2. `dr/dz`   半径随高度的导数 —— 由负（收腰）翻正（外扩）的那一片是腰线；
  3. `crease`  该带内相邻面法线夹角 p95 —— 缝份/腰带压线的折痕会在这里跳出峰值；
  4. `seam`    该带内 UV 缝边（同一位置被拆成两个顶点）占该带顶点比例 —— 真缝线是环；
  5. `dom`     主导骨（按权重和最大）—— 权重的换手位置，作交叉验证（不是判据）。

输出：一张三段图（半径剖面 / 折痕 / UV 缝占比 + 主导骨换手线）+ JSON。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import write_json, read_json
import sys, os, json, math


def _draw_main(argv):
    """系统 python3 的绘图入口（Blender 自带的 python 没有 matplotlib）。"""
    import numpy as np
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    D = read_json(argv[1])
    rows = D["rows"]
    zz = np.array([r["z"] for r in rows])
    r90 = np.array([r["r90"] for r in rows])
    crease = np.array([r["crease"] for r in rows])
    seam = np.array([r["seam"] for r in rows])
    plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "WenQuanYi Zen Hei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(3, 1, figsize=(9.5, 9.2), sharex=True)
    ax[0].plot(zz, r90 * 1000, "-o", ms=3, color="#2b6cb0")
    ax[0].set_ylabel("半径 p90 (mm)")
    if D.get("flip"):
        ax[0].axvline(D["flip"], color="#c53030", ls="--", lw=1.2)
    ax[0].grid(alpha=.3)
    ax[1].plot(zz, crease, "-o", ms=3, color="#805ad5")
    ax[1].axvline(D["crease_peak"], color="#2f855a", ls="--", lw=1.2)
    ax[1].annotate("折痕峰 %.3f（腰带压线）" % D["crease_peak"], (D["crease_peak"], crease.max()),
                   fontsize=10, color="#2f855a", xytext=(4, -10), textcoords="offset points")
    ax[1].set_ylabel("折痕（相邻面夹角 p95, °）")
    ax[1].grid(alpha=.3)
    ax[2].plot(zz, seam, "-o", ms=3, color="#b7791f")
    ax[2].set_ylabel("UV 缝顶点占比")
    ax[2].set_xlabel("z (m)")
    ax[2].grid(alpha=.3)
    for a in ax:
        a.axvline(0.535, color="#a0aec0", ls=":", lw=1.0)
    fig.suptitle("%s：上装/裙的结构信号剖面" % D["part"], fontsize=12)
    plt.tight_layout()
    plt.savefig(argv[2], dpi=150, bbox_inches="tight")
    print("WAIST_PNG", argv[2])


if "--draw" in sys.argv:
    _draw_main(sys.argv[sys.argv.index("--draw"):])
    raise SystemExit(0)

import bpy, bmesh
import numpy as np
argv = sys.argv[sys.argv.index("--") + 1:]
src, part, png = argv[0], argv[1], argv[2]


def arg(k, d):
    import os as _o, sys as _s
    from core.cli import opt
    return opt(argv, k, d, eq=True)


ZLO = arg("ZLO", 0.43)
ZHI = arg("ZHI", 0.66)
STEP = arg("STEP", 0.002)

bpy.ops.wm.open_mainfile(filepath=src)
ob = bpy.data.objects[part]
mw = ob.matrix_world
me = ob.data
gn = {g.index: g.name for g in ob.vertex_groups}
W = np.array([(mw @ v.co)[:] for v in me.vertices])
Z = W[:, 2]
R = np.sqrt(W[:, 0] ** 2 + W[:, 1] ** 2)

# ── 折痕：相邻面法线夹角（度）──
bm = bmesh.new()
bm.from_mesh(me)
bm.verts.ensure_lookup_table()
bm.faces.ensure_lookup_table()
bm.edges.ensure_lookup_table()
face_n = [f.normal.copy() for f in bm.faces]
EDGE_ANG = []
for e in bm.edges:
    if len(e.link_faces) == 2:
        a, b = e.link_faces[0], e.link_faces[1]
        d = max(-1.0, min(1.0, face_n[a.index].dot(face_n[b.index])))
        EDGE_ANG.append((W[e.verts[0].index, 2], math.degrees(math.acos(d))))
EDGE_ANG = np.array(EDGE_ANG)

# ── UV 缝：同一 world 位置被拆成多个顶点 = 缝边顶点 ──
key = {}
for i, w in enumerate(W):
    k = (round(w[0], 4), round(w[1], 4), round(w[2], 4))
    key.setdefault(k, []).append(i)
SEAMV = np.zeros(len(W), bool)
for _k, ids in key.items():
    if len(ids) > 1:
        for i in ids:
            SEAMV[i] = True

# ── 主导骨 ──
DOM = []
for v in me.vertices:
    if v.groups:
        g = max(v.groups, key=lambda x: x.weight)
        DOM.append(gn[g.group])
    else:
        DOM.append("—")
DOM = np.array(DOM)

rows = []
edges = np.arange(ZLO, ZHI + 1e-9, STEP)
for z0 in edges[:-1]:
    m = (Z >= z0) & (Z < z0 + STEP)
    if m.sum() < 3:
        continue
    em = (EDGE_ANG[:, 0] >= z0) & (EDGE_ANG[:, 0] < z0 + STEP)
    top = {}
    for d in DOM[m]:
        top[d] = top.get(d, 0) + 1
    rows.append(dict(
        z=round(float(z0 + STEP / 2), 4), n=int(m.sum()),
        r50=round(float(np.percentile(R[m], 50)), 4),
        r90=round(float(np.percentile(R[m], 90)), 4),
        crease=round(float(np.percentile(EDGE_ANG[em, 1], 95)) if em.sum() else 0.0, 1),
        seam=round(float(SEAMV[m].mean()), 3),
        dom=sorted(top.items(), key=lambda kv: -kv[1])[0][0] if top else "—",
    ))

zz = np.array([r["z"] for r in rows])
r90 = np.array([r["r90"] for r in rows])
dr = np.gradient(r90, zz)
crease = np.array([r["crease"] for r in rows])
seam = np.array([r["seam"] for r in rows])

# 腰线：由负翻正（收腰结束、开始外扩）的过零点；折痕峰作交叉验证
sign = np.sign(dr)
flip = [i for i in range(1, len(dr)) if sign[i - 1] < 0 <= sign[i]]
waist_dr = float(zz[flip[0]]) if flip else None
crease_peak = float(zz[int(np.argmax(crease))])

print("WAIST_PROFILE part=%s verts=%d z=[%.3f,%.3f]" % (part, len(W), Z.min(), Z.max()))
for r in rows:
    print("WAIST_ROW z=%.3f n=%3d r90=%.3f dr=%+.1fmm/m crease=%5.1f° seam=%.2f dom=%s"
          % (r["z"], r["n"], r["r90"], dr[rows.index(r)] * 1000, r["crease"], r["seam"], r["dom"]))
print("WAIST_FLIP z=%.3f (半径由收到放)" % waist_dr if waist_dr else "WAIST_FLIP none")
print("WAIST_CREASE z=%.3f (折痕 p95 峰值)" % crease_peak)

write_json(os.path.splitext(png)[0] + '.json', dict(part=part, rows=rows, flip=waist_dr, crease_peak=crease_peak), indent=1)


if __name__ == "__main__" and argv and argv[0] == "--draw":
    pass
