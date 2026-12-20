"""glb_unpack.py — 把 meshopt/draco 压缩的 glb 归一化成「纯字节可读」glb。

为什么要它：Tripo H3.5 出的是 `EXT_meshopt_compression`（4/5 个 bufferView 压缩，
`card1.glb` 实测）。Blender 导入透明解码，但 `_rigcheck` 的字节层探针
（`glbchunk.read_accessor`）直接 `struct.unpack_from` 会 `struct.error`。
而下游渲染器（Unity/VRChat 导入链）多数也不认 EXT_meshopt —— 所以归一化
本来就该是流水线一步，而不是给每个探针各写一份解码。

做法：借 Blender 已内置的解码器（L0 允许的唯一外部件），import → export 无压缩 glb。
不引入 pip 包/二进制依赖，跨平台一致。

用法：blender -b --python glb_unpack.py -- --in x_meshopt.glb --out x.glb
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
from rigcheck_util import parse_kv_argv

o = parse_kv_argv()
src = Path(o.get("in", "")).resolve()
dst = Path(o.get("out", "")).resolve()
if not src.is_file():
    print(f"UNPACK FAIL 源文件不存在：{src}")
    raise SystemExit(2)
if not dst.parent.is_dir():
    dst.parent.mkdir(parents=True, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(src))
bpy.ops.export_scene.gltf(
    filepath=str(dst),
    export_format="GLB",
    export_draco_mesh_compression_enable=False,
    export_apply=False,
    export_animations=False,
    export_skins=False,
    export_morph=False,
    use_selection=False,
)
print(f"UNPACK OK {dst} bytes={dst.stat().st_size}")
