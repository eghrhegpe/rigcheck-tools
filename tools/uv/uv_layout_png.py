"""uv_layout_png.py — OBJ 的 UV 布局图导出（Blender 5.2 uv.export_layout）。


用法: blender -b --python _rigcheck/uv_layout_png.py -- --src x.obj --out layout.png
回收自 uv_conncomp_20261202/uv_layout_export.py（2026-12-03，docs/1008 §四）。"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys
from pathlib import Path
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
src = argv[argv.index("--src") + 1]
out = argv[argv.index("--out") + 1]
# 后台模式（-b）里 GPU 上下文没初始化，io_mesh_uv_layout 导出直接报
# "GPU functions for drawing requires the gpu module to be initialized"。
# 显式 gpu.init() 即可（2026-12-18 实测，Blender 5.2 后台可用）；
# init 失败不拦——让 export_layout 自己报错，保留原始故障信息。
try:
    import gpu
    gpu.init()
except Exception as exc:  # pragma: no cover - 环境相关
    print("gpu.init() 失败：%s（继续，导出阶段会自己报）" % exc)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import riglib
meshes, _, _ = riglib.import_model(src)
meshes = [o for o in meshes if o.type == "MESH"]
ob = meshes[0]
bpy.context.view_layer.objects.active = ob
ob.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.uv.export_layout(filepath=str(Path(out).resolve()), export_all=True, mode="PNG", size=(2048, 2048), opacity=0.15)
bpy.ops.object.mode_set(mode="OBJECT")
print("layout saved", out)
