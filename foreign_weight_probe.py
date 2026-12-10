"""肢体区「异链权重」探针：把 D_cross 从足推广到任意肢体段。

  local  = 该肢体段的解剖链（足：胫+足+趾；手：前臂+掌+五指），按骨名族匹配并限本侧
  p_all  = 全权重 LBS 预测
  p_loc  = 只留 local 权重并归一后的预测
  D_foreign = |p_all − p_loc|        ← 任何非本链权重（含对侧、躯干、腿…）造成的位移

干净的件恒为 0；D_cross 是它在「只把对侧算作外来」时的特例。

同时给出 `chain_med`（区内本链权重和的中位数）：D_foreign 为 0 但 chain_med 很低时，
说明这一区根本不由本链驱动（koharu 手部即此类），属「假死」而不是「干净」。

用法：
  REGION=hand blender -b --factory-startup --python foreign_weight_probe.py -- <blend>
  FOREIGN_OUT=/tmp/x.json 额外落 JSON，供 run.py 门禁读
"""
import bpy
import json
import math
import os
import sys
import numpy as np

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import rig_health as rh

HAND_FAMS = ("hand", "palm", "f_index", "f_middle", "f_ring", "f_pinky", "thumb",
             "手首", "掌", "人指", "中指", "薬指", "小指", "親指")
PREFIX = ("DEF-", "ORG-", "MCH-", "VIS-", "WGT-")

# 躯干/根骨族：MMD（PMX 自动权重）在髋侧会给 下半身 20%+ 的权重，这是导出器的平滑扩散，
# 不是串权。它单独成一桶，只报不拦——否则参照件自己的脚会被判脏（实测 0.792）。
TORSO = ("pelvis", "spine", "chest", "neck", "head", "root", "hips", "torso", "upper_body",
         "下半身", "上半身", "センター", "首", "頭", "胸", "腰", "骨盤")

# 布料/垂饰骨：MMD 商用成品的手区会被袖子、裙摆的弹簧骨分走一大块权重（实测 衣_* 占 44.6% 质量），
# 那是设计意图（袖子跟着手臂走），不是「另一条肢体串权」。同躯干一样只报不拦。
# 手区包围盒只用「手」这一段的骨（不是整条手臂）：把 上腕/肩 也画进盒子会把腋下与胸口圈进来，
# 参照件手区躯干质量会从 0.16 跳到 0.50（实测），那是盒子变大了，不是权重变脏。
HAND_BOX = ("hand", "palm", "f_index", "f_middle", "f_ring", "f_pinky", "thumb",
            "手首", "掌", "人指", "中指", "薬指", "小指", "親指", "指")

CLOTH = ("衣", "袖", "スカート", "裙", "髪", "hair", "skirt", "sleeve", "cloth", "リボン", "帯",
         "マフラー", "ネクタイ", "紐", "ひも", "アクセ", "尻尾", "tail", "羽", "wing", "cape", "マント")

# local = 「同一条肢体」的全部骨，不是只到踝/腕：脚踝会往 ひざ/すね 混、腕会往 上腕 混，
# 这些是同肢自然过渡，算外来就会把参照件（MMD：ひざ 24.4 + 下半身 27.7 质量）也判成脏。
# 外来 = 对侧、躯干、骨盆、另一肢——即真正的串权。
REGIONS = {
    "foot": {
        "local": ("shin", "foot", "toe", "calf", "knee", "thigh", "upper_leg", "ankle", "leg",
                  "足", "足首", "つま先", "かかと", "ひざ", "すね", "もも"),
        "ik": ("足ＩＫ", "foot_ik", "ik_foot"),
        "root": ("thigh_fk", "thigh", "もも", "upper_leg"),
        # MMD 的蒙皮骨带 D（足D / 足首D / ひざD），控制骨（足/足首）根本没有权重
        "anchor": ("DEF-foot", "足D", "足", "foot"),
        "chain": ("DEF-shin", "DEF-foot", "DEF-toe", "足", "足首", "つま先", "かかと"),
    },
    "hand": {
        "local": ("hand", "palm", "forearm", "upper_arm", "shoulder", "arm",
                  "手首", "手捩", "掌", "人指", "中指", "薬指", "小指", "親指", "腕", "ひじ", "肩",
                  "f_index", "f_middle", "f_ring", "f_pinky", "thumb", "index", "middle", "ring", "pinky"),
        "ik": ("hand_ik", "手ＩＫ", "handＩＫ", "左手ＩＫ"),
        "root": ("upper_arm_fk", "upper_arm", "腕", "shoulder", "肩"),
        "anchor": ("DEF-hand", "手首D", "hand", "手首"),
        "chain": ("DEF-forearm", "DEF-hand", "DEF-palm.01", "DEF-f_index.01", "DEF-f_middle.01",
                  "DEF-f_ring.01", "DEF-f_pinky.01", "DEF-thumb.01",
                  "手首", "手捩", "人指１", "中指１", "薬指１", "小指１", "親指０"),
    },
}


