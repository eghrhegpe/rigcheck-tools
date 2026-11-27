"""island_motion_bind.py — 孤岛归属用「接缝处运动最小」定，不用距离

    blender -b asset.blend -P island_motion_bind.py -- --dry-run
    blender -b asset.blend -P island_motion_bind.py -- --out x-v2.blend [--step 5]

为什么不用距离：丛雨那两块发束离所有骨都 0.25~0.35m，离头皮和离袖子几乎一样近，
几何上没有答案。但它们内部绑哪根骨都不会自撕——撕裂只发生在它与身体的接缝。
所以判据换成运动学：对每个候选骨，把孤岛绑上去，量接缝处顶点在本资产自带动作里的位移，
与接缝另一侧身体的实际形变位置取差，取差最小的那根。谁跟身体的走向最贴，就归谁。
"""
import json
import sys

import bpy
import numpy as np


def opts():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    kv = {}
    i = 0
    while i < len(a):
        k = a[i].lstrip("-")
        if i + 1 < len(a) and not a[i + 1].startswith("--"):
            kv[k] = a[i + 1]
            i += 2
        else:
            kv[k] = True
            i += 1
    return kv


def mesh_children(arm):
    return [ob for ob in bpy.data.objects if ob.type == "MESH"
            and any(m.type == "ARMATURE" and getattr(m, "object", None) == arm for m in ob.modifiers)]


