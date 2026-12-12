# -*- coding: utf-8 -*-
"""seam_open_probe.py — 「缝到底张开多少」的逐帧读数（同拓扑两版可直接逐顶点比）

为什么要有它（2026-12-11）：靠肉眼看四宫格判「焊/不焊」不成立——帧不同、姿态不同、
光照不同都能骗过眼睛。要判的是三件事，且都能量化：

  1. **缝张开量**：切割缝两侧本来是同一位置的两颗顶点，摆姿后它们的距离 = 这道缝张开
     了多少 mm。不是"看起来像不像"，是"裂没裂、裂了几毫米"。
  2. **拉伸倍数**：网格边在摆姿后的长度 ÷ 静息长度，取 p99 —— 缝如果没开，变形就会
     转成拉伸；这项是"缝没开但是被拉爆"的兜底。
  3. **逐顶点位移**（两版顶点数相同才可算）：A 与 D 同拓扑，可逐顶点、逐帧相减，
     直接回答"权重平均让某个顶点偏了几毫米"。

用法（同一动作、同一帧表，两版各跑一次）:
  blender -b --factory-startup a.blend -P seam_open_probe.py -- tripo_part_0 out_a.npz
  blender -b --factory-startup d.blend -P seam_open_probe.py -- tripo_part_0 out_d.npz
  python3 seam_open_probe.py --compare out_a.npz out_d.npz --png lag.png

动作与 hair_motion_shot 完全一致（1–20 settle / 20–30 低头 45 / 46 回正 / 68 侧摆 20 / 80 回正）。
"""
import json
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

FRAMES = list(range(1, 97))


def _keyframes(arm):
    hp = arm.pose.bones["Head"]
    hp.rotation_mode = "XYZ"
    keys = [(1, 0, 0), (20, 0, 0), (30, -45, 0), (46, -45, 0),
            (56, 0, 0), (68, 0, 20), (80, 0, 0), (96, 0, 0)]
    for f, ax, az in keys:
        hp.rotation_euler[0] = math.radians(ax)
        hp.rotation_euler[2] = math.radians(az)
        hp.keyframe_insert("rotation_euler", index=0, frame=f)
        hp.keyframe_insert("rotation_euler", index=2, frame=f)


def _pairs(co, eps=1e-4):
    """按位置把「静息时同一处」的顶点两两配对（切割缝），返回 (i, j) 索引。"""
    from collections import defaultdict
    key = np.round(co / eps).astype(np.int64)
    buckets = defaultdict(list)
    for i, k in enumerate(map(tuple, key)):
        buckets[k].append(i)
    a, b = [], []
    for v in buckets.values():
        for x in range(1, len(v)):
            a.append(v[0])
            b.append(v[x])
    return np.array(a, int), np.array(b, int)


def capture(blend_obj, out):
    import bpy
    arm = bpy.data.objects["Armature"]
    ob = bpy.data.objects[blend_obj]
    sb = bpy.context.scene
    # 开弹簧（文件里若有 VRM 弹簧）
    try:
        import addon_utils  # noqa
        sc = sb
        if hasattr(sc, "vrm_spring_bone1"):
            sc.vrm_spring_bone1.enable_animation = True
    except Exception as e:  # noqa
        print("SPRING_WARN", e)
    _keyframes(arm)
    me = ob.data
    rest = np.array([tuple(v.co) for v in me.vertices])
    edges = np.array([[e.vertices[0], e.vertices[1]] for e in me.edges], int)
    pi, pj = _pairs(rest)
    frames, coords = [], []
    for f in FRAMES:
        sb.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()   # 必须每帧重取：frame_set 后旧引用会失效
        dg.update()
        ev = ob.evaluated_get(dg)
        m = ev.to_mesh()
        co = np.array([tuple(v.co) for v in m.vertices])
        ev.to_mesh_clear()
        frames.append(f)
        coords.append(co)
    np.savez_compressed(out, rest=rest, edges=edges, pairs_i=pi, pairs_j=pj,
                        frames=np.array(frames), coords=np.array(coords))
    print("CAPTURE %s verts=%d pairs=%d frames=%d" % (out, len(rest), len(pi), len(frames)))


