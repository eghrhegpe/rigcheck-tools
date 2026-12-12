"""geodesic_bind.py — 用「沿表面的距离」重新分骨，替代「空间直线距离」

    blender -b asset.blend -P geodesic_bind.py -- --dry-run
    blender -b asset.blend -P geodesic_bind.py -- --out x-v2.blend --report r.json [--blend]

为什么：这份资产 98.9% 的顶点「主导骨 == 空间最近骨」，也就是它是标准的就近分骨。
挂在身后的长发末端、垂下的袖口、裙摆，空间上离手/腿最近，就全被划给了手和腿——
再怎么微调局部都补不完，因为判据本身错。

测地线解决的正是这个：从手到身后那束头发，沿表面必须先上手臂、过躯干、上头颈，
再沿发束下来，一路几米；而走到头皮只有几厘米。所以发束会自然归 head，
袖子归 upper_arm，裙摆归腰。这是 geodesic voxel binding 的做法，不是新发明。

种子：每根骨取「离该骨轴 < --seed 且最近骨是它」的顶点作为距离 0 的源，
其余顶点取测地最近源的标签。未连通的孤岛（无源可达）退回空间最近骨，并如实计数。
"""
import heapq
import json
import sys
import time

import bpy
import mathutils

import numpy as np


import os as _rcu_os, sys as _rcu_sys
_rcu_sys.path.insert(0, _rcu_os.path.dirname(_rcu_os.path.abspath(__file__)))
from weight.weight_util import dominant, group_names  # noqa: E402
from mesh.mesh_topo import component_labels  # noqa: E402

from rigcheck_util import parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）


from riglib import mesh_children, rest_coords  # noqa: E402  （R9-F3：与公共实现同体，不再内联）


