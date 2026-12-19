"""删除"零权重发链"：骨建了、网格没跟上（骨在转、顶点不动）。

用法：
  blender -b --factory-startup <in.blend> -P chain_prune.py -- <out.blend> [--min-w 0.0]
          [--tags tags.json] [--dry-run]

锐评整改（2026-12-19）P0：
  - 判据从「直接权重和 ≤ min_w」改为**依赖可达性**：从所有锚点（有直接权重的骨、非 h\\d+_\\d+
    命名骨、约束目标、动画/驱动器引用骨、--tags 外部引用骨）出发沿父链反向标活其全部祖先；
    只有「模式匹配 + 未被标活」的骨才可删。零直接权重但承上启下的中间骨（chain_bones 自己就会建）
    不再被误删，子骨/约束/动画/springBone 引用不再断链。
  - 权重只统计**绑定到该骨架**的网格（Armature 修改器指向它或 parent==它），不再全场景同名组互染；
    逐个 Armature 分别评估（旧版只取第一个）。
  - `--dry-run`：只打印删除计划，不改文件、不保存。
  - 禁止覆盖输入：输出路径与当前 .blend 解析为同一路径时直接拒绝（rc 2）。
  - 默认 `--min-w 0.0`：严格按"权重==0"口径（旧默认 0.01 与文档不符）。
退出码：0 正常（含 dry-run）；2 用法/路径错误。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os  # noqa: E402
import re  # noqa: E402
import sys  # noqa: E402

import bpy  # noqa: E402

PAT = re.compile(r"^h\d+_\d+$")
_FBONE = re.compile(r'pose\.bones\["([^"]+)"\]')


def select_dead(bone_names, parent_of, weighted, protected):
    """依赖可达性选死：仅模式匹配且未被锚点（或其子树）依赖的骨可删。

    bone_names: 骨架全部骨名；parent_of: {骨名: 父骨名}；
    weighted: set(有直接蒙皮权重 > 阈值的骨)；protected: set(约束/动画/外部引用骨)。
    """
    live, stack = set(), []
    for n in bone_names:
        if n in weighted or n in protected or not PAT.match(n):
            stack.append(n)
    while stack:
        n = stack.pop()
        if n in live:
            continue
        live.add(n)
        p = parent_of.get(n)
        if p and p in bone_names and p not in live:
            stack.append(p)
    return [n for n in bone_names if PAT.match(n) and n not in live]


def _bound_meshes(arm):
    out = []
    for ob in bpy.data.objects:
        if ob.type != "MESH" or not ob.vertex_groups:
            continue
        if ob.parent == arm or any(m.type == "ARMATURE" and m.object == arm for m in ob.modifiers):
            out.append(ob)
    return out


def _weighted(arm, min_w):
    sums = {}
    for ob in _bound_meshes(arm):
        gi = {g.index: g.name for g in ob.vertex_groups}
        for v in ob.data.vertices:
            for g in v.groups:
                n = gi.get(g.group)
                if n:
                    sums[n] = sums.get(n, 0.0) + g.weight
    return {n for n, s in sums.items() if s > min_w}, sums


def _action_paths(act):
    paths = []
    try:
        paths.extend(fc.data_path for fc in act.fcurves)
    except Exception:          # noqa: BLE001 - 分层 action（5.x）没有 legacy fcurves
        pass
    for layer in getattr(act, "layers", []) or []:
        for strip in getattr(layer, "strips", []) or []:
            for cbag in getattr(strip, "channelbags", []) or []:
                paths.extend(fc.data_path for fc in getattr(cbag, "fcurves", []) or [])
    return paths


def _protected(arm, tags_text):
    """约束目标 / 动画与驱动器引用 / --tags 外部引用（springBone 等）里出现的骨名。"""
    names = set()
    for pb in arm.pose.bones:
        for c in pb.constraints:
            tgt = getattr(c, "target", None)
            if tgt is arm or tgt is arm.data:
                sub = getattr(c, "subtarget", "") or ""
                if sub:
                    names.add(sub)
    for c in arm.constraints:
        tgt = getattr(c, "target", None)
        if tgt is arm or tgt is arm.data:
            sub = getattr(c, "subtarget", "") or ""
            if sub:
                names.add(sub)
    paths = []
    for act in bpy.data.actions:
        paths.extend(_action_paths(act))
    for idb in list(bpy.data.objects) + list(bpy.data.armatures):
        ad = getattr(idb, "animation_data", None)
        if ad is not None:
            for d in getattr(ad, "drivers", []) or []:
                paths.append(d.data_path)
    for p in paths:
        for m in _FBONE.findall(p):
            names.add(m)
    if tags_text:
        for b in arm.data.bones:
            if b.name in tags_text:      # 外部 JSON（springBone/joints/segments_rigid_children）提及
                names.add(b.name)
    return names


def prune_armature(arm, min_w, tags_text, dry_run):
    bone_names = [b.name for b in arm.data.bones]
    parent_of = {b.name: (b.parent.name if b.parent else "") for b in arm.data.bones}
    weighted, sums = _weighted(arm, min_w)
    protected = _protected(arm, tags_text)
    dead = select_dead(bone_names, parent_of, weighted, protected)
    if dead and not dry_run:
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        for n in dead:
            eb = arm.data.edit_bones.get(n)
            if eb:
                arm.data.edit_bones.remove(eb)
        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.context.view_layer.update()
    roots = {}
    for b in arm.data.bones:
        if PAT.match(b.name):
            roots.setdefault(b.name.split("_")[0], []).append(b.name)
    chains = []
    for r in sorted(roots, key=lambda s: int(s[1:])):
        chains.append(sorted(roots[r], key=lambda n: int(n.split("_")[1])))
    return dict(arm=arm.name, dead=dead,
                kept=(len(bone_names) - len(dead)) if dry_run else len(arm.data.bones),
                chains=chains, protected=sorted(protected), weighted=len(weighted))


def main(argv):
    dst = ""
    min_w = 0.0
    tags_path = ""
    dry_run = False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--min-w":
            min_w = float(argv[i + 1]); i += 2
        elif a == "--tags":
            tags_path = argv[i + 1]; i += 2
        elif a == "--dry-run":
            dry_run = True; i += 1
        elif a.startswith("--"):
            print("PRUNE-BAD-OPT 未知选项 %s" % a)
            return 2
        else:
            dst = a; i += 1
    src = os.path.realpath(bpy.data.filepath) if bpy.data.filepath else ""
    if dst and src and os.path.realpath(dst) == src:
        print("PRUNE-OVERWRITE 拒绝覆盖输入文件：%s（另给输出路径或 --dry-run）" % dst)
        return 2
    if not dst and not dry_run:
        print("PRUNE-USAGE 需要输出路径 <out.blend>，或显式 --dry-run")
        return 2
    tags_text = open(tags_path, encoding="utf-8").read() if tags_path else ""
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        print("PRUNE-NO-ARM 场景里没有 ARMATURE")
        return 2
    for arm in arms:
        r = prune_armature(arm, min_w, tags_text, dry_run)
        print("PRUNE[%s] dead=%d kept_bones=%d chains=%d protected=%d weighted=%d%s"
              % (r["arm"], len(r["dead"]), r["kept"], len(r["chains"]), len(r["protected"]),
                 r["weighted"], " DRY-RUN" if dry_run else ""))
        print("PRUNE dead_list=" + ",".join(sorted(r["dead"])))
        print("PRUNE chains=" + ";".join(",".join(c) for c in r["chains"]))
    if dry_run:
        print("PRUNE DRY-RUN 未修改/未保存")
        return 0
    bpy.ops.wm.save_as_mainfile(filepath=dst)
    print("PRUNE SAVED " + dst)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []))