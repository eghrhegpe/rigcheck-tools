"""skirt_strain_field.py — 裙「受力场」检测：逐顶点边长增量 + 空间染色 + gate 判词

    blender -b --factory-startup -P skirt_strain_field.py -- <blend> <outdir>
            [DEGS=20,45] [AXES=X,Z] [BONES=auto] [GATE=auto] [TOP=4] [NO_RENDER]

回答的问题
  单一 max_mm 只能告诉你「最坏一条边多长」，答不了「力集中在哪里、是不是可接受」。
  本工具把每个顶点在摆角下的**最大边长增量（mm）**算出来，直接刷成顶点色渲三视，
  空间分布一眼可见；同时给逐姿态判词（PASS/WARN/FAIL），判据钉在项目 gate 上。

判据（唯一口径）
  gate = 身高 × 0.9%（本资产 0.9995m → 9.0mm），与 probe_deform / deform_ledger 同源。
    PASS  该姿态 max_mm ≤ gate
    WARN  gate < max_mm ≤ 1.5×gate，且超 gate 边数 ≤ 边集 0.5%
    FAIL  其余（max_mm > 1.5×gate，或超 gate 边成片）
  **相对应变（%）不参与判定**：细分会把短边分母做小，p90 能从 0% 涨到 98% 而绝对峰值同时从
  85mm 掉到 8.8mm（ADR-009 §二十.235 实测）。p50/p90/p99 只作为分布形状写进报告。

为什么不用 skirt_verdict.py 的 tear
  那套是 p99>3mm / max>6mm 的裙专用档，与项目 gate 冲突（v23 全绿时 p99 仍 >3mm 会误报 FAIL）；
  且它按 `tripo_part_7 / tripo_part_4` 找件，v21+ 合并成单体后直接找不到。本工具按
  **顶点组**找裙面（ΣSKIRT-* > 0.5），与拓扑无关。

输出
  <outdir>/strain_field.json     逐姿态读数 + 分位数 + 栅格 + 每顶点色值 + 判词
  <outdir>/strain_<bone>_<ax><deg>.png   TOP 张姿态的染色三视（Workbench 顶点色，无需 PIL）
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-14）：原来在 sys.path 之前 import，直跑必崩
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

from rigcheck_util import write_json, read_json  # noqa: E402  （tmp+fsync+replace / 显式 UTF-8 读回）


import json
import math
import os
import sys

# ── --compose：系统 python3 拼最终图（blender 侧无 PIL）──
if "--compose" in sys.argv:
    from PIL import Image, ImageDraw, ImageFont

    outd = sys.argv[sys.argv.index("--compose") + 1]
    J = read_json(os.path.join(outd, "strain_field.json"))
    FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    f_big = ImageFont.truetype(FONT, 22)
    f_sm = ImageFont.truetype(FONT, 15)
    f_xs = ImageFont.truetype(FONT, 13)
    shots = [s for s in J["shots"] if s["views"]]
    if not shots:
        print("compose: 没有 shots")
        raise SystemExit(0)
    ims = [[Image.open(p).convert("RGB") for p in s["views"]] for s in shots]
    cw, ch = ims[0][0].size
    LAB = 56
    BAR = 26
    W = cw * 3
    HEAD = 72
    H = HEAD + sum(ch + LAB for _ in shots) + BAR + 40
    page = Image.new("RGB", (W, H), (18, 18, 20))
    d = ImageDraw.Draw(page)
    d.text((16, 14), "裙受力场｜顶点最大边长增量（mm）：色标 0→gate %.2fmm"
           % J["gate_mm"], fill=(235, 235, 235), font=f_big)
    d.text((16, 42), "%s · 裙顶点 %d / 边 %d · 判词 %s · 最差 %s %s+%g° = %.2fmm"
           % (J["src"], J["skirt_verts"], J["skirt_edges"], J["level"],
              J["worst"]["bone"], J["worst"]["axis"], J["worst"]["deg"], J["worst"]["max_mm"]),
           fill=(160, 160, 165), font=f_sm)
    y = 72
    for s, row in zip(shots, ims):
        d.text((14, y + 6), "%s %s+%g°" % (s["bone"], s["axis"], s["deg"]), fill=(255, 210, 120), font=f_sm)
        d.text((14, y + 26), "max %.2fmm" % s["max_mm"], fill=(200, 200, 205), font=f_xs)
        for k, im in enumerate(row):
            page.paste(im, (k * cw, y + LAB))
        y += ch + LAB
    # 色条
    by = y + 4
    STOPS = [(0.0, (1, 0, 36)), (0.25, (87, 15, 110)), (0.5, (188, 54, 90)),
             (0.75, (250, 140, 26)), (1.0, (252, 242, 164))]
    for x in range(28, W - 28):
        t = (x - 28) / (W - 56)
        c = (0, 0, 0)
        for i in range(len(STOPS) - 1):
            a, ca = STOPS[i]
            b, cb = STOPS[i + 1]
            if a <= t <= b:
                k = (t - a) / (b - a) if b > a else 0.0
                c = tuple(int(ca[j] + (cb[j] - ca[j]) * k) for j in range(3))
                break
        d.line([(x, by), (x, by + BAR - 12)], fill=c)
    d.text((6, by - 16), "0", fill=(190, 190, 195), font=f_xs)
    d.text((W - 92, by - 16), "gate %.1fmm" % J["gate_mm"], fill=(190, 190, 195), font=f_xs)
    out = os.path.join(outd, "strain_field_sheet.png")
    page.save(out)
    print("compose →", out, page.size)
    raise SystemExit(0)

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np

import rigcheck_util as ru  # noqa: E402
import skirt_metrics as SM  # 共用 edge_delta_mm / per_vertex_max / verdict_of（口径与 probe_deform 同源）

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
if not argv:
    print("用法: skirt_strain_field.py <blend> <outdir> [DEGS=20,45] [AXES=X,Z] [BONES=auto] [GATE=auto] [TOP=4]")
    raise SystemExit(2)

SRC, OUTD = argv[0], argv[1]
os.makedirs(OUTD, exist_ok=True)


def arg(name, default):
    return ru.cliop(argv, name, default, eq=True)


DEGS = [float(x) for x in str(arg("DEGS", "45")).split(",")]
AXES = str(arg("AXES", "X,Z")).split(",")
GATE_ARG = str(arg("GATE", "")).strip()   # 空 = 不写死，按 rigcheck_util.gate_mm(身高) 取
TOP = int(arg("TOP", 4))
NO_RENDER = "--NO_RENDER" in argv or "NO_RENDER" in argv
BONES_ARG = str(arg("BONES", "auto"))

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max((o for o in bpy.data.objects if o.type == "ARMATURE"), key=lambda a: len(a.data.bones))
obj = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
me = obj.data

# ── 裙面 = ΣSKIRT-* 权重 > 0.5 的顶点；边集 = 两端都在裙面的边 ──
SKG = {vg.index for vg in obj.vertex_groups if vg.name.startswith("SKIRT-")}
if not SKG:
    print("skirt_strain_field: 该网格没有 SKIRT-* 顶点组，不是裙资产")
    raise SystemExit(2)


def sk_w(i):
    return sum(g.weight for g in me.vertices[i].groups if g.group in SKG)


mask = np.array([sk_w(i) > 0.5 for i in range(len(me.vertices))])
vidx = np.where(mask)[0]
pos_of = {int(v): i for i, v in enumerate(vidx)}
E = np.array([(pos_of[int(e.vertices[0])], pos_of[int(e.vertices[1])])
              for e in me.edges
              if int(e.vertices[0]) in pos_of and int(e.vertices[1]) in pos_of], dtype=np.int64)
if not len(E):
    print("skirt_strain_field: 裙面内部没有边（判据失效）")
    raise SystemExit(2)

HEIGHT = float(max((obj.matrix_world @ v.co).z for v in me.vertices))
# 单源口径（2026-12-14）：原来默认 9.0 + 「身高≠1 就乘 9.0」两份写法，
# 与 rigcheck_util.gate_mm（身高×0.9%，下限 1mm）数值等价，收敛到后者。
GATE = float(GATE_ARG) if GATE_ARG else round(ru.gate_mm(HEIGHT), 2)

# ── 选骨：默认全部 SKIRT-*，超过 14 根时按层抽（-0/-1/-2 各取全部，仍太多则只取 -0 与末层代表）──
SKB = [b.name for b in arm.data.bones if b.name.startswith("SKIRT-")]
if BONES_ARG not in ("auto", "all"):
    picked = [b.strip() for b in BONES_ARG.split(",") if b.strip() in arm.data.bones]
else:
    picked = SKB
    if BONES_ARG == "all":
        pass
    elif len(picked) > 26:
        by_layer = {}
        for n in picked:
            tail = n.split("-")[-1]
            layer = int(tail) if tail.isdigit() else -1          # SKIRT-ROOT 归 -1 层
            by_layer.setdefault(layer, []).append(n)
        keep = []
        for layer in sorted(by_layer):
            names = sorted(by_layer[layer])
            keep += names[::max(1, len(names) // 4)][:4]
        picked = sorted(set(keep))


def clear_pose():
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()


def skin_verts():
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    m = ev.to_mesh()
    a = np.array([(v.co.x, v.co.y, v.co.z) for v in m.vertices], dtype=np.float64)
    ev.to_mesh_clear()
    return a[vidx]


clear_pose()
bpy.context.view_layer.update()
REST = skin_verts()
L0 = np.linalg.norm(REST[E[:, 0]] - REST[E[:, 1]], axis=1)
OK = L0 > 1e-6          # 退化边剔除；逐边长度由 SM.edge_delta_mm 统一给

rows = []
for bone in picked:
    pb = arm.pose.bones.get(bone)
    if pb is None:
        continue
    pb.rotation_mode = "XYZ"
    for ax in AXES:
        for deg in DEGS:
            clear_pose()
            e = [0.0, 0.0, 0.0]
            e["XYZ".index(ax)] = math.radians(deg)
            pb.rotation_euler = e
            bpy.context.view_layer.update()
            V = skin_verts()
            dl_signed, l0 = SM.edge_delta_mm(REST, V, E)
            dl = np.where(OK, np.abs(dl_signed), 0.0)
            rel = np.where(l0 >= 0.008, np.abs(dl_signed) / np.maximum(l0 * 1000.0, 1e-9), 0.0)
            vmax = SM.per_vertex_max(dl, E, len(vidx))
            over = int((dl > GATE).sum())
            mx = float(dl.max())
            verdict = SM.verdict_of(mx, over, len(E), GATE)
            rows.append({
                "bone": bone, "axis": ax, "deg": deg,
                "max_mm": round(mx, 2),
                "p99_mm": round(float(np.percentile(dl, 99)), 2),
                "p50_mm": round(float(np.percentile(dl, 50)), 2),
                "over_gate": over, "edges": int(len(E)),
                "rel_p90": round(float(np.percentile(rel, 90)) * 100, 2),
                "rel_max": round(float(rel.max()) * 100, 2),
                "verdict": verdict,
                "vmax": vmax,
            })
clear_pose()

worst = max(rows, key=lambda r: r["max_mm"])
level = "FAIL" if any(r["verdict"] == "FAIL" for r in rows) else \
        ("WARN" if any(r["verdict"] == "WARN" for r in rows) else "PASS")

# ── 染色出图：TOP 张最坏姿态，三视 + 色标 ──
shots = []
if not NO_RENDER:
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light, sh.show_shadows, sh.show_cavity = "FLAT", False, False
    sh.color_type = "VERTEX"

    attr = me.color_attributes.get("strain") or me.color_attributes.new("strain", "FLOAT_COLOR", "POINT")
    me.color_attributes.active_color = attr

    # inferno 近似（5 段线性）
    STOPS = [(0.0, (0.001, 0.000, 0.014)), (0.25, (0.34, 0.06, 0.43)),
             (0.5, (0.74, 0.21, 0.35)), (0.75, (0.98, 0.55, 0.10)), (1.0, (0.99, 0.95, 0.64))]

    def cmap(v):
        t = max(0.0, min(1.0, v))
        for i in range(len(STOPS) - 1):
            a, ca = STOPS[i]
            b, cb = STOPS[i + 1]
            if a <= t <= b:
                k = (t - a) / (b - a)
                return tuple(ca[j] + (cb[j] - ca[j]) * k for j in range(3))
        return STOPS[-1][1]

    cd = bpy.data.cameras.new("sf")
    cd.type = "ORTHO"
    cd.ortho_scale = 1.06
    cam = bpy.data.objects.new("sf", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = 420, 700
    sc.render.film_transparent = False
    sh.background_type = "VIEWPORT"
    sh.background_color = (0.06, 0.06, 0.07)

    from mathutils import Vector
    TGT = Vector((0, 0, 0.50))
    VIEWS = (("front", (2.4, 0, 0.50)), ("side", (0, 2.4, 0.50)), ("back", (-2.4, 0, 0.50)))

    for r in sorted(rows, key=lambda x: -x["max_mm"])[:TOP]:
        pb = arm.pose.bones[r["bone"]]
        pb.rotation_mode = "XYZ"
        clear_pose()
        e = [0.0, 0.0, 0.0]
        e["XYZ".index(r["axis"])] = math.radians(r["deg"])
        pb.rotation_euler = e
        bpy.context.view_layer.update()
        vmax = r["vmax"]
        scale = GATE          # 色标锚在 gate：亮黄=到限，暗紫=远低于限
        cols = np.zeros((len(me.vertices), 4), dtype=np.float32)
        cols[:, 0], cols[:, 1], cols[:, 2], cols[:, 3] = 0.16, 0.16, 0.18, 1.0
        for i, vi in enumerate(vidx):
            c = cmap(vmax[i] / scale if scale > 0 else 0.0)
            cols[vi, 0], cols[vi, 1], cols[vi, 2] = c
        attr.data.foreach_set("color", cols.ravel())
        me.update()
        tag = "%s_%s%g" % (r["bone"], r["axis"], r["deg"])
        paths = []
        for vn, loc in VIEWS:
            cam.location = Vector(loc)
            cam.rotation_euler = (TGT - cam.location).to_track_quat("-Z", "Y").to_euler()
            p = os.path.join(OUTD, "strain_%s_%s.png" % (tag, vn))
            sc.render.filepath = p
            bpy.ops.render.render(write_still=True)
            paths.append(p)
        shots.append({"pose": tag, "bone": r["bone"], "axis": r["axis"], "deg": r["deg"],
                      "max_mm": r["max_mm"], "color_scale_mm": round(scale, 2), "views": paths})
    clear_pose()

out = {
    "src": os.path.basename(SRC), "gate_mm": GATE, "height_m": round(HEIGHT, 4),
    "skirt_verts": int(len(vidx)), "skirt_edges": int(len(E)),
    "bones": picked, "axes": AXES, "degs": DEGS,
    "level": level, "worst": {k: worst[k] for k in ("bone", "axis", "deg", "max_mm", "over_gate", "verdict")},
    "rows": [{k: v for k, v in r.items() if k != "vmax"} for r in rows],
    "shots": shots,
}
write_json(os.path.join(OUTD, 'strain_field.json'), out, indent=1)
print("RESULT " + json.dumps({
    "script": "skirt_strain_field", "level": level,
    "skirt": [int(len(vidx)), int(len(E))], "gate_mm": GATE,
    "worst": [worst["bone"], worst["axis"], worst["deg"], worst["max_mm"]],
    "fail": sum(1 for r in rows if r["verdict"] == "FAIL"),
    "warn": sum(1 for r in rows if r["verdict"] == "WARN"),
    "rows": len(rows), "shots": len(shots),
}, ensure_ascii=False))
