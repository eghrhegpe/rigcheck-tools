# -*- coding: utf-8 -*-
"""texture_transfer.py — 跨拓扑贴图迁移（R46）：把 A 网格的贴图烘到 B 网格的 UV 上。

场景：生成件（obj + 8K atlas）与绑定件（refit 网格）不是同一拓扑，UV 不通用，
直接换贴图 → 灰白/花屏；Data Transfer 迁 UV → 身体灰、局部叠个小彩人。
本工具走「对齐 → 射线烘焙 → 最近表面投影填洞 → 一致性合成」四步，两路互备：

  1. 对齐：在 24 个立方体群旋转 × 是否镜像里搜最优，缩放按高度定，只用 bbox + BVH 点距，
     目标空间比对（镜像会翻绕向，已翻法线）。输出 mean_dist 作对齐可信度（同源网格 <2mm）。
  2. 射线烘焙：Cycles selected-to-active，DIFFUSE/COLOR，cage 5cm、max_ray 14cm。
     锐利但会漏：射线打偏或打内表面 → 黑洞或暗块。
  3. 最近表面投影：逐目标顶点求源表面最近点 → 源 UV → 双线性采源图 → 按 UV 栅格化成图。
     无死角但糊（受目标顶点密度限制）。
  4. 合成：射线结果与投影结果逐像素差 < 0.14 才采信射线，其余用投影；最后 6 轮膨胀补洞。

用法（blender 无头）：
  blender -b --factory-startup --python _rigcheck/texture_transfer.py -- \
      --blend <绑定工程.blend> --obj <生成件.obj> --basecolor <atlas.jpg|png> \
      --out-tex <输出贴图.png> [--res 2048] [--no-ray] [--save-blend <带图工程.blend>]

  --res        输出分辨率，默认 2048（4GB 内存机 4096 会 OOM，实测 3.7GB 被杀）
  --no-ray     只做投影（最快，糊）
  --save-blend 顺手把贴图接进 Base Color、清断链图节点、pack 后另存（不动源工程）

已知限制（小春和服 2026-12-05 实测）：
  - 生成件与绑定件不同源时 mean_dist 会到 10mm 级，皮肤/腿部岛缝有暗线，非致命；
  - 源 atlas 岛屿极多（tripo 8K 有 6,432 岛）时岛缝处会出现细黑线；
  - 分辨率受内存限制，2048 在全身像上眼睛细节偏软。
"""
import bpy
import os
import sys
import random
import itertools

import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree
from mathutils.geometry import barycentric_transform


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    a = {"res": 2048, "ray": True}
    i = 0
    while i < len(argv):
        k = argv[i]
        if k == "--blend":
            a["blend"] = argv[i + 1]; i += 2
        elif k == "--obj":
            a["obj"] = argv[i + 1]; i += 2
        elif k == "--basecolor":
            a["basecolor"] = argv[i + 1]; i += 2
        elif k == "--out-tex":
            a["out_tex"] = argv[i + 1]; i += 2
        elif k == "--res":
            a["res"] = int(argv[i + 1]); i += 2
        elif k == "--no-ray":
            a["ray"] = False; i += 1
        elif k == "--save-blend":
            a["save_blend"] = argv[i + 1]; i += 2
        else:
            i += 1
    for req in ("blend", "obj", "basecolor", "out_tex"):
        if req not in a:
            # 用法错误按仓规走退出码 2（SystemExit(字符串) 是 1，run.py 只拦 ≥2，
            # 会把「没给参数」当成渲染中的崩溃 → deliver 假绿）。R43-F5 同源检查。
            print(f"[texture_transfer] 缺参数 --{req.replace('_', '-')}", file=sys.stderr)
            sys.exit(2)
    return a


def pick_target():
    cands = [o for o in bpy.data.objects if o.type == "MESH" and not o.name.startswith("WGT-")]
    if not cands:
        print("[texture_transfer] 工程里没有可作目标的网格", file=sys.stderr)
        sys.exit(2)
    cands.sort(key=lambda o: len(o.data.vertices), reverse=True)
    return cands[0]


def import_obj(path):
    before = set(bpy.data.objects)
    bpy.ops.wm.obj_import(filepath=path)
    new = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    for o in bpy.data.objects:
        o.select_set(False)
    for o in new:
        o.select_set(True)
    bpy.context.view_layer.objects.active = new[0]
    if len(new) > 1:
        bpy.ops.object.join()
    return bpy.context.view_layer.objects.active


