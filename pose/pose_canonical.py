"""pose_canonical.py — 通用动作库：按解剖语义摆姿，并在摆完当场验方向不变量

    blender -b <x.blend> -P _rigcheck/pose_canonical.py -- \
        [--spec fixtures/pose/canonical_v1.json] [--only hipflex.L.45,squat.mid] \
        [--out reports/pose/<stem>/] [--shots]

为什么存在（2026-12-11 莲，用户原话「腿出错方向了」）：
  我手搓的对照脚本拿**世界 X** 当「前后轴」，而这件角色 facing 是 **+X** —— 绕 X 转实际是侧抬，
  翻个符号只是换到另一边。同类事故在 2026-11-29 已经演过一次（`shot_turnaround` 把背面当正面渲）。

本脚本把「动作怎么定义」钉成三件事：
  1. **语义**：JSON 里写 `{"role":"thigh.L","motor":"hip_flex","deg":45}`，不写「绕 X 转 45」；
  2. **轴由 facing 生成**：front 来自 `facing.detect_facing`，up=+Z，
     hip_flex 轴 = front×up、hip_abd 轴 = lateral×up、knee_flex 轴 = up×front
     —— 换一件朝 ±X/±Y 的资产，同样的 JSON 得到同一个**解剖动作**；
  3. **不变量断言**：摆完必须量到「膝盖朝 front 走 / 脚踝朝后走」，不成立即 refuse（退出码 1），
     绝不静默产出一个反向姿势。姿势指纹用 `pose_hash.pose_hash`，跨 rig/跨会话可对账。

骨位角色用正则匹配（`roles` 里每项是模式表），覆盖 Rigify `DEF-*`、Tripo `L_Thigh/L_ToeBase`、
Mixamo `LeftUpLeg` 三种口径；命不中即 refuse，不猜。

退出码：0 全部通过；1 有 pose refuse（方向不变量不成立或角色缺骨）；2 输入错误。

物理静止检查（`--spring`）：
  摆完姿势后先量一遍顶点，再开 `spring_bone1.enable_animation` 空跑 N 帧（只让重力+碰撞体动），
  再量一遍，两者之差就是「静止垂落」。2026-12-11 的教训：裙胶囊 r=0.12 比骨环还粗，
  FK 口径静止违背 0.00mm，开物理后下摆被吸塌一角 —— 不开物理根本看不见（ADR 二十.216）。
"""
import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import read_json  # noqa: E402
sys.path.insert(0, os.path.dirname(HERE))

import bpy                                    # noqa: E402
import numpy as np                            # noqa: E402
from mathutils import Vector                  # noqa: E402

import facing as F                            # noqa: E402
import pose_hash as PH                        # noqa: E402
from core import pose as CP                   # noqa: E402
import limits as LIM

UP = Vector((0.0, 0.0, 1.0))


# ─────────────────────────────────────────────────────────── 骨架侧
def _armature():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        print("POSE_CANONICAL REFUSED NO_ARMATURE")
        sys.exit(2)
    return max(arms, key=lambda o: len(o.data.bones))


def _resolve(arm, roles):
    """角色 → 骨名。一个角色命中多骨时取名字最短的（避免 DEF-thigh.L.001 盖掉本体）。"""
    out, miss = {}, []
    for role, pats in roles.items():
        import re
        hits = []
        for b in arm.data.bones:
            if any(re.search(p, b.name) for p in pats):
                hits.append(b.name)
        if hits:
            out[role] = sorted(hits, key=len)[0]
        else:
            miss.append(role)
    return out, miss


def _frame(fi):
    fx, fy = fi["facing_vec"]
    front = Vector((fx, fy, 0.0)).normalized()
    lateral = UP.cross(front).normalized()      # 解剖左手方向（facing.py 同一口径）
    return front, lateral


def _side(role):
    return "R" if role.endswith(".R") else "L"


def _motor_axis(motor, role, front, lateral):
    if motor == "hip_flex":
        return front.cross(UP).normalized()
    if motor == "hip_abd":
        side = lateral if _side(role) == "L" else -lateral
        return side.cross(UP).normalized()
    if motor == "knee_flex":
        return UP.cross(front).normalized()
    print("POSE_CANONICAL REFUSED UNKNOWN_MOTOR %s" % motor)
    sys.exit(2)


def _head(arm, name):
    pb = arm.pose.bones.get(name)
    return (arm.matrix_world @ pb.head.copy()) if pb else None


