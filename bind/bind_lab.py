# -*- coding: utf-8 -*-
"""bind_lab.py — 受控绑定实验的共享层（唯一实现处，ctrl_bind / ik_shot / 门禁都从这里取）

八个函数就是全部能力：
  load_skeleton        从已绑定 blend 取「真骨架 + 源网格」（按网格的 Armature 修改器认，不按骨数猜）
  import_candidate     导入 fbx/glb/obj，合并、焊点
  normalize_to         按参考包围盒等比归一并对齐脚底/横向中心
  bind_heat            ARMATURE_AUTO（heat）
  bind_transfer        从源网格按最近表面点迁移权重（heat 局部失败时的替代口径）
  normalize_weights    4 影响裁剪 + 归一（wnorm）
  bone_coverage        每根形变骨的覆盖报告 + 判词（本轮新加的闸，专治「未加权率低但整条腿没绑上」）
  gate                 coverage → PASS / BIND_RISK 判词

口径纪律：任何一条读数都要能回答「这个件是怎么绑出来的」。所以 bind_* 一律返回
dict(method=..., params=...)，由调用方写进 json；不许有匿名读数。
"""
import os
import sys

import bmesh
import numpy as np
import bpy
from mathutils import Vector

# bootstrap 必须在**任何本地 import 之前**：原来这行写的是 `sys.path.insert(...)` 而本文件
# 没 import sys/os（B4 注行时带进来的），import 即 NameError；把 NameError 修掉之后才露出
# 第二层——`import wnorm` 在 path 落地之前，从非 _rigcheck cwd 起跑同样 ModuleNotFoundError。
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools.weight import weight_wnorm as wnorm  # noqa: E402
from core.weight import group_index_map  # noqa: E402
from core.eval import rest_world_array  # noqa: E402  （唯一实现：core/eval.py）
from core.scene_boot import pick_largest_armature  # noqa: E402

DEF_PREFIXES = ("DEF-",)
# 这些骨在 Tripo 件上「本来就没有几何」或只是末端细节：手指、掌、
# 全库固定 12 根零权重。不排掉它们，任何阈值都会 6/6 全红，闸等于没有。
IGNORE_BONES = ("toe", "f_index", "f_middle", "f_ring", "f_pinky", "f_thumb",
                "thumb", "palm", "hand")
# 扭转骨（*.001）只有部分件带权；forearm 的两根在这批件上恒空，属于骨架自带而非绑定缺陷。
IGNORE_SUFFIX_PAIRS = ("forearm",)


def load_skeleton(src_blend):
    """返回 (arm, src_mesh, rig_name)。以源网格的 Armature 修改器所指对象为准。"""
    bpy.ops.wm.open_mainfile(filepath=src_blend)
    src_mesh, arm = None, None
    for ob in bpy.data.objects:
        if ob.type != "MESH":
            continue
        for m in ob.modifiers:
            if m.type == "ARMATURE" and m.object is not None:
                src_mesh, arm = ob, m.object
                break
        if src_mesh is not None:
            break
    if arm is None:
        arm = pick_largest_armature()
    return arm, src_mesh, arm.name


def import_candidate(path, min_verts=200):
    """只认本次导入新增的网格——不能把 --src 里原有的源网格一起并进来（会绑成一坨）。"""
    before = {o.name for o in bpy.data.objects}
    low = path.lower()
    if low.endswith(".fbx"):
        bpy.ops.import_scene.fbx(filepath=path)
    elif low.endswith(".glb") or low.endswith(".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif low.endswith(".obj"):
        bpy.ops.wm.obj_import(filepath=path)
    else:
        raise SystemExit("unsupported: " + path)
    cand = [o for o in bpy.data.objects
            if o.type == "MESH" and o.name not in before and len(o.data.vertices) >= min_verts]
    if not cand:
        raise SystemExit("no mesh in " + path)
    bpy.ops.object.select_all(action="DESELECT")
    for m in cand:
        m.select_set(True)
    bpy.context.view_layer.objects.active = cand[0]
    if len(cand) > 1:
        bpy.ops.object.join()
    mesh = bpy.context.view_layer.objects.active
    # glb/obj 常带父空物体或自带位移：不先清父级并应用变换，normalize_to 的横向居中会失效，
    # 件会整体偏在一侧，heat 就把「离骨最远的那条腿」绑成空权重——看起来像 heat 的锅。
    if mesh.parent is not None:
        bpy.ops.object.select_all(action="DESELECT")
        mesh.select_set(True)
        bpy.context.view_layer.objects.active = mesh
        bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True)
    bpy.context.view_layer.objects.active = mesh
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    bm = bmesh.new()
    bm.from_mesh(mesh.data)
    n0 = len(bm.verts)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    bm.to_mesh(mesh.data)
    bm.free()
    mesh.data.update()
    return mesh, dict(verts_before=n0, verts_after=len(mesh.data.vertices))


def _bbox(ob):
    pts = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
    return (Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts))),
            Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts))))


