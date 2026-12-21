# -*- coding: utf-8 -*-
"""core/pose_state.py — 检测链统一的姿态/场景状态保护层（L0，仅 stdlib，不直接 import bpy）。

检测器可以临时摆骨、静音约束、切换 FK/IK、改渲染设置来量形变或出图，但不能改变
被检测资产的动画语义或场景状态。这里集中提供唯一的捕获/恢复/守卫实现：

- `capture_rotation_modes` / `restore_rotation_modes`：只保护 rotation_mode。
- `preserve_rotation_modes`（兼容别名 `preserve_pose_state`）：临时摆姿态期间保护
  rotation_mode，并在退出时通过 `clear` 回调清掉临时姿态；**不保存/恢复原 matrix_basis**。
- `capture_pose_transform` / `restore_pose_transform` / `preserve_pose_transform`：
  保存并恢复完整姿态状态（rotation_mode、matrix_basis、约束 mute、IK_FK 属性）。
- `capture_scene_state` / `restore_scene_state` / `preserve_scene_state`：在姿态变换之外
  再保护当前相机、渲染设置、显示着色、对象颜色与 hide_render，作为检测链状态事务的基础。
"""
from __future__ import annotations

import copy
import sys
from contextlib import contextmanager


def _warn(msg, exc):
    """恢复是尽力而为的：某子块失败时留下 WARN，不阻断其余状态恢复。"""
    sys.stderr.write("WARN pose_state %s: %s\n" % (msg, exc))


def _iter_named_pose_bones(arm):
    """兼容真实 bpy collection 与单测里的 dict 假骨架（假骨未必带 .name）。"""
    bones = arm.pose.bones
    if isinstance(bones, dict):
        return ((getattr(pb, "name", k), pb) for k, pb in bones.items())
    return ((pb.name, pb) for pb in bones)


def _copy_value(v):
    fn = getattr(v, "copy", None)
    return fn() if callable(fn) else copy.deepcopy(v)


def capture_rotation_modes(arm):
    """记录每根 pose bone 当前的 rotation_mode，返回 {骨名: 模式}。"""
    return {name: pb.rotation_mode for name, pb in _iter_named_pose_bones(arm)}


def restore_rotation_modes(arm, modes, flush=None):
    """按捕获表逐骨恢复 rotation_mode；单骨失败只 WARN，不阻断其余骨，最后必 flush。"""
    try:
        for name, pb in _iter_named_pose_bones(arm):
            mode = (modes or {}).get(name)
            if not mode:
                continue
            try:
                if pb.rotation_mode != mode:
                    pb.rotation_mode = mode
            except Exception as e:  # noqa: BLE001
                _warn("bone %s rotation_mode restore failed" % name, e)
    finally:
        if flush is not None:
            flush()


@contextmanager
def preserve_rotation_modes(arm, clear=None, flush=None):
    """保护一段临时摆姿态代码的 rotation_mode 恢复（不保存原 matrix_basis）。

    进入时捕获 rotation_mode；退出时无条件先执行 clear(arm)（若有），再恢复模式，
    最后 flush()（若有）。clear 或业务代码抛异常都不会跳过模式恢复；原异常继续传播。
    """
    modes = capture_rotation_modes(arm)
    try:
        yield modes
    finally:
        try:
            if clear is not None:
                clear(arm)
        finally:
            try:
                restore_rotation_modes(arm, modes)
            finally:
                if flush is not None:
                    flush()


# 兼容旧调用名；语义仍是「只保护 rotation_mode + 用 clear 清临时姿态」。
preserve_pose_state = preserve_rotation_modes


def capture_pose_transform(arm):
    """捕获完整姿态状态：rotation_mode、matrix_basis、约束 mute、IK_FK 属性。"""
    bones = {}
    for name, pb in _iter_named_pose_bones(arm):
        cons = [(c, bool(getattr(c, "mute", False))) for c in getattr(pb, "constraints", [])]
        ik_fk = None
        try:
            if "IK_FK" in pb.keys():
                ik_fk = float(pb["IK_FK"])
        except Exception:  # noqa: BLE001  假骨架/无 ID 属性时按无 IK_FK 处理
            ik_fk = None
        bones[name] = {
            "mode": pb.rotation_mode,
            "basis": _copy_value(pb.matrix_basis),
            "constraints": cons,
            "ik_fk": ik_fk,
        }
    # 快照绑定 Armature 对象本身，而不是只按骨名索引：多骨架文件里两套骨架
    # 可以有完全相同的骨名，把 A 的快照误套到 B 上会静默覆盖 B 的姿态。
    return {"arm": arm, "bones": bones}


def restore_pose_transform(arm, snap, flush=None):
    """恢复完整姿态：每根骨/每项属性独立保护，单点失败只 WARN、不跳后续恢复，最终必 flush。"""
    try:
        snap_arm = (snap or {}).get("arm")
        if snap_arm is not None and snap_arm is not arm:
            _warn("armature mismatch",
                  RuntimeError("snapshot for %r cannot restore onto %r"
                               % (getattr(snap_arm, "name", "?"),
                                  getattr(arm, "name", "?"))))
            return
        bones = (snap or {}).get("bones") or {}
        for name, pb in _iter_named_pose_bones(arm):
            st = bones.get(name)
            if not st:
                continue
            try:
                pb.rotation_mode = st["mode"]
            except Exception as e:  # noqa: BLE001
                _warn("bone %s rotation_mode restore failed" % name, e)
            for c, mute in (st.get("constraints") or []):
                try:
                    c.mute = mute
                except Exception as e:  # noqa: BLE001  约束已不在时跳过，不阻塞其余恢复
                    _warn("constraint %s mute restore failed" % getattr(c, "name", "?"), e)
            try:
                pb.matrix_basis = _copy_value(st["basis"])
            except Exception as e:  # noqa: BLE001
                _warn("bone %s matrix_basis restore failed" % name, e)
            if st.get("ik_fk") is not None:
                try:
                    if "IK_FK" in pb.keys():
                        pb["IK_FK"] = st["ik_fk"]
                except Exception as e:  # noqa: BLE001
                    _warn("bone %s IK_FK restore failed" % name, e)
    finally:
        if flush is not None:
            flush()


