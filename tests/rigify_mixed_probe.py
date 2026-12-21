# -*- coding: utf-8 -*-
"""真实 Rigify RIG + Metarig 混合资产审计隔离与姿态解析探针。

同一 .blend 中同时存在真实 Rigify 生成的 `RIG-Metarig`（706 骨，控制骨 + DEF 骨 +
约束图 + active Action `rigify_wave`）与源 `Metarig`（159 骨，无 Action，非默认姿态）：
  - 两套骨架各自绑定 8 件网格（7 件基础件 + finger_R），`--arm` 必须精确隔离；
  - RIG 走控制骨姿态表，Metarig 走同一套姿态表但需解析到无 DEF- 前缀的骨名；
  - 交替 RIG → Metarig → RIG 连续审计，验证 RIG 初始/重跑摘要一致、Metarig 摘要一致；
  - 两套骨架分别注入中途异常，验证完整恢复且不影响另一套；
  - 每次比较所有骨 rotation_mode/matrix_basis/世界矩阵、约束静音、IK_FK、active Action/slot/
    F-Curve、帧、活动对象、Rigify 辅助对象/文本/集合清单，并做跨帧回刷对照。
"""
import contextlib
import hashlib
import io
import json
import sys
from pathlib import Path

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
root = Path(argv[argv.index("--root") + 1]).resolve()
work = Path(argv[argv.index("--work") + 1]).resolve()
sys.path.insert(0, str(root))

from bind import bind_audit as ba  # noqa: E402

RIG_NAME = "RIG-Metarig"
META_NAME = "Metarig"
rig = bpy.data.objects[RIG_NAME]
meta = bpy.data.objects[META_NAME]
ARMS = {RIG_NAME: rig, META_NAME: meta}
TESTS = ("f_pinky.03.R", "hand_fk.R", "upper_arm_fk.R",
         "spine_fk.002", "neck", "thigh_fk.L")


def flush():
    for _ in range(2):
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()


def _num(v):
    return round(float(v), 5)


def pose_snapshot(arm):
    flush()
    return {
        "arm": arm.name,
        "arm_data": arm.data.name,
        "modes": {pb.name: pb.rotation_mode for pb in arm.pose.bones},
        # 统一以 modes + matrix_basis + 求值世界矩阵为姿态指纹；不比较非活动旋转通道
        # （Blender 的 rotation_euler/rotation_quaternion 是独立存储，切回原模式后
        # 旧的未启用通道值会残留，但不参与 transforms/evaluated pose）。
        "basis": {pb.name: [_num(v) for row in pb.matrix_basis for v in row]
                  for pb in arm.pose.bones},
        "world": {pb.name: [_num(v) for row in (arm.matrix_world @ pb.matrix) for v in row]
                  for pb in arm.pose.bones},
        "constraints": {pb.name: [[c.name, bool(c.mute)] for c in pb.constraints]
                        for pb in arm.pose.bones if len(pb.constraints)},
        "ik_fk": {pb.name: _num(pb["IK_FK"]) for pb in arm.pose.bones
                  if "IK_FK" in pb.keys()},
    }


def fcurve_signature(act):
    if act is None:
        return []
    out = []
    for layer in getattr(act, "layers", []) or []:
        for lst in getattr(layer, "strips", []) or []:
            for cb in getattr(lst, "channelbags", []) or []:
                slot_id = getattr(getattr(cb, "slot", None), "identifier", None)
                for fc in getattr(cb, "fcurves", []) or []:
                    out.append({
                        "slot": slot_id, "data_path": fc.data_path,
                        "array_index": int(fc.array_index),
                        "keys": [[_num(k.co[0]), _num(k.co[1]), k.interpolation]
                                 for k in fc.keyframe_points],
                    })
    return sorted(out, key=lambda r: (r["data_path"], r["array_index"]))


def anim_snapshot(arm):
    ad = getattr(arm, "animation_data", None)
    if ad is None:
        return {"action": None, "slot": None, "use_nla": None, "fcurves": [], "tracks": []}
    tracks = []
    for t in getattr(ad, "nla_tracks", []) or []:
        tracks.append({
            "name": t.name, "mute": bool(t.mute),
            "strips": [[s.name, bool(s.mute)] for s in t.strips],
        })
    act = ad.action
    return {
        "action": act.name if act is not None else None,
        "slot": getattr(getattr(ad, "action_slot", None), "identifier", None),
        "use_nla": bool(ad.use_nla), "fcurves": fcurve_signature(act),
        "tracks": tracks,
    }


