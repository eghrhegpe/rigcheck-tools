# -*- coding: utf-8 -*-
"""arm/ — 手臂领域共享库（纯 stdlib/numpy，不依赖 bpy/mathutils）。

职责、拆分判据与归属表见 `arm/STANDARD.md`。CLI / Blender 采集脚本仍留在各自
工具/诊断/姿态/辅助层，通过 `from arm.<module> import ...` 复用这里的单源口径。
"""