def _dims(ob):
    lo, hi = _bbox(ob)
    return np.array([hi.x - lo.x, hi.y - lo.y, hi.z - lo.z])


def align_orientation(mesh, ref, step_deg=90):
    """绕 Z 试四个朝向，取与参考件「正/侧向包围盒」最接近的那个并应用。

    FBX/OBJ 导出常带 ±90° 朝向差：件会以 Y 为左右轴（宽 0.98m）、X 为前后轴，
    而骨架以 X 为左右轴。朝向不对时 heat 会把左右腿的权重全绑到错的一侧，
    表现为「一条腿 wmax 0.14、另一条 1.00」——错在导入，不在算法。
    """
    import math

    target = _dims(ref)[:2]
    best, best_err = 0, 1e9
    for k in range(0, 360, step_deg):
        mesh.rotation_euler = (0, 0, math.radians(k))
        bpy.context.view_layer.update()
        d = _dims(mesh)[:2]
        err = float(abs(d[0] - target[0]) + abs(d[1] - target[1]))
        if err < best_err - 1e-6:
            best, best_err = k, err
    mesh.rotation_euler = (0, 0, math.radians(best))
    bpy.context.view_layer.update()
    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True)
    bpy.context.view_layer.objects.active = mesh
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return dict(rot_deg=best, bbox_err=round(best_err, 3))


def normalize_to(mesh, ref):
    """按参考（源网格或骨架）包围盒归一：朝向对齐 → 等比缩放 → 脚底对齐 → 横向居中。"""
    orient = align_orientation(mesh, ref)
    rlo, rhi = _bbox(ref)
    mlo, mhi = _bbox(mesh)
    rh = max(rhi.z - rlo.z, 1e-6)
    mh = max(mhi.z - mlo.z, 1e-6)
    s = rh / mh
    rcx = (rlo.x + rhi.x) / 2
    mcx = (mlo.x + mhi.x) / 2
    mesh.scale = (s, s, s)
    bpy.context.view_layer.update()
    mesh.location = (mesh.location.x - (mcx * s - rcx), mesh.location.y, mesh.location.z - mlo.z * s + rlo.z)
    bpy.context.view_layer.update()
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return dict(scale=round(s, 4), **orient)


def _weighted_frac(mesh):
    n = len(mesh.data.vertices)
    if n == 0:
        return 0.0
    hit = sum(1 for v in mesh.data.vertices if any(g.weight > 1e-6 for g in v.groups))
    return hit / n


def bind_heat(mesh, arm, retries=1):
    """heat 绑定 + 结果校验：静默失败（Bone Heat Weighting failed）会留下全零权重。
    这种情况必须当场失败，不许交给下游当读数用——否则「100% 未加权」会被误当成件的问题。"""
    info = dict(method="heat", op="parent_set(ARMATURE_AUTO)")
    for attempt in range(retries + 1):
        bpy.ops.object.select_all(action="DESELECT")
        mesh.select_set(True)
        arm.select_set(True)
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.parent_set(type="ARMATURE_AUTO")
        frac = _weighted_frac(mesh)
        info["weighted_frac"] = round(frac, 4)
        if frac > 0.05:
            return info
        for m in [x for x in mesh.modifiers if x.type == "ARMATURE"]:
            mesh.modifiers.remove(m)
        info["retry"] = attempt + 1
    raise RuntimeError("HEAT_EMPTY 权重全零（weighted_frac=%.3f）" % info.get("weighted_frac", 0))


def bind_transfer(mesh, arm, src_mesh):
    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True)
    src_mesh.select_set(True)
    bpy.context.view_layer.objects.active = src_mesh
    bpy.ops.object.data_transfer(use_reverse_transfer=False, data_type="VGROUP_WEIGHTS",
                                 vert_mapping="POLYINTERP_NEAREST",
                                 layers_select_src="ALL", layers_select_dst="NAME")
    bpy.context.view_layer.objects.active = mesh
    for m in list(mesh.modifiers):
        if m.type == "DATA_TRANSFER":
            bpy.ops.object.modifier_apply(modifier=m.name)
    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type="ARMATURE")
    return dict(method="transfer", src=src_mesh.name, mapping="POLYINTERP_NEAREST")


def normalize_weights(mesh, limit=4):
    return wnorm.normalize(mesh, limit=limit)


