# -*- coding: utf-8 -*-
"""test_p1_blender.py — 用真 Blender 合成夹具回归 P1 的静默失效/写半截修复。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from infrastructure.registry.blender_path import try_find  # noqa: E402

_MAKE_TOE = r'''
import bpy, sys
out = sys.argv[sys.argv.index('--') + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
armd = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', armd)
sc.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm; bpy.ops.object.mode_set(mode='EDIT')
for s, y in (('L', 0.0), ('R', 1.0)):
    b = armd.edit_bones.new('DEF-foot.' + s)
    b.head = (0, y, 0); b.tail = (0.05, y, 0)
bpy.ops.object.mode_set(mode='OBJECT')
# >1000 顶点以过脚本的网格筛选门槛；世界坐标故意加平移，专抓局部/世界混用
verts = [(0.048, 0, 0)] + [(0.0, 0.0, 0.2)] * 1000
me = bpy.data.meshes.new('Mesh'); me.from_pydata(verts, [], []); me.update()
ob = bpy.data.objects.new('Mesh', me); sc.collection.objects.link(ob)
ob.location = (10.0, 0.0, 0.0)
for s in ('L', 'R'):
    vg = ob.vertex_groups.new(name='DEF-foot.' + s)
    if s == 'L':
        vg.add([0], 1.0, 'REPLACE')
bpy.ops.wm.save_as_mainfile(filepath=out)
print('MADE_OK')
'''

_MAKE_ALIGN = r'''
import bpy, sys
out = sys.argv[sys.argv.index('--') + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
armd = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', armd)
sc.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm; bpy.ops.object.mode_set(mode='EDIT')
b = armd.edit_bones.new('DEF-hand.L'); b.head = (-0.2, 0, 1.0); b.tail = (-0.35, 0, 1.0)
bpy.ops.object.mode_set(mode='OBJECT')
me = bpy.data.meshes.new('Mesh'); me.from_pydata([(-0.3, 0, 1.0), (0, 0, 0), (0, 0, 1)], [], [(0, 1, 2)]); me.update()
ob = bpy.data.objects.new('Mesh', me); sc.collection.objects.link(ob)
bpy.ops.wm.save_as_mainfile(filepath=out)
print('MADE_OK')
'''

_MAKE_TEXTURE = r'''
import bpy, sys
out = sys.argv[sys.argv.index('--') + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
armd = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', armd)
sc.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm; bpy.ops.object.mode_set(mode='EDIT')
b = armd.edit_bones.new('DEF-root'); b.head = (0, 0, 0); b.tail = (0, 0, 0.1)
bpy.ops.object.mode_set(mode='OBJECT')
me = bpy.data.meshes.new('Mesh'); me.from_pydata([(0, 0, 0), (0.1, 0, 0), (0, 0.1, 0)], [], [(0, 1, 2)]); me.update()
ob = bpy.data.objects.new('Mesh', me); sc.collection.objects.link(ob)
mod = ob.modifiers.new('Armature', 'ARMATURE'); mod.object = arm
img = bpy.data.images.new('missing_tex', 4, 4)
img.source = 'FILE'; img.filepath = '/definitely/missing/tex.png'; img.use_fake_user = True
bpy.ops.wm.save_as_mainfile(filepath=out)
print('MADE_OK')
'''

_PROBE_ARM = r'''
import bpy, json, sys
blend = sys.argv[sys.argv.index('--') + 1]
bpy.ops.wm.open_mainfile(filepath=blend)
arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]
print('ARM ' + json.dumps([list(r) for r in arm.matrix_world]))
'''


class P1Blender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            raise unittest.SkipTest("blender not found")

    def _write(self, tmp, text, name):
        p = Path(tmp) / name
        p.write_text(text, encoding='utf-8')
        return p

    def _blender(self, tmp, script, args=(), blend=None):
        script = script if isinstance(script, Path) else Path(script)
        cmd = [self.exe, '-b']
        cmd.append(str(blend) if blend is not None else '--factory-startup')
        cmd += ['-P', str(script)]
        if args:
            cmd += ['--'] + [str(a) for a in args]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        return subprocess.CompletedProcess(r.args, r.returncode, r.stdout + '\n' + r.stderr, '')

    def test_add_toe_bones_uses_world_space_and_refuses_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            inb = Path(tmp) / 'in.blend'; outb = Path(tmp) / 'out.blend'
            mk = self._write(tmp, _MAKE_TOE, 'mk.py')
            r = self._blender(tmp, mk, args=[inb]); self.assertEqual(r.returncode, 0, r.stdout[-1000:])
            r = self._blender(tmp, ROOT / 'tools/rig/rig_add_toe_bones.py', args=[outb], blend=inb)
            self.assertEqual(r.returncode, 0, r.stdout[-2000:])
            self.assertRegex(r.stdout, r"toe weights L: [1-9]")
            self.assertIn('saved', r.stdout)
            # 第二次在同一 blend 上执行必须拒绝而不是造出 DEF-toe.L.001 之类重名派生骨
            r2 = self._blender(tmp, ROOT / 'tools/rig/rig_add_toe_bones.py', args=[Path(tmp) / 'out2.blend'], blend=outb)
            self.assertNotEqual(r2.returncode, 0, r2.stdout[-1500:])
            self.assertIn('已存在派生骨', r2.stdout)
            self.assertFalse((Path(tmp) / 'out2.blend').exists())

    def test_align_rig_apply_writes_transformed_rig(self):
        with tempfile.TemporaryDirectory() as tmp:
            inb = Path(tmp) / 'in.blend'; outb = Path(tmp) / 'out.blend'
            mk = self._write(tmp, _MAKE_ALIGN, 'mk.py')
            r = self._blender(tmp, mk, args=[inb]); self.assertEqual(r.returncode, 0, r.stdout[-1000:])
            r = self._blender(tmp, ROOT / 'tools/rig/rig_align.py', args=[inb, '--apply', outb])
            self.assertEqual(r.returncode, 0, r.stdout[-2000:])
            self.assertIn('AL APPLIED', r.stdout)
            self.assertTrue(outb.exists())
            pr = self._write(tmp, _PROBE_ARM, 'probe.py')
            rp = self._blender(tmp, pr, args=[outb])
            self.assertIn('ARM ', rp.stdout)
            self.assertNotIn('ARM [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]', rp.stdout)

    def test_apply_align_card_hair_fix_fails_loud(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / 'empty.json'; empty.write_text('{}', encoding='utf-8')
            r = self._blender(tmp, ROOT / 'tools/viewer/apply_align_card.py',
                              args=['--card', empty, '--head-obj', Path(tmp) / 'h.obj',
                                    '--body-obj', Path(tmp) / 'b.obj', '--out', Path(tmp) / 'o.blend',
                                    '--hair-fix'])
            self.assertNotEqual(r.returncode, 0, r.stdout[-1500:])
            self.assertIn('尚无资产级实现', r.stdout)

    def test_animlib_export_aborts_on_missing_texture(self):
        with tempfile.TemporaryDirectory() as tmp:
            inb = Path(tmp) / 'in.blend'
            mk = self._write(tmp, _MAKE_TEXTURE, 'mk.py')
            r = self._blender(tmp, mk, args=[inb]); self.assertEqual(r.returncode, 0, r.stdout[-1000:])
            outg = Path(tmp) / 'out.glb'
            r = self._blender(tmp, ROOT / 'anim/anim_lib_export.py', args=[inb, outg])
            self.assertNotEqual(r.returncode, 0, r.stdout[-1500:])
            self.assertIn('拒绝导出丢贴图', r.stdout)
            self.assertFalse(outg.exists())


if __name__ == '__main__':
    unittest.main()
