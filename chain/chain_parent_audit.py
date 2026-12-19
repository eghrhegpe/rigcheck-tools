"""挂件链的父表断言 + 骨骼响应矩阵（锐评整改 2026-12-19，替代旧的"三帧分叉脉冲"）。

旧版两个洞：
1. **伪三帧脉冲**：`for f in range(1, 4): _heads()` 里的 `_heads()` 只调 `view_layer.update()`，
   没有 `frame_set` / 物理解算 / 撤销初始旋转——同一姿态读三次。普通 FK 骨架父子同一次依赖图求值，
   不会"晚一帧"，所以这个实验在物理上不成立。
2. **门禁掩盖**：`if g3 is None: print("CPAR IMPULSE SKIP"); return 0` 会把已经收集到的
   父表错误（REF-MISSING / OUR-MISSING / PARENT）一并掩盖成成功；文档声明的 `--impulse-bone` /
   `--fork` 也从未被参数解析处理。

现在：
  - **父表逐位断言**（不变）：参照 parent 是谁，我们的 bone.parent 就必须是谁（经 root_parent_map 归一）。
  - **骨骼响应矩阵**：对每根链骨轮流施加一个短旋转扰动，用**完整骨骼世界矩阵**（平移 + 旋转）量
    其它骨是否响应。正确拓扑下，扰动 i 只应响应参照树里 i 的后代；兄弟之间互不响应
    （误把 G05 挂成 G04 子骨时，扰动 G04 会带动 G05——响应矩阵立刻显形）。
    不在任何树关系里的额外响应 = 约束串扰/错误驱动。
  - 退出码：父表错误 / 目标骨缺失 / 响应矩阵不一致 任一成立 → 2；只有全过才是 0。

用法: blender -b our.blend -P chain_parent_audit.py -- our.blend ref.pmx --tags tags.json
      [--impulse-deg 20] [--impulse-bone G03_L] [--fork G04_L,G05_L]
"""
import json
import math
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys, os  # noqa: E402

import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402, F401

from chain.chain_common import descendants, response_mismatches, sibling_leaks  # noqa: E402

NAMES = []                       # 骨表只能来自 --tags（第五十轮：写死表=换资产必改脚本）
ROOT_MAP = {}
IMPULSE_BONE = ""
FORK = ()


_LEGACY = list(NAMES)


def _from_tags(path):
    """从标签单源派生骨表与根映射（换资产只换 JSON，不改脚本）。"""
    from rigcheck_util import read_json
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


def _parse_opt(argv, key, cur):
    if ("--" + key) in argv:
        return argv[argv.index("--" + key) + 1]
    return cur


def audit_parents(arm, names, ref, root_map):
    """返回 (bad, want_parent)：逐位父表断言 + 归一后的期望父表（响应矩阵用）。"""
    bad, want_parent = [], {}
    for n in names:
        if n not in ref:
            bad.append("REF-MISSING %s" % n)
            continue
        b = arm.data.bones.get(n)
        if b is None:
            bad.append("OUR-MISSING %s" % n)
            continue
        want = ref[n] if ref[n] in names else root_map.get(ref[n], ref[n])
        want_parent[n] = want
        got = b.parent.name if b.parent else ""
        if got != want:
            bad.append("PARENT %s ref=%s want=%s got=%s" % (n, ref[n], want, got))
    return bad, want_parent


def _reset(arm):
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
    bpy.context.view_layer.update()


def _state(arm, names):
    """完整世界矩阵快照（平移 + 旋转，不只看 head 位移）。"""
    return {n: (arm.matrix_world @ arm.pose.bones[n].matrix).copy() for n in names}


def _motion(a, b, tol_mm, tol_deg):
    """两根骨的完整世界矩阵差：平移 mm 或旋转 deg 超阈值即算有响应。"""
    disp = (b.to_translation() - a.to_translation()).length * 1000.0
    rot = math.degrees(a.to_quaternion().rotation_difference(b.to_quaternion()).angle)
    return disp > tol_mm or rot > tol_deg


