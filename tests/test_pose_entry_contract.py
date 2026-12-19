# -*- coding: utf-8 -*-
"""姿态工具入口契约：import 不解析 CLI/不打开场景，CLI 收敛到 main/init_scene。"""
from __future__ import annotations

import ast
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


def test_pose_probe_lazy_init_and_main_guard():
    src = (HERE / "pose/pose_probe.py").read_text(encoding="utf-8")
    assert "def init_scene(argv=None):" in src
    assert "def main(argv=None):" in src
    assert "    init_scene(argv)" in src
    assert 'if __name__ == "__main__":\n    main()' in src
    assert "\nargv = sys.argv" not in src


def test_pose_report_and_scan_have_main_guards():
    for rel in ("pose/pose_report.py", "pose/pose_scan.py"):
        src = (HERE / rel).read_text(encoding="utf-8")
        assert "def main(argv=None):" in src
        assert 'if __name__ == "__main__":' in src
        assert "sys.argv[1]" not in src.split("def main(")[0]
        assert "\nA = sys.argv" not in src
        assert "\nrows = read_jsonl" not in src.split("def main(")[0]


def test_pose_probe_module_body_has_no_cli_or_scene_calls():
    tree = ast.parse((HERE / "pose/pose_probe.py").read_text(encoding="utf-8"))
    forbidden = ("parse_args", "read_factory_settings", "import_scene", "open_mainfile", "write_json")
    bad = []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.If)):
            continue
        for call in (c for c in ast.walk(node) if isinstance(c, ast.Call)):
            name = ast.unparse(call.func)
            if any(k in name for k in forbidden):
                bad.append((node.lineno, name))
    assert not bad, bad


def test_anim_shots_does_not_take_first_mesh_or_arm():
    src = (HERE / "anim/anim_shots.py").read_text(encoding="utf-8")
    assert 'type == "MESH"][0]' not in src
    assert 'type == "ARMATURE"][0]' not in src
    assert "if not meshes:" in src


CASES = [("pose_probe 延迟初始化 + 入口守卫", test_pose_probe_lazy_init_and_main_guard),
         ("pose_report/pose_scan 入口守卫", test_pose_report_and_scan_have_main_guards),
         ("pose_probe 顶层无 CLI/场景副作用", test_pose_probe_module_body_has_no_cli_or_scene_calls),
         ("anim_shots 不依赖首个 MESH/ARMATURE", test_anim_shots_does_not_take_first_mesh_or_arm)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("姿态入口契约 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
