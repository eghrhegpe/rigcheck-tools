# -*- coding: utf-8 -*-
"""动画链路多网格契约：gait / clip_suite / core.io 不再依赖「第一个 MESH」。"""
from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


def test_gait_uses_all_bound_mesh_scope_and_per_mesh_evidence():
    src = (HERE / "anim/anim_ik_gait.py").read_text(encoding="utf-8")
    assert "load_rig_scope" in src and "MODE_ALL_BOUND" in src
    assert 'print("SCOPE "' in src
    assert '"parts": parts_report' in src and '"meshes": {k: dict(v)' in src
    # 不再在 run_gait 里只拿单网格 evald(o)/dom(o) 做全局几何
    assert "mesh_infos" in src and "foot_parts" in src and "skirt_bundle" in src
    assert "dom = dominants(o)" not in src


def test_clip_suite_uses_mesh_scope_and_mesh_part_rollup():
    src = (HERE / "anim/anim_clip_suite.py").read_text(encoding="utf-8")
    assert "build_mesh_scope" in src and "MODE_ALL_BOUND" in src
    assert "MESH_INFOS" in src and "_rollup_mesh_frames" in src
    assert ('"scope": scope.summary()' in src) or ('"scope": _scope.summary()' in src)
    assert 'max(v["p99"] for v in mesh_metrics.values())' in src
    # 旧的「第一个 ARMATURE / 第一个 >1000 顶点 MESH」选择必须消失
    assert 'o.type == "ARMATURE"][0]' not in src
    assert 'len(o.data.vertices) > 1000][0]' not in src
    # lena 等资产没有 Head 骨时不能 KeyError
    assert "HEAD_NAME" in src and 'arm.pose.bones["Head"]' not in src
    # import 不再读取 argv / 清姿态 / 建相机：场景初始化只在显式 init_scene()/main() 内
    assert "def init_scene():" in src and "scope = init_scene()" in src
    assert '\nargv = sys.argv' not in src
    assert '\nif render_dir:\n    os.makedirs' not in src
    assert "_scope = _load_scope()" not in src
    pose = (HERE / "pose/pose_foot_roll_probe.py").read_text(encoding="utf-8")
    assert "m.init_scene()" in pose


def test_core_load_rig_uses_mesh_scope_largest_with_fallback():
    src = (HERE / "core/io.py").read_text(encoding="utf-8")
    assert "def load_rig_scope(" in src and "build_mesh_scope" in src
    assert 'mode=MODE_LARGEST' in src
    assert "load_rig: 场景缺少 MESH/ARMATURE" in src


def main():
    fns = [(n, f) for n, f in list(globals().items())
           if n.startswith("test_") and callable(f)]
    bad = 0
    for name, fn in fns:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("动画多网格契约 %d 项%s" % (len(fns), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
