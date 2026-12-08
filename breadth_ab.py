"""件级宽/窄白名单 A/B：用**判据同款探针**给每个布件测两档真实读数（ADR §十八 §4/§5）。

与 `--autobreadth` 的影子试算不同：这里先把权重真的写进件，再用 G6t 同一组骨
（默认 DEF-spine.002/.003/.004 × ±70°）求该件的 p99.9 与尖刺占比。
影子试算的探针取「离质心最近的骨」，对腰布常落在 thigh 上，问的不是 G6t 问的问题，
所以它在 kimono_02 上把宽档判成 5.62（真实 2.37）——两档决策必须以本脚本的读数为准。

输出每行带 breadth + why(读数对) + readings，供清单缓存直接落盘。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bpy
import numpy as np

import pose_util
import part_roles as pr
import part_features as pf
import weight_rebind as wr

ANCHOR_HIGH_MAX = 0.05    # 可锚定：高熵顶点占比 ≤5%（9 条贴边分布 0% / 6–8%，谷底在此）
ANCHOR_NULL_MAX = 0.25    # 只有 >25% 顶点游移才判「无唯一跟随对象」；6–8% 属部分可锚定
FOLLOW_RATIO_MAX = 0.60   # 跟随误差/件对角线：6 资产分布谷底（袖口 34% ↔ 138%，ADR §十八.5.5）
def _assert_distinct(part, cand):
    """候选骨集合必须两两不同——相同说明构造阶段合并了（不是「宽度没差别」）。"""
    sets = {k: frozenset(v) for k, v in cand.items()}
    for a in sets:
        for b in sets:
            if a < b and a == b:
                pass
    if len(set(sets.values())) < len(sets):
        raise AssertionError(f"候选骨集合相同，构造阶段合并：{part} "
                             f"{ {k: len(v) for k, v in sets.items()} }")


DEFAULT_BONES = ("DEF-spine.002", "DEF-spine.003", "DEF-spine.004")
DEG = 70.0


def _apply(ob, plan, wl):
    for g in list(ob.vertex_groups):
        ob.vertex_groups.remove(g)
    groups = {}
    for vi, lst in enumerate(plan):
        for n, w in lst:
            if w <= 0:
                continue
            if n not in groups:
                groups[n] = ob.vertex_groups.new(name=n)
            groups[n].add([vi], float(w), "REPLACE")


def _read_w(ob, names):
    idx = {g.name: g.index for g in ob.vertex_groups}
    n = len(ob.data.vertices)
    out = {nm: np.zeros(n) for nm in names if nm in idx}
    for v in ob.data.vertices:
        for gr in v.groups:
            for nm, arr in out.items():
                if gr.group == idx[nm]:
                    arr[v.index] = gr.weight
    return out


def _smooth(ob, names, radius, iters):
    """与 chain 同款的 KDTree 空间平滑（绝对半径、逐点归一）。"""
    from mathutils import kdtree
    n = len(ob.data.vertices)
    w = _read_w(ob, names)
    if not w:
        return
    co = [ob.matrix_world @ v.co for v in ob.data.vertices]
    kd = kdtree.KDTree(n)
    for i, c in enumerate(co):
        kd.insert(c, i)
    kd.balance()
    nb = [[i for (_, i, _) in kd.find_range(co[i], radius)] for i in range(n)]
    for _ in range(iters):
        for nm in w:
            arr = w[nm]
            w[nm] = np.array([arr[nb[i]].mean() if nb[i] else arr[i] for i in range(n)])
    for nm in w:
        g = ob.vertex_groups[nm]
        for i in range(n):
            if w[nm][i] > 1e-5:
                g.add([i], float(w[nm][i]), "REPLACE")
            else:
                g.remove([i])
    for v in ob.data.vertices:
        s_ = sum(gr.weight for gr in v.groups if ob.vertex_groups[gr.group].name in w)
        if s_ > 1e-6:
            for gr in v.groups:
                if ob.vertex_groups[gr.group].name in w:
                    gr.weight /= s_
                    ob.vertex_groups[gr.group].add([v.index], gr.weight, "REPLACE")


def _deformed(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    me = ob.evaluated_get(dg).to_mesh()
    P = np.array([(ob.matrix_world @ v.co)[:] for v in me.vertices], dtype=float)
    ob.evaluated_get(dg).to_mesh_clear()
    return P


def _pose(arm, bone, deg):
    pose_util.unmute_all()
    pb = arm.pose.bones[bone]
    pose_util.mute(pb)
    pose_util.set_world(pb, "x", deg)
    bpy.context.view_layer.update()


def _body_anchor(meshes, feats):
    """「所贴身体」= 所有皮肤件拼成的一张点云（不是挑最大那件）。

    card1 最大的皮肤件是 `arm_L`（5622 顶点）：只挑它会拿手臂点当下肢/腰布的参照，
    跟随误差算成 428mm。皮肤必须按**并集**当分母，最近点才知道落在躯干还是手臂。
    """
    skins = [m for m in meshes
             if (feats.get(m.name) or {}).get("role") in ("skin_shell", "skin_arm", "skin_leg",
                                                           "skin_head")]
    return skins or None


def _anchor_stats(ob, skins, k=6):
    """锚点稳定度（只读）：每个顶点取皮肤并集上最近 k 点，看它们主导骨分布的熵。

    H≈0：这个顶点在静止姿态下只有一个明确的跟随对象；H 高：一半臂一半脊柱，
    说明「跟谁」本来就有歧义——此时 follow_ratio 变 null 不是权重坏了，是锚点没定义。
    """
    from mathutils import kdtree
    if not skins:
        return None
    bone_of = {}
    for m in skins:
        idx = {g.index: g.name for g in m.vertex_groups}
        for v in m.data.vertices:
            best, bw = "", 0.0
            for gr in v.groups:
                nm = idx.get(gr.group)
                if nm and gr.weight > bw:
                    best, bw = nm, gr.weight
            bone_of[(m.name, v.index)] = best
    pts, keys = [], []
    for m in skins:
        for v in m.data.vertices:
            pts.append(m.matrix_world @ v.co)
            keys.append((m.name, v.index))
    kd = kdtree.KDTree(len(pts))
    for i, c in enumerate(pts):
        kd.insert(c, i)
    kd.balance()
    hs, weights = [], []
    for v in ob.data.vertices:
        p = ob.matrix_world @ v.co
        cnt = {}
        for (_co, i, _d) in kd.find_n(p, k):
            b = bone_of.get(keys[i], "")
            if b:
                cnt[b] = cnt.get(b, 0) + 1
        tot = sum(cnt.values()) or 1
        H = -sum((c / tot) * np.log(c / tot) for c in cnt.values())
        hs.append(H)
        weights.append(float(v.groups[0].weight) if v.groups else 0.0)
    hs = np.array(hs)
    return {"mean_H": round(float(hs.mean()), 3),
            "high_share": round(float((hs > 0.693).mean()), 3),
            "k": k, "verts": int(len(hs))}


def _follow_err(arm, ob, skins, bones, deg=DEG, anchor=None):
    """「整件 vs 所贴身体点」的跟随误差 p95（mm）。

    分母是**皮肤并集**上最近点的位移：抓的是「不撕但不动」——袖口跟脊柱走、
    臂抬起时整件不跟着走。是否需要皮肤不能靠「中位距离 >15mm」单点裁决
    （宽松袖口在阈值边缘反复横跳），改用锚定熵：高熵顶点占比 >ANCHOR_HIGH_MAX
    说明这件在静止姿态就没有唯一跟随目标，此时才记 null（ADR §二十.6）。
    """
    from mathutils import kdtree
    if not skins:
        return None
    if anchor and (anchor.get("high_share") or 0) > ANCHOR_NULL_MAX:
        return None
    rest = [ob.matrix_world @ v.co for v in ob.data.vertices]
    owner, idx, pts = [], [], []
    for m in skins:
        for i, v in enumerate(m.data.vertices):
            owner.append(m)
            idx.append(i)
            pts.append(m.matrix_world @ v.co)
    kd = kdtree.KDTree(len(pts))
    for i, c in enumerate(pts):
        kd.insert(c, i)
    kd.balance()
    hit = [kd.find(c) for c in rest]
    nb = [h[1] for h in hit]
    # 保留一个「皮肤完全没有可用参照」的兜底：不是 15mm 裁决，而是根本够不到皮肤
    # （card1/card2/unicorn 没有躯干皮肤，最近点全在十几厘米外）。锚定熵已在上游把关。
    d0 = float(np.median([h[2] for h in hit])) if hit else 0.0
    if d0 > 0.060:
        return None
    objs = {m.name: m for m in skins}
    worst = 0.0
    for b in bones:
        if b not in arm.pose.bones:
            continue
        for d in (deg, -deg):
            _pose(arm, b, d)
            P = _deformed(ob)
            dv = P - np.array(rest, dtype=float)
            dbs, flat = {}, []
            for name, m in objs.items():
                Q = _deformed(m)
                dbs[name] = Q - np.array([(m.matrix_world @ v.co)[:] for v in m.data.vertices],
                                        dtype=float)
                flat.extend(dbs[name])
            db = np.array(flat, dtype=float)[[k for k in nb]] if len(pts) == len(flat) else None
            if db is None:
                continue
            err = np.linalg.norm(dv - db, axis=1)
            worst = max(worst, float(np.quantile(err, 0.95)))
    pose_util.unmute_all()
    for pb in arm.pose.bones:
        pb.rotation_euler = (0, 0, 0)
    bpy.context.view_layer.update()
    return round(worst * 1000.0, 2)


def _measure(arm, ob, bones, deg=DEG):
    rest = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices], dtype=float)
    edges = np.array([[e.vertices[0], e.vertices[1]] for e in ob.data.edges])
    if len(edges) == 0:
        return {"p999": 0.0, "spike_rate": 0.0, "worst": ""}
    l0 = np.linalg.norm(rest[edges[:, 0]] - rest[edges[:, 1]], axis=1)
    # 与闸门同口径：pose_sweep.MIN_EDGE=0.002 绝对阈（此前用「0.02×中位」相对阈，
    # 会放进更短的边 → p99.9 偏高 0.38×。kimono_02 2.900 vs 2.518 的差异就来自这里）
    keep = l0 >= 0.002
    p999, rate, worst = 0.0, 0.0, ""
    for b in bones:
        if b not in arm.pose.bones:
            continue
        for d in (deg, -deg):
            _pose(arm, b, d)
            P = _deformed(ob)
            l1 = np.linalg.norm(P[edges[:, 0]] - P[edges[:, 1]], axis=1)
            r = l1[keep] / l0[keep]
            v = float(np.quantile(r, 0.999))
            sp = float(((r > 2.5) & ((l1[keep] - l0[keep]) > 0.010)).mean())
            if v + 3.0 * sp > p999 + 3.0 * rate:
                p999, rate, worst = v, sp, f"{b}{d:+.0f}"
    pose_util.unmute_all()
    for pb in arm.pose.bones:
        pb.rotation_euler = (0, 0, 0)
    bpy.context.view_layer.update()
    return {"p999": round(p999, 3), "spike_rate": round(rate, 5), "worst": worst}


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--parts", default="", help="逗号分隔的件名；默认取所有 cloth 角色件")
    ap.add_argument("--bones", default=",".join(DEFAULT_BONES))
    ap.add_argument("--deg", default=str(DEG),
                    help="单值或逗号列表（30,45,70）；多档时取最坏，与闸门 G6t torso 档同口径")
    ap.add_argument("--k", type=int, default=4)
    ap.add_argument("--power", type=float, default=4.0)
    ap.add_argument("--no-rebind", action="store_true",
                    help="只测现有权重，不重算不快照（用于与整链闸门对同一批权重做口径对照）")
    ap.add_argument("--smooth", default="0", help="同链路平滑 r:iters（如 0.05:2）；默认关")
    ap.add_argument("--follow-limit", type=float, default=0.0,
                    help="跟随误差 p95 上限（mm）；0 = 只统计不判（先跑分布）")
    ap.add_argument("--limit-p999", type=float, default=3.0, help="该资产的 G6t cloth 阈值")
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)

    arm = wr._pick_arm()
    meshes = wr._meshes()
    bones = [b.name for b in arm.data.bones if b.use_deform]
    seg = {b.name: (np.array((arm.matrix_world @ b.head_local)[:], dtype=float),
                    np.array((arm.matrix_world @ b.tail_local)[:], dtype=float))
           for b in arm.data.bones}
    allz = [(m.matrix_world @ v.co).z for m in meshes for v in m.data.vertices]
    H = (max(allz) - min(allz)) if allz else 1.0
    feats = {}
    for m in meshes:
        f = pf.features_for(m, H, bones)
        if f:
            feats[m.name] = pr.propose(f)

    # 探头要按件的位置选：袖口贴边挂在臂上，只弯脊柱时它如果整件跟脊柱走，
    # 读数恰好 1.0（无拉伸=假绿）。所以 accessory_sleeve 必须同时弯臂骨。
    ARM_EXTRA = {"DEF-upper_arm.L", "DEF-upper_arm.R", "DEF-forearm.L", "DEF-forearm.R"}
    skins = _body_anchor(meshes, feats)
    # 皮肤必须先按角色窄基底绑上：源 blend（parts_gap）里皮肤没有权重，
    # 否则「身体点位移」恒为 0，跟随误差退化成「这件自己动了多少」（实测 428mm 假数）。
    for m in skins:
        q = feats.get(m.name) or {}
        wlm = pr.zone_for(q.get("role", "unknown"), q.get("side", "L"), bones)
        if not wlm:
            continue
        pts_m = np.array([(m.matrix_world @ v.co)[:] for v in m.data.vertices], dtype=float)
        _apply(m, wr.plan_part(pts_m, wr.strip_arm_bones(m.name, wlm), seg, k=a.k, power=a.power), wlm)
    want = [s.strip() for s in a.parts.split(",") if s.strip()]
    rows = []
    for o in meshes:
        p = feats.get(o.name) or {}
        if want and o.name not in want:
            continue
        if not want and p.get("role") not in pr.CLOTH_ROLES:
            continue
        pts = np.array([(o.matrix_world @ v.co)[:] for v in o.data.vertices], dtype=float)
        wl = pr.zone_for(p.get("role", "unknown"), p.get("side", "L"), bones)
        if not wl:
            continue
        wl = wr.strip_arm_bones(o.name, wl)
        if p.get("role") == "accessory_sleeve":
            # 袖子是左右成对的：角色级「两侧都给」会让 A/B 的窄/宽两档变成同一个集合
            # （mirrored==wl → 直接判「结构性单侧」不跑 A/B，9 条贴边全部丢档）。
            # A/B 里窄档必须按侧收窄，宽档才是两侧。
            side = p.get("side", "L")
            wl = {b for b in wl if pr.bone_side(b) in ("", side)} or wl
        # 「宽」不只用镜像：实测 mirror 仍不够（koharu kimono_02 mirror 5.25、旧 coat 表 2.52），
        # 真正的宽档是 coat 族超集（多 thigh/forearm 且两侧给）。所以宽档按 coat 角色求。
        role_b = "cloth_coat" if p.get("role") in ("cloth_upper", "cloth_coat") else p.get("role")
        wl2 = pr.zone_for(role_b, p.get("side", "L"), bones) or wl
        wl2 = pr.mirrored(wl2, bones)
        if wl2 == wl:
            # 单侧件没有 A/B 维度：宽度不靠读数决定，靠角色表基底兜底。
            # 给结论就是「数据填了一半、剩下靠默认」——breadth 只能是 pending。
            rows.append({"part": o.name, "role": p.get("role"), "side": p.get("side"),
                         "breadth": "pending", "single_side": True,
                         "why": "结构性单侧：件无对侧骨可给，宽度不参与 A/B，走角色表基底",
                         "readings": {"narrow": None, "broad": None}})
            continue
        anc = _anchor_stats(o, skins) if skins and o not in skins else None
        cand = {"narrow": wl, "broad": wl2}
        _assert_distinct(o.name, cand)
        legacy = wr.zone_bones(o.name, bones)
        if legacy:
            legacy = wr.strip_arm_bones(o.name, set(legacy))
            if legacy not in (wl, wl2):
                cand["legacy"] = legacy
        out = {}
        for tag, w in cand.items():
            if not a.no_rebind:
                plan = wr.plan_part(pts, w, seg, k=a.k, power=a.power)
                _apply(o, plan, w)
            if a.smooth and a.smooth != "0" and not a.no_rebind:
                r_, i_ = (a.smooth.split(":") + ["2"])[:2]
                _smooth(o, sorted(w), float(r_), int(i_))
            probe = [b.strip() for b in a.bones.split(",") if b.strip()]
            if p.get("role") == "accessory_sleeve":
                probe = probe + sorted(ARM_EXTRA & set(bones))
            # 闸门 G6t 的 torso 档是 30/45/70 三档取最坏（bind_gate.TORSO_DEG），
            # 这里只跑 70 会系统性偏低，card2 的 −0.107 就来自这一档。
            degs = [float(x) for x in str(a.deg).split(",") if x.strip()]
            ml = [_measure(arm, o, probe, d) for d in degs]
            m = max(ml, key=lambda r: (r.get("p999") or 0.0))
            m["probes"] = len(probe)
            m["probe_bones"] = sorted(set(probe))   # 与整链 G6t 对照时用来排除「探针不同」的漂移
            m["diag_mm"] = round(float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)) * 1000), 1)
            if skins and o not in skins:
                m["follow_p95_mm"] = _follow_err(arm, o, skins, probe, float(m.get("deg") or degs[0]), anc)
                fv = m["follow_p95_mm"]
                m["follow_ratio"] = (None if fv is None or not m["diag_mm"]
                                     else round(fv / m["diag_mm"], 3))
            if a.no_rebind:
                m["rigid_share"] = round(float(np.mean(
                    [1.0 if len([g for g in v.groups if g.weight > 1e-5]) <= 1 else 0.0
                     for v in o.data.vertices])), 3)
            else:
                m["rigid_share"] = round(float(np.mean([len(x) == 1 for x in plan])), 3)
            # 「整件权重逐点完全相同」也是一种假赢家：形变是刚体变换 → p99.9 恒 1.0，
            # 但布件本该有渐变。用逐点权重的标准差把它抓出来（比 rigid_share 更准）
            wm = {}
            if a.no_rebind:
                idx = {g.name: g.index for g in o.vertex_groups}
                for v in o.data.vertices:
                    for gr in v.groups:
                        wm.setdefault(gr.group, np.zeros(len(o.data.vertices)))[v.index] = float(gr.weight)
            else:
                for vi, lst in enumerate(plan):
                    for n, w in lst:
                        wm.setdefault(n, np.zeros(len(plan)))[vi] = w
            m["w_var"] = round(float(max((np.std(a) for a in wm.values()), default=0.0)), 5)
            out[tag] = m
        # 一骨锁死的候选 p99.9 恒为 1.0：没有形变不等于绑定对，是「不动」——
        # 直接判无效，否则宽档靠「全骨竞争 → top1 截断成刚性」作弊（koharu 袖口实测 1.0）
        triple_same = len({(round(v["p999"], 3), round(v["spike_rate"], 4))
                           for v in out.values()}) == 1
        sc = {k: v["p999"] + 3.0 * v["spike_rate"]
              + (9.0 if (v["rigid_share"] > 0.5 or v["w_var"] < 0.01
                         or (v.get("follow_ratio") is not None and v["follow_ratio"] > FOLLOW_RATIO_MAX))
                 else 0.0)
              for k, v in out.items()}
        pick = min(sc, key=sc.get)
        fp = {"size_mm": [round(float(x) * 1000, 1) for x in (pts.max(axis=0) - pts.min(axis=0))],
              "verts": int(len(pts))}
        rows.append({
            "fingerprint": fp,
            "anchor": anc,
            "anchor_partial": bool(anc and (anc.get("high_share") or 0) > ANCHOR_HIGH_MAX),
            "part": o.name, "role": p.get("role"), "side": p.get("side"),
            "breadth": pick,
            # 绝对通过 vs 相对最优：两者必须分开存字段，不能靠 why 文字兜
            "abs_pass": bool((out[pick].get("p999") or 9.9) <= 3.0
                             and (out[pick].get("spike_rate") or 0.0) <= 0.005),
            "delta": round(sc[pick] - min(v for k, v in sc.items() if k != pick), 3),
            "why": "；".join(
                f"{k}: {v['p999']}/{v['spike_rate']}"
                + ("[无效:w_var<0.01]" if v["w_var"] < 0.01 else "")
                + ("[无效:跟随>60%]"
                   if (v.get("follow_ratio") or 0) > FOLLOW_RATIO_MAX else "")
                + ("[无效:刚性]" if v["rigid_share"] > 0.5 else "")
                for k, v in out.items()),
            "suspect_rigid": out[pick]["p999"] < 1.01 and out[pick]["w_var"] < 0.01,
            "indifferent": bool(triple_same and len(out) > 1),
            "verdict": ("pass" if out[pick]["p999"] <= a.limit_p999
                        and out[pick]["spike_rate"] <= 0.005 else "relative_best_but_fail"),
            "legacy_source": wr.legacy_rule(o.name) if pick == "legacy" else "",
            "readings": out,
        })
        print(f"AB {o.name} " + " ".join(
            f"{k}={v['p999']}/{v['spike_rate']}" for k, v in out.items()) + f" → {pick}")

    payload = {"schema": "breadth_manifest/1", "bones": a.bones, "deg": a.deg,
               "smooth": a.smooth, "k": a.k,
               "blend": bpy.data.filepath, "rows": rows}
    if a.json:
        Path(a.json).write_text(json.dumps(payload, ensure_ascii=False, indent=1))
        print(f"→ {a.json}")
    print(f"AB parts={len(rows)}")
    return 0


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
