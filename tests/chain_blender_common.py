# -*- coding: utf-8 -*-
"""chain_blender_common.py — Chain 整改 Blender 夹具测试的公共启动器与夹具脚本。

（非 test_ 前缀：不被 testrun 当测试文件；供 test_chain_p0_blender / test_chain_p1_blender /
 test_chain_gap_blender 复用。Blender 不在时子类 setUpClass SKIP。）
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from infrastructure.registry.blender_path import try_find  # noqa: E402


def _json_after(text, marker):
    for line in text.splitlines():
        if line.startswith(marker + " "):
            return json.loads(line[len(marker) + 1:])
        if line == marker:
            return {}
    raise AssertionError("missing %s in output:\n%s" % (marker, text[-2500:]))


_MAKE_PARENT = r'''
import bpy, sys
argv = sys.argv[sys.argv.index('--') + 1:]
out, mode = argv[0], argv[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad)
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
eb = ad.edit_bones
g3 = eb.new('G03_L'); g3.head = (0, 0, 0); g3.tail = (0, 0, 0.1)
g4 = eb.new('G04_L'); g4.head = (0.02, 0, 0.05); g4.tail = (0.06, 0, 0.05); g4.parent = g3
g5 = eb.new('G05_L'); g5.head = (0.02, 0, 0.08); g5.tail = (0.06, 0, 0.08)
g5.parent = g4 if mode == 'serial' else g3
bpy.ops.object.mode_set(mode='OBJECT')
bpy.ops.wm.save_as_mainfile(filepath=out)
'''

_RUN_PARENT = r'''
import bpy, sys, json
ROOT = %r
sys.path.insert(0, ROOT)
from chain import chain_parent_audit as M
argv = sys.argv[sys.argv.index('--') + 1:]
blend, extra = argv[0], argv[1:]
NAMES = ['G03_L', 'G04_L', 'G05_L']
REF = {'G03_L': '', 'G04_L': 'G03_L', 'G05_L': 'G03_L'}
M._ref = lambda pmx: dict(REF)
M._from_tags = lambda path: (list(NAMES), {}, {'tags': [{'joints': list(NAMES)}],
                                               'chain_parent_audit': {'impulse_bone': 'G03_L',
                                                                      'fork': ['G04_L', 'G05_L']}})
rc = M.main([blend, 'fake.pmx', '--tags', 'fake.json'] + list(extra))
print('RESULT_RC %%d' %% rc)
raise SystemExit(rc)
'''

_MAKE_PRUNE = r'''
import bpy, sys
out = sys.argv[sys.argv.index('--') + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad)
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
eb = ad.edit_bones
def mk(n, h, t, p=None):
    b = eb.new(n); b.head = h; b.tail = t
    if p: b.parent = eb[p]
mk('DEF-root', (0, 0, 0), (0, 0, 0.1))
mk('h01_1', (0, 0, 0.1), (0, 0, 0.2), 'DEF-root')
mk('h01_2', (0, 0, 0.2), (0, 0, 0.3), 'h01_1')
mk('h01_3', (0, 0, 0.3), (0, 0, 0.4), 'h01_2')
mk('h02_1', (0.1, 0, 0.1), (0.1, 0, 0.2), 'DEF-root')
mk('h02_2', (0.1, 0, 0.2), (0.1, 0, 0.3), 'h02_1')
mk('h03_1', (0.2, 0, 0.1), (0.2, 0, 0.2), 'DEF-root')
mk('h04_1', (0.3, 0, 0.1), (0.3, 0, 0.2), 'DEF-root')
bpy.ops.object.mode_set(mode='OBJECT')
pb = arm.pose.bones['DEF-root']
c = pb.constraints.new('COPY_LOCATION'); c.target = arm; c.subtarget = 'h03_1'
# 外部对象指向 h04_1 的约束：被引用的模式骨也必须保活（旧版只扫骨架自身约束会漏）
ext = bpy.data.objects.new('ext_target', None); bpy.context.scene.collection.objects.link(ext)
ec = ext.constraints.new('COPY_LOCATION'); ec.target = arm; ec.subtarget = 'h04_1'
me = bpy.data.meshes.new('body'); me.from_pydata([(0, 0, 0.1), (0, 0, 0.35)], [(0, 1)], []); me.update()
ob = bpy.data.objects.new('body', me); bpy.context.scene.collection.objects.link(ob)
ob.parent = arm
mod = ob.modifiers.new('Armature', 'ARMATURE'); mod.object = arm
ob.vertex_groups.new(name='h01_3').add([1], 1.0, 'REPLACE')
ob.vertex_groups.new(name='DEF-root').add([0], 1.0, 'REPLACE')
bpy.ops.wm.save_as_mainfile(filepath=out)
'''

_PROBE_BONES = r'''
import bpy, sys, json
print('BONES ' + json.dumps(sorted(b.name for b in [o for o in bpy.data.objects if o.type == 'ARMATURE'][0].data.bones)))
'''

_MAKE_GATE = r'''
import bpy, sys
argv = sys.argv[sys.argv.index('--') + 1:]
out, mode = argv[0], argv[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad)
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
eb = ad.edit_bones
if mode in ('good', 'mixed', 'stretch'):
    for i in range(6):
        b = eb.new('DEF-spine.%03d' % (i + 1)); b.head = (0, 0, 0.05 * i); b.tail = (0, 0, 0.05 * (i + 1))
bpy.ops.object.mode_set(mode='OBJECT')
if mode in ('good', 'mixed'):
    zs = [0.025 + 0.05 * i for i in range(6)]
    verts = [(0.0, 0.0, z) for z in zs] + [(0.02, 0.0, z) for z in zs]
    faces = [(i, i + 1, 6 + i + 1, 6 + i) for i in range(5)]
elif mode == 'stretch':
    # 复刻真实 koharu8k 肩/背权重断层：2mm 短边两端点分别挂 spine.001 / spine.006，
    # 链弯 10° 时两端相对位移数毫米 → p999 拉伸比远超 limit，必须 FAIL SKIN
    verts = [(0.05, 0.0, 0.1), (0.052, 0.0, 0.1), (0.05, 0.05, 0.1)]
    faces = [(0, 1, 2)]
else:
    # 极小三角形：边全部 < MIN_EDGE(2mm) → 导出仍在，但没有任何有效样本边
    verts = [(0.0, 0.0, 0.1), (0.0005, 0.0, 0.1), (0.0, 0.0005, 0.1)]
    faces = [(0, 1, 2)]
me = bpy.data.meshes.new('body'); me.from_pydata(verts, [], faces); me.update()
ob = bpy.data.objects.new('body', me); bpy.context.scene.collection.objects.link(ob)
ob.parent = arm
mod = ob.modifiers.new('Armature', 'ARMATURE'); mod.object = arm
if mode in ('good', 'mixed'):
    for i in range(6):
        g = ob.vertex_groups.new(name='DEF-spine.%03d' % (i + 1))
        g.add([i, 6 + i], 1.0, 'REPLACE')
elif mode == 'stretch':
    ob.vertex_groups.new(name='DEF-spine.001').add([0], 1.0, 'REPLACE')
    ob.vertex_groups.new(name='DEF-spine.006').add([1, 2], 1.0, 'REPLACE')
if mode == 'mixed':
    # 另一类（cloth）只有 0.5mm 极小三角：网格在、有效边 0 → 该类零证据必须计入 NO_EVIDENCE
    cme = bpy.data.meshes.new('cloth_tiny')
    cme.from_pydata([(0.1, 0.0, 0.1), (0.1005, 0.0, 0.1), (0.1, 0.0005, 0.1)], [], [(0, 1, 2)]); cme.update()
    cob = bpy.data.objects.new('cloth_tiny', cme); bpy.context.scene.collection.objects.link(cob)
    cob.parent = arm
    cm = cob.modifiers.new('Armature', 'ARMATURE'); cm.object = arm
    cob.vertex_groups.new(name='DEF-spine.001').add([0, 1, 2], 1.0, 'REPLACE')
bpy.ops.wm.save_as_mainfile(filepath=out)
'''

_MAKE_SEAMS = r'''
import bpy, sys
out = sys.argv[sys.argv.index('--') + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad)
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
eb = ad.edit_bones
prev = None
for i in range(6):
    b = eb.new('DEF-spine.%03d' % (i + 1)); b.head = (0, 0, 0.05 * i); b.tail = (0, 0, 0.05 * (i + 1))
    if prev is not None:
        b.parent = prev
    prev = b
bpy.ops.object.mode_set(mode='OBJECT')
def quad(name, x0, x1, bone):
    vs = [(x0, 0.0, 0.0), (x1, 0.0, 0.0), (x1, 0.0, 0.05), (x0, 0.0, 0.05)]
    me = bpy.data.meshes.new(name); me.from_pydata(vs, [], [(0, 1, 2, 3)]); me.update()
    ob = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(ob)
    ob.parent = arm
    m = ob.modifiers.new('Armature', 'ARMATURE'); m.object = arm
    g = ob.vertex_groups.new(name=bone); g.add([0, 1, 2, 3], 1.0, 'REPLACE')
    return ob
quad('skin_A', -0.1, 0.0, 'DEF-spine.001')
quad('cloth_B', 0.0, 0.1, 'DEF-spine.002')
bpy.ops.wm.save_as_mainfile(filepath=out)
'''

_MAKE_GAP = r'''
import bpy, sys
argv = sys.argv[sys.argv.index('--') + 1:]
out, mode = argv[0], argv[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad)
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
eb = ad.edit_bones
for sx, side in ((-0.1, 'L'), (0.1, 'R')):
    if mode == 'left_only' and side == 'R':
        continue
    t = eb.new('DEF-thigh.' + side); t.head = (sx, 0, 0.9); t.tail = (sx, 0, 0.5)
    s = eb.new('DEF-shin.' + side); s.head = (sx, 0, 0.5); s.tail = (sx, 0, 0.1); s.parent = t
    f = eb.new('DEF-foot.' + side); f.head = (sx, 0, 0.1); f.tail = (sx, 0.05, 0.05); f.parent = s
bpy.ops.object.mode_set(mode='OBJECT')
def box(name, x0, x1, y0, y1, z0, z1):
    vs = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
          (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    fs = [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    me = bpy.data.meshes.new(name); me.from_pydata(vs, [], fs); me.update()
    ob = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(ob)
    ob.parent = arm
    m = ob.modifiers.new('Armature', 'ARMATURE'); m.object = arm
    return ob
zs = [0.0, 0.1, 0.5, 0.9]
# wide：宽腿件（lat≈0.32m / span 0.9m，lat>0.084H 但 lat/span=0.36）——
# 复刻真实 lenag6t3 的 leg_L_material（lat=0.121H, span=0.386H, lat/span=0.31），旧横向阈值会漏检
vx0, vx1 = (-0.30, 0.02) if mode == 'wide' else (-0.16, -0.04)
vs = []
for z in zs:
    vs += [(vx0, -0.05, z), (vx1, -0.05, z), (vx1, 0.05, z), (vx0, 0.05, z)]
fs = []
for i in range(len(zs) - 1):
    a, b = i * 4, (i + 1) * 4
    for k in range(4):
        fs.append((a + k, a + (k + 1) % 4, b + (k + 1) % 4, b + k))
fs += [(0, 1, 2, 3), (len(vs) - 4, len(vs) - 3, len(vs) - 2, len(vs) - 1)]
me = bpy.data.meshes.new('legskin'); me.from_pydata(vs, [], fs); me.update()
leg = bpy.data.objects.new('legskin', me); bpy.context.scene.collection.objects.link(leg)
leg.parent = arm
m = leg.modifiers.new('Armature', 'ARMATURE'); m.object = arm
box('torso', -0.25, 0.25, -0.1, 0.1, 0.9, 1.8)
box('armbox', 0.25, 0.29, -0.05, 0.05, 1.0, 1.6)   # 像长件但远离腿链：应 SKIP 而不是空 want 假绿
if mode in ('full', 'missing_foot', 'left_only', 'wide'):
    names = ['DEF-thigh.L', 'DEF-shin.L'] + ([] if mode == 'missing_foot' else ['DEF-foot.L'])
    for n in names:
        leg.vertex_groups.new(name=n).add(list(range(len(vs))), 1.0, 'REPLACE')
bpy.ops.wm.save_as_mainfile(filepath=out)
'''

_MAKE_WHOLE = r'''
# 全身单件：高 1.0H、横向 0.5m（>0.084H 但 lat/span≈0.28 会被细长度通道放进来），
# 权重只挂 L 腿三骨。不是单肢件，必须排除成 NO_EVIDENCE 而不是当成腿件 PASS/FAIL。
import bpy, sys
argv = sys.argv[sys.argv.index('--') + 1:]
out = argv[0]
bpy.ops.wm.read_factory_settings(use_empty=True)
ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad)
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
eb = ad.edit_bones
for sx, side in ((-0.1, 'L'), (0.1, 'R')):
    t = eb.new('DEF-thigh.' + side); t.head = (sx, 0, 0.9); t.tail = (sx, 0, 0.5)
    s = eb.new('DEF-shin.' + side); s.head = (sx, 0, 0.5); s.tail = (sx, 0, 0.1); s.parent = t
    f = eb.new('DEF-foot.' + side); f.head = (sx, 0, 0.1); f.tail = (sx, 0.05, 0.05); f.parent = s
bpy.ops.object.mode_set(mode='OBJECT')
x0, x1, y0, y1, z0, z1 = -0.25, 0.25, -0.1, 0.1, 0.0, 1.8
vs = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
      (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
fs = [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
me = bpy.data.meshes.new('wholebody'); me.from_pydata(vs, [], fs); me.update()
ob = bpy.data.objects.new('wholebody', me); bpy.context.scene.collection.objects.link(ob)
ob.parent = arm
m = ob.modifiers.new('Armature', 'ARMATURE'); m.object = arm
for n in ('DEF-thigh.L', 'DEF-shin.L', 'DEF-foot.L'):
    ob.vertex_groups.new(name=n).add(list(range(len(vs))), 1.0, 'REPLACE')
bpy.ops.wm.save_as_mainfile(filepath=out)
'''

_MAKE_OTHER = r'''
import bpy, sys
out = sys.argv[sys.argv.index('--') + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad)
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
b = ad.edit_bones.new('DEF-thigh.L'); b.head = (0, 0, 0.9); b.tail = (0, 0, 0.5)
bpy.ops.object.mode_set(mode='OBJECT')
me = bpy.data.meshes.new('otherbox'); me.from_pydata([(0, 0, 0), (0.1, 0, 0), (0, 0.1, 0.1)], [], []); me.update()
ob = bpy.data.objects.new('otherbox', me); bpy.context.scene.collection.objects.link(ob)
bpy.ops.wm.save_as_mainfile(filepath=out)
'''

_MAKE_COV = r'''
import bpy, sys
out = sys.argv[sys.argv.index('--') + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad)
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
eb = ad.edit_bones
for sx, side in ((-0.1, 'L'), (0.1, 'R')):
    t = eb.new('DEF-thigh.' + side); t.head = (sx, 0, 0.9); t.tail = (sx, 0, 0.5)
    s = eb.new('DEF-shin.' + side); s.head = (sx, 0, 0.5); s.tail = (sx, 0, 0.1); s.parent = t
    f = eb.new('DEF-foot.' + side); f.head = (sx, 0, 0.1); f.tail = (sx, 0.05, 0.05); f.parent = s
bpy.ops.object.mode_set(mode='OBJECT')
offset = (0.3, 0.1, 0.2)          # 网格对象带位移：验证空间转换
world = [(-0.1, 0, 0.500), (-0.1, 0, 0.502), (-0.1, 0, 0.504),
         (-0.1, 0, 0.20), (-0.1, 0, 0.30), (-0.1, 0, 0.70), (-0.1, 0, 0.80), (-0.1, 0, 0.85)]
local = [(x - offset[0], y - offset[1], z - offset[2]) for x, y, z in world]
me = bpy.data.meshes.new('body'); me.from_pydata(local, [], []); me.update()
ob = bpy.data.objects.new('body', me); bpy.context.scene.collection.objects.link(ob)
ob.location = offset
ob.parent = arm
m = ob.modifiers.new('Armature', 'ARMATURE'); m.object = arm
gt = ob.vertex_groups.new(name='DEF-thigh.L'); gs = ob.vertex_groups.new(name='DEF-shin.L')
gt.add([0], 1.0, 'REPLACE')
gt.add([1], 0.5, 'REPLACE'); gs.add([1], 0.5, 'REPLACE')
# v2 = 关节带内完全无权重
gt.add([3, 4, 5], 1.0, 'REPLACE')
gs.add([6, 7], 1.0, 'REPLACE')
bpy.ops.wm.save_as_mainfile(filepath=out)
'''

_MAKE_SCAN = r'''
import bpy, sys
out = sys.argv[sys.argv.index('--') + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad)
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
eb = ad.edit_bones
b = eb.new('DEF-shin.L'); b.head = (0, 0, 0.45); b.tail = (0, 0, 0.25)
b2 = eb.new('DEF-shin.L.001'); b2.head = (0, 0, 0.25); b2.tail = (0, 0, 0.05); b2.parent = b
b3 = eb.new('DEF-toe.L'); b3.head = (0, 0, 0.02); b3.tail = (0, 0.05, 0.02)
bpy.ops.object.mode_set(mode='OBJECT')
me = bpy.data.meshes.new('body'); me.from_pydata([(0, 0, 0.35), (0, 0, 0.42), (0, 0, 0.15), (0, 0, 0.20)], [(0, 1), (2, 3)], []); me.update()
ob = bpy.data.objects.new('body', me); bpy.context.scene.collection.objects.link(ob)
ob.parent = arm
m = ob.modifiers.new('Armature', 'ARMATURE'); m.object = arm
ob.vertex_groups.new(name='DEF-shin.L').add([0, 1, 2, 3], 1.0, 'REPLACE')
bpy.ops.wm.save_as_mainfile(filepath=out)
'''

_MAKE_BONES = r'''
import bpy, sys
out = sys.argv[sys.argv.index('--') + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad)
arm.location = (0.5, 0.0, 0.0)          # 骨架对象带位移：验证世界↔局部空间转换
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
b = ad.edit_bones.new('DEF-root'); b.head = (0, 0, 0); b.tail = (0, 0, 0.1)
bo = ad.edit_bones.new('DEF-old'); bo.head = (0, 0, 0.2); bo.tail = (0, 0, 0.3)
bpy.ops.object.mode_set(mode='OBJECT')
me = bpy.data.meshes.new('Torpedo')
# 网格对象再带位移：世界坐标 = 0.5 + local_x；两个顶点世界 (0.5,0,0.25) / (0.5,0,0.55)
me.from_pydata([(0.2, 0, 0.25), (0.2, 0, 0.55)], [(0, 1)], []); me.update()
ob = bpy.data.objects.new('Torpedo', me); bpy.context.scene.collection.objects.link(ob)
ob.location = (0.3, 0.0, 0.0)
ob.parent = arm
m = ob.modifiers.new('Armature', 'ARMATURE'); m.object = arm
ob.vertex_groups.new(name='DEF-root').add([0, 1], 1.0, 'REPLACE')
ob.vertex_groups.new(name='DEF-old').add([0, 1], 0.35, 'REPLACE')
ob.vertex_groups.new(name='pin_mask').add([0, 1], 0.5, 'REPLACE')
bpy.ops.wm.save_as_mainfile(filepath=out)
'''

_RUN_BONES = r'''
import bpy, sys, json
ROOT = %r
sys.path.insert(0, ROOT)
from mathutils import Vector
from chain import chain_bones as B
arm = bpy.data.objects['Rig']
REF = {
    'G01': (Vector((0.5, 0, 0.1)), Vector((0.5, 0, 0.2)), Vector((0, 0, 1)), 'DEF-root'),
    'G02': (Vector((0.5, 0, 0.2)), Vector((0.5, 0, 0.4)), Vector((1, 0, 0)), 'G01'),
    'G03': (Vector((0.5, 0, 0.4)), Vector((0.5, 0, 0.6)), Vector((1, 0, 0)), 'G01'),
}
made = B.create_chain_bones(arm, REF, [['G02', 'G03', 'G01']], {'DEF-root': 'DEF-root'})
par = {b.name: (b.parent.name if b.parent else '') for b in arm.data.bones}
heads = {n: [round(x, 3) for x in arm.data.bones[n].head_local] for n in ('G01', 'G02', 'G03')}
z2 = [round(x, 3) for x in arm.data.bones['G02'].z_axis]
try:
    B.create_chain_bones(arm, REF, [['G02', 'G03', 'G01']], {'DEF-root': 'DEF-root'})
    refused = False
except SystemExit as e:
    refused = 'CHAIN-EXISTS' in str(e)
ob = bpy.data.objects['Torpedo']
counts = B.bind_part(ob, arm, made, REF, ['G02', 'G03'])
w = {str(v.index): {ob.vertex_groups[g.group].name: round(g.weight, 3) for g in v.groups if g.weight > 0}
     for v in ob.data.vertices}
print('RESULT ' + json.dumps({'made': made, 'par': par, 'heads': heads, 'z2': z2,
                              'refused': refused, 'counts': counts, 'weights': w}))
'''


class ChainBlenderBase(unittest.TestCase):
    """公共夹具启动器：_script 写临时脚本、_run 起真 Blender 并按 --python-exit-code 校验 rc。"""
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            raise unittest.SkipTest("blender not found")

    def _script(self, tmp, text, name):
        p = Path(tmp) / name
        p.write_text(text, encoding="utf-8")
        return p

    def _run(self, tmp, script, args=(), blend=None, expect=0, exit_code=2):
        cmd = [self.exe, "-b"]
        cmd.append(str(blend) if blend is not None else "--factory-startup")
        cmd += ["--python-exit-code", str(exit_code), "-P", str(script)]
        if args:
            cmd += ["--"] + [str(a) for a in args]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        out = r.stdout + "\n" + r.stderr
        if expect is not None:
            self.assertEqual(r.returncode, expect, "rc=%d\n%s" % (r.returncode, out[-2500:]))
        return r.returncode, out

    # ---------------- parent_audit ----------------
