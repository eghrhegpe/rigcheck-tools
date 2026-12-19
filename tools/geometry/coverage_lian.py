# AI生成
"""tools/geometry/coverage_lian.py — 交付声明 → 判据 → 状态 的覆盖表（把「未覆盖」显式列出来）

为什么存在（2026-12-11）：
  闸 PASS 之后，人看到的是「全绿」。但闸实际只覆盖：方向不变量、裙/发静止垂落、3 个姿势的 golden。
  手袖污染、发梢 33mm 刚性段、颈后发片穿领、`SKIRT-ROOT` 挂点、顶环内穿 —— 一条断言都没有。
  「全绿」是错觉，代价是人以为不用看了。本表的唯一目的是让缺口自己显形。

三种证据分层，不许混：
  - 实测（本次）：刚从文件量出来的，带数值；
  - 记录（构建时）：来自 asset.json 的 physics_static，带时间戳，可能是旧的；
  - 无：没有判据。这类一律标 GAP，**不许因为「看起来没问题」判 PASS**。

用法：
  python3 _rigcheck/coverage_lian.py [blend] [--no-pose] [--strict] [--json]
退出码：0 无 FAIL 无 GAP；1 有 FAIL；3 只有 GAP（--strict 才算失败，默认 0）；2 输入错。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/geometry)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import argparse
import json
import os
import sys
import registry

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)
from core.cli import payload as _argv  # noqa: E402
from rigcheck_util import read_json, run_capture, py_argv  # noqa: E402
from infrastructure.registry import blender_path
BLENDER = blender_path.find()
DEFAULT_BLEND = ("/home/user/Doubao/chats/38459387452649218/lian_tpose/ship_faithful/"
                 "LIN_rigged_spring.blend")
DEFAULT_ASSET = ("/home/user/Doubao/chats/38459387452649218/lian_tpose/ship_faithful/asset.json")
CANON = os.path.join(HERE, "pose", "pose_canonical.py")

SKIRT_SAG_WARN, SKIRT_SAG_FAIL = 8.0, 10.0
HAIR_SAG_WARN, HAIR_SAG_FAIL = 40.0, 60.0
HAIR_LOW_Z = 0.75            # 低位发（下摆）分界：这段最显摆动，覆盖率单独看
HAIR_BEND_DEG = 40           # 可接受低头角度；深低头穿领以它为准，60° 当超限用例
HAIR_BODY_MAX = 10           # 低头 40° 头发与「衣区」（颈线以下）交叠对数上限（实测 0）
HAIR_SCALP_DELTA_MAX = 150   # 低头 40° 发-头皮增量上限：实测 +72，全部落在 z 0.85–0.94（发帽内侧，视觉不可见）
HAIR_SCALP_ZMIN = 0.84       # 增量必须坐在头顶/后脑；低于此值说明真穿到脸/额头
COV_FRONT_MIN = 0.60         # 可见面积覆盖率下限（正面/背面）：顶点数会被内侧多层壳拉低，不能当口径
COV_BACK_MIN = 0.85
SKIRT_LAT_MAX = 0.20          # 裙最宽 0.195（实测），超过即视为外溢到手袖区
SKIRT_Z_MAX = 0.56            # 裙带 0.464–0.534

INWARD_MAX = 0.02            # C14：发件朝内面积占比（超过就是引擎里的整片暗斑）

PASS, FAIL, GAP, KNOWN = "PASS", "FAIL", "GAP", "KNOWN"


# ---------------------------------------------------------------- 头发：覆盖率 + 深低头穿领
def hair_facts(arm, axes):
    """头发三件事，都按「读数必须带样本量 / 必须与静息比」的口径给：

    1. 覆盖率：发骨带动的顶点 / 发件总顶点，低位（z<HAIR_LOW_Z）单列 ——
       2026-12-11 实测 8661 顶点只有 2652 挂发链，低位段 71% 挂 Head；
       于是 physics_static 的 32.9mm 只代表 31% 的几何。
    2. 低头穿脸：头发 vs **头部件**（头皮/脸/发饰，本来就与发壳相交）只算相对静息的增量。
       绝对值不能当判据：静息就有 123 对是发壳压在头皮上，是造型不是缺陷。
    3. 低头穿领：头发 vs 躯干/衣服件（z_min ≤ 0.72），绝对值直接看 —— 静息应为 0。
    """
    import bpy
    import math
    import mathutils
    from mathutils.bvhtree import BVHTree

    hair = None
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        if any(g.name.upper().startswith("HAIR") for g in o.vertex_groups):
            if hair is None or len(o.data.vertices) > len(hair.data.vertices):
                hair = o
    if hair is None:
        return {"ok": False, "reason": "没有挂 HAIR 权重组的件"}
    ids = {g.index for g in hair.vertex_groups if g.name.upper().startswith("HAIR")}
    cov = low_cov = tot_low = 0
    for v in hair.data.vertices:
        w = sum(g.weight for g in v.groups if g.group in ids)
        if v.co.z < HAIR_LOW_Z:
            tot_low += 1
            if w > 0.01:
                low_cov += 1
        if w > 0.01:
            cov += 1

    # 颈线：不该靠「件名/件 z 范围」猜哪件是脸、哪件是衣服 —— 直接量交叠发生在哪个高度
    zb = arm.data.bones.get("NeckTwist01") or arm.data.bones.get("Neck")
    z_neck = zb.head_local.z if zb else 0.80

    def soup(objs):
        dg = bpy.context.evaluated_depsgraph_get()
        vs, fs, zc = [], [], []
        for o in objs:
            e = o.evaluated_get(dg)
            m = e.to_mesh()
            mw = e.matrix_world
            base = len(vs)
            vs.extend([mw @ v.co for v in m.vertices])
            for poly in m.polygons:
                fs.append(tuple(base + i for i in poly.vertices))
                zc.append(sum((mw @ m.vertices[i].co).z for i in poly.vertices) / len(poly.vertices))
            e.to_mesh_clear()
        return BVHTree.FromPolygons(vs, fs, all_triangles=False), zc

    others = [o for o in bpy.data.objects if o.type == "MESH" and o is not hair
              and len(o.data.vertices) > 200
              and not any(c.name in ("glTF_not_exported",) for c in o.users_collection)]

    def bend(deg):
        for pb in arm.pose.bones:
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = (1, 0, 0, 0)
        if deg:
            # 只转 Head：角度定义就是「头相对颈的弯曲角」。首版还叠了 Neck×0.4，40° 实际变 72°，
            # 读数直接翻倍（face 447 → 591）—— 角度定义不写清就是又一个不可复现的数。
            lat = mathutils.Vector(axes["lateral"])
            pb = arm.pose.bones.get("Head")
            if pb:
                M = pb.bone.matrix_local.to_3x3()
                R = mathutils.Matrix.Rotation(math.radians(deg), 3, lat)
                pb.rotation_quaternion = (M.inverted() @ R @ M).to_quaternion()
        bpy.context.view_layer.update()
        ht, hz = soup([hair])
        ot, oz = soup(others)
        face = body = 0
        fz = []
        for i, j in ht.overlap(ot):
            if hz[i] < z_neck - 0.02 and oz[j] < z_neck - 0.02:
                body += 1                     # 颈线以下：衣领/肩背
            elif hz[i] >= z_neck - 0.02:
                face += 1                     # 头区：头皮/脸/发饰（静息本来就有交叠）
                fz.append(hz[i])
        fz.sort()
        return {"face": face, "body": body,
                "face_z": [round(fz[0], 3), round(fz[-1], 3)] if fz else None,
                "face_zmed": round(fz[len(fz) // 2], 3) if fz else None}

    res = {"ok": True, "mesh": hair.name, "covered": cov, "total": len(hair.data.vertices),
           "low_covered": low_cov, "low_total": tot_low,
           "cover_ratio": round(cov / max(1, len(hair.data.vertices)), 3),
           "low_ratio": round(low_cov / max(1, tot_low), 3),
           "z_neck": round(z_neck, 3), "parts": len(others), "bend": {}}
    for deg in (0, HAIR_BEND_DEG, 60):
        res["bend"][str(deg)] = bend(deg)
    bend(0)

    # 判据自身的稳定性：整体旋转骨架 40°，交叠数必须一动不动。
    # 变了说明量的是「依赖图/求值时机」而不是几何（第六节 5 号雷的同类）。
    base = (res["bend"]["0"] or {}).get("face", 0) + (res["bend"]["0"] or {}).get("body", 0)
    arm.rotation_euler[1] = math.radians(40)
    bpy.context.view_layer.update()
    rot_face = bend(0)["face"] + bend(0)["body"]
    arm.rotation_euler[1] = 0
    bpy.context.view_layer.update()
    bend(0)
    res["stability"] = {"base": base, "rotated": rot_face, "ok": base == rot_face}
    # 片内一致性：发丝是独立薄片（中位 5 顶点），一片里只要一部分挂发链，摆起来就撕。
    # 这条不用渲染、不用物理，纯拓扑 + 权重就能判（2026-12-11：12 个壳半链，涉 451 顶点）。
    # 发丝壳：边连通。键（旧=顶点下标根）只当分组用，读数只有 n/大壳数/片内权重占比。
    from core.topo import components_map
    shells = components_map(len(hair.data.vertices),
                            [tuple(e.vertices) for e in hair.data.edges])
    mixed = []
    for root, vs in shells.items():
        frac = sum(1 for i in vs
                   if sum(g.weight for g in hair.data.vertices[i].groups if g.group in ids) > 0.01) / len(vs)
        if 0.001 < frac < 0.999:
            mixed.append({"n": len(vs), "frac": round(frac, 2)})
    res["shells"] = {"n": len(shells), "mixed": len(mixed),
                     "mixed_verts": sum(m["n"] for m in mixed),
                     "big": sum(1 for v in shells.values() if len(v) >= 40)}
    res["cov_png"] = render_coverage(hair, ids, axes)
    return res


def render_coverage(hair, ids, axes):
    """把「发链驱动 / 纯 Head 刚性」渲染成红绿两张图，供上层按**可见面积**统计。

    为什么不用顶点比：内侧有多层发壳，顶点 31% 但外表面 44%/78%（2026-12-11 实测），
    按顶点定阈值会去做看不见的重绑。
    """
    import bpy
    import mathutils
    import tempfile

    me = hair.data
    for a in list(me.color_attributes):
        me.color_attributes.remove(a)
    col = me.color_attributes.new(name="cov", type="BYTE_COLOR", domain="POINT")
    for v in me.vertices:
        w = sum(g.weight for g in v.groups if g.group in ids)
        if w > 0.01:
            t = min(1.0, w / 0.6)
            col.data[v.index].color = (0.10, 0.85 * t + 0.10, 0.20, 1)   # 绿=发链
        else:
            col.data[v.index].color = (0.90, 0.12, 0.10, 1)               # 红=纯 Head

    sc = bpy.context.scene
    old = (sc.render.engine, sc.render.resolution_x, sc.render.resolution_y,
           sc.display.shading.light, sc.display.shading.color_type,
           sc.display.shading.show_cavity, sc.display.shading.show_shadows)
    hidden = []
    for o in bpy.data.objects:
        if o.type == "MESH" and o is not hair:
            hidden.append((o, o.hide_render))
            o.hide_render = True
    cam = bpy.data.objects.get("COVCAM")
    if cam is None:
        cam = bpy.data.objects.new("COVCAM", bpy.data.cameras.new("COVCAM"))
        sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = 0.34
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x, sc.render.resolution_y = 420, 540
    sh = sc.display.shading
    sh.light, sh.color_type, sh.show_cavity, sh.show_shadows = "FLAT", "VERTEX", False, False
    d = tempfile.mkdtemp(prefix="cov_")
    center = mathutils.Vector((0.0, 0.0, 0.86))
    out = {}
    for tag, pos in (("front", (1.2, 0.0, 0.0)), ("back", (-1.2, 0.0, 0.0))):
        cam.location = center + mathutils.Vector(pos)
        cam.rotation_mode = "QUATERNION"
        cam.rotation_quaternion = (center - cam.location).normalized().to_track_quat("-Z", "Y")
        path = os.path.join(d, "cov_%s.png" % tag)
        sc.render.filepath = path
        bpy.ops.render.render(write_still=True)
        out[tag] = path
    for o, h in hidden:
        o.hide_render = h
    (sc.render.engine, sc.render.resolution_x, sc.render.resolution_y,
     sh.light, sh.color_type, sh.show_cavity, sh.show_shadows) = old
    return out


def visible_coverage(png):
    """可见面积覆盖率 = 绿像素 /（绿+红）。渲染器只画了发件，背景灰不计。"""
    try:
        from PIL import Image
        import numpy as np
    except Exception:
        return None
    a = np.asarray(Image.open(png).convert("RGB")).astype(int)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    hair_px = (np.abs(r - g) > 25) | (np.abs(g - b) > 25)
    green = hair_px & (g > r + 20)
    red = hair_px & (r > g + 20)
    tot = int(green.sum() + red.sum())
    return round(float(green.sum()) / tot, 3) if tot else None


# ---------------------------------------------------------------- Blender 侧：一次采集全部事实
def collect(blend):
    import bpy

    bpy.ops.wm.open_mainfile(filepath=blend)
    from tools.geometry import facing as _facing
    from tools.gate import axis_guard as ag

    arms = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    facts = {"file": os.path.basename(blend), "armatures": len(arms)}
    if not arms:
        facts["ok"] = False
        return facts
    arms.sort(key=lambda o: len(o.data.bones), reverse=True)
    arm = arms[0]
    front, side, back, src, info = _facing.front_frame(arm)
    axes = ag.axes_from_front((front[0], front[1]))
    pts = ag.collect_points()
    guard = ag.tpose_guard(pts, axes)
    facts.update({
        "ok": True, "facing": info.get("facing"), "front": [round(front[0], 3), round(front[1], 3)],
        "facing_source": src, "guard": guard,
        "meshes": len([o for o in bpy.data.objects if o.type == "MESH"]),
        "verts": sum(len(o.data.vertices) for o in bpy.data.objects if o.type == "MESH"),
    })

    # 裙骨权重的实际作用范围：是否只落在裙带高度/宽度内
    scope = []
    lat = axes["lateral"]
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        ids = {g.index for g in o.vertex_groups if g.name.startswith("SKIRT")}
        if not ids:
            continue
        mw = o.matrix_world
        hit = []
        for v in o.data.vertices:
            w = sum(g.weight for g in v.groups if g.group in ids)
            if w > 0.01:
                hit.append(mw @ v.co)
        if not hit:
            continue
        lats = [abs(p[0] * lat[0] + p[1] * lat[1]) for p in hit]
        zs = [p[2] for p in hit]
        scope.append({"mesh": o.name, "n": len(hit), "lat_max": round(max(lats), 3),
                      "z": [round(min(zs), 3), round(max(zs), 3)],
                      "arm_hits": sum(1 for x in lats if x > 0.22)})
    facts["skirt_scope"] = scope

    facts["hair"] = hair_facts(arm, axes)

    # 法线卫生（C14）：与头发覆盖率无关，单独量。为什么要有——交付件头发在 STUDIO 光照下
    # 一片片方块暗斑，看着像「头顶裂了」；实测是 33.7% 面积的面法线整片朝里（背面朝光）。
    # 与权重撕裂无关（半链壳边长最大变 1.6mm）、与 z-fighting 无关（层间距中位 2.8mm）。
    try:
        from mesh import mesh_hygiene as mh
        hair_objs = [o for o in bpy.context.scene.objects if o.type == "MESH"
                     and any(g.name.upper().startswith("HAIR") for g in o.vertex_groups)]
        if hair_objs:
            hb = max(hair_objs, key=lambda o: len(o.data.vertices))
            hb_ref = None
            if arm.data.bones.get("Head") is not None:
                hb_ref = arm.matrix_world @ arm.data.bones["Head"].head_local
            facts["hygiene"] = mh.measure(hb, hb_ref)
            facts["hygiene"]["obj"] = hb.name
    except Exception as _e:            # 量不出来就报 GAP，不假装 PASS
        facts["hygiene"] = {"error": str(_e)[:120]}

    root = arm.data.bones.get("SKIRT-ROOT")
    facts["skirt_root"] = ({"parent": root.parent.name if root and root.parent else None,
                            "head_z": round(root.head_local.z, 3)} if root else None)
    facts["bone_count"] = len(arm.data.bones)
    return facts


# ---------------------------------------------------------------- 方向不变量（子进程）
def pose_invariants(blend):
    r = run_capture(blender_path.blender_argv(BLENDER, CANON, blend=blend, exit_code="1"))
    for ln in (r.stdout or "").splitlines():
        if ln.startswith("POSE_CANONICAL SUMMARY"):
            return {"raw": ln.strip(), "fail": int(ln.split("fail=")[1].split()[0]),
                    "poses": int(ln.split("poses=")[1].split()[0])}
    return {"raw": "", "fail": None, "error": (r.stdout + r.stderr)[-300:]}


# ---------------------------------------------------------------- 表
C12_STRETCH_WARN = 5.0    # C12b：90° 拉伸 p99 的告警线（只报数，不判 FAIL）
SEAM_BUDGET_MM = 3.0        # C7c：相邻壳（bind 相邻 ≤2.5mm、不同壳）允许张开
SEAM_OVER_PCT = 1.0         # 超预算对数占比上限


def seam_facts(blend):
    """C7c：邻壳张缝（静态预算式，见 seam_budget.py）。

    为什么单开一条：C7b 只查「壳内」混权，交付件 C7b 早 PASS 过、缝照样开在壳外。
    口径：bind 相邻 ≤2.5mm 的不同壳顶点对，预测张开 = |Σ Δw_b · dv_b|（蒙皮线性，与真跑物理误差 0.00mm）。
    """
    import json as _json
    r = run_capture(py_argv(registry.find_script(HERE, "seam_budget.py"), blend, "--budget", SEAM_BUDGET_MM, "--json"))
    for ln in (r.stdout or "").splitlines():
        if ln.startswith("{"):
            return _json.loads(ln)
    return {"error": (r.stdout + r.stderr)[-160:]}


def build_rows(facts, pose, asset, hair_low_min=None, humanoid=None):
    rows = []

    def add(cid, claim, status, evidence):
        rows.append({"id": cid, "claim": claim, "status": status, "evidence": evidence})

    hf0 = facts.get("hair") or {}
    st = hf0.get("stability") or {}
    add("C0", "判据自检：整体旋转 40° 交叠不变", PASS if st.get("ok") else FAIL,
        "交叠 %s → %s（变了就是量到求值时机，不是几何）" % (st.get("base"), st.get("rotated")))

    g = facts.get("guard") or {}
    e = g.get("extents") or {}
    add("C1", "朝向可判且件内一致", PASS if facts.get("ok") else FAIL,
        "facing=%s（%s）" % (facts.get("facing"), facts.get("facing_source")))
    add("C2", "手臂/手袖几何存在（错轴必红）", PASS if g.get("ok") else FAIL,
        "左右 %.3f / 前后 %.3f = %.2f 倍，手臂区 %d 顶点 z%s"
        % (e.get("lateral", 0), e.get("front", 0), g.get("ratio") or 0,
           g.get("arm_region_verts", 0), g.get("arm_z")))

    scope = facts.get("skirt_scope") or []
    dirty = [s for s in scope if s["arm_hits"] or s["lat_max"] > SKIRT_LAT_MAX or s["z"][1] > SKIRT_Z_MAX]
    add("C3", "裙骨权重不外溢（不上手袖/上身）", FAIL if dirty else (PASS if scope else GAP),
        "受裙骨影响 %d 个件 / %d 顶点，最宽 |lat| %.3f，最高 z %.3f，手袖区命中 %d"
        % (len(scope), sum(s["n"] for s in scope),
           max([s["lat_max"] for s in scope], default=0),
           max([s["z"][1] for s in scope], default=0),
           sum(s["arm_hits"] for s in scope)))

    if pose.get("fail") is None:
        add("C4", "方向不变量（9 姿势）", GAP, "pose_canonical 无输出：%s" % (pose.get("error", "")[-80:]))
    else:
        add("C4", "方向不变量（9 姿势）", PASS if pose["fail"] == 0 else FAIL,
            "poses=%d fail=%d" % (pose["poses"], pose["fail"]))

    ps = ((asset or {}).get("measured") or {}).get("physics_static") or {}
    built = (asset or {}).get("built_at") or "?"
    for cid, key, warn, fail, label in (
            ("C5", "裙", SKIRT_SAG_WARN, SKIRT_SAG_FAIL, "裙静止垂落 ≤%.0fmm" % SKIRT_SAG_FAIL),
            ("C6", "发", HAIR_SAG_WARN, HAIR_SAG_FAIL, "发静止垂落 ≤%.0fmm" % HAIR_SAG_FAIL)):
        v = (ps.get(key) or {}).get("max_mm")
        if v is None:
            add(cid, label, GAP, "asset.json 无记录")
        else:
            hit = (facts.get("hair") or {}) if key == "发" else None
            cov = ""
            if hit and hit.get("ok"):
                cov = "；覆盖 %d/%d 顶点（读数只代表这部分几何）" % (hit["covered"], hit["total"])
            add(cid, label, PASS if v <= warn else (FAIL if v > fail else GAP),
                "%s mm（构建记录 %s，非本次实测）%s" % (v, built, cov))

    hf = facts.get("hair") or {}
    if not hf.get("ok"):
        add("C7", "低位发覆盖率", GAP, hf.get("reason", "无发件"))
        add("C8", "深低头不穿领", GAP, "无发件")
    else:
        cf, cb = hf.get("cov_front"), hf.get("cov_back")
        if cf is None or cb is None:
            add("C7", "可见面积覆盖率（发链驱动）", GAP, "覆盖图没渲出来 / 无 PIL")
        else:
            ok = cf >= COV_FRONT_MIN and cb >= COV_BACK_MIN
            add("C7", "可见面积覆盖率 正面≥%.0f%% 背面≥%.0f%%" % (COV_FRONT_MIN * 100, COV_BACK_MIN * 100),
                PASS if ok else FAIL,
                "正面 %.0f%%（差 %.0f pt） 背面 %.0f%%（差 %.0f pt）；顶点口径 %d/%d=%.0f%% 虚低（内侧多层壳）"
                % (cf * 100, (COV_FRONT_MIN - cf) * 100, cb * 100, (COV_BACK_MIN - cb) * 100,
                   hf["covered"], hf["total"], hf["cover_ratio"] * 100))
        bd = hf.get("bend") or {}
        f0 = (bd.get("0") or {}).get("face", 0)
        f40 = (bd.get("40") or {}).get("face", 0)
        b40 = (bd.get("40") or {}).get("body", 0)
        b60 = (bd.get("60") or {}).get("body", 0)
        sh_ = hf.get("shells") or {}
        add("C7b", "片内权重一致（半链壳 = 0）", PASS if not sh_.get("mixed") else FAIL,
            "发件 %d 个连通壳（中位 5 顶点，最大 337）；半链壳 %d 个 / %d 顶点 → 摆起来片内会撕"
            % (sh_.get("n", 0), sh_.get("mixed", 0), sh_.get("mixed_verts", 0)))
        add("C8", "低头 %d° 发不穿领（衣区 ≤%d 对）" % (HAIR_BEND_DEG, HAIR_BODY_MAX),
            PASS if b40 <= HAIR_BODY_MAX else FAIL,
            "衣区（双侧都在颈线 %.2f 下）0°=%d 40°=%d 60°=%d"
            % (hf.get("z_neck", 0), (bd.get("0") or {}).get("body", 0), b40, b60))
        z40 = (bd.get("40") or {}).get("face_z")
        zmed = (bd.get("40") or {}).get("face_zmed")
        d = f40 - f0
        ok = d <= HAIR_SCALP_DELTA_MAX and (zmed is None or zmed >= HAIR_SCALP_ZMIN)
        add("C8b", "低头 %d° 发-头皮增量 ≤%d 且只在头顶（z≥%.2f）" % (HAIR_BEND_DEG, HAIR_SCALP_DELTA_MAX, HAIR_SCALP_ZMIN),
            PASS if ok else FAIL,
            "Δ%+d（0°=%d → 40°=%d），交叠高度 z%s 中位 %s；全 Head 刚性对照→Δ+0（增量来自皮肤颈骨过渡滞后）"
            % (d, f0, f40, z40, zmed))

    sr = facts.get("skirt_root") or {}
    if not humanoid:
        add("C9", "humanoid 必需槽位覆盖", GAP, "同目录没有 .vrm 或 rig_name_map 没产出")
    else:
        add("C9", "humanoid 必需槽位覆盖", PASS if humanoid.get("ok") else FAIL,
            "COVER %s missing=%s；SKIRT-ROOT parent=%s"
            % (humanoid.get("cover"), humanoid.get("missing"), sr.get("parent")))

    ba = ((asset or {}).get("measured") or {}).get("by_angle") or {}

    def band(lo, hi):
        return sorted((float(k), v or {}) for k, v in ba.items()
                      if lo <= float(k) <= hi and (v or {}).get("n") is not None)

    # 2026-12-12 改口径：C10/C12 从「判好坏」改为「报数」。
    # 理由（本轮实测）：穿透是角度的函数、与落速无关；VRM 弹簧骨只有刚度/阻尼/重力/半径，
    # 没有穿透深度上限（MMD 靠关节限位+碰撞组，Magica 靠 Penetration/Keep shape），
    # 碰撞体要么埋在大腿面里（r=55mm 读数一个点不变）、要么一碰就把裙推开（squat sag 82mm）。
    # 所以这一层修不掉，只能登记；再拿它当 FAIL 只会反复触发返工。
    add("C10", "顶环 50/50 恒定内穿（z≈0.525）", KNOWN,
        "静息即 50 点陷进大腿、可见率≈0；恒定状态而非概率事件，需产品定「允许多少常量内穿」")
    ov = ((asset or {}).get("measured") or {}).get("overlap_vis") or {}
    rr = (ov.get("rows") or {})

    def op(mod, ang, piece="tripo_part_7", field="svis"):
        r = (rr.get("%s_%d" % (mod, ang)) or {}).get(piece) or {}
        return r.get(field)

    if op("rigid", 45) is None:
        add("C12a", "裙-腿可见穿透（分件报数）", GAP,
            "asset.json 缺 measured.overlap_vis，跑 poke_split.py -- ... asset=<asset.json>")
    else:
        # 2026-12-12 再换口径：把所有裙件加总会互相抵消（内衬与外裙方向相反），
        # 且腿在内衬外 ≠ 看得见。只认最外层 part_7 的「腿三角落在裙面外侧」。
        add("C12a", "裙-腿可见穿透（只认外裙，报数不判好坏）", KNOWN,
            "露在外裙外侧：rigid 30°=%s / 45°=%s / 60°=%s / 90°=%s 三角（%s/%s/%s/%s mm²）；"
            "spring 30°=%s（2~3 倍，起坡段被拖回腿上）/45°=%s/60°=%s/90°=%s；"
            "内衬另有相交但不可见，单列不计入。"
            "⚠ 口径待校准：phantom_calib 用已知真值验过，「腿三角在裙面外侧」不单调、深度不成比例，"
            "此四组数只作趋势参考，不得当验收依据"
            % (op("rigid", 30), op("rigid", 45), op("rigid", 60), op("rigid", 90),
               op("rigid", 30, field="area_mm2"), op("rigid", 45, field="area_mm2"),
               op("rigid", 60, field="area_mm2"), op("rigid", 90, field="area_mm2"),
               op("spring", 30), op("spring", 45), op("spring", 60), op("spring", 90)))

    b90 = ba.get("90") or {}
    if b90.get("stretch_p99_mm") is None:
        add("C12b", "90° 抬腿拉伸 p99（报数）", GAP, "asset.json 缺 90° 的 stretch_p99_mm")
    else:
        st = [float(v.get("stretch_p99_mm") or 0.0) for _d, v in band(45, 60)]
        add("C12b", "90° 抬腿拉伸 p99（报数，warn %.0fmm）" % C12_STRETCH_WARN, KNOWN,
            "90°=%.2fmm，45–60° 段 %.2f–%.2fmm；90° 独有（腿抬出裙腔后整条裙被拖走），45–60° 不触发"
            % (float(b90["stretch_p99_mm"]), min(st), max(st)) if st else "90°=%.2fmm" % float(b90["stretch_p99_mm"]))

    sm = facts.get("seam") or {}
    if sm.get("error") or not sm:
        add("C7c", "邻壳张缝 ≤%.0fmm（跨境对 ≤%.0f%%）" % (SEAM_BUDGET_MM, SEAM_OVER_PCT), GAP,
            sm.get("error", "未量"))
    else:
        ok = sm["pred"]["p99"] <= SEAM_BUDGET_MM and sm["over_budget_pct"] <= SEAM_OVER_PCT
        top = list(sm["bones"].items())[:2]
        add("C7c", "邻壳张缝 ≤%.0fmm（跨境对 ≤%.0f%%）" % (SEAM_BUDGET_MM, SEAM_OVER_PCT),
            PASS if ok else FAIL,
            "%d 对，预测 p99 %.2f / max %.2f mm，超预算 %d 对（%.1f%%）；主因 %s"
            % (sm["pairs"], sm["pred"]["p99"], sm["pred"]["max"], sm["over_budget_pairs"],
               sm["over_budget_pct"], "、".join("%s %.0f%%" % (k, v["share"]) for k, v in top)))

    hy = facts.get("hygiene") or {}
    if hy.get("error") or not hy:
        add("C14", "发件法线朝内 ≤%.0f%%（暗斑）" % (INWARD_MAX * 100), GAP, hy.get("error", "无发件/未量"))
    else:
        # 2026-12-11 撤回：本法线口径曾被当成「头顶裂」的判据，4 组同机位矩阵否掉了——
        # 暗像素 6.61 / 6.15 / 6.59 / 6.18%（cavity×法线），修法线只值 0.4pt。
        # 暗斑真因是发卡层间缝 + 内侧无光；EEVEE 双面渲染下只剩细缝。降为 KNOWN 只报数。
        add("C14", "发件法线朝内（暗斑，无阈值：已证与暗斑无关）", KNOWN,
            "%s 朝内面积 %.1f%%（混乱 %.1f%% + 整片翻面 %.1f%%），壳 %d 个"
            % (hy.get("obj"), hy["inward"] * 100, hy["mixed"] * 100, hy["flipped"] * 100, hy["n_shells"]))
    return rows


def humanoid_cover(blend):
    """同目录 .vrm → rig_name_map 的必需槽位覆盖（15/15 才算过）。"""
    d = os.path.dirname(os.path.abspath(blend))
    vrms = [f for f in sorted(os.listdir(d)) if f.lower().endswith((".vrm", ".glb"))]
    if not vrms:
        return None
    tool = os.path.join(HERE, "rig/rig_name_map.py")
    if not os.path.exists(tool):
        return None
    r = run_capture(py_argv(tool, "--glb", os.path.join(d, vrms[0])))
    for ln in (r.stdout or "").splitlines():
        if ln.startswith("COVER"):
            parts = ln.split()
            cover = parts[1] if len(parts) > 1 else "?"
            miss = ln.split("missing=")[1].strip() if "missing=" in ln else "?"
            ok = miss in ("-", "", "None") and "/" in cover and                 cover.split("/")[0] == cover.split("/")[1]
            return {"ok": ok, "cover": cover, "missing": miss, "file": vrms[0]}
    return None


def main(argv):
    if "--" in sys.argv:                      # blender -P 传参：只取 "--" 之后
        argv = _argv()
    if "--facts" in argv:                     # blender 内部入口，必须在 argparse 之前拦
        blend = [x for x in argv if not x.startswith("--")][0]
        print(json.dumps(collect(blend), ensure_ascii=False))
        return 0
    ap = argparse.ArgumentParser()
    ap.add_argument("blend", nargs="?", default=DEFAULT_BLEND)
    ap.add_argument("--asset", default=DEFAULT_ASSET)
    ap.add_argument("--no-pose", action="store_true", help="跳过 9 姿势方向不变量（省 ~10s）")
    ap.add_argument("--hair-low-min", type=float, default=None,
                    help="低位发覆盖率下限（0~1）；不给则 C7 恒为 GAP（阈值属产品口径）")
    ap.add_argument("--strict", action="store_true", help="GAP 也算失败（rc=3），用于补缺口阶段")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if not os.path.exists(a.blend):
        print("COVERAGE 输入错误：找不到 %s" % a.blend)
        return 2

    p = run_capture(blender_path.blender_argv(BLENDER, os.path.abspath(__file__), a.blend, "--facts",
                                              factory_startup=True, exit_code="1"))
    line = ""
    for ln in (p.stdout or "").splitlines():
        if ln.strip().startswith("{"):
            line = ln.strip()
    if not line:
        print("COVERAGE 输入错误：blender 没产出事实\n" + "\n".join((p.stdout or "").splitlines()[-8:]))
        return 2
    facts = json.loads(line)
    if (facts.get("hair") or {}).get("cov_png"):
        pngs = facts["hair"]["cov_png"]
        facts["hair"]["cov_front"] = visible_coverage(pngs.get("front", ""))
        facts["hair"]["cov_back"] = visible_coverage(pngs.get("back", ""))
    pose = {"fail": None} if a.no_pose else pose_invariants(a.blend)
    asset = read_json(a.asset) if os.path.exists(a.asset) else None
    humanoid = humanoid_cover(a.blend)
    facts["seam"] = seam_facts(a.blend)
    rows = build_rows(facts, pose, asset, hair_low_min=a.hair_low_min, humanoid=humanoid)

    n = {k: sum(1 for r in rows if r["status"] == k) for k in (PASS, FAIL, GAP, KNOWN)}
    if a.json:
        print(json.dumps({"rows": rows, "summary": n, "facts": facts}, ensure_ascii=False, indent=1))
    else:
        print("覆盖表  %s  (%d 网格 / %d 顶点 / %d 骨)"
              % (facts.get("file"), facts.get("meshes", 0), facts.get("verts", 0), facts.get("bone_count", 0)))
        print("-" * 96)
        for r in rows:
            print("%-4s %-6s %-30s %s" % (r["id"], r["status"], r["claim"], r["evidence"]))
        print("-" * 96)
        print("COVERAGE PASS=%d FAIL=%d GAP=%d KNOWN=%d" % (n[PASS], n[FAIL], n[GAP], n[KNOWN]))
    if n[FAIL]:
        return 1
    if n[GAP] and a.strict:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
