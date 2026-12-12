# -*- coding: utf-8 -*-
"""weight_slot_fix.py — 热区带权重平滑（「错骨小格」重分配）

    blender -b x.blend --python weight_slot_fix.py -- \
        --parts body,arm_R,arm_L --bones DEF-spine.002,DEF-spine.003,DEF-spine.004 \
        --degs -70,70 --radius 40 --iters 3 --alpha 1.0 --out y.blend [--json z.json]

依据 ADR §二十.42：
- 热边的成因是那 0.09–0.12 的一小格权重给了「解剖上无关的骨」（乳房/大腿/跨段脊柱），
  不是切缝本身；因此**带子要挂在热区**（到热边端点的图距离），不是挂在拆件切缝；
- 只在该带内做邻域平均（多次迭代把台阶摊到 ~40mm），带外一个顶点不动；
- 全列平均（不预设「只动 spine 列」）：arm_R 那格错骨是 `breast.R`，只在脊柱列里找会漏。

工具只改 **已存在的顶点组**；缺失的组不新建（避免给件凭空加骨）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os as _os, sys as _sys

import riglib
import json
import sys
from collections import deque
from pathlib import Path

import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from pose import pose_util    # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402
import measure_metrics as mm  # noqa: E402


main_arm = riglib.main_arm


def mesh_np(ob):
    me = ob.data
    mw = np.array(ob.matrix_world)
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
    e = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", e)
    return co, e.reshape(-1, 2)


def pose_mat(arm, names):
    AW = np.array(arm.matrix_world)
    out = {}
    for b in names:
        pb = arm.pose.bones.get(b)
        if pb is None:
            continue
        out[b] = AW @ np.array(pb.matrix) @ np.linalg.inv(np.array(pb.bone.matrix_local))
    return out


def ratios(ob, E, base, mats, groups):
    """当前姿势下每条边的拉伸比（LBS，逐骨矩阵），以及热边掩码。"""
    co = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices])
    d = np.zeros_like(co)
    wsum = np.zeros(len(co))
    for g in ob.vertex_groups:
        M = mats.get(g.name)
        if M is None:
            continue
        w = np.zeros(len(co))
        for v in ob.data.vertices:
            for ge in v.groups:
                if ge.group == g.index:
                    w[v.index] = ge.weight
        if not w.any():
            continue
        wsum += w
        p = co @ M[:3, :3].T + M[:3, 3]
        d += w[:, None] * (p - co)
    d /= np.where(wsum > 1e-9, wsum, 1.0)[:, None]    # Blender 的归一
    cur = co + d
    L1 = np.linalg.norm(cur[E[:, 0]] - cur[E[:, 1]], axis=1)
    return L1 / base, d


def hotband(co, E, seeds, cap):
    n = len(co)
    adj = [[] for _ in range(n)]
    for a, b in E:
        adj[a].append(b)
        adj[b].append(a)
    d = np.full(n, np.inf)
    dq = deque()
    for v in seeds:
        d[v] = 0.0
        dq.append(v)
    while dq:
        u = dq.popleft()
        if d[u] >= cap:
            continue
        for w in adj[u]:
            step = float(np.linalg.norm(co[u] - co[w]))
            if d[w] > d[u] + step:
                d[w] = d[u] + step
                dq.append(w)
    return d


def slot_pass(ob, E, dist, cap, alpha, iters, gnames, pin=0.0):
    """带内所有权重列做 iters 次邻域平均，直接写回顶点组。"""
    n = len(ob.data.vertices)
    G = len(gnames)
    gidx = {g.name: g.index for g in ob.vertex_groups if g.name in gnames}
    W = np.zeros((n, G))
    for v in ob.data.vertices:
        for ge in v.groups:
            gname = ob.vertex_groups[ge.group].name
            if gname in gidx:
                W[v.index, gnames.index(gname)] = ge.weight
    sel = dist <= cap
    # 带缘一圈钉住（Dirichlet）：平滑区与未动区之间不留新台阶；
    # 热区本身（≤10mm）不钉——热边常落在件边界上，钉住等于把缺陷保下来。
    upd = (dist <= cap - pin) | (dist <= 0.010)
    W2 = W.copy()
    for _ in range(int(iters)):
        nb = np.zeros_like(W2)
        cnt = np.zeros(n)
        for a, b in E:
            if upd[a]:
                nb[a] += W2[b]
                cnt[a] += 1
            if upd[b]:
                nb[b] += W2[a]
                cnt[b] += 1
        ok = cnt > 0
        W2[ok] = (1 - alpha) * W2[ok] + alpha * (nb[ok] / cnt[ok, None])
        s = W2.sum(1, keepdims=True)
        W2 = W2 / np.where(s > 1e-9, s, 1.0)
    # 写回：只写带内顶点，按组名索引落库
    changed = 0
    for v in ob.data.vertices:
        if not sel[v.index]:
            continue
        for j, gname in enumerate(gnames):
            gi = gidx[gname]
            vg = ob.vertex_groups[gname]
            nw = float(W2[v.index, j])
            ow = W[v.index, j]
            if abs(nw - ow) < 1e-4:
                continue
            if nw <= 1e-5:
                if ow > 0:
                    vg.remove([v.index])
            else:
                vg.add([v.index], nw, "REPLACE")
            changed += 1
    return int(sel.sum()), changed


def main():
    o = parse_kv_argv()
    parts = [p.strip() for p in str(o.get("parts", "body,arm_R,arm_L")).split(",") if p.strip()]
    bones = [b.strip() for b in str(o.get("bones", "DEF-spine.002,DEF-spine.003,DEF-spine.004")).split(",") if b.strip()]
    degs = [float(x) for x in str(o.get("degs", "-70,70")).split(",") if x.strip()]
    cap = float(o.get("radius", 40)) / 1000.0
    pin = float(o.get("pin", 8)) / 1000.0
    alpha = float(o.get("alpha", 1.0))
    iters = int(o.get("iters", 3))
    out = str(o.get("out", ""))
    if not out:
        print("需要 --out", file=sys.stderr)
        return 2
    arm = main_arm()
    if arm is None:
        print("SLOT 找不到骨架", file=sys.stderr)
        return 2
    gnames = [g.name for g in arm.data.bones if g.use_deform]

    report = {}
    for part in parts:
        ob = bpy.data.objects.get(part)
        if ob is None:
            print("SLOT 缺件 %s" % part, file=sys.stderr)
            continue
        co, E = mesh_np(ob)
        base = np.linalg.norm(co[E[:, 0]] - co[E[:, 1]], axis=1)
        keep = mm.keep_mask(base)
        E = E[keep]
        base = base[keep]
        seeds = []
        before = {}
        for bone in bones:
            pb = arm.pose.bones.get(bone)
            if pb is None:
                continue
            for deg in degs:
                pose_util.unmute_all()
                pose_util.mute(pb)
                pose_util.set_world(pb, "x", deg)
                bpy.context.view_layer.update()
                mats = pose_mat(arm, gnames)
                r, _d = ratios(ob, E, base, mats, gnames)
                hot = r > 2.5
                seeds.extend(np.unique(np.concatenate([E[hot, 0], E[hot, 1]])) if hot.any() else [])
                before["%s_%+d" % (bone, deg)] = {
                    "p999": round(float(np.quantile(r, mm.P999_Q)), 3),
                    "max": round(float(r.max()), 3), "hot": int(hot.sum())}
        pose_util.unmute_all()
        if not seeds:
            report[part] = {"before": before, "note": "无热边，跳过"}
            print("SLOT %s 无热边（%s）→ 跳过" % (part, ",".join(before)))
            continue
        dist = hotband(co, E, np.unique(seeds), cap)
        nsel, changed = slot_pass(ob, E, dist, cap, alpha, iters, gnames, pin=pin)
        # 复测（同样的骨/角）
        after = {}
        for bone in bones:
            pb = arm.pose.bones.get(bone)
            if pb is None:
                continue
            for deg in degs:
                pose_util.unmute_all()
                pose_util.mute(pb)
                pose_util.set_world(pb, "x", deg)
                bpy.context.view_layer.update()
                mats = pose_mat(arm, gnames)
                r, _d = ratios(ob, E, base, mats, gnames)
                after["%s_%+d" % (bone, deg)] = {
                    "p999": round(float(np.quantile(r, mm.P999_Q)), 3),
                    "max": round(float(r.max()), 3), "hot": int((r > 2.5).sum())}
        pose_util.unmute_all()
        report[part] = {"band_verts": nsel, "weight_writes": changed,
                        "radius_mm": cap * 1000, "pin_mm": pin * 1000,
                        "iters": iters, "alpha": alpha,
                        "before": before, "after": after}
        print("SLOT %s 带内 %d 顶点，权重写入 %d 次（R%.0fmm ×%d）"
              % (part, nsel, changed, cap * 1000, iters))
        for k in before:
            print("  %-18s p99.9 %5.2f → %5.2f｜max %5.2f → %5.2f｜热边 %d → %d"
                  % (k, before[k]["p999"], after[k]["p999"], before[k]["max"],
                     after[k]["max"], before[k]["hot"], after[k]["hot"]))

    js = o.get("json")
    if js:
        Path(str(js)).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(out).resolve()))
    print("SLOT 已保存 %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
