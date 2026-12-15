# -*- coding: utf-8 -*-
"""bake_probe.py — T23：烘焙口径实测（AO 烘出来的贴图上，翻面到底留不留痕）

## 为什么必须单独烘

可见性、着色、法线夹角都只说明「几何/着色层面」，但贴图是**用射线烘出来的**：
AO / 法线 / 曲率都靠从表面打射线。内层朝向与同壳相反，射线可能穿到身体里，
在贴图上留下比几何上更明显的痕迹。这一条只能真烘才回答得了。

## 口径纪律（不这么做就不成立）

1. **UV 必须同构**：先给 A 做 Smart UV（诊断用，不是资产 UV），再把 A 的逐 loop UV
   原样贴到 B（同顶点序、只翻绕序）。否则两个 UV 岛布局不同，像素差没有意义。
2. **采样必须同参**：同一 engine / samples / margin / AO 距离 / 种子。
3. **掩膜用 EMIT 烘**，不用自己写的栅格化：亚像素三角会被整数截断吞掉
   （实测自写栅格化只剩真面积的 1/15，会把结论做小）。

## 用法

    blender -b --factory-startup -P _rigcheck/bake_probe.py -- \
        --src v4.obj --flip v4_flip.obj --outdir D --tag v4bk [--res 512] [--samples 16]

输出：`{tag}_ao_A.png` / `{tag}_ao_B.png` / `{tag}_ao_diff.png` / `{tag}_flip_mask.png` /
`{tag}_bake.json`
"""
import json
import os
import sys

import bpy
import numpy as np

MARGIN = ["0.001"]
AO_DIST_OK = [None]   # AO 距离是否真的设进去了（不静默吞异常）   # 0.02 会把整张 UV 压进 0.8% 面积里（岛间留白吃掉了画布），烘出来等于没分辨率


def _argv():
    a = sys.argv
    return a[a.index("--") + 1:] if "--" in a else []


def _kv(argv):
    out, i = {}, 0
    while i < len(argv):
        if argv[i].startswith("--"):
            k = argv[i][2:]
            if "=" in k:
                k, v = k.split("=", 1)
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                v = argv[i + 1]
                i += 1
            else:
                v = "1"
            out[k.replace("-", "_")] = v
        i += 1
    return out


def load_obj(path, zup=True):
    vs, fs = [], []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                vs.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                fs.append([int(t.split("/")[0]) - 1 for t in line.split()[1:]])
    if zup:
        vs = [(x, -z, y) for (x, y, z) in vs]
    return vs, fs


def build(name, V, F, uv=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata(V, [], [tuple(f) for f in F])
    me.validate()
    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    lay = me.uv_layers.new(name="UVMap")
    if uv is not None:
        for i, val in enumerate(uv):
            lay.data[i].uv = val
    me.update()
    return ob, me


def smart_uv(ob):
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=float(MARGIN[0]), area_weight=0.0)
    bpy.ops.object.mode_set(mode="OBJECT")
    lay = ob.data.uv_layers.active
    return [(d.uv[0], d.uv[1]) for d in lay.data]


def _bake_to(ob, img, samples, sc_engine, path):
    """烘进调用方已经挂在材质节点上的那张图（自己新建一张读不到结果——上一版就栽在这）。"""
    sc = bpy.context.scene
    if sc.world is None:  # AO 烘焙类型的 reach 读 World；缺对象会被静默跳过
        sc.world = bpy.data.worlds.new("ao_probe_world")
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 1 if sc_engine == "EMIT" else samples
    sc.cycles.seed = 0
    sc.render.bake.margin = 4
    sc.render.bake.use_clear = True
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.bake(type=sc_engine)
    res = img.size[0]
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    px = np.array(img.pixels[:], dtype=np.float32).reshape(res, res, 4)
    return px[..., 0]


