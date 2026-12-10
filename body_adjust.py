# -*- coding: utf-8 -*-
"""body_adjust.py — 身材调整器：把「腿长 / 腰围 / 臀围」变成可复算的输入，先改网格再让生成器重算骨架

**为什么不在骨头上调**：腿长是比例，不是骨骼坐标。只把股骨头往上挪 30mm，
肉没动，腿看着更短——§11.46 已经踩过一次。正确的顺序是：
    ① 网格按目标比例 z-warp（腿伸长/缩短，躯干反向压缩，总身高 H 不变）
    ② 把新的髋先验交给骨架生成器（`rig_parts2.py --hip-prior L'`），骨架重新落到新锚点
    ③ 重新绑骨 → 动作层全部复算

**z-warp 定义（分段线性，H 不变）**
    z <  z_c（裆）      z' = z · L'/z_c
    z ≥  z_c           z' = L' + (z − z_c) · (1 − L')/(1 − z_c)
腿长 L = 裆高，L' = 目标腿长（占身高比例）。裆以下整体缩放、以上反向压缩，总高恒为 1。
腰/臀按周长的径向平滑缩放（20mm 锥形过渡），裙跟着走。

用法：
    $RIGCHECK_BLENDER -b -P body_adjust.py -- <in.obj|glb> <out.glb> \
        [--leg 0.500] [--waist 450] [--hip 800] [--crotch 0.476] [--render DIR]
输出：ADJUST {...} 一行 JSON（含给生成器的 `--hip-prior`）
"""
import bpy
import sys
import json
import math
import pathlib
from mathutils import Vector

AXIS = Vector((0.01, 0.0))


sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import body_metrics as BM


def landmark(o, z, idx, w=0.03):
    """角分箱围长（±50mm 切片、5° 分箱）。薄切片凸包在同一件上会 390..515 地跳，
    而调整器与验收必须是同一把尺子——这里就是唯一入口。"""
    return BM.girth(o, idx, z, half=0.05)


def gauge(o, z, idx):
    return landmark(o, z, idx)


def load(path):
    for ob in list(bpy.data.objects):
        if ob.type in ("MESH", "ARMATURE"):
            bpy.data.objects.remove(ob, do_unlink=True)
    if path.lower().endswith((".glb", ".gltf")):
        bpy.ops.import_scene.gltf(filepath=path)
        o = max([x for x in bpy.data.objects if x.type == "MESH"], key=lambda x: len(x.data.vertices))
        # 丢掉骨骼/动画，只留静态网格（比例调整在绑定前做）
        for a in list(bpy.data.actions):
            bpy.data.actions.remove(a)
        for arm in [x for x in bpy.data.objects if x.type == "ARMATURE"]:
            for m in list(o.modifiers):
                if m.type == "ARMATURE":
                    o.modifiers.remove(m)
            bpy.data.objects.remove(arm, do_unlink=True)
        # 应用姿态：取绑定姿势的几何
        o.data = o.data.copy()
    else:
        bpy.ops.wm.obj_import(filepath=path)
        o = max([x for x in bpy.data.objects if x.type == "MESH"], key=lambda x: len(x.data.vertices))
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return o


def body_mask(o):
    gi = {g.index: g.name for g in o.vertex_groups}
    bad = ("DEF-skirt", "DEF-hair", "DEF-braid")
    out = []
    for v in o.data.vertices:
        b, bw = "", -1.0
        for g in v.groups:
            if g.weight > bw:
                bw, b = g.weight, gi.get(g.group, "")
        out.append(not b.startswith(bad))
    return out


def circ(vs, z, tol=0.004):
    sel = [v for v in vs if abs(v.z - z) <= tol]
    if not sel:
        return 0.0
    return 2 * math.pi * max(math.hypot(v.x - AXIS.x, v.y - AXIS.y) for v in sel)


def radial(o, z, target_c, band=0.06, keep=None, rounds=4):
    """k 只用本体顶点（keep）量，否则量到裙腰/裙摆，缩过头（上一版 450→243 就是这么错的）；
    缩放本身施加到全件（裙跟着走）。"""
    idx = [i for i, k in enumerate(keep) if k] if keep else None
    cur = gauge(o, z, idx) if idx else circ([v.co for v in o.data.vertices], z)
    if cur <= 1e-6:
        return None
    k = target_c / cur
    total = 1.0
    for it in range(rounds):
        cur_i = landmark(o, z, idx, w=0.03)
        if not cur_i or abs(cur_i - target_c) < 0.003:
            break
        k = target_c / cur_i
        total *= k
        _stretch(o, z, k, band)
    return total


