"""repose：把 Tripo 的重摆姿态，换成"T 姿静态件 + 裸 DEF 骨架"的干净绑定。

背景（2026-12-06）：
    Tripo 自动绑定会把生成端那份 T 姿重新摆成"上臂下垂 + 肘弯 + 腕弯"。
    实测 16 件交付件里 13 件落在这个非标姿态上，改 rest 又会撞上 rigify 的
    357 条约束（DEF 被 COPY_TRANSFORMS/STRETCH_TO 接管，摘约束整套崩离）。
    唯一干净的做法是丢掉旧绑定：拿生成端的无动作 T 姿件当底，权重从旧件迁过来，
    骨架用 GLB 里自带的无约束 DEF 骨，重摆成 T 并绑定 —— 静置天生等于网格姿态。

用法：
    blender -b --python repose.py -- --t-obj <T姿.obj> --rig <权重源.glb> --out <out.glb>
                    [--rot auto|0|90|-90|180] [--no-straighten]

流程：
    1. 读权重源 GLB（取骨架 + 顶点权重 + 材质）
    2. 读 T 姿 OBJ，按 4 个候选角度试对齐，取最近点中位距离最小的那个
    3. 权重按最近顶点整条搬迁（同角色，实测中位偏差 ~10mm；按面搬会在
       "手贴着身体"时串到裙子/大腿上，所以按点搬）
    4. 骨架臂链拉直到水平（上臂刚转 + 肘/腕铰链），静置即 T
    5. 绑定导出
"""
import argparse
import math
import sys

import bpy
import bmesh  # 必须在 bpy 之后：bmesh/mathutils 是 bpy 启动时注册的内建模块
from mathutils import Matrix, Vector, kdtree

ROTS = (90, -90, 180, 0)


def read_rig(glb):
    """合并权重源的所有网格为一份，返回 (网格对象, 骨架对象)。"""
    bpy.ops.import_scene.gltf(filepath=glb)
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        raise SystemExit("权重源里没有骨架")
    arm = max(arms, key=lambda a: len(a.data.bones))
    meshes = [o for o in bpy.data.objects
              if o.type == "MESH" and any(m.type == "ARMATURE" and m.object == arm
                                          for m in o.modifiers)]
    if not meshes:
        raise SystemExit("权重源里没有挂在该骨架上的网格")
    # 去掉导入器凭空塞进来的小物件
    meshes = [o for o in meshes if len(o.data.vertices) > 100]
    bpy.ops.object.select_all(action="DESELECT")
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    src = meshes[0]
    return src, arm


def weight_tree(src):
    gi = {g.index: g.name for g in src.vertex_groups}
    pts, W = [], []
    for v in src.data.vertices:
        pts.append(src.matrix_world @ v.co)
        W.append({gi[g.group]: g.weight for g in v.groups if g.weight > 1e-4})
    kd = kdtree.KDTree(len(pts))
    for i, p in enumerate(pts):
        kd.insert(p, i)
    kd.balance()
    return kd, W, pts


def import_t(path):
    bpy.ops.wm.obj_import(filepath=path)
    cand = [o for o in bpy.data.objects
            if o.type == "MESH" and not o.name.startswith(("REPOSE_", "Icosphere"))]
    if not cand:
        raise SystemExit("T 姿 OBJ 里没有网格")
    big = max(cand, key=lambda o: len(o.data.vertices))
    # OBJ 里常混着原点处的小方块/球（±1m 包围盒），留着会把成品的包围盒撑成 1m³
    for o in cand:
        if o is not big:
            bpy.data.objects.remove(o, do_unlink=True)
    return big