def bone_coverage(mesh, arm, min_wsum=60.0, min_wmax=0.5, minor_bones=IGNORE_BONES):
    """每根形变骨的覆盖报告。判词专治：未加权率低、但某条链整段没绑上。

    wsum  = 该骨在所有顶点上的权重和（≈ 它实际带动的顶点量）
    wmax  = 该骨在单点上的最大权重（<0.5 说明它只是被别骨顺带捎上的尾巴）
    """
    gi = group_index_map(mesh)
    inv = {i: n for n, i in gi.items()}
    def _ignored(name):
        if any(k in name for k in IGNORE_BONES):
            return True
        return name.endswith(".001") and any(p in name for p in IGNORE_SUFFIX_PAIRS)

    bones = [b.name for b in arm.data.bones if b.use_deform and b.name.startswith(DEF_PREFIXES)]
    stat = {}
    unw = 0
    wsum_total = 0.0
    n_all = len(mesh.data.vertices)
    # 连通壳：小壳（眼片、纽扣、扣带这类细节）本来就常常整片挂不上，
    # 全量算未加权率会让「件是好的」被判红。门禁只在大壳（>=1% 顶点且 >=200）上算，
    # 小壳单独计数留档，不算通过也不算失败。
    # 必须先按位置焊接再算壳：glb 在 UV 缝上复制顶点，原始边连通会得到上千个碎壳，
    # 于是所有壳都小于 big_min、counted 趋近 0，未加权率恒等于 0 —— 假绿（§二十.163）。
    co = rest_world_array(mesh)
    _q = np.round(co / 1e-5).astype(np.int64)
    _u, _i, inv_p = np.unique(_q, axis=0, return_index=True, return_inverse=True)
    inv_p = inv_p.reshape(-1)
    n_u = int(inv_p.max() + 1) if n_all else 0
    # 焊后（unique 顶点）空间上求壳：委托 core.topo.components（唯一实现源）。
    # 编号只用于「同壳/异壳」与尺寸查表；旧根=unique 下标，新=体积降序标签，跨轮不可比（E2）。
    # dtype 保 int32（下游 np.bincount/比较都按 32 位数组写），尺寸表保 int64（bincount 口径）。
    from core.topo import components as _components
    wed = [(int(inv_p[e.vertices[0]]), int(inv_p[e.vertices[1]]))
           for e in mesh.data.edges]
    labels_u, sizes_u = _components(n_u, wed) if n_u else (np.zeros(0, np.int64),
                                                           np.zeros(0, np.int64))
    roots_u = labels_u.astype(np.int32)
    sizes_u = np.asarray(sizes_u, dtype=np.int64)
    roots = roots_u[inv_p] if n_u else np.zeros(n_all, np.int32)
    sizes = sizes_u[roots] if n_u else np.zeros(n_all, np.int64)
    big_min = max(200, int(0.01 * n_all))
    in_big = sizes[roots] >= big_min
    counted = max(int(in_big.sum()), 1)
    detail_verts = int(n_all - counted)
    detail_shells = int(len(np.unique(roots[~in_big])))

    for v in mesh.data.vertices:
        s = 0.0
        for g in v.groups:
            s += g.weight
            n = inv.get(g.group)
            if n is None:
                continue
            d = stat.setdefault(n, dict(n=0, wsum=0.0, wmax=0.0))
            d["n"] += 1
            d["wsum"] += g.weight
            d["wmax"] = max(d["wmax"], g.weight)
        wsum_total += s
        if s < 1e-6 and in_big[v.index]:
            unw += 1
    empty = [b for b in bones if b not in stat and not _ignored(b)]
    thin = [b for b, d in stat.items() if d["wsum"] < min_wsum and not _ignored(b)]
    weak = [b for b, d in stat.items() if d["wmax"] < min_wmax and not _ignored(b)]
    return dict(verts=len(mesh.data.vertices), unweighted=unw,
                counted=counted, detail_verts=detail_verts, detail_shells=detail_shells,
                unweighted_pct=round(unw / max(counted, 1) * 100, 2),
                bones=len(bones), n_empty=len(empty), empty_bones=sorted(empty)[:12], thin_bones=sorted(thin)[:12],
                weak_bones=sorted(weak)[:12], per_bone={k: dict(n=v["n"], wsum=round(v["wsum"], 1),
                                                               wmax=round(v["wmax"], 2)) for k, v in sorted(stat.items())})


def gate(cov, max_unweighted_pct=2.0, max_thin=1, max_weak=2, max_empty=2):
    """白模阶段就能跑的绑定风险闸。三条任一触发即 BIND_RISK。"""
    hits = []
    if cov["unweighted_pct"] > max_unweighted_pct:
        hits.append("未加权 %.1f%% > %.1f%%" % (cov["unweighted_pct"], max_unweighted_pct))
    if len(cov["thin_bones"]) > max_thin:
        hits.append("瘦骨 %d 根（%s）" % (len(cov["thin_bones"]), ",".join(cov["thin_bones"][:4])))
    if len(cov["weak_bones"]) > max_weak:
        hits.append("弱骨 %d 根（%s）" % (len(cov["weak_bones"]), ",".join(cov["weak_bones"][:4])))
    # 零权重骨最狠：它连瘦骨/弱骨都进不了（stat 里根本没这条记录），
    # 光看未加权率会直接放行——「整条腿没绑上」的一半就是这么漏出去的。
    n_empty = cov.get("n_empty", len(cov.get("empty_bones", [])))
    if n_empty > max_empty:
        hits.append("零权重骨 %d 根（%s）" % (n_empty,
                                         ",".join(cov["empty_bones"][:4])))
    return dict(verdict="BIND_RISK" if hits else "PASS", hits=hits)
