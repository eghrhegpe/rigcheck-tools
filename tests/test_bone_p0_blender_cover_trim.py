# -*- coding: utf-8 -*-
"""test_bone_p0_blender_cover_trim.py — 骨架工具族审查 P1/P0 的合成缺陷注入回归（cover / trim）。

  1) bone_cover：骨段外 40mm 的环不再算覆盖（旧轴向容差 ±50mm）；FAR 半径相对门限可达；
     coverage_field（骨轴×方位角）落盘；满圈 COVERED / 无点 EXPOSED / 3/4 圈 PARTIAL / 半径 50mm→FAR；
  2) bone_trim：安全契约——有子骨拒绝 rc=2 不产物；同路径拒绝（原文件不变）；只收短（变长跳过）；
     修改前后验证（matrix_local/头/朝向/骨长/蒙皮形变）；导出保留已有动画。
Blender 不在时 SKIP（blender_path.try_find）。
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from infrastructure.registry.blender_path import try_find  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BONE = ROOT / "bone"

_MAKE_CT = r'''
import bpy, sys, math
args = sys.argv[sys.argv.index('--')+1:]
outdir = args[0]

def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad); sc.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    return sc, ad, arm

def mk(ad, name, h, t, parent=None):
    eb = ad.edit_bones.new(name); eb.head = h; eb.tail = t
    if parent: eb.parent = ad.edit_bones[parent]
    return eb

# ---- cover fixture
sc, ad, arm = reset()
mk(ad, 'DEF-thigh.L', (0.0,0,0.05), (0.0,0,0.25))
mk(ad, 'DEF-shin.L',  (0.6,0,0.05), (0.6,0,0.25))
mk(ad, 'DEF-foot.L',  (1.2,0,0.05), (1.2,0,0.25))
mk(ad, 'DEF-toe.L',   (1.8,0,0.05), (1.8,0,0.15))
mk(ad, 'DEF-f_index.01.L', (2.4,0,0.0), (2.4,0,0.12))
mk(ad, 'DEF-thumb.01.L', (3.0,0,0.0), (3.0,0,0.03))   # 30mm 短骨：第二轮 MIN_LEN 40→10 后才判得到
bpy.ops.object.mode_set(mode='OBJECT')
def mesh_at(x0, radius, zs, a0=0.0, a1=2*math.pi, nseg=48):
    vs = []
    for z in zs:
        for i in range(nseg):
            a = a0 + (a1-a0)*i/nseg
            vs.append((x0 + radius*math.cos(a), radius*math.sin(a), z))
    me = bpy.data.meshes.new('m'); me.from_pydata(vs, [], [])
    ob = bpy.data.objects.new('m', me); sc.collection.objects.link(ob)
    ob.modifiers.new('Armature', 'ARMATURE').object = arm
    return ob
mesh_at(0.0, 0.05, [0.02,0.08,0.14,0.20,0.26,0.30])
mesh_at(1.2, 0.05, [0.08,0.14,0.2,0.26], a0=-math.pi/2, a1=math.pi)
mesh_at(1.8, 0.05, [0.06,0.12,0.18])
vs=[(2.4 + 0.01*math.cos((i+0.5)*2*math.pi/12), 0.01*math.sin((i+0.5)*2*math.pi/12), -0.04) for i in range(12)]
me = bpy.data.meshes.new('ring'); me.from_pydata(vs, [], [])
ob = bpy.data.objects.new('ring', me); sc.collection.objects.link(ob)
ob.modifiers.new('Armature', 'ARMATURE').object = arm
# 30mm 短骨中段的一整圈（48 点铺满 24 个方位桶，半径 12mm 落在门限内）
vs=[(3.0 + 0.012*math.cos((i+0.5)*2*math.pi/48), 0.012*math.sin((i+0.5)*2*math.pi/48), 0.015) for i in range(48)]
me = bpy.data.meshes.new('thumb_ring'); me.from_pydata(vs, [], [])
ob = bpy.data.objects.new('thumb_ring', me); sc.collection.objects.link(ob)
ob.modifiers.new('Armature', 'ARMATURE').object = arm
bpy.ops.wm.save_as_mainfile(filepath=outdir + '/cover.blend')

# ---- trim fixtures（安全版 / 带子骨的不安全版）
for unsafe in (False, True):
    sc, ad, arm = reset()
    mk(ad, 'DEF-spine', (0,0,0.85), (0,0,0.95))
    mk(ad, 'DEF-upper_arm.L', (0.15,0,1.2), (0.35,0,1.2))
    mk(ad, 'DEF-upper_arm.R', (-0.15,0,1.2), (-0.35,0,1.2))
    mk(ad, 'DEF-shoulder.L', (0.05,0,1.2), (0.25,0,1.2))
    mk(ad, 'DEF-shoulder.R', (-0.05,0,1.2), (-0.25,0,1.2))
    mk(ad, 'DEF-breast.L', (0.04,0,1.1), (0.04,0,1.3))
    mk(ad, 'DEF-breast.R', (-0.04,0,1.1), (-0.04,0,1.3))
    mk(ad, 'DEF-thigh.L', (0.08,0,0.8), (0.08,0,0.5))
    mk(ad, 'DEF-thigh.R', (-0.08,0,0.8), (-0.08,0,0.5))
    mk(ad, 'DEF-pelvis.L', (0.08,0,0.75), (0.08,0,0.95))
    mk(ad, 'DEF-pelvis.R', (-0.08,0,0.75), (-0.08,0,0.95))
    if unsafe:
        mk(ad, 'DEF-forearm.L', (0.3,0,1.2), (0.5,0,1.2), parent='DEF-shoulder.L')
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.mesh.primitive_cube_add(size=0.4, location=(0,0,0.9))
    ob = bpy.context.object; ob.name = 'Body'
    vg = ob.vertex_groups.new(name='DEF-spine'); vg.add(list(range(len(ob.data.vertices))), 1.0, 'REPLACE')
    ob.modifiers.new('Armature', 'ARMATURE').object = arm
    pb = arm.pose.bones['DEF-spine']; pb.rotation_mode = 'XYZ'
    pb.rotation_euler = (0,0,0); pb.keyframe_insert('rotation_euler', frame=1)
    pb.rotation_euler = (0.2,0,0); pb.keyframe_insert('rotation_euler', frame=10)
    fn = outdir + ('/trim_unsafe.glb' if unsafe else '/trim_ok.glb')
    bpy.ops.export_scene.gltf(filepath=fn, export_format='GLB', export_animations=True)
print('CT_DONE')
'''

_PROBE_ACTIONS = r'''
import bpy, sys
p = sys.argv[sys.argv.index('--')+1]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=p)
print('ACTIONS %d' % len(bpy.data.actions))
'''

_PLAN_TRIM_UNIT = r'''
import sys
sys.path.insert(0, sys.argv[sys.argv.index('--')+1])
from mathutils import Vector
from bone import bone_trim as bt
class FB:
    def __init__(self, name, h, t, parent=None, children=()):
        self.name = name
        self.head_local = Vector(h); self.tail_local = Vector(t)
        self.parent = parent; self.children = list(children)
par = FB('DEF-spine', (0,0,0),(0,0,1))
def mk(name, h, t, **kw):
    return FB(name, h, t, **kw)
B = {
    'DEF-upper_arm.L': mk('DEF-upper_arm.L', (0.15,0,1.2),(0.35,0,1.2)),
    'DEF-upper_arm.R': mk('DEF-upper_arm.R', (-0.15,0,1.2),(-0.35,0,1.2)),
    'DEF-thigh.L': mk('DEF-thigh.L', (0.08,0,0.8),(0.08,0,0.5)),
    'DEF-thigh.R': mk('DEF-thigh.R', (-0.08,0,0.8),(-0.08,0,0.5)),
    'DEF-breast.L': mk('DEF-breast.L', (0.04,0,1.1),(0.04,0,1.3)),
    'DEF-breast.R': mk('DEF-breast.R', (-0.04,0,1.1),(-0.04,0,1.3)),
    'DEF-shoulder.L': mk('DEF-shoulder.L', (0.05,0,1.2),(0.05,0,1.25)),          # 旧长 0.05 < 目标 0.15 → 变长，跳过
    'DEF-shoulder.R': mk('DEF-shoulder.R', (-0.05,0,1.2),(-0.05,0,1.5)),        # 0.30 → 收短
    'DEF-pelvis.L': mk('DEF-pelvis.L', (0.08,0,0.75),(0.08,0,0.95)),            # 0.20 → 0.08
    'DEF-pelvis.R': mk('DEF-pelvis.R', (-0.08,0,0.75),(-0.08,0,0.95), parent=par, children=[par]),  # 有父/子 → 拒绝
}
plan, skipped, violations = bt.plan_trim(B)
print('PLAN', sorted(plan))
print('SKIP', [x[0] for x in skipped])
print('VIOL', len(violations), any('DEF-pelvis.R' in v for v in violations))
'''


class BoneP0BlenderCoverTrim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            raise unittest.SkipTest("blender not found")

    def _script(self, tmp, text, name):
        p = Path(tmp) / name
        p.write_text(text, encoding="utf-8")
        return p

    def _blender(self, tmp, script, args=(), expect=0, blend=None):
        script = script if isinstance(script, Path) else self._script(
            tmp, script, "fx_%d.py" % len(list(Path(tmp).glob("fx_*.py"))))
        cmd = [self.exe, "-b"]
        cmd += [str(blend)] if blend is not None else ["--factory-startup"]
        cmd += ["--python-exit-code", "1", "-P", str(script)]
        if args:
            cmd += ["--"] + [str(a) for a in args]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        out = r.stdout + "\n" + r.stderr
        if expect is not None:
            self.assertEqual(r.returncode, expect, out[-2500:])
        return out

    def _build(self, tmp):
        out = self._blender(tmp, _MAKE_CT, args=[tmp])
        self.assertIn("CT_DONE", out)
        return Path(tmp) / "cover.blend", Path(tmp) / "trim_ok.glb", Path(tmp) / "trim_unsafe.glb"

    def test_cover_margin_far_and_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            cover, _ok, _bad = self._build(tmp)
            j = Path(tmp) / "cover.json"
            self._blender(tmp, BONE / "bone_cover.py", args=["--out", j], blend=cover)
            rows = {r["bone"]: r for r in json.loads(j.read_text(encoding="utf-8"))["bones"]}
            self.assertEqual(rows["DEF-thigh.L"]["verdict"], "COVERED")
            self.assertEqual(rows["DEF-shin.L"]["verdict"], "EXPOSED")
            self.assertEqual(rows["DEF-foot.L"]["verdict"], "PARTIAL")
            self.assertEqual(rows["DEF-toe.L"]["verdict"], "FAR", rows["DEF-toe.L"])
            # 反例：12 顶点全在骨起点后方 40mm → 0 覆盖（旧版 ±50mm 容差给 1.0）
            self.assertEqual(rows["DEF-f_index.01.L"]["cover"], 0.0, rows["DEF-f_index.01.L"])
            self.assertEqual(rows["DEF-f_index.01.L"]["verdict"], "EXPOSED")
            self.assertEqual(len(rows["DEF-thigh.L"]["slice_cover"]), 3)
            self.assertIn("slice_min", rows["DEF-thigh.L"])
            # 第二轮：30mm 指骨被包满 → COVERED（旧 MIN_LEN_MM=40 直接 THIN_BONE 跳过整类指骨）
            th = rows["DEF-thumb.01.L"]
            self.assertEqual(th["verdict"], "COVERED", th)
            self.assertEqual(th["cover"], 1.0, th)
            self.assertAlmostEqual(th["len_mm"], 30.0, delta=0.5)

    def test_trim_safety_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            _cover, ok_glb, unsafe_glb = self._build(tmp)
            out_glb = Path(tmp) / "trim_out.glb"
            log = self._blender(tmp, BONE / "bone_trim.py",
                                args=["--glb", ok_glb, "--out", out_glb, "--apply"])
            self.assertIn("TRIMMED_OK 6", log)
            self.assertTrue(out_glb.exists())
            act = self._blender(tmp, _PROBE_ACTIONS, args=[out_glb])
            self.assertIn("ACTIONS 1", act, "导出必须保留已有动画（旧版 export_animations=False 会丢）")

            out2 = Path(tmp) / "trim_bad_out.glb"
            log2 = self._blender(tmp, BONE / "bone_trim.py",
                                 args=["--glb", unsafe_glb, "--out", out2, "--apply"], expect=2)
            self.assertIn("TRIM_REFUSED", log2)
            self.assertFalse(out2.exists())

            same = Path(tmp) / "trim_same.glb"
            same.write_bytes(ok_glb.read_bytes())
            before = same.read_bytes()
            log3 = self._blender(tmp, BONE / "bone_trim.py",
                                 args=["--glb", same, "--out", same, "--apply"], expect=2)
            self.assertIn("TRIM_REFUSED", log3)
            self.assertEqual(before, same.read_bytes(), "同路径被拒后不得改动原文件")

            unit = self._blender(tmp, _PLAN_TRIM_UNIT, args=[ROOT])
            self.assertIn("PLAN ['DEF-breast.L', 'DEF-breast.R', 'DEF-pelvis.L', 'DEF-shoulder.R']", unit, unit)
            self.assertIn("SKIP ['DEF-shoulder.L']", unit, unit)
            self.assertIn("VIOL 1 True", unit, unit)


if __name__ == "__main__":
    unittest.main()