def response_matrix(arm, names, deg=20.0, tol_mm=0.05, tol_deg=0.1):
    """逐骨扰动 → {i: set(发生响应的骨)}；扰动绕局部 X（与骨长垂直，必带动子骨）。"""
    names = [n for n in names if n in arm.pose.bones]
    resp, detail = {}, {}
    for i in names:
        _reset(arm)
        base = _state(arm, names)
        pb = arm.pose.bones[i]
        pb.rotation_mode = 'XYZ'
        pb.rotation_euler = (math.radians(deg), 0.0, 0.0)
        bpy.context.view_layer.update()
        cur = _state(arm, names)
        row = set()
        for j in names:
            if j == i:
                continue
            if _motion(base[j], cur[j], tol_mm, tol_deg):
                row.add(j)
        resp[i], detail[i] = row, sorted(row)
    _reset(arm)
    return resp, detail


def main(argv):
    blend, pmx = argv[0], argv[1]
    global NAMES, ROOT_MAP, IMPULSE_BONE, FORK
    deg = 20.0
    if "--impulse-deg" in argv:
        deg = float(argv[argv.index("--impulse-deg") + 1])
    if "--tags" not in argv:
        print("CPAR-NO-TAGS 必须 --tags（骨表/参照根映射/脉冲骨全在标签单源里）")
        return 2
    tag_path = argv[argv.index("--tags") + 1]
    NAMES, ROOT_MAP, _t = _from_tags(tag_path)
    rp = (_t.get("chain_parent_audit") or {})
    IMPULSE_BONE = _parse_opt(argv, "impulse-bone", rp.get("impulse_bone", IMPULSE_BONE))
    fork_opt = _parse_opt(argv, "fork", "")
    FORK = tuple(x for x in fork_opt.split(",") if x) if fork_opt else tuple(rp.get("fork", FORK))
    print("CPAR tags=%s bones=%d impulse=%s fork=%s" % (tag_path, len(NAMES), IMPULSE_BONE, "/".join(FORK)))
    legacy = set(_t.get("legacy_bone_baseline") or _LEGACY)
    miss = sorted(legacy - set(NAMES))
    extra = sorted(set(NAMES) - legacy)
    print("CPAR COVERAGE tags=%d legacy=%d miss=%s extra=%s"
          % (len(NAMES), len(legacy), miss or "0", extra or "0"))

    REF = _ref(pmx)
    bpy.ops.wm.open_mainfile(filepath=blend)
    arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]

    bad, want_parent = audit_parents(arm, NAMES, REF, ROOT_MAP)
    print("CPAR checked=%d mismatch=%d %s" % (len(NAMES), len(bad), "OK" if not bad else " | ".join(bad[:6])))

    # 骨骼响应矩阵（替代旧的三帧分叉脉冲）
    cfg_bad = []
    if IMPULSE_BONE and IMPULSE_BONE not in arm.pose.bones:
        cfg_bad.append("IMPULSE-MISSING %s" % IMPULSE_BONE)
    for n in FORK:
        if n not in arm.pose.bones:
            cfg_bad.append("FORK-MISSING %s" % n)
    resp_names = [n for n in NAMES if n in arm.pose.bones]
    if not resp_names:
        print("CPAR RESP SKIP (没有任何链骨可扰动)")
        print("CPAR RESULT %s" % ("FAIL " + " | ".join(bad + cfg_bad + ["RESP-NO-BONES"])
                                 if (bad or cfg_bad) else "FAIL RESP-NO-BONES"))
        return 2
    resp, detail = response_matrix(arm, resp_names, deg=deg)
    for i in resp_names:
        print("CPAR RESP %s -> %s" % (i, ",".join(detail[i]) or "-"))
    r_miss, r_extra = response_mismatches(resp, want_parent, resp_names)
    leaks = sibling_leaks(resp, [n for n in FORK if n in arm.pose.bones])
    resp_bad = ([("RESP-MISSING %s->%s" % (i, j)) for i, j in r_miss]
                + [("RESP-EXTRA %s->%s" % (i, j)) for i, j in r_extra]
                + [("FORK-SERIAL %s->%s" % (a, b)) for a, b in leaks]
                + cfg_bad)
    print("CPAR RESPMATRIX %s" % ("OK 响应仅落在参照后代" if not resp_bad else "FAIL " + " | ".join(resp_bad[:8])))
    ok = not bad and not resp_bad
    print("CPAR RESULT %s" % ("OK" if ok else "FAIL"))
    return 0 if ok else 2


if __name__ == "__main__":
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    raise SystemExit(main(a))