def _k_of(z, knots):
    """knots=[(z,k)] 递增；区间内余弦过渡，区间外 k=1（不碰脚踝、不碰肩）"""
    if z <= knots[0][0] - 0.03 or z >= knots[-1][0] + 0.03:
        return 1.0
    ks = [(knots[0][0] - 0.03, 1.0)] + knots + [(knots[-1][0] + 0.03, 1.0)]
    for i in range(len(ks) - 1):
        z0, k0 = ks[i]
        z1, k1 = ks[i + 1]
        if z0 <= z <= z1:
            t = 0.0 if z1 <= z0 else (z - z0) / (z1 - z0)
            return k0 + (k1 - k0) * (0.5 - 0.5 * math.cos(math.pi * t))
    return 1.0


def garment_idx(o):
    """裙/发：不参与径向缩放曲线，整件按腰口处的 k 均匀缩放 —— 否则锥形裙被上下不同倍数剪切，出现"尿布鼓包" """
    gi = {g.index: g.name for g in o.vertex_groups}
    if not gi:
        return set(), None
    sk = set()
    for v in o.data.vertices:
        b, bw = "", -1.0
        for g in v.groups:
            if g.weight > bw:
                bw, b = g.weight, gi.get(g.group, "")
        if b.startswith(("DEF-skirt", "DEF-hair", "DEF-braid")):
            sk.add(v.index)
    ztop = max((o.data.vertices[i].co.z for i in sk), default=None)
    return sk, ztop


def rprof_ang(o, ids, bin=0.01, nb=36):
    """按 (z, 角度) 分箱的最大半径：裙要按「同一方向上皮肤的半径」跟随，
    只看 z 的最大半径会在窄方向顶穿（上一版 69→79 就是这么来的）"""
    out = {}
    for i in ids:
        c = o.data.vertices[i].co
        zb = round(c.z / bin)
        a = int((math.atan2(c.y - AXIS.y, c.x - AXIS.x) + math.pi) / (2 * math.pi) * nb) % nb
        r = math.hypot(c.x - AXIS.x, c.y - AXIS.y)
        if r > out.get((zb, a), 0.0):
            out[(zb, a)] = r
    return out


def _raz(prof, z, ang, bin=0.01, nb=36):
    zb = round(z / bin)
    a = int((math.atan2(ang[1], ang[0]) + math.pi) / (2 * math.pi) * nb) % nb
    for dz in (0, 1, -1, 2, -2):
        for da in (0, 1, -1, 2, -2):
            k = (zb + dz, (a + da) % nb)
            if k in prof:
                return prof[k]
    return None


def rprof(o, ids, bin=0.01):
    """按 z 分箱的最大半径剖面，用于让裙子按「与皮肤的间隙」跟随，而不是整件乘同一个 k"""
    out = {}
    for i in ids:
        c = o.data.vertices[i].co
        b = round(c.z / bin)
        r = math.hypot(c.x - AXIS.x, c.y - AXIS.y)
        if r > out.get(b, 0.0):
            out[b] = r
    return out


def _rz(prof, z, bin=0.01):
    b = round(z / bin)
    for d in (0, 1, -1, 2, -2, 3, -3):
        if b + d in prof:
            return prof[b + d]
    return None