def basename(n):
    for pre in PREFIX:
        if n.startswith(pre):
            n = n[len(pre):]
            break
    p = n.split(".")
    if len(p) >= 3 and p[-1].isdigit():
        return p[0]
    if len(p) >= 3 and p[-1] in ("L", "R") and p[-2].isdigit():
        return ".".join(p[:-2])
    return p[0]


def side_of(n):
    for p in reversed(n.split(".")[1:]):
        if p in ("L", "R"):
            return p
    return None


def mute_actions(rig):
    """_animated 件的 action 会在 frame_set 时覆盖手动 pose，采样前必须断掉。"""
    killed = []
    for o in (rig,) + tuple(bpy.data.objects):
        ad = getattr(o, "animation_data", None)
        if ad and ad.action:
            killed.append("%s/%s" % (o.name, ad.action.name))
            ad.action = None
    return killed


def is_local(n, sd, region):
    s = side_of(n)
    if s is not None and s != sd:
        return False
    b = basename(n)
    # startswith 而非 ==：MMD 的 手捩3.L / 足先EX.L 是同肢的派生链，带编号后缀
    return any(b.startswith(f) for f in REGIONS[region]["local"])


def pick(names, cands, sd):
    for c in cands:
        for suf in (".%s" % sd, ".%s.001" % sd):
            if c + suf in names:
                return c + suf
    for c in cands:
        for n in names:
            if n.startswith(c) and side_of(n) == sd:
                return n
    return None


def _scene():
    rig = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda o: len(o.data.bones))
    mesh = max([o for o in bpy.data.objects if o.type == 'MESH'
                and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)],
               key=lambda o: len(o.data.vertices))
    return rig, mesh


BOX_STATS = {}


def _region_idx(rig, mesh, rest_v, sd, region):
    """→ (量测集, 盒内总数, 盒内本链质量中位, 低质量顶点数)

    量测集只收「本链质量 ≥ 0.5」的顶点：D_foreign 用 p_loc 重归一，低质量顶点上
    0.02 的本链权重会被放大成整段位移，读数是伪影而非串权（congyu_sym 髋侧 29 个
    thigh 主导顶点就是这样被报成 145mm 的）。低质量顶点单独计数，供「假死」判定。
    """
    spec = REGIONS[region]
    if region == "hand":
        pts = []
        for b in rig.data.bones:
            # 用 is_local（前缀匹配）而非 basename 精确相等：MMD 的手指骨叫 人指０.L / 親指２.L，
            # 精确相等会把整只手排除，包围盒退化成只剩 手首 一根骨（实测 70→3 顶点）
            if side_of(b.name) == sd and any(basename(b.name).startswith(h) for h in HAND_BOX):
                pts.append(np.array(rig.matrix_world @ b.head_local))
                pts.append(np.array(rig.matrix_world @ b.tail_local))
        if not pts:
            return []
        pts = np.array(pts)
        lo, hi = pts.min(0), pts.max(0)
        pad = 0.25 * (hi - lo)
        lo, hi = lo - pad, hi + pad
        out, box_mass = [], []
        for i in range(len(mesh.data.vertices)):
            if np.any(rest_v[i] < lo) or np.any(rest_v[i] > hi):
                continue
            m = sum(g.weight for g in mesh.data.vertices[i].groups
                    if is_local(mesh.vertex_groups[g.group].name, sd, region))
            box_mass.append(m)
            if m >= 0.5:
                out.append(i)
        med = float(np.median(box_mass)) if box_mass else 0.0
        low = sum(1 for m in box_mass if 0.01 <= m < 0.5)
        BOX_STATS["L" if sd == "L" else "R"] = list(box_mass)
        return out, len(box_mass), med, low
    anchor = pick({b.name for b in rig.data.bones}, spec["anchor"], sd)
    if not anchor:
        return [], 0, 0.0, 0
    idx = [i for i, v in enumerate(mesh.data.vertices)
           if any(mesh.vertex_groups[g.group].name == anchor and g.weight >= 0.2 for g in v.groups)]
    med = float(np.median([sum(g.weight for g in mesh.data.vertices[i].groups
                               if is_local(mesh.vertex_groups[g.group].name, sd, region))
                           for i in idx])) if idx else 0.0
    return idx, len(idx), med, 0


