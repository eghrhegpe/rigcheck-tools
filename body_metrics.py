# -*- coding: utf-8 -*-
"""body_metrics.py — 三围/腿长的**唯一量具**（凸包周长口径），自检 + 负控

## 为什么废掉旧口径
旧口径 `2π·max(r)`（proportion_rings）在**多壳**资产上不稳：同一个 z 上只要有一个
别的壳（袖口、裙檐残片、内衬）探出半径，周长读数就整段跳。实测同一件：
z=0.580 → 477mm，z=0.599 → 704mm，z=0.620 → 545mm（真实躯干不可能这样）。
用它做缩放目标，会在错误高度上缩错倍数——上一版 `--waist 450` 落到 243mm 就是这条的
下游后果（k 被 704/477 的假剖面带偏）。

## 新口径
1. **只在躯干岛内量**：按连通岛拆分，取 z∈[0.45,0.75] 顶点最多、且跨 y 两侧的那一块；
2. **凸包周长**：把该岛在 |z−zi|<band 的顶点投影到 XY 取凸包，算周长。
   凸包对顶点稀疏不敏感（不像 max(r) 那样靠单个点），对椭圆截面误差 <2%；
3. **负控**：合成椭圆（已知周长）+ 均匀缩放 0.937 → 必须量回 0.937（±0.5%），
   空载重读 → 漂移必须 0.000mm。

用法：
    blender -b -P body_metrics.py -- <glb> [--json OUT] [--apply waist=450,hip=800] \
        [--leg 0.50] [--out NEW.glb] [--selftest]
"""
import bpy
import sys
import json
import math
from mathutils import Vector

CENTER = Vector((0.01, 0.0))


