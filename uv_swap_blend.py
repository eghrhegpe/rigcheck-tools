# -*- coding: utf-8 -*-
"""uv_swap_blend.py — 把新 UV 装回原 .blend，并可选做「旧 UV 贴图 → 新 UV」的逐面重采样

设计要点（为什么不是「重新建一个网格」）：
  重出 UV 的 OBJ 和原件的几何是同一份，只是顶点索引可能被拆过（bowtie 拆分会让
  顶点表多几个）。如果拿新 OBJ 重建物体，顶点组、形态键、修改器全要重挂。
  所以这里只做一件事：**按面匹配，把 UV 层逐角改写**。权重、形态键、修改器一个字节都不动。

面匹配用「该面三个顶点的世界坐标（量化后）排序」当键——索引会变，坐标不会。
重采样是精确的：同一张面在新旧 UV 下是同一个三角形，像素的 (a,b) 重心坐标直接
映射到旧 UV 的同一点取样，不需要从 3D 空间里做最近邻搜索。

用法（由 uv_swap.py 驱动，不直接手跑）：
  blender -b <blend> --python uv_swap_blend.py -- \
      --object body --old /tmp/orig_body.obj --new /tmp/new_body.obj \
      --out-blend out.blend --checker /tmp/checker.png --baked /tmp/baked.png --res 2048
"""
import argparse
import sys

import json

import bpy
import numpy as np
from mathutils import kdtree

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from uv_swap_core import (read_obj, to_obj_space, face_key, build_index,
                          checker_image, bake_by_faces)


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--object", required=True)
    ap.add_argument("--old", required=True, help="原件导出（旧 UV）obj")
    ap.add_argument("--new", required=True, help="重出 UV 的 obj")
    ap.add_argument("--out-blend", default="")
    ap.add_argument("--checker", default="", help="生成一张 UV 空间棋盘图到该路径")
    ap.add_argument("--baked", default="", help="把旧 UV 贴图（棋盘）重采样到新 UV 并保存")
    ap.add_argument("--res", type=int, default=2048)
    ap.add_argument("--q", type=float, default=1e-5, help="坐标量化步长（米）")
    return ap.parse_args(argv)




def to_bpy_pixels(img):
    """(H,W,3)，第 0 行 = v≈0 → bpy 像素缓冲（下原点、RGBA、一维）。

    bpy 的缓冲第 0 行就是图的下边，PNG 也是「下 = v0」，我们内部数组同样是
    v0 落在第 0 行——三方同向，**不要翻转**。翻一次会让整张贴图上下颠倒，
    渲染出来的画面跟源贴图完全对不上（第一版就栽在这）。
    """
    h, w = img.shape[:2]
    rgba = np.ones((h, w, 4), np.float32)
    rgba[..., :3] = img
    return rgba.ravel()


def from_bpy_pixels(px, res):
    return np.array(px, np.float32).reshape(res, res, 4)[..., :3]



def build_kd(V, F):
    """面质心 KD 树：给「量化键对不上」的面兜底（float32 与十进制文本在量化边界上会打架）"""
    cen = np.array([V[[v - 1 for v in vs]].mean(0) for vs, _ in F])
    tree = kdtree.KDTree(len(F))
    for i, c in enumerate(cen):
        tree.insert((float(c[0]), float(c[1]), float(c[2])), i)
    tree.balance()
    return tree