def pick_alignment(tgt, pts):
    """四个候选角度里挑最近点中位距离最小的。返回 (旋转矩阵, 中位mm)。"""
    best = None
    for deg in ROTS:
        R = Matrix.Rotation(math.radians(deg), 4, "Z")
        ds = []
        kd = kdtree.KDTree(len(pts))
        for i, p in enumerate(pts):
            kd.insert(p, i)
        kd.balance()
        for v in tgt.data.vertices:
            ds.append(kd.find(R @ (tgt.matrix_world @ v.co))[2])
        ds.sort()
        med = ds[len(ds) // 2]
        print(f"ALIGN try {deg:+4d}deg median={med * 1000:.1f}mm")
        if best is None or med < best[1]:
            best = (R, med, deg)
    return best


def transfer_weights(tgt, kd, W):
    names = sorted({n for w in W for n in w})
    for n in names:
        tgt.vertex_groups.new(name=n)
    vg = {g.name: g for g in tgt.vertex_groups}
    for v in tgt.data.vertices:
        _, i, _ = kd.find(tgt.matrix_world @ v.co)
        for n, w in W[i].items():
            vg[n].add([v.index], w, "REPLACE")
    return len(names)


def straighten(ebs, side, sgn):
    """上臂刚转到水平；肘、腕按 父向×子向 铰链轴拉直（不动 roll）。"""
    root = ebs.get(f"DEF-upper_arm.{side}")
    if root is None:
        return False
    names = []

    def walk(e):
        names.append(e.name)
        for c in e.children:
            walk(c)

    walk(root)
    orig = {n: ebs[n].matrix.copy() for n in names}
    tgtv = Vector((sgn, 0.0, 0.0))
    v = (root.tail - root.head).normalized()
    R = v.rotation_difference(tgtv).to_matrix().to_4x4()
    piv = root.head.copy()
    for n in names:
        ebs[n].matrix = (Matrix.Translation(piv) @ R @ Matrix.Translation(-piv)) @ orig[n]
    parent_dir = (root.tail - root.head).normalized()
    for seg in (f"DEF-forearm.{side}", f"DEF-hand.{side}"):
        b = ebs.get(seg)
        if b is None:
            continue
        v2 = (b.tail - b.head).normalized()
        ax = parent_dir.cross(v2)
        ang = parent_dir.angle(v2)
        if ax.length > 1e-6 and ang > math.radians(0.5):
            # 方向自检：镜像侧的叉积会反号，硬转会把角度翻倍（丛雨 29.5°→59°）。
            # 分别试 ±ang，取旋转后方向与父向夹角更小的那个。
            axn = ax.normalized()
            best_sign, best_err = 1.0, 9e9
            for sgn_rot in (1.0, -1.0):
                vv = Matrix.Rotation(sgn_rot * ang, 4, axn).to_3x3() @ v2
                err = vv.angle(parent_dir)
                if err < best_err:
                    best_err, best_sign = err, sgn_rot
            ang = ang * best_sign
            sub = []
            st = [b]
            while st:
                x = st.pop()
                sub.append(x.name)
                st.extend(x.children)
            orig2 = {n: ebs[n].matrix.copy() for n in sub}
            R2 = Matrix.Rotation(ang, 4, ax.normalized())
            p2 = b.head.copy()
            for n in sub:
                ebs[n].matrix = (Matrix.Translation(p2) @ R2 @ Matrix.Translation(-p2)) @ orig2[n]
        parent_dir = (b.tail - b.head).normalized()
    return True


def main():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    ap = argparse.ArgumentParser()
    ap.add_argument("--t-obj", default=None,
                    help="生成端无动作 T 姿 OBJ；省略则走 skeleton-only（网格已是 T、只有骨架折）")
    ap.add_argument("--rig", required=True, help="权重源 GLB（含骨架）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--rot", default="auto")
    ap.add_argument("--no-straighten", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="即使带动画也允许改 rest（改完旧 clip 全是错的）")
    ap.add_argument("--trim-mm", type=float, default=120.0,
                    help="删掉最长边超过该值的面（Tripo 的细毛刺），0 为不剪")
    ns = ap.parse_args(a)

    # bpy 独立运行从默认场景起步（Cube/Camera/Light），不清掉会被一起导出，
    # 那个 2m 的 Cube 还会挡在相机前面把渲染变成一片灰。
    bpy.ops.wm.read_factory_settings(use_empty=True)
    src, arm = read_rig(ns.rig)
    kd, W, pts = weight_tree(src)
    print(f"SRC verts={len(pts)} groups={len(src.vertex_groups)}")

    if ns.t_obj is None:
        # skeleton-only 只对"网格本来就是 T"成立。Tripo 有的件网格被摆过（芳乃臂 -54°），
        # 这类硬拉骨架会得到"骨头 T、手臂垂着"的假件，必须走 --t-obj 重绑。
        vs = [src.matrix_world @ v.co for v in src.data.vertices]
        xs = [p.x for p in vs]
        h = max(p.z for p in vs) - min(p.z for p in vs)
        half = max(abs(min(xs)), abs(max(xs)))
        ratio = half / h if h else 0.0
        print(f"TMESH halfwidth/height={ratio:.3f}")
        if bpy.data.actions and not ns.force:
            raise SystemExit(f"该件带 {len(bpy.data.actions)} 条动画，改 rest 会让旧 clip 全错；"
                             "确认要丢动画再加 --force")
        if ratio < 0.30:
            raise SystemExit(f"网格不是 T 姿（半展/身高 {ratio:.3f} < 0.30），请用 --t-obj 重绑")
        # skeleton-only：交付件网格本来就是 T（最近点中位 0.0mm），只是 rest 骨架折了。
        # 顶点不动、权重不动，只拉直骨架 —— 这种情况下"重绑"是纯风险。
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        for side, sgn in (("L", 1.0), ("R", -1.0)):
            straighten(arm.data.edit_bones, side, sgn)
        bpy.ops.object.mode_set(mode="OBJECT")
        print("SKELETON only straightened")
        bpy.ops.export_scene.gltf(filepath=ns.out, export_format="GLB", use_selection=False,
                                  export_animations=False,
                                  export_cameras=False, export_lights=False)
        print(f"EXPORTED {ns.out}")
        return

    tgt = import_t(ns.t_obj)
    print(f"TGT {tgt.name} verts={len(tgt.data.vertices)}")
    if ns.rot == "auto":
        R, med, deg = pick_alignment(tgt, pts)
    else:
        deg = int(ns.rot)
        R, med = Matrix.Rotation(math.radians(deg), 4, "Z"), float("nan")
    tgt.matrix_world = R @ tgt.matrix_world
    bpy.context.view_layer.update()
    print(f"ALIGN picked {deg:+d}deg median={med * 1000:.1f}mm")

    if ns.trim_mm > 0:
        bm = bmesh.new()
        bm.from_mesh(tgt.data)
        bad = [f for f in bm.faces
               if max((e.calc_length() for e in f.edges), default=0.0) * 1000 > ns.trim_mm]
        if bad:
            bmesh.ops.delete(bm, geom=bad, context="FACES")
        bm.to_mesh(tgt.data)
        bm.free()
        tgt.data.update()
        print(f"TRIM faces>{ns.trim_mm}mm removed={len(bad)}")

    n = transfer_weights(tgt, kd, W)
    print(f"WEIGHTS transferred groups={n}")

    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    if not ns.no_straighten:
        for side, sgn in (("L", 1.0), ("R", -1.0)):
            straighten(arm.data.edit_bones, side, sgn)
    bpy.ops.object.mode_set(mode="OBJECT")
    print("SKELETON straightened")

    tgt.parent = arm
    tgt.matrix_parent_inverse = arm.matrix_world.inverted()
    m = tgt.modifiers.new("Armature", "ARMATURE")
    m.object = arm
    # 旧网格、导入残留的小物件留着会一起导出，直接删
    bpy.data.objects.remove(src, do_unlink=True)
    for o in list(bpy.data.objects):
        if o.type == "MESH" and o is not tgt and len(o.data.vertices) < 1000:
            bpy.data.objects.remove(o, do_unlink=True)

    bpy.ops.export_scene.gltf(filepath=ns.out, export_format="GLB", use_selection=False,
                              export_animations=False,
                              export_cameras=False, export_lights=False)
    print(f"EXPORTED {ns.out}")


if __name__ == "__main__":
    main()