def rot_group():
    rots = []
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product([1, -1], repeat=3):
            M = Matrix(((0, 0, 0), (0, 0, 0), (0, 0, 0)))
            for i in range(3):
                M[i][perm[i]] = signs[i]
            if abs(M.determinant() - 1) < 1e-6:
                rots.append(M)
    return rots


def align(src_verts, tgt_verts, tgt_polys):
    """搜最优刚体对齐，返回 4x4 矩阵与 mean_dist（米）。"""
    bvh = BVHTree.FromPolygons(tgt_verts, tgt_polys)
    smn = Vector((min(v.x for v in src_verts), min(v.y for v in src_verts), min(v.z for v in src_verts)))
    smx = Vector((max(v.x for v in src_verts), max(v.y for v in src_verts), max(v.z for v in src_verts)))
    tmn = Vector((min(v.x for v in tgt_verts), min(v.y for v in tgt_verts), min(v.z for v in tgt_verts)))
    tmx = Vector((max(v.x for v in tgt_verts), max(v.y for v in tgt_verts), max(v.z for v in tgt_verts)))
    sctr, tctr = (smx + smn) / 2, (tmx + tmn) / 2
    tdim = tmx - tmn
    rnd = random.Random(0)
    sample = rnd.sample(src_verts, min(900, len(src_verts)))
    best = None
    for mir in (False, True):
        for M in rot_group():
            cs = [M @ (Vector((x, y, z)) - sctr) for x in (smn.x, smx.x) for y in (smn.y, smx.y)
                  for z in (smn.z, smx.z)]
            dd = Vector((max(c.x for c in cs) - min(c.x for c in cs),
                         max(c.y for c in cs) - min(c.y for c in cs),
                         max(c.z for c in cs) - min(c.z for c in cs)))
            s = tdim.z / dd.z
            acc = 0.0
            for p in sample:
                q = (p - sctr).copy()
                if mir:
                    q.x *= -1
                q = M @ q * s + tctr
                loc, nor, idx, d = bvh.find_nearest(q)
                acc += d if d is not None else 9
            m = acc / len(sample)
            if best is None or m < best[0]:
                best = (m, M, mir, s)
    mean, M, mir, s = best
    X = (Matrix.Translation(tctr) @ M.to_4x4()
         @ (Matrix.Diagonal((-1.0, 1.0, 1.0, 1.0)) if mir else Matrix.Identity(4))
         @ Matrix.Scale(s, 4) @ Matrix.Translation(-sctr))
    print(f"[align] mean_dist={mean * 1000:.2f}mm mirror={mir} scale={s:.5f} "
          f"（同源网格应 <2mm，>20mm 说明两件不是同一形状）")
    return X, mir, mean


def ray_bake(tgt, src, res, tmp_png):
    tmat = tgt.data.materials[0] if tgt.data.materials else None
    if tmat is None:
        tmat = bpy.data.materials.new("bake_target")
        tgt.data.materials.append(tmat)
    if not tmat.use_nodes:
        tmat.use_nodes = True
    nt = tmat.node_tree
    img = bpy.data.images.new("_bake_tmp", res, res)
    img.colorspace_settings.name = "sRGB"
    node = nt.nodes.new("ShaderNodeTexImage")
    node.image = img
    nt.nodes.active = node

    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 1
    sc.cycles.use_denoising = False
    b = sc.render.bake
    b.use_pass_direct = False
    b.use_pass_indirect = False
    b.use_pass_color = True
    b.use_selected_to_active = True
    b.cage_extrusion = 0.02
    b.max_ray_distance = 0.06
    b.margin = 16
    b.use_clear = True

    for o in bpy.data.objects:
        o.select_set(False)
    src.select_set(True)
    tgt.select_set(True)
    bpy.context.view_layer.objects.active = tgt
    print(f"[bake] cycles {res}x{res} ...")
    bpy.ops.object.bake(type="DIFFUSE")
    img.filepath_raw = tmp_png
    img.file_format = "PNG"
    img.save()
    print(f"[bake] -> {tmp_png}")
    return tmp_png


