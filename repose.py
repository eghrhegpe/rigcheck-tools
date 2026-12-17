"""repose.py — 把 Tripo 的重摆姿态换成「T 姿静态件 + 裸 DEF 骨架」的干净绑定。

两种病，两种修法（2026-12-06 全库扫描得出，判据见 TMESH）：

  A 网格本来就是 T，只有 rest 骨架折着（半展/身高 ≥ 0.30）
    → skeleton-only：只拉直骨架，顶点与权重一个字节不动，蕴含不变量可断言。
  B 网格本身被摆过（< 0.30）
    → 拿生成端无动作 OBJ 重绑：四角度试对齐 → 最近顶点整条迁权重 → 拉直 → 绑定。

产物一次出三份（缺一不可，见 docs：GLB 是交付口径，blend 是视觉联审口径）：
  out.glb            交付/探针口径
  out.blend          给 bind_views / pose_shot / bind_gate 吃（它们只吃 .blend）
  out.manifest.json  源 sha、顶点/权重哈希、前后审计、去毛刺数——账本只认这份

用法：
    python bpyenv repose.py -- --rig <权重源.glb> --out /abs/out-T.glb        # A 类
    python bpyenv repose.py -- --t-obj <T姿.obj> --rig <glb> --out ...        # B 类

为什么不再 join（2026-12-06 修正）：join 会把 N 件焊成一件，G1「最大件占比」直接红，
`views --preset parts` 也渲不出一件一色——那是把「拆件的假绿」换成「合并的假绿」。
"""
import argparse
import hashlib
import json
import math
import struct
import sys
import time
from pathlib import Path

import bpy
import bmesh  # 必须在 bpy 之后：bmesh/mathutils 是 bpy 启动时注册的内建模块
from mathutils import Matrix, Vector, kdtree
sys.path.insert(0, str(Path(__file__).resolve().parent))
from core.weight import group_name_map  # noqa: E402

ROTS = (90, -90, 180, 0)
REPOSE_REV = "2026-12-06e"
ALIGN_SUSPECT_MM = 15.0


def _fail(msg: str) -> "NoReturn":
    """业务拒绝一律 rc=2：`SystemExit(字符串)` 的退出码是 1，而 run.py 只把 rc≥2 当失败，
    deliver 会拿这条当成功（toollint/systemexit-str）。消息走 stderr，stdout 只留读数。"""
    print(msg, file=sys.stderr)
    raise SystemExit(2)


# ---------------------------------------------------------------- 读入
def _reset_scene():
    """bpy 独立运行从默认场景起步（Cube/Camera/Light）。
    不清掉会被导出，那个 2m 的 Cube 还会挡在相机前把渲染变成一片灰（实测两轮才找到）。"""
    bpy.ops.wm.read_factory_settings(use_empty=True)


