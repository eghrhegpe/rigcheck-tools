"""skirt_spring_probe.py — 裙骨接 VRM SpringBone 后的动态读数 + 取证图

    blender -b --factory-startup -P skirt_spring_probe.py -- <spring.blend> <outdir> \
        [SPRING=0|1] [FRAMES=72] [SHOTS=1] [TAG=x]

做什么
  · 清掉原有 action / NLA，从 T-pose 起手（Tripo 出件自带动作，不清会把弹簧带着乱跑）；
  · 排一段固定动作：静置 → L_Thigh 抬 70° → 保持 → 放下（裙"被腿推"的工况）；
  · 逐帧 dump 裙件顶点世界坐标 + 8 条链末节尾端世界坐标；
  · SPRING=1 时 `spring_bone1.enable_animation=True`，物理真的在 Blender 里跑。

读什么
  · `drop_mm`：第 1 帧到稳态的垂落（重力真的在跑的证据，不是 0 就说明链接上了）；
  · `disp_mm`：抬腿过程中顶点相对 rest 的最大位移；
  · `lag_f`：抬腿峰值帧与裙位移峰值帧的差（滞后多少帧）；
  · 同一段动作跑 SPRING=0 / 1 两遍，两套顶点序列相减 = 弹簧在这套动作里贡献了多少。

注意
  · 弹簧只推**骨骼**，不推顶点；顶点位移是"被推的骨带着蒙皮走"的结果；
  · 交付件的碰撞体只有 coll_head / coll_chest / coll_waist（躯干），**腿上一个都没有**；
    probe 文档过去写的「大腿 capsule r=0.055」在交付件里不存在。要加用 spring_add_thigh_colliders.py
    （两趟：group 引用按 uuid 在加载时解析，一趟不生效）。
  · 加了大腿碰撞体也只把点数减半、深度不降、裙位移涨到 100mm+（u2-spring-shells.md 实测表）；
    腿穿裙归绑定层，弹簧层不负责贴合。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, math, json
import numpy as np
from mathutils import Vector

import pen_ruler as pl          # noqa: E402  穿透唯一尺子（裙侧）
from units_contract import waist_z  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:]
src, outd = argv[0], argv[1]


def arg(name, default):
    import os as _o, sys as _s
    from core.cli import opt
    return opt(argv, name, default, eq=True)


SPRING = arg("SPRING", 1)
FRAMES = arg("FRAMES", 72)
SHOTS = arg("SHOTS", 1)
TAG = arg("TAG", "s")
os.makedirs(outd, exist_ok=True)

if SPRING:
    import addon_utils
    addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
sc.render.fps = 24
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]

# ── 清动作：Tripo 件自带 action，留着就等于弹簧在跟一段陌生动画跑 ──
if arm.animation_data:
    arm.animation_data.action = None
    for tr in list(arm.animation_data.nla_tracks):
        arm.animation_data.nla_tracks.remove(tr)
for pb in arm.pose.bones:
    pb.matrix_basis.identity()

if SPRING:
    sb = arm.data.vrm_addon_extension.spring_bone1
    if not len(sb.springs):
        print("SKIRT_SPRING_FAIL blend 里没有 spring 链（先 hair_spring.py SAVE_BLEND=1）")
        raise SystemExit(2)
    sb.enable_animation = True
    sk = [s for s in sb.springs if s.name.startswith("SKIRT")]
    print("SKIRT_SPRING chains=%d joints=%d colliders=%d"
          % (len(sk), sum(len(s.joints) for s in sk), len(sb.colliders)))

PARTNAMES = [x for x in (os.environ.get("PART") or "tripo_part_7,tripo_part_4").split(",") if x]
LEGNAMES = [n for n in ("tripo_part_1", "tripo_part_2") if n in bpy.data.objects]
PEN_STEP = max(1, int(os.environ.get("PEN_STEP", "2")))
skirt = bpy.data.objects[PARTNAMES[0]]
PARTS = [(bpy.data.objects[n], n) for n in PARTNAMES if n in bpy.data.objects]
# 上衣件的裙区：只量 z ≤ 0.54 那一带（整件会把袖子/躯干算进位移）
BAND = {}
for ob, nm in PARTS:
    if nm != PARTNAMES[0]:
        _wz = waist_z()
        BAND[nm] = np.array([(ob.matrix_world @ v.co).z <= _wz for v in ob.data.vertices])

# ── 动作：抬腿 70°（L_Thigh 局部 +X = 前抬）──
DEG = float(arg("DEG", os.environ.get("DEG", "70")))   # CLI DEG= 优先；过去只读环境变量，传参静默失效
th = arm.pose.bones["L_Thigh"]
th.rotation_mode = "XYZ"
RAMP = int(os.environ.get("RAMP", "22"))          # f12 → f12+RAMP 抬到 DEG
HOLD = int(os.environ.get("HOLD", "18"))          # 保持到这里再放下
KEYS = [(1, 0), (12, 0), (12 + RAMP, DEG), (12 + RAMP + HOLD, DEG), (FRAMES, 0)]
print("SKIRT_TIMING ramp=%df hold=%df end=%df v_mean=%.1fdeg/s"
      % (RAMP, HOLD, FRAMES, DEG / max(1, RAMP) * 24.0))
AXIS = os.environ.get("AXIS", "local_x")   # local_x=旧口径（斜前下）；hip=绕世界 -Y 真髋屈伸
if AXIS == "hip":
    from mathutils import Matrix, Vector
    _M = (arm.matrix_world @ arm.data.bones["L_Thigh"].matrix_local).to_3x3()
    _ax = (_M.inverted() @ Vector((0, -1, 0))).normalized()
    th.rotation_mode = "QUATERNION"
    for f, deg in KEYS:
        th.rotation_quaternion = Matrix.Rotation(math.radians(deg), 4, _ax).to_quaternion()
        th.keyframe_insert("rotation_quaternion", frame=f)
    print("SKIRT_AXIS hip (world -Y)")
else:
    for f, deg in KEYS:
        th.rotation_euler[0] = math.radians(deg)
        th.keyframe_insert("rotation_euler", index=0, frame=f)
    print("SKIRT_AXIS local_x")
sc.frame_start, sc.frame_end = 1, FRAMES

TIPS = [b.name for b in arm.data.bones if b.name.endswith("-2") and b.name.startswith("SKIRT")]
if not TIPS:                       # 原件（未建裙骨）也要能跑，只量顶点
    TIPS = ["__none__"]
print("SKIRT_TIPS %d %s" % (len(TIPS), TIPS[:3]))

dg = bpy.context.evaluated_depsgraph_get()


def snap(f):
    sc.frame_set(f)
    dg.update()
    ev = skirt.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    v = np.array([(mw @ x.co)[:] for x in me.vertices], dtype=np.float64)
    ev.to_mesh_clear()
    # 其它件（如外裙所在的上衣件）只取裙带
    for ob2, nm2 in PARTS[1:]:
        ev2 = ob2.evaluated_get(dg)
        m2 = ev2.to_mesh()
        mw2 = ev2.matrix_world
        w2 = np.array([(mw2 @ x.co)[:] for x in m2.vertices], dtype=np.float64)
        ev2.to_mesh_clear()
        v = np.vstack([v, w2[BAND[nm2]]])
    tips = {}
    for bn in TIPS:
        pb = arm.pose.bones.get(bn)
        tips[bn] = (np.array((arm.matrix_world @ pb.tail)[:], dtype=np.float64)
                    if pb else np.zeros(3))
    return v, tips


# 第 0 步：尺子体检（PREFLIGHT=1 才开；默认关，避免老资产直接跑不动）
if os.environ.get("PREFLIGHT", "0") == "1":
    try:
        import pen_preflight as _pf
        _names = [nm for _, nm in PARTS]
        if not _pf.check(_names):
            print("SKIRT_PREFLIGHT FAIL 数据不可信：先焊成单壳再量（components/duplicate_verts 见上）")
            sys.exit(1)
    except ImportError as e:
        print("SKIRT_PREFLIGHT SKIP %s" % e)

verts, tips, pen_curve = [], [], []
_legF, _legV, _pl = [], [], []
N0 = len(bpy.data.objects[PARTNAMES[0]].data.vertices)
_prev = None
for f in range(1, FRAMES + 1):
    if os.environ.get("ANGLOG") == "1":
        sc.frame_set(f)
        _a = math.degrees(th.rotation_euler[0])
        if _prev is not None:
            print("SKIRT_ANG f=%d a=%.2f v=%.2f" % (f, _a, _a - _prev))
        _prev = _a
    v, t = snap(f)
    verts.append(v)
    tips.append([t[bn] for bn in TIPS])
    # 逐帧穿透（腿每帧都在动，BVH 必须重建；尺子与 render_matrix / pen_over_anim 同一把）
    if LEGNAMES and os.environ.get("PEN", "1") == "1":
        _trees = [pl.closed(bpy.data.objects[n], arm) for n in LEGNAMES]
        if os.environ.get("DUMP_GEOM") == "1":
            # 存原始求值几何 + 当帧髋平面；闭合化（焊/切/补洞）留到离线重做，
            # 因为焊点数量会随变形变化，在线存闭合体会破坏数组形状
            for _n in LEGNAMES:
                _ob = bpy.data.objects[_n]
                _ev = _ob.evaluated_get(dg)
                _me = _ev.to_mesh()
                _mw = _ev.matrix_world
                _legV.append(np.array([(_mw @ x.co)[:] for x in _me.vertices], dtype=np.float64))
                if len(_legF) < len(LEGNAMES):
                    _legF.append(np.array([list(p.vertices) for p in _me.polygons], dtype=object))
                _ev.to_mesh_clear()
                _h, _d = pl.thigh_plane(_n, arm)
                _pl.append((list(_h), list(_d)))
        _q = v[::PEN_STEP]
        _d = np.array([pl.hit_depth(_trees, Vector(q)) for q in _q]) * 1000.0
        _rec = {"f": f, "n": int((_d > 2.0).sum()), "max_mm": round(float(_d.max()), 2)}
        if os.environ.get("PEN_POS"):
            _top = np.argsort(_d)[-3:][::-1]
            _rec["deep"] = [[round(float(_q[i][k]), 4) for k in range(3)] + [round(float(_d[i]), 2)]
                            for i in _top if _d[i] > 1.0]
        pen_curve.append(_rec)
        if os.environ.get("PEN_VERBOSE"):
            print("SKIRT_PEN f=%d n=%d max=%.1f" % (f, int((_d > 2.0).sum()), float(_d.max())))
V = np.array(verts)                    # (F, n, 3)
T = np.array(tips)                     # (F, k, 3)

rest = V[0]
drop = float(np.linalg.norm(V[-1] - V[0], axis=1).max() * 1000.0)
disp = np.linalg.norm(V - rest[None], axis=2) * 1000.0   # (F, n)
peak_v = int(disp.max(axis=1).argmax())
Td = np.linalg.norm(T - T[0][None], axis=2)            # (F, k) 每帧每链末节位移
peak_t = int(Td.max(axis=1).argmax())
# ── 二段细化（REFINE=1）：先粗扫定位窗口，再对窗口帧做全量重测 ──
if os.environ.get("REFINE") == "1" and pen_curve and LEGNAMES:
    _trees = [pl.closed(bpy.data.objects[n], arm) for n in LEGNAMES]
    _win = {r["f"] for r in pen_curve if r["n"] > 0}
    _win |= {f + d for f in list(_win) for d in (-1, 1) if 1 <= f + d <= FRAMES}
    print("REFINE window=%d frames %s" % (len(_win), sorted(_win)))
    _best = (0, 0.0, 0)
    for f in sorted(_win):
        v, _ = snap(f)
        d = np.array([pl.hit_depth(_trees, Vector(q)) for q in v]) * 1000.0
        n = int((d > 2.0).sum())
        for r in pen_curve:
            if r["f"] == f:
                r["n_coarse"], r["max_coarse"] = r["n"], r["max_mm"]
                r["n"], r["max_mm"] = n, round(float(d.max()), 2)
                break
        if float(d.max()) > _best[1]:
            _best = (f, float(d.max()), n)
    print("REFINE exact peak_f=%d max=%.2fmm n=%d" % _best)

# ── 分段统计：抬腿段 / 保持段 / 回落段 ──
if pen_curve:
    _seg = (("抬腿", 12, 12 + RAMP), ("保持", 12 + RAMP, 12 + RAMP + HOLD),
            ("回落", 12 + RAMP + HOLD, FRAMES))
    for _nm, _a, _b in _seg:
        _rs = [r for r in pen_curve if _a <= r["f"] <= _b]
        if not _rs:
            continue
        _act = [r for r in _rs if r["n"] > 0]
        print("SKIRT_SEG %s f%d-%d peak=%.1fmm n_max=%d 有穿透帧=%d/%d 宽度=%d帧 Σn=%d"
              % (_nm, _a, _b, max(r["max_mm"] for r in _rs), max(r["n"] for r in _rs),
                 len(_act), len(_rs), len(_act), sum(r["n"] for r in _rs)))

print("SKIRT_READ spring=%d drop_mm=%.2f disp_max_mm=%.2f vpeak_f=%d tip_disp_max_mm=%.2f tpeak_f=%d"
      % (SPRING, drop, float(disp.max()), peak_v + 1,
         float(Td.max() * 1000.0), peak_t + 1))
for i, (ob2, nm2) in enumerate(PARTS):
    lo = 0 if i == 0 else sum(len(x.data.vertices) if False else 0 for _ in ())
    print("SKIRT_PART %s verts_in_stat=%d" % (nm2, (len(ob2.data.vertices) if i == 0 else int(BAND[nm2].sum()))))
np.savez_compressed(os.path.join(outd, "skirt_spring_%s.npz" % TAG),
                    V=V, T=T, tips=np.array(TIPS), keys=np.array(KEYS))
if pen_curve:
    _pk = max(pen_curve, key=lambda r: (r["n"], r["max_mm"]))
    print("SKIRT_PEN spring=%d peak_f=%d n=%d max=%.1fmm (step=%d)" % (
        SPRING, _pk["f"], _pk["n"], _pk["max_mm"], PEN_STEP))
    with open(os.path.join(outd, "pen_%s.json" % TAG), "w", encoding="utf-8") as fh:
        json.dump({"spring": SPRING, "deg": DEG, "peak": _pk, "curve": pen_curve}, fh, indent=1)

# ── 动态穿模：保持帧上按 z 带×方位格比半径（腿在裙外 = 腿 r > 裙 r + 2mm）──
if os.environ.get("POKE", "0") == "1":
    sc.frame_set(int(KEYS[3][0]))
    dg2 = bpy.context.evaluated_depsgraph_get()
    legsP = []
    for ln in ("tripo_part_1", "tripo_part_2"):
        lo = bpy.data.objects[ln]
        ev2 = lo.evaluated_get(dg2)
        m2 = ev2.to_mesh()
        mw2 = ev2.matrix_world
        legsP.append(np.array([(mw2 @ x.co)[:] for x in m2.vertices]))
        ev2.to_mesh_clear()
    legsP = np.vstack(legsP)
    skP = []
    for nm in ("tripo_part_7", "tripo_part_4"):
        ob3 = bpy.data.objects[nm]
        ev3 = ob3.evaluated_get(dg2)
        m3 = ev3.to_mesh()
        mw3 = ev3.matrix_world
        arr = np.array([(mw3 @ x.co)[:] for x in m3.vertices])
        ev3.to_mesh_clear()
        if nm == "tripo_part_4":      # 只取裙带（rest z ≤ 0.545）
            r3 = np.array([(ob3.matrix_world @ x.co).z for x in ob3.data.vertices])
            arr = arr[r3 <= 0.545]
        skP.append(arr)
    skP = np.vstack(skP)
    bins, worst = 0, 0.0
    for k in range(3):
        z0, z1 = (0.455, 0.480, 0.505)[k], (0.480, 0.505, 0.530)[k]
        ms = (skP[:, 2] >= z0) & (skP[:, 2] < z1)
        ml = (legsP[:, 2] >= z0) & (legsP[:, 2] < z1)
        if ms.sum() < 12 or ml.sum() < 12:
            continue
        aS = (np.degrees(np.arctan2(skP[ms, 1], skP[ms, 0])) + 360) % 360
        rS = np.hypot(skP[ms, 0], skP[ms, 1])
        aL = (np.degrees(np.arctan2(legsP[ml, 1], legsP[ml, 0])) + 360) % 360
        rL = np.hypot(legsP[ml, 0], legsP[ml, 1])
        for b in range(72):
            lo_, hi_ = b * 5.0, (b + 1) * 5.0
            sb = rS[(aS >= lo_) & (aS < hi_)]
            lb = rL[(aL >= lo_) & (aL < hi_)]
            if not len(sb) or not len(lb):
                continue
            d = float(lb.max() - sb.max())
            if d > 0.002:
                bins += 1
                worst = max(worst, d * 1000.0)
    print("POKE_AT_HOLD deg=%.0f bins=%d max=%.2fmm" % (DEG, bins, worst))

# ── 尺子校准（PEN_VALIDATE=1）：hit_depth vs depth_fast 同点对比 ──
if os.environ.get("PEN_VALIDATE") == "1" and LEGNAMES:
    import time as _tm
    _trees = [pl.closed(bpy.data.objects[n], arm) for n in LEGNAMES]
    _vf = int(os.environ.get("VALIDATE_F", "32"))
    sc.frame_set(_vf)
    dg.update()
    _v, _ = snap(_vf)
    _q = _v[::max(1, len(_v) // 400)]
    _t0 = _tm.time()
    _slow = np.array([pl.hit_depth(_trees, Vector(q)) for q in _q]) * 1000.0
    _t1 = _tm.time()
    _fast = np.array([pl.depth_fast(_trees, Vector(q)) for q in _q]) * 1000.0
    _t2 = _tm.time()
    _hit = _slow > 0.01
    _fhit = _fast > 0.01
    _dis = int((_hit != _fhit).sum())
    _err = np.abs(_slow - _fast)[_hit & _fhit]
    print("PEN_VALIDATE f=%d n=%d slow=%.2fs fast=%.2fs speedup=%.1fx 内外不一致=%d(%.1f%%) "
          "共同命中点深度误差 max=%.2f p95=%.2f mm"
          % (_vf, len(_q), _t1 - _t0, _t2 - _t1, (_t1 - _t0) / max(1e-6, _t2 - _t1),
             _dis, 100.0 * _dis / len(_q), float(_err.max()) if len(_err) else 0.0,
             float(np.percentile(_err, 95)) if len(_err) else 0.0))

# ── 受力场染色（PFIELD=1）：峰值帧逐顶点穿深 → 顶点色 + 三视 + 接触量 ──
if os.environ.get("PFIELD") in ("1", "2") and LEGNAMES:
    import json as _json
    _trees = [pl.closed(bpy.data.objects[n], arm) for n in LEGNAMES]
    # 1) 先扫一遍（PEN_STEP 采样）定峰值帧
    _pf, _pn, _pm = 1, -1, 0.0
    for f in range(1, FRAMES + 1):
        _v, _ = snap(f)
        _q = _v[::PEN_STEP]
        _d = np.array([pl.hit_depth(_trees, Vector(q)) for q in _q]) * 1000.0
        if float(_d.max()) > _pm:
            _pm, _pf = float(_d.max()), f
    sc.frame_set(_pf)
    dg.update()
    # 2) 峰值帧全量：逐顶点穿深 + 顶点面积 + 顶点色
    stats = []
    DEEP = []
    for ob, nm in PARTS:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        mw = ev.matrix_world
        P = np.array([(mw @ x.co)[:] for x in me.vertices], dtype=np.float64)
        idx = np.arange(len(me.vertices)) if nm == PARTNAMES[0] else np.where(BAND[nm])[0]
        D = np.zeros(len(me.vertices))
        for i in idx[::1]:
            D[i] = pl.hit_depth(_trees, Vector(P[i])) * 1000.0
        # 顶点面积（面面积三等分累加）
        A = np.zeros(len(me.vertices))
        for poly in me.polygons:
            a = poly.area / max(1, len(poly.vertices))
            for vi in poly.vertices:
                A[vi] += a
        emb = float((np.clip(D, 0, None) * A).sum())   # mm*m^2：接触区「需外推的体积」原始量
        _m = D > 2.0
        _a = float(A[_m].sum()); _ad = float((D[_m] * A[_m]).sum())
        DEEP.append((nm, [(P[i][0], P[i][1], P[i][2], float(D[i])) for i in idx if D[i] > 2.0]))
        stats.append({"obj": nm, "n_mark": int(len(idx)), "max_mm": round(float(D.max()), 2),
                      "n_over2": int((D > 2.0).sum()), "n_over10": int((D > 10.0).sum()),
                      "area_cm2": round(_a * 1e4, 2),
                      "mean_depth_mm": round(_ad / _a, 2) if _a > 0 else 0.0,
                      "push_vol_mm3": round(_ad * 1000.0, 1)})
        # 顶点色：0mm 蓝 → 5mm 黄 → 10mm+ 红
        col = ob.data.color_attributes.get("PENF") or ob.data.color_attributes.new("PENF", "FLOAT_COLOR", "POINT")
        for i in range(len(me.vertices)):
            t = min(1.0, D[i] / 10.0)
            r = min(1.0, 1.6 * t); g = max(0.0, min(1.0, 1.6 * (1.0 - abs(t - 0.5) * 2.0)))
            b = max(0.0, 1.0 - 2.2 * t)
            if nm != PARTNAMES[0] and not BAND[nm][i]:
                r = g = b = 0.55
            col.data[i].color = (r, g, b, 1.0)
        ev.to_mesh_clear()
    _pfj = os.path.join(outd, "pfield.json")
    with open(_pfj + ".tmp", "w", encoding="utf-8") as fh:
        _json.dump({"peak_f": _pf, "deg": DEG, "src": os.path.basename(bpy.data.filepath),
                    "parts": stats}, fh, indent=1)
    os.replace(_pfj + ".tmp", _pfj)
    print("PFIELD peak_f=%d %s" % (_pf, " ".join("%s max=%.1f n>2=%d n>10=%d area=%.1fcm2 meanD=%.1f pushV=%.0fmm3"
          % (s0["obj"], s0["max_mm"], s0["n_over2"], s0["n_over10"], s0["area_cm2"],
             s0["mean_depth_mm"], s0["push_vol_mm3"]) for s0 in stats)))
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "FLAT"; sh.color_type = "VERTEX"; sh.show_shadows = False; sh.show_cavity = True
    sc.render.resolution_x, sc.render.resolution_y = 700, 880
    for o in bpy.data.objects:
        if o.type == "MESH":
            o.hide_render = o.name not in ("tripo_part_7", "tripo_part_4", "tripo_part_1", "tripo_part_2")
    cd = bpy.data.cameras.new("pc"); cd.type = "ORTHO"; cd.ortho_scale = 0.72
    cam2 = bpy.data.objects.new("pc", cd); sc.collection.objects.link(cam2); sc.camera = cam2
    for vn, loc, rot in (("front", (0, -2, 0.52), (math.pi / 2, 0, 0)),
                         ("side", (2, 0, 0.52), (math.pi / 2, 0, math.pi / 2)),
                         ("back", (0, 2, 0.52), (math.pi / 2, 0, math.pi))):
        cam2.location = loc; cam2.rotation_euler = rot
        sc.render.filepath = os.path.join(outd, "pfield_%s_f%02d.png" % (vn, _pf))
        bpy.ops.render.render(write_still=True)
    if os.environ.get("PFIELD") == "2":
        import bmesh as _bm
        me_all = bpy.data.meshes.new("dotme"); ob_dot = bpy.data.objects.new("dots", me_all)
        bm = _bm.new(); col = {}
        for nm, rows in DEEP:
            for (x, y, z, d) in rows:
                bmesh_ball = _bm.ops.create_uvsphere(bm, u_segments=8, v_segments=6, radius=0.0016)
                for vv in bmesh_ball.get("verts", []):
                    vv.co += Vector((x, y, z))
        _bm.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(me_all); bm.free()
        ob_dot.color = (0.95, 0.1, 0.1, 1)
        sc.collection.objects.link(ob_dot)
        for nm in ("tripo_part_7", "tripo_part_4"):
            if nm in bpy.data.objects:
                bpy.data.objects[nm].hide_render = True
        print("PFIELD_DOTS %d" % len(me_all.vertices))
        cd2 = bpy.data.cameras.new("zc"); cd2.type = "ORTHO"; cd2.ortho_scale = 0.30
        cz = bpy.data.objects.new("zc", cd2); sc.collection.objects.link(cz); sc.camera = cz
        for vn, loc, rot in (("frontz", (0, -2, 0.50), (math.pi / 2, 0, 0)),
                             ("sidez", (2, 0, 0.50), (math.pi / 2, 0, math.pi / 2))):
            cz.location = loc; cz.rotation_euler = rot
            sc.render.filepath = os.path.join(outd, "dots_%s_f%02d.png" % (vn, _pf))
            bpy.ops.render.render(write_still=True)

# ── 取证图：静置 / 抬腿峰值 / 放下 ──
if SHOTS:
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "STUDIO"
    sh.color_type = "OBJECT"
    sh.show_shadows = False
    sh.show_cavity = True
    sc.render.resolution_x, sc.render.resolution_y = 720, 900
    sc.render.film_transparent = False
    skirt.color = (0.92, 0.42, 0.46, 1)
    for nm, col in (("tripo_part_1", (0.62, 0.66, 0.72)), ("tripo_part_2", (0.62, 0.66, 0.72)),
                    ("tripo_part_4", (0.70, 0.78, 0.90)), ("tripo_part_3", (0.84, 0.82, 0.80))):
        if nm in bpy.data.objects:
            bpy.data.objects[nm].color = (*col, 1)
    for o in bpy.data.objects:
        if o.type == "MESH":
            o.hide_render = o.name not in ("tripo_part_7", "tripo_part_1", "tripo_part_2",
                                           "tripo_part_4", "tripo_part_3")
    cam_d = bpy.data.cameras.new("c")
    cam_d.type = "ORTHO"
    cam_d.ortho_scale = 0.78
    cam = bpy.data.objects.new("c", cam_d)
    sc.collection.objects.link(cam)
    sc.camera = cam
    views = {"front": ((0, -2, 0.62), (math.pi / 2, 0, 0)),
             "side": ((2, 0, 0.62), (math.pi / 2, 0, math.pi / 2))}
    for f in (1, int(KEYS[2][0]) + 8, int(KEYS[3][0]) + 4):
        sc.frame_set(f)
        for vn, (loc, rot) in views.items():
            cam.location = loc
            cam.rotation_euler = rot
            sc.render.filepath = os.path.join(outd, "%s_s%d_f%02d_%s.png" % (TAG, SPRING, f, vn))
            bpy.ops.render.render(write_still=True)
    print("SKIRT_SHOTS %s" % outd)
if os.environ.get("TIPSJSON") == "1":
    import json as _j
    _tj = os.path.join(outd, "tips_s%d.json" % SPRING)
    with open(_tj + ".tmp", "w", encoding="utf-8") as fh:
        _j.dump({"spring": SPRING, "deg": DEG, "frames": FRAMES,
                 "tips": [{k: [round(float(x), 5) for x in v] for k, v in tf.items()} for tf in tips]}, fh)
    print("TIPSJSON %s" % os.path.join(outd, "tips_s%d.json" % SPRING))
if os.environ.get("DUMP_GEOM") == "1" and _legV:
    _npz = os.path.join(outd, "geom.npz")
    np.savez_compressed(_npz, V=np.array(verts), T=np.array(tips),
                        **{"legV%d" % i: np.array([_legV[k] for k in range(i, len(_legV), len(LEGNAMES))])
                           for i in range(len(LEGNAMES))},
                        **{"legF%d" % i: np.array([np.array(f, dtype=np.int64) for f in _legF[i]], dtype=object)
                           for i in range(len(_legF))},
                        plane=np.array(_pl, dtype=np.float64).reshape(len(verts), len(LEGNAMES), 2, 3),
                        n0=np.array([N0]), deg=np.array([DEG]), ramp=np.array([RAMP]),
                        hold=np.array([HOLD]))
    print("GEOM_DUMP %s frames=%d" % (_npz, len(verts)))
print("SKIRT_DONE")
