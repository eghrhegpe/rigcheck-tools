# -*- coding: utf-8 -*-
"""ao_face_sample.py — AO 条件扫描：换 AO 距离 / 换面组，判据会不会翻

## 为什么要这个

`bake_probe` 只回答了「这一组 582 面，在 30 mm 半径下」这一条件。但「AO 亮 = 朝外」这句话
本身带条件：AO 半径短 → 只看局部贴合，半径长 → 看整具身体的包夹。同一批面在 5 mm 下可能
是亮的，在 500 mm 下可能黑——真要翻转，得先知道在哪儿翻。

## 做法（逐面采样，不依赖栅格化）

UV 展开一次，之后每个条件只换 AO 距离重烘，**逐面在 UV 三角形内取 3 个内点**采 AO 值。
不去栅格化整张图，就不会再踩「亚像素三角被整数截断」那个坑。

## 用法

    blender -b --factory-startup -P _rigcheck/ao_face_sample.py -- \
        --src v4.obj --groups groups.json --outdir D --tag v4ao \
        [--dists 5,30,120,500] [--res 512] [--samples 8] [--flip flip.obj]

`groups.json` 形如 `{"class_I": [..faces..], "block0": [..], ...}`（1-based 还是 0-based 看输入：
本工具一律按 **0-based 面序号**，与 OBJ 里的出现顺序一致）。
`--flip` 给翻好绕序的副本时，额外烘一组「翻面后」的数值做对照。
"""
import json
import os
import sys

import bpy
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)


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
    return ob


def smart_uv(ob, margin=0.001):
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=margin, area_weight=0.0)
    bpy.ops.object.mode_set(mode="OBJECT")
    ld = ob.data.uv_layers.active.data
    return [(d.uv[0], d.uv[1]) for d in ld]


