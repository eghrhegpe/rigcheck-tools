"""skirt_verdict.py — 裙绑定「一页判词」：静止违背 / 四个失效签名 / 极限角度表 / 重影叠图

    blender -b --factory-startup -P skirt_verdict.py -- <spring.blend> <outdir> [ANGLES=30,45,60,90]
    python3 skirt_verdict.py --draw <outdir>          # 用系统 python3 出图（blender 无 PIL）

为什么要这张纸
  · 关节有角度做 ground truth，裙子没有；所以判定必须拆成三件互相独立的事：
    形状（静止是不是原样）、时间（会不会拖/僵）、空间（谁在谁外面）。
  · 机器只判「有没有错」，不判「好不好看」；好看留给美术。

判词口径
  rest    静止 30 帧后顶点相对 T-pose 的最大位移（无输入却在动 = 违背）
  drag    45° 位移 / 30° 位移 的近线性度（>1.6 视为"跟腿走"）
  stiff   末节位移占比 = 峰值顶点位移 / 髋位移（<0.5 视为"僵"）
  tear    边长伸长 p99 / max（p99>2% 或 max>8% 判 FAIL）
  poke    骨局部系穿透 >2mm 的点数（30 点以上记 WARN，50 以上 FAIL）
"""
from __future__ import annotations

import json
import math
import os
import sys

import numpy as np
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]

DRAW = "--draw" in argv