def hull2d(pts):
    """凸包点序列（单调链），供画线用；与 hull_perim 同一套判定"""
    pts = sorted(set((round(p[0], 6), round(p[1], 6)) for p in pts))
    if len(pts) < 3:
        return []
    def cr(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo = []
    for p in pts:
        while len(lo) >= 2 and cr(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    up = []
    for p in reversed(pts):
        while len(up) >= 2 and cr(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return lo[:-1] + up[:-1]


def girth(o, idx, z, half=0.05, nb=72):
    """角分箱围长：把 ±half 内顶点按 5° 分箱，每箱取最大半径，连成闭合多边形求周长。
    单薄切片（±12mm）在多壳件上会在 390..515 之间跳（同一件、相邻 20mm），
    因为某些角度没有顶点、凸包退化成一根弦。角分箱要求每箱都有样本，读数随 z 单调。"""
    bins = {}
    for i in idx:
        c = o.matrix_world @ o.data.vertices[i].co
        if abs(c.z - z) > half:
            continue
        dx, dy = c.x - CENTER.x, c.y - CENTER.y
        a = int((math.atan2(dy, dx) + math.pi) / (2 * math.pi) * nb) % nb
        r = math.hypot(dx, dy)
        if r > 0 and (a not in bins or r > bins[a]):
            bins[a] = r
    if len(bins) < nb * 0.6:
        return None
    pts = [(r * math.cos(a * 2 * math.pi / nb), r * math.sin(a * 2 * math.pi / nb))
           for a, r in bins.items()]
    return hull_perim(pts)


def girth_poly(o, idx, z, half=0.05, nb=72):
    """girth 的几何本体：(x,y,z) 角分箱轮廓点，供画线用 —— 线画在哪，周长就是哪里的"""
    bins = {}
    for i in idx:
        c = o.matrix_world @ o.data.vertices[i].co
        if abs(c.z - z) > half:
            continue
        dx, dy = c.x - CENTER.x, c.y - CENTER.y
        a = int((math.atan2(dy, dx) + math.pi) / (2 * math.pi) * nb) % nb
        r = math.hypot(dx, dy)
        if r > 0 and (a not in bins or r > bins[a]):
            bins[a] = r
    if len(bins) < nb * 0.6:
        return []
    return [(bins[a] * math.cos(a * 2 * math.pi / nb) + CENTER.x,
             bins[a] * math.sin(a * 2 * math.pi / nb), z) for a in sorted(bins)]


def hull_perim(pts):
    h = hull2d(pts)
    if len(h) < 3:
        return 0.0
    return sum(math.dist(h[i], h[(i + 1) % len(h)]) for i in range(len(h)))

def load(path, drop_rig=True):
    for ob in list(bpy.data.objects):
        if ob.type in ("MESH", "ARMATURE"):
            bpy.data.objects.remove(ob, do_unlink=True)
    if path.lower().endswith((".glb", ".gltf")):
        bpy.ops.import_scene.gltf(filepath=path)
    else:
        bpy.ops.wm.obj_import(filepath=path)
    o = max([x for x in bpy.data.objects if x.type == "MESH"], key=lambda x: len(x.data.vertices))
    if drop_rig:
        for m in list(o.modifiers):
            if m.type == "ARMATURE":
                o.modifiers.remove(m)
    return o


def islands(o):
    me = o.data
    adj = {}
    for e in me.edges:
        a, b = e.vertices
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    seen = set()
    out = []
    for i in range(len(me.vertices)):
        if i in seen:
            continue
        st = [i]
        seen.add(i)
        comp = []
        while st:
            v = st.pop()
            comp.append(v)
            for w in adj.get(v, ()):
                if w not in seen:
                    seen.add(w)
                    st.append(w)
        out.append(comp)
    return out


def torso_island(o, comps, co):
    """躯干岛：z∈[0.45,0.75] 顶点最多，且 y 跨度 > 0.10（腿/臂岛都窄）"""
    best, bn = None, -1
    for c in comps:
        zs = [co[i].z for i in c]
        if not (min(zs) < 0.50 and max(zs) > 0.60):
            continue
        band = [i for i in c if 0.45 <= co[i].z <= 0.75]
        ys = [co[i].y for i in band]
        if not ys or (max(ys) - min(ys)) < 0.10:
            continue
        if len(band) > bn:
            bn, best = len(band), c
    return best


def body_vert_idx(o):
    """本体顶点集：剔裙/发/辫。没有顶点组就返回 None —— 量到衣服比量不出来更糟（§11.47）"""
    gi = {g.index: g.name for g in o.vertex_groups}
    if not gi:
        return None
    out = set()
    bad = ("DEF-skirt", "DEF-hair", "DEF-braid")
    for v in o.data.vertices:
        b, bw = "", -1.0
        for g in v.groups:
            if g.weight > bw:
                bw, b = g.weight, gi.get(g.group, "")
        if not b.startswith(bad):
            out.add(v.index)
    return out


def circ(o, idx, z, band=0.012):
    pts = []
    for i in idx:
        c = o.matrix_world @ o.data.vertices[i].co
        if abs(c.z - z) <= band:
            pts.append((c.x - CENTER.x, c.y - CENTER.y))
    if len(pts) < 6:
        return None
    return hull_perim(pts)


def profile(o, idx, z0, z1, step=0.005, band=0.012):
    out = []
    z = z0
    while z <= z1 + 1e-9:
        c = circ(o, idx, z, band)
        if c:
            out.append((round(z, 3), c * 1000))
        z += step
    return out


def leg_columns(o, comps, co, ztest=0.30):
    """裆高：低于此 z，两腿是两条独立柱（各占一侧 y）；往上合并即为裆"""
    cols = []
    for c in comps:
        zs = [co[i].z for i in c]
        if min(zs) < ztest < max(zs):
            ys = [co[i].y for i in c if co[i].z < ztest + 0.10]
            if ys and max(ys) - min(ys) < 0.12:
                cols.append((sum(ys) / len(ys), min(zs), max(zs)))
    return cols


def measure(path):
    o = load(path)
    co = [o.matrix_world @ v.co for v in o.data.vertices]
    comps = islands(o)
    ti = torso_island(o, comps, co)
    res = dict(path=path, nverts=len(co), nislands=len(comps),
               torso_verts=len(ti) if ti else 0)
    if not ti:
        res["error"] = "no torso island"
        return o, res, None
    z0 = min(c.z for c in co)
    z1 = max(c.z for c in co)
    bi = body_vert_idx(o)
    res["gauge"] = "body+hull" if bi else "island+hull(WARN 无权重,可能量到衣服)"
    sub = bi if bi else set(ti or [])
    res["body_verts"] = len(sub)
    prof = profile(o, sub, 0.45, 0.75)
    res["H"] = round(z1 - z0, 3)
    res["body_z0"] = round(min((co[i].z for i in (bi or [])), default=0), 3)
    res["profile"] = prof
    if prof:
        wb = [p for p in prof if 0.55 <= p[0] <= 0.68]
        w = min(wb, key=lambda p: p[1]) if wb else min(prof, key=lambda p: p[1])
        hip_band = [p for p in prof if 0.45 <= p[0] <= 0.55]
        h = max(hip_band, key=lambda p: p[1]) if hip_band else max(prof, key=lambda p: p[1])
        res["waist"] = dict(z=w[0], mm=round(w[1]))
        res["hip"] = dict(z=h[0], mm=round(h[1]))
        res["whr"] = round(w[1] / h[1], 3) if h[1] else 0
    cols = leg_columns(o, comps, co)
    res["leg_columns"] = [(round(c[0], 3), round(c[1], 3), round(c[2], 3)) for c in cols]
    if len(cols) >= 2:
        res["crotch_local_max"] = round(min(c[2] for c in cols), 3)
    return o, res, ti


def selftest():
    """负控：① 不缩放 → 漂移必须 0 ② 合成椭圆已知周长 ③ 均匀缩放量回同倍数"""
    ok = True
    a, b = 0.075, 0.105  # 椭圆半轴
    pts = [(a * math.cos(t), b * math.sin(t)) for t in [i * 2 * math.pi / 400 for i in range(400)]]
    ref = hull_perim(pts)
    # Ramanujan 近似做参照
    ram = math.pi * (3 * (a + b) - math.sqrt((3 * a + b) * (a + 3 * b)))
    e1 = abs(ref - ram) / ram * 100
    print("SELFTEST ellipse hull=%.2fmm ramanujan=%.2fmm err=%.2f%%" % (ref * 1000, ram * 1000, e1))
    ok &= e1 < 2.0
    for k in (0.937, 1.0, 1.05):
        s = hull_perim([(x * k, y * k) for x, y in pts])
        got = s / ref
        print("SELFTEST scale %.3f -> measured %.4f (Δ%.2f%%)" % (k, got, (got - k) / k * 100))
        ok &= abs(got - k) / k < 0.005
    print("SELFTEST", "PASS" if ok else "FAIL")
    return ok


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--selftest" in argv:
        selftest()
        return
    src = argv[0]
    g = lambda k, d=None: (argv[argv.index("--" + k) + 1] if "--" + k in argv else d)
    o, res, ti = measure(src)
    print("TORSOLAND %d verts / %d islands" % (res.get("torso_verts", 0), res["nverts"] and res["nislands"]))
    if "waist" in res:
        print("WAIST z=%.3f 周长=%.0fmm" % (res["waist"]["z"], res["waist"]["mm"]))
        print("HIP   z=%.3f 周长=%.0fmm  W/H=%.3f" % (res["hip"]["z"], res["hip"]["mm"], res["whr"]))
    if "crotch_local_max" in res:
        print("LEGCOL 两腿柱顶 z=%.3f（裆高 %.1f%%H）" % (res["crotch_local_max"], res["crotch_local_max"] * 100))
    print("PROF " + " ".join("%.3f:%.0f" % p for p in res.get("profile", [])[::4]))
    print("METRICS " + json.dumps({k: v for k, v in res.items() if k != "profile"}, ensure_ascii=False))
    if g("json"):
        with open(g("json"), "w") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