def load_pixels(path):
    img = bpy.data.images.load(path, check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape(h, w, 4), w, h   # 第 0 行 = 图底


def project_fill(tgt, src, basecolor, out_png, res):
    """src 必须已由 align_source 摆到位（用世界坐标）。"""
    deps = bpy.context.evaluated_depsgraph_get()
    tm = tgt.evaluated_get(deps).to_mesh()
    MW = tgt.matrix_world
    TV = [MW @ v.co for v in tm.vertices]
    uvl = tm.uv_layers[0].data
    TUV = [[uvl[li].uv.copy() for li in p.loop_indices] for p in tm.polygons]
    TP = [p.vertices[:] for p in tm.polygons]

    SM = src.matrix_world
    WSV = [SM @ v.co for v in src.data.vertices]
    WSP = [p.vertices[:] for p in src.data.polygons]
    bvh = BVHTree.FromPolygons(WSV, WSP)

    suvl = src.data.uv_layers[0].data
    SUV = [[suvl[li].uv.copy() for li in p.loop_indices] for p in src.data.polygons]
    PIX, W, H = load_pixels(basecolor)

    def sample(uv):
        x = min(max(uv[0], 0.0), 0.999999) * (W - 1)
        y = min(max(uv[1], 0.0), 0.999999) * (H - 1)   # 第 0 行=图底，v=0 对底
        x0, y0 = int(x), int(y)
        x1, y1 = min(x0 + 1, W - 1), min(y0 + 1, H - 1)
        fx, fy = x - x0, y - y0
        c = (PIX[y0, x0] * (1 - fx) * (1 - fy) + PIX[y0, x1] * fx * (1 - fy)
             + PIX[y1, x0] * (1 - fx) * fy + PIX[y1, x1] * fx * fy)
        return c[:3]

    VCOL = np.zeros((len(TV), 3), dtype=np.float32)
    miss = 0
    for i, p in enumerate(TV):
        loc, nor, idx, d = bvh.find_nearest(p)
        if loc is None:
            miss += 1
            continue
        A, B, C = [WSV[j] for j in WSP[idx]]
        bary = barycentric_transform(loc, A, B, C, Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1)))
        uvs = SUV[idx]
        VCOL[i] = sample(uvs[0] * bary.x + uvs[1] * bary.y + uvs[2] * bary.z)
    print(f"[proj] 顶点色完成 miss={miss}")

    IMG = np.zeros((res, res, 4), dtype=np.float32)
    IMG[..., 3] = 1
    for pi, p in enumerate(tm.polygons):
        uvs = TUV[pi]
        if len(uvs) < 3 or len(uvs) > 4:
            continue
        U = np.array([[v.x, v.y] for v in uvs], dtype=np.float64) * res
        x0 = max(int(U[:, 0].min()), 0); x1 = min(int(U[:, 0].max()) + 1, res - 1)
        y0 = max(int(U[:, 1].min()), 0); y1 = min(int(U[:, 1].max()) + 1, res - 1)
        if x1 <= x0 or y1 <= y0:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        tris = [(0, 1, 2)] if len(uvs) == 3 else [(0, 1, 2), (0, 2, 3)]
        vi = p.vertices
        for t in tris:
            a1, b1, c1 = U[t[0]], U[t[1]], U[t[2]]
            den = (b1[1] - c1[1]) * (a1[0] - c1[0]) + (c1[0] - b1[0]) * (a1[1] - c1[1])
            if abs(den) < 1e-12:
                continue
            w0 = ((b1[1] - c1[1]) * (gx - c1[0]) + (c1[0] - b1[0]) * (gy - c1[1])) / den
            w1 = ((c1[1] - a1[1]) * (gx - c1[0]) + (a1[0] - c1[0]) * (gy - c1[1])) / den
            w2 = 1 - w0 - w1
            m = (w0 >= -0.001) & (w1 >= -0.001) & (w2 >= -0.001)
            if not m.any():
                continue
            col = (VCOL[vi[t[0]]][None, None, :] * w0[..., None]
                   + VCOL[vi[t[1]]][None, None, :] * w1[..., None]
                   + VCOL[vi[t[2]]][None, None, :] * w2[..., None])
            sub = IMG[y0:y1 + 1, x0:x1 + 1]
            sub[m] = np.concatenate([col[m], np.ones((int(m.sum()), 1), dtype=np.float32)], axis=1)
    print("[proj] 栅格化完成")
    return IMG


def dilate_holes(out, iters=32):
    hole = out[..., :3].max(axis=2) < 0.02
    for _ in range(iters):
        if not hole.any():
            break
        acc = np.zeros_like(out[..., :3])
        cnt = np.zeros(hole.shape, dtype=np.float32)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                sh = np.roll(np.roll(out[..., :3], dy, axis=0), dx, axis=1)
                shm = np.roll(np.roll(~hole, dy, axis=0), dx, axis=1)
                acc += sh * shm[..., None]
                cnt += shm
        fill = hole & (cnt > 0)
        out[fill, :3] = acc[fill] / cnt[fill][:, None]
        hole = hole & ~fill
    return int(hole.sum())


def save_png(arr, path):
    h, w = arr.shape[:2]
    img = bpy.data.images.new("_out_tex", w, h)
    img.pixels.foreach_set(arr.astype(np.float32).ravel())
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    print(f"[out] {path} ({w}x{h})")