def data_inventory():
    return {
        "objects": sorted([o.name, o.type] for o in bpy.data.objects),
        "texts": sorted(t.name for t in bpy.data.texts),
        "collections": sorted(c.name for c in bpy.data.collections),
        "actions": sorted(a.name for a in bpy.data.actions),
    }


def full_snapshot(arm):
    sc = bpy.context.scene
    active = getattr(bpy.context.view_layer.objects, "active", None)
    return {
        "pose": pose_snapshot(arm),
        "anim": anim_snapshot(arm),
        "frame": [int(sc.frame_current), _num(sc.frame_subframe)],
        "active": active.name if active is not None else None,
        "scene": sc.name,
        "inventory": data_inventory(),
    }


def _diff(a, b, path, out, tol=1e-4):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(path + "." + k)
            else:
                _diff(a[k], b[k], path + "." + k, out, tol)
    elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            out.append(path)
            return
        for i, (x, y) in enumerate(zip(a, b)):
            _diff(x, y, "%s[%d]" % (path, i), out, tol)
    elif isinstance(a, bool) or isinstance(b, bool) or a is None or b is None \
            or isinstance(a, str) or isinstance(b, str):
        if a != b:
            out.append(path)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if abs(float(a) - float(b)) > tol:
            out.append(path)
    elif a != b:
        out.append(path)


def snapshot_diff(a, b, tol=1e-4):
    out = []
    _diff(a, b, "$", out, tol)
    return out


