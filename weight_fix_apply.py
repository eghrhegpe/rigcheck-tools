# -*- coding: utf-8 -*-
"""weight_fix_apply.py — 权重修复落盘：归一化 + 拉普拉斯平滑（保 top-K），写出新 blend。

    blender -b chain_koharu_pin3.blend --python weight_fix_apply.py -- \
        --alpha 0.3 --iters 2 --top 4 --floor 0.004 --out chain_koharu_pin3_wfix.blend

为什么（ADR §二十.51）：koharu 82% 顶点权重和≠1（0.71–2.12），且胸腹过渡带 L1>0.1 的边速成台阶。
在「整链摊派」验姿下，归一化+平滑把 70° 的 p999 从 3.03 压到 1.36、绝对伸高 43.4→6.6mm。
本工具只改权重（不动骨架/拓扑/材质），输出到新文件，原件不动。
"""
import sys
from pathlib import Path

import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import pose_sweep as ps  # noqa: E402


def parse_argv():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = {"alpha": 0.3, "iters": 2, "top": 4, "floor": 0.004,
         "out": "fixed.blend", "normalize": True, "mode": "smooth"}
    i = 0
    while i < len(argv):
        if argv[i] == "--alpha":
            o["alpha"] = float(argv[i + 1]); i += 2
        elif argv[i] == "--iters":
            o["iters"] = int(argv[i + 1]); i += 2
        elif argv[i] == "--top":
            o["top"] = int(argv[i + 1]); i += 2
        elif argv[i] == "--floor":
            o["floor"] = float(argv[i + 1]); i += 2
        elif argv[i] == "--out":
            o["out"] = argv[i + 1]; i += 2
        elif argv[i] == "--mode":
            o["mode"] = argv[i + 1]; i += 2
        elif argv[i] == "--no-normalize":
            o["normalize"] = False; i += 1
        else:
            i += 1
    return o


def pick_arm():
    arms = [x for x in bpy.data.objects if x.type == "ARMATURE"]
    return max(arms, key=lambda a: sum(1 for m in bpy.data.objects
                                       if m.type == "MESH" and m.parent == a)) if arms else None


def skin_meshes(arm):
    return [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm
            and ps.klass(m.name) == "skin"]


def read_weights(m):
    names = [g.name for g in m.vertex_groups]
    out = []
    for v in m.data.vertices:
        out.append({names[g.group]: g.weight for g in v.groups if g.weight > 1e-5})
    return out


def normalize(w):
    out = []
    for d in w:
        s = sum(d.values())
        out.append({k: v / s for k, v in d.items()} if s > 1e-9 else {})
    return out


def smooth(m, w, alpha, iters, top, floor):
    nb = [[] for _ in range(len(w))]
    for e in m.data.edges:
        a, b = e.vertices
        nb[a].append(b); nb[b].append(a)
    for _ in range(max(1, iters)):
        new = []
        for vi, d in enumerate(w):
            acc = {k: (1 - alpha) * v for k, v in d.items()}
            nbs = nb[vi]
            if nbs:
                f = alpha / len(nbs)
                for j in nbs:
                    for k, v in w[j].items():
                        acc[k] = acc.get(k, 0.0) + f * v
            acc = {k: v for k, v in acc.items() if v >= floor}
            acc = dict(sorted(acc.items(), key=lambda t: -t[1])[:top])
            s = sum(acc.values())
            new.append({k: v / s for k, v in acc.items()} if s > 0 else {})
        w = new
    return w


def write_weights(m, w):
    for vg in m.vertex_groups:
        vg.remove(list(range(len(m.data.vertices))))
    idx = {g.name: i for i, g in enumerate(m.vertex_groups)}
    for vi, d in enumerate(w):
        for bone, wt in d.items():
            if wt <= 1e-5 or bone not in idx:
                continue
            m.vertex_groups[idx[bone]].add([vi], float(wt), "REPLACE")


def main():
    o = parse_argv()
    arm = pick_arm()
    # 归一化/cap 是**交付口径**，必须覆盖全部变形件（只改 skin 类会漏 cloth/hair，
    # 那部分顶点的和仍会是 0.71–2.12，glb 靠导出器兜底才变 1，见 §二十.56）
    meshes = [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm
              and len(m.vertex_groups)]
    chg, per_vert = [], 0
    for m in meshes:
        w0 = read_weights(m)
        base = normalize(w0) if o["normalize"] else w0
        if o["mode"] == "cap":
            w1 = [dict(sorted(d.items(), key=lambda t: -t[1])[:o["top"]]) for d in base]
            w1 = [{k: v / sum(d.values()) for k, v in d.items()} if d else {} for d in w1]
        else:
            w1 = smooth(m, base, o["alpha"], o["iters"], o["top"], o["floor"])
        write_weights(m, w1)
        for a, b in zip(w0, w1):
            keys = set(a) | set(b)
            s = sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in keys)
            chg.append(s)
        per_vert += len(w0)
    print("WFIX mode %s alpha %.2f iters %d top %d floor %.3f 件 %d 顶点 %d ｜ 权重 L1 变化 中位 %.3f 最大 %.3f"
          % (o["mode"], o["alpha"], o["iters"], o["top"], o["floor"], len(meshes), per_vert,
             float(np.median(chg)), float(np.max(chg))))
    out = Path(o["out"]); out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out.resolve()))
    print("WFIX -> %s" % out.resolve())


if __name__ == "__main__":
    main()
