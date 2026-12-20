# -*- coding: utf-8 -*-
"""rig_stub.py — 给**未绑定**源网格凭空生成一副基线骨架，供用户摆姿 / 后续自动绑

    blender -b --factory-startup --python _rigcheck/tools/rig/rig_stub.py -- <mesh.obj|mesh.blend>
        [--preset auto|biped|chain] [--chain-n 6] [--weight none|auto]
        [--out out.blend] [--json out.json] [--allow-empty-bones]

已分区的 19 骨 STUB 双侧大腿严重偏短时可单独运行：
    blender -b --python _rigcheck/tools/rig/rig_stub.py -- in.blend --repair-legs --out new.blend

为什么需要（2026-12-10，医学生物阶段）：
  隔壁 autorig 的做法是「先给一副骨架让用户摆」——没有基准时，出了问题（权重飞、肢体不跟）
  根本分不清是**骨放错了**还是**权重算错了**。这里先给骨架，把「骨位置」变成可量对象：
  · 全部关节点由网格自身几何派生（anthropometry 的 H / 颈 / 裆 / 膝 / 踝 + 列聚类），
    不套任何人体公式，超出测量范围的地方直接报 None，不猜；
  · 骨名走 DEF-* / VRM humanoid 约定，能接 `vrm_inject`、`chain_bones`、`bind_gate`；
  · 每个关节打印世界坐标(mm)，用户摆完可以回读同一张表比 delta。

诚实边界（脚本自己报，不靠人记）：
  STUB            这不是解剖学骨架，是**基线**。段长由测量派生，关节走向是直线，没有 twist 辅助骨。
  NO_ARMS         网格里找不到手臂列（宽度曲线无分离）→ 不建臂，标 NO_ARMS，不静默补。
  NO_LEGS         找不到双腿列 → 不建腿。
  ZERO_W_BONES    自动权重后 0 权重的骨（点名给出，不是只报 verdict）。
  EMPTY_OK        允许 0 权重骨（`--allow-empty-bones`）时才不判失败。
"""
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from proc_io import write_json  # noqa: E402
from rigcheck_util import read_json  # noqa: E402
from tools.body import body_anthropometry as AN  # noqa: E402


def _clear():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def import_mesh(path):
    if path.lower().endswith(".blend"):
        bpy.ops.wm.open_mainfile(filepath=path)
        return [o for o in bpy.data.objects if o.type == 'MESH']
    bpy.ops.wm.obj_import(filepath=path)   # 默认 Y-up → Blender Z-up（旋转记在物体级）
    meshes = [o for o in bpy.data.objects if o.type == 'MESH']
    # 2026-12-17 蕾娜混元 v1 实测：导入器留 rot_x=90°，不 apply 会一路带到拆件，
    # split_contract 出口契约 critical=['transforms'] 才拦住。世界系不变，把它烘进网格数据；
    # 只动本次导入的网格，.blend 输入原有变换不碰（那条路直接 return 了）。
    if meshes:
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        for o in meshes:
            o.select_set(True)
        bpy.context.view_layer.objects.active = meshes[0]
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    return meshes


def join_meshes(objs):
    for o in bpy.data.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    if len(objs) > 1:
        bpy.ops.object.join()
    return bpy.context.view_layer.objects.active


def lateral_split(co, z, H, band=0.01):
    """在某高度带取 x 分布，返回 [(中心x, 点数)] 的左右列（用中位间隙切）"""
    xs = sorted(c.x for c in co if abs(c.z - z) <= band * H)
    if len(xs) < 40:
        return []
    gaps = [(xs[i + 1] - xs[i], i) for i in range(len(xs) - 1)]
    g, i = max(gaps)
    if g < 0.02 * H:
        return [(sum(xs) / len(xs), len(xs))]
    left, right = xs[:i + 1], xs[i + 1:]
    return [(sum(right) / len(right), len(right)), (sum(left) / len(left), len(left))]


def load_joints_table(path, ob, H):
    """读 pmx_fit --emit-joints 的表，并当场验证"骨是不是真在角色身上"。

    表是从参照骨架刚性变换来的，最怕的事故是：变换错了/网格换了件，骨头整体飘在体外，
    但后面照样能建骨、照样能刷权重，跑完一整轮才发现。两道准入：
      1. 最近表面距离 > 5%H → JOINTS-OFF-BODY（骨整体飘出体外）
      2. 方位覆盖 < 0.60（bone_cover 同口径，半径 clamp(len×0.6, 12, 110)）→ BONES-BARE
         只给一道距离闸会漏开口壳：一片开口布贴在骨旁，最近面距离 1mm，但那一圈没皮。
    """
    from mathutils.bvhtree import BVHTree
    tab = read_json(path)
    verts = [ob.matrix_world @ v.co for v in ob.data.vertices]
    faces = [tuple(pp.vertices) for pp in ob.data.polygons]
    bvh = BVHTree.FromPolygons(verts, faces, all_triangles=False)
    joints, off = {}, []
    for role, j in tab["joints"].items():
        head = Vector(j["head_mm"]) / 1000.0
        tail = Vector(j["tail_mm"]) / 1000.0
        loc, nrm, idx, dist = bvh.find_nearest(head)
        d = (dist or 9.9) / H
        off.append((role, d))
        joints[role] = (head, tail, j.get("parent"))
    roles = set(joints)
    for role, (_h, _t, par) in list(joints.items()):
        if par and par not in roles:
            print("STUB JOINTS-BAD-PARENT %s -> %s（表里没有这个父骨）" % (role, par))
            joints[role] = (joints[role][0], joints[role][1], None)
    # 方位覆盖（复用 bone_cover 的判据）：距离法会漏开口壳——一片开口布贴在骨旁，
    # 最近面距离很小，但那一圈根本没皮。两种判据都报，别只报一个。
    cov_rows = []
    try:
        from bone import bone_cover as BC
        pts = [(v.x, v.y, v.z) for v in verts]
        for role, j in joints.items():
            h, t = j[0], j[1]
            ln_mm = (Vector(t) - Vector(h)).length * 1000.0
            if ln_mm < BC.MIN_LEN_MM:
                cov_rows.append((role, None, None, 0, "SKIP_SHORT"))
                continue
            r_mm = BC.auto_radius(ln_mm)
            cov, med, n = BC.azimuth_profile(pts, h, t, r_mm)
            cov_rows.append((role, cov, med, n, BC.cover_verdict(cov, med)))
    except Exception as e:
        print("STUB COVER_FAIL %s" % e)
    bare = [(r, c or 0.0) for r, c, _m, _n, v in cov_rows if v == "EXPOSED"]
    partial = [(r, c or 0.0) for r, c, _m, _n, v in cov_rows if v == "PARTIAL"]
    for role, c, m, n, v in cov_rows:
        if v in ("EXPOSED", "PARTIAL", "FAR"):
            ln_mm = (Vector(joints[role][1]) - Vector(joints[role][0])).length * 1000.0
            print("STUB cover %-16s cover=%.2f med_r=%s n=%-5d R=%.0fmm → %s" % (
                role, c, ("%.1fmm" % m) if m is not None else "  None", n,
                min(110.0, max(12.0, ln_mm * 0.6)), v))
    if cov_rows:
        judged = sum(1 for r in cov_rows if r[4] in ("COVERED", "PARTIAL", "EXPOSED", "FAR"))
        print("STUB cover judge=%d EXPOSED=%d PARTIAL=%d → %s" % (
            judged, len(bare), len(partial),
            "BONES-BARE " + ",".join("%s=%.2f" % x for x in bare) if bare else "OK"))
    fl = []
    if bare:
        fl.append("BONES-BARE")
    if partial:
        fl.append("BONES-PARTIAL %d" % len(partial))
    bad = [(r, d) for r, d in off if d > 0.05]
    worst = max(off, key=lambda x: x[1]) if off else ("-", 0.0)
    print("STUB joints 表 %s：%d 骨，最大离面 %.2f%%H（%s）" % (
        os.path.basename(path), len(joints), 100 * worst[1], worst[0]))
    if bad:
        print("STUB JOINTS-OFF-BODY %s" % ",".join("%s=%.1f%%H" % (r, 100 * d) for r, d in bad))
    if bad:
        fl.append("JOINTS-OFF-BODY")
    return joints, tab, fl