def _tail(arm, name):
    pb = arm.pose.bones.get(name)
    return (arm.matrix_world @ pb.tail.copy()) if pb else None


def _check(arm, res, chk, front, lateral, bones):
    """量一条方向不变量，返回 (ok, 读数 dict)。"""
    role = chk.get("role", "thigh.L")
    sign = chk.get("sign", 1)
    side = _side(role)
    kind = chk["check"]
    if kind in ("knee_forward", "knee_lateral"):
        hip = _head(arm, bones[role])
        calf = bones.get("calf." + side)
        knee = _head(arm, calf) if calf else _tail(arm, bones[role])
        if hip is None or knee is None:
            return False, {"check": kind, "why": "缺骨 (hip/knee)"}
        d = knee - hip
        axis = front if kind == "knee_forward" else (lateral if side == "L" else -lateral)
        val = d.dot(axis) * 1000.0
        return (val * sign > 0), {"check": kind, "role": role, "mm": round(val, 1),
                                  "expect_sign": sign}
    if kind == "ankle_backward":
        calf = bones.get("calf." + side)
        foot = bones.get("foot." + side)
        if calf is None or foot is None:
            return False, {"check": kind, "why": "缺骨 (calf/foot)"}
        knee, ankle = _head(arm, calf), _head(arm, foot)
        val = (ankle - knee).dot(front) * 1000.0
        return (val * sign < 0), {"check": kind, "role": "calf." + side, "mm": round(val, 1),
                                  "expect_sign": -sign}
    return False, {"check": kind, "why": "未知 check"}


# ─────────────────────────────────────────────────────────── 物理静止
SOFT_GROUPS = ("skirt", "hair")        # 只量软性件：裙骨链 / 发链，两组分开判
# 阈值来自 2026-12-11 三组实测：裙 7.7mm（好）/ 12.5mm（胶囊 r=0.12 塌下摆）；发 33mm（COL_R 50/75/70，正常）
# / 124mm（COL_R 走默认 85mm，炸毛）。两组量级差 4 倍，不能共用一个阈值。
SAG_LIMITS = {"skirt": (8.0, 10.0), "hair": (40.0, 60.0)}   # (warn, fail) mm


def _soft_verts(arm):
    """软性件世界坐标，按 skirt / hair 分组返回 {组: 数组}。"""
    dg = bpy.context.evaluated_depsgraph_get()
    chunks = {g: [] for g in SOFT_GROUPS}
    for ob in bpy.data.objects:
        if ob.type != "MESH":
            continue
        ig = {g.index: g.name for g in ob.vertex_groups}
        eo = ob.evaluated_get(dg)
        me = eo.to_mesh()
        v = np.array([(ob.matrix_world @ x.co)[:] for x in me.vertices], dtype=np.float64)
        # 2026-12-12 改判据：原来「第一个权重>0.4 的组」来分族，连续权重场上线后发件权重被摊到
        # hairF/B_01..03 + Head（单组常常都 ≤0.4），整片顶点被剔出 hair 集合 → 发静止垂落从
        # 32.6 变成 27.1mm（量的是缩水后的子集，不是模型变了）。改成「按族求和，取最大且 ≥0.2」。
        tag = np.zeros(len(v), dtype=object)
        for x in me.vertices:
            acc = {g: 0.0 for g in SOFT_GROUPS}
            for ge in x.groups:
                n = ig.get(ge.group, "").lower()
                for g in SOFT_GROUPS:
                    if g in n:
                        acc[g] += ge.weight
                        break
            best = max(acc, key=lambda k: acc[k])
            if acc[best] >= 0.2:
                tag[x.index] = best
        for g in SOFT_GROUPS:
            m = np.array([t == g for t in tag], bool)
            if m.any():
                chunks[g].append(v[m])
        eo.to_mesh_clear()
    return {g: (np.vstack(v) if v else np.zeros((0, 3))) for g, v in chunks.items()}


def _spring_state(arm):
    sb = arm.data.vrm_addon_extension.spring_bone1
    return sb if len(sb.springs) else None


def _settle(arm, scene, frames, start_frame):
    """开物理空跑 frames 帧，返回结束时用的帧号。"""
    sb = _spring_state(arm)
    sb.enable_animation = True
    f = start_frame
    for _ in range(frames):
        f += 1
        scene.frame_set(f)
    bpy.context.view_layer.update()
    sb.enable_animation = False
    return f