def bake_ao(ob, res, samples, dist, path):
    """AO 距离走 AO 节点的 Distance 输入（显式、可审计、不依赖 World 是否存在）。

    踩过的坑（已更正）：早前以为 `scene.world.light_settings.distance` 对 Cycles 烘焙
    「完全无效」，理由是 5 mm 与 500 mm 的 PNG md5 逐位相同。真因是
    `read_factory_settings(use_empty=True)` 之后 `scene.world is None`，
    `getattr(None, "light_settings", ...)` 把赋值整句跳过、`except: pass` 又吞掉异常。
    补上 World 之后 5 mm 与 500 mm 结果明显不同（md5 4fd59ae96b vs 562009cfcb）。
    两条路径（AO 烘焙类型 vs AO 节点→EMIT）在同一 30 mm 下**不等价**（相关 0.876、
    p95 差 0.388），本工具统一走节点路径，勿混用两套读数。
    """
    me = ob.data
    me.materials.clear()
    m = bpy.data.materials.new("ao")
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    ao_node = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao_node.inputs["Distance"].default_value = dist
    ao_node.samples = max(1, min(16, samples))
    ao_node.inside = False
    ao_node.only_local = False
    tex = nt.nodes.new("ShaderNodeTexImage")
    img = bpy.data.images.new("ao", res, res, alpha=False, float_buffer=False)
    tex.image = img
    nt.links.new(ao_node.outputs["AO"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    me.materials.append(m)
    nt.nodes.active = tex

    sc = bpy.context.scene
    if sc.world is None:  # AO 烘焙类型的 reach 读 World；缺对象会被静默跳过
        sc.world = bpy.data.worlds.new("ao_probe_world")
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 1          # AO 节点自己做 hemisphere 采样，不用再叠一遍路径采样
    sc.cycles.seed = 0
    sc.render.bake.margin = 0
    sc.render.bake.use_clear = True
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.bake(type="EMIT")
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    return np.array(img.pixels[:], dtype=np.float32).reshape(res, res, 4)[..., 0]


def face_uvs(uv, F):
    """逐面 UV 三角形列表（按面自己的 loop 顺序，扇形三角化）。"""
    out, base = [], 0
    for f in F:
        pts = uv[base:base + len(f)]
        tris = [(pts[0], pts[k], pts[k + 1]) for k in range(1, len(f) - 1)]
        out.append(tris)
        base += len(f)
    return out


def sample_faces(ao, tris_list, F, res):
    """逐面在 UV 三角形内取 3 个内点（重心 1/3 与两个偏置）采 AO，返回逐面均值。"""
    vals = []
    for tris, f in zip(tris_list, F):
        if not tris:
            vals.append(None)
            continue
        s, n = 0.0, 0
        for (p0, p1, p2) in tris:
            for (w0, w1, w2) in ((1 / 3, 1 / 3, 1 / 3), (0.6, 0.2, 0.2), (0.2, 0.2, 0.6)):
                u = w0 * p0[0] + w1 * p1[0] + w2 * p2[0]
                v = w0 * p0[1] + w1 * p1[1] + w2 * p2[1]
                x = int(min(res - 1, max(0, u * res)))
                y = int(min(res - 1, max(0, v * res)))
                s += float(ao[y, x])
                n += 1
        vals.append(s / n if n else None)
    return vals


def stat(vals, idx):
    v = [vals[i] for i in idx if 0 <= i < len(vals) and vals[i] is not None]
    if not v:
        return {"faces": 0}
    v.sort()
    n = len(v)
    return {"faces": n, "mean": round(sum(v) / n, 4), "p10": round(v[int(n * 0.1)], 4),
            "p50": round(v[n // 2], 4), "p90": round(v[int(n * 0.9)], 4),
            "frac_gt_0.3": round(sum(1 for x in v if x > 0.3) / n, 3),
            "frac_lt_0.1": round(sum(1 for x in v if x < 0.1) / n, 3)}


def main():
    kv = _kv(_argv())
    src, outdir = kv.get("src"), kv.get("outdir")
    tag = kv.get("tag", "ao")
    groups_path = kv.get("groups")
    dists = [float(x) / 1000.0 for x in kv.get("dists", "5,30,120,500").split(",")]
    res = int(kv.get("res", 512))
    samples = int(kv.get("samples", 8))
    flip = kv.get("flip")
    if not (src and outdir and groups_path):
        print("ao_face_sample: 需要 --src --groups --outdir")
        return 2
    os.makedirs(outdir, exist_ok=True)

    groups = json.load(open(groups_path, encoding="utf-8"))
    V, F = load_obj(src)
    Vf, Ff = (load_obj(flip) if flip else (None, None))

    # UV 只展开一次，所有条件共用（换条件不换 UV，读数才可比）
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obA = build("A", V, F)
    uv = smart_uv(obA)
    tris = face_uvs(uv, F)

    out = {"src": os.path.abspath(src), "contract": "ao-condition-sweep/2026-12-15",
           "res": res, "samples": samples, "dists_mm": [d * 1000 for d in dists],
           "groups": {k: len(v) for k, v in groups.items()}, "rows": []}

    for d in dists:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        obA2 = build("A", V, F, uv=uv)
        ao = bake_ao(obA2, res, samples, d, os.path.join(outdir, "%s_A_%dmm.png" % (tag, d * 1000)))
        vals = sample_faces(ao, tris, F, res)
        row = {"dist_mm": d * 1000, "A": {k: stat(vals, v) for k, v in groups.items()}}
        if flip:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            obB = build("B", V, Ff, uv=uv)
            aoB = bake_ao(obB, res, samples, d,
                          os.path.join(outdir, "%s_B_%dmm.png" % (tag, d * 1000)))
            valsB = sample_faces(aoB, tris, Ff, res)
            row["B"] = {k: stat(valsB, v) for k, v in groups.items()}
        out["rows"].append(row)
        line = "AO %4.0f mm |" % (d * 1000)
        for k in groups:
            a = row["A"][k]
            line += " %s 均 %.3f 亮%% %.0f |" % (k, a.get("mean", -1), 100 * a.get("frac_gt_0.3", 0))
        print(line)

    with open(os.path.join(outdir, "%s_sweep.json" % tag), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("AO → %s" % os.path.join(outdir, "%s_sweep.json" % tag))
    return 0


if __name__ == "__main__":
    sys.exit(main())