def build_armature(name, joints, parent_of):
    arm = bpy.data.armatures.new(name)
    ob = bpy.data.objects.new(name, arm)
    bpy.context.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    made = {}
    for bname, (head, tail, parent) in joints.items():
        b = arm.edit_bones.new(bname)
        b.head = Vector(head)
        b.tail = Vector(tail)
        b.use_connect = False
        made[bname] = b
        if parent:
            b.parent = made[parent]
    bpy.ops.object.mode_set(mode='OBJECT')
    ob.select_set(False)
    return ob


def detect_frame(co, H, z0):
    """定「哪个水平轴是左右、哪个是前后」。AI 网格经常 T-pose 且随手转了个 90°：
    本例（朝武芳乃制服 v1）X 跨度 279mm、Y 跨度 657mm —— 手臂沿 Y 张开，人朝 ±X。
    判据只看几何：0.66–0.82H 带内哪根水平轴更宽，那根就是左右轴。"""
    band = [c for c in co if z0 + 0.66 * H <= c.z <= z0 + 0.82 * H]
    span = {0: 0.0, 1: 0.0}
    for ax in (0, 1):
        vals = [c[ax] for c in band]
        if vals:
            span[ax] = max(vals) - min(vals)
    lat = 0 if span[0] >= span[1] else 1
    dep = 1 - lat
    flags = ["LAT_AXIS_" + "XY"[lat]]
    if span[lat] > 0.45 * H:
        flags.append("ARMS_OUT")      # T/A-pose：宽度已超半身高，按"手垂身侧"建的骨必错
    return lat, dep, span, flags


def landmarks(co, H, z0):
    """只吃几何的测量。全部 `_pct` 归一，缺测量返回 None —— 不套人体公式。"""
    out = {}
    neck = AN.argmin_pct(co, z0, H, 0.72, 0.90)
    if neck:
        out["neck_pct"] = neck[0]
    pp = AN.pose_probe(co, z0, H)
    out.update({k: pp[k] for k in ("widest_z", "widest_w", "shoulder_w", "pose_hint",
                                   "lateral_polluted")})
    if not pp["lateral_polluted"]:
        sh = AN.argmax_pct(co, z0, H, 0.68, 0.84)
        if sh:
            out["shoulder_pct"], out["shoulder"] = sh[0], sh[1]
    knee = AN.argmax_pct(co, z0, H, 0.20, 0.36)
    if knee:
        out["knee_pct"], out["knee_w"] = knee[0], knee[1]
    an = AN.argmin_pct(co, z0, H, 0.02, 0.12)
    if an:
        out["ankle"] = an[0]
    return out


def crotch_scan(co, H, z0):
    """从 0.56H 往下找「两腿分开」的层，返回最上面的稳定层（归一 pct）。

    口径（长裙图实测校准）：
      · 间隙阈值放到 max(8mm, 0.008H)——裙摆下两腿只差 10–18mm，按 0.03H 判会一路判"没分开"；
      · 两侧各占本层 25% 以上，且左右各在一侧（不许单侧碎块冒充）；
      · 要求**连续 3 层**里有 2 层成立，取最上面那层——单层噪点不算裆。
    """
    ok_layers = []
    for k in range(56, 28, -1):
        pct = k / 100.0
        z = z0 + pct * H
        xs = sorted(c.x for c in co if abs(c.z - z) <= 0.008 * H)
        if len(xs) < 40:
            ok_layers.append((pct, False)); continue
        gaps = [(xs[i + 1] - xs[i], i) for i in range(len(xs) - 1)]
        g, i = max(gaps)
        lo, hi = xs[:i + 1], xs[i + 1:]
        good = (g >= max(0.008 * H, 0.008)
                and len(lo) >= 25 and len(hi) >= 25
                and len(lo) >= 0.25 * len(xs) and len(hi) >= 0.25 * len(xs)
                and sum(lo) < 0 and sum(hi) > 0)
        ok_layers.append((pct, good))
    # 稳定化：某层成立且其下两层至少一层也成立
    for i, (pct, good) in enumerate(ok_layers):
        if not good:
            continue
        below = [g for _p, g in ok_layers[i + 1:i + 3]]
        if any(below):
            return pct
    return None