def snapshot_digest(snap):
    raw = json.dumps(snap, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def report_digest(doc):
    keep = {k: doc.get(k) for k in ("verdict", "warnings", "weights", "xtalk",
                                    "stretch", "stretch_worst", "hair", "leaks",
                                    "xtalk_hits", "pose_noop", "other_armatures")}
    raw = json.dumps(keep, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def eval_frames(frames):
    for f in frames:
        bpy.context.scene.frame_set(int(f), subframe=0.0)
        flush()


def meshes_for(arm):
    return sorted(
        o.name for o in bpy.data.objects
        if o.type == "MESH" and not o.name.startswith("WGT-")
        and any(m.type == "ARMATURE" and m.object is arm for m in o.modifiers)
    )


def non_identity_count(arm):
    return sum(1 for pb in arm.pose.bones
               if max(abs(float(pb.matrix_basis[r][c]) - (1.0 if r == c else 0.0))
                      for r in range(4) for c in range(4)) > 1e-4)


baseline = {name: full_snapshot(arm) for name, arm in ARMS.items()}
baseline_digest = {name: snapshot_digest(snap) for name, snap in baseline.items()}
resolve_rig = {b: ba.resolve_pose_bone(rig, b) for b in TESTS}
resolve_meta = {b: ba.resolve_pose_bone(meta, b) for b in TESTS}

info = {
    "armatures": sorted(o.name for o in bpy.data.objects if o.type == "ARMATURE"),
    "bones": {name: len(arm.data.bones) for name, arm in ARMS.items()},
    "meshes": {name: meshes_for(arm) for name, arm in ARMS.items()},
    "rig_modes": sorted(set(pb.rotation_mode for pb in rig.pose.bones)),
    "rig_constraint_bones": sum(1 for pb in rig.pose.bones if len(pb.constraints)),
    "rig_ik_fk": baseline[RIG_NAME]["pose"]["ik_fk"],
    "rig_active_action": baseline[RIG_NAME]["anim"]["action"],
    "rig_active_slot": baseline[RIG_NAME]["anim"]["slot"],
    "rig_fcurve_paths": [fc["data_path"] for fc in baseline[RIG_NAME]["anim"]["fcurves"]],
    "meta_active_action": baseline[META_NAME]["anim"]["action"],
    "rig_non_identity_bones": non_identity_count(rig),
    "meta_non_identity_bones": non_identity_count(meta),
    "widget_objects": sorted(o.name for o in bpy.data.objects if o.name.startswith("WGT-")),
    "widget_collections": sorted(c.name for c in bpy.data.collections if c.name.startswith("WGTS")),
    "ui_texts": sorted(t.name for t in bpy.data.texts if t.name.endswith("_ui.py")),
    "baseline_frame": baseline[RIG_NAME]["frame"],
    "baseline_digest": baseline_digest,
    "resolve_rig": resolve_rig,
    "resolve_meta": resolve_meta,
}


def audit_call(label, want_arm, inject=False):
    out = work / ("audit_%s.json" % label)
    buf = io.StringIO()
    raised, rc, doc = "", None, None
    orig_hair = ba.audit_hair
    if inject:
        arm = ARMS[want_arm]
        def boom_hair(a, meshes, modes=None):
            pb = a.pose.bones.get("DEF-hand.R") or a.pose.bones.get("hand.R")
            pb.rotation_mode = "XYZ"
            pb.rotation_euler = (0.6, -0.4, 0.3)
            raise RuntimeError("injected rigify mixed audit failure: " + a.name)
        ba.audit_hair = boom_hair
    pre = {name: full_snapshot(a) for name, a in ARMS.items()}
    try:
        try:
            with contextlib.redirect_stdout(buf):
                rc = int(ba.main(["--", "--arm", want_arm, "--out", str(out)]))
        except Exception as e:  # noqa: BLE001
            raised = type(e).__name__ + ":" + str(e)
    finally:
        ba.audit_hair = orig_hair
    if out.is_file():
        doc = json.loads(out.read_text(encoding="utf-8"))
    after = {name: full_snapshot(a) for name, a in ARMS.items()}

    # 跨帧回刷后再比基线（RIG 有 active Action，帧 9 必须回到同一姿态）
    eval_frames((1, 17, 9))
    scrubbed = {name: full_snapshot(a) for name, a in ARMS.items()}

    state = {}
    for name in ARMS:
        d_post = snapshot_diff(baseline[name], after[name])
        d_pre = snapshot_diff(baseline[name], pre[name])
        d_scrub = snapshot_diff(baseline[name], scrubbed[name])
        state[name] = {
            "pre_equal": not d_pre, "pre_diff": d_pre[:24],
            "equal": not d_post, "diff": d_post[:24],
            "scrub_equal": not d_scrub, "scrub_diff": d_scrub[:24],
            "snapshot": None if not d_post else after[name],
            "after_digest": snapshot_digest(after[name]),
        }

    stdout = buf.getvalue()
    xtalk = (doc or {}).get("xtalk") or []
    stretch = (doc or {}).get("stretch") or []
    return {
        "label": label,
        "want_arm": want_arm,
        "inject": inject,
        "rc": rc,
        "raised": raised,
        "report_exists": out.is_file(),
        "selected_arm": (doc or {}).get("selected_arm"),
        "other_armatures": sorted(((doc or {}).get("other_armatures") or {}).keys()),
        "other_meshes": ((doc or {}).get("other_armatures") or {}).get(
            META_NAME if want_arm == RIG_NAME else RIG_NAME, []),
        "verdict": (doc or {}).get("verdict"),
        "warnings": (doc or {}).get("warnings"),
        "pose_noop": (doc or {}).get("pose_noop"),
        "xtalk_bones": [r.get("bone") for r in xtalk],
        "xtalk_rows": len(xtalk),
        "xtalk_max_mm": round(max((max((r.get("displacement_mm") or {}).values(), default=0.0)
                                 for r in xtalk), default=0.0), 1),
        "stretch_rows": len(stretch),
        "stretch_labels": [r.get("bone") for r in stretch],
        "stretch_move_min": round(min((r.get("move_mm", 0.0) for r in stretch), default=0.0), 2),
        "skipped_stdout": "AUDIT skipped" in stdout,
        "weights_lt_090": ((doc or {}).get("weights") or {}).get("lt_090"),
        "digest": report_digest(doc) if doc is not None else None,
        "state": state,
        "stdout_tail": stdout[-1600:],
    }


SCENARIOS = (
    ("rig_1", RIG_NAME, False),
    ("meta_1", META_NAME, False),
    ("rig_exception", RIG_NAME, True),
    ("rig_2", RIG_NAME, False),
    ("meta_exception", META_NAME, True),
    ("meta_2", META_NAME, False),
    ("rig_3", RIG_NAME, False),
    ("meta_3", META_NAME, False),
)
calls = [audit_call(label, arm, inject) for label, arm, inject in SCENARIOS]
# 最后恢复场景干净基线
eval_frames((9,))
final = {name: full_snapshot(a) for name, a in ARMS.items()}
result = {
    "info": info,
    "calls": calls,
    "final": {name: {"equal": not snapshot_diff(baseline[name], final[name]),
                     "diff": snapshot_diff(baseline[name], final[name])[:24]}
              for name in ARMS},
    "final_digest": {name: snapshot_digest(final[name]) for name in ARMS},
}
(work / "rigify_mixed_result.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print("RIGIFY_MIXED_PROBE OK", work / "rigify_mixed_result.json")