def main():
    a = parse_args()
    V, VT, F = read_obj(a.new)
    idx = build_index(V, F, a.q)
    kd = build_kd(V, F)

    ob = bpy.data.objects[a.object]
    me = ob.data
    if not me.uv_layers:
        me.uv_layers.new(name="UVMap")
    uv = me.uv_layers.active

    mismatched = []
    set_count = 0
    for poly in me.polygons:
        coords = [to_obj_space(me.vertices[me.loops[li].vertex_index].co) for li in poly.loop_indices]
        key = face_key(coords, a.q)
        cand = idx.get(key)
        if not cand:
            # 兜底：质心最近的面，且逐角距离 < 0.5mm 才认
            co = tuple(np.mean(np.array(coords), 0))
            _pos, fi_kd, _d = kd.find((float(co[0]), float(co[1]), float(co[2])))
            if fi_kd is None:
                mismatched.append(poly.index)
                continue
            fcoords_kd = [tuple(V[v - 1]) for v in F[fi_kd][0]]
            ok = True
            for c in coords:
                if min(sum(abs(c[j] - fc[j]) for j in range(3)) for fc in fcoords_kd) > 5e-4:
                    ok = False
                    break
            if not ok:
                mismatched.append(poly.index)
                continue
            cand = [(fi_kd, fcoords_kd)]
        fi, fcoords = cand[0]
        vs, ts = F[fi]
        # 角顺序对齐：按坐标把当前面的每个角对到新面里同坐标的角
        used = set()
        for li, c in zip(poly.loop_indices, coords):
            best, bestd = None, 1e9
            for k, fc in enumerate(fcoords):
                if k in used:
                    continue
                d = sum(abs(c[j] - fc[j]) for j in range(3))
                if d < bestd:
                    best, bestd = k, d
            used.add(best)
            t = ts[best]
            coord = VT[t - 1] if 0 < t <= len(VT) else (0.0, 0.0)
            uv.data[li].uv = coord
            set_count += 1

    print("SWAP uv_written=%d mismatched_faces=%d" % (set_count, len(mismatched)))

    stats = {"uv_written": set_count, "mismatched_faces": len(mismatched)}

    if a.checker:
        img = checker_image(a.res)
        bi = bpy.data.images.new("checker", a.res, a.res, alpha=False)
        bi.pixels.foreach_set(to_bpy_pixels(img))
        bi.filepath_raw = a.checker
        bi.file_format = "PNG"
        bi.save()
        stats["checker"] = a.checker

    if a.baked:
        Vo, VTo, Fo = read_obj(a.old)
        ixo = build_index(Vo, Fo, a.q)
        src_uv, dst_uv = [], []
        for poly in me.polygons:
            coords = [to_obj_space(me.vertices[me.loops[li].vertex_index].co) for li in poly.loop_indices]
            key = face_key(coords, a.q)
            cand_o = ixo.get(key)
            cand_n = idx.get(key)
            if not cand_o or not cand_n:
                continue
            fo = cand_o[0][0]
            fn = cand_n[0][0]
            vs_o, ts_o = Fo[fo]
            vs_n, ts_n = F[fn]
            # 用「新面」的角序去取旧面的 UV（同坐标对齐）
            fcoords = cand_n[0][1]
            src_tri, dst_tri = [], []
            for k, c in enumerate(fcoords):
                # 新 UV
                t = ts_n[k]
                dst_tri.append(VT[t - 1])
                # 旧 UV：在旧面里找同坐标的角
                bo, bd = None, 1e9
                for kk, cc in enumerate(cand_o[0][1]):
                    d = sum(abs(c[j] - cc[j]) for j in range(3))
                    if d < bd:
                        bo, bd = kk, d
                t_o = ts_o[bo]
                src_tri.append(VTo[t_o - 1])
            src_uv.append(src_tri)
            dst_uv.append(dst_tri)
        src_uv = np.array(src_uv, np.float32)
        dst_uv = np.array(dst_uv, np.float32)
        checker = checker_image(a.res)
        baked, mask = bake_by_faces(src_uv, dst_uv, checker, a.res)
        bi = bpy.data.images.new("baked", a.res, a.res, alpha=False)
        bi.pixels.foreach_set(to_bpy_pixels(baked))
        bi.filepath_raw = a.baked
        bi.file_format = "PNG"
        bi.save()
        stats["baked"] = a.baked
        stats["bake_coverage"] = float(mask.mean())

    if a.out_blend:
        bpy.ops.wm.save_as_mainfile(filepath=a.out_blend)
        stats["out_blend"] = a.out_blend

    print("SWAPSTATS " + json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    main()
