"""裁到每顶点 ≤N 个权重（默认 4）：实时端只解析 4 个，离线必须先按同一规则裁（2026-12-10 四十一轮）

用法: ... -- <in.blend> <out.blend> [--max 4] [--floor 1e-4] [--no-verify]
      默认裁完就在同一进程里跑 bind_gate（裁权后必须重验变形）；--no-verify 才跳过。

为什么：`weight_influence_audit` 在 `rinze_u4` 上量到 **3,991 顶点超过 4 个影响**（最多 7 个，
`skin_肌_08` 495 个、`cloth_top_Gis_01` 2,479 个）。Blender 里 8 权重全用，导出到只读 4 权重的
运行时会被实现各自裁断——"离线绿、运行态不一致"正是这么来的。裁在离线，判词就要面对同一组数。

口径：保 top-N（按权重），其余丢弃后重新归一化（和为 1）。裁完必须重跑抬臂/前抬/跨件——
裁重了形变会掉，裁轻了等于没裁。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys, os

import bpy

from weight_ops import objects_by_prefix, vertex_weights, apply_weights, bone_names  # noqa: E402


def _ancestors(arm):
    """骨名 → 祖先骨名列表（近→远）。裁权重时把被丢的份并给**最近的保留祖先**，
    比"并给最大权重骨"更接近原形变（第五十三轮实测：dom 并法能把 24.5mm 压到多少，见文档）。"""
    out = {}
    for b in arm.data.bones:
        chain, cur = [], b.parent
        while cur is not None:
            chain.append(cur.name)
            cur = cur.parent
        out[b.name] = chain
    return out


def _rest_rot(arm):
    """骨名 → 静止姿态的旋转四元数（世界）。用于"并给姿态最接近的保留骨"。"""
    return {b.name: (arm.matrix_world @ b.matrix_local).to_quaternion() for b in arm.data.bones}


def main(argv):
    src, out = argv[0], argv[1]
    o = {"max": 4, "floor": 1e-4, "merge": "renorm", "verify": True}
    i = 2
    while i < len(argv):
        if argv[i] == "--max":
            o["max"] = int(argv[i + 1])
            i += 2
            continue
        if argv[i] == "--floor":
            o["floor"] = float(argv[i + 1])
            i += 2
            continue
        if argv[i] == "--merge":
            o["merge"] = argv[i + 1]
            i += 2
            continue
        if argv[i] == "--no-verify":
            o["verify"] = False
            i += 1
            continue
        i += 1
    bpy.ops.wm.open_mainfile(filepath=src)
    arms = [x for x in bpy.data.objects if x.type == 'ARMATURE']
    main_arm = max(arms, key=lambda a: len(a.data.bones)) if arms else None
    bones = bone_names(main_arm)          # 只有骨才算影响数（mmd_edge_scale 这类元数据组不算）
    anc = _ancestors(main_arm) if main_arm else {}
    restq = _rest_rot(main_arm) if main_arm else {}
    parts = objects_by_prefix(bpy.data.objects, [''], 'weight_prune4:全部网格')
    tot = 0
    drops = []
    for p in parts:
        W = vertex_weights(p)
        n = 0
        for i2, w in enumerate(W):
            live = {b: v for b, v in w.items() if v > o["floor"] and b in bones}
            rest = {b: v for b, v in w.items() if b not in bones}     # 非骨组原样保留，不参与裁剪
            if len(live) <= o["max"]:
                continue
            keep = dict(sorted(live.items(), key=lambda kv: -kv[1])[:o["max"]])
            drop = {b: v for b, v in live.items() if b not in keep}
            drops.append(sum(drop.values()))     # 被丢弃的质量占比：形变误差的上界来源
            if o["merge"] != "renorm":
                for b, v in drop.items():
                    tgt = None
                    if o["merge"] == "parent":
                        tgt = next((a for a in anc.get(b, []) if a in keep), None)
                    elif o["merge"] == "nearest" and b in restq:
                        # 并给**静止朝向最接近**的保留骨：MMD 的捩/辅助骨与主骨几乎同向，
                        # 这样合并比并给祖先更接近原形变。
                        tgt = min(keep, key=lambda k: restq[k].rotation_difference(restq[b]).angle
                                  if k in restq else 9.9)
                    if tgt is None:
                        tgt = max(keep, key=lambda k: keep[k])
                    keep[tgt] += v
            s = sum(keep.values()) or 1.0
            W[i2] = dict({b: v / s for b, v in keep.items()}, **rest)
            n += 1
        if n:
            apply_weights(p, W)
            tot += n
            print("WP4 %-22s pruned=%d" % (p.name, n))
    print("WP4 total pruned=%d max=%d merge=%s" % (tot, o["max"], o["merge"]))
    if drops:
        import numpy as _np
        a = _np.array(drops)
        print("WP4 drop_mass p50=%.4f p95=%.4f p99=%.4f max=%.4f gt5%%=%d/%d"
              % (_np.percentile(a, 50), _np.percentile(a, 95), _np.percentile(a, 99),
                 a.max(), int((a > 0.05).sum()), len(a)))
    bpy.ops.wm.save_as_mainfile(filepath=out)
    print("WP4 saved")
    if not o["verify"]:
        print("WP4 verify SKIP（--no-verify 显式关闭：本次不保证裁权后形变仍合格）")
        return 0
    # 裁权后必须重验变形（2026-12-17 蕾娜实测：4,759 顶点超四骨，裁完数值全合规，
    # 上臂 45° 最大拉伸反从 3.65× 恶化到 9.51×，>2× 的边 12→41 条）。
    # 这里默认在同一进程里跑 bind_gate，不再靠人记得另起一轮。
    try:
        from bind import bind_gate
        grc = int(bind_gate.main([]))
    except SystemExit as e:                      # 闸门内部 sys.exit 也按 rc 收
        grc = int(e.code or 0)
    except Exception as e:                       # 验不了 = 不能当成验过
        print(f"WP4 verify ERROR {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print(f"WP4 verify bind_gate rc={grc}（0=通过；非 0=裁权后形变未过，见上方 GATE 判词）")
    return 0 if grc == 0 else (2 if grc == 2 else 1)   # 2=没验成，不许并进 1 当"验过但差"


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:]))