def bake_ao(ob, res, samples, dist, path):
    """AO 距离走 AO 节点（显式且不依赖 World；更正：`world.light_settings.distance` 并非无效，
    早前 md5 相同是因为 `use_empty=True` 后 `scene.world is None`、赋值被静默跳过）。"""
    me = ob.data
    me.materials.clear()
    mat = bpy.data.materials.new("bake")
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    ao_node = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao_node.inputs["Distance"].default_value = dist
    ao_node.samples = max(1, min(16, samples))
    tex = nt.nodes.new("ShaderNodeTexImage")
    img = bpy.data.images.new("slot", res, res, alpha=False, float_buffer=False)
    tex.image = img
    nt.links.new(ao_node.outputs["AO"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    me.materials.append(mat)
    nt.nodes.active = tex
    AO_DIST_OK[0] = True
    return _bake_to(ob, img, samples, "EMIT", path)


def bake_emit_mask(ob, flipped, res, path):
    """EMIT 烘「被翻面片 = 白、其余 = 黑」，用 Blender 自己的光栅器。"""
    me = ob.data
    me.materials.clear()

    def emissive(val):
        m = bpy.data.materials.new("e%s" % val)
        m.use_nodes = True
        nt = m.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        em = nt.nodes.new("ShaderNodeEmission")
        em.inputs["Color"].default_value = (val, val, val, 1.0)
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
        return m

    m_black, m_white = emissive(0.0), emissive(1.0)
    me.materials.append(m_black)      # 0
    me.materials.append(m_white)      # 1
    fs = set(flipped)
    for i, poly in enumerate(me.polygons):
        poly.material_index = 1 if i in fs else 0
    tex = m_white.node_tree.nodes.new("ShaderNodeTexImage")
    img = bpy.data.images.new("mask", res, res, alpha=False, float_buffer=False)
    tex.image = img
    m_white.node_tree.nodes.active = tex
    return _bake_to(ob, img, 1, "EMIT", path) > 0.5


def save_png(arr, path, res):
    img = bpy.data.images.new("out", res, res, alpha=False, float_buffer=False)
    px = np.zeros((res, res, 4), dtype=np.float32)
    for c in range(3):
        px[..., c] = arr
    px[..., 3] = 1.0
    img.pixels = px.ravel().tolist()
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()


def main():
    kv = _kv(_argv())
    src, flip = kv.get("src"), kv.get("flip")
    outdir, tag = kv.get("outdir"), kv.get("tag", "bk")
    res = int(kv.get("res", 512))
    samples = int(kv.get("samples", 16))
    dist = float(kv.get("dist_m", 0.03))
    MARGIN[0] = kv.get("margin", "0.001")
    if not (src and flip and outdir):
        print("bake_probe: 需要 --src --flip --outdir")
        return 2
    os.makedirs(outdir, exist_ok=True)

    V, F = load_obj(src)
    Vf, Ff = load_obj(flip)
    flipped = [i for i in range(min(len(F), len(Ff))) if F[i] != Ff[i]]
    print("BK 面 %d | 绕序不同 %d 面 | %d² | samples %d | AO 距离 %.0f mm"
          % (len(F), len(flipped), res, samples, dist * 1000))

    # A：建体 → Smart UV → 烘 AO → 立刻量 UV 面积（场景一清空，obA 就失效）
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obA, meA = build("A", V, F)
    uv = smart_uv(obA)
    aoA = bake_ao(obA, res, samples, dist, os.path.join(outdir, "%s_ao_A.png" % tag))
    print("BK A 烘完")

    laydata = obA.data.uv_layers.active.data
    polys = obA.data.polygons

    def uv_area(fi):
        pts = [laydata[i].uv for i in polys[fi].loop_indices]
        a = 0.0
        for k in range(1, len(pts) - 1):
            p0, p1, p2 = pts[0], pts[k], pts[k + 1]
            a += abs((p1[0] - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (p1[1] - p0[1])) * 0.5
        return a

    a_all = sum(uv_area(i) for i in range(len(F)))
    a_flip = sum(uv_area(i) for i in flipped)
    tiny = sum(1 for i in flipped if uv_area(i) < 1e-6)

    # B：同 UV、只翻绕序 → 烘 AO
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obB, meB = build("B", V, Ff, uv=uv)
    aoB = bake_ao(obB, res, samples, dist, os.path.join(outdir, "%s_ao_B.png" % tag))
    print("BK B 烘完")

    # M：同 UV，被翻面片刷白 → 烘 EMIT 掩膜
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obM, meM = build("M", V, Ff, uv=uv)
    mask = bake_emit_mask(obM, flipped, res, os.path.join(outdir, "%s_flip_mask.png" % tag))
    print("BK 掩膜烘完 %.3f%%" % (100 * mask.mean()))

    d = np.abs(aoA - aoB)
    ins = d[mask] if mask.any() else np.array([0.0], dtype=np.float32)
    out = d[~mask] if (~mask).any() else np.array([0.0], dtype=np.float32)
    res_d = {
        "src": os.path.abspath(src), "flip": os.path.abspath(flip),
        "contract": "T23/bake-ao/2026-12-15",
        "res": res, "samples": samples, "ao_dist_mm": dist * 1000,
        "flipped_faces": len(flipped),
        "uv": "smart_project(诊断用，不是资产 UV；同构应用到 A/B/M 三体)",
        "uv_margin": float(MARGIN[0]), "uv_atlas_fill": round(a_all, 4),
        "mask_px": int(mask.sum()), "mask_ratio": round(float(mask.mean()), 4),
        "uv_area_flipped_ratio": round(a_flip / a_all, 5) if a_all else None,
        "flipped_faces_tiny_uv": tiny,
        "aoA_mean": round(float(aoA.mean()), 4), "aoB_mean": round(float(aoB.mean()), 4),
        "diff_all_mean": round(float(d.mean()), 5),
        "ao_in_mask_A": round(float(aoA[mask].mean()), 4) if mask.any() else None,
        "ao_in_mask_B": round(float(aoB[mask].mean()), 4) if mask.any() else None,
        "ao_out_mask_A": round(float(aoA[~mask].mean()), 4) if (~mask).any() else None,
        "diff_flipped_mean": round(float(np.mean(ins)), 5),
        "diff_flipped_p95": round(float(np.percentile(ins, 95)), 5),
        "diff_flipped_max": round(float(ins.max()), 5),
        "diff_other_mean": round(float(np.mean(out)), 5),
        "flipped_px_gt002": round(float((ins > 0.02).mean()), 4),
        "flipped_px_gt005": round(float((ins > 0.05).mean()), 4),
    }
    with open(os.path.join(outdir, "%s_bake.json" % tag), "w", encoding="utf-8") as f:
        json.dump(res_d, f, ensure_ascii=False, indent=1)

    save_png(d / max(1e-6, float(d.max())), os.path.join(outdir, "%s_ao_diff.png" % tag), res)
    print("BK UV 填充率 %.1f%%（1.0 才算铺满画布）" % (100 * a_all))
    print("BK 掩膜 %.2f%% 像素 | UV 面积占比 %.2f%% | 翻面区 |ΔAO| 均值 %.4f / p95 %.4f / max %.4f"
          % (100 * res_d["mask_ratio"], 100 * (res_d["uv_area_flipped_ratio"] or 0),
             res_d["diff_flipped_mean"], res_d["diff_flipped_p95"], res_d["diff_flipped_max"]))
    print("BK 翻面区 AO 原样 %.3f → 翻后 %.3f（区外原样 %.3f）"
          % (res_d["ao_in_mask_A"] or 0, res_d["ao_in_mask_B"] or 0, res_d["ao_out_mask_A"] or 0))
    print("BK 非翻面区均值 %.5f | 翻面区 >0.02 的像素占 %.1f%%"
          % (res_d["diff_other_mean"], 100 * res_d["flipped_px_gt002"]))
    print("BK → %s" % outdir)
    return 0


if __name__ == "__main__":
    sys.exit(main())