def wire_and_save(blend_out, tex_png):
    """把贴图接进最大网格的 Base Color，清断链图节点，pack 后另存。"""
    tgt = pick_target()
    img = bpy.data.images.load(tex_png, check_existing=False)
    img.pack()
    for mm in bpy.data.materials:
        if not mm.node_tree:
            continue
        for n in list(mm.node_tree.nodes):
            if n.type == "TEX_IMAGE" and n.image and n.image.size[0] == 0:
                mm.node_tree.nodes.remove(n)
    m = tgt.data.materials[0] if tgt.data.materials else bpy.data.materials.new("tex_mat")
    if not tgt.data.materials:
        tgt.data.materials.append(m)
    if not m.use_nodes:
        m.use_nodes = True
    nt = m.node_tree
    node = nt.nodes.new("ShaderNodeTexImage")
    node.image = img
    for n in nt.nodes:
        if n.type == "BSDF_PRINCIPLED":
            for l in list(n.inputs["Base Color"].links):
                nt.links.remove(l)
            nt.links.new(node.outputs["Color"], n.inputs["Base Color"])
            n.inputs["Metallic"].default_value = 0.0
            n.inputs["Roughness"].default_value = 0.6
            for l in list(n.inputs["Normal"].links):
                nt.links.remove(l)
    for i in list(bpy.data.images):
        if i is not img and i.source == "FILE" and i.size[0] == 0 and not i.packed_file:
            bpy.data.images.remove(i)
    os.makedirs(os.path.dirname(blend_out) or ".", exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=blend_out, compress=True)
    print(f"[blend] {blend_out}（已接线并 pack）")


def assign_source_texture(src, basecolor):
    """源 obj 的 mtl 贴图是相对路径，在 blend 上下文里解析不到 → 显式指绝对路径。"""
    img = bpy.data.images.load(basecolor, check_existing=False)
    print(f"[source-tex] {os.path.basename(basecolor)} {tuple(img.size)}")
    for m in src.data.materials:
        if not m:
            continue
        if not m.use_nodes:
            m.use_nodes = True
        nt = m.node_tree
        tex = next((n for n in nt.nodes if n.type == "TEX_IMAGE"), None)
        if tex is None:
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.location = (-400, 0)
        tex.image = img
    return img


def align_source(src, tgt):
    """把源网格摆到目标空间（矩阵落 matrix_world，不烘进顶点）。"""
    deps = bpy.context.evaluated_depsgraph_get()
    tm = tgt.evaluated_get(deps).to_mesh()
    MW = tgt.matrix_world
    TV = [MW @ v.co for v in tm.vertices]
    TP = [p.vertices[:] for p in tm.polygons]
    X, mir, mean = align([v.co.copy() for v in src.data.vertices], TV, TP)
    src.matrix_world = X
    bpy.context.view_layer.update()
    if mir:
        bpy.context.view_layer.objects.active = src
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.normals_make_consistent(inside=False)
        bpy.ops.object.mode_set(mode="OBJECT")
    print("[align] 已落到目标空间")
    return mean


def main():
    a = parse_args()
    bpy.ops.wm.open_mainfile(filepath=a["blend"])
    tgt = pick_target()
    print(f"[target] {tgt.name} v={len(tgt.data.vertices)}")
    src = import_obj(a["obj"])
    print(f"[source] {src.name} v={len(src.data.vertices)}")
    assign_source_texture(src, a["basecolor"])
    align_source(src, tgt)   # 先对齐，烘焙与投影才在同一空间

    tmp = os.path.join("/tmp", "_texture_transfer_ray.png")
    if a["ray"]:
        ray_bake(tgt, src, a["res"], tmp)
    IMG = project_fill(tgt, src, a["basecolor"], a["out_tex"], a["res"])

    if a["ray"] and os.path.exists(tmp):
        RB, _, _ = load_pixels(tmp)
        valid = RB[..., :3].max(axis=2) > 0.02
        diff = np.abs(RB[..., :3] - IMG[..., :3]).max(axis=2)
        agree = valid & (diff < 0.14)
        out = IMG.copy()
        out[agree] = RB[agree]
        print(f"[mix] 射线有效 {valid.mean() * 100:.1f}% ，一致 {agree.mean() * 100:.1f}%（其余用投影）")
    else:
        out = IMG
    left = dilate_holes(out)
    print(f"[mix] 膨胀后剩余空洞 {left}")
    save_png(out, a["out_tex"])
    if a.get("save_blend"):
        wire_and_save(a["save_blend"], a["out_tex"])


if __name__ == "__main__":
    main()