@contextmanager
def preserve_pose_transform(arm, flush=None):
    """事务式保护完整姿态：业务结束/异常退出都恢复原始 mode、basis、约束与 IK_FK。"""
    snap = capture_pose_transform(arm)
    try:
        yield snap
    finally:
        restore_pose_transform(arm, snap, flush=flush)


def _capture_shading(scene):
    sh = getattr(getattr(scene, "display", None), "shading", None)
    if sh is None:
        return {}
    out = {}
    for key in ("light", "color_type", "show_cavity", "cavity_type",
                "background_type", "background_color", "show_xray", "xray_alpha"):
        if hasattr(sh, key):
            val = getattr(sh, key)
            out[key] = _copy_value(val)
    return out


def _restore_shading(scene, values):
    sh = getattr(getattr(scene, "display", None), "shading", None)
    if sh is None:
        return
    for key, val in (values or {}).items():
        try:
            setattr(sh, key, _copy_value(val))
        except Exception as e:  # noqa: BLE001
            _warn("shading %s restore failed" % key, e)


def capture_scene_state(scene, arm=None, objects=None):
    """捕获检测链常用的场景状态快照（渲染、相机、着色、对象显示与颜色、完整姿态）。"""
    render = getattr(scene, "render", None)
    img = getattr(render, "image_settings", None) if render is not None else None
    obj_state, obj_refs = {}, []
    for ob in (objects or []):
        st = {}
        if hasattr(ob, "hide_render"):
            st["hide_render"] = bool(ob.hide_render)
        if hasattr(ob, "color"):
            st["color"] = tuple(float(x) for x in ob.color)
        obj_state[ob.name] = st
        obj_refs.append((ob, st))
    snap = {
        "render": {
            "engine": getattr(render, "engine", None),
            "resolution_x": getattr(render, "resolution_x", None),
            "resolution_y": getattr(render, "resolution_y", None),
            "resolution_percentage": getattr(render, "resolution_percentage", None),
            "film_transparent": getattr(render, "film_transparent", None),
            "filepath": getattr(render, "filepath", None),
            "file_format": getattr(img, "file_format", None),
        },
        "camera": getattr(scene, "camera", None),
        "shading": _capture_shading(scene),
        "objects": obj_state,
        "_objects": obj_refs,
        "arm": arm,
        "pose": capture_pose_transform(arm) if arm is not None else None,
    }
    return snap


def restore_scene_state(scene, snap, flush=None):
    """恢复 `capture_scene_state` 的快照；任一子块失败也不跳过其余恢复。"""
    if not snap:
        return
    r = snap.get("render") or {}
    try:
        render = getattr(scene, "render", None)
        if render is not None:
            for key in ("engine", "resolution_x", "resolution_y",
                        "resolution_percentage", "film_transparent", "filepath"):
                val = r.get(key)
                if val is not None and hasattr(render, key):
                    try:
                        setattr(render, key, val)
                    except Exception as e:  # noqa: BLE001
                        _warn("render %s restore failed" % key, e)
            img = getattr(render, "image_settings", None)
            if img is not None and r.get("file_format") is not None:
                try:
                    img.file_format = r["file_format"]
                except Exception as e:  # noqa: BLE001
                    _warn("image file_format restore failed", e)
        try:
            scene.camera = snap.get("camera")
        except Exception as e:  # noqa: BLE001
            _warn("scene camera restore failed", e)
        _restore_shading(scene, snap.get("shading"))
    finally:
        try:
            refs = snap.get("_objects") or []
            if refs:
                for ob, st in refs:
                    _restore_object_state(ob, st)
            else:
                for ob in list(getattr(scene, "objects", []) or []):
                    st = (snap.get("objects") or {}).get(ob.name)
                    if st:
                        _restore_object_state(ob, st)
        finally:
            arm = snap.get("arm")
            if arm is not None and snap.get("pose") is not None:
                restore_pose_transform(arm, snap.get("pose"), flush=flush)
            elif flush is not None:
                flush()


@contextmanager
def preserve_scene_state(scene, arm=None, objects=None, flush=None):
    """事务式保护场景+姿态状态，退出（含异常）自动恢复。"""
    snap = capture_scene_state(scene, arm=arm, objects=objects)
    try:
        yield snap
    finally:
        restore_scene_state(scene, snap, flush=flush)


def _restore_object_state(ob, st):
    if "hide_render" in st and hasattr(ob, "hide_render"):
        try:
            ob.hide_render = st["hide_render"]
        except Exception as e:  # noqa: BLE001
            _warn("object %s hide_render restore failed" % getattr(ob, "name", "?"), e)
    if "color" in st and hasattr(ob, "color"):
        try:
            ob.color = st["color"]
        except Exception as e:  # noqa: BLE001
            _warn("object %s color restore failed" % getattr(ob, "name", "?"), e)
