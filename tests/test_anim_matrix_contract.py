# -*- coding: utf-8 -*-
"""anim_matrix 多网格与入口守卫契约。"""
from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


def test_anim_matrix_has_main_guard_and_no_import_side_effect():
    src = (HERE / "anim/anim_matrix.py").read_text(encoding="utf-8")
    assert 'if __name__ == "__main__":' in src
    assert "raise SystemExit(main())" in src
    assert "def main(argv=None):" in src
    # 旧模块顶层直接读 argv / 选第一个 MESH / 直接跑矩阵的写法必须消失
    lines = [ln for ln in src.splitlines()]
    before_defs = []
    for ln in lines:
        if ln.startswith("def "):
            break
        before_defs.append(ln)
    head = "\n".join(before_defs)
    assert "argv = sys.argv" not in head
    assert 'o.type == "ARMATURE"][0]' not in src
    assert 'len(o.data.vertices) > 1000][0]' not in src
    assert "mesh_ob =" not in src


def test_anim_matrix_uses_mesh_scope_and_per_mesh_metrics():
    src = (HERE / "anim/anim_matrix.py").read_text(encoding="utf-8")
    assert "build_mesh_scope" in src and "MODE_ALL_BOUND" in src
    assert "mesh_infos" in src and "_mesh_metrics" in src
    assert '"meshes": mesh_rows' in src
    assert ("'scope': scope.summary()" in src) or ('"scope": scope.summary()' in src)
    # 不再把全局 ratio 当唯一聚合；角色级取逐网格最坏
    assert 'max(v["stretch_p99"]' in src and 'min(v["collapse_min"]' in src


def main():
    fns = [(n, f) for n, f in list(globals().items())
           if n.startswith("test_") and callable(f)]
    bad = 0
    for name, fn in fns:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("anim_matrix 契约 %d 项%s" % (len(fns), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
