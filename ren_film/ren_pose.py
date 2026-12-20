"""blender -b --factory-startup -P _rigcheck/ren_film/ren_pose.py"""
import bpy as b
import numpy as np
import sys as _rigcheck_sys
from pathlib import Path
_RIGCHECK_ROOT = Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from paths_hash import VOLUME_DIST
from mathutils import Matrix
from math import sin, cos, pi
out=Path('.work/promo')
out.mkdir(exist_ok=True,parents=True)
b.ops.wm.open_mainfile(filepath=str(next(Path(VOLUME_DIST).glob('*莲/常服/*/*24.blend')).resolve()))
r=b.data.objects['DEF_Rig']
o=b.data.objects['tripo_part_0']
m=o.data
idx=np.array([l.vertex_index for l in m.loops])
uv=np.array([l.uv[:] for l in m.uv_layers.active.data],'f')
g=o.vertex_groups['DEF-upper_arm.L'].index
weight=np.array([sum(k.weight for k in v.groups if k.group==g) for v in m.vertices],'f')
assert weight.max()>.5
tri=np.array([t.loops[:] for t in m.loop_triangles],'i')
np.savez(out/'mapping.npz',idx=idx,uv=uv,w=weight[idx],tri=tri)
print(len(idx),len(tri),len(r.pose.bones))
bones=r.pose.bones
def rotate(name,a,axis='Y'):
    p=bones['DEF-'+name]
    M=(r.matrix_world@p.bone.matrix_local).to_3x3().normalized()
    p.rotation_mode='QUATERNION'
    p.rotation_quaternion=(M.inverted()@Matrix.Rotation(a,3,axis)@M).to_quaternion()
for j in range(21):
    f=2*pi*j/20
    if j<20:
        rotate('spine',.12)
        for side,s in [('.L',1),('.R',-1)]:
            a=s*sin(f)
            rotate('thigh'+side,-.23-.59*a)
            rotate('shin'+side,.59+.48*s*cos(f))
            rotate('foot'+side,-.28+.22*a)
            p=bones['DEF-upper_arm'+side]
            M=(r.matrix_world@p.bone.matrix_local).to_3x3().normalized()
            p.rotation_mode='QUATERNION'
            p.rotation_quaternion=(M.inverted()@Matrix.Rotation(.48+.57*a,3,'Y')@Matrix.Rotation(-s*1.34,3,'X')@M).to_quaternion()
            rotate('forearm'+side,-s*1.25,'Z')
    else:
        for p in bones: p.matrix_basis=Matrix.Identity(4)
    b.context.view_layer.update()
    mesh=o.evaluated_get(b.context.evaluated_depsgraph_get()).data
    def read(field):
        data=np.empty(len(mesh.vertices)*3,'f')
        mesh.vertices.foreach_get(field,data)
        return data.reshape(-1,3)@np.array(o.matrix_world.to_3x3(),'f').T
    v=read('co')+np.array(o.matrix_world.translation,'f')
    sk=np.array([[r.matrix_world@p.head,r.matrix_world@p.tail] for p in bones if p.name.startswith('DEF') or p.name=='Head'])
    print(j,v.min(0),v.max(0))
    np.savez(out/f'frame{j}.npz',v=v,n=read('normal'),sk=sk)
