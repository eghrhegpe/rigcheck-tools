"""批28：跨侧串权——不是"权重有没有超 0.30"，是"对侧骨一动，这边跟着走多远"。

线索来自批27 登记的异常：抬左大腿 30°，matsuri 的**两只脚对称**撕裂（17.77×/17.92×），
而 foot_R/leg_R 的权重组里只有本侧骨。查下去是两层：

1. 实测权重：foot_R 有 809 个顶点挂着 `DEF-foot.L`（最大 0.170），leg_R 有 327 个顶点
   挂着 `DEF-shin.L.001`（最大 0.115）。**弱串权**——单看权重都不起眼。
2. 现有串权检具 `xside_scan` 的判据是"两端主导侧相反且权重都 ≥0.30"（strong_mixed），
   0.115–0.170 这个量级**按设计就不在它的视野里**；而 `side_sanitize`（ADR-009 §二十.37）
   本来就是干这个的，阈值 `--min-w 0.02`，它能把这段全清掉。

资产来源（历史追溯）：`reports/weight_bind_2026-12-09/matsuri_angles.json` 记着
`variant=norm / alpha=0.3 / iters=2`，是 `weight_fix_probe.py` 的**实验变体导出**，
不是交付件，这条链路里没有 `side_sanitize` 这一步。所以不是"工具没做"，是"这支出没走过它"。

本探针把闭环跑一遍，**结论是负面的**，如实钉在这里：
  ① 数串权 → ② 量效果（72.67mm / 17.92×）→ ③ 调 `side_sanitize.clean_objects(min_w=0.02)`
  → ④ 再量：对侧位移只掉到 10.50mm 且留有残权；发丝被清成 6.87× → **86.13×**。

为什么不能这么用：
  - `hair_long_L` 名字带 `_L`，但长发本来就横跨到对侧肩/胸，清掉 `.R` 权重等于把它的
    主导骨抽走，归一化后剩下的零碎权重把发丝扯成 86×；
  - 清完仍有残权（foot_L：DEF-foot.R×3 等），说明"按件名判侧 + 单遍清除"这套对这件不闭合；
  - 对侧位移从 72.67 掉到 10.50mm，但没塌到 0——剩下的拖拽另有来源（未查）。

所以本批不改交付、不写判词，只把"粗暴清洗会怎样"变成可复算的负结果，
并用它钉住下一步的判据：**清洗必须按件判、且清完该件自身拉伸不许变大**。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import bpy  # noqa: E402
import numpy as np  # noqa: E402

import riglib  # noqa: E402
from bind import bind_audit as b    # noqa: E402
from tools.weight import weight_side_sanitize as ss  # noqa: E402
from paths_hash import reports_root  # noqa: E402

ASSET = str(reports_root() / "weight_bind_2026-12-09" / "matsuri_angles.glb")  # name-ok: 批27 登记的异常就出在这件
POSE = ("DEF-thigh.L", 0, 30)

FAILS = []


def check(name, ok, detail=""):
    print(("  ok   " if ok else "  FAIL ") + name + ("  " + detail if detail else ""))
    if not ok:
        FAILS.append(name)


def load():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=ASSET)
    arm = riglib.pick_armature()
    meshes = [o for o in bpy.context.view_layer.objects
              if o.type == "MESH" and any(md.type == "ARMATURE" for md in o.modifiers)]
    try:
        riglib.fk_mode(arm)
    except Exception as exc:
        print("  fk_mode 跳过（%s）：%s" % (type(exc).__name__, exc))
    b._flush()
    return arm, meshes


def census(meshes):
    """分侧件里，对侧骨权重 ≥0.02 的顶点数（与 side_sanitize 的口径一致）。"""
    rows = []
    for ob in meshes:
        side = ss.part_side(ob.name)
        if not side:
            continue
        idx = {g.index: g.name for g in ob.vertex_groups}
        per = {}
        for v in ob.data.vertices:
            for g in v.groups:
                nm = idx.get(g.group, "")
                if ss.opposite(nm, side) and g.weight >= ss.DEFAULT_MIN_W:
                    per.setdefault(nm, [0, 0.0])
                    per[nm][0] += 1
                    per[nm][1] = max(per[nm][1], g.weight)
        if per:
            rows.append((ob.name, side, sorted(per.items(), key=lambda kv: -kv[1][0])))
    return rows


def effect(arm, meshes, bone, axis, deg):
    """转一根骨，返回 (对侧件最大位移 mm, 本姿态 skin/cloth 最高拉伸)。"""
    b._clear(arm)
    rest = {o.name: np.asarray(b._co(o), float) for o in meshes}
    edges = {o.name: np.array([e.vertices[:] for e in o.data.edges])
             for o in meshes if len(o.data.edges)}
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1) for n, e in edges.items()}
    b._pose(arm, bone, axis, deg)
    cur = {o.name: np.asarray(b._co(o), float) for o in meshes}
    b._clear(arm)

    pose_side = "L" if bone.endswith(".L") or ".L" in bone else "R"
    far = 0.0
    for ob in meshes:
        side = ss.part_side(ob.name)
        if side and side != pose_side:
            far = max(far, float(np.linalg.norm(cur[ob.name] - rest[ob.name], axis=1).max()) * 1000)
    worst = 0.0
    for n, e in edges.items():
        if ss.part_side(n) and ss.part_side(n) == pose_side:
            continue
        L = np.linalg.norm(cur[n][e[:, 0]] - cur[n][e[:, 1]], axis=1)
        worst = max(worst, float((L / np.maximum(base[n], 1e-9)).max()))
    return far, worst


def main():
    arm, meshes = load()
    print("=== 资产 %s（%d 骨 / %d 网格）" % (os.path.basename(ASSET), len(arm.pose.bones), len(meshes)))

    print("\n① 串权普查（对侧骨权重 ≥ %.2f）" % ss.DEFAULT_MIN_W)
    rows = census(meshes)
    for part, side, per in rows:
        print("  %-10s 侧 %s  " % (part, side)
              + " ".join("%s×%d(≤%.3f)" % (nm, n, mx) for nm, (n, mx) in per[:3]))
    check("清之前存在跨侧弱串权（≥3 件）", len(rows) >= 3, "%d 件" % len(rows))

    print("\n② 效果（转 %s %d°）：对侧件跟着走多远、被扯多少" % (POSE[0], POSE[2]))
    far0, st0 = effect(arm, meshes, *POSE)
    print("  对侧最大位移 %.2fmm｜对侧最高拉伸 %.2f×" % (far0, st0))
    check("清之前对侧件确实被拖走（>10mm）", far0 > 10.0, "%.2fmm" % far0)

    print("\n③ 调 side_sanitize.clean_objects(min_w=%.2f)" % ss.DEFAULT_MIN_W)
    cleaned = ss.clean_objects(ss.DEFAULT_MIN_W)
    check("清除落到具体件上（≥3 件）", len(cleaned) >= 3, "%d 件" % len(cleaned))

    print("\n④ 清完再量一次")
    left = census(meshes)
    for part, side, per in left:
        print("  残留 %-10s " % part + " ".join("%s×%d" % (nm, n) for nm, (n, _m) in per[:3]))
    check("负结果①：单遍清除仍有残权（按件名判侧对这件不闭合）", bool(left),
          "%d 件残留" % len(left))
    far1, st1 = effect(arm, meshes, *POSE)
    print("  对侧最大位移 %.2fmm｜对侧最高拉伸 %.2f×" % (far1, st1))
    check("负结果②：对侧位移只降不塌（10mm 级仍有拖拽）",
          1.0 < far1 < far0 * 0.5, "%.1f→%.2fmm" % (far0, far1))
    check("负结果③：对侧拉伸仍 >5×（没修好）", st1 > 5.0, "%.2f×" % st1)

    print("\n=== 顺带：清完后整件的 stretch worst（看看清洗把别的件弄成什么样）")
    b.NOOP.clear()
    b.SKIPPED.clear()
    srows, worst = b.audit_stretch(arm, meshes)
    for r in srows:
        print("  %-28s %s" % (r["bone"], r["worst"][:2]))
    print("  worst", {k: (v["part"], v["ratio"]) for k, v in worst.items()})
    check("负结果④：发丝被清成 >5 倍恶化（6.87× → 86.13× 这个量级）",
          worst["hair"]["ratio"] > 30.0, "hair %.2f×" % worst["hair"]["ratio"])

    print("\nFAILS %d" % len(FAILS))
    for f in FAILS:
        print("  -", f)
    print("RESULT " + ("PASS" if not FAILS else "FAIL"))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    raise SystemExit(main())