def read_rig(glb):
    """读权重源：返回 (网格对象列表, 骨架对象)。不 join。"""
    bpy.ops.import_scene.gltf(filepath=str(glb))
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        _fail("权重源里没有骨架")
    arm = max(arms, key=lambda a: len(a.data.bones))
    meshes = [o for o in bpy.data.objects
              if o.type == "MESH" and len(o.data.vertices) > 100
              and any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
    if not meshes:
        _fail("权重源里没有挂在该骨架上的网格")
    return meshes, arm


def import_t(path):
    # 只认这次新进来的对象：之前版本把所有 MESH 当候选，会把权重源的网格一起删掉，
    # B 类重绑到 export 前就 ReferenceError（芳乃私服实测）。
    before = set(bpy.data.objects)
    bpy.ops.wm.obj_import(filepath=str(path))
    cand = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    if not cand:
        _fail("T 姿 OBJ 里没有网格")
    big = max(cand, key=lambda o: len(o.data.vertices))
    # OBJ 里常混着原点处的小方块/球（±1m），留着会把成品包围盒撑成 1m³
    for o in cand:
        if o is not big:
            bpy.data.objects.remove(o, do_unlink=True)
    return big


# ---------------------------------------------------------------- 判据与哈希
def tmesh_ratio(objs):
    """半展 / 身高。Tripo 归一化到 1m 高，手臂水平时 ≈0.37，垂手 ≈0.16～0.23。"""
    pts = [o.matrix_world @ v.co for o in objs for v in o.data.vertices]
    h = max(p.z for p in pts) - min(p.z for p in pts)
    half = max(abs(min(p.x for p in pts)), abs(max(p.x for p in pts)))
    return (half / h if h else 0.0), h


def mesh_hash(objs):
    """顶点坐标哈希：skeleton-only 前后必须逐字节相同（这是「网格没动」的唯一硬证据）。"""
    h = hashlib.sha256()
    for o in sorted(objs, key=lambda x: x.name):
        h.update(o.name.encode())
        for v in o.data.vertices:
            w = o.matrix_world @ v.co
            h.update(struct.pack("<3f", round(w.x, 6), round(w.y, 6), round(w.z, 6)))
    return h.hexdigest()[:16]


def weight_hash(objs):
    """权重表哈希：组名 + 每个顶点的 (组, 权重)。bpy 的顶点序稳定，可直接比。"""
    h = hashlib.sha256()
    for o in sorted(objs, key=lambda x: x.name):
        h.update(o.name.encode())
        names = group_name_map(o)
        for n in sorted(names.values()):
            h.update(n.encode())
        for v in o.data.vertices:
            for g in sorted(v.groups, key=lambda x: x.group):
                h.update(f"{names[g.group]}:{round(g.weight, 6)}".encode())
    return h.hexdigest()[:16]


def joints_count(objs):
    return sum(len(o.vertex_groups) for o in objs)


def audit(arm):
    """复用 pose_audit 的判词函数（一处口径，别抄第二份）。"""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "pose_audit", str(Path(__file__).resolve().parent / "pose_audit.py"))
    pa = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pa)
    return pa.measure_armature(arm)


# ---------------------------------------------------------------- 权重搬迁
def weight_source(objs):
    """把若干网格的世界坐标顶点汇成一张 KD，附带 (对象, 顶点号) 反查表。"""
    pts, back, W = [], [], []
    for o in objs:
        names = group_name_map(o)
        for v in o.data.vertices:
            pts.append(o.matrix_world @ v.co)
            back.append((o, v.index))
            W.append({names[g.group]: g.weight for g in v.groups if g.weight > 1e-4})
    kd = kdtree.KDTree(len(pts))
    for i, p in enumerate(pts):
        kd.insert(p, i)
    kd.balance()
    return kd, W


def pick_alignment(tgt, kd):
    best = None
    for deg in ROTS:
        R = Matrix.Rotation(math.radians(deg), 4, "Z")
        ds = []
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


# ---------------------------------------------------------------- 骨架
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
            # 镜像侧叉积反号：硬转会 29.5°→59°（实测）。试 ±ang 取更贴近父向的那个。
            axn = ax.normalized()
            best_sign, best_err = 1.0, 9e9
            for s in (1.0, -1.0):
                vv = Matrix.Rotation(s * ang, 4, axn).to_3x3() @ v2
                err = vv.angle(parent_dir)
                if err < best_err:
                    best_err, best_sign = err, s
            ang = ang * best_sign
            sub = []
            st = [b]
            while st:
                x = st.pop()
                sub.append(x.name)
                st.extend(x.children)
            orig2 = {n: ebs[n].matrix.copy() for n in sub}
            R2 = Matrix.Rotation(ang, 4, axn)
            p2 = b.head.copy()
            for n in sub:
                ebs[n].matrix = (Matrix.Translation(p2) @ R2 @ Matrix.Translation(-p2)) @ orig2[n]
        parent_dir = (b.tail - b.head).normalized()
    return True


