# -*- coding: utf-8 -*-
"""uv_peek_rev.py — UV 普查读数（reports/uv/*/*.json 的 `rev` 字段）的解析语义版本号单源。

为什么单独放 core（2026-12-20）：`rev` 有两侧消费者——
写侧 `glb/glb_uv_peek.py` 落读数时写 `REV`，读侧 `infrastructure/docs/docgen.py` 渲染
docs/139 表时拿它判「这行读数是不是旧解析出的」（旧解析须标 ⚠ 重跑）。
基础设施只允许依赖 core，故把常量下沉到这里；glb_uv_peek.REV 保留同名再导出。

改解析口径（JPEG SOF、岛定义、密度公式…）必须同时升这里并重跑读数。
变更史见 glb/glb_uv_peek.py 模块 docstring。
"""
REV = "2026-12-19e"
