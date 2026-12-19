"""blend 动画干扰体检（§二十.152）。

"有没有动画干扰"不是一个是非题，拆成六个可测量的问题，任一命中都会让绑定统计失真：

  A. POSE_DRIFT      姿态≠rest：pose bone 的 matrix_basis 偏离单位阵。
                     只要不是 0，所有骨段量、距离权重、MASK 域全部基于错的姿态。
  B. ACTION          有 action 挂在 rig/网格上（哪怕只有 1 帧关键帧）。
  C. NLA             NLA 轨道非空——切帧时姿态会被覆盖，比 action 更隐蔽。
  D. DRIVER          驱动器（用控制骨/空物体驱动变形骨，量出来的是控制层不是骨架）。
  E. SHAPEKEY        形态键当前值≠0 或有关键帧——顶点计数与位置在评估时与传统计不同。
  F. MULTI_RIG       场景内多套骨架，或网格的 Armature 修改器指向的不是被测骨架。
  G. HAIR            头发/裙摆等"非手"网格被算进被测集合（7 个导出骨架错的根因）。

用法:
  blender -b -P anim_check.py -- <file.blend> [more.blend ...]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, json, math
from rigcheck_util import write_json, read_json  # noqa: E402

HAIR_KEYS = ("hair", "髪", "发", "发型", "bangs", "ponytail", "braid", "ahoge", "sidelock")
HAIR_NEAR_HAND_RATIO = 0.5   # 未加权但采样顶点过半最近骨落在手链 → 仍按 HAIR_IN_HAND


def hair_in_hand(entry):
    """头发网格是否落在手部作用域：权重命中和几何最近骨两侧都算。"""
    if (entry.get("hand_weighted") or 0) > 0:
        return True
    sampled = entry.get("sampled") or 0
    if sampled <= 0:
        return False
    return (entry.get("hand_nearest_sampled") or 0) / float(sampled) >= HAIR_NEAR_HAND_RATIO


def pose_drift(rig):
    mx_t = 0.0
    mx_r = 0.0
    worst = ""
    for pb in rig.pose.bones:
        m = pb.matrix_basis
        t = m.to_translation().length
        q = m.to_quaternion()
        ang = math.degrees(2.0 * math.acos(min(1.0, abs(q.w))))
        if (t * 1000.0, ang) > (mx_t * 1000.0, mx_r):
            worst = pb.name
        mx_t = max(mx_t, t)
        mx_r = max(mx_r, ang)
    return dict(max_translate_mm=round(mx_t * 1000, 4), max_rotate_deg=round(mx_r, 4), worst_bone=worst)


def bound_rigs(obj):
    """网格 Armature modifier 指向的骨架集合（无 modifier 返回空集）。"""
    return {m.object for m in getattr(obj, "modifiers", ())
            if getattr(m, "type", "") == "ARMATURE" and getattr(m, "object", None) is not None}


def hair_mesh_eligible(obj, rig):
    """头发归属被测骨架：显式绑定到该骨架，或未绑定（旧资产裸网格）才参与判定；
    绑到另一套骨架的网格不能拿被测骨架的手链去判 HAIR_IN_HAND。"""
    rigs = bound_rigs(obj)
    return not rigs or rig in rigs


def hair_meshes(rig):
    out = []
    chain = [b.name for b in rig.data.bones if any(k in b.name.lower() for k in
             ("hand", "finger", "thumb", "f_", "palm", "wrist"))]
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        if not hair_mesh_eligible(o, rig):
            continue
        names = " ".join([o.name] + [m.name for m in o.data.materials if m]
                         + [g.name for g in o.vertex_groups])
        low = names.lower()
        if not any(k in low for k in HAIR_KEYS):
            continue
        gi = {g.index: g.name for g in o.vertex_groups}
        hand_v = 0
        for v in o.data.vertices:
            if any(gi[g.group] in chain and g.weight > 0.01 for g in v.groups):
                hand_v += 1
        # 几何归属：最近骨落在手链的顶点数（权重为 0 也会被域探针抓住）
        segs = [(b.name, rig.matrix_world @ b.head_local, rig.matrix_world @ b.tail_local)
                for b in rig.data.bones if b.use_deform]
        M = o.matrix_world
        near_hand = 0
        if segs:
            for i, v in enumerate(o.data.vertices):
                if i % 3:
                    continue
                co = M @ v.co
                best, bn = 1e9, ""
                for name, h, t in segs:
                    d = t - h
                    L2 = d.dot(d) or 1e-9
                    u = max(0.0, min(1.0, (co - h).dot(d) / L2))
                    dist = (co - (h + d * u)).length
                    if dist < best:
                        best, bn = dist, name
                if bn in chain:
                    near_hand += 1
        out.append(dict(obj=o.name, verts=len(o.data.vertices), hand_weighted=hand_v,
                        sampled=len(range(0, len(o.data.vertices), 3)), hand_nearest_sampled=near_hand,
                        rig_bound=("modifier" if bound_rigs(o) else "unbound")))
    return out


def check(path):
    try:
        bpy.ops.wm.open_mainfile(filepath=path)
    except Exception as e:
        return dict(file=path, error=str(e))
    res = dict(file=os.path.basename(path), flags=[])
    rigs = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not rigs:
        res["flags"].append("NO_RIG")
        return res
    rig = max(rigs, key=lambda r: len(r.data.bones))
    res["bones"] = len(rig.data.bones)
    res["rig"] = rig.name

    d = pose_drift(rig)
    res["pose_drift"] = d
    if d["max_translate_mm"] > 0.01 or d["max_rotate_deg"] > 0.01:
        res["flags"].append("POSE_DRIFT")

    acts = []
    for o in bpy.data.objects:
        ad = o.animation_data
        if ad:
            if ad.action:
                acts.append((o.name, ad.action.name))
            if ad.nla_tracks and any(t.strips for t in ad.nla_tracks):
                res["flags"].append("NLA")
                res["nla_on"] = o.name
            if ad.drivers:
                res["flags"].append("DRIVER")
                res["driver_on"] = o.name
    if acts:
        res["flags"].append("ACTION")
        res["actions"] = acts[:6]
    if len(bpy.data.actions) > len(acts):
        res["actions_unassigned"] = len(bpy.data.actions) - len(acts)

    sk = []
    for o in bpy.data.objects:
        if o.type == "MESH" and o.data.shape_keys:
            kb = o.data.shape_keys.key_blocks
            vals = {k.name: round(k.value, 3) for k in kb if abs(k.value) > 1e-6}
            if vals or (o.data.shape_keys.animation_data and o.data.shape_keys.animation_data.action):
                sk.append(dict(obj=o.name, nonzero=vals))
    if sk:
        res["flags"].append("SHAPEKEY")
        res["shapekeys"] = sk[:5]

    if len(rigs) > 1:
        res["flags"].append("MULTI_RIG")
        res["rigs"] = [(r.name, len(r.data.bones)) for r in rigs]
    wrong = []
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        for m in o.modifiers:
            if m.type == "ARMATURE" and m.object and m.object != rig:
                wrong.append((o.name, m.object.name))
    if wrong:
        res["flags"].append("WRONG_ARMATURE")
        res["wrong"] = wrong[:6]

    h = hair_meshes(rig)
    if h:
        res["hair"] = h
        hits = [x["obj"] for x in h if hair_in_hand(x)]
        if hits:
            res["flags"].append("HAIR_IN_HAND")
            res["hair_in_hand"] = hits

    res["flags"] = sorted(set(res["flags"]))
    res["verdict"] = "CLEAN" if not [f for f in res["flags"] if f not in ("ACTION",)] else res["flags"][0]
    return res


if __name__ == "__main__":
    A = sys.argv[sys.argv.index("--") + 1:]
    out = []
    print("AC file|flags|drift_mm|drift_deg|bones")
    for p in A:
        r = check(p)
        out.append(r)
        if "error" in r:
            print("AC %-40s ERROR %s" % (r["file"][:40], r["error"][:60]))
            continue
        d = r.get("pose_drift", {})
        print("AC %-40s %-28s %8.3f %7.3f %4d" % (
            r["file"][:40], ",".join(r["flags"])[:28] or "-",
            d.get("max_translate_mm", 0), d.get("max_rotate_deg", 0), r.get("bones", 0)))
        if r.get("hair"):
            for x in r["hair"][:3]:
                print("AC     HAIR %-18s verts=%-5d hand_w=%-4d hand_nearest=%d/%d" % (
                    x["obj"], x["verts"], x["hand_weighted"],
                    x.get("hand_nearest_sampled", -1), x.get("sampled", -1)))
    # 按文件名合并，避免分批跑时相互覆盖（首版会整份重写，已修）
    p = os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "reports", "anim_check.json")
    try:
        old = {r["file"]: r for r in read_json(p)}
    except Exception:
        old = {}
    for r in out:
        old[r["file"]] = r
    write_json(p, list(old.values()), indent=1)
