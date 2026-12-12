"""part_retarget.py — 把「被外链骨吃掉」的权重收回到指定骨链（需 Blender 无头运行）

    blender -b --factory-startup <blend> -P part_retarget.py -- \
        --parts tripo_part_0 --from '^(L|R)_(Clavicle|Upperarm|Forearm|Hand)' \
        --to Head,Neck [--power 3] [--top 2] [--save out.blend] [--report r.json] [--dry-run]

为什么需要（2026-12-11 莲实测）：Tripo 的自动权重把头发件 8661 顶点里的 74.5% 接到了四肢骨
（R_UpperarmTwist01 41.2%、L_UpperarmTwist01 15.0%，右侧显著多于左侧），抬右臂时整束头发
跟着飞。这不是「歪一点」，是整件归属错。

**不要用「删掉外链权重再归一」**（v1 实测更差：over_long 3816 → 3685 但头发件 935 → 1506）。
删权重会让没有其它骨可依的顶点落到 `neutral_bone`，端面直接撕开。正解是**把质量改派**：
外链那部分权重按到目标骨链的距离场重新分配，总量守恒（v2 实测头发件归零）。

距离场口径照抄 `weight_arm.py`（§二十.163）：w ∝ 1/(d+eps)^power，只保留 top-k 再归一。
两处刻意不同：① 这里守恒的是「被收走的质心」而不是整份权重——原有正确权重不动；
② 不做 radius 截断，最近骨就是兜底，避免制造零权重顶点（v1 的坑）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os as _os, sys as _sys
from core import cli
import json
import os
import re
import sys

import bpy
import numpy as np

from rigcheck_util import filter_targets  # noqa: E402

A = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


arg = cli.opt_in(A)


PARTS = [x.strip() for x in (arg("--parts") or "").split(",") if x.strip()]
FROM = arg("--from")
TO = [x.strip() for x in (arg("--to") or "").split(",") if x.strip()]
POWER = float(arg("--power", 3.0))
TOPK = int(arg("--top", 2))
EPS = float(arg("--eps", 1e-4))
SAVE = arg("--save")
REPORT = arg("--report")
DRY = "--dry-run" in A


def seg_dist(p, a, b):
    """点到线段的距离（numpy 向量化，p 为 (n,3)）。"""
    ab = b - a
    L2 = float(ab @ ab)
    if L2 < 1e-12:
        return np.linalg.norm(p - a, axis=1)
    t = np.clip(((p - a) @ ab) / L2, 0.0, 1.0)
    return np.linalg.norm(p - (a + t[:, None] * ab), axis=1)


def main():
    if not PARTS or not FROM or not TO:
        print("用法：-- --parts A,B --from <正则> --to 骨1,骨2 [--power 3] [--top 2] "
              "[--save out.blend] [--report r.json] [--dry-run]", file=sys.stderr)
        return 2
    pat = re.compile(FROM)
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]

    def n_mesh(a):
        return sum(1 for m in bpy.data.objects
                   if m.type == "MESH" and m.find_armature() == a)
    arm = max(arms, key=n_mesh) if arms else None
    if arm is None:
        print("NO_ARMATURE")
        return 2
    M_arm = arm.matrix_world
    TO_OK, TO_DROPPED = filter_targets(TO, allow_twist="--allow-twist" in A)
    if TO_DROPPED:
        print("DROP_TWIST_TARGETS %s（扭骨不许当改派目标：绕轴转时会把改派上去的顶点甩开）"
              % ",".join(TO_DROPPED), file=sys.stderr)
    if not TO_OK:
        print("NO_TARGET 剔除扭骨后没有可用目标；确需挂扭骨请加 --allow-twist", file=sys.stderr)
        return 2
    bones = {}
    for bn in TO_OK:
        b = arm.data.bones.get(bn)
        if b is None:
            print("NO_BONE %s" % bn, file=sys.stderr)
            return 2
        bones[bn] = (np.array(M_arm @ b.head_local), np.array(M_arm @ b.tail_local))

    rep = {"parts": {}, "from": FROM, "to": TO_OK, "dropped_twist": TO_DROPPED, "power": POWER, "top": TOPK,
           "dry_run": DRY, "armature": arm.name}
    total_moved = 0.0
    for name in PARTS:
        ob = bpy.data.objects.get(name)
        if ob is None or ob.type != "MESH":
            print("NO_PART %s" % name, file=sys.stderr)
            continue
        gname = {g.index: g.name for g in ob.vertex_groups}
        gidx = {g.name: g.index for g in ob.vertex_groups}
        missing = [b for b in TO if b not in gidx]
        if missing and not DRY:
            for b in missing:
                ob.vertex_groups.new(name=b)
            gname = {g.index: g.name for g in ob.vertex_groups}
            gidx = {g.name: g.index for g in ob.vertex_groups}
        M = ob.matrix_world
        P = np.array([tuple(M @ v.co) for v in ob.data.vertices], dtype=np.float64)
        # 目标骨链的距离场（一次算完，逐顶点取 top-k）
        D = np.stack([seg_dist(P, a, b) for a, b in bones.values()], axis=1)
        names = list(bones.keys())
        order = np.argsort(D, axis=1)[:, :max(1, TOPK)]
        alloc = np.zeros_like(D)
        for i in range(len(P)):
            sel = order[i]
            w = 1.0 / np.power(D[i, sel] + EPS, POWER)
            alloc[i, sel] = w / w.sum()

        moved_verts = 0
        moved_mass = 0.0
        lost = 0
        for vi, v in enumerate(ob.data.vertices):
            ws = {gname.get(ge.group): ge.weight for ge in v.groups if gname.get(ge.group)}
            foreign = {b: w for b, w in ws.items() if pat.search(b)}
            if not foreign:
                continue
            m = sum(foreign.values())
            if m <= 1e-6:
                continue
            keep = {b: w for b, w in ws.items() if not pat.search(b)}
            if not keep:
                lost += 1                     # 全靠外链骨：改派后仍由目标骨全额接管，不留空
            new = {b: w * (1.0 - m) for b, w in keep.items()}
            for j, bn in enumerate(names):
                if alloc[vi, j] > 0:
                    new[bn] = new.get(bn, 0.0) + m * float(alloc[vi, j])
            s = sum(new.values())
            if s <= 1e-9:
                continue
            for b, w in new.items():
                w = w / s
                if w < 1e-5:
                    continue
                if DRY:
                    continue
                if b in gidx:
                    ob.vertex_groups[b].add([vi], w, "REPLACE")
            if not DRY:
                for b in ws:
                    if b not in new and b in gidx:
                        ob.vertex_groups[b].remove([vi])
            moved_verts += 1
            moved_mass += m
        total_moved += moved_mass
        rep["parts"][name] = {"verts": len(ob.data.vertices),
                              "retargeted_verts": moved_verts,
                              "moved_mass": round(moved_mass, 1),
                              "had_no_keep": lost}
        print("RETARGET %-16s 改派 %5d/%5d 顶点  质量 %8.1f  原无保留骨 %d"
              % (name, moved_verts, len(ob.data.vertices), moved_mass, lost))

    rep["moved_mass_total"] = round(total_moved, 1)
    if REPORT and not DRY:
        with open(REPORT, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print("REPORT %s" % REPORT)
    if SAVE and not DRY:
        bpy.ops.wm.save_as_mainfile(filepath=SAVE)
        print("SAVED %s" % SAVE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