def main():
    o = opts()
    dry = "--dry-run" in sys.argv
    do_blend = "--blend" in sys.argv
    seed_tol = float(o.get("seed", 0.05))

    arms = [a for a in bpy.data.objects if a.type == "ARMATURE" and mesh_children(a)]
    arms.sort(key=lambda a: len([b for b in a.data.bones if b.use_deform]), reverse=True)
    arm = arms[0]

    report = {"seed": seed_tol, "blend": do_blend, "meshes": []}

    for ob in mesh_children(arm):
        t0 = time.time()
        me = ob.data
        n = len(me.vertices)
        co = rest_coords(ob)
        ed = np.empty(len(me.edges) * 2, dtype=np.int32)
        me.edges.foreach_get("vertices", ed)
        ed = ed.reshape(-1, 2)

        names = group_names(ob)
        dom = dominant(names, me.vertices)

        # 每根骨的轴向距离
        segs = {}
        for name in names:
            b = arm.data.bones.get(name)
            if b:
                segs[name] = (np.array(b.head_local), np.array(b.tail_local))
        D = np.full((len(names), n), np.inf, dtype=np.float32)
        for gi, name in enumerate(names):
            if name not in segs:
                continue
            h, t = segs[name]
            d = t - h
            L2 = float(d @ d) or 1e-9
            p = co - h
            u = np.clip((p @ d) / L2, 0.0, 1.0)
            D[gi] = np.linalg.norm(p - u[:, None] * d, axis=1)
        near = D.argmin(0)
        near_d = D[near, np.arange(n)]

        # 种子：每根骨按「自己那层表面有多厚」定半径，而不是所有骨共用一个固定值。
        # 固定 50mm 会让细的右小腿/手一个种子都没有，这些面就会被最近的躯干种子一路吃掉
        # ——症状是 spine 顶点暴涨、shin.R/foot.R/hand.* 归零，指标反而「变好」。
        r_cap = float(o.get("seed-cap", 0.12))
        r_floor = float(o.get("seed-floor", 0.04))
        radii = np.zeros(len(names), dtype=np.float32)
        for gi in range(len(names)):
            own = D[gi][near == gi]
            if len(own) < 50:
                radii[gi] = r_floor
                continue
            radii[gi] = min(max(float(np.percentile(own, 98)), r_floor), r_cap)
        seeds = np.nonzero(near_d < radii[near])[0]
        print(f"\nMESH {ob.name} verts={n} edges={len(ed)} seeds={len(seeds)} "
              f"({100.0 * len(seeds) / n:.1f}%) 每骨半径: "
              + ", ".join(f"{names[i]}={radii[i] * 1000:.0f}" for i in range(len(names))))

        # CSR + 边长
        src = np.concatenate([ed[:, 0], ed[:, 1]])
        dst = np.concatenate([ed[:, 1], ed[:, 0]])
        w = np.linalg.norm(co[src] - co[dst], axis=1).astype(np.float32)
        order = np.argsort(src, kind="stable")
        src, dst, w = src[order], dst[order], w[order]
        indptr = np.zeros(n + 1, dtype=np.int64)
        np.add.at(indptr, src + 1, 1)
        indptr = np.cumsum(indptr)

        # 多源 Dijkstra（带标签）
        dist = np.full(n, np.inf, dtype=np.float32)
        label = np.full(n, -1, dtype=np.int32)
        if o.get("mode", "geodesic") == "euclid":
            # 最小改动路线：身体沿用原有的就近归属，只对「连不通的孤岛」按接缝归属。
            # 不跑 Dijkstra：原归属在身体上本来就是 98.9% 就近，改动只应发生在接缝处。
            label[:] = near
            unreached = np.zeros(n, dtype=bool)
            print("  mode=euclid：身体保留原归属，只处理孤岛")
        else:
            heap = []
            for v in seeds:
                dist[v] = 0.0
                label[v] = near[v]
                heap.append((0.0, int(v)))
            heapq.heapify(heap)
            pushed = 0
            while heap:
                dv, v = heapq.heappop(heap)
                if dv > dist[v]:
                    continue
                lab = label[v]
                for k in range(indptr[v], indptr[v + 1]):
                    u = int(dst[k])
                    nd = dv + float(w[k])
                    if nd < dist[u] - 1e-7:
                        dist[u] = nd
                        label[u] = lab
                        heapq.heappush(heap, (nd, u))
                        pushed += 1
            unreached = label < 0
            print(f"  dijkstra: {time.time() - t0:.1f}s relax={pushed} "
                  f"unreached={int(unreached.sum())}")

        # 孤岛归属：不看到骨的距离（这些片离所有骨都远），看它「接在谁身上」。
        # 找出最大连通块当身体，其顶点已有测地标签；对每个孤立片，取「离身体最近的那个顶点」，
        # 用身体上那个点的标签当整片的骨。飘带挂在腰上就跟着腰走，挂在头上就跟着头走。
        islands = []
        pre_island = label.copy()          # 孤岛改判前的标签，供 --island-keep 回填
        if True:
            import mathutils

            roots = component_labels(n, ed)
            uniq, inv, cnt = np.unique(roots, return_inverse=True, return_counts=True)
            body_id = int(cnt.argmax())
            body = np.nonzero(inv == body_id)[0]
            print(f"  islands={len(uniq)} body_verts={len(body)} "
                  f"island_verts={int((inv != body_id).sum())}")

            kd = mathutils.kdtree.KDTree(len(body))
            for k, vi in enumerate(body):
                kd.insert(mathutils.Vector(co[vi]), k)
            kd.balance()
            for ci in range(len(uniq)):
                if ci == body_id:
                    continue
                idx = np.nonzero(inv == ci)[0]
                if len(idx) < 10:
                    label[idx] = near[idx]      # 太碎的点阵不动
                    continue
                # 整片里「离身体最近」的那个顶点所在区域当接缝。取最近 K 个身体顶点投票，
                # 不要只看最近的一个：头发根部挨着的可能正好是袖子那一面，单点会误判。
                best_d, best_k = 1e9, -1
                for vi in idx:
                    p, k, d = kd.find(mathutils.Vector(co[vi]))
                    if d is not None and d < best_d:
                        best_d, best_k = d, k
                votes = {}
                for p, k, d in kd.find_n(mathutils.Vector(co[body[best_k]]), 60):
                    lab = int(label[body[k]])
                    votes[lab] = votes.get(lab, 0) + 1
                src_lab = max(votes.items(), key=lambda kv: kv[1])[0]
                if "--island-top" in sys.argv:
                    # 垂挂件是「挂在上面、往下垂」：归属看它最高处那一点最近哪根骨，
                    # 不看接缝——接缝那一侧可能正好是袖子。
                    top_vi = idx[np.argmax(co[idx, 2])]
                    src_lab = int(D[:, top_vi].argmin())
                label[idx] = src_lab
                islands.append({"verts": int(len(idx)),
                                "bone": names[src_lab],
                                "gap_mm": round(float(best_d) * 1000, 1)})
                print(f"    孤岛 n={len(idx):>6} → {names[src_lab]:<12} "
                      f"（离身体最近的连接点 {best_d * 1000:.1f}mm）")

        # 多壳件反例（本轮实测）：腿/袖在三角面模型里常是独立壳，孤岛规则会把整片
        # 改判成「离身体最近那个顶点」的躯干骨，于是全件被 spine/shoulder/breast 吃掉，
        # 覆盖检查报 PASS（未加权 0%）、形变检查报 0.00mm。壳里本来就有自己种子标签的，
        # 应当保留，只补那些确实没有标签的顶点。
        if "--island-keep" in sys.argv:
            kept = 0
            for ci in range(len(uniq)):
                if ci == body_id:
                    continue
                idx = np.nonzero(inv == ci)[0]
                old = pre_island[idx]
                ok = old >= 0
                if ok.sum() >= max(10, 0.3 * len(idx)):
                    label[idx[ok]] = old[ok]
                    kept += int(ok.sum())
            print(f"  壳内保留自有标签 {kept} 顶点")

        # 腿部区域锁定：三角面件的腿在裙/裤壳里面，靠「最近骨轴」经常最近的是躯干。
        # 按骨架自身的高度分档（髋/膝/踝）把腿段顶点限定在同侧腿骨内选择。
        if "--leg-lock" in sys.argv:
            def _bz(prefix, which="head"):
                for name in names:
                    if name.startswith(prefix):
                        seg = segs.get(name)
                        if seg is None:
                            continue
                        return float((seg[0] if which == "head" else seg[1])[2])
                return None

            def _pick(side, cands, mask):
                chosen = [names.index(c) for c in cands if c in names]
                if not chosen or not mask.any():
                    return 0
                pick = np.array(chosen)[D[chosen][:, mask].argmin(0)]
                cur = label[mask]
                diff = pick != cur
                label[mask] = pick
                return int(diff.sum())

            hip = [v for v in (_bz("DEF-thigh.L"), _bz("DEF-thigh.R")) if v is not None]
            knee = [v for v in (_bz("DEF-shin.L"), _bz("DEF-shin.R")) if v is not None]
            if hip and knee:
                z_hip, z_knee = min(hip), min(knee)
                x_mid = 0.0
                moved = 0
                for side, sgn in (("L", 1.0), ("R", -1.0)):
                    side_m = (co[:, 0] * sgn) > 0.01
                    lower = side_m & (co[:, 2] <= z_knee + 0.01)
                    upper = side_m & (co[:, 2] > z_knee + 0.01) & (co[:, 2] <= z_hip + 0.02)
                    moved += _pick(side, [f"DEF-shin.{side}", f"DEF-shin.{side}.001",
                                          f"DEF-foot.{side}", f"DEF-toe.{side}"], lower)
                    moved += _pick(side, [f"DEF-thigh.{side}", f"DEF-shin.{side}",
                                          f"DEF-shin.{side}.001"], upper)
                print(f"  腿部区域锁定 改判 {moved} 顶点（髋 z={z_hip:.3f} 膝 z={z_knee:.3f}）")

        still = label < 0                      # 兜底：万一还有没标上的，回空间最近骨
        if still.any():
            label[still] = near[still]
            print(f"  未归属兜底 {int(still.sum())} 顶点")

        arm_bones = [b.strip() for b in
                     o.get("arm-bones", "hand.L,hand.R,forearm.L,forearm.R,upper_arm.L,upper_arm.R").split(",")
                     if b.strip()]
        arm_caps = {"hand": float(o.get("hand-cap", 0.045)),
                    "forearm": float(o.get("forearm-cap", 0.070)),
                    "upper": float(o.get("upper-cap", 0.095))}
        land_bones = [b.strip() for b in
                      o.get("land-bones", "thigh.L,thigh.R,shin.L,shin.R,spine,root").split(",") if b.strip()]

        def cap_of(bone):
            if bone.startswith("hand"):
                return arm_caps["hand"]
            if bone.startswith("forearm"):
                return arm_caps["forearm"]
            return arm_caps["upper"]

        # 外壳传递（--cloth-transfer）：衣服是一层壳，只挂在肩颈上，沿表面走会一路拿到手臂。
        # 但它贴着的那块身体归谁，它就应当归谁——袖口贴前臂、衣摆贴髋、前襟贴胸。
        if "--cloth-transfer" in sys.argv:
            import mathutils

            core = np.nonzero(near_d < float(o.get("core", 0.06)))[0]
            kd = mathutils.kdtree.KDTree(len(core))
            for k, vi in enumerate(core):
                kd.insert(mathutils.Vector(co[vi]), k)
            kd.balance()
            arm_idx = [names.index(b) for b in arm_bones if b in names]
            cand = np.nonzero(np.isin(label, arm_idx))[0]
            moved = 0
            for vi in cand:
                gi = int(label[vi])
                if D[gi, vi] <= cap_of(names[gi]):
                    continue
                p, k, d = kd.find(mathutils.Vector(co[vi]))
                label[vi] = near[core[k]]
                moved += 1
            print(f"  外壳传递 {moved} 顶点（按最近内层身体点归骨）")

        # 手臂外溢（默认关闭）：手臂骨占了自己「够不着」的顶点时，改判给腿/躯干。
        # 打开后会把大量衣料从手臂改判到 spine，spine 顶点会暴涨、四肢归零——
        # 指标会「变好」但那是因为东西都不动了，看指标前先核对每骨顶点数。
        leaks = 0
        if "--arm-spill" in sys.argv:
            for gi, name in enumerate(names):
                if name not in arm_bones or name not in segs:
                    continue
                over = (label == gi) & (D[gi] > cap_of(name))
                if not over.any():
                    continue
                cand = [names.index(b) for b in land_bones if b in names]
                if not cand:
                    continue
                pick = np.array(cand)[D[cand][:, over].argmin(0)]
                label[over] = pick
                leaks += int(over.sum())
        if leaks:
            print(f"  手臂外溢修正 {leaks} 顶点 → 腿/躯干")

        # 区域覆盖：给「靠几何分不出来的接触面」留一个人工档口。
        # JSON: [{"name":"右髋","box":[x0,y0,z0,x1,y1,z1]（米）,"from":["forearm.R","hand.R"],"to":"thigh.R"}]
        patches = o.get("patch")
        if patches:
            with open(patches, encoding="utf-8") as fh:
                plist = json.load(fh)
            for p in plist:
                x0, y0, z0, x1, y1, z1 = p["box"]
                inside = ((co[:, 0] >= x0) & (co[:, 0] <= x1) & (co[:, 1] >= y0) &
                          (co[:, 1] <= y1) & (co[:, 2] >= z0) & (co[:, 2] <= z1))
                src_bones = [names.index(b) for b in p["from"] if b in names]
                hit = inside & np.isin(label, src_bones)
                if not hit.any():
                    print(f"  区域 {p.get('name')} 未命中")
                    continue
                label[hit] = names.index(p["to"])
                print(f"  区域 {p.get('name')} 改判 {int(hit.sum())} 顶点 → {p['to']}")

        changed = label != dom
        print(f"  改判 {int(changed.sum())} 顶点 ({100.0 * changed.sum() / n:.2f}%)")
        moves = {}
        for gi, name in enumerate(names):
            c = int((dom[changed] == gi).sum())
            if c:
                moves[f"from:{name}"] = c
        for gi, name in enumerate(names):
            c = int((label[changed] == gi).sum())
            if c:
                moves[f"to:{name}"] = c
        print("  " + ", ".join(f"{k}={v}" for k, v in sorted(moves.items(), key=lambda kv: -kv[1])))

        geo_ok = int((dom[~changed]).sum())
        print(f"  原有归属里，测地线同意的顶点: {n - int(changed.sum())}")

        if not dry:
            vgs = {name: ob.vertex_groups[name] for name in names}
            smooth = int(o.get("smooth", 0))
            quant = float(o.get("quant", 0.05))
            if smooth:
                # 接缝过渡带：对「1.0 的硬标签场」做 N 次拉普拉斯平滑，再把权重按 --quant 量化写入。
                # 只让边界几个环宽变软（2 次 ≈ 2~3 环），不会把整个人抹成糖纸。
                K = len(names)
                W = np.zeros((n, K), dtype=np.float32)
                W[np.arange(n), label] = 1.0
                deg = np.bincount(dst, minlength=n).astype(np.float32)
                deg[deg == 0] = 1.0
                for _ in range(smooth):
                    acc = np.zeros((n, K), dtype=np.float32)
                    for b in range(K):
                        acc[:, b] = np.bincount(dst, weights=W[src, b].astype(np.float64), minlength=n)
                    W = 0.5 * W + 0.5 * (acc / deg[:, None])
                    W /= np.maximum(W.sum(1, keepdims=True), 1e-9)
                allv = list(range(n))
                for name in names:
                    vgs[name].remove(allv)
                levels = max(1, int(round(1.0 / quant)))
                Q = np.clip(np.round(W / quant).astype(np.int32), 0, levels)
                for b, name in enumerate(names):
                    col = Q[:, b]
                    for lv in range(1, levels + 1):
                        sel = np.nonzero(col == lv)[0]
                        if len(sel):
                            vgs[name].add(sel.tolist(), lv * quant, "REPLACE")
                nz = float((Q > 0).sum()) / n
                print(f"  平滑 {smooth} 次，量化 {quant:.2f}，平均每顶点 {nz:.2f} 根骨")
            else:
                for gi, name in enumerate(names):
                    sel = np.nonzero(label == gi)[0]
                    if not len(sel):
                        continue
                    for other in names:
                        if other != name:
                            vgs[other].remove(sel.tolist())
                    vgs[name].add(sel.tolist(), 1.0, "REPLACE")
            print("  权重已写入")

        # 形变自检：覆盖 PASS 不等于能动。转一根形变骨，读整件最大位移；
        # 位移为 0 说明顶点权重没落在参与求值的骨上，这份权重不能用来出判词。
        selftest = {}
        if "--selftest" in sys.argv and not dry:
            def _snap():
                bpy.context.view_layer.update()
                ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
                m2 = ev.to_mesh()
                arr = np.array([(ev.matrix_world @ v.co)[:] for v in m2.vertices])
                ev.to_mesh_clear()
                return arr

            base = _snap()
            for bname, ang in (("foot_ik.L", 0.04), ("foot_ik.R", 0.04)):
                pb = arm.pose.bones.get(bname)
                if pb is None:
                    continue
                # 形变骨被 IK/约束锁着，直接转它读数为 0；必须像 strain_scan 一样推 IK 目标。
                pb.matrix = mathutils.Matrix.Translation((0, 0, ang)) @ pb.matrix
                selftest[bname] = round(float(np.abs(_snap() - base).max()) * 1000, 2)
            _snap()
            bad = [k for k, v in selftest.items() if v < 1.0]
            print("  SELFTEST " + json.dumps(selftest, ensure_ascii=False)
                  + ("  FAIL " + ",".join(bad) if bad else "  OK"))

        report["meshes"].append({"mesh": ob.name, "verts": n, "seeds": int(len(seeds)),
                                 "unreached": int(unreached.sum()), "changed": int(changed.sum()),
                                 "moves": moves, "blend": do_blend, "dry": dry})

    if not dry and o.get("out"):
        for pb in arm.pose.bones:      # 存盘前清姿态，别把当前姿势写进文件（AGENTS 硬规矩）
            pb.matrix_basis.identity()
        bpy.ops.wm.save_as_mainfile(filepath=str(o["out"]))
        print(f"SAVED {o['out']}")
    if o.get("report"):
        with open(o["report"], "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)
        print(f"REPORT {o['report']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
