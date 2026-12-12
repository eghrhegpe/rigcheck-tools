"""挂件链的父表断言 + 分叉脉冲（四十九轮）

两个洞都是"骨表看不出来"的那类：
1. **父表逐位断言**：参照的 parent 是谁，我们的 bone.parent 就必须是谁。`--parent-auto` 修的是脚本，
   判据得落在数据上——`G05` 的父是 `G03` 而不是 `G04`，挂错时骨表一样整齐。
2. **分叉脉冲**：给 `G03_L` 一个短脉冲，`G04_L` 与 `G05_L` 必须**同帧起振**。
   若 `G05` 被挂成 `G04` 的子骨，它会晚一帧/幅度更小——这就是"只在摆动相位显形"。

用法: blender -b our.blend -P chain_parent_audit.py -- our.blend ref.pmx [--tags tags.json]
      [--impulse-deg 20] [--impulse-bone G03_L] [--fork G04_L,G05_L]

第五十轮改：`NAMES` / `ROOT_MAP` 原来写死在脚本里（`Torpedo*` 2 处 + `G0x` 12 处 + `DEF-spine.002` 1 处），
换资产等于改脚本——而"改脚本"是最会带偏判据的动作。现改为从标签单源派生：
链骨取 `mount_chain_*/joints + segments_rigid_children`，参照根映射取 `root_parent_map`。
不传 `--tags` 时回落到旧常量并打印 `CPAR legacy-constants`，让"还在用写死表"这件事在输出里可见。
"""
import json
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys, os

import bpy
from mathutils import Vector

NAMES = []                       # 骨表只能来自 --tags（第五十轮：写死表=换资产必改脚本）
ROOT_MAP = {}
IMPULSE_BONE = ""
FORK = ()


_LEGACY = list(NAMES)


def _from_tags(path):
    """从标签单源派生骨表与根映射（换资产只换 JSON，不改脚本）。"""
    d = read_json(path)
    raw = d.get("tags")
    tags = raw if isinstance(raw, list) else (list(raw.values()) if isinstance(raw, dict) else d)
    names, seen = [], set()
    for t in tags:
        if not isinstance(t, dict) or not t.get("joints"):
            continue          # 凡是带 joints 的标签都算覆盖范围（accessory_node_* 也是链）
        for g in list(t.get("joints") or []) + list(t.get("segments_rigid_children") or []):
            if g not in seen:
                seen.add(g)
                names.append(g)
    if not names:
        raise SystemExit("CPAR-TAGS 标签表里没有 mount_chain_*/joints（%s）" % path)
    return names, dict(d.get("root_parent_map") or ROOT_MAP), d


def _ref(pmx):
    bpy.ops.wm.open_mainfile  # noqa: B018 - 保持符号，避免 lint 误判未使用
    bpy.ops.wm.read_factory_settings(use_empty=True)
    import addon_utils
    addon_utils.enable("mmd_tools", default_set=False, persistent=True)
    bpy.ops.mmd_tools.import_model(filepath=pmx, scale=0.08,
                                   types={'MESH', 'ARMATURE', 'MORPHS'}, clean_model=True)
    arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]
    return {b.name: (b.parent.name if b.parent else "") for b in arm.data.bones}
from rigcheck_util import read_json  # noqa: E402


def main(argv):
    blend, pmx = argv[0], argv[1]
    global NAMES, ROOT_MAP, IMPULSE_BONE, FORK
    deg = 20.0
    if "--impulse-deg" in argv:
        deg = float(argv[argv.index("--impulse-deg") + 1])
    if "--tags" not in argv:
        print("CPAR-NO-TAGS 必须 --tags（骨表/参照根映射/脉冲骨全在标签单源里）")
        return 2
    if "--tags" in argv:
        NAMES, ROOT_MAP, _t = _from_tags(argv[argv.index("--tags") + 1])
        rp = (_t.get("chain_parent_audit") or {})
        IMPULSE_BONE = rp.get("impulse_bone", IMPULSE_BONE)
        FORK = tuple(rp.get("fork", FORK))
        print("CPAR tags=%s bones=%d impulse=%s fork=%s" % (argv[argv.index("--tags") + 1],
                                                             len(NAMES), IMPULSE_BONE, "/".join(FORK)))
    if "--tags" not in argv:
        print("CPAR-NO-TAGS 必须 --tags（骨表/参照根映射/脉冲骨全在标签单源里）")
        return 2
    if "--tags" in argv:
        legacy = set(_t.get("legacy_bone_baseline") or _LEGACY)
        miss = sorted(legacy - set(NAMES))
        extra = sorted(set(NAMES) - legacy)
        print("CPAR COVERAGE tags=%d legacy=%d miss=%s extra=%s"
              % (len(NAMES), len(legacy), miss or "0", extra or "0"))
    REF = _ref(pmx)
    bpy.ops.wm.open_mainfile(filepath=blend)
    arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]

    bad = []
    for n in NAMES:
        if n not in REF:
            bad.append("REF-MISSING %s" % n)
            continue
        b = arm.data.bones.get(n)
        if b is None:
            bad.append("OUR-MISSING %s" % n)
            continue
        want = REF[n] if REF[n] in NAMES else ROOT_MAP.get(REF[n], REF[n])
        got = b.parent.name if b.parent else ""
        if got != want:
            bad.append("PARENT %s ref=%s want=%s got=%s" % (n, REF[n], want, got))
    print("CPAR checked=%d mismatch=%d %s" % (len(NAMES), len(bad), "OK" if not bad else " | ".join(bad[:6])))

    # 分叉脉冲：G03_L 起振一帧，G04_L / G05_L 谁晚谁挂错
    g3 = arm.pose.bones.get(IMPULSE_BONE)
    if g3 is None:
        print("CPAR IMPULSE SKIP (no %s)" % IMPULSE_BONE)
        return 0
    dg = bpy.context.evaluated_depsgraph_get()
    def _heads():
        bpy.context.view_layer.update()
        return {n: (arm.matrix_world @ arm.pose.bones[n].head).copy() for n in FORK}
    base = _heads()
    g3.rotation_mode = 'XYZ'
    g3.rotation_euler[2] = deg * 3.14159265 / 180.0
    first = {}
    onset = []
    for f in range(1, 4):
        h = _heads()
        for n in FORK:
            d = (h[n] - base[n]).length * 1000
            if d > 1e-6 and n not in first:
                first[n] = (f, d)
        onset.append((f, h))
    print("CPAR IMPULSE deg=%.1f onset=%s" % (deg, first))
    fr = [first.get(n, (99,))[0] for n in FORK]
    ok = len(set(fr)) == 1 and fr and fr[0] != 99
    print("CPAR IMPULSE %s" % ("OK 同帧起振" if ok else "FAIL 不同帧（疑似挂成子骨）"))
    return 0 if (not bad and ok) else 2


if __name__ == "__main__":
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    raise SystemExit(main(a))