# ─────────────────────────────────────────────────────────── 渲染（可选）
def _setup_cam(front):
    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_WORKBENCH'
    sc.render.resolution_x, sc.render.resolution_y = 760, 980
    sc.display.shading.light = 'STUDIO'
    sc.display.shading.color_type = 'SINGLE'
    sc.display.shading.single_color = (0.72, 0.72, 0.74)
    sc.display.shading.show_cavity = True
    cam_d = bpy.data.cameras.new("PoseCam")
    cam = bpy.data.objects.new("PoseCam", cam_d)
    sc.collection.objects.link(cam)
    cam.location = (front.x * 2.6, front.y * 2.6, 0.55)
    cam.rotation_euler = (math.pi / 2, 0, math.atan2(front.y, front.x) + math.pi / 2)
    cam_d.type = 'ORTHO'
    cam_d.ortho_scale = 1.15
    sc.camera = cam
    return cam


def main(argv):
    ap = argparse.ArgumentParser()
    _spec = os.path.join(HERE, "fixtures", "pose", "canonical_v1.json")
    if not os.path.exists(_spec):                        # 族目录化后脚本在 pose/，fixtures 仍在仓库根
        _spec = os.path.join(os.path.dirname(HERE), "fixtures", "pose", "canonical_v1.json")
    ap.add_argument("--spec", default=_spec)
    ap.add_argument("--only", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--shots", action="store_true")
    ap.add_argument("--spring", action="store_true", help="开物理量静止垂落")
    ap.add_argument("--settle", type=int, default=48)
    ap.add_argument("--sag-warn", type=float, default=8.0)
    ap.add_argument("--sag-fail", type=float, default=12.0)
    ap.add_argument("--golden", default="", help="与基准读数文件对账（漂移即 FAIL）")
    ap.add_argument("--write-golden", default="", help="把本次读数写成分组基准")
    ap.add_argument("--tol", type=float, default=0.08, help="方向读数相对容差")
    a = ap.parse_args(argv)

    spec = read_json(a.spec)
    arm = _armature()
    fi = F.detect_facing(arm)
    if not fi.get("ok"):
        print("POSE_CANONICAL REFUSED facing=%s" % fi.get("reason"))
        return 1
    front, lateral = _frame(fi)
    bones, miss = _resolve(arm, spec["roles"])
    if miss:
        print("POSE_CANONICAL REFUSED 缺角色骨: %s（已解析 %s）" % (miss, bones))
        return 1

    only = [s for s in a.only.split(",") if s]
    poses = [p for p in spec["poses"] if not only or p["name"] in only]
    if a.out:
        os.makedirs(a.out, exist_ok=True)
    if a.spring:
        import addon_utils
        addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
        if _spring_state(arm) is None:
            print("POSE_CANONICAL REFUSED 没有 spring 链（先 hair_spring.py SAVE_BLEND=1）")
            return 2
    if a.shots:
        _setup_cam(front)
    scen = bpy.context.scene
    scen.render.fps = 24
    frame_cursor = 0

    golden = read_json(a.golden) if a.golden else None
    rows, bad = [], 0
    for p in poses:
        CP.reset_pose(arm)
        for op in p.get("ops", []):
            axis = _motor_axis(op["motor"], op["role"], front, lateral)
            CP.pose_hinge(arm, bones[op["role"]], op["deg"], axis)
        checks = []
        for chk in p.get("expect", []):
            ok, read = _check(arm, p, chk, front, lateral, bones)
            read["ok"] = ok
            checks.append(read)
            if not ok:
                bad += 1
        sag = None
        if a.spring:
            base = _soft_verts(arm)
            frame_cursor = _settle(arm, scen, a.settle, frame_cursor)
            after = _soft_verts(arm)
            sag, worst = {}, "PASS"
            for g in SOFT_GROUPS:
                b, af = base[g], after[g]
                if not len(b) or len(b) != len(af):
                    sag[g] = {"verdict": "REFUSED", "why": "顶点数在跑物理前后不一致"}
                    worst = "FAIL"
                    continue
                d = np.linalg.norm(af - b, axis=1) * 1000.0
                mx, p95 = float(d.max()), float(np.percentile(d, 95))
                warn, fail = SAG_LIMITS[g]
                v = "FAIL" if mx > fail else ("WARN" if mx > warn else "PASS")
                sag[g] = {"max_mm": round(mx, 2), "p95_mm": round(p95, 2),
                          "mean_mm": round(float(d.mean()), 2), "frames": a.settle,
                          "warn": warn, "fail": fail, "verdict": v}
                if v == "FAIL":
                    worst = "FAIL"
                elif v == "WARN" and worst == "PASS":
                    worst = "WARN"
            if worst == "PASS" and all(not LIM.over("pose_canonical", "sag_max_mm", sag[g].get("max_mm", 0.0))
                                   for g in SOFT_GROUPS if g in sag):
                # 全部零位移 = 物理根本没跑（enable_animation 没生效 / 没有 spring 链），不能当 PASS
                for g in SOFT_GROUPS:
                    if g in sag:
                        sag[g]["verdict"] = "PHYSICS_NOOP"
                worst = "FAIL"
            sag["verdict"] = worst
            if worst == "FAIL":
                bad += 1
        drift = []
        if golden and p["name"] in golden.get("poses", {}):
            g = golden["poses"][p["name"]]
            for nm, got in ((c0["check"], c0.get("mm")) for c0 in checks if c0.get("mm") is not None):
                want = g.get(nm)
                if want is None or got is None:
                    continue
                if abs(got - want) > abs(want) * a.tol + 1.0:
                    drift.append("%s %s: %.1f vs 基准 %.1f" % (p["name"], nm, got, want))
            for grp, sv in (sag or {}).items():
                if isinstance(sv, dict) and sv.get("max_mm") is not None and grp in g:
                    want = g[grp]
                    if abs(sv["max_mm"] - want) > abs(want) * 0.20 + 1.0:
                        drift.append("%s %s垂落: %.2f vs 基准 %.2f" % (p["name"], grp, sv["max_mm"], want))
            if drift:
                bad += 1
        h = PH.pose_hash(arm.name)["pose_hash"] if p.get("ops") else None
        row = {"name": p["name"], "tag": p.get("tag", ""), "pose_hash": h,
               "ok": all(c["ok"] for c in checks) and (sag is None or sag["verdict"] != "FAIL") and not drift,
               "drift": drift,
               "checks": checks, "sag": sag,
               "bones_used": {op["role"]: bones[op["role"]] for op in p.get("ops", [])}}
        rows.append(row)
        extra = ""
        if sag is not None:
            parts = ["%s max=%.1f/%.1f %s" % (g, sag[g].get("max_mm", -1), sag[g].get("warn", -1), sag[g]["verdict"])
                     for g in SOFT_GROUPS if g in sag]
            extra = " | 静止垂落 " + " ".join(parts)
        if drift:
            extra += " | 漂移 " + "; ".join(drift)
        print("POSE_CANONICAL %-16s %-6s %s%s" % (p["name"], "PASS" if row["ok"] else "FAIL",
                                                 " ".join("%s=%smm" % (c["check"], c.get("mm")) for c in checks), extra))
        if a.shots and a.out:
            bpy.context.scene.render.filepath = os.path.join(a.out, "pose_%s.png" % p["name"])
            bpy.ops.render.render(write_still=True)

    CP.reset_pose(arm)
    doc = {"spec": spec.get("version"), "file": bpy.data.filepath, "armature": arm.name,
           "facing": fi["facing"], "facing_vec": fi["facing_vec"],
           "facing_spec_ok": fi.get("facing_spec_ok"), "roles": bones, "poses": rows}
    if a.out:
        with open(os.path.join(a.out, "pose_canonical.json"), "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
    if a.write_golden:
        out = {"asset": os.path.basename(bpy.data.filepath), "facing": fi["facing"], "poses": {}}
        for r in rows:
            g = {}
            for c in r["checks"]:
                if c.get("mm") is not None:
                    g[c["check"]] = c["mm"]
            for grp, sv in (r.get("sag") or {}).items():
                if isinstance(sv, dict) and sv.get("max_mm") is not None:
                    g[grp] = sv["max_mm"]
            out["poses"][r["name"]] = g
        with open(a.write_golden, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print("POSE_CANONICAL GOLDEN_WRITTEN %s" % a.write_golden)
    print("POSE_CANONICAL SUMMARY poses=%d fail=%d facing=%s" % (len(rows), bad, fi["facing"]))
    return 1 if bad else 0


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    sys.exit(main(argv))
