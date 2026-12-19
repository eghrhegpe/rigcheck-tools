# -*- coding: utf-8 -*-
"""tools/part/zone_split.py — 单壳全身件按**主导骨族 + 高度带**切成可测的件

    blender -b X.blend --python tools/part/zone_split.py -- --out Y.blend --json z.json [--dry-run]

为什么要有（ADR-009 §二十.32/33）：koharu 的绑定体是一个 29912 顶点的**连通单壳**
（1 个材质、59968 面），`part_split` 只能按连通岛切 → 出 1 件 → G1 永远 100% FAIL、
G6t 因为「无 cloth/skin 件」永远 SKIP。它和权重路径无关，是拆件问题。

切法（只用已有信息，不依赖 UV/材质岛）：
  1. 顶点 → 主导形变骨 → 骨族：head / arm_L/R / leg_L/R / hip / body；
  2. body（spine 链/胸）再按高度带切：chest（≥0.60H）/ waist（0.45–0.60H）/ skirt（<0.45H）；
  3. 面归族：三个顶点多数决定（切出来的边界按面走，不切碎面）。

输出件名直接对齐 `pose_sweep.klass` 的桶：`head` / `body` / `arm_L` / `leg_L` / `hip` /
`cloth_skirt`，这样闸门的分类不用再教一遍。
"""
# path bootstrap: repo root + script dir (moved into tools/part)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import json
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from proc_io import write_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_name_map  # noqa: E402


def _families():
    return [
        ("head", ("head", "jaw", "cheek", "tongue", "eye", "lid", "brow", "lip",
                  "nose", "ear", "teeth", "chin", "forehead")),
        ("arm", ("upper_arm", "forearm", "hand", "shoulder", "f_index", "f_middle",
                 "f_ring", "f_pinky", "thumb", "palm", "wrist")),
        ("leg", ("thigh", "shin", "calf", "foot", "toe", "heel")),
        ("hip", ("pelvis", "hips")),
        ("body", ("spine", "breast", "chest", "torso", "neck")),
    ]


def _tok_hit(n: str, k: str) -> bool:
    """词根边界匹配：`ear` 不能命中 `forearm`（2026-12-17 蕾娜实测：forearm 整段
    被 `ear` 子串判成 head，前臂区域 2,044 顶点被切进 head 件 → XTALK 臂动头 141mm、
    G6 arm p99.9 4.88×）。`f_` 这类前缀键按前缀边界；其余要求左右都不是字母数字。"""
    if k.endswith("_") or k.endswith("-"):
        return re.search(r"(?<![a-z0-9])" + re.escape(k), n) is not None
    return re.search(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])", n) is not None


def bone_family(name: str) -> str:
    n = name.lower()
    for fam, keys in _families():
        if any(_tok_hit(n, k) for k in keys):
            return fam
    return "other"


def zone_of_vertex(bone: str, zn: float) -> str:
    """顶点 zone：先看骨族，body 再按归一化高度分 chest/waist/skirt。

    `spine.006` 这类顶节骨在 rigify 里就是头，所以 body 族里 z 最高的那段归 head，
    否则单壳的脖子/脸会被算进躯干（matsuri 那次 `head` 掉进 cloth 就是这么来的）。
    """
    fam = bone_family(bone)
    if fam == "head":
        return "head"
    side = ".l" if ".l" in bone.lower() else (".r" if ".r" in bone.lower() else "")
    if fam in ("arm", "leg"):
        return "%s_%s" % (fam, "L" if side == ".l" else ("R" if side == ".r" else "L"))
    if fam == "hip":
        return "hip"
    if fam == "body":
        if bone.lower().endswith("spine.006") or zn >= 0.90:
            return "head"
        if zn >= 0.60:
            return "body"
        if zn >= 0.45:
            return "body"
        return "cloth_skirt"
    return "other"


def single_shell_selection(sizes, min_share=0.5):
    """单壳守卫的纯判据：[(名字, 顶点数)] → (要切的件, 被挡的件)。

    本工具只对「一个壳占了整模」的资产有意义；已按壳拆过的资产（unicorn 19 件、
    matsuri 12 件）再切会二次切碎、把已验过的闸门读数作废。边界取 **≥min_share**：
    刚好 50/50 的两壳件仍算单壳（宁可切开，不要静默挡住）。
    """
    total = sum(n for _nm, n in sizes) or 1
    kept, skipped = [], []
    for nm, n in sizes:
        (kept if n / float(total) >= min_share else skipped).append((nm, n))
    return kept, skipped