def radial(o, ctrl, idx, rounds=8, damp=0.8, mode="follow"):
    """ctrl = [(z_mm_target_z, target_c)]；单一连续 k(z)，迭代收敛到 ±3mm。
    两次独立 radial 会互相污染：上一版先缩腰 0.941、后放臀 ×1.305，臀的 ±60mm 锥形
    把腰又顶回 548mm（目标 500）。曲线法把顺序问题消掉。"""
    hist = []
    for it in range(rounds):
        cur = [landmark(o, z, idx, w=0.03) for z, _ in ctrl]
        err = [abs(c - t) for c, (_, t) in zip(cur, ctrl)]
        hist.append([round(c * 1000) for c in cur])
        if max(err) < 0.003:
            break
        knots = [(z, (t / c) ** damp) for (z, t), c in zip(ctrl, cur) if c]
        sk, ztop = garment_idx(o)
        body_ids = [i for i in range(len(o.data.vertices)) if i not in sk]
        pb2 = rprof_ang(o, body_ids)
        ps = rprof(o, list(sk))
        k_gar = _k_of(ztop, knots) if ztop else 1.0
        for i, v in enumerate(o.data.vertices):
            if i in sk:
                if mode == "rigid":
                    f = k_gar
                else:
                    # 跟随：皮肤半径 r 变成 f*r，位移量 (f-1)*r 原样加到裙上 → 间隙不变，裙不被剪切
                    fb = _k_of(v.co.z, knots)
                    rs = _rz(ps, v.co.z)
                    rb = _raz(pb2, v.co.z, (v.co.x - AXIS.x, v.co.y - AXIS.y))
                    f = (rs + (fb - 1.0) * rb) / rs if (rb and rs) else fb
            else:
                f = _k_of(v.co.z, knots)
            if f == 1.0:
                continue
            v.co.x = AXIS.x + (v.co.x - AXIS.x) * f
            v.co.y = AXIS.y + (v.co.y - AXIS.y) * f
        o.data.update()
    return hist