def compare(fa, fb, png=None, label_a="A", label_b="B"):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    A, B = np.load(fa), np.load(fb)
    ca, cb = A["coords"], B["coords"]
    fr = A["frames"]
    ei, ej = A["edges"].T
    pi, pj = A["pairs_i"], A["pairs_j"]
    rest = A["rest"]
    rest_len = np.linalg.norm(rest[ei] - rest[ej], axis=1)
    ok = rest_len > 1e-6

    def gap(co):
        return np.linalg.norm(co[:, pi] - co[:, pj], axis=2)

    def stretch_p99(co):
        L = np.linalg.norm(co[:, ei] - co[:, ej], axis=2)[:, ok] / rest_len[ok]
        return np.percentile(L, 99, axis=1)

    ga, gb = gap(ca), gap(cb)
    sp_a, sp_b = stretch_p99(ca), stretch_p99(cb)

    res = {
        "frames": fr.tolist(),
        "gap_max_a": np.percentile(ga, 100, axis=1).round(2).tolist(),
        "gap_p99_a": np.percentile(ga, 99, axis=1).round(2).tolist(),
        "gap_max_b": np.percentile(gb, 100, axis=1).round(2).tolist(),
        "gap_p99_b": np.percentile(gb, 99, axis=1).round(2).tolist(),
        "stretch_p99_a": sp_a.round(3).tolist(),
        "stretch_p99_b": sp_b.round(3).tolist(),
        "summary": {
            "gap_max_a": float(ga.max()), "gap_max_b": float(gb.max()),
            "gap_mean_a": float(ga.mean()), "gap_mean_b": float(gb.mean()),
            "stretch_p99_a": float(sp_a.max()), "stretch_p99_b": float(sp_b.max()),
        },
    }
    if ca.shape == cb.shape:
        d = np.linalg.norm(ca - cb, axis=2)
        res["dev_max_per_frame"] = d.max(axis=1).round(3).tolist()
        res["dev_p99_per_frame"] = np.percentile(d, 99, axis=1).round(3).tolist()
        res["summary"]["dev_max"] = float(d.max())
        res["summary"]["dev_mean"] = float(d.mean())

    print("SUMMARY " + json.dumps(res["summary"], ensure_ascii=False))

    if png:
        fig, ax = plt.subplots(2, 1, figsize=(9, 7), sharex=True)
        ax[0].plot(fr, np.percentile(ga, 99, axis=1), label="%s 缝张开 p99" % label_a, lw=2)
        ax[0].plot(fr, np.percentile(gb, 99, axis=1), label="%s 缝张开 p99" % label_b, lw=2)
        ax[0].plot(fr, ga.max(axis=1), "--", alpha=.6, label="%s 最大" % label_a)
        ax[0].plot(fr, gb.max(axis=1), "--", alpha=.6, label="%s 最大" % label_b)
        ax[0].set_ylabel("mm"); ax[0].legend(fontsize=8); ax[0].grid(alpha=.3)
        ax[0].set_title("同一条切割缝在动作中的张开量（越大 = 越露缝）")
        ax[1].plot(fr, sp_a, label="%s 边长伸长 p99" % label_a, lw=2)
        ax[1].plot(fr, sp_b, label="%s 边长伸长 p99" % label_b, lw=2)
        ax[1].axhline(1.0, color="k", lw=.5)
        ax[1].set_ylabel("×"); ax[1].set_xlabel("帧"); ax[1].legend(fontsize=8); ax[1].grid(alpha=.3)
        fig.tight_layout(); fig.savefig(png, dpi=140)
        print("PNG %s" % png)
        if "dev_max_per_frame" in res:
            fig2, ax2 = plt.subplots(figsize=(9, 3.6))
            ax2.plot(fr, res["dev_max_per_frame"], lw=2, label="最大逐顶点位移")
            ax2.plot(fr, res["dev_p99_per_frame"], lw=2, label="p99")
            ax2.set_xlabel("帧"); ax2.set_ylabel("mm"); ax2.grid(alpha=.3); ax2.legend(fontsize=8)
            ax2.set_title("两版逐顶点位置差（同拓扑才可算）")
            fig2.tight_layout(); fig2.savefig(png.replace(".png", "_dev.png"), dpi=140)
            print("PNG %s" % png.replace(".png", "_dev.png"))
    return res


if __name__ == "__main__":
    if "--compare" in sys.argv:
        i = sys.argv.index("--compare")
        a, b = sys.argv[i + 1], sys.argv[i + 2]
        png = sys.argv[sys.argv.index("--png") + 1] if "--png" in sys.argv else None
        la = sys.argv[sys.argv.index("--label-a") + 1] if "--label-a" in sys.argv else "A"
        lb = sys.argv[sys.argv.index("--label-b") + 1] if "--label-b" in sys.argv else "B"
        out = compare(a, b, png, la, lb)
        if "--json" in sys.argv:
            with open(sys.argv[sys.argv.index("--json") + 1], "w", encoding="utf-8") as fh:
                json.dump(out, fh, ensure_ascii=False)
    else:
        import bpy  # noqa
        argv = sys.argv[sys.argv.index("--") + 1:]
        capture(argv[0], argv[1])