def trim_burrs(objs, mm):
    removed = 0
    for o in objs:
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bad = [f for f in bm.faces
               if max((e.calc_length() for e in f.edges), default=0.0) * 1000 > mm]
        if bad:
            bmesh.ops.delete(bm, geom=bad, context="FACES")
            removed += len(bad)
        bm.to_mesh(o.data)
        bm.free()
        o.data.update()
    return removed


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- 主流程
def main():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    ap = argparse.ArgumentParser()
    ap.add_argument("--rig", required=True, help="权重源 GLB")
    ap.add_argument("--t-obj", default=None,
                    help="生成端无动作 T 姿 OBJ；省略则 skeleton-only")
    ap.add_argument("--out", required=True, help="输出 .glb（同名 .blend/.manifest.json 一起出）")
    ap.add_argument("--rot", default="auto")
    ap.add_argument("--no-straighten", action="store_true")
    ap.add_argument("--trim-mm", type=float, default=None,
                    help="剪最长边>该值的面；默认 A 类不剪（剪面就是改网格）、B 类 120")
    ap.add_argument("--force", action="store_true", help="带动画也允许改 rest")
    ap.add_argument("--allow-noncanon", action="store_true",
                    help="审计没转 T 也允许导出（默认拒，防假绿）")
    ap.add_argument("--force-align", action="store_true",
                    help="对齐中位距离超阈值也继续（默认拒，防配错 T 件）")
    ap.add_argument("--no-blend", action="store_true", help="只出 glb（默认出 blend）")
    ns = ap.parse_args(a)

    t0 = time.time()
    out = Path(ns.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    blend_out = out.with_suffix(".blend")
    man_out = out.with_suffix(".manifest.json")

    _reset_scene()
    meshes, arm = read_rig(ns.rig)
    src_verts = sum(len(o.data.vertices) for o in meshes)
    src_bones = len(arm.data.bones)
    ratio0, height = tmesh_ratio(meshes)
    h_mesh0, h_w0 = mesh_hash(meshes), weight_hash(meshes)
    a0 = audit(arm)
    print(f"SRC verts={src_verts} meshes={len(meshes)} bones={src_bones} "
          f"groups={joints_count(meshes)} half/h={ratio0:.3f}")
    print(f"HASH before mesh={h_mesh0} weights={h_w0}")
    print(f"AUDIT before {a0['verdict']} pitch={a0['pitch']:+.1f} "
          f"elbow={a0['elbow']:+.1f} wrist={a0['wrist']:+.1f}")

    mode = "skeleton-only" if ns.t_obj is None else "rebind"
    tgt = None
    trim_removed = 0
    # A 类的卖点就是「网格一个字节没动」，所以默认不剪；要剪就显式给，此时不再断言不变量。
    trim_mm = ns.trim_mm if ns.trim_mm is not None else (120.0 if mode == "rebind" else 0.0)

    if mode == "skeleton-only":
        if ratio0 < 0.30:
            _fail(f"网格不是 T 姿（半展/身高 {ratio0:.3f} < 0.30），请用 --t-obj 重绑")
        if bpy.data.actions and not ns.force:
            _fail(f"该件带 {len(bpy.data.actions)} 条动画，改 rest 会让旧 clip 全错；"
                             "确认要丢动画再加 --force")
        if trim_mm > 0:
            trim_removed = trim_burrs(meshes, trim_mm)
            print(f"TRIM faces>{trim_mm}mm removed={trim_removed}（已改网格，不变量不再成立）")
    else:
        src_mats = [sl.material for o in meshes for sl in o.material_slots if sl.material]
        src_tex = len({n.image.name for m in src_mats if m.use_nodes
                       for n in m.node_tree.nodes if n.type == "TEX_IMAGE" and n.image})
        kd, W = weight_source(meshes)
        tgt = import_t(ns.t_obj)
        print(f"TGT {tgt.name} verts={len(tgt.data.vertices)}")
        if ns.rot == "auto":
            R, med, deg = pick_alignment(tgt, kd)
        else:
            deg, med = int(ns.rot), float("nan")
            R = Matrix.Rotation(math.radians(deg), 4, "Z")
        tgt.matrix_world = R @ tgt.matrix_world
        bpy.context.view_layer.update()
        print(f"ALIGN picked {deg:+d}deg median={med * 1000:.1f}mm")
        if ns.rot == "auto" and med * 1000 > ALIGN_SUSPECT_MM and not ns.force_align:
            _fail(f"ALIGN_SUSPECT 中位 {med * 1000:.1f}mm > {ALIGN_SUSPECT_MM}mm："
                             "T 件与权重源很可能不是同一套衣服/同一版网格（复核后再 --force-align）")
        if trim_mm > 0:
            trim_removed = trim_burrs([tgt], trim_mm)
        n = transfer_weights(tgt, kd, W)
        print(f"WEIGHTS transferred groups={n}")
        # 材质跟着网格走：OBJ 侧通常只有 mtl、贴图在权重源里；不迁就是白模（实测 0 张贴图）
        if src_mats:
            tgt.data.materials.clear()
            for m in src_mats:
                tgt.data.materials.append(m)
            print(f"MATERIALS carried {len(src_mats)} slot / {src_tex} tex")
        else:
            print("MATERIALS none（源网格没有材质，输出会是白模）")
        # 旧网格留着会一起导出（可能已被 import_t 的清理带走，先判存活）
        for o in list(meshes):
            if o.name in bpy.data.objects:
                bpy.data.objects.remove(o, do_unlink=True)
        meshes = [tgt]

    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    if not ns.no_straighten:
        for side, sgn in (("L", 1.0), ("R", -1.0)):
            straighten(arm.data.edit_bones, side, sgn)
    bpy.ops.object.mode_set(mode="OBJECT")
    print("SKELETON straightened")

    if mode == "rebind":
        tgt.parent = arm
        tgt.matrix_parent_inverse = arm.matrix_world.inverted()
        tgt.modifiers.new("Armature", "ARMATURE").object = arm

    h_mesh1, h_w1 = mesh_hash(meshes), weight_hash(meshes)
    a1 = audit(arm)
    print(f"HASH after  mesh={h_mesh1} weights={h_w1}")
    print(f"AUDIT after  {a1['verdict']} pitch={a1['pitch']:+.1f} "
          f"elbow={a1['elbow']:+.1f} wrist={a1['wrist']:+.1f}")

    if a1["verdict"] != "T" and not ns.allow_noncanon:
        # 骨名不匹配时 straighten 会静默 no-op（或 --no-straighten），此时仍会照常导出：
        # 实测 exit 0 + NONCANON 的假绿。默认拒。
        _fail(f"审计未转 T（{a1['verdict']} pitch={a1['pitch']:+.1f}）："
                         "多半是 DEF-upper_arm/forearm/hand 名字对不上；确认要这份再加 --allow-noncanon")

    # skeleton-only 的不变量：网格与权重必须一个字节没动。这是「只动骨架」的硬证据。
    if mode == "skeleton-only" and trim_removed == 0 and (h_mesh0 != h_mesh1 or h_w0 != h_w1):
        _fail(f"不变量破坏：skeleton-only 改了网格或权重 "
                         f"(mesh {h_mesh0}->{h_mesh1}, weights {h_w0}->{h_w1})")

    bpy.ops.export_scene.gltf(filepath=str(out), export_format="GLB", use_selection=False,
                              export_animations=False, export_cameras=False, export_lights=False)
    if not ns.no_blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(blend_out))

    manifest = {
        "tool": "repose", "rev": REPOSE_REV, "mode": mode,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "src": str(Path(ns.rig).resolve()), "src_sha256": sha_file(ns.rig),
        "t_obj": str(Path(ns.t_obj).resolve()) if ns.t_obj else None,
        "verts": sum(len(o.data.vertices) for o in meshes),
        "meshes": len(meshes), "bones": src_bones, "groups": joints_count(meshes),
        "height_m": round(height, 4), "half_h_before": round(ratio0, 4),
        "audit_before": a0, "audit_after": a1,
        "hash_before": {"mesh": h_mesh0, "weights": h_w0},
        "hash_after": {"mesh": h_mesh1, "weights": h_w1},
        "invariant_ok": (h_mesh0 == h_mesh1 and h_w0 == h_w1),
        "invariant_checked": mode == "skeleton-only" and trim_removed == 0,
        "trim_faces_removed": trim_removed,
        "textures": len({n.image.name for m in (meshes[0].data.materials if meshes else [])
                         if m and m.use_nodes for n in m.node_tree.nodes
                         if n.type == "TEX_IMAGE" and n.image}),
        "seconds": round(time.time() - t0, 1),
        "out": {"glb": str(out), "blend": None if ns.no_blend else str(blend_out)},
    }
    man_out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"EXPORTED {out}")
    if not ns.no_blend:
        print(f"EXPORTED {blend_out}")
    print(f"MANIFEST {man_out}")


if __name__ == "__main__":
    main()