def resolve_skirt(o, gap=0.0035, rounds=3):
    """裙跟随的最后一步：按射线把每个裙顶点推到「本体表面 + gap」之外。
    前两版按 k 曲线推（整体 ×k / 按方向 ×k）都只保证"平均位移对"，
    窄方向仍会顶进躯干（69→249、69→79、69→96）。这里直接判几何：从轴心朝该顶点打射线，
    命中本体表面就把顶点放到命中半径 + gap。穿模不是统计问题，是几何问题。"""
    from mathutils import Vector as V
    from mathutils.bvhtree import BVHTree
    gi = {g.index: g.name for g in o.vertex_groups}
    if not gi:
        return 0
    dom = []
    for v in o.data.vertices:
        b, bw = "", -1.0
        for gg in v.groups:
            if gg.weight > bw:
                bw, b = gg.weight, gi.get(gg.group, "")
        dom.append(b)
    body = [not b.startswith(("DEF-skirt", "DEF-hair", "DEF-braid")) for b in dom]
    skirt = [b.startswith("DEF-skirt") for b in dom]
    vs = [(o.matrix_world @ v.co) for v in o.data.vertices]
    polys = [[i for i in p.vertices] for p in o.data.polygons
             if all(body[i] for i in p.vertices)]
    bvh = BVHTree.FromPolygons([tuple(v) for v in vs], polys, all_triangles=False)
    moved = 0
    for _ in range(rounds):
        hit_any = 0
        for i, v in enumerate(o.data.vertices):
            if not skirt[i]:
                continue
            c = o.matrix_world @ v.co
            d = V((c.x - AXIS.x, c.y - AXIS.y, 0.0))
            r = d.length
            if r < 1e-5:
                continue
            d = d / r
            loc, nor, idx_, dist = bvh.ray_cast(V((AXIS.x, AXIS.y, c.z)), d, 1.0)
            if loc is None:
                continue
            need = dist + gap
            if r < need:
                k = need / r
                v.co.x = AXIS.x + (v.co.x - AXIS.x) * k
                v.co.y = AXIS.y + (v.co.y - AXIS.y) * k
                moved += 1
                hit_any += 1
        o.data.update()
        if not hit_any:
            break
    return moved


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    src, out = argv[0], argv[1]
    g = lambda k, d=None: (argv[argv.index("--" + k) + 1] if "--" + k in argv else d)
    leg_t = float(g("leg", 0.476))
    waist_t = float(g("waist", 0)) / 1000.0
    hip_t = float(g("hip", 0)) / 1000.0
    crotch = float(g("crotch", 0.476))
    rdir = g("render")

    o = load(src)
    keep = body_mask(o)
    vs = [o.matrix_world @ v.co for v in o.data.vertices]
    z0 = min(v.z for v in vs)
    z1 = max(v.z for v in vs)
    H = z1 - z0
    print("IN z0=%.3f z1=%.3f H=%.3f 裆=%.3f 腿长=%.1f%%H" % (z0, z1, H, crotch, crotch / H * 100))
    bi = [i for i, k in enumerate(keep) if k]
    waist_z0 = float(g("waist-z", 0.580))
    hip_z0 = float(g("hip-z", 0.520))
    w0 = landmark(o, waist_z0, bi)
    h0 = landmark(o, hip_z0, bi)
    print("BEFORE 腰=%.0fmm(%.3f) 臀=%.0fmm(%.3f) [本体+角分箱围长 ±50mm]" % (
        w0 * 1000, waist_z0, h0 * 1000, hip_z0))

    # ① z-warp：腿长 L→L'，躯干反向压缩，H 不变
    L0 = (crotch - z0) / H
    if abs(leg_t - L0) > 1e-4:
        for v in o.data.vertices:
            z = v.co.z
            if z < crotch:
                v.co.z = z0 + (z - z0) * (leg_t * H) / max(1e-6, crotch - z0)
            else:
                v.co.z = z0 + leg_t * H + (z - crotch) * (H - leg_t * H) / max(1e-6, z1 - crotch)
        o.data.update()
        print("WARP 腿长 %.1f%% → %.1f%%H（躯干反向压缩 %.1f%%）" % (
            L0 * 100, leg_t * 100, (1 - (1 - leg_t) / (1 - L0)) * 100))

    vs2 = [o.matrix_world @ v.co for v in o.data.vertices]
    # ② 腰/臀：新比例下的量点按同一 z 比例换算
    kz = leg_t / max(1e-6, L0)
    hip_z0 = float(g("hip-z", 0.520))
    waist_z0 = float(g("waist-z", 0.580))
    wz = crotch * kz + (waist_z0 - crotch) * ((H - leg_t * H) / max(1e-6, z1 - crotch))
    hz = crotch * kz + (hip_z0 - crotch) * ((H - leg_t * H) / max(1e-6, z1 - crotch))
    ctrl = []
    if hip_t:
        ctrl.append((hz, hip_t))
        print("HIP   z=%.3f 目标 %.0fmm" % (hz, hip_t * 1000))
    if waist_t:
        ctrl.append((wz, waist_t))
        print("WAIST z=%.3f 目标 %.0fmm" % (wz, waist_t * 1000))
    if ctrl:
        ctrl.sort()
        hist = radial(o, ctrl, bi)
        print("CLOSURE " + " -> ".join(str(h) for h in hist) + " (mm, 逐轮实测)")

    vs3 = [o.matrix_world @ v.co for v in o.data.vertices]
    w1 = landmark(o, wz, bi)
    h1 = landmark(o, hz, bi)
    print("AFTER 腰=%.0fmm(z=%.3f) 臀=%.0fmm(z=%.3f) 腿长=%.1f%%H H=%.3f" % (
        w1 * 1000, wz, h1 * 1000, hz, leg_t * 100, max(v.z for v in vs3) - min(v.z for v in vs3)))
    print("ADJUST " + json.dumps({"leg": round(leg_t, 3), "hip_prior": round(leg_t, 3),
                                  "waist_z": round(wz, 3), "hip_z": round(hz, 3),
                                  "waist_mm": round(w1 * 1000), "hip_mm": round(h1 * 1000),
                                  "waist_before": round(w0 * 1000), "hip_before": round(h0 * 1000),
                                  "src": src}, ensure_ascii=False))

    if ctrl:
        mv = resolve_skirt(o)
        print("SKIRT_RESOLVE 推出裙顶点 %d 个（gap 3.5mm）" % mv)

    # 导出
    for ob in [x for x in bpy.context.scene.objects if x.type == "MESH" and x != o]:
        bpy.data.objects.remove(ob, do_unlink=True)
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", use_selection=True,
                              export_yup=True, export_animations=False, export_skins=False)
    print("SAVED", out)

    if rdir:
        pathlib.Path(rdir).mkdir(parents=True, exist_ok=True)
        cd = bpy.data.cameras.new("C")
        cam = bpy.data.objects.new("C", cd)
        bpy.context.scene.collection.objects.link(cam)
        bpy.context.scene.camera = cam
        cd.type = "ORTHO"
        cd.ortho_scale = 1.15
        cam.location = (2.6, 0, 0.5)
        cam.rotation_euler = (math.radians(90), 0, math.radians(90))
        sc = bpy.context.scene
        sc.render.engine = "BLENDER_WORKBENCH"
        sc.render.resolution_x = 520
        sc.render.resolution_y = 900
        sc.render.filepath = str(pathlib.Path(rdir) / "adjusted_front.png")
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
