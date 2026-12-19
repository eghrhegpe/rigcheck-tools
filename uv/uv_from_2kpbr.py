"""uv_from_2kpbr：把「贴图生成（2Kpbr）」原件的 UV 与单材质搬到已绑定件上（不改骨架/权重）。

为什么：Tripo 直绑线的 103 材质各挂一张碎图 = 103 draw call，是交付里最大的实际开销；
而同一张网格在资源区有 2K PBR 原件（`贴图生成（2Kpbr）/*.obj` + 4 张 2048²）。两者顶点位置
重合率 98.6%、面数相同，但**面序不同、UV 逐面 0% 相同**——所以不能按下标拷 UV，必须按
「面内三点位置」做空间匹配再搬 vt。

用法：blender -b --factory-startup <in.blend> -P uv_from_2kpbr.py -- \
        <in.blend> --obj <2k.obj> --out <out.blend> [--name <材质名>] [--keep-old-mats]

读数（stdout 一行）：RESULT {"faces":…,"by4dp":…,"by2dp":…,"bycentroid":…,"mats":…,"images":…}
"""

import json
import os
import sys
from collections import defaultdict

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
ap_src = argv[0]
rest = argv[1:]


def opt(flag, default=None):
    if flag in rest:
        return rest[rest.index(flag) + 1]
    return default


OBJ = opt("--obj")
OUT = opt("--out")
KEEP = "--keep-old-mats" in rest
assert OBJ and OUT, "必须给 --obj 与 --out"
MATNAME = opt("--name") or os.path.splitext(os.path.basename(OBJ))[0]
TEXDIR = os.path.dirname(os.path.abspath(OBJ))


def load_obj(path):
    V, VT, F = [], [], []
    for line in open(path, errors="ignore", encoding="utf-8"):
        if line.startswith("v "):
            a = line.split()
            V.append((float(a[1]), float(a[2]), float(a[3])))
        elif line.startswith("vt "):
            a = line.split()
            VT.append((float(a[1]), float(a[2])))
        elif line.startswith("f "):
            face = []
            for tok in line.split()[1:]:
                s = tok.split("/")
                rv = int(s[0])
                vi = rv - 1 if rv > 0 else len(V) + rv
                if len(s) > 1 and s[1]:
                    rt = int(s[1])
                    ti = rt - 1 if rt > 0 else len(VT) + rt
                else:
                    ti = -1
                face.append((vi, ti))
            F.append(face)
    return V, VT, F


def to_bl(pos, nd):
    """OBJ(Y-up) → Blender(Z-up)：实测最佳轴变换 (x, -z, y)。"""
    x, y, z = pos
    return (round(x, nd), round(-z, nd), round(y, nd))


def main():
    V, VT, F = load_obj(OBJ)
    m4, m2, cent = defaultdict(list), defaultdict(list), []
    for f in F:
        m4[frozenset(to_bl(V[i], 4) for i, _ in f)].append(f)
        m2[frozenset(to_bl(V[i], 2) for i, _ in f)].append(f)
        cs = [V[i] for i, _ in f]
        cent.append(tuple(sum(c[k] for c in cs) / len(cs) for k in range(3)))

    bpy.ops.wm.open_mainfile(filepath=ap_src)
    ob = max([o for o in bpy.data.objects if o.type == 'MESH'], key=lambda o: len(o.data.vertices))
    me = ob.data
    uv = me.uv_layers.active or me.uv_layers.new(name="UVMap")
    vpos = [(round(v.co.x, 4), round(v.co.y, 4), round(v.co.z, 4)) for v in me.vertices]

    n4 = n2 = nc = 0
    for p in me.polygons:
        key4 = frozenset(vpos[me.loops[li].vertex_index] for li in p.loop_indices)
        cand, tag = m4.get(key4), 4
        if not cand:
            key2 = frozenset(tuple(round(c, 2) for c in vpos[me.loops[li].vertex_index])
                             for li in p.loop_indices)
            cand, tag = m2.get(key2), 2
        if not cand:
            c = tuple(sum(vpos[me.loops[li].vertex_index][k] for li in p.loop_indices) / len(p.loop_indices)
                      for k in range(3))
            best = None
            for i, cc in enumerate(cent):
                d = sum((cc[k] - c[k]) ** 2 for k in range(3))
                if best is None or d < best[0]:
                    best = (d, i)
            cand, tag = [F[best[1]]], 0
        d = {to_bl(V[i], 4): VT[t] for i, t in cand[0] if t >= 0}
        for li in p.loop_indices:
            pos = vpos[me.loops[li].vertex_index]
            u = d.get(pos)
            if u is None:
                bi = None
                for k in d:
                    dd = sum((k[j] - pos[j]) ** 2 for j in range(3))
                    if bi is None or dd < bi[0]:
                        bi = (dd, k)
                u = d[bi[1]] if bi and bi[0] < 1e-4 else (0.0, 0.0)
            uv.data[li].uv = u
        if tag == 4:
            n4 += 1
        elif tag == 2:
            n2 += 1
        else:
            nc += 1

    # ---- 单材质 ----
    if not KEEP:
        me.materials.clear()
    mat = bpy.data.materials.new(MATNAME)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    def img(suffix, cs):
        path = os.path.join(TEXDIR, os.path.splitext(os.path.basename(OBJ))[0] + suffix)
        im = bpy.data.images.load(path, check_existing=True)
        im.colorspace_settings.name = cs
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = im
        return t

    nt.links.new(img("_basecolor.jpg", "sRGB").outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(img("_metallic.jpg", "Non-Color").outputs["Color"], bsdf.inputs["Metallic"])
    nt.links.new(img("_roughness.jpg", "Non-Color").outputs["Color"], bsdf.inputs["Roughness"])
    ntex = img("_normal.jpg", "Non-Color")
    nmap = nt.nodes.new("ShaderNodeNormalMap")
    nt.links.new(ntex.outputs["Color"], nmap.inputs["Color"])
    nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])

    me.materials.append(mat)
    for p in me.polygons:
        p.material_index = 0
    for im in list(bpy.data.images):
        if im.users == 0:
            bpy.data.images.remove(im)
    bpy.ops.wm.save_as_mainfile(filepath=OUT)
    print("RESULT " + json.dumps({
        "faces": len(me.polygons), "by4dp": n4, "by2dp": n2, "bycentroid": nc,
        "mats": len(me.materials),
        "images": [i.name for i in bpy.data.images if i.name != "Render Result"],
    }, ensure_ascii=False))


main()
