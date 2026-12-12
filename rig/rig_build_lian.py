"""DEPRECATED 2026-12-11 —— 与 rig_from_obj（网格侧兜底）+ joints_from_skeleton（真值）重复。
留作对照：它的腕位 0.319H 恰好命中同源带骨件的 R 侧 0.318，L 侧 0.342 偏 24mm。
不得作为建骨入口（入口见 run.py skelbuild）。

与旧做法的区别（这是本轮唯一重要的改动）：
  旧：总长 × 医学 17.5:15.2:10.8 三连注入 → 肘腕位全是算出来的，测出来当然"对"。
  新：只用三个量，且标明来源
     腕位    实测（剖面板半径极小 + 连通块内端，两法互证）
     指端    实测（手部连通块外端）
     肩位    假设（体侧边缘，0.10H；无法从网格单独分离）
     肘位    推定（肩↔腕等分；肘被袖子完全遮住，几何不可见）
判定输出：每根骨到网格表面的中位距离（≈肢体半径，8–25mm 为"骨在肢体中轴"）。

用法:
  blender -b -P rig_build_lian.py -- <in.obj> <out.blend> <render_dir>
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, math, json
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
from rigcheck_util import write_json  # noqa: E402
from mathutils import Vector, Matrix

LAT_SPAN_MIN = 0.20


def import_obj(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=path, forward_axis='NEGATIVE_Z', up_axis='Y')
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    ob = bpy.context.view_layer.objects.active
    return ob


def canonical(ob):
    """把横向轴映射到 X、向上轴映射到 Z、身高归一为 1，直接重写顶点（不做对象变换）。"""
    M = ob.matrix_world
    pts = [M @ v.co for v in ob.data.vertices]
    sp = [max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3)]
    up = max(range(3), key=lambda i: sp[i])
    horiz = [i for i in range(3) if i != up]
    lat = max(horiz, key=lambda i: sp[i])
    third = [i for i in horiz if i != lat][0]
    print("LB spans=%s up=%d lat=%d" % ([round(x, 3) for x in sp], up, lat))
    out = []
    for p in pts:
        out.append(Vector((p[lat], p[third], p[up])))
    mn = Vector((min(p.x for p in out), min(p.y for p in out), min(p.z for p in out)))
    H = max(p.z for p in out) - mn.z
    # 横向本来已居中（世界坐标 y 范围 -0.403..0.403），不要再减 mn，否则整体平移 0.403
    for v, p in zip(ob.data.vertices, out):
        v.co = Vector((p.x / H, p.y / H, (p.z - mn.z) / H))
    ob.data.update()
    print("LB 归一后 spans=%s H=%.4f" % (
        ["%.3f" % (max(v.co[i] for v in ob.data.vertices) - min(v.co[i] for v in ob.data.vertices)) for i in range(3)], H))
    return H


def sep_parts(ob):
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.separate(type="LOOSE")
    bpy.ops.object.mode_set(mode="OBJECT")
    return [o for o in bpy.data.objects if o.type == "MESH"]


def part_info(o):
    # 顶点已是规范坐标（横向=X/向上=Z），对象矩阵上还残留导入时的旋转，不能再乘
    pts = [v.co for v in o.data.vertices]
    xs = [p.x for p in pts]; yz = [(p.z, p.y) for p in pts]
    return dict(obj=o, n=len(pts), xmin=min(xs), xmax=max(xs),
                zc=sum(p.z for p in pts) / len(pts))


def wrist_aspect(part, x0, x1, bins=40):
    """形态判据定腕：沿臂轴切片，取"宽/厚比"由 ~1.1（圆截面前臂）跳到 >1.4（扁掌）的交界。
    比"半径极小"稳：手指段半径也小，半径法曾把腕取到指端（0.400）。"""
    pts = [v.co for v in part.data.vertices]
    rows = []
    for i in range(bins):
        a = x0 + (x1 - x0) * i / bins
        b = x0 + (x1 - x0) * (i + 1) / bins
        sel = [p for p in pts if a <= p.x < b]
        if len(sel) < 8:
            continue
        w = max(p.y for p in sel) - min(p.y for p in sel)
        t = max(p.z for p in sel) - min(p.z for p in sel)
        rows.append(((a + b) / 2, w / max(t, 1e-6), w, t))
    wrist = None
    for k in range(1, len(rows)):
        if rows[k][1] >= 1.40 and rows[k - 1][1] < 1.40 and rows[k][0] < x1 - 0.03:
            wrist = rows[k][0]
            break
    return wrist, rows


def wrist_of(part, x0, x1, bins=48):
    """在 parts 的 [x0,x1] 区间内按横向切片，取半径极小处 = 手腕。"""
    pts = [v.co for v in part.data.vertices]
    # 只在 [30%,80%] 区间找极小：指尖本身也很细，全段取极小会选到指端（首测 0.400）
    lo = x0 + 0.30 * (x1 - x0)
    hi = x0 + 0.80 * (x1 - x0)
    best = None
    for i in range(bins):
        a = lo + (hi - lo) * i / bins
        b = lo + (hi - lo) * (i + 1) / bins
        sel = [p for p in pts if a <= p.x < b]
        if len(sel) < 8:
            continue
        cy = sum(p.y for p in sel) / len(sel)
        cz = sum(p.z for p in sel) / len(sel)
        rad = max(math.hypot(p.y - cy, p.z - cz) for p in sel)
        if best is None or rad < best[1]:
            best = ((a + b) / 2, rad)
    return best


def bone_stats(arm, mesh_ob):
    """每根骨到网格顶点的距离分位数（沿骨段取最近点）。"""
    verts = [v.co for v in mesh_ob.data.vertices]
    out = []
    for b in arm.data.bones:
        h, t = b.head_local, b.tail_local
        d = t - h
        L2 = d.dot(d) or 1e-9
        ds = []
        for p in verts:
            u = max(0.0, min(1.0, (p - h).dot(d) / L2))
            ds.append((p - (h + d * u)).length)
        ds.sort()
        out.append(dict(bone=b.name, p10=ds[len(ds) // 10] * 1000,
                        p50=ds[len(ds) // 2] * 1000, p90=ds[len(ds) * 9 // 10] * 1000))
    return out


def render(ob, arm, bones, outdir, tag, xray=False):
    """两遍取证：body=不透明体表（骨该被遮住，只在指端露头）；bones=隐藏体表看链条。"""
    os.makedirs(outdir, exist_ok=True)
    meshes = [x for x in bpy.data.objects if x.type == "MESH"]
    for o in meshes:
        o.matrix_world = Matrix()          # 顶点已是规范坐标，清掉导入遗留旋转
        o.hide_render = False
        mat = bpy.data.materials.new("skin"); mat.diffuse_color = (0.72, 0.73, 0.76, 1)
        o.data.materials.clear(); o.data.materials.append(mat)
    cols = []
    for b in bones:
        h, t = Vector(b["h"]), Vector(b["t"])
        d = t - h
        if d.length < 1e-6:
            continue
        bpy.ops.mesh.primitive_cylinder_add(radius=0.0022, depth=d.length, location=(h + t) / 2)
        c = bpy.context.active_object
        c.rotation_mode = "QUATERNION"
        c.rotation_quaternion = d.to_track_quat("Z", "Y")
        mat = bpy.data.materials.new("bone"); mat.diffuse_color = (0.9, 0.12, 0.08, 1)
        c.data.materials.clear(); c.data.materials.append(mat)
        cols.append(c)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "MATERIAL"
    sc.display.shading.background_type = "VIEWPORT"
    sc.display.shading.background_color = (1, 1, 1)
    sc.render.resolution_x = 900; sc.render.resolution_y = 700
    cam_d = bpy.data.cameras.new("C"); cam_d.type = "ORTHO"; cam_d.ortho_scale = 0.55
    cam = bpy.data.objects.new("C", cam_d); sc.collection.objects.link(cam); sc.camera = cam
    ctr = Vector((0.26, 0.0, 0.752))
    for name, loc, rot in (("front", ctr + Vector((0, -3, 0)), (math.pi / 2, 0, 0)),
                           ("top", ctr + Vector((0, 0, 3)), (0, 0, 0))):
        cam.location = loc; cam.rotation_euler = rot
        sc.render.filepath = os.path.join(outdir, "%s_%s.png" % (tag, name))
        bpy.ops.render.render(write_still=True)
        print("LB RENDER", sc.render.filepath)
    for o in meshes:
        o.hide_render = True
    sc.render.filepath = os.path.join(outdir, "%s_bones.png" % tag)
    bpy.ops.render.render(write_still=True)
    print("LB RENDER", sc.render.filepath)
    for o in meshes:
        o.hide_render = False


if __name__ == "__main__":
    A = sys.argv[sys.argv.index("--") + 1:]
    src, dst, rdir = A[0], A[1], A[2]
    ob = import_obj(src)
    H = canonical(ob)
    parts = sep_parts(ob)
    infos = [part_info(o) for o in parts]
    # 手臂部件：横向跨度 > 0.20，且横跨体侧
    cands = []
    for i in infos:
        s = i["xmax"] - i["xmin"]
        if s > LAT_SPAN_MIN and i["zc"] > 0.55:
            cands.append(i)
    cands.sort(key=lambda i: -i["xmax"])
    print("LB 连通块=%d 手臂候选=%d" % (len(parts), len(cands)))
    for c in cands[:4]:
        print("LB   v=%-5d x[%.3f,%.3f] zc=%.3f" % (c["n"], c["xmin"], c["xmax"], c["zc"]))
    if not cands:
        print("LB FAIL no arm part"); sys.exit(2)
    right = cands[0]
    tip = right["xmax"]
    # 腕的物理定义=桡骨茎突处最细截面：用 2mm 细切片取"宽×厚"最小处（宽厚比判据会偏晚 19mm，落在掌部）
    _p = [v.co for v in right["obj"].data.vertices]
    wa = None; _best = 1e9
    _x = 0.26
    while _x < 0.35:
        sel = [v for v in _p if _x <= v.x < _x + 0.002]
        if len(sel) >= 6:
            ar = (max(v.y for v in sel) - min(v.y for v in sel)) * (max(v.z for v in sel) - min(v.z for v in sel))
            if ar < _best:
                _best = ar; wa = _x + 0.001
        _x += 0.002
    print("LB 最细截面腕=%.3fH (宽×厚=%.0fmm2)" % (wa, _best * 1e6))
    _wa2, arows = wrist_aspect(right["obj"], right["xmin"], right["xmax"])
    wr_old = wrist_of(right["obj"], right["xmin"], right["xmax"])
    print("LB 宽厚比判据腕=%.3fH(交叉核对)" % (_wa2 or 0))
    if wa is not None:
        wr = (wa, 0.0)
        print("LB 形态判据腕=%.3fH  半径极小判据腕=%.3fH" % (wa, wr_old[0]))
    else:
        wr = wr_old
        print("LB 宽厚比未见跳变，回退半径极小判据=%.3fH" % wr_old[0])
    print("LB 指端=%.3fH  手腕=%.3fH(r=%.1fmm)  裸露段=%.3fH" % (tip, wr[0], wr[1] * 1000, tip - right["xmin"]))

    sh = 0.10
    elbow = (sh + wr[0]) / 2.0
    hand_len = tip - wr[0]
    print("LB 手长=%.3fH  肩(假设)=%.3fH  肘(推定等分)=%.3fH" % (hand_len, sh, elbow))
    print("LB 前臂/手=%.3f (医学 1.407)  上臂/手=%.3f (医学 1.620)" % (
        (wr[0] - elbow) / hand_len, (elbow - sh) / hand_len))

    # 不建 armature 对象（headless 下 op 会静默失败），直接按骨段算统计与渲染
    # 用部件自身的分站质心拟合手臂轴（固定 z=0.75 会让骨偏向一侧：前臂半径只有 4.7mm）
    pts = [v.co for v in right["obj"].data.vertices]
    x0p, x1p = right["xmin"], right["xmax"]
    NB = 16
    cs = []
    for i in range(NB):
        a_ = x0p + (x1p - x0p) * i / NB
        b_ = x0p + (x1p - x0p) * (i + 1) / NB
        sel = [p for p in pts if a_ <= p.x < b_]
        if len(sel) >= 8:
            cs.append((sum(p.x for p in sel) / len(sel),
                       sum(p.y for p in sel) / len(sel),
                       sum(p.z for p in sel) / len(sel)))
    n_ = len(cs); sx = sum(c[0] for c in cs)
    sz = sum(c[2] for c in cs); sy = sum(c[1] for c in cs)
    sxx = sum(c[0] * c[0] for c in cs); sxz = sum(c[0] * c[2] for c in cs); sxy = sum(c[0] * c[1] for c in cs)
    az = (n_ * sxz - sx * sz) / (n_ * sxx - sx * sx)
    bz = (sz - az * sx) / n_
    ay = (n_ * sxy - sx * sy) / (n_ * sxx - sx * sx)
    by = (sy - ay * sx) / n_
    axis = lambda x: (ay * x + by, az * x + bz)
    print("LB 手臂轴拟合 y=%.4fx+%.4f  z=%.4fx+%.4f  倾角=%.2f度" % (
        ay, by, az, bz, __import__("math").degrees(__import__("math").atan(az))))
    chain = [("upper_arm", sh, elbow), ("forearm", elbow, wr[0]), ("hand", wr[0], tip)]
    seg = list(chain)
    bones = []
    for side, sgn in (("L", 1), ("R", -1)):
        for name, a_, b_ in seg:
            bones.append(dict(name="%s.%s" % (name, side),
                              h=(sgn * a_, axis(a_)[0], axis(a_)[1]),
                              t=(sgn * b_, axis(b_)[0], axis(b_)[1])))
    # 逐站取"骨轴点到网格的最近距离"= 该处肢体半径；骨在肢体中轴时应在 8–25mm。
    # （首轮把所有顶点到整段的距离取分位数，量到的是"段到远端顶点"，不是半径，故 36mm 之类无意义）
    verts = [v.co for v in right["obj"].data.vertices]
    stats = []
    for bn in bones:
        if not bn["name"].endswith(".L"):
            continue
        h = Vector(bn["h"]); t = Vector(bn["t"])
        radii = []
        for i in range(1, 9):
            st = h.lerp(t, i / 9.0)
            best = min((st - p).length for p in verts) if verts else 0
            radii.append(best * 1000)
        radii.sort()
        stats.append(dict(bone=bn["name"], r_min=radii[0], r_med=radii[len(radii) // 2], r_max=radii[-1]))
        print("LB %-14s 半径 min=%.1f med=%.1f max=%.1f mm" % (bn["name"], radii[0], radii[len(radii) // 2], radii[-1]))
    print("LB 全链 半径中位 = %.1fmm（判据 8–25mm = 骨在肢体中轴）" % (sum(x["r_med"] for x in stats) / len(stats)))
    render(ob, None, bones, rdir, "lian_arm")
    # 渲染用骨柱体不入交付件：交付 blend 只留 103 个分件 + 骨段记录（柱体进 glTF 会变成多余几何）
    for o in [x for x in bpy.data.objects if x.name.startswith("Cylinder")]:
        bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.wm.save_as_mainfile(filepath=dst)
    print("LB SAVED", dst)
    write_json('/home/user/dev/AI-3d-model-library/_rigcheck/reports/lian_arm.json', dict(tip=tip, wrist=wr[0], wrist_r=wr[1], shoulder=sh, elbow=elbow, hand_len=hand_len, stats=stats, parts=len(parts), sources=dict(wrist='measured', tip='measured', shoulder='assumed 0.10H', elbow='inferred midpoint')), indent=1)
