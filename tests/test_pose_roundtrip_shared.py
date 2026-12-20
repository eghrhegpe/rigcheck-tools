# -*- coding: utf-8 -*-
"""pose.pose_roundtrip 共享实现（假 bpy / pose.pose_sweep / riglib 纯 Python 测）。"""
from __future__ import annotations

import sys
import tempfile
import types
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def test_pose_roundtrip_glb():
    calls = []
    arm = SimpleNamespace(name="arm0")
    arm2 = SimpleNamespace(name="arm2")
    skin = SimpleNamespace(name="mesh_s", type="MESH", parent=arm2)
    cloth = SimpleNamespace(name="mesh_c", type="MESH", parent=arm2)
    state = {"objects": [skin, cloth]}

    fake_bpy = types.ModuleType("bpy")
    def export(**kw): calls.append(("export", kw)); return None
    def factory(**kw): calls.append(("factory", kw)); state["objects"] = []; return None
    def imp(**kw):
        calls.append(("import", kw)); state["objects"] = [skin, cloth]; return None
    class _Data:
        objects = property(lambda self: state["objects"])
    fake_bpy.data = _Data()
    fake_bpy.ops = SimpleNamespace(
        export_scene=SimpleNamespace(gltf=export),
        wm=SimpleNamespace(read_factory_settings=factory),
        import_scene=SimpleNamespace(gltf=imp))

    fake_ps = SimpleNamespace(
        klass=lambda name: "skin" if name.endswith("_s") else "cloth",
        _pose2=lambda arm, bone, deg, x: (calls.append(("pose", bone, deg)), bone != "DEF-b")[1],
        _clear=lambda arm: calls.append(("clear", arm.name)))
    fake_xform = types.SimpleNamespace(world_rot=lambda arm, bone: "R:" + bone)
    fake_core = sys.modules.get("core")
    fake_riglib = types.SimpleNamespace(pick_arm_by_meshes=lambda: arm2)

    # 2026-12-20 实现从 core/pose_roundtrip.py 移入 pose 族：pose 包本身很轻（__init__ 只有注释），
    # 不再整包替换，只把 pose.pose_sweep 换成假件（sys.modules + 包属性双写，from pose import 两条路都吃到）。
    import pose as pose_pkg
    _has_ps = hasattr(pose_pkg, "pose_sweep")
    _old_ps_attr = getattr(pose_pkg, "pose_sweep", None)
    saved = {k: sys.modules.get(k) for k in ["bpy", "pose.pose_sweep", "core.xform", "riglib"]}
    sys.modules["bpy"] = fake_bpy
    sys.modules["pose.pose_sweep"] = fake_ps
    pose_pkg.pose_sweep = fake_ps
    sys.modules["core.xform"] = fake_xform
    sys.modules["riglib"] = fake_riglib
    try:
        from pose.pose_roundtrip import skin_meshes, pose_roundtrip_glb
        assert skin_meshes(arm2) == [skin]
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "sub" / "res.json"
            poses = [("DEF-a", 70), ("DEF-b", -70)]
            a2, meshes2, gposes = pose_roundtrip_glb(arm, poses, out)
            assert a2 is arm2 and meshes2 == [skin]
            assert gposes == [("DEF-a", "R:DEF-a"), ("DEF-b", -70)]
            assert out.parent.is_dir()
            ex = [c for c in calls if c[0] == "export"][0][1]
            assert ex["filepath"] == str(out.with_suffix(".glb"))
            assert ex["export_all_influences"] is True and ex["use_selection"] is False
            assert ("clear", "arm0") in calls
    finally:
        for k, v in saved.items():
            if v is None: sys.modules.pop(k, None)
            else: sys.modules[k] = v
        if _has_ps:
            pose_pkg.pose_sweep = _old_ps_attr
        else:
            try: delattr(pose_pkg, "pose_sweep")
            except AttributeError: pass


CASES = [("GLB 往返姿态基线", test_pose_roundtrip_glb)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("pose_roundtrip 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