def run_probe(region="hand", sides=("L", "R")):
    """在当前已打开的 .blend 上跑，返回 {file, region, muted_actions, sides:{L,R:{...}}}。"""
    rig, mesh = _scene()
    mw = np.array(mesh.matrix_world)
    rest_v = (mw[:3, :3] @ np.array([tuple(v.co) for v in mesh.data.vertices], dtype=float).T).T + mw[:3, 3]
    rest_m = {b.name: np.array(rig.matrix_world @ b.matrix_local) for b in rig.data.bones}
    names = {b.name for b in rig.data.bones}
    muted = mute_actions(rig)
    rh.force_ik(rig)
    rh.settle()
    spec = REGIONS[region]
    out = {"file": os.path.basename(bpy.data.filepath), "region": region,
           "muted_actions": muted, "sides": {}}

    BOX_STATS.clear()
    for sd in sides:
        region_idx, n_box, box_med, low_n = _region_idx(rig, mesh, rest_v, sd, region)
        meta = {"n": len(region_idx), "n_box": n_box, "box_chain_med": round(box_med, 3), "low_n": low_n}
        if len(region_idx) < 30:
            meta["error"] = "量测集不足 n=%d（盒 %d 顶点，本链质量中位 %.2f）" % (
                len(region_idx), n_box, box_med)
            out["sides"][sd] = meta
            continue
        S = float(np.linalg.norm(rest_v[region_idx].max(0) - rest_v[region_idx].min(0))) * 1000.0

        ik = pick(names, spec["ik"], sd)
        restore = None
        if ik:
            b = rig.pose.bones[ik].location[:]
            rig.pose.bones[ik].location = (0, 1.2 * S / 1000.0, 0)
            rh.settle()
            l = list(rig.pose.bones[ik].location)
            l[2] += 0.3 * S / 1000.0
            rig.pose.bones[ik].location = l
            rh.settle()
            restore = ("loc", ik, b)
            how = "IK平移 %.1f+%.1fmm" % (1.2 * S, 0.3 * S)
        else:
            rc = pick(names, spec["root"], sd)
            if not rc:
                out["sides"][sd] = {"error": "缺 IK 与 FK 根", "n": len(region_idx)}
                continue
            pb = rig.pose.bones[rc]
            if pb.rotation_mode != 'QUATERNION':
                pb.rotation_mode = 'QUATERNION'
            old = pb.rotation_quaternion[:]
            from mathutils import Quaternion
            pb.rotation_quaternion = Quaternion((0, 0, 1), math.radians(45))
            rh.settle()
            restore = ("rot", rc, old)
            how = "FK %s 转 45°" % rc

        pm = {n: np.array(rig.matrix_world @ rig.pose.bones[n].matrix) for n in names}
        if restore[0] == "loc":
            rig.pose.bones[restore[1]].location = restore[2]
        else:
            rig.pose.bones[restore[1]].rotation_quaternion = restore[2]
        rh.settle()

        dfor = np.zeros(len(region_idx))
        mass = np.zeros(len(region_idx))
        cross_mass = np.zeros(len(region_idx))
        limb_mass = np.zeros(len(region_idx))
        torso_mass = np.zeros(len(region_idx))
        cloth_mass = np.zeros(len(region_idx))
        other_mass = np.zeros(len(region_idx))
        chain_mass = np.zeros(len(region_idx))
        hand_mass = np.zeros(len(region_idx))
        foreign = {}
        for k, i in enumerate(region_idx):
            gs = [(mesh.vertex_groups[g.group].name, g.weight) for g in mesh.data.vertices[i].groups
                  if g.weight > 0 and mesh.vertex_groups[g.group].name in pm]
            tot = sum(w for _, w in gs) or 1.0
            pall = np.zeros(3)
            ploc = np.zeros(3)
            wl = 0.0
            for n, w in gs:
                d = pm[n] @ np.linalg.inv(rest_m[n])
                p = (d[:3, :3] @ rest_v[i]) + d[:3, 3]
                pall += (w / tot) * p
                if is_local(n, sd, region):
                    ploc += w * p
                    wl += w
                else:
                    foreign[n] = foreign.get(n, 0.0) + w / tot
                    mass[k] += w / tot
                    # 对侧（真正的串权，可修）vs 同侧非本肢（躯干/骨盆，多为过渡或自动权重扩散）
                    if side_of(n) is not None and side_of(n) != sd:
                        cross_mass[k] += w / tot
                    elif any(basename(n).startswith(t) for t in TORSO):
                        torso_mass[k] += w / tot
                    elif any(basename(n).startswith(t) for t in CLOTH):
                        cloth_mass[k] += w / tot
                    else:
                        limb_mass[k] += w / tot
                    other_mass[k] += w / tot
            ploc = ploc / wl if wl > 1e-9 else pall
            dfor[k] = np.linalg.norm(pall - ploc) * 1000.0
            chain_mass[k] = wl / tot
            if region == "hand":
                hand_mass[k] = sum(w for n, w in gs if basename(n) in HAND_FAMS) / tot

        chain_mm = sum(float(rig.pose.bones[f + s].length) * 1000.0
                       for f in spec["chain"] for s in (".%s" % sd, ".%s.001" % sd, ".%s.002" % sd)
                       if f + s in names)
        bm = np.array(BOX_STATS.get(sd) or [1.0])
        meta.update({
            "box_n": int(len(bm)),
            "box_p05": round(float(np.percentile(bm, 5)), 3),
            "box_low_share": round(float((bm < 0.5).mean()), 4),
            "box_zero_share": round(float((bm <= 0.0).mean()), 4),
            "S_mm": round(S, 1), "how": how,
            "p99_mm": round(float(np.percentile(dfor, 99)), 3),
            "p99_over_chain": (round(float(np.percentile(dfor, 99)) / chain_mm, 5) if chain_mm else None),
            "max_mm": round(float(dfor.max()), 3),
            # mm 是「外来质量 × 探针位移」的混合量：5% 的下半身权重在 620mm 探针下也能量出
            # 31mm。质量分数才是与探针幅度无关的内禀量，门禁以它为准，mm 只作可读旁证。
            "mass_max": round(float(mass.max()), 4),
            "cross_max": round(float(cross_mass.max()), 4),
            "cross_verts": int((cross_mass > 0.005).sum()),
            "limb_max": round(float(limb_mass.max()), 4),
            "limb_verts_gt2": int((limb_mass > 0.02).sum()),
            "torso_max": round(float(torso_mass.max()), 4),
            "cloth_max": round(float(cloth_mass.max()), 4),
            "cloth_verts_gt5": int((cloth_mass > 0.05).sum()),
            "torso_verts_gt5": int((torso_mass > 0.05).sum()),
            "other_max": round(float(other_mass.max()), 4),
            "mass_med": round(float(np.median(mass)), 4),
            "verts_over": int((mass > 0.01).sum()),
            "verts_gt2": int((mass > 0.02).sum()),
            "verts_gt5": int((mass > 0.05).sum()),
            "chain_med": round(float(np.median(chain_mass)), 3),
            # 中位是稳健统计：15/119 的局部死区它一点不动（实测 PASS），必须补低分位与低质占比
            "chain_p05": round(float(np.percentile(chain_mass, 5)), 3),
            "chain_low_share": round(float((chain_mass < 0.8).mean()), 4),
            "hand_med": (round(float(np.median(hand_mass)), 3) if region == "hand" else None),
            "top_foreign": sorted(foreign.items(), key=lambda kv: -kv[1])[:4],
        })
        out["sides"][sd] = meta
    return out


