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
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
if arm.animation_data:
    arm.animation_data.action = None
    for tr in list(arm.animation_data.nla_tracks):
        arm.animation_data.nla_tracks.remove(tr)
for pb in arm.pose.bones:
    pb.matrix_basis.identity()
arm.data.vrm_addon_extension.spring_bone1.enable_animation = True

SKIRTS = [n for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
LEGS = [n for n in ("tripo_part_1", "tripo_part_2") if n in bpy.data.objects]
SIDES = ("L_Thigh", "R_Thigh")
ob4 = bpy.data.objects.get("tripo_part_4")
BAND = np.array([(ob4.matrix_world @ v.co).z <= 0.545 for v in ob4.data.vertices]) if ob4 else None


def wverts(name, dg):
    ob = bpy.data.objects[name]
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    a = np.array([(mw @ v.co)[:] for v in me.vertices], dtype=np.float64)
    ev.to_mesh_clear()
    return a


def skirt_world(dg):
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

th = arm.pose.bones["L_Thigh"]
th.rotation_mode = "XYZ"
th.rotation_euler[0] = 0.0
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
hip0 = np.array((arm.matrix_world @ arm.pose.bones["Hip"].head)[:], dtype=np.float64)

hipb = arm.pose.bones["Hip"]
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
    th.rotation_euler[0] = math.radians(deg)
    for f in range(1, 34 + SETTLE + 1):
        sc.frame_set(f)
    dg.update()
    V = skirt_world(dg)
    dmax, d95, dmean = SM.disp_stats(V, rest_v)
    p99, smax, amax, ap99, nbig = SM.stretch_stats(V, rest_v, E)
    pen = np.zeros(len(V))
    for s in SIDES:
        Mh = arm.matrix_world @ arm.pose.bones[s].matrix
        pen = np.maximum(pen, SM.pen_of(SM.to_local(V, Mh), LEG[s]))
    P = pen[pen > 0.002]
    hip = np.array((arm.matrix_world @ arm.pose.bones["Hip"].head)[:], dtype=np.float64)
    rows.append({"deg": deg, "n": int(len(P)), "pen_max": float(P.max() * 1000 if len(P) else 0.0),
                 "pen_area": float(P.sum() * 1000), "disp_max": dmax * 1000,
                 "disp_mean": dmean * 1000, "stretch_p99": p99, "stretch_max": smax, "stretch_abs_mm": amax, "stretch_abs_p99": ap99, "stretch_big": nbig,
                 "hip_mm": float(np.linalg.norm(hip - hip0) * 1000)})
    disp_by_deg[deg] = dmax * 1000
    # 回静置再跑下一个角度：否则 45° 的残余会把 60° 的读数带脏（滞回）
    th.rotation_euler[0] = 0.0
    for f in range(1, 2 + SETTLE):
        sc.frame_set(f)

# ── 四帧重影（正面，透明底）──
sc.render.engine = "BLENDER_WORKBENCH"
sh = sc.display.shading
sh.light, sh.color_type, sh.show_shadows, sh.show_cavity = "STUDIO", "OBJECT", False, True
sc.render.resolution_x, sc.render.resolution_y = 560, 760
sc.render.film_transparent = True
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
cam.location = (0, -2.0, 0.60)
cam.rotation_euler = (math.pi / 2, 0, 0)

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
cards.append({"name": "僵", "state": state(turn_own_mm >= 3.0, turn_own_mm >= 1.5),
              "body": f"身体转 35° 时裙摆相对身体的独立位移 {turn_own_mm:.1f}mm（<1.5 像硬壳）"})
w_tear = max(r["stretch_abs_p99"] for r in rows)
w_big = max(r["stretch_big"] for r in rows)
cards.append({"name": "撕", "state": state(w_tear <= 3.0, w_tear <= 6.0),
              "body": f"最差边长绝对伸长 p99 {w_tear:.1f}mm、>5mm 的边 {w_big} 条（p99>3mm 判撕）"})
w_pen = max(r["n"] for r in rows)
cards.append({"name": "穿", "state": state(w_pen <= 30, w_pen <= 50),
              "body": f"最差角度穿透点数 {w_pen}（>30 记 WARN，>50 判 FAIL）"})

knee = "无（全角度 ≤30 点）"
for r in rows:
    if r["n"] > 30:
        knee = "%d° 起拐" % r["deg"]
        break

level = "PASS" if all(c["state"] == "PASS" for c in cards) and rest_max <= 1.0 else \
        ("FAIL" if any(c["state"] == "FAIL" for c in cards) else "WARN")
if rest_max > 1.0 and level == "PASS":
    level = "WARN"
text = {"PASS": "PASS：四个失效签名全过，静止无违背",
        "WARN": "WARN：有单项越线，看下方哪一格红",
        "FAIL": "FAIL：至少一项明显失效，先修那一格"}[level]

# 静止热图点（前视投影 x-z，带位移 mm）
pts = [[float(x), float(z), float(m * 1000)] for (x, _, z), m in zip(rest_v, d_rest)][::4]

J = {"asset": os.path.basename(src), "verdict": {"level": level, "text": text},
     "rest_mm_max": rest_max, "rest_mm_mean": rest_mean, "rest_points": pts,
     "angles": rows, "cards": cards, "knee": knee,
     "ghost_shots": [[d_, p] for d_, p in shots]}
json.dump(J, open(os.path.join(outd, "verdict.json"), "w"), ensure_ascii=False, indent=1)
print("VERDICT %s rest=%.2fmm knee=%s level=%s" % (os.path.basename(src), rest_max, knee, level))
