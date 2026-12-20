"""批29：跨侧串权的全库普查（效果口径 = 顺带把权重口径一起出）。

为什么不再只看权重：批28 已证"权重 0.17 合格、形变 17.92× 不合格"。权重是原因，
形变才是要判的东西。所以每件都出两组数：
  W  对侧权重普查（≥0.02 的顶点数 / 最大权重）
  E  对侧骨旋转 30° 后，对侧件的最大位移（mm）与最高拉伸（×）

跑法（一个内容进程扫全部，省掉反复起 Blender）：
  blender -b --factory-startup -P probe_b29_xside_sweep.py -- --list paths.txt [--json out]

  （不要直接把路径塞命令行：文件名里带空格/括号的会被 shell 拆开，第一版就因此报
   "Please select a file"——`莲-水手服2 (1).glb` 被拆成两个参数。清单文件一行一个。）

约定：
  - 只有带 Armature 修改器的网格参与；没有骨架的资产记 SKIP_NO_RIG，不猜；
  - 骨按族解析（thigh / upper_arm × L/R）：先 DEF-<族>.<侧>，再 <族>_fk.<侧>，最后后缀模糊匹配；
  - 对侧件 = 件名末尾 _L/_R 与骨侧相反者；中央件（body/head）不参与对侧判据（它们本来就该跟）。
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import bpy  # noqa: E402
import numpy as np  # noqa: E402

import riglib  # noqa: E402
from bind import bind_audit as b    # noqa: E402
from tools.weight import weight_side_sanitize as ss  # noqa: E402

DEG = 30
FAMILIES = ("thigh", "upper_arm")
FAR_WARN_MM = 5.0        # 对侧件被拖走超过这个量级，才值得人看
FAR_BAD_MM = 20.0


def resolve(arm, family, side):
    """族+侧 → 骨名。优先 DEF- 变形骨（导出后仍有效），再控制骨，最后模糊。"""
    names = [pb.name for pb in arm.pose.bones]
    cands = ["DEF-%s.%s" % (family, side), "%s_fk.%s" % (family, side),
             "%s.%s" % (family, side)]
    for c in cands:
        if c in names:
            return c, "exact"
    pat = re.compile(r"%s.*\.%s(\.\d+)?$" % (re.escape(family), side))
    hit = [n for n in names if pat.search(n) and n.startswith(("DEF-", ""))]
    if hit:
        hit.sort(key=lambda n: (0 if n.startswith("DEF-") else 1, len(n)))
        return hit[0], "fuzzy"
    return None, "missing"


def census(meshes):
    parts, maxw = [], 0.0
    for ob in meshes:
        side = ss.part_side(ob.name)
        if not side:
            continue
        idx = {g.index: g.name for g in ob.vertex_groups}
        n = 0
        for v in ob.data.vertices:
            for g in v.groups:
                if ss.opposite(idx.get(g.group, ""), side) and g.weight >= ss.DEFAULT_MIN_W:
                    n += 1
                    maxw = max(maxw, g.weight)
        if n:
            parts.append({"part": ob.name, "verts": n})
    return parts, round(maxw, 4)


def effect(arm, meshes, bone, deg):
    b._clear(arm)
    rest = {o.name: np.asarray(b._co(o), float) for o in meshes}
    edges = {o.name: np.array([e.vertices[:] for e in o.data.edges])
             for o in meshes if len(o.data.edges)}
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1) for n, e in edges.items()}
    ok = b._pose(arm, bone, 0, deg)
    cur = {o.name: np.asarray(b._co(o), float) for o in meshes}
    b._clear(arm)
    if not ok:
        return None, None, 0.0
    pose_side = bone[-1] if bone[-1] in "LR" else None
    moved = max(float(np.abs(cur[n] - rest[n]).max()) for n in rest) * 1000
    far = 0.0
    for ob in meshes:
        side = ss.part_side(ob.name)
        if side and pose_side and side != pose_side:
            far = max(far, float(np.linalg.norm(cur[ob.name] - rest[ob.name], axis=1).max()) * 1000)
    worst = 0.0
    for n, e in edges.items():
        side = ss.part_side(n)
        if side and pose_side and side == pose_side:
            continue
        if side is None:
            continue                      # 中央件不参与"对侧"判据
        L = np.linalg.norm(cur[n][e[:, 0]] - cur[n][e[:, 1]], axis=1)
        worst = max(worst, float((L / np.maximum(base[n], 1e-9)).max()))
    return round(far, 2), round(worst, 2), round(moved, 2)


def scan(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    arm = riglib.pick_armature()
    meshes = [o for o in bpy.context.view_layer.objects
              if o.type == "MESH" and any(md.type == "ARMATURE" for md in o.modifiers)]
    if arm is None or not meshes:
        return {"asset": os.path.basename(path), "path": path, "skip": "SKIP_NO_RIG"}
    try:
        riglib.fk_mode(arm)
    except Exception as exc:
        print("  fk_mode 跳过（%s）：%s" % (type(exc).__name__, exc))
    b._flush()
    parts, maxw = census(meshes)
    row = {"asset": os.path.basename(path), "path": path,
           "armature": arm.name, "bones": len(arm.pose.bones), "meshes": len(meshes),
           "side_parts": [o.name for o in meshes if ss.part_side(o.name)],
           "xside_parts": parts, "xside_max_w": maxw, "poses": []}
    for fam in FAMILIES:
        for side in ("L", "R"):
            bone, how = resolve(arm, fam, side)
            if bone is None:
                continue
            far, worst, moved = effect(arm, meshes, bone, DEG)
            row["poses"].append({"bone": bone, "how": how, "moved_mm": moved,
                                 "far_mm": far, "far_ratio": worst})
    return row


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    out, paths, listfile = None, [], None
    i = 0
    while i < len(argv):
        if argv[i] == "--json":
            out = argv[i + 1]; i += 2
        elif argv[i] == "--list":
            listfile = argv[i + 1]; i += 2
        else:
            paths.append(argv[i]); i += 1
    if listfile:
        with open(listfile, encoding="utf-8") as f:
            paths = [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    rows = []
    for p in paths:
        print("== %s" % os.path.basename(p))
        try:
            r = scan(p)
        except Exception as exc:
            print("  扫描异常：%s: %s" % (type(exc).__name__, exc))
            r = {"asset": os.path.basename(p), "path": p,
                 "skip": "ERROR %s: %s" % (type(exc).__name__, exc)}
        rows.append(r)
        if r.get("skip"):
            print("  %s" % r["skip"])
        else:
            print("  骨 %d / 网格 %d / 分侧件 %d / 串权件 %d（max %.3f）"
                  % (r["bones"], r["meshes"], len(r["side_parts"]), len(r["xside_parts"]),
                     r["xside_max_w"]))
            for q in r["poses"]:
                print("    %-22s %-8s 位移 %7.2fmm  对侧 %7.2fmm / %.2f×"
                      % (q["bone"], q["how"], q["moved_mm"], q["far_mm"], q["far_ratio"]))
    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"deg": DEG, "far_warn_mm": FAR_WARN_MM, "assets": rows},
                      f, ensure_ascii=False, indent=1)
        print("JSON %s" % out)
    rigged = [r for r in rows if not r.get("skip")]
    bad = [r for r in rigged if any((q["far_mm"] or 0) >= FAR_BAD_MM for q in r["poses"])]
    warn = [r for r in rigged if any(FAR_WARN_MM <= (q["far_mm"] or 0) < FAR_BAD_MM
                                     for q in r["poses"])]
    print("\n=== 汇总：%d 件有骨（另有 %d 件无骨/异常）"
          % (len(rigged), len(rows) - len(rigged)))
    print("  对侧位移 ≥%.0fmm：%d 件" % (FAR_BAD_MM, len(bad)))
    print("  对侧位移 %.0f–%.0fmm：%d 件" % (FAR_WARN_MM, FAR_BAD_MM, len(warn)))
    print("RESULT " + ("PASS" if not bad else "FOUND %d" % len(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
