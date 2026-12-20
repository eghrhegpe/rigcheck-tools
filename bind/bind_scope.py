# -*- coding: utf-8 -*-
"""bind/bind_scope.py — 兼容转发：作用域口径唯一实现在 core/bind_scope.py。

2026-12-20 下沉到 core（core 是地基，不得反向 import bind）。保留本路径是因为仓内
20+ 处 `from bind.bind_scope import …` 与 tests/test_bind_scope.py 仍按旧路径引用；
新代码请 `from core.bind_scope import …`。口径说明见 core/bind_scope.py 的 docstring。
"""
from core.bind_scope import (  # noqa: F401  兼容转发（旧路径）
    HELPER_PREFIXES,
    armature_target,
    bound_pairs,
    is_helper_mesh,
    mesh_scope,
    meshes_for_arm,
    other_arm_meshes,
    pick_primary_armature,
    pick_targets,
    scope_summary,
    scope_verdict,
    unbound_meshes,
)