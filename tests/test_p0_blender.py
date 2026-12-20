"""test_p0_blender.py — 用真 Blender 合成夹具回归审查里的 P0“算错还报成功”缺陷。

覆盖：
  1) ankle_rim_smooth：短边平滑后 BONES 总权重仍等于写前 S0（不是 S0²），带外顶点不动；
  2) ankle_blend：旧权重组确实清掉、缺侧兜底不再重复累加（foot/shin 应为 50/50）、
     写后逐组回读校验通过；
  3) animlib_extract + animlib_apply：输出完整 rest_bones（含未动骨）、稀疏 bones；
     identity 写在 X 向目标骨上仍是 identity（不再乘 rest 朝向变 90°）；
     只有 Head 有动时按 rest 高度映射到 DEF-head（不是 DEF-spine.000）；
     同名 clip 自动改存 _2 不覆盖。
Blender 不在时 SKIP（blender_path.try_find，同 test_skirt_guard_blender）。
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from infrastructure.registry.blender_path import try_find  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

_MAKE_ANKLE = r'''
import bpy, sys
out = sys.argv[sys.argv.index('--') + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
armd = bpy.data.armatures.new('Rig')
arm = bpy.data.objects.new('Rig', armd)
sc.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
for name, head, tail in [
    ('DEF-foot.L', (0, 0, 0.02), (0.05, 0, 0.02)),
    ('DEF-shin.L', (0, 0, 0.10), (0, 0, 0.20)),
    ('DEF-foot.R', (0, 1, 0.02), (0.05, 1, 0.02)),
    ('DEF-shin.R', (0, 1, 0.10), (0, 1, 0.20)),
]:
    eb = armd.edit_bones.new(name)
    eb.head = head
    eb.tail = tail
bpy.ops.object.mode_set(mode='OBJECT')
# v0/v1：短边两端，BONES 权重各 0.5（另有 OTHER 0.5 保持顶点总和 1）
# v2：带外，OTHER 0.8 不得被碰
# v3：band 内中段，仅 foot=1.0（兜底侧，期望 0.5/0.5）
# v4：band 内中段，foot=0.6/shin=0.4（期望 0.5/0.5）
# v5：刚进 band 底端，仅旧 shin=1.0（目标 shin≈1e-5 不写回，旧 shin 必须被清掉）
verts = [
    (0.01, 0, 0.05), (0.012, 0, 0.05), (0.01, 0, 0.30),
    (0.01, 0, 0.0375), (0.02, 0, 0.0375), (0.01, 0, 0.02000035),
]
edges = [(0, 1)]
me = bpy.data.meshes.new('Mesh')
me.from_pydata(verts, edges, [])
me.update()
ob = bpy.data.objects.new('Mesh', me)
sc.collection.objects.link(ob)
for g in ['DEF-foot.L', 'DEF-shin.L', 'DEF-foot.R', 'DEF-shin.R', 'OTHER']:
    ob.vertex_groups.new(name=g)
vg = {g.name: g for g in ob.vertex_groups}
vg['DEF-foot.L'].add([0], 0.5, 'REPLACE')
vg['OTHER'].add([0], 0.5, 'REPLACE')
vg['DEF-shin.L'].add([1], 0.5, 'REPLACE')
vg['OTHER'].add([1], 0.5, 'REPLACE')
vg['OTHER'].add([2], 0.8, 'REPLACE')
vg['DEF-foot.L'].add([3], 1.0, 'REPLACE')
vg['DEF-foot.L'].add([4], 0.6, 'REPLACE')
vg['DEF-shin.L'].add([4], 0.4, 'REPLACE')
vg['DEF-shin.L'].add([5], 1.0, 'REPLACE')
mod = ob.modifiers.new('Armature', 'ARMATURE')
mod.object = arm
ob.parent = arm
bpy.ops.wm.save_as_mainfile(filepath=out)
print('MADE_OK')
'''

_PROBE_WEIGHTS = r'''
import bpy, json, sys
blend = sys.argv[sys.argv.index('--') + 1]
bpy.ops.wm.open_mainfile(filepath=blend)
ob = bpy.data.objects['Mesh']
out = []
for v in ob.data.vertices:
    out.append({ob.vertex_groups[g.group].name: round(g.weight, 6) for g in v.groups})
print('WEIGHTS ' + json.dumps(out))
'''

_MAKE_ANIM = r'''
import bpy, sys, math
from mathutils import Quaternion
mode = sys.argv[sys.argv.index('--') + 1]
out = sys.argv[sys.argv.index('--') + 2]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
armd = bpy.data.armatures.new('Rig')
arm = bpy.data.objects.new('Rig', armd)
sc.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
if mode == 'target':
    specs = [
        ('DEF-spine.000', (0, 0, 0), (1, 0, 0)),      # 沿 X 的 rest 朝向：旧公式会把 identity 转 90°
        ('DEF-spine.001', (0, 0, 0.5), (0, 0, 0.8)),
        ('DEF-head', (0, 0, 1.0), (0, 0, 1.3)),
    ]
else:
    specs = [
        ('Root', (0, 0, 0), (0, 0, 0.2)),
        ('Spine', (0, 0, 0.3), (0, 0, 0.5)),
        ('Neck', (0, 0, 0.7), (0, 0, 0.85)),
        ('Head', (0, 0, 1.0), (0, 0, 1.3)),
    ]
prev = None
for name, head, tail in specs:
    eb = armd.edit_bones.new(name)
    eb.head = head
    eb.tail = tail
    if prev is not None:
        eb.parent = prev
        eb.use_connect = False
    prev = eb
bpy.ops.object.mode_set(mode='OBJECT')
if mode == 'target':
    bpy.ops.wm.save_as_mainfile(filepath=out)
else:
    arm.animation_data_create()
    for an, deg in [('Take|Dance', 45), ('Alt|Dance', 45)]:
        act = bpy.data.actions.new(an)
        act.use_fake_user = True
        arm.animation_data.action = act
        pb = arm.pose.bones['Head']
        pb.rotation_mode = 'QUATERNION'
        q = Quaternion((0, 0, 1), math.radians(deg))
        for f, qq in [(1, (1, 0, 0, 0)), (2, q), (3, q)]:
            pb.rotation_quaternion = Quaternion(qq)
            pb.keyframe_insert('rotation_quaternion', frame=f)
        arm.animation_data.action = None
    bpy.ops.wm.save_as_mainfile(filepath=out)
print('MADE_OK')
'''

_PROBE_ACTION = r'''
import bpy, json, sys
blend = sys.argv[sys.argv.index('--') + 1]
bpy.ops.wm.open_mainfile(filepath=blend)
out = {}
for act in bpy.data.actions:
    try:
        fcurves = list(act.fcurves)
    except Exception:
        fcurves = []
        for layer in act.layers:
            for strip in layer.strips:
                for cb in strip.channelbags:
                    fcurves += list(cb.fcurves)
    fcs = []
    for fc in fcurves:
        fcs.append([fc.data_path, fc.array_index,
                    [(round(k.co[0], 3), round(k.co[1], 6)) for k in fc.keyframe_points]])
    out[act.name] = fcs
print('ACTIONS ' + json.dumps(out))
'''


def _json_after(text, marker):
    for line in text.splitlines():
        if line.startswith(marker + ' '):
            return json.loads(line[len(marker) + 1:])
    raise AssertionError("missing %s in output:\n%s" % (marker, text[-2000:]))


class P0Blender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            raise unittest.SkipTest("blender not found")

    def _script(self, tmp, text, name='fixture.py'):
        p = Path(tmp) / name
        p.write_text(text, encoding='utf-8')
        return p

    def _blender(self, tmp, text, args=(), blend=None, expect=0):
        # Path 直接当脚本跑（仓库内脚本依赖自身目录 import core/proc_io）；字符串写成临时夹具
        script = text if isinstance(text, Path) else self._script(
            tmp, text, name='fixture_%d.py' % len(list(Path(tmp).glob('fixture_*.py'))))
        cmd = [self.exe, '-b']
        if blend is not None:
            cmd.append(str(blend))
        else:
            cmd.append('--factory-startup')
        cmd += ['-P', str(script)]
        if args:
            cmd += ['--'] + [str(a) for a in args]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        # Blender 的 Python print 与日志走向随版本不同；合并后统一按标记解析
        r = subprocess.CompletedProcess(r.args, r.returncode, r.stdout + "\n" + r.stderr, "")
        if expect is not None:
            self.assertEqual(r.returncode, expect, r.stdout[-2000:] + '\n' + r.stderr[-2000:])
        return r

    def _make_ankle(self, tmp):
        inb = Path(tmp) / 'in.blend'
        self._blender(tmp, _MAKE_ANKLE, args=[inb])
        return inb

    def _weights(self, tmp, blend):
        r = self._blender(tmp, _PROBE_WEIGHTS, args=[blend])
        return _json_after(r.stdout, 'WEIGHTS')

    def test_ankle_rim_smooth_preserves_bones_total(self):
        with tempfile.TemporaryDirectory() as tmp:
            inb = self._make_ankle(tmp)
            outb = Path(tmp) / 'rim.blend'
            r = self._blender(tmp, (ROOT / 'tools/weight/weight_ankle_rim_smooth.py'),
                              args=[inb, outb])
            self.assertIn('max_abs_err=0.000000', r.stdout)
            w = self._weights(tmp, outb)
            for vi in (0, 1):
                total = sum(w[vi].get(k, 0.0) for k in ('DEF-foot.L', 'DEF-shin.L'))
                self.assertAlmostEqual(total, 0.5, places=4,
                                       msg="顶点 %d BONES 总量应守恒为 0.5，实际 %r" % (vi, w[vi]))
            # 平滑确实发生：v0 从纯 foot 0.5 摊出 shin，且 OTHER 不动
            self.assertGreater(w[0].get('DEF-shin.L', 0.0), 0.1)
            self.assertAlmostEqual(w[0].get('OTHER', 0.0), 0.5, places=5)
            self.assertEqual(w[2], {'OTHER': 0.8})

    def test_ankle_blend_clears_old_and_fallback_not_double_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            inb = self._make_ankle(tmp)
            outb = Path(tmp) / 'blend.blend'
            r = self._blender(tmp, (ROOT / 'tools/weight/weight_ankle_blend.py'),
                              args=[inb, outb, '--rings', '0'])
            self.assertIn('"weight_err": 0', r.stdout)
            w = self._weights(tmp, outb)
            # v3：只有旧 foot；期望 50/50（旧兜底重复累加会得到 66.7/33.3）
            self.assertAlmostEqual(w[3].get('DEF-foot.L', 0.0), 0.5, places=4)
            self.assertAlmostEqual(w[3].get('DEF-shin.L', 0.0), 0.5, places=4)
            # v4：本来就 0.6/0.4，期望 50/50
            self.assertAlmostEqual(w[4].get('DEF-foot.L', 0.0), 0.5, places=4)
            self.assertAlmostEqual(w[4].get('DEF-shin.L', 0.0), 0.5, places=4)
            # v5：旧 shin=1.0，目标 shin≈1e-5 不写回；旧组必须被清掉，不能残留成 ~0.5/0.5
            self.assertAlmostEqual(w[5].get('DEF-foot.L', 0.0), 1.0, places=3)
            self.assertLess(w[5].get('DEF-shin.L', 0.0), 1e-3)
            self.assertEqual(w[2], {'OTHER': 0.8})

    def test_animlib_extract_rest_bones_and_collision_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'src.blend'
            outdir = Path(tmp) / 'clips'
            self._blender(tmp, _MAKE_ANIM, args=['source', src])
            r = self._blender(tmp, (ROOT / 'anim/anim_lib_extract.py'),
                              args=[src, '--out', outdir])
            self.assertIn('WARN clip 名冲突 Dance', r.stdout)
            names = sorted(p.name for p in outdir.glob('*.json'))
            self.assertEqual(names, ['Dance.json', 'Dance_2.json'])
            d = json.loads((outdir / 'Dance.json').read_text(encoding='utf-8'))
            self.assertEqual([b['name'] for b in d['rest_bones']], ['Root', 'Spine', 'Neck', 'Head'])
            self.assertEqual([b['parent'] for b in d['rest_bones']], [None, 'Root', 'Spine', 'Neck'])
            for b in d['rest_bones']:
                self.assertEqual(sorted(b), ['head', 'matrix_local', 'name', 'parent', 'tail'])
            self.assertEqual(list(d['bones']), ['Head'])       # 稀疏：未动的 Root/Spine/Neck 不存曲线
            self.assertEqual(d['coordinate_system'], 'blender_armature_local_z_up_right_handed')
            self.assertEqual(d['frames'], 3)

    def test_animlib_apply_identity_and_head_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'src.blend'
            target = Path(tmp) / 'target.blend'
            clips = Path(tmp) / 'clips'
            self._blender(tmp, _MAKE_ANIM, args=['source', src])
            self._blender(tmp, _MAKE_ANIM, args=['target', target])
            self._blender(tmp, (ROOT / 'anim/anim_lib_extract.py'),
                          args=[src, '--out', clips, '--clip', 'Dance'])
            dance = json.loads((clips / 'Dance.json').read_text(encoding='utf-8'))
            ident = dict(dance)
            ident['clip'] = 'ident'
            ident['bones'] = {'Root': [[1, 0, 0, 0]] * 3}
            ident_path = Path(tmp) / 'ident.json'
            ident_path.write_text(json.dumps(ident), encoding='utf-8')

            out_id = Path(tmp) / 'applied_ident.blend'
            self._blender(tmp, (ROOT / 'anim/anim_lib_apply.py'),
                          args=['--clip', ident_path, '--out', out_id], blend=target)
            acts = _json_after(self._blender(tmp, _PROBE_ACTION, args=[out_id]).stdout, 'ACTIONS')
            ident_fc = acts['ident_retarget']
            self.assertTrue(ident_fc)
            self.assertTrue(all('DEF-spine.000' in fc[0] for fc in ident_fc))
            for path, idx, pts in ident_fc:
                want = 1.0 if idx == 0 else 0.0
                for _f, val in pts:
                    self.assertAlmostEqual(val, want, places=5,
                                           msg='X 向骨 identity 被改轴：%s[%d] %r' % (path, idx, pts))

            out_head = Path(tmp) / 'applied_head.blend'
            self._blender(tmp, (ROOT / 'anim/anim_lib_apply.py'),
                          args=['--clip', clips / 'Dance.json', '--out', out_head], blend=target)
            acts = _json_after(self._blender(tmp, _PROBE_ACTION, args=[out_head]).stdout, 'ACTIONS')
            head_fc = acts['Dance_retarget']
            self.assertTrue(head_fc)
            self.assertTrue(all('DEF-head' in fc[0] for fc in head_fc))
            self.assertFalse(any('DEF-spine.000' in fc[0] for fc in head_fc),
                             '只有 Head 有动时不能把运动映射到 DEF-spine.000')
            vals = {idx: {f: v for f, v in pts} for _p, idx, pts in head_fc}
            self.assertAlmostEqual(vals[0][2], 0.92388, places=4)
            self.assertAlmostEqual(vals[3][2], 0.382683, places=4)


if __name__ == '__main__':
    unittest.main()