def main():
    o = opts()
    dry = "--dry-run" in sys.argv
    step = int(o.get("step", 5))

    arm = next((a for a in bpy.data.objects if a.type == "ARMATURE" and mesh_children(a)), None)
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    print(f"ARMATURE {arm.name} matrix_world_identity={np.allclose(np.array(arm.matrix_world), np.eye(4))}")

    bones = [b.name for b in arm.data.bones if b.use_deform]
    gidx = {b: i for i, b in enumerate(bones)}

    # 动作帧表
    acts = list(bpy.data.actions)
    plan = []
    for act in acts:
        f0, f1 = (int(act.frame_range[0]), int(act.frame_range[1]))
        plan.append((act, list(range(f0, f1 + 1, step))))
    print("ACTIONS " + ", ".join(f"{a.name}[{len(fr)}f]" for a, fr in plan))

    # 采样每帧的骨变换（armature 空间）
    deltas = []          # list over (action,frame) of dict bone -> 4x4
    for act, frames in plan:
        arm.animation_data_create()
        arm.animation_data.action = act
        slots = list(getattr(act, "slots", []) or [])
        want = f"OB{arm.name}"
        tgt = next((s for s in slots if getattr(s, "identifier", "") == want), None)
        if tgt is None and len(slots) == 1 and getattr(slots[0], "target_id", None) in (None, arm):
            tgt = slots[0]
        if slots:
            arm.animation_data.action_slot = tgt
        for f in frames:
            bpy.context.scene.frame_set(f)
            bpy.context.view_layer.update()
            d = {}
            for pb in arm.pose.bones:
                if pb.name in gidx:
                    d[pb.name] = np.array(pb.matrix) @ np.linalg.inv(
                        np.array(arm.data.bones[pb.name].matrix_local))
            deltas.append(d)
    arm.animation_data.action = None
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()

    report = {"step": step, "islands": []}
    for ob in mesh_children(arm):
        me = ob.data
        n = len(me.vertices)
        co = np.empty(n * 3)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        ed = np.empty(len(me.edges) * 2, dtype=np.int32)
        me.edges.foreach_get("vertices", ed)
        ed = ed.reshape(-1, 2)
        names = [g.name for g in ob.vertex_groups]

        parent = list(range(n))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for a, b in ed:
            ra, rb = find(int(a)), find(int(b))
            if ra != rb:
                parent[rb] = ra
        roots = np.array([find(i) for i in range(n)], dtype=np.int64)
        uniq, inv, cnt = np.unique(roots, return_inverse=True, return_counts=True)
        body_id = int(cnt.argmax())
        print(f"\nMESH {ob.name} verts={n} comps={len(uniq)} body={int(cnt[body_id])}")

        # 每个顶点的 (gidx, weight)
        wts = []
        for v in me.vertices:
            wts.append([(names[g.group], g.weight) for g in v.groups if g.weight > 0])
        H = np.hstack([co, np.ones((n, 1))])

        def skin(vi, d):
            p = np.zeros(3)
            for name, w in wts[vi]:
                if name in d:
                    p += w * (d[name] @ H[vi])[:3]
            return p

        for ci in range(len(uniq)):
            if ci == body_id:
                continue
            idx = np.nonzero(inv == ci)[0]
            if len(idx) < 100:
                continue
            inset = np.zeros(n, dtype=bool)
            inset[idx] = True
            # 接缝是「空间上贴着」而不是「共享边」：孤岛本来就是独立连通块，没有共享边。
            # 取孤岛里离身体最近的那批顶点（< --seam-tol），与它最近的身体顶点配对。
            import mathutils

            body = np.nonzero(inv == body_id)[0]
            kd = mathutils.kdtree.KDTree(len(body))
            for k, vi in enumerate(body):
                kd.insert(mathutils.Vector(co[vi]), k)
            kd.balance()
            seam_tol = float(o.get("seam-tol", 0.015))
            # 垂挂件只在「挂点」受约束，下面是自由的。所以判据只看挂点：孤岛最高那一截。
            # 整片取平均的话，飘带贴着袖子的中段会把结论拉向手臂。
            frac = float(o.get("anchor-frac", 0.15))
            z = co[idx, 2]
            zcut = z.max() - (z.max() - z.min()) * frac
            anchor = set(idx[z >= zcut].tolist())
            pairs = []
            for vi in idx:
                if int(vi) not in anchor:
                    continue
                p, k, d = kd.find(mathutils.Vector(co[vi]))
                if d is not None and d < seam_tol:
                    pairs.append((int(vi), int(body[k])))
            if len(pairs) < 20:
                # 挂点贴不到就放宽：在挂点那一截里取最近的 100 个
                near_all = []
                for vi in idx:
                    if int(vi) not in anchor:
                        continue
                    p, k, d = kd.find(mathutils.Vector(co[vi]))
                    near_all.append((d, int(vi), int(body[k])))
                near_all.sort()
                pairs = [(vi, bj) for _, vi, bj in near_all[:100]]
            if not pairs:
                print(f"  孤岛 n={len(idx)} 接缝为空，跳过")
                continue
            bi = np.array([p[0] for p in pairs])
            bj = np.array([p[1] for p in pairs])

            scores = {}
            for bname in bones:
                errs = []
                for d in deltas:
                    if bname not in d:
                        continue
                    T = d[bname]
                    for i, j in zip(bi, bj):
                        # 比「位移差」，不是比绝对位置：两点本来就不在一处，
                        # 比位置等于在量它们之间的间距，谁都不会赢。
                        dx = (T @ H[i])[:3] - co[i]
                        dy = skin(j, d) - co[j]
                        errs.append(float(np.linalg.norm(dx - dy)))
                # 用 p95 而不是平均：撕裂是「最坏那几条边」决定的，平均值会把一条大裂缝摊平。
                scores[bname] = float(np.percentile(errs, 95)) if errs else 1e9
            best = min(scores.items(), key=lambda kv: kv[1])
            top = sorted(scores.items(), key=lambda kv: kv[1])[:5]
            print(f"  孤岛 n={len(idx)} 接缝 {len(bi)} 点，最小位移误差:")
            for bname, e in top:
                print(f"      {bname:<14} {e * 1000:8.2f} mm")
            print(f"    → {best[0]}")
            report["islands"].append({"verts": int(len(idx)), "seam_pairs": int(len(bi)),
                                      "bone": best[0], "err_mm": round(best[1] * 1000, 2),
                                      "top": [[b, round(e * 1000, 2)] for b, e in top]})

            if not dry:
                vg = ob.vertex_groups.get(best[0])
                lst = idx.tolist()
                for other in names:
                    if other != best[0]:
                        ob.vertex_groups[other].remove(lst)
                vg.add(lst, 1.0, "REPLACE")

        # 区域档口：孤岛之外、但明显属于同一类挂件的「焊在身上的那部分」。
        # 判据仍用「主导骨离该骨太远」——离手骨 300mm 的顶点不可能是手。
        patches = o.get("patch")
        if patches:
            with open(patches, encoding="utf-8") as fh:
                plist = json.load(fh)
            for p in plist:
                x0, y0, z0, x1, y1, z1 = p["box"]
                inside = ((co[:, 0] >= x0) & (co[:, 0] <= x1) & (co[:, 1] >= y0) &
                          (co[:, 1] <= y1) & (co[:, 2] >= z0) & (co[:, 2] <= z1))
                hit = np.zeros(n, dtype=bool)
                for bname in p["from"]:
                    if bname not in names:
                        continue
                    gi = names.index(bname)
                    b = arm.data.bones.get(bname)
                    h = np.array(b.head_local)
                    t = np.array(b.tail_local)
                    dv = t - h
                    L2 = float(dv @ dv) or 1e-9
                    pr = co - h
                    u = np.clip((pr @ dv) / L2, 0.0, 1.0)
                    dd = np.linalg.norm(pr - u[:, None] * dv, axis=1)
                    dom = np.full(n, -1, dtype=np.int32)
                    for v in me.vertices:
                        bestg, bw = -1, 0.0
                        for g in v.groups:
                            if g.weight > bw:
                                bestg, bw = g.group, g.weight
                        dom[v.index] = bestg
                    hit |= (dom == gi) & (dd > float(p.get("min-dist", 0.12)))
                hit &= inside
                if not hit.any():
                    print(f"  区域 {p.get('name')} 未命中")
                    continue
                lst = np.nonzero(hit)[0].tolist()
                vgt = ob.vertex_groups.get(p["to"]) or ob.vertex_groups.new(name=p["to"])
                for other in names:
                    if other != p["to"]:
                        ob.vertex_groups[other].remove(lst)
                vgt.add(lst, 1.0, "REPLACE")
                print(f"  区域 {p.get('name')} 改判 {len(lst)} 顶点 → {p['to']}")

    if not dry and o.get("out"):
        for pb in arm.pose.bones:
            pb.matrix_basis.identity()
        # 存盘前给动作加 fake user：探针绑过动作又清掉引用后，Blender 会在保存时
        # 把这些「0 用户」的动作当孤儿数据丢掉——上一次就这么把 Idle 弄丢了。
        for act in bpy.data.actions:
            act.use_fake_user = True
        bpy.ops.wm.save_as_mainfile(filepath=str(o["out"]))
        print(f"SAVED {o['out']} actions={[a.name for a in bpy.data.actions]}")
    if o.get("report"):
        with open(o["report"], "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)
        print(f"REPORT {o['report']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
