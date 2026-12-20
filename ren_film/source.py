"""Read two archived generation assets without modifying the originals."""
import sys as _rigcheck_sys
from pathlib import Path
_RIGCHECK_ROOT = Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
import bpy
import numpy as np
from paths_hash import VOLUME_ASSETS
src=next(Path(VOLUME_ASSETS).glob('*莲/常服/生成源*'))
out=Path('.work/g01')
out.mkdir(exist_ok=True,parents=True)
for name,pattern in [('white','智能网格/3*/*.obj'),('color','贴图生成*/*2kpbr.obj')]:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=str(next(src.glob(pattern)).resolve()))
    bpy.ops.object.join() if len(bpy.context.selected_objects)>1 else None
    o=bpy.context.object
    m=o.data
    v=np.array([o.matrix_world@p.co for p in m.vertices],'f')
    print(name,len(m.polygons),len(m.loop_triangles),v.min(0),v.max(0))
    v=(v-(v.max(0)+v.min(0))/2)/np.ptp(v[:,2])
    idx=np.array([l.vertex_index for l in m.loops])
    normals=np.array([o.matrix_world.to_3x3()@p.normal for p in m.vertices],'f')
    uv=np.array([l.uv[:] for l in m.uv_layers.active.data],'f') if m.uv_layers.active else np.zeros((len(idx),2),'f')
    print(uv.min(0),uv.max(0))
    np.savez(out/(name+'.npz'),v=v[idx],n=normals[idx],uv=uv,tri=np.array([t.loops[:] for t in m.loop_triangles],'i'))
