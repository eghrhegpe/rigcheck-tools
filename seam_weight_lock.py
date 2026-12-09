# -*- coding: utf-8 -*-
"""seam_weight_lock.py — 把拆件切缝两侧的顶点权重锁成同一份（压白牙）。

    blender -b chain_koharu_pin3.blend --python seam_weight_lock.py -- \
        --out chain_koharu_pin3_seamlock.blend [--grid 1e-4] [--top 4] [--dry]

为什么（ADR §二十.54）：拆件后同一位置有两份顶点（body|head、arm|body…），
静止时贴合，但两侧权重不同 → 一掰就分开，视觉上就是白牙/锯齿缝。
实测 70° 整链：1,740 对跨件贴合点里 256 对 >1mm，最大 81.2mm。
这里把每对的权重取平均（两侧同权 = 同一位移），再归一化 + top4。
只改权重，不动拓扑。
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def parse_argv():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = {"out": "seamlock.blend", "grid": 1e-4, "top": 4, "dry": False, "rings": 0, "harmonic": 0, "project": 0, "iters": 10, "only": "", "take": ""}
    i = 0
    while i < len(argv):
        if argv[i] == "--out":
            o["out"] = argv[i + 1]; i += 2
        elif argv[i] == "--grid":
            o["grid"] = float(argv[i + 1]); i += 2
        elif argv[i] == "--top":
            o["top"] = int(argv[i + 1]); i += 2
        elif argv[i] == "--rings":
            o["rings"] = int(argv[i + 1]); i += 2
        elif argv[i] == "--project":
            o["project"] = int(argv[i + 1]); i += 2
        elif argv[i] == "--iters":
            o["iters"] = int(argv[i + 1]); i += 2
        elif argv[i] == "--harmonic":
            o["harmonic"] = int(argv[i + 1]); i += 2
        elif argv[i] == "--take":
            o["take"] = argv[i + 1]; i += 2
        elif argv[i] == "--only":
            o["only"] = argv[i + 1]; i += 2
        elif argv[i] == "--dry":
            o["dry"] = True; i += 1
        else:
            i += 1
    return o


def deform_meshes(arm):
    return [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm
            and len(m.vertex_groups)]


def main():
    o = parse_argv()
    arm = max([a for a in bpy.data.objects if a.type == "ARMATURE"],
              key=lambda a: sum(1 for m in bpy.data.objects
                                if m.type == "MESH" and m.parent == a))
    meshes = deform_meshes(arm)

    names = [m.name for m in meshes]
    pts, owner = [], []
    for m in meshes:
        mw = m.matrix_world
        co = np.array([(mw @ v.co)[:] for v in m.data.vertices])
        pts.append(co); owner += [m.name] * len(co)
    P = np.concatenate(pts); owner = np.array(owner)
    key = np.round(P / max(o["grid"], 1e-9)).astype(np.int64)
    order = np.lexsort((key[:, 2], key[:, 1], key[:, 0]))
    ks, idx = key[order], order
    same = np.all(ks[1:] == ks[:-1], axis=1)
    i0, i1 = idx[np.where(same)[0]], idx[np.where(same)[0] + 1]
    cross = owner[i0] != owner[i1]
    i0, i1 = i0[cross], i1[cross]

    # 顶点 → {组名: 权重}
    W = []
    for m in meshes:
        gname = {g.index: g.name for g in m.vertex_groups}
        W.append([{gname[g.group]: g.weight for g in v.groups} for v in m.data.vertices])
    off, starts = 0, []
    for m in meshes:
        starts.append(off); off += len(m.data.vertices)

    def loc(gid):
        for k, m in enumerate(meshes):
            if gid < starts[k] + len(m.data.vertices):
                return k, gid - starts[k]
        raise IndexError(gid)

    only = {p.strip() for p in str(o.get("only") or "").split(",") if p.strip()}
    touched, moved = set(), 0
    for a, b in zip(i0.tolist(), i1.tolist()):
        ka, ia = loc(a); kb, ib = loc(b)
        if only:
            pk = "|".join(sorted((meshes[ka].name, meshes[kb].name)))
            if pk not in {("|".join(sorted(t.split("|"))) if "|" in t else t) for t in only}:
                continue
        wa, wb = W[ka][ia], W[kb][ib]
        if wa == wb:
            continue
        if o["take"] == "b":
            merged = dict(wb)
        elif o["take"] == "a":
            merged = dict(wa)
        else:
            merged = {}
            for d in (wa, wb):
                for g, w in d.items():
                    merged[g] = merged.get(g, 0.0) + 0.5 * w
        merged = dict(sorted(merged.items(), key=lambda t: -t[1])[:o["top"]])
        s = sum(merged.values())
        if s <= 0:
            continue
        merged = {g: w / s for g, w in merged.items()}
        W[ka][ia] = W[kb][ib] = merged
        touched.add((ka, ia)); touched.add((kb, ib)); moved += 1

    # 锁缝只是把错权重压到接缝上；再向外抹 1–3 圈，让过渡摊开（否则件内边缘顶着 5×）
    if o["rings"]:
        locked = {}
        for (k, i) in touched:
            locked.setdefault(k, set()).add(i)
        for k, m in enumerate(meshes):
            if k not in locked:
                continue
            adj = {i: set() for i in range(len(m.data.vertices))}
            for e in m.data.edges:
                a, b = e.vertices
                adj[a].add(b); adj[b].add(a)
            band = set(locked[k])
            for _ in range(o["rings"]):
                band |= {nb for i in list(band) for nb in adj[i]}
            done = set(locked[k])
            for i in sorted(band - done):
                nb = adj[i]
                if not nb:
                    continue
                acc = {}
                for j in nb:
                    for g, w in W[k][j].items():
                        acc[g] = acc.get(g, 0.0) + w / len(nb)
                acc = dict(sorted(acc.items(), key=lambda t: -t[1])[:o["top"]])
                su = sum(acc.values())
                if su > 0:
                    W[k][i] = {g: w / su for g, w in acc.items()}
                    touched.add((k, i))

    # 调和扩散：接缝顶点钉死（Dirichlet），其余顶点向邻居均值迭代 N 次——
    # 把「两侧不同的权重场」摊成一片渐变，而不是把 5× 全压在接缝一圈（§二十.54 教训）
    if o["harmonic"]:
        locked = {}
        for (kk, i) in touched:
            locked.setdefault(kk, set()).add(i)
        for k, m in enumerate(meshes):
            pin = locked.get(k) or set()
            if not pin:
                continue
            adj = {i: [] for i in range(len(m.data.vertices))}
            for e in m.data.edges:
                a, b = e.vertices
                adj[a].append(b); adj[b].append(a)
            order = [i for i in range(len(m.data.vertices)) if i not in pin]
            for _ in range(o["harmonic"]):
                for i in order:
                    nb = adj[i]
                    if not nb:
                        continue
                    acc = {}
                    for j in nb:
                        for g, w in W[k][j].items():
                            acc[g] = acc.get(g, 0.0) + w / len(nb)
                    acc = dict(sorted(acc.items(), key=lambda t: -t[1])[:o["top"]])
                    su = sum(acc.values())
                    if su > 0:
                        W[k][i] = {g: w / su for g, w in acc.items()}
                        touched.add((k, i))

    # 跨缝投影：把切缝对当成「跨件边」接进同一张图，只在缝外 R 圈内做迭代平滑。
    # 与 harmonic 的差别：两侧一起解，缝上每轮强制取对侧均值——权重场在缝处连续，
    # 且不会因为「各自钉死一圈」而把整片内部拖走（§二十.54 里 p99 143mm 就是这么来的）。
    if o["project"]:
        starts2 = [0]
        for m in meshes:
            starts2.append(starts2[-1] + len(m.data.vertices))
        gadj = {}
        for k, m in enumerate(meshes):
            off = starts2[k]
            for e in m.data.edges:
                a, b = off + e.vertices[0], off + e.vertices[1]
                gadj.setdefault(a, []).append(b)
                gadj.setdefault(b, []).append(a)
        prs = [(a, b) for a, b in zip(i0.tolist(), i1.tolist())]
        for a, b in prs:
            gadj.setdefault(a, []).append(b)
            gadj.setdefault(b, []).append(a)
        band = {a for a, _ in prs} | {b for _, b in prs}
        for _ in range(o["project"]):
            band |= {nb for g in list(band) for nb in gadj.get(g, [])}

        def gw(g):
            k, i = loc(g)
            return W[k][i]

        for _ in range(o["iters"]):
            for g in band:
                nb = gadj.get(g)
                if not nb:
                    continue
                acc = {}
                for h in nb:
                    for name, w in gw(h).items():
                        acc[name] = acc.get(name, 0.0) + w / len(nb)
                acc = dict(sorted(acc.items(), key=lambda t: -t[1])[:o["top"]])
                su = sum(acc.values())
                if su > 0:
                    k, i = loc(g)
                    W[k][i] = {name: w / su for name, w in acc.items()}
                    touched.add((k, i))
            for a, b in prs:
                ka, ia = loc(a); kb, ib = loc(b)
                acc = {}
                for d in (W[ka][ia], W[kb][ib]):
                    for name, w in d.items():
                        acc[name] = acc.get(name, 0.0) + 0.5 * w
                acc = dict(sorted(acc.items(), key=lambda t: -t[1])[:o["top"]])
                su = sum(acc.values())
                if su > 0:
                    acc = {name: w / su for name, w in acc.items()}
                    W[ka][ia] = W[kb][ib] = acc
                    touched.add((ka, ia)); touched.add((kb, ib))

    # 落盘：清掉这些顶点的全部组，再按新权重写回
    if not o["dry"]:
        for k, m in enumerate(meshes):
            hit = [(i, W[k][i]) for (kk, i) in touched if kk == k]
            if not hit:
                continue
            gidx = {g.name: g.index for g in m.vertex_groups}
            new_names = sorted({g for _, w in hit for g in w})
            for g in new_names:
                if g not in gidx:
                    gidx[g] = m.vertex_groups.new(name=g).index
            for i, w in hit:
                v = m.data.vertices[i]
                gs = [g.group for g in v.groups]
                for gi in gs:
                    m.vertex_groups[gi].remove([i])
                for g, val in w.items():
                    m.vertex_groups[gidx[g]].add([i], val, "REPLACE")
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(o["out"]).resolve()))

    print("SEAMLOCK pairs %d｜改写 %d 对｜顶点 %d｜top%d｜rings%d｜harm%d｜proj%d×%d｜%s"
          % (len(i0), moved, len(touched), o["top"], o["rings"], o["harmonic"],
             o["project"], o["iters"],
             "dry" if o["dry"] else o["out"]))
    print("SEAMLOCK 件 %s" % names)


if __name__ == "__main__":
    main()
