"""骨架选择器（§二十.154）：以 Body 的 Armature 修改器为唯一依据。

旧写法 `max(rigs, key=len(bones))` 在 rigify 场景里会选到控制层：
莲那件有 `Armature 42 / Lian_Rig 501 / Metarig 158` 三套，按骨数会选 501，
而 501 里大部分是控制骨，不是变形骨。骨数只能进日志，不能当选择依据。

规则：
  1. 取"渲染网格"（排除 WGT-/VIS-/ORG-/ 前缀与含 Metarig 的对象）
  2. 看这些网格的 ARMATURE 修改器指向哪些 rig
  3. 唯一 → 就用它；零个或多个 → RIG_AMBIGUOUS，不给分数
"""

WGT_PREFIX = ("WGT-", "VIS-", "ORG-")


def render_meshes():
    import bpy
    out = []
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        if o.name.startswith(WGT_PREFIX) or "Metarig" in o.name:
            continue
        out.append(o)
    return out


def pick_measured_rig():
    """返回 dict(ok, rig, mesh, verdict, targets, n_bones, max_bones_rig)。"""
    import bpy
    rigs = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not rigs:
        return dict(ok=False, verdict="RIG_MISSING", targets=[])
    pairs = []
    for o in render_meshes():
        for m in o.modifiers:
            if m.type == "ARMATURE" and m.object is not None:
                pairs.append((o.name, m.object))
    targets = []
    for mn, r in pairs:
        if all(r != t[1] for t in targets):
            targets.append((mn, r))
    max_rig = max(rigs, key=lambda r: len(r.data.bones))
    base = dict(targets=[(mn, r.name, len(r.data.bones)) for mn, r in targets],
                max_bones_rig=(max_rig.name, len(max_rig.data.bones)))
    if len(targets) == 1:
        mn, rig = targets[0]
        return dict(ok=True, verdict="RIG_OK", rig=rig, mesh=mn,
                    n_bones=len(rig.data.bones), **base)
    return dict(ok=False, verdict="RIG_AMBIGUOUS" if targets else "RIG_UNLINKED", **base)
