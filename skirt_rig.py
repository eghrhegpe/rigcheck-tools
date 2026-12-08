"""skirt_rig.py — 给长裙加「裙骨环」并重写裙权重（ADR-009 L0，无碰撞/无解算）

为什么：现在裙件的顶点被分给 pelvis/thigh（距离^-4），抬腿 70° 时裙面左半被大腿
拖走、右半不动 → 就是用户看到的撕裂。上游做法是裙**独立成件 + 独立裙骨环**：
CLO 模板「rib×joint」、SwayRig「8 链 × 3 骨 + 腰口锁 Hips」、古风游戏「四片开叉各给骨」。

这里按 SwayRig 口径实现：8 条链 × 3 节，根骨挂 `DEF-pelvis`，腰口 12% 高度锁根骨，
其余顶点按**角度扇区**取最近 2 链、按**竖向参数**取相邻 2 节，最多 4 个影响。
裙仍然不碰腿（腿动裙 0mm）——极端抬腿时腿会从裙里穿出，这是静态长裙的已知边界，
要跟腿走只能靠 L2 的裙骨动画/物理，不进 L0。

用法：blender -b x_geo_parts.blend --python skirt_rig.py -- --out y.blend
      [--chains 8] [--segs 3] [--part cloth_long] [--lock 0.12]
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:                       # 纯函数要给 selftest 用
    import bpy              # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None

import numpy as np
try:
    from mathutils import Vector
except ModuleNotFoundError:  # pragma: no cover
    Vector = None
from rigcheck_util import parse_kv_argv

def sector_weights(angle_deg: float, chains: int = 8) -> dict:
    """角度扇区权重：取最近 2 条链，夹角越小权重越大（线性，和为 1）。"""
    step = 360.0 / chains
    a = angle_deg % 360.0
    k = int(math.floor(a / step))
    t = (a - k * step) / step          # 落在第 k 与 k+1 链之间
    return {k % chains: 1.0 - t, (k + 1) % chains: t}


def vertical_weights(t: float, segs: int = 3) -> dict:
    """竖向参数 t∈[0,1]（0=腰，1=下摆）→ 相邻两节骨权重。"""
    t = min(1.0, max(0.0, t)) * segs
    if t >= segs - 1e-9:
        return {segs - 1: 1.0}
    k = min(segs - 1, int(math.floor(t)))
    u = min(1.0, t - k)
    if k == segs - 1:            # 已在最后一节：全部给它，别给 1-u 的残渣
        return {k: 1.0}
    w = {k: 1.0 - u}
    if u > 1e-9:
        w[k + 1] = u
    return {i: v for i, v in w.items() if v > 1e-9}


def top_lock(z_rel_from_top: float, lock: float = 0.12) -> float:
    """腰口锁定系数：距腰顶 lock 比例以内锁根骨，1=全锁。"""
    if z_rel_from_top <= 0:
        return 1.0
    if z_rel_from_top >= lock:
        return 0.0
    return 1.0 - z_rel_from_top / lock


def smooth_thigh(ob, names, iters: int = 2) -> None:
    """把大腿跟随权重在网格上做 2 次邻域平滑——硬台阶会在摆姿势时把短边拉成尖刺。

    做法：读两组权重 → 按边邻域拉普拉斯平滑 → 其余组按 (1-新大腿和) 等比缩放，
    保证每个顶点权重和仍为 1。
    """
    n = len(ob.data.vertices)
    adj = [[] for _ in range(n)]
    for e in ob.data.edges:
        a, b = e.vertices
        adj[a].append(b)
        adj[b].append(a)
    idx = {g.name: g.index for g in ob.vertex_groups}
    w = {nm: np.zeros(n) for nm in names if nm in idx}
    for v in ob.data.vertices:
        for gr in v.groups:
            for nm, arr in w.items():
                if gr.group == idx[nm]:
                    arr[v.index] = gr.weight
    for _ in range(iters):
        for nm, arr in w.items():
            avg = np.array([arr[nb].mean() if nb else arr[i] for i, nb in enumerate(adj)])
            w[nm] = 0.5 * arr + 0.5 * avg
    for nm, arr in w.items():                     # 平滑后回写给组
        g = ob.vertex_groups[nm]
        for i in range(n):
            if arr[i] > 1e-5:
                g.add([i], float(arr[i]), "REPLACE")
            else:
                g.remove([i])
    for v in ob.data.vertices:                    # 其余组等比缩到 1-大腿和
        ts = sum(arr[v.index] for arr in w.values())
        other = 1.0 - min(1.0, ts)
        rest = [gr for gr in v.groups if ob.vertex_groups[gr.group].name not in w]
        so = sum(gr.weight for gr in rest)
        if so > 1e-6:
            k = other / so
            for gr in rest:
                ob.vertex_groups[gr.group].add([v.index], gr.weight * k, "REPLACE")


def main() -> int:
    o = parse_kv_argv()
    out = Path(o.get("out") or (bpy.data.filepath or "skirt.blend").replace(".blend", "_skirt.blend")).resolve()
    chains_n = int(o.get("chains", 8))
    segs_n = int(o.get("segs", 3))
    lock = float(o.get("lock", 0.12))
    follow = float(o.get("follow", 0.0))   # 默认关：10%/18% 实测指标 CLEAN，但裙内衬白条会露头
    part_name = o.get("part", "cloth_long")
    arm = max((x for x in bpy.data.objects if x.type == "ARMATURE"), key=lambda a: len(a.data.bones))
    parts = [x for x in bpy.data.objects if x.type == "MESH" and x.name.split(".")[0] == part_name]
    if not parts:
        print(f"SKIRT FAIL 找不到件 {part_name}")
        return 2
    allv = np.concatenate([np.array([(x.matrix_world @ v.co)[:] for x in bpy.data.objects
                                     if x.type == "MESH" for v in x.data.vertices])])
    z0, z1 = allv[:, 2].min(), allv[:, 2].max()
    H = z1 - z0
    ob = parts[0]
    V = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices])
    z_hi, z_lo = V[:, 2].max(), V[:, 2].min()
    span = max(1e-6, z_hi - z_lo)
    pelvis = next((b for b in arm.data.bones if b.name.startswith("DEF-pelvis")), None)
    if pelvis is None:
        print("SKIRT FAIL 骨架里没有 DEF-pelvis")
        return 2

    # 每层（chains_n 个角度）每节（segs_n）三节点高度；半径取该高度上裙顶点 r 的 p90
    nodes_z = [z_hi - span * (k / segs_n) for k in range(segs_n + 1)]
    radii = []
    for k, z in enumerate(nodes_z):
        band = V[np.abs(V[:, 2] - z) < span / (segs_n * 2) + 1e-6]
        r = np.sqrt(band[:, 0] ** 2 + band[:, 1] ** 2) if len(band) else np.array([0.15])
        radii.append(float(np.percentile(r, 90)))

    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    if "SKIRT-ROOT" in eb:
        eb.remove(eb["SKIRT-ROOT"])
    root = eb.new("SKIRT-ROOT")
    root.head = (0.0, 0.0, z_hi)
    root.tail = (0.0, 0.0, z_hi + 0.05 * H)
    root.parent = eb[pelvis.name]
    root.use_deform = True     # 腰口锁的是它，必须算 deform，否则 G2 视作零权重
    for i in range(chains_n):
        a = 2 * math.pi * i / chains_n
        for s in range(segs_n):
            name = f"SKIRT-{i}-{s}"
            if name in eb:
                eb.remove(eb[name])
            b = eb.new(name)
            b.head = (radii[s] * math.cos(a), radii[s] * math.sin(a), nodes_z[s])
            b.tail = (radii[s + 1] * math.cos(a), radii[s + 1] * math.sin(a), nodes_z[s + 1])
            b.use_deform = True
            b.parent = eb["SKIRT-ROOT"] if s == 0 else eb[f"SKIRT-{i}-{s - 1}"]
            b.use_connect = s > 0
    bpy.ops.object.mode_set(mode="OBJECT")

    ob.vertex_groups.clear()
    groups = {f"SKIRT-{i}-{s}": ob.vertex_groups.new(name=f"SKIRT-{i}-{s}")
              for i in range(chains_n) for s in range(segs_n)}
    g_root = ob.vertex_groups.new(name="SKIRT-ROOT")
    g_thigh = {}
    for side, sg in (("L", 1.0), ("R", -1.0)):
        g_thigh[side] = ob.vertex_groups.new(name=f"DEF-thigh.{side}")
    inv = ob.matrix_world.inverted()
    for v in ob.data.vertices:
        w = ob.matrix_world @ v.co
        ang = math.degrees(math.atan2(w.y, w.x))
        t = (z_hi - w.z) / span
        lk = top_lock((z_hi - w.z) / span, lock)
        acc = {}
        for ci, cw in sector_weights(ang, chains_n).items():
            for si, sw in vertical_weights(t, segs_n).items():
                acc[f"SKIRT-{ci}-{si}"] = cw * sw * (1.0 - lk)
        if lk > 1e-6:
            acc["SKIRT-ROOT"] = lk
        # 轻跟随：裙前摆按侧向高斯 × 竖向门限取大腿旋转的一小部分（默认 18%）
        if follow > 0.0:
            gate = min(1.0, max(0.0, t / 0.60)) ** 1.5   # 从腰 0 连续长到下摆，避免硬台阶
            for side, sx in (("L", 0.031), ("R", -0.031)):
                dl = (w.x - sx) / (0.16 * H)
                fw = follow * gate * math.exp(-(dl * dl))
                if fw > 1e-4:
                    acc[f"DEF-thigh.{side}"] = acc.get(f"DEF-thigh.{side}", 0.0) + fw
            fsum = sum(v for k, v in acc.items() if k.startswith("DEF-thigh"))
            if fsum > 0:
                scale = max(0.40, 1.0 - min(0.5, fsum))   # 裙骨最多让出 50%
                for k in list(acc):
                    if not k.startswith("DEF-thigh"):
                        acc[k] *= scale
        tot = sum(acc.values())
        if tot <= 0:
            continue
        kept = sorted(acc.items(), key=lambda kv: -kv[1])[:4]
        # 硬上限：大腿总权重 ≤ follow（跟随不能反客为主，否则等于回到「裙跟腿」）
        tsum = sum(wt for n, wt in kept if n.startswith("DEF-thigh"))
        if tsum > follow and tsum > 0:
            cap = follow / tsum
            kept = [(n, wt * cap if n.startswith("DEF-thigh") else wt) for n, wt in kept]
        norm = sum(wt for _, wt in kept)          # 截断后重新归一，别把 12% 权重丢掉
        for name, wt in kept:
            g = (g_root if name == "SKIRT-ROOT"
                 else g_thigh[name.split(".")[-1]] if name.startswith("DEF-thigh")
                 else groups[name])
            g.add([v.index], wt / norm, "REPLACE")

    if follow > 0.0:
        smooth_thigh(ob, ("DEF-thigh.L", "DEF-thigh.R"), iters=2)
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    print(f"SKIRT chains={chains_n} segs={segs_n} bones={chains_n * segs_n + 1} verts={len(ob.data.vertices)} "
          f"z=[{z_lo:.3f},{z_hi:.3f}] radii={[round(r, 3) for r in radii]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