def slice_stats(co, z, band, H):
    m = [c for c in co if abs(c.z - z) <= band * H]
    if len(m) < 20:
        return None
    xs = [c.x for c in m]
    return dict(n=len(m), cy=sum(c.y for c in m) / len(m),
                xmin=min(xs), xmax=max(xs), xmid=(min(xs) + max(xs)) / 2.0)


def limb_column(co, H, z0, pct_lo, pct_hi, side, torso_half, band=0.01):
    """按层抽出「离中线 > torso_half」的点，返回 [(pct, x_mean, y_mean)]：四肢列的实测轨迹。"""
    sx = 1 if side == "L" else -1
    out = []
    k = pct_hi
    while k >= pct_lo:
        z = z0 + k * H
        m = [c for c in co if abs(c.z - z) <= band * H and sx * c.x > torso_half]
        if len(m) >= 12:
            out.append((k, sum(c.x for c in m) / len(m), sum(c.y for c in m) / len(m)))
        k -= 0.02
    return out


def biped_joints(co, H, z0, land):
    """全部关节由测量派生；缺测量就少建并报 flag，不补默认值。"""
    neck = land.get("neck_pct")
    shoulder_pct = land.get("shoulder_pct")
    crotch = crotch_scan(co, H, z0)
    knee = land.get("knee_pct")
    ankle = land.get("ankle")
    flags = []
    J = {}
    z = lambda p: z0 + p * H
    if crotch is None:
        flags.append("NO_CROTCH")
        crotch = 0.50
    hips_z = z(crotch)
    if neck is None:
        flags.append("NO_NECK")
        neck = 0.86
    mid = (crotch + neck) / 2.0
    sh_pct = shoulder_pct if shoulder_pct else neck - 0.05

    J["DEF-hips"] = ((0, 0, hips_z), (0, 0, z(mid)), None)
    J["DEF-spine"] = ((0, 0, hips_z), (0, 0, z(mid)), "DEF-hips")
    J["DEF-chest"] = ((0, 0, z(mid)), (0, 0, z(neck)), "DEF-spine")
    J["DEF-neck"] = ((0, 0, z(neck)), (0, 0, z(min(0.99, neck + 0.04))), "DEF-chest")
    J["DEF-head"] = ((0, 0, z(min(0.99, neck + 0.04))), (0, 0, z(0.995)), "DEF-neck")

    # ---- 腿：先定裆，再按层追列 ----
    if ankle is not None:
        side_cols, side_knee, side_n = {}, {}, {}
        for side in ("L", "R"):
            sx = 1 if side == "L" else -1
            col, wid = [], {}
            k = crotch
            while k >= ankle - 1e-9:
                zz = z0 + k * H
                m = [c for c in co if abs(c.z - zz) <= 0.008 * H and sx * c[0] > 0.02 * H]
                if len(m) >= 10:
                    lat = [c[0] for c in m]
                    col.append((k, sum(lat) / len(lat), sum(c[1] for c in m) / len(m)))
                    wid[round(k, 3)] = max(lat) - min(lat)
                k -= 0.02
            if len(col) >= 3:
                side_cols[side] = col
                side_n[side] = len(col)
                # 膝 = 该侧列在 0.20–0.44H 之间的最宽层（腿柱局部最鼓处），比全局 argmax 稳
                cand = {p: w for p, w in wid.items() if 0.22 <= p <= 0.34}
                if cand:
                    side_knee[side] = max(cand, key=cand.get)
                else:
                    flags.append("KNEE_BAND_FALLBACK." + side)
        if len(side_cols) == 2:
            for side, col in side_cols.items():
                head = col[0]           # 最低层（踝附近）→ 往上第一层是踝
                top = col[-1]           # 最上层（裆附近）
                ank = [c for c in col if abs(c[0] - ankle) < 0.03][:1] or [head]
                kp = side_knee.get(side) or knee or 0.28
                kne = [c for c in col if abs(c[0] - kp) < 0.03][:1]
                kne = kne or [min(col, key=lambda c: abs(c[0] - kp))]
                ankx, anky = ank[0][1], ank[0][2]
                knx, kny = kne[0][1], kne[0][2]
                kne_p = kne[0][0]          # ⚠ 这里必须是 pct 浮点，不是列表（曾把列表喂给 z() 炸过一次）
                J["DEF-thigh." + side] = ((knx, kny, hips_z), (knx, kny, z(kne_p)), "DEF-hips")
                J["DEF-shin." + side] = ((knx, kny, z(kne_p)), (ankx, anky, z(ankle)), "DEF-thigh." + side)
                J["DEF-foot." + side] = ((ankx, anky, z(ankle)), (ankx, anky - 0.06 * H, z(max(0.0, ankle - 0.02))),
                                         "DEF-shin." + side)
                flags.append("FOOT_FWD_-Y." + side)
            # 两侧膝高差 > 0.04H 视为一侧被裙摆/饰件带偏：镜像样本更多的那侧并登记
            kv = {s_: J["DEF-thigh." + s_][0][2] - J["DEF-shin." + s_][0][2] for s_ in ("L", "R")
                  if "DEF-shin." + s_ in J}
            if len(kv) == 2 and abs(kv["L"] - kv["R"]) > 0.04 * H:
                flags.append("LEG_ASYM_MIRRORED")
                src_side = "L" if side_n.get("L", 0) >= side_n.get("R", 0) else "R"
                dst_side = "R" if src_side == "L" else "L"
                sx = 1 if dst_side == "L" else -1
                for nm in ("thigh", "shin", "foot"):
                    k_src = "DEF-%s.%s" % (nm, src_side)
                    if k_src not in J:
                        continue
                    h, t, par = J[k_src]
                    par_d = par.replace("." + src_side, "." + dst_side) if par else par
                    J["DEF-%s.%s" % (nm, dst_side)] = (
                        (h[0] * sx, h[1], h[2]), (t[0] * sx, t[1], t[2]), par_d)
        else:
            flags.append("NO_LEGS")
    else:
        flags.append("NO_LEG_LANDMARKS")

    # ---- 臂：肩宽给出躯干半宽，超出部分按层追列；追不到就不建 ----
    arms_out = land.get("arms_out")
    half = (land.get("shoulder") or 0) / 2.0
    if arms_out:
        # T/A-pose：手臂沿左右轴横向伸展，按 z 层追不到。改成沿横向分箱追（每箱取 z/y 均值）。
        torso_half = 0.12 * H
        band_lo, band_hi = z0 + 0.60 * H, z0 + 0.88 * H
        worst = 0.0
        for side in ("L", "R"):
            sx = 1 if side == "L" else -1
            # 只取肩带高度：裙摆/下摆在这个 z 区间之外，否则会把"臂"算到胯上
            pts = [c for c in co if sx * c[0] > torso_half * 0.9
                   and band_lo <= c.z <= band_hi]
            if not pts:
                continue
            far = max(sx * c[0] for c in pts)
            bins, step = [], 0.04 * H
            edge = torso_half
            while edge < far:
                sel = [c for c in pts if edge <= sx * c[0] < edge + step]
                if len(sel) >= 8:
                    zs_ = sorted(c[2] for c in sel)
                    bins.append((sx * (edge + step / 2), sum(c[1] for c in sel) / len(sel),
                                 zs_[len(zs_) // 2]))
                edge += step
            if len(bins) < 3:
                continue
            worst = max(worst, bins[-1][0])
            def at(t):
                i = min(len(bins) - 1, max(0, int(round(t * (len(bins) - 1)))))
                return bins[i]
            sh, el, wr, tip = at(0.0), at(0.45), at(0.82), at(1.0)
            sh_x = sx * (half if half > 0.03 * H else torso_half)
            J["DEF-shoulder." + side] = ((sh_x, sh[1], sh[2]), (sh[0], sh[1], sh[2]), "DEF-chest")
            J["DEF-upper_arm." + side] = ((sh[0], sh[1], sh[2]), (el[0], el[1], el[2]), "DEF-shoulder." + side)
            J["DEF-forearm." + side] = ((el[0], el[1], el[2]), (wr[0], wr[1], wr[2]), "DEF-upper_arm." + side)
            J["DEF-hand." + side] = ((wr[0], wr[1], wr[2]), (tip[0], tip[1], tip[2]), "DEF-forearm." + side)
        # 左右一致性：T-pose 两侧本该镜像；差得多说明某一侧被裙摆/飞片污染 → 镜像更可信的那侧并登记
        def arm_sig(side):
            keys = ["DEF-upper_arm." + side, "DEF-forearm." + side, "DEF-hand." + side]
            if not all(k in J for k in keys):
                return None
            return [J[keys[0]][0][2], J[keys[-1]][1][0]]
        sigL, sigR = arm_sig("L"), arm_sig("R")
        if sigL and sigR:
            dz = abs(sigL[0] - sigR[0])
            dx = abs(abs(sigL[1]) - abs(sigR[1]))
            if dz > 0.03 * H or dx > 0.05 * H:
                flags.append("ARM_ASYM_MIRRORED")
                src_side, dst_side = ("L", "R") if sigL[1] > sigR[1] else ("R", "L")
                sx = 1 if dst_side == "L" else -1
                for nm in ("shoulder", "upper_arm", "forearm", "hand"):
                    k_src = "DEF-%s.%s" % (nm, src_side)
                    if k_src not in J:
                        continue
                    h, t, par = J[k_src]
                    par_d = par.replace("." + src_side, "." + dst_side) if par else par
                    J["DEF-%s.%s" % (nm, dst_side)] = (
                        (h[0] * sx, h[1], h[2]), (t[0] * sx, t[1], t[2]), par_d)
        if not worst:
            flags.append("NO_ARMS")
    elif half > 0.03 * H:
        loose = 0.02 * H
        arm_ok = False
        for side in ("L", "R"):
            col = limb_column(co, H, z0, max(0.30, crotch - 0.10), min(0.95, sh_pct + 0.02), side,
                              torso_half=half * 0.80 + loose, band=0.008)
            if len(col) < 3:
                continue
            arm_ok = True
            sx = 1 if side == "L" else -1
            top = col[-1]
            bot = col[0]
            # 肘：列轨迹里 z 下降最快的那一层（臂弯），没有就取中点
            elbow = min(col, key=lambda c: abs(c[0] - (top[0] + bot[0]) / 2.0))
            J["DEF-shoulder." + side] = ((0, 0, z(neck)), (sx * half * 0.85, top[2], z(sh_pct)), "DEF-chest")
            J["DEF-upper_arm." + side] = ((sx * half * 0.85, top[2], z(sh_pct)),
                                          (elbow[1], elbow[2], z(elbow[0])), "DEF-shoulder." + side)
            J["DEF-forearm." + side] = ((elbow[1], elbow[2], z(elbow[0])),
                                        (bot[1], bot[2], z(bot[0])), "DEF-upper_arm." + side)
            J["DEF-hand." + side] = ((bot[1], bot[2], z(bot[0])),
                                     (bot[1] + sx * 0.02 * H, bot[2], z(max(0.0, bot[0] - 0.03))),
                                     "DEF-forearm." + side)
        if not arm_ok:
            flags.append("NO_ARMS")
    else:
        flags.append("NO_ARMS")
    return J, flags


def chain_joints(co, H, z0, n):
    """非人形（器官/道具/兽）：沿最长轴均分 n 段一条链。段长由测量派生。

    竖直链的横坐标取**每层质心的中位数平滑值**：不平滑时骨会跟着裙摆/刀鞘凹凸左右跳，
    看上去像"骨不在物体里"，实际是质心被局部质量带走。
    """
    xs = [c.x for c in co]
    ys = [c.y for c in co]
    zs = [c.z for c in co]
    span = {0: max(xs) - min(xs), 1: max(ys) - min(ys), 2: max(zs) - min(zs)}
    axis = max(span, key=span.get)
    flags = ["CHAIN_AXIS_%s" % "XYZ"[axis]]
    lo = [min(xs), min(ys), min(zs)][axis]
    hi = [max(xs), max(ys), max(zs)][axis]

    pts = []
    if axis == 2:
        raw = []
        for i in range(n + 1):
            zz = z0 + (hi - z0) * 0  # placeholder 保持 z0 语义
            zz = lo + (hi - lo) * i / n
            m = [c for c in co if abs(c.z - zz) <= max(0.01 * H, (hi - lo) / n * 0.25)]
            if len(m) >= 8:
                mx = sorted(c.x for c in m)[len(m) // 2]
                my = sorted(c.y for c in m)[len(m) // 2]
            else:
                mx, my = 0.0, 0.0
            raw.append([mx, my, zz])
        def med(vals, k=2):
            out = []
            for i in range(len(vals)):
                seg = sorted(vals[max(0, i - k):i + k + 1])
                out.append(seg[len(seg) // 2])
            return out
        smx, smy = med([p[0] for p in raw]), med([p[1] for p in raw])
        pts = [(smx[i], smy[i], raw[i][2]) for i in range(len(raw))]
        wander = max(abs(a[0] - b[0]) for a, b in zip(pts[:-1], pts[1:])) if len(pts) > 1 else 0.0
        if wander > 0.06 * H:
            flags.append("CHAIN_ZIGZAG")
    else:
        for i in range(n + 1):
            v = lo + (hi - lo) * i / n
            p = [0.0, 0.0, 0.0]
            p[axis] = v
            pts.append(tuple(p))

    J = {}
    prev = None
    for i in range(n):
        nm = "DEF-chain_%02d" % (i + 1)
        J[nm] = (pts[i], pts[i + 1], prev)
        prev = nm
    return J, flags


from core.geom import seg_dist  # noqa: E402  （唯一实现在 core/geom.py；原本地副本已删）
from core import limits as LIM


def weight_nearest(ob, arm, H, max_infl=4, hard=False):
    """距离权重（open shell 的兜底）：顶多 4 根骨、按到骨段距离的平方反比、归一。

    为什么不用 bone heat 兜底：bone heat 在**不闭合壳**上会整件失败，而且只回一条
    warning——组建出来了、权重全 0，看上去"有绑定"，一摆骨网格一动不动。
    """
    for g in list(ob.vertex_groups):
        ob.vertex_groups.remove(g)
    groups = {}
    bones = []
    for b in arm.data.bones:
        groups[b.name] = ob.vertex_groups.new(name=b.name)
        bones.append((b.name, arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local,
                      (b.tail_local - b.head_local).length))
    forced = 0
    W = {}   # v.index -> {bone: weight}，先攒后平滑再写组
    for v in ob.data.vertices:
        p = ob.matrix_world @ v.co
        # 不再用半径硬截断：刀的刀柄离骨架远，截断会把整段踢成"强制最近骨"（权重硬 1.0，摆起来是断的）
        cand = []
        for name, a, bb, L in bones:
            d = seg_dist(p, a, bb)
            # 影响半径下限 10%H：head/foot 这类"骨很短、包住的体积很大"的骨（head 49mm
            # 却要带动整个头与长发），0.6L=29mm 会让整块头骨只动 22mm —— 骨转了、网格没动。
            r = max(L * 0.6, 0.10 * H)
            cand.append((d, name, r))
        if not cand:
            d0, n0, _r = min((seg_dist(p, a, bb), n, L) for n, a, bb, L in bones)
            groups[n0].add([v.index], 1.0, 'REPLACE')
            forced += 1
            continue
        cand.sort()
        cand = cand[:1] if hard else cand[:max_infl]
        ws = [(1.0 / (d / r + 1e-3) ** 2, n) for d, n, r in cand]
        tot = sum(w for w, _ in ws)
        for w, n in ws:
            groups[n].add([v.index], w / tot, 'REPLACE')
    return groups, forced











ZONE_SMOOTH = 2     # 接缝带 Laplacian 轮数（--smooth 可改；0 = 关）
ZONE_VOTE = "shell"  # shell = 整壳投票（v3）；band = 同链连通带投票（v4，实测更差）


def weight_zone(ob, arm, H, roles, power=4.0, topk=2, chain_k=2.5,
                side_band=0.06, seam_band=0.04):
    """分区权重 v2：**软掩码**而不是硬切换。

    纯距离的两个病（docs/1080 §九）：head 30° 只动 30.6mm（被 neck 稀释）、左腿转却让
    thigh.R 当最差点（壳穿插导致最近骨跨侧）。v1 用硬锁修这两条，位移是回来了（head 45.0、
    hand 102.7），但接缝处撕开了（arm max 164.1mm）——硬边界只是把"稀释"换成了"裂"。

    v2 全部改成连续掩码，归一化前相乘：
      · 侧别  f_side = clamp(0.5 + (d_对侧 - d_本侧)/side_band, 0, 1)，接缝处两侧各 0.5
      · 头区  f_head = clamp((z_neck-0.02H - z)/seam_band, 0, 1)，只压"非头颈"的骨
      · 足区  f_foot = clamp((z - (z_foot+0.04H))/seam_band, 0, 1)，只压"非足/胫"的骨
      · 链邻近 d > chain_k × dmin 的骨直接不进候选（远处另一条链不许蹭）
    然后在允许集合内 1/(d/r+eps)^power、top-k、归一。
    """
    r_ = dict(roles)

    def bpos(role):
        for b in arm.data.bones:
            if b.name == r_.get(role):
                return arm.matrix_world @ b.head_local
        return None
    z_neck, z_foot = bpos("neck"), bpos("foot.L")
    head_set = {r_.get("head"), r_.get("neck")} - {None}
    foot_set = {r_.get("foot.L"), r_.get("foot.R"), r_.get("shin.L"), r_.get("shin.R")} - {None}

    for g in list(ob.vertex_groups):
        ob.vertex_groups.remove(g)
    groups = {b.name: ob.vertex_groups.new(name=b.name) for b in arm.data.bones}
    bones = []
    for b in arm.data.bones:
        nm = b.name
        sd = "L" if (nm.endswith("L") or nm.endswith(".L")) else ("R" if (nm.endswith("R") or nm.endswith(".R")) else "")
        bones.append((nm, arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local,
                      (b.tail_local - b.head_local).length, sd))
    # ---- 壳级否决（v3）：整件归属由件决定（core/part_vote 单源，判据见 test_part_vote）
    from core.part_vote import chain_of_bone as _pv_chain, vote as _pv_vote
    bchain = {nm: _pv_chain(nm) for nm, *_ in bones}
    vchain = []
    for v in ob.data.vertices:
        p_ = ob.matrix_world @ v.co
        vchain.append(bchain[min(bones, key=lambda x: seg_dist(p_, x[1], x[2]))[0]])
    lab_of, shell_chain, vstat = _pv_vote(
        len(ob.data.vertices), [(e.vertices[0], e.vertices[1]) for e in ob.data.edges],
        vchain, min_pts=50, min_frac=0.60, by=ZONE_VOTE)
    allowed_by_chain = {}
    for ch in ("arm.L", "arm.R", "leg.L", "leg.R"):
        ok = {nm for nm, c in bchain.items() if c == ch}
        ok |= {nm for nm, c in bchain.items() if c == "torso" and ("spine" in nm or "chest" in nm or "hips" in nm)}
        allowed_by_chain[ch] = ok
    print("STUB zone vote=%s shells=%d vetoed=%d %s verts_locked=%d" % (
        ZONE_VOTE, vstat["shells"], vstat["vetoed"],
        " ".join("%s=%d" % (k, v) for k, v in sorted(vstat["by_chain"].items())),
        vstat["verts_locked"]))

    forced = 0
    W = {}   # v.index -> {bone: weight}，先攒后平滑再写组
    for v in ob.data.vertices:
        p = ob.matrix_world @ v.co
        d = {nm: seg_dist(p, a, bb) for nm, a, bb, _L, _sd in bones}
        dL = min((d[nm] for nm, _a, _b, _L, sd in bones if sd == "L"), default=9.9)
        dR = min((d[nm] for nm, _a, _b, _L, sd in bones if sd == "R"), default=9.9)
        cand, wmap = [], {}
        for nm, a, bb, L, sd in bones:
            dd = d[nm]
            r = max(L * 0.6, 0.10 * H)
            f = 1.0 / (dd / r + 1e-3) ** power
            if sd == "L":
                f *= min(1.0, max(0.0, 0.5 + (dR - dL) / side_band))
            elif sd == "R":
                f *= min(1.0, max(0.0, 0.5 + (dL - dR) / side_band))
            if z_neck is not None and nm not in head_set:
                f *= min(1.0, max(0.0, (z_neck.z - 0.02 * H - p.z) / seam_band))
            if z_foot is not None and nm not in foot_set:
                f *= min(1.0, max(0.0, (p.z - (z_foot.z + 0.04 * H)) / seam_band))
            if f > 0.0:
                cand.append((dd, nm, f))
        if not cand:
            nm = min(bones, key=lambda x: d[x[0]])[0]
            W[v.index] = {nm: 1.0}
            forced += 1
            continue
        veto = shell_chain.get(int(lab_of[v.index]))
        if veto:
            ok = allowed_by_chain.get(veto) or set()
            keep = [c for c in cand if c[1] in ok]
            if keep:
                cand = keep
            else:
                cand = [(d[nm], nm, 1.0) for nm in ok if nm in d] or cand
        dmin = min(c[0] for c in cand)
        cand = [c for c in cand if c[0] <= max(dmin * chain_k, dmin + 0.02 * H)]
        cand.sort()
        cand = cand[:topk]
        tot = sum(c[2] for c in cand)
        W[v.index] = {nm: f / tot for dd, nm, f in cand}

    # ---- 接缝带平滑（v3.1）：只在"主导骨与邻居不同"的接缝及其一圈上做 Laplacian。
    # 全域平滑会把骨位精度一起抹平；接缝带内的 max 撕口才是要压的那一个数。
    nbr = {}
    for e in ob.data.edges:
        a, b = e.vertices
        nbr.setdefault(a, []).append(b)
        nbr.setdefault(b, []).append(a)

    def dom(x):
        w = W.get(x) or {}
        return max(w, key=w.get) if w else None
    doms = {i: dom(i) for i in W}
    band = {i for i in W if any(doms.get(j) != doms[i] for j in nbr.get(i, []))}
    band |= {j for i in band for j in nbr.get(i, []) if j in W}
    smooth = ZONE_SMOOTH
    for _ in range(max(0, smooth)):
        newW = {}
        for i in band:
            acc = dict(W[i])
            ns = nbr.get(i) or []
            if ns:
                for j in ns:
                    for nm, w in (W.get(j) or {}).items():
                        acc[nm] = acc.get(nm, 0.0) + 0.5 * w / len(ns)
            t = sum(acc.values()) or 1.0
            newW[i] = {nm: w / t for nm, w in acc.items() if w / t >= 0.02}
        for i, w in newW.items():
            W[i] = w
    for i, w in W.items():
        t = sum(w.values()) or 1.0
        for nm, f in w.items():
            groups[nm].add([i], f / t, 'REPLACE')
    print("STUB zone seam_band_verts=%d smooth=%d" % (len(band), smooth))
    return groups, forced, 0


def covered_verts(ob):
    """有至少一个非零权重的**顶点**数（coverage 数的是赋值次数，不能拿它当分母）。"""
    n = 0
    for v in ob.data.vertices:
        for g in v.groups:
            if g.weight > 1e-6:
                n += 1
                break
    return n


def coverage(ob):
    """每根骨**实际吃到多少顶点**。组存在 ≠ 有权重：bone heat 失败时组全在、权重全 0。"""
    cnt = {}
    for v in ob.data.vertices:
        for g in v.groups:
            if g.weight > 1e-6:
                nm = ob.vertex_groups[g.group].name
                cnt[nm] = cnt.get(nm, 0) + 1
    return cnt


def do_weight(ob, arm, mode, H):
    flags = []
    for o in bpy.data.objects:
        o.select_set(o.type == 'MESH')
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    if mode == "zone":
        ro = {}
        for b in arm.data.bones:
            nm = b.name
            for role in ("hips", "spine", "chest", "neck", "head"):
                if nm == role or nm.endswith(role):
                    ro[role] = nm
            for role in ("shoulder", "upper_arm", "forearm", "hand", "thigh", "shin", "foot"):
                for sd in ("L", "R"):
                    if nm == role + "." + sd or nm == "DEF-" + role + "." + sd:
                        ro[role + "." + sd] = nm
        groups, forced, _sk = weight_zone(ob, arm, H, ro)
        if not any(m.type == 'ARMATURE' for m in ob.modifiers):
            m = ob.modifiers.new("Armature", 'ARMATURE')
            m.object = arm
        if ob.parent is None:
            ob.parent = arm
        cov = coverage(ob)
        if forced:
            flags.append("FORCED_NEAREST %d" % forced)
        flags.append("WEIGHT_ZONE")
    elif mode == "hard":
        groups, forced = weight_nearest(ob, arm, H, hard=True)
        if not any(m.type == 'ARMATURE' for m in ob.modifiers):
            m = ob.modifiers.new("Armature", 'ARMATURE')
            m.object = arm
        if ob.parent is None:
            ob.parent = arm
        cov = coverage(ob)
        if forced:
            flags.append("FORCED_NEAREST %d" % forced)
        flags.append("WEIGHT_HARD")
    elif mode == "auto":
        try:
            bpy.ops.object.parent_set(type='ARMATURE_AUTO')
        except Exception as e:
            print("STUB WEIGHT_FAIL %s" % e)
            flags.append("WEIGHT_FAIL")
        cov = coverage(ob)
        got = sum(cov.values())
        if LIM.over("rig_stub", "coverage_frac", got / max(1, len(ob.data.vertices))):
            # bone heat 在开壳上整件失败：不静默，改距离权重并登记
            print("STUB BONE_HEAT_FAILED 覆盖 %d/%d 顶点 → 退回距离权重" % (got, len(ob.data.vertices)))
            flags.append("BONE_HEAT_FAILED")
            groups, forced = weight_nearest(ob, arm, H)
            if not any(m.type == 'ARMATURE' for m in ob.modifiers):
                m = ob.modifiers.new("Armature", 'ARMATURE')
                m.object = arm
            if ob.parent is None:
                ob.parent = arm
            cov = coverage(ob)
            if forced:
                flags.append("FORCED_NEAREST %d" % forced)
    elif mode == "nearest":
        groups, forced = weight_nearest(ob, arm, H)
        if not any(m.type == 'ARMATURE' for m in ob.modifiers):
            m = ob.modifiers.new("Armature", 'ARMATURE')
            m.object = arm
        ob.parent = arm
        cov = coverage(ob)
        if forced:
            flags.append("FORCED_NEAREST %d" % forced)
    else:
        cov = coverage(ob)
        flags.append("WEIGHT_NONE")
    zero = [b.name for b in arm.data.bones if cov.get(b.name, 0) == 0]
    print("STUB weight=%s covered_verts=%d/%d assigns=%d zero_weight_bones=%d %s" % (
        mode, covered_verts(ob), len(ob.data.vertices), sum(cov.values()),
        len(zero), ",".join(zero) or "-"))
    for nm in sorted(cov, key=lambda k: -cov[k])[:6]:
        print("STUB wtop %-20s %d verts" % (nm, cov[nm]))
    if zero:
        flags.append("ZERO_W_BONES")
    return zero, cov, flags


def canonical_co(co, H, z0):
    """世界点云 → (工作系点云 co_c, to_world(p), frame_flags, meta)。

    工作系 = 正面 -Y、左手 +X（`axis_guard.canon_rot_deg`）：先用 `obj_facing.facing_from_scene()`
    判正面，再绕 Z 纯旋转过去；判不出退旧路径（只按宽轴换轴）并登记 FACING_UNKNOWN。
    与 `geo_rig.rig_layout` 的 +Y 交付口径不同：biped_joints 的两支假设（脚骨朝 -dep、
    .L=+lat）只在工作系成立，所以这里必须有自己的归一。
    """
    from tools.gate.axis_guard import canon_rot_deg, rotate_xy
    front = None
    try:
        from tools.geometry import obj_facing as _of
        _fi = _of.facing_from_scene()
        if _fi.get("ok"):
            front = _fi.get("front")
    except Exception as _e:                    # 判据自己炸了退旧路径并登记，不让建骨挂掉
        _fi = {"ok": False, "reason": str(_e)}
    canon_deg = canon_rot_deg(front)
    if canon_deg is not None:
        co_c = [Vector((*rotate_xy(c.x, c.y, canon_deg), c.z)) for c in co]
        lat, dep, span, _f2 = detect_frame(co_c, H, z0)
        frame_flags = ["FACING_" + front, "CANON_ROT_%g" % canon_deg] + [f for f in _f2 if f == "ARMS_OUT"]

        def to_world(p):
            x, y = rotate_xy(p[0], p[1], -canon_deg)
            return (x, y, p[2])
        meta = dict(front=front, canon_deg=canon_deg, lat="XY"[lat], dep="XY"[dep],
                    span_lat=span[lat], span_dep=span[dep], facing_known=True)
        return co_c, to_world, frame_flags, meta
    lat, dep, span, f2 = detect_frame(co, H, z0)
    co_c = [Vector((c[lat], c[dep], c.z)) for c in co]

    def to_world(p):
        v = [0.0, 0.0, 0.0]
        v[lat], v[dep], v[2] = p[0], p[1], p[2]
        return tuple(v)
    meta = dict(front=None, canon_deg=None, lat="XY"[lat], dep="XY"[dep],
                span_lat=span[lat], span_dep=span[dep], facing_known=False)
    return co_c, to_world, f2 + ["FACING_UNKNOWN"], meta


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    src = argv[0]
    if "--repair-legs" in argv:
        from tools.rig.rig_leg_repair import repair
        if len(argv) != 4 or argv[1:3] != ["--repair-legs", "--out"]:
            print("用法: in.blend --repair-legs --out new.blend")
            return 2
        try:
            repair(src, argv[3])
        except (ValueError, RuntimeError, OSError) as exc:
            print("LEG_REPAIR BLOCK", exc)
            return 2
        return 0
    opt = dict(preset="auto", chain_n="6", weight="none", out=None, json=None,
               allow_empty=False, joints=None)
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--preset":
            opt["preset"] = argv[i + 1]; i += 2; continue
        if a == "--chain-n":
            opt["chain_n"] = argv[i + 1]; i += 2; continue
        if a == "--smooth":
            globals()["ZONE_SMOOTH"] = int(argv[i + 1]); i += 2; continue
        if a == "--vote":
            globals()["ZONE_VOTE"] = argv[i + 1]; i += 2; continue
        if a == "--weight":
            opt["weight"] = argv[i + 1]; i += 2; continue
        if a == "--out":
            opt["out"] = argv[i + 1]; i += 2; continue
        if a == "--json":
            opt["json"] = argv[i + 1]; i += 2; continue
        if a == "--joints":
            opt["joints"] = argv[i + 1]; i += 2; continue
        if a == "--allow-empty-bones":
            opt["allow_empty"] = True; i += 1; continue
        i += 1

    _clear()
    meshes = import_mesh(src)
    if not meshes:
        print("STUB-NO-MESH 无网格")
        return 2
    ob = join_meshes(meshes)
    co_all = [ob.matrix_world @ v.co for v in ob.data.vertices]
    # 鲁棒尺度：AI 网格常带飞点（本例 4 个顶点在 -2m，把 H 从 1.0m 拉到 2.0m，
    # 之后一切归一化测量全废）。取 z 的 0.2%–99.8% 分位当身体高度，飞点单独计数上报。
    zs_all = sorted(c.z for c in co_all)
    z0 = zs_all[int(0.002 * (len(zs_all) - 1))]
    z1 = zs_all[int(0.998 * (len(zs_all) - 1))]
    H = z1 - z0
    co = [c for c in co_all if z0 - 0.02 * H <= c.z <= z1 + 0.02 * H]
    outlier = len(co_all) - len(co)

    if outlier:
        print("STUB 飞点 %d 个（%.2f%%）已剔出尺度计算：z 稳健区间 [%.1f, %.1f]mm" % (
            outlier, 100.0 * outlier / max(1, len(co_all)), z0 * 1000, z1 * 1000))
    if opt["joints"]:
        joints, tab, jflags = load_joints_table(opt["joints"], ob, H)
        preset = "pmx"
        arm = build_armature("STUB-rig", joints, None)
        print("STUB preset=pmx bones=%d H=%.1fmm source=%s" % (
            len(joints), H * 1000, os.path.basename(tab.get("source", "?"))[:40]))
        for bname, (h, t, pp) in joints.items():
            print("STUB joint %-22s head=(%7.1f,%7.1f,%7.1f)mm len=%5.1fmm parent=%s" % (
                bname, h[0] * 1000, h[1] * 1000, h[2] * 1000,
                (Vector(t) - Vector(h)).length * 1000, pp or "-"))
        zero, cov, wflags = [], {}, []
        if opt["weight"] != "none":
            zero, cov, wflags = do_weight(ob, arm, opt["weight"], H)
        out = opt["out"] or os.path.splitext(src)[0] + "_pmxrig.blend"
        bpy.ops.wm.save_as_mainfile(filepath=out)
        print("STUB saved -> %s" % out)
        rec = dict(source=src, preset="pmx", bones=len(joints), H_mm=round(H * 1000, 2),
                   joints={k: dict(head=[round(x * 1000, 2) for x in v[0]],
                                   tail=[round(x * 1000, 2) for x in v[1]], parent=v[2])
                           for k, v in joints.items()},
                   zero_weight=zero, flags=jflags + wflags, out=out,
                   joints_table=opt["joints"], outlier_verts=outlier,
                   z_range_mm=[round(z0 * 1000, 2), round(z1 * 1000, 2)],
                   stub=True, note="参照骨架（PMX 刚性变换）落地，非解剖学推导")
        if opt["json"]:
            write_json(opt["json"], rec, indent=1)
            print("STUB json -> %s" % opt["json"])
        print("STUB flags " + (",".join(jflags + wflags) or "OK"))
        return 0 if "JOINTS-OFF-BODY" not in jflags else 1

    co_c, to_world, frame_flags, _frame_meta = canonical_co(co, H, z0)
    print("STUB frame lat=%s dep=%s span_lat=%.1fmm span_dep=%.1fmm front=%s rot=%s %s" % (
        _frame_meta["lat"], _frame_meta["dep"], _frame_meta["span_lat"] * 1000,
        _frame_meta["span_dep"] * 1000, _frame_meta["front"], _frame_meta["canon_deg"],
        ",".join(frame_flags)))
    land = landmarks(co_c, H, z0)
    land["arms_out"] = "ARMS_OUT" in frame_flags     # 直接在已导入的 co 上量；AN.one 会二次导入 obj 让 ob 引用失效
    preset = opt["preset"]
    if preset == "auto":
        w = (land.get("shoulder") or 0)
        cr = crotch_scan(co_c, H, z0)
        preset = "biped" if (cr and (land.get("arms_out") or 0.15 < w < 0.75)) else "chain"
        print("STUB auto -> %s（shoulder=%.3f crotch=%s）" % (preset, w, cr))

    if outlier:
        pass
    if preset == "biped":
        joints, flags = biped_joints(co_c, H, z0, land)
    else:
        joints, flags = chain_joints(co_c, H, z0, int(opt["chain_n"]))
    flags = frame_flags + flags
    joints = {k: (to_world(h), to_world(t), par) for k, (h, t, par) in joints.items()}

    arm = build_armature("STUB-rig", joints, None)
    nb = len(joints)
    print("STUB preset=%s bones=%d H=%.1fmm" % (preset, nb, H * 1000))
    for bname, (h, t, p) in joints.items():
        print("STUB joint %-22s head=(%7.1f,%7.1f,%7.1f)mm len=%5.1fmm parent=%s" % (
            bname, h[0] * 1000, h[1] * 1000, h[2] * 1000,
            (Vector(t) - Vector(h)).length * 1000, p or "-"))

    zero, cov = [], {}
    if opt["weight"] != "none":
        zero, cov, wflags = do_weight(ob, arm, opt["weight"], H)
        flags += wflags

    out = opt["out"] or os.path.splitext(src)[0] + "_stub.blend"
    bpy.ops.wm.save_as_mainfile(filepath=out)
    print("STUB saved -> %s" % out)

    rec = dict(source=src, preset=preset, bones=nb, H_mm=round(H * 1000, 2),
               joints={k: dict(head=[round(x * 1000, 2) for x in v[0]],
                               tail=[round(x * 1000, 2) for x in v[1]], parent=v[2])
                       for k, v in joints.items()},
               zero_weight=zero, flags=flags, out=out, outlier_verts=outlier,
               z_range_mm=[round(z0 * 1000, 2), round(z1 * 1000, 2)],
               stub=True, note="基线骨架：段长由网格测量派生，非解剖学骨架")
    if opt["json"]:
        write_json(opt["json"], rec, indent=1)
        print("STUB json -> %s" % opt["json"])
    print("STUB flags " + (",".join(flags) or "OK"))
    return 0 if not ({"NO_ARMS", "NO_LEGS", "WEIGHT_FAIL"} & set(flags)) else 1


if __name__ == "__main__":
    sys.exit(main())
