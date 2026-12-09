"""canary：故意 raise，验证 `blender --python-exit-code 2 -P <本文件>` 仍以 2 退出。
不依赖任何业务代码；Blender 升级若改了 flag 语义，本 canary 会先红。

运行频率（明确档位，避免"写一次再也没跑过"）：
  · 每次 Blender 版本升级后必须手动跑一次；
  · 发布前的 Blender 层回归（test_gate_regression.py --blender）里自动带跑；
  · 不进每次提交的静态层（静态层只跑秒级的 4 项）。
"""
raise RuntimeError("canary: flag 链路必须带电")
