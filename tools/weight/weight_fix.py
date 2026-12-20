"""weight_fix.py — 定点修硬分段绑定的交界权重（P1，需 Blender 无头运行）

    blender -b "asset.blend" --python tools/weight/weight_fix.py -- --out "asset-v2.blend" [--alpha 0.4] [--report out.json]

病根（丛雨 2026-11-27 实测）：硬分段绑定，95% 顶点单骨 100%，几乎没有过渡权重。
worst_edges 钉死了典型爆点——hand.R 绕 Y 转 15°，最坏边是
  hand.R(1.00) ↔ thigh.R(1.00)  d=156mm  mid=(-0.105,+0.308,-0.296)
即右手垂在右大腿侧、手指贴腿的位置：手/腿交界顶点被生硬切成两半、各 100%，
手骨一转交界边就被拉爆。misbind 74.88% 顶点超容差也是硬分段的普遍特征，不是都错。

正解：给 ARM↔LEG 交界顶点掺一点对面区域的骨权重，建过渡带（LBS 平滑过渡）。
不是简单改判给 head/spine——那是 README P1 的过于简化的初版想法。

安全边界：
  - 只动 ARM↔LEG 交界顶点（含左右成对），不碰 torso/head/hips，限制爆炸半径；
  - 默认不改原件：--out 给了才写 -v2 副本，不给就只跑诊断打印统计；
  - 改完必须用 probe_deform.py --poses 出前后对比，由探针当裁判，不靠手感。
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime

import bpy
import numpy as np

import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from riglib import pick_armature, mesh_children, clear_pose  # noqa: E402
from rigcheck_util import argv_after_ddash  # noqa: E402
from tools.weight import weight_report as WR    # noqa: E402


def region_of(name: str) -> str:
    n = name.lower()
    if any(k in n for k in ("upper_arm", "upperarm", "forearm", "hand")):
        return "ARM"
    if any(k in n for k in ("thigh", "shin", "calf", "foot", "toe", "leg")):
        return "LEG"
    if any(k in n for k in ("head", "neck", "hair")):
        return "HEAD"
    return "TORSO"


# 要修的冲突区域对。丛雨实测两个主犯：
#   ARM<->LEG  —— 手贴腿（hand.R↔thigh.R 156mm，丛雨最典型的错绑）
#   TORSO<->LEG —— 髋部腰腿（spine↔thigh.R 459mm，步行爆点，v2 漏了这对导致步行没动）
# 注意不含 TORSO<->ARM（肩部）：肩是正常连接、有衣袖覆盖，掺过渡反而让抬臂变糊，先不碰。
CONFLICT_PAIRS = {
    frozenset(("ARM", "LEG")),
    frozenset(("TORSO", "LEG")),
}


def build_weights(me, bone_cols, group_bone):
    """读出 W (N x B)，bone_cols = {顶点组index: 骨列}。返回稠密 float32 矩阵。"""
    N = len(me.vertices)
    B = len(bone_cols)
    W = np.zeros((N, B), dtype=np.float32)
    # 顶点组 index -> 骨列（只保留对应形变骨的组）
    g2c = {gi: bone_cols[gi] for gi in bone_cols}
    for v in me.vertices:
        vi = v.index
        for g in v.groups:
            c = g2c.get(g.group)
            if c is not None:
                W[vi, c] = g.weight
    return W


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="输出 -v2 blend；不给就只诊断")
    ap.add_argument("--alpha", type=float, default=0.4,
                    help="交界顶点掺给对面区域的权重比例（0~1）")
    ap.add_argument("--pairs", default="ARM-LEG,TORSO-LEG",
                    help="要建过渡带的区域对，逗号分隔（ARM-LEG / TORSO-LEG / TORSO-ARM）")
    ap.add_argument("--report", help="诊断 JSON 输出路径")
    args = ap.parse_args(argv_after_ddash())
    pairs = set()
    for tok in str(args.pairs).split(","):
        tok = tok.strip().upper()
        if not tok:
            continue
        a, _, b = tok.partition("-")
        pairs.add(frozenset((a, b)))
    if not pairs:
        pairs = set(CONFLICT_PAIRS)
    print("PAIRS " + str(sorted("-".join(sorted(pp)) for pp in pairs)))

    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    meshes = mesh_children(arm)
    ob = meshes[0]
    me = ob.data  # 丛雨是单网格

    deform = [b for b in arm.data.bones if b.use_deform]
    bone_names = [b.name for b in deform]
    name2col = {n: i for i, n in enumerate(bone_names)}
    # Blender 5.x：顶点组在 Object 上（me.vertex_groups 已移除）
    # 顶点组 index -> 骨列（组名 == 骨名才映射）
    bone_cols = {}
    for vg in ob.vertex_groups:
        if vg.name in name2col:
            bone_cols[vg.index] = name2col[vg.name]
    mapped_names = {me.vertex_groups[gi].name for gi in []}  # 占位，避免误用 me
    have = {vg.name for vg in ob.vertex_groups}
    missing = [b for b in bone_names if b not in have]
    if missing:
        print(f"WARN 无对应顶点组的形变骨: {missing}")

    N, B = len(me.vertices), len(bone_names)
    print(f"MESH {me.name} verts={N} deform_bones={B} mapped_groups={len(bone_cols)}")

    # 读权重：逐顶点遍历 groups（Blender 5.x 唯一稳定方式，顶点组数据在 me.vertices[i].groups）
    W = np.zeros((N, B), dtype=np.float32)
    for vi, v in enumerate(me.vertices):
        for g in v.groups:
            c = bone_cols.get(g.group)
            if c is not None:
                W[vi, c] = g.weight
    rowsum = W.sum(axis=1)
    dominant = W.argmax(axis=1)
    dom_region = np.array([region_of(bone_names[c]) for c in range(B)])
    v_region = dom_region[dominant]

    # 邻接：边表 -> 邻居列表
    co = np.empty(N * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    ed = np.empty(len(me.edges) * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", ed)
    ed = ed.reshape(-1, 2)
    ea, eb = ed[:, 0], ed[:, 1]

    # 冲突边：两端主导骨区域不同且属于 CONFLICT_PAIRS
    ra, rb = v_region[ea], v_region[eb]
    is_conflict = np.array([frozenset((x, y)) in pairs for x, y in zip(ra, rb)])
    ce_a, ce_b = ea[is_conflict], eb[is_conflict]
    conflict_verts = np.unique(np.concatenate([ce_a, ce_b]))
    print(f"CONFLICT_EDGES(ARM<->LEG) {is_conflict.sum()}   conflict_verts {len(conflict_verts)}")
    if len(conflict_verts) == 0:
        print("NOTHING_TO_FIX")
        # 报告是证据，不是副作用：无事可修也要落盘，否则下游只能判 UNKNOWN
        if args.report:
            WR.write(args.report, WR.payload(
                mesh=me.name, verts=N, deform_bones=B,
                pairs=["-".join(sorted(pp)) for pp in pairs],
                conflict_edges=int(is_conflict.sum()), conflict_verts=0,
                alpha=args.alpha, nothing_to_fix=True))
            print(f"report → {args.report}")
        return 0

    # 邻居的 (顶点, 骨, 区域) 稀疏累加：把每条边的两端骨信息撒到对面
    # cross[v] = 该顶点的不同区域邻居按主导骨累加的权重
    cross = np.zeros((N, B), dtype=np.float32)
    # 对每条冲突边 a-b：a 接收 b 的主导骨，b 接收 a 的主导骨
    dom_a = dominant[ce_a]
    dom_b = dominant[ce_b]
    np.add.at(cross, ce_a, np.eye(B, dtype=np.float32)[dom_b])
    np.add.at(cross, ce_b, np.eye(B, dtype=np.float32)[dom_a])
    # 只看自己区域内邻居来归一化（分母=该顶点的冲突邻居数）
    cross_norm = cross.sum(axis=1, keepdims=True)
    cross_norm[cross_norm == 0] = 1.0
    cross /= cross_norm

    # 新权重：交界顶点 = (1-α)*原 + α*对面主导骨分布，再归一化
    alpha = args.alpha
    Wn = W.copy()
    idx = conflict_verts
    Wn[idx] = (1.0 - alpha) * W[idx] + alpha * cross[idx]
    s = Wn[idx].sum(axis=1, keepdims=True)
    s[s == 0] = 1.0
    Wn[idx] /= s

    changed = np.abs(Wn[idx] - W[idx]).sum(axis=1) > 1e-4
    print(f"MODIFIED_VERTS {int(changed.sum())} / {len(idx)}   alpha={alpha}")

    if args.report:
        # 按主导骨统计改了哪些骨的顶点
        by_bone = {}
        for c in np.unique(dominant[idx]):
            sel = idx[(dominant[idx] == c) & changed]
            by_bone[bone_names[c]] = int(len(sel))
        WR.write(args.report, WR.payload(
            mesh=me.name, verts=N, deform_bones=B,
            pairs=["-".join(sorted(pp)) for pp in pairs],
            conflict_edges=int(is_conflict.sum()),
            conflict_verts=int(len(conflict_verts)),
            alpha=alpha, modified_verts=int(changed.sum()), by_bone=by_bone))
        print(f"report → {args.report}")

    if not args.out:
        print("DRY_RUN（未给 --out，未写文件）")
        return 0

    # 写回：直接设置每个 g.weight（丛雨每个顶点都挂着全部 17 组，不用 add/remove，
    # 绕开 Blender 5.2 行为怪异的 vg.add）。group 元素 g.group=顶点组 index。
    mod = idx[changed]
    modset = set(mod.tolist())
    for vi in mod.tolist():
        for g in me.vertices[vi].groups:
            c = bone_cols.get(g.group)
            if c is not None:
                g.weight = float(Wn[vi, c])

    # keep_mode：本脚本只刷权重、从不写 rotation_euler，没必要把骨架的 rotation_mode 改成 XYZ
    # 再随 save_as_mainfile 存进交付件（QUATERNION 骨被改成欧拉后，照 rotation_quaternion 打的键全死，
    # 见 fix_anim_modes.py 的案发记录）。
    clear_pose(arm, keep_mode=True)
    bpy.ops.wm.save_as_mainfile(filepath=bpy.path.abspath(args.out), copy=True)
    print(f"SAVED → {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