def main(argv=None):
    import bpy
    import bmesh
    import numpy as np

    argv = _argv() if argv is None else argv
    o = {}
    i = 0
    while i < len(argv):
        if argv[i].startswith("--"):
            k = argv[i][2:]
            if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                o[k] = argv[i + 1]
                i += 2
            else:
                o[k] = True
                i += 1
        else:
            i += 1

    out = o.get("out")
    if not out and not o.get("dry-run"):
        print("--out 必填（或 --dry-run）", file=sys.stderr)
        return 2

    # 骨架归属看 Armature 修改器的 Object 字段（ADR §二十.29），且**从最大的绑定壳取**：
    # unicorn 这种文件里同时有 `独角兽_Rig`（DEF-*）、`Metarig`（裸名）和一堆 WGT 控件，
    # 按「第一个带修改器的网格」取会拿到控件/元骨架 → 整件顶点被判成 `other`（2026-12-09 实测踩过）。
    bound = [m for m in bpy.data.objects if m.type == "MESH" and len(m.data.vertices) >= 200
             and any(md.type == "ARMATURE" and md.object is not None for md in m.modifiers)]
    if not bound:
        print("NO_ARMATURE", file=sys.stderr)
        return 2
    big = max(bound, key=lambda m: len(m.data.vertices))
    arm = next(md.object for md in big.modifiers if md.type == "ARMATURE" and md.object)
    print("ARM %s（取自最大绑定壳 %s %d 顶点）" % (arm.name, big.name, len(big.data.vertices)))
    # 归属自检：骨架的形变骨至少要和某件的顶点组名有交集，否则基本是拿错了骨架
    idx_names = {g.name for m in bound for g in m.vertex_groups}
    hit = len({b.name for b in arm.data.bones if b.use_deform} & idx_names)
    if hit == 0:
        print("ARM_MISMATCH：%s 的形变骨和所有件的顶点组零交集（多半取错骨架）" % arm.name,
              file=sys.stderr)
        return 2

    deform = {b.name for b in arm.data.bones if b.use_deform}
    meshes = [m for m in bpy.data.objects if m.type == "MESH" and len(m.data.vertices) >= 200
              and any(md.type == "ARMATURE" for md in m.modifiers)]
    total_v = sum(len(m.data.vertices) for m in meshes) or 1
    # 单壳守卫：本工具是给「一个壳占了整模」的资产用的。已按壳拆过的资产（unicorn 12 件、
    # matsuri 12 件）再切会二次切碎、把现有闸门读数打乱，所以最大壳 <50% 时默认跳过。
    if not o.get("force"):
        kept, skipped = single_shell_selection(
            [(m.name, len(m.data.vertices)) for m in meshes])
        for nm, n in skipped:
            print("SKIP %-20s 只占 %.1f%%（非单壳资产，先按壳拆；--force 可强切）"
                  % (nm, 100.0 * n / total_v))
        meshes = [m for m in meshes if m.name in {nm for nm, _n in kept}]
        if not meshes:
            print("NO_SINGLE_SHELL 最大壳不足 50%，退出（多半已拆过件）", file=sys.stderr)
            return 2
    stats = {"parts": [], "src": [], "skipped": total_v}
    for m in meshes:
        mw = m.matrix_world
        zc = np.array([(mw @ v.co).z for v in m.data.vertices])
        H = float(zc.max() - zc.min()) or 1.0
        z0 = float(zc.min())
        names = group_name_map(m)
        vz = []
        for v in m.data.vertices:
            best = max(((g.weight, names.get(g.group, "")) for g in v.groups
                        if names.get(g.group, "") in deform), default=(0, ""))
            vz.append((best[1], (zc[v.index] - z0) / H))
        zone_l = [zone_of_vertex(b, zn) for b, zn in vz]
        # 2026-12-17 蕾娜实测：单壳 7 件里 body 一桶 12,876/31,374=41.0%，超 G1 part_share
        # 阈值 ≤40%（bind_gate --max-share 0.40）。某桶占比 >0.40 时，按该桶自己的归一化
        # 高度中位数再切两段；名字只加 _hi/_lo 后缀，前缀不变 → core.partclass 仍归原桶类
        # （body_* 仍是 skin，cloth_* 仍是 cloth）。
        _total = len(zone_l) or 1
        for z in sorted(set(zone_l)):
            idxs = [i for i, zz in enumerate(zone_l) if zz == z]
            if len(idxs) / float(_total) <= 0.40:
                continue
            med = sorted(vz[i][1] for i in idxs)[len(idxs) // 2]
            for i in idxs:
                zone_l[i] = z + ("_hi" if vz[i][1] >= med else "_lo")
            print("ZONE-SPLIT %s 占 %.1f%% > 40%% → 按高度中位 %.3f 分 %s_hi / %s_lo"
                  % (z, 100.0 * len(idxs) / _total, med, z, z))
        zone_v = np.array(zone_l)
        # 面归族：三顶点多数（切面不碎）
        poly_zone = []
        for p in m.data.polygons:
            zs = zone_v[list(p.vertices)]
            vals, counts = np.unique(zs, return_counts=True)
            poly_zone.append(str(vals[int(np.argmax(counts))]))
        poly_zone = np.array(poly_zone)
        per = {z: int((zone_v == z).sum()) for z in set(zone_v.tolist())}
        stats["src"].append({"mesh": m.name, "verts": len(zone_v), "zones": per})
        print("ZONE %-20s %s" % (m.name, per))
        if o.get("dry-run"):
            continue
        # 按 zone 复制 + 删别的面（保留材质/UV/权重，边界按面走）
        twins = []
        for z in sorted(set(poly_zone.tolist())):
            idx = np.where(poly_zone == z)[0]
            if len(idx) < 20:
                continue
            twin = m.copy()
            twin.data = m.data.copy()
            twin.name = z if m.name.lower().startswith("koharu") else "%s_%s" % (z, m.name)
            twin.parent = m.parent
            bpy.context.scene.collection.objects.link(twin)
            bm = bmesh.new()
            bm.from_mesh(twin.data)
            bm.faces.ensure_lookup_table()
            keep = set(int(x) for x in idx)
            for f in list(bm.faces):
                if f.index not in keep:
                    bm.faces.remove(f)
            loose = [v for v in bm.verts if not v.link_faces]
            for v in loose:
                bm.verts.remove(v)
            bm.to_mesh(twin.data)
            bm.free()
            stats["parts"].append({"name": twin.name, "zone": z,
                                   "verts": len(twin.data.vertices),
                                   "faces": len(twin.data.polygons)})
            print("PART %-24s zone=%-12s v=%d f=%d"
                  % (twin.name, z, len(twin.data.vertices), len(twin.data.polygons)))
            twins.append(twin)
        # 2026-12-17 蕾娜实测：源壳带 OBJ 导入器的物体级 rot_x=90°，twin 原样复制后
        # split_contract 出口契约 critical=['transforms'] 直接阻断。这里把旋转/缩放烘进
        # 每个件的网格数据（世界系不变），落盘的件必须全部单位变换。
        if twins:
            for ob in bpy.context.view_layer.objects:
                ob.select_set(False)
            for ob in twins:
                ob.select_set(True)
            bpy.context.view_layer.objects.active = twins[0]
            bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
            not_id = [ob.name for ob in twins
                      if any(abs(v) > 1e-6 for v in ob.rotation_euler)
                      or any(abs(v - 1.0) > 1e-6 for v in ob.scale)]
            if not_id:
                print("TRANSFORM_NOT_APPLIED：%s" % ", ".join(not_id[:6]), file=sys.stderr)
                return 1
        # 原壳删掉（已被完全覆盖）
        bpy.data.objects.remove(m, do_unlink=True)

    if o.get("json"):
        write_json(Path(o["json"]), stats, indent=2)
    if out and not o.get("dry-run"):
        bpy.ops.wm.save_as_mainfile(filepath=str(out))
        print("→ %s（%d 件）" % (out, len(stats["parts"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