def main():
    # run.py 走「blender -b <blend> --python」把场景当位置参数，此处已加载；
    # 直接命令行跑则用 `-- <blend>` 自开。
    if not bpy.data.filepath:
        bpy.ops.wm.open_mainfile(filepath=sys.argv[sys.argv.index("--") + 1])
    region = os.environ.get("REGION", "hand")
    rep = run_probe(region)
    bones = len({b.name for b in _scene()[0].data.bones})
    print("FOREIGN[%s] %s bones=%d%s" % (region, rep["file"], bones,
          "" if not rep["muted_actions"] else " | 静音 action %d 个" % len(rep["muted_actions"])))
    for sd in ("L", "R"):
        m = rep["sides"].get(sd) or {}
        if "error" in m:
            print("  %s %s" % (sd, m["error"]))
            continue
        print("  %s n=%d/%d盒 S=%.0fmm (%s) | D_foreign p99 %.2fmm max %.2f | 外来质量 max %.3f | 对侧 max %.4f 顶点 %d | 他肢 max %.3f >2%%:%d | 躯干 max %.3f >5%%:%d"
              " | 本链中位 %.2f | 手骨中位 %s | top %s"
              % (sd, m["n"], m.get("n_box", m["n"]), m["S_mm"], m["how"], m["p99_mm"], m["max_mm"],
                 m["mass_max"], m["cross_max"], m["cross_verts"],
                 m["limb_max"], m["limb_verts_gt2"], m["torso_max"], m["torso_verts_gt5"], m["chain_med"],
                 "-" if m["hand_med"] is None else "%.2f" % m["hand_med"],
                 ", ".join("%s:%.2f" % (n, v) for n, v in m["top_foreign"]) or "-"))
    dest = os.environ.get("FOREIGN_OUT")
    if dest:
        with open(dest, "w", encoding="utf-8") as fh:
            json.dump(rep, fh, ensure_ascii=False, indent=1)
        print("  JSON %s" % dest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