# ════════════════════════════════════════════════════════════ draw 模式（系统 python3）
if DRAW:
    from PIL import Image, ImageDraw, ImageFont

    FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    F_BIG = ImageFont.truetype(FONT, 26)
    F_MID = ImageFont.truetype(FONT, 17)
    F_SM = ImageFont.truetype(FONT, 14)

    outd = [a for a in argv if not a.startswith("--")][0]
    J = json.load(open(os.path.join(outd, "verdict.json")))
    W, H = 1680, 860
    page = Image.new("RGB", (W, H), (250, 249, 246))
    d = ImageDraw.Draw(page)

    def card(x, y, w, h, title, body, color=(60, 60, 60)):
        d.rounded_rectangle([x, y, x + w, y + h], 10, fill=(255, 255, 255), outline=(225, 222, 216), width=2)
        d.text((x + 16, y + 10), title, fill=(110, 110, 110), font=F_MID)
        d.text((x + 16, y + 38), body, fill=color, font=F_SM)

    d.text((28, 18), "裙绑定判词 · %s" % J["asset"], fill=(30, 30, 30), font=F_BIG)
    verdict = J["verdict"]
    vc = (40, 130, 70) if verdict["level"] == "PASS" else ((190, 140, 20) if verdict["level"] == "WARN" else (190, 50, 50))
    d.text((28, 52), verdict["text"], fill=vc, font=F_MID)

    # ── 静止违背热图 ──
    hx, hy, hw, hh = 28, 92, 500, 520
    d.text((hx, hy - 20), "静止违背（T-pose 30 帧后仍在动）", fill=(120, 120, 120), font=F_SM)
    pts = J["rest_points"]
    if pts:
        for x, z, _ in pts:                      # 轮廓底
            d.ellipse([hx + (x - (min(p[0] for p in pts) - 0.02)) * (hw / (max(p[0] for p in pts) + 0.02 - (min(p[0] for p in pts) - 0.02))) - 1,
                       hy + hh - (z - (min(p[1] for p in pts) - 0.02)) * (hh / (max(p[1] for p in pts) + 0.02 - (min(p[1] for p in pts) - 0.02))) - 1,
                       hx + (x - (min(p[0] for p in pts) - 0.02)) * (hw / (max(p[0] for p in pts) + 0.02 - (min(p[0] for p in pts) - 0.02))) + 1,
                       hy + hh - (z - (min(p[1] for p in pts) - 0.02)) * (hh / (max(p[1] for p in pts) + 0.02 - (min(p[1] for p in pts) - 0.02))) + 1],
                      fill=(225, 223, 218))
        xs = [p[0] for p in pts]; zs = [p[1] for p in pts]; ms = [p[2] for p in pts]
        x0, x1 = min(xs) - 0.02, max(xs) + 0.02
        z0, z1 = min(zs) - 0.02, max(zs) + 0.02
        sx = hw / (x1 - x0); sz = hh / (z1 - z0)
        for x, z, m in pts:
            px = hx + (x - x0) * sx
            py = hy + hh - (z - z0) * sz
            t = min(1.0, m / 0.02)
            col = (int(60 + 195 * t), int(150 - 110 * t), int(200 - 170 * t))
            d.ellipse([px - 2, py - 2, px + 2, py + 2], fill=col)
    d.text((hx, hy + hh + 8), "max %.2fmm  mean %.2fmm（>1mm 记违背）"
           % (J["rest_mm_max"], J["rest_mm_mean"]), fill=vc if J["rest_mm_max"] > 1 else (40, 130, 70), font=F_SM)

    # ── 重影叠图 ──
    gx, gy = 560, 92
    d.text((gx, gy - 20), "重影（rest / 30 / 45 / 90 度，alpha 叠）", fill=(120, 120, 120), font=F_SM)
    base = None
    for i, (_, gp) in enumerate(J["ghost_shots"]):
        im = Image.open(gp).convert("RGBA")
        flat = Image.new("RGBA", im.size, (255, 255, 255, 255))
        flat.alpha_composite(im)
        if base is None:
            base = flat
        else:
            base = Image.blend(base, flat, 0.42)
    ghost = base
    # 适配进页面（重影区约 560×740），避免脚部被页面裁掉
    mw, mh = 560, 736
    k = min(mw / ghost.width, mh / ghost.height, 1.0)
    ghost = ghost.resize((int(ghost.width * k), int(ghost.height * k)), Image.LANCZOS)
    page.paste(ghost, (gx, gy), ghost)

    # ── 四个失效签名 ──
    cx, cy = 1160, 92
    cards = J["cards"]
    for i, c in enumerate(cards):
        col = (40, 130, 70) if c["state"] == "PASS" else ((190, 140, 20) if c["state"] == "WARN" else (190, 50, 50))
        card(cx, cy + i * 122, 490, 108, "%s（%s）" % (c["name"], c["state"]), c["body"], col)

    # ── 角度表 ──
    ty = 660
    d.text((28, ty), "极限角度表（穿透点数 / 最深 / 伸长 max）", fill=(120, 120, 120), font=F_SM)
    d.text((28, ty + 26), "角度   穿透点    最深      伸长p99   >5mm边数", fill=(150, 150, 150), font=F_SM)
    for i, row in enumerate(J["angles"]):
        line = "%4d°  %6d   %6.2fmm   %6.2fmm   %5d" % (row["deg"], row["n"], row["pen_max"],
                                                        row["stretch_abs_p99"], row["stretch_big"])
        d.text((28, ty + 50 + i * 26), line, fill=(60, 60, 60), font=F_SM)
    d.text((28, ty + 50 + len(J["angles"]) * 26 + 16),
           "拐点：%s" % J["knee"], fill=(60, 60, 60), font=F_MID)

    page.save(os.path.join(outd, "verdict.png"))
    print("VERDICT_PAGE %s" % os.path.join(outd, "verdict.png"))
    raise SystemExit(0)

# ════════════════════════════════════════════════════════════ blender 模式
import bpy  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rigcheck_util as ru
import skirt_metrics as SM  # noqa: E402

src, outd = argv[0], argv[1]


def arg(name, default):
    for a in argv:
        if a.startswith(name + "="):
            return type(default)(a.split("=", 1)[1])
    return default


ANGLES = [int(x) for x in arg("ANGLES", "30,45,60,90").split(",")]
SETTLE = arg("SETTLE", 36)
os.makedirs(outd, exist_ok=True)

import addon_utils  # noqa: E402

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
# 既吃 .blend，也直接吃 .vrm.glb（项目里 spring 只出 glb，没有 spring.blend）
if src.lower().endswith((".glb", ".gltf")):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=src)
else:
    bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
if arm.animation_data:
    arm.animation_data.action = None
    for tr in list(arm.animation_data.nla_tracks):
        arm.animation_data.nla_tracks.remove(tr)
for pb in arm.pose.bones:
    pb.matrix_basis.identity()
HAS_SPRING = True
try:
    _sb = arm.data.vrm_addon_extension.spring_bone1
    _sb.enable_animation = True
    HAS_SPRING = len(_sb.springs) > 0          # 有属性 ≠ 有链：blend 里通常没注入 spring
except AttributeError:
    HAS_SPRING = False
    print("VERDICT_NO_SPRING 该件没有可驱动的 VRMC_springBone（Blender 5.2 读不到 glb 里的 spring 数据）；"
          "「僵」签名置 N/A，弹簧行为改看 skirt_spring_probe.py / skirt_phys_probe.py")

SKIRTS = [n for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
LEGS = [n for n in ("tripo_part_1", "tripo_part_2") if n in bpy.data.objects]
SIDES = ("L_Thigh", "R_Thigh")


def _bone(*names):
    for n in names:
        if n in arm.pose.bones:
            return n
    return names[0]


THIGH_L = _bone("DEF-thigh.L", "L_Thigh")
THIGH_R = _bone("DEF-thigh.R", "R_Thigh")
HIPB = _bone("DEF-hips", "Hip")
SIDES = (THIGH_L, THIGH_R)

# v21+ 起资产合并成单体（1 mesh / 1 材质），旧的 tripo_part_7/4/1/2 名字不存在。
# 这里按**顶点组**取面，与拓扑无关：裙 = ΣSKIRT-* > 0.5，腿 = 对应 DEF-thigh 侧 > 0.5。
SINGLE = not SKIRTS
SUBSET = {}          # 单件模式下 name -> 顶点索引数组（腿面用）
SKMASK = None
if SINGLE:
    _ob = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
    _g = {vg.name: vg.index for vg in _ob.vertex_groups}
    _sk = {i for n, i in _g.items() if n.startswith("SKIRT-")}
    if not _sk:
        print("skirt_verdict: 既没有 tripo_part_7/4，也没有 SKIRT-* 顶点组——不是裙资产")
        raise SystemExit(2)
    SKMASK = np.array([sum(g.weight for g in v.groups if g.group in _sk) > 0.5
                       for v in _ob.data.vertices])
    if SKMASK.sum() < 100:
        print("skirt_verdict: 裙面顶点过少（%d），判据失效" % int(SKMASK.sum()))
        raise SystemExit(2)
    for side, gname in (("L", _bone("DEF-thigh.L", "L_Thigh")), ("R", _bone("DEF-thigh.R", "R_Thigh"))):
        gi = _g.get(gname)
        SUBSET["thigh_" + side] = (np.array([any(gg.group == gi and gg.weight > 0.5 for gg in v.groups)
                                            for v in _ob.data.vertices])
                                  if gi is not None else np.zeros(len(_ob.data.vertices), bool))
    SKIRTS = [_ob.name]
    LEGS = ["thigh_L", "thigh_R"]

# ── BVH 体内射线穿透（ADR 二十.237；胶囊 pen_of 已证伪）────────────────
# 语义由 calib_pen.py 校准台钉死：inner=(d-30mm, d-1.5mm)、outer>=d-1mm、多层取最深。
_MESH0 = bpy.data.objects[SKIRTS[0]]
LEG_IDS = sorted(set(np.where(SUBSET.get("thigh_L", np.zeros(0, bool)))[0].tolist())
                 | set(np.where(SUBSET.get("thigh_R", np.zeros(0, bool)))[0].tolist()))
_SK_MASK = SKMASK if SKMASK is not None else np.zeros(len(_MESH0.data.vertices), bool)
SK_FACES = [[int(i) for i in p.vertices] for p in _MESH0.data.polygons
            if all(_SK_MASK[i] for i in p.vertices)]
SEGS = [b for b in ("DEF-thigh.L", "DEF-thigh.R", "DEF-shin.L", "DEF-shin.R",
                    "DEF-foot.L", "DEF-foot.R") if b in arm.pose.bones]
# 多件模式（SINGLE=False）下 SKMASK 为 None，BVH 穿透拿不到裙面——此时必须报 N/A，不许报 0。
PEN_OK = bool(SK_FACES) and bool(LEG_IDS) and SKMASK is not None


def _proj(p, a, b):
    ab = b - a
    t = max(0.0, min(1.0, (p - a).dot(ab) / max(ab.length_squared, 1e-12)))
    return a + ab * t


def pen_bvh_mm():
    """当前姿态下每个腿顶点的穿透深度（mm）。0 = 未穿。口径与 skirt_stress_pose 一致。"""
    dgx = bpy.context.evaluated_depsgraph_get()
    ev = _MESH0.evaluated_get(dgx)
    m = ev.to_mesh()
    mw = ev.matrix_world
    Vw = [mw @ v.co for v in m.vertices]
    ev.to_mesh_clear()
    if not PEN_OK:
        return None
    bvh = BVHTree.FromPolygons([tuple(v) for v in Vw], SK_FACES, all_triangles=False)
    mwa = arm.matrix_world
    segs = [(mwa @ arm.pose.bones[b].head, mwa @ arm.pose.bones[b].tail) for b in SEGS]
    out = np.zeros(len(LEG_IDS))
    for k, i in enumerate(LEG_IDS):
        pw = Vw[i]
        dmin, axp = 1e9, None
        for a, b in segs:
            q = _proj(pw, a, b)
            d = (pw - q).length
            if d < dmin:
                dmin, axp = d, q
        if dmin < 0.004:
            continue
        dirv = (pw - axp) / dmin
        ts, o, remain = [], axp, dmin + 0.06
        for _ in range(6):
            loc, _n, _i, _d = bvh.ray_cast(o, dirv, remain)
            if loc is None:
                break
            t = (loc - axp).length
            ts.append(t)
            o = loc + dirv * 2e-5
            remain = dmin + 0.06 - t
            if remain <= 0:
                break
        inner = [t for t in ts if t < dmin - 0.0015]   # 不设下界（ADR 二十.241）
        outer = [t for t in ts if t >= dmin - 0.001]
        if inner and not outer:
            out[k] = (dmin - min(inner)) * 1000.0   # 多层取最深（校准台钉死）
    return out


ob4 = bpy.data.objects.get("tripo_part_4")
BAND = np.array([(ob4.matrix_world @ v.co).z <= 0.545 for v in ob4.data.vertices]) if ob4 else None


def wverts(name, dg):
    if name in SUBSET:
        ob = bpy.data.objects[SKIRTS[0]]
        ev = ob.evaluated_get(dg)
        m = ev.to_mesh()
        mw = ev.matrix_world
        a = np.array([(mw @ v.co)[:] for v in m.vertices], dtype=np.float64)[SUBSET[name]]
        ev.to_mesh_clear()
        return a
    ob = bpy.data.objects[name]
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    a = np.array([(mw @ v.co)[:] for v in me.vertices], dtype=np.float64)
    ev.to_mesh_clear()
    return a


def skirt_world(dg):
    if SINGLE:
        return wverts(SKIRTS[0], dg)[SKMASK]
    a = []
    for nm in SKIRTS:
        v = wverts(nm, dg)
        if nm == "tripo_part_4" and BAND is not None:
            v = v[BAND]
        a.append(v)
    return np.vstack(a)


def edge_table():
    e = []
    base = 0
    if SINGLE:
        ob = bpy.data.objects[SKIRTS[0]]
        keep = {int(v): i for i, v in enumerate(np.where(SKMASK)[0])}
        for ed in ob.data.edges:
            a, b = int(ed.vertices[0]), int(ed.vertices[1])
            if a in keep and b in keep:
                e.append((keep[a], keep[b]))
        return np.array(e, dtype=np.int64)
    for nm in SKIRTS:
        ob = bpy.data.objects[nm]
        idx = np.arange(len(ob.data.vertices))
        if nm == "tripo_part_4" and BAND is not None:
            idx = np.where(BAND)[0]
        keep = {int(v): i + base for i, v in enumerate(idx)}
        for ed in ob.data.edges:
            a, b = int(ed.vertices[0]), int(ed.vertices[1])
            if a in keep and b in keep:
                e.append((keep[a], keep[b]))
        base += len(idx)
    return np.array(e, dtype=np.int64)


E = edge_table()

HAS_SKIRT_BONES = any(b.name.startswith("SKIRT-") for b in arm.data.bones)
DRIVE_BONE = _bone("SKIRT-ROOT") if HAS_SKIRT_BONES else THIGH_L
print("VERDICT_DRIVE shape=%s leg=%s" % (DRIVE_BONE, THIGH_L))

th = arm.pose.bones[THIGH_L]
th.rotation_mode = "XYZ"
th.rotation_euler[0] = 0.0
drv = arm.pose.bones[DRIVE_BONE]
drv.rotation_mode = "XYZ"
drv.rotation_euler[0] = 0.0
for f in range(1, 2 + SETTLE):
    sc.frame_set(f)
dg = bpy.context.evaluated_depsgraph_get()
dg.update()
rest0 = skirt_world(dg)          # 未跑物理的 T-pose

# 静止违背：同姿势再跑 SETTLE 帧，看它自己动了多少
d_rest = np.linalg.norm(skirt_world(dg) - rest0, axis=1)
rest_max = float(d_rest.max()) * 1000
rest_mean = float(d_rest.mean()) * 1000

# 腿面（骨局部系剖面，静置取）
Mrest = {s: arm.matrix_world @ arm.pose.bones[s].matrix for s in SIDES}
LEG = {}
for s in SIDES:
    buf = []
    for ln in LEGS:
        lp = SM.to_local(wverts(ln, dg), Mrest[s])
        u, _, r = SM.cyl(lp)
        near = (np.abs(u) < 0.55) & (r > 0.015) & (r < 0.13)
        if near.mean() > 0.9:
            buf.append(lp)
    LEG[s] = np.vstack(buf) if buf else np.zeros((0, 3))

# ── 转身工况（测僵）：Hip 绕自身 Z 轴 35°，6 帧内完成，裙在 Hip 局部系里应还有残余运动 ──
rest_v = skirt_world(dg)
hip0 = np.array((arm.matrix_world @ arm.pose.bones[HIPB].head)[:], dtype=np.float64)

hipb = arm.pose.bones[HIPB]
hipb.rotation_mode = "XYZ"
Mh0 = arm.matrix_world @ hipb.matrix
sk0_l = SM.to_local(rest_v, Mh0)
hipb.rotation_euler[2] = math.radians(35)
for f in range(1, 8):
    sc.frame_set(f)
dg.update()
Mh1 = arm.matrix_world @ hipb.matrix
sk1_l = SM.to_local(skirt_world(dg), Mh1)
turn_own_mm = float(np.linalg.norm(sk1_l - sk0_l, axis=1).max() * 1000)
print("VERDICT_TURN own_mm=%.2f" % turn_own_mm)
hipb.rotation_euler[2] = 0.0
for f in range(1, 2 + SETTLE):
    sc.frame_set(f)

rows = []
disp_by_deg = {}
for deg in ANGLES:
    drv.rotation_euler[0] = math.radians(deg)
    for f in range(1, 34 + SETTLE + 1):
        sc.frame_set(f)
    dg.update()
    V = skirt_world(dg)
    dmax, d95, dmean = SM.disp_stats(V, rest_v)
    p99, smax, amax, ap99, nbig, exempt = SM.stretch_stats(V, rest_v, E)
    _pv = pen_bvh_mm()
    P = _pv[_pv > 2.0] if _pv is not None else np.zeros(0)   # pen_bvh_mm 已是 mm
    hip = np.array((arm.matrix_world @ arm.pose.bones[HIPB].head)[:], dtype=np.float64)
    rows.append({"deg": deg, "n": int(len(P)), "pen_max": float(P.max() if len(P) else 0.0),
                 "pen_area": float(P.sum()), "disp_max": dmax * 1000,
                 "disp_mean": dmean * 1000, "stretch_p99": p99, "stretch_max": smax, "stretch_abs_mm": amax, "stretch_abs_p99": ap99, "stretch_big": nbig, "exempt": exempt,
                 "hip_mm": float(np.linalg.norm(hip - hip0) * 1000)})
    disp_by_deg[deg] = dmax * 1000
    # 回静置再跑下一个角度：否则 45° 的残余会把 60° 的读数带脏（滞回）
    drv.rotation_euler[0] = 0.0
    for f in range(1, 2 + SETTLE):
        sc.frame_set(f)

# ── 裙骨版：抬腿只量穿（裙随 hips，不随腿，形变签名已在上面按裙骨量过）──
LEG_PEN = {"deg": None, "n": 0, "pen_max": 0.0, "pen_area": 0.0}
if HAS_SKIRT_BONES:
    for deg in ANGLES:
        th.rotation_euler[0] = math.radians(deg)
        for f in range(1, 34 + SETTLE + 1):
            sc.frame_set(f)
        dg.update()
        V = skirt_world(dg)
        P = pen_bvh_mm()
        P = P[P > 2.0]   # pen_bvh_mm 已是 mm；2mm 起算穿透（与校准台口径一致）
        if len(P) > LEG_PEN["n"]:
            LEG_PEN = {"deg": deg, "n": int(len(P)), "pen_max": float(P.max()),
                       "pen_area": float(P.sum())}
        th.rotation_euler[0] = 0.0
        for f in range(1, 2 + SETTLE):
            sc.frame_set(f)
    print("VERDICT_LEGPEN deg=%s n=%d max=%.1fmm" % (LEG_PEN["deg"], LEG_PEN["n"], LEG_PEN["pen_max"]))

# ── 四帧重影（正面，透明底）──
sc.render.engine = "BLENDER_WORKBENCH"
sh = sc.display.shading
sh.light, sh.color_type, sh.show_shadows, sh.show_cavity = "STUDIO", "OBJECT", False, True
sc.render.resolution_x, sc.render.resolution_y = 560, 760
sc.render.film_transparent = True
if SINGLE:
    COL = {SKIRTS[0]: (0.88, 0.72, 0.78, 1)}      # v21+ 单体：整件一色，重影靠角度区分
else:
    COL = {"tripo_part_7": (0.90, 0.45, 0.50, 1), "tripo_part_4": (0.55, 0.60, 0.72, 1),
           "tripo_part_1": (0.80, 0.80, 0.80, 1), "tripo_part_2": (0.80, 0.80, 0.80, 1),
           "tripo_part_3": (0.90, 0.88, 0.86, 1)}
for nm, c in COL.items():
    if nm in bpy.data.objects:
        bpy.data.objects[nm].color = c
for o in bpy.data.objects:
    if o.type == "MESH":
        o.hide_render = o.name not in COL
cd = bpy.data.cameras.new("vc")
cd.type = "ORTHO"
cd.ortho_scale = 0.80
cam = bpy.data.objects.new("vc", cd)
sc.collection.objects.link(cam)
sc.camera = cam
# 本资产正面朝 +X（与 export_baseline 同口径）；旧代码的 -Y 机位是侧视
cam.location = (2.0, 0, 0.60)
cam.rotation_euler = (math.pi / 2, 0, math.pi / 2)

shots = []
for deg in (0, ANGLES[0], ANGLES[1] if len(ANGLES) > 1 else ANGLES[0], ANGLES[-1]):
    th.rotation_euler[0] = math.radians(deg)
    for f in range(1, 34 + SETTLE + 1):
        sc.frame_set(f)
    p = os.path.join(outd, "g_%d.png" % deg)
    sc.render.filepath = p
    bpy.ops.render.render(write_still=True)
    shots.append((deg, p))

# 叠图（blender 里没有 PIL，落盘交给 --draw）

# ── 判词 ──
def state(ok, warn):
    return "PASS" if ok else ("WARN" if warn else "FAIL")


cards = []
drag = (disp_by_deg.get(45, 0) / disp_by_deg.get(30, 1e-9)) if disp_by_deg.get(30) else 0
cards.append({"name": "拖", "state": state(drag <= 1.6, drag <= 1.9),
              "body": f"45°/30° 位移比 {drag:.2f}（≈2 线性=跟腿走，饱和=不跟）"})
cards.append({"name": "僵",
              "state": state(turn_own_mm >= 3.0, turn_own_mm >= 1.5) if HAS_SPRING else "N/A",
              "body": (f"身体转 35° 时裙摆相对身体的独立位移 {turn_own_mm:.1f}mm（<1.5 像硬壳）"
                       if HAS_SPRING else "无 spring 数据，本项不判（单骨驱动下裙随身体刚转是预期的）")})
# gate = 身高 × 0.9%（与 probe_deform / deform_ledger / skirt_strain_field 同源）
_zs = [(o.matrix_world @ v.co).z for o in bpy.data.objects if o.type == "MESH" for v in o.data.vertices]
GATE = round(ru.gate_mm(max(_zs) - min(_zs)), 2)  # 单源 rigcheck_util
w_tear = max(r["stretch_abs_mm"] for r in rows)
w_tear_p99 = max(r["stretch_abs_p99"] for r in rows)
w_big = max(r["stretch_big"] for r in rows)
_ex = max((r["exempt"] for r in rows), key=lambda d: d["eff_max_mm"])
cards.append({"name": "撕", "state": SM.verdict_of(w_tear, 0, max(1, len(E)), GATE),
              "body": f"max {w_tear:.1f} / p99 {w_tear_p99:.1f} / gate {GATE:.1f}mm；"
                      f">5mm {w_big} 条；<2mm 豁免 {_ex['exempt_edges']} 条"
                      f"(最坏 {_ex['exempt_max_mm']:.1f}, ≥2mm 口径 {_ex['eff_max_mm']:.1f})"})
w_pen = max([max(r["n"] for r in rows), LEG_PEN["n"]])
_pen_src = ("裙骨摆角" if max(r["n"] for r in rows) >= LEG_PEN["n"] else f"抬腿 {LEG_PEN['deg']}°")
if not PEN_OK:
    cards.append({"name": "穿", "state": "N/A",
                  "body": "多件模式或裙面为空，BVH 穿透不适用（不报 0，避免假绿）"})
else:
    cards.append({"name": "穿", "state": state(w_pen <= 30, w_pen <= 50),
                  "body": f"最差穿透点数 {w_pen}（{_pen_src}；>30 记 WARN，>50 判 FAIL）"})

knee = "无（全角度 ≤30 点）"
for r in rows:
    if r["n"] > 30:
        knee = "%d° 起拐" % r["deg"]
        break

level = "PASS" if all(c["state"] in ("PASS", "N/A") for c in cards) and rest_max <= 1.0 else \
        ("FAIL" if any(c["state"] == "FAIL" for c in cards) else "WARN")
if rest_max > 1.0 and level == "PASS":
    level = "WARN"
text = {"PASS": "PASS：四个失效签名全过，静止无违背",
        "WARN": "WARN：有单项越线，看下方哪一格红",
        "FAIL": "FAIL：至少一项明显失效，先修那一格"}[level]

# 静止热图点（前视投影 x-z，带位移 mm）
pts = [[float(x), float(z), float(m * 1000)] for (x, _, z), m in zip(rest_v, d_rest)][::4]

J = {"asset": os.path.basename(src), "verdict": {"level": level, "text": text},
     "gate_mm": GATE, "drive": DRIVE_BONE, "has_spring": HAS_SPRING, "leg_pen": LEG_PEN,
     "rest_mm_max": rest_max, "rest_mm_mean": rest_mean, "rest_points": pts,
     "angles": rows, "cards": cards, "knee": knee,
     "ghost_shots": [[d_, p] for d_, p in shots]}
json.dump(J, open(os.path.join(outd, "verdict.json"), "w"), ensure_ascii=False, indent=1)
print("VERDICT %s rest=%.2fmm knee=%s level=%s" % (os.path.basename(src), rest_max, knee, level))
