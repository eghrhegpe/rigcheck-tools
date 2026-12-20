# -*- coding: utf-8 -*-
"""test_bone_p0_blender_live_map.py — 骨架工具族审查 P0/P1 的合成缺陷注入回归（liveness / map_check / 源码守卫）。

  1) bone_liveness：world_verts 乘 matrix_world —— moved 夹具（arm+mesh 同乘 M）的
     moved_centroid 必须等于 M @ base 的 moved_centroid；moved_frac 不变；
  2) bone_map_check：多网格范围、求值基线、无网格给 PARTIAL rc=2（不 KeyError、带 fingers 键）、
     BAD rc=1、OK rc=0；
  3) 源码守卫：bone_ledger 不启用脚本自动执行且 skipped 入台账；bone_geom_audit 只判骨链延续；
     bone_fit 只在骨组里选主导；bone_inside_parity 过 matrix_world。
Blender 不在时 SKIP（blender_path.try_find）。
"""
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from infrastructure.registry.blender_path import try_find  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BONE = ROOT / "bone"

_MAKE_LM = r'''
import bpy, sys, math
from mathutils import Matrix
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

# ---- liveness fixtures: live_base / live_moved
for mode in ('base', 'moved'):
    sc, ad, arm = reset()
    mk(ad, 'DEF-spine', (0,0,0.5), (0,0,0.9))
    mk(ad, 'DEF-upper_arm.L', (0.2,0,0.8), (0.5,0,0.8))
    mk(ad, 'DEF-upper_arm.R', (-0.2,0,0.8), (-0.5,0,0.8))
    mk(ad, 'DEF-thigh.L', (0.1,0,0.5), (0.1,0,0.2))
    mk(ad, 'DEF-thigh.R', (-0.1,0,0.5), (-0.1,0,0.2))
    bpy.ops.object.mode_set(mode='OBJECT')
    verts = [(-0.15,-0.15,0.5),(0.15,-0.15,0.5),(-0.15,0.15,0.5),(0.15,0.15,0.5),
             (-0.15,-0.15,0.9),(0.15,-0.15,0.9),(-0.15,0.15,0.9),(0.15,0.15,0.9)]
    faces = [(0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3)]
    groups = [['DEF-spine']*8]
    for n in ('DEF-upper_arm.L','DEF-upper_arm.R','DEF-thigh.L','DEF-thigh.R'):
        b = ad.bones[n]
        h, t = b.head_local, b.tail_local
        for k in range(1, 8):
            verts.append(tuple(h + (t - h) * (k / 8.0)))
            groups.append([n])
    me = bpy.data.meshes.new('Body'); me.from_pydata(verts, [], faces); me.update()
    ob = bpy.data.objects.new('Body', me); sc.collection.objects.link(ob)
    for name in ('DEF-spine','DEF-upper_arm.L','DEF-upper_arm.R','DEF-thigh.L','DEF-thigh.R'):
        ob.vertex_groups.new(name=name)
    for i, gs in enumerate(groups):
        for g in gs:
            ob.vertex_groups[g].add([i], 1.0, 'REPLACE')
    ob.modifiers.new('Armature', 'ARMATURE').object = arm
    if mode == 'moved':
        M = Matrix.Translation((2.0, 1.0, 0.5)) @ Matrix.Rotation(math.radians(40), 4, 'Z')
        arm.matrix_world = M
        ob.matrix_world = M
    bpy.ops.wm.save_as_mainfile(filepath=outdir + '/live_' + mode + '.blend')

# ---- map_check fixtures: map_ok / map_bad (LeftArm 无权重) / map_nomesh
for mode in ('ok', 'bad', 'nomesh'):
    sc, ad, arm = reset()
    mk(ad, 'hips', (0,0,0.50), (0,0,0.58))
    mk(ad, 'spine', (0,0,0.58), (0,0,0.68), 'hips')
    mk(ad, 'chest', (0,0,0.68), (0,0,0.80), 'spine')
    mk(ad, 'neck', (0,0,0.80), (0,0,0.86), 'chest')
    mk(ad, 'head', (0,0,0.86), (0,0,0.98), 'neck')
    for side, sx in (('Left', 1.0), ('Right', -1.0)):
        mk(ad, side+'Arm', (0.08*sx,0,0.80), (0.28*sx,0,0.80), 'chest')
        mk(ad, side+'ForeArm', (0.28*sx,0,0.80), (0.50*sx,0,0.80), side+'Arm')
        mk(ad, side+'Hand', (0.50*sx,0,0.80), (0.58*sx,0,0.80), side+'ForeArm')
        mk(ad, side+'UpLeg', (0.06*sx,0,0.50), (0.06*sx,0,0.28), 'hips')
        mk(ad, side+'Leg', (0.06*sx,0,0.28), (0.06*sx,0,0.06), side+'UpLeg')
        mk(ad, side+'Foot', (0.06*sx,0,0.06), (0.06*sx,0.12,0.01), side+'Leg')
        mk(ad, side+'ToeBase', (0.06*sx,0.12,0.01), (0.06*sx,0.18,0.01), side+'Foot')
    bpy.ops.object.mode_set(mode='OBJECT')
    if mode != 'nomesh':
        names = ['head','LeftArm','RightArm','LeftHand','LeftUpLeg','RightUpLeg']
        verts, groups = [], []
        for n in names:
            b = ad.bones[n]; h, t = b.head_local, b.tail_local
            for k in range(1, 8):
                verts.append(tuple(h + (t - h) * (k / 8.0)))
                groups.append(None if (mode == 'bad' and n == 'LeftArm') else n)
        me = bpy.data.meshes.new('Body'); me.from_pydata(verts, [], []); me.update()
        ob = bpy.data.objects.new('Body', me); sc.collection.objects.link(ob)
        for n in names:
            ob.vertex_groups.new(name=n)
        for i, g in enumerate(groups):
            if g: ob.vertex_groups[g].add([i], 1.0, 'REPLACE')
        ob.modifiers.new('Armature', 'ARMATURE').object = arm
    bpy.ops.wm.save_as_mainfile(filepath=outdir + '/map_' + mode + '.blend')
print('LM_DONE')
'''


class BoneP0BlenderLiveMap(unittest.TestCase):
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
        out = self._blender(tmp, _MAKE_LM, args=[tmp])
        self.assertIn("LM_DONE", out)

    def test_liveness_world_verts(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._build(tmp)
            b = Path(tmp) / "live_base.blend"
            m = Path(tmp) / "live_moved.blend"
            jb = Path(tmp) / "live_b.json"; jm = Path(tmp) / "live_m.json"
            self._blender(tmp, BONE / "bone_liveness.py", args=[b, "--out", jb])
            self._blender(tmp, BONE / "bone_liveness.py", args=[m, "--out", jm])
            rb = json.loads(jb.read_text())[0]["probes"]
            rm = json.loads(jm.read_text())[0]["probes"]
            c, s = math.cos(math.radians(40)), math.sin(math.radians(40))

            def M(p):
                return [c * p[0] - s * p[1] + 2.0, s * p[0] + c * p[1] + 1.0, p[2] + 0.5]
            self.assertEqual(len(rb), 4)
            for pb, pm in zip(rb, rm):
                self.assertEqual(pb["bone"], pm["bone"])
                self.assertEqual(pb["moved_frac"], pm["moved_frac"])
                self.assertGreater(pm["moved_frac"], 0.0)
                exp = M(pb["moved_centroid"])
                for x, y in zip(exp, pm["moved_centroid"]):
                    self.assertAlmostEqual(x, y, places=2, msg=pb["bone"])

    def test_map_check_scope_baseline_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._build(tmp)
            jok = Path(tmp) / "ok.json"; jb = Path(tmp) / "b.json"; jn = Path(tmp) / "n.json"
            self._blender(tmp, BONE / "bone_map_check.py",
                          args=[Path(tmp) / "map_ok.blend", jok], expect=0)
            self._blender(tmp, BONE / "bone_map_check.py",
                          args=[Path(tmp) / "map_bad.blend", jb], expect=1)
            self._blender(tmp, BONE / "bone_map_check.py",
                          args=[Path(tmp) / "map_nomesh.blend", jn], expect=2)
            dok = json.loads(jok.read_text()); dbad = json.loads(jb.read_text()); dn = json.loads(jn.read_text())
            self.assertEqual(dok["verdict"], "OK")
            self.assertTrue(dok["L4_available"])
            self.assertIn("fingers", dok["L4_zero_weight"])
            self.assertEqual(dbad["verdict"], "BAD")
            self.assertEqual(dn["verdict"], "PARTIAL")
            self.assertFalse(dn["L4_available"])
            self.assertTrue(any("驱动检测不可用" in x for x in dn["reasons"]), dn["reasons"])
            self.assertIn("fingers", dn["L4_zero_weight"])
            src = (BONE / "bone_map_check.py").read_text(encoding="utf-8")
            self.assertNotIn("animation_data_clear", src)
            self.assertNotIn("Vector(v.co) for v in me.vertices", src)

    def test_geom_audit_strict_liveness_error_rc(self):
        """第五轮：geom_audit --strict 有 ASYM 返 1（不给只报数返 0）；
        liveness 空场景（没骨架/没网格）返 2 而不是假绿 0；bone_fit 空场景返 2 不崩。"""
        script = r'''
import bpy, sys
outdir = sys.argv[sys.argv.index('--')+1:][0]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
bpy.ops.wm.save_as_mainfile(filepath=outdir + '/empty5.blend')
ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad); sc.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
l = ad.edit_bones.new('DEF-arm.L'); l.head = (0.1, 0, 0.5); l.tail = (0.1, 0, 0.7)
r = ad.edit_bones.new('DEF-arm.R'); r.head = (-0.1, 0, 0.5); r.tail = (-0.1, 0, 0.9)
bpy.ops.object.mode_set(mode='OBJECT')
me = bpy.data.meshes.new('Body')
me.from_pydata([(-0.3,0,0.5),(0.3,0,0.5),(0.3,0,0.9),(-0.3,0,0.9)], [], [(0,1,2,3)])
me.update()
ob = bpy.data.objects.new('Body', me); sc.collection.objects.link(ob)
ob.modifiers.new('Armature', 'ARMATURE').object = arm
bpy.ops.wm.save_as_mainfile(filepath=outdir + '/asym5.blend')
print('ASYM5_DONE')
'''
        with tempfile.TemporaryDirectory() as tmp:
            out = self._blender(tmp, script, args=[tmp])
            self.assertIn("ASYM5_DONE", out)
            asym = Path(tmp) / "asym5.blend"
            empty = Path(tmp) / "empty5.blend"
            out = self._blender(tmp, BONE / "bone_geom_audit.py", args=["--json", Path(tmp) / "g.json"],
                                blend=asym, expect=0)
            self.assertIn("ASYM_COUNT 1", out)
            self._blender(tmp, BONE / "bone_geom_audit.py", args=["--strict", "--json", Path(tmp) / "g2.json"],
                          blend=asym, expect=1)
            self._blender(tmp, BONE / "bone_liveness.py", args=[empty, "--out", Path(tmp) / "lv.json"], expect=2)
            self._blender(tmp, BONE / "bone_fit.py", args=[empty], expect=2)

    def test_source_guards(self):
        led = (BONE / "bone_ledger.py").read_text(encoding="utf-8")
        self.assertNotIn("use_scripts_auto_execute = True", led)
        self.assertIn("use_scripts_auto_execute = False", led)
        self.assertIn('report["skipped"]', led)
        # 第三轮：ROOT 不再硬编码个人机器路径；--root / RIGCHECK_DIST 可覆盖
        self.assertNotIn("/home/user/dev/", led)
        self.assertIn("RIGCHECK_DIST", led)
        # 归位回归：bone_ledger 在 bone/ 下，输出必须走 reports_root()（工具仓根），
        # 不能再按 HERE（脚本所在族目录）拼 reports，否则会落到 bone/reports。
        self.assertIn("reports_root()", led)
        self.assertNotIn('os.path.join(HERE, "reports")', led)
        self.assertIn("dist_path", led)
        geo = (BONE / "bone_geom_audit.py").read_text(encoding="utf-8")
        self.assertIn("expect_connected", geo)
        self.assertIn("gaps_skipped", geo)
        fit = (BONE / "bone_fit.py").read_text(encoding="utf-8")
        self.assertIn("if nm in segs and g.weight > bw", fit)
        # 2026-12-19 第二轮：parity 的网格/骨端统一走 bone_geom（bvh_world / world_seg），
        # 不再自己乘 matrix_world（局部/世界混轴的旧写法被彻底拿掉）
        par = (BONE / "bone_inside_parity.py").read_text(encoding="utf-8")
        self.assertIn("bvh_world(mesh)", par)
        self.assertIn("world_seg(arm, b)", par)
        self.assertNotIn("aw @ b.head_local", par)
        geom = (BONE.parent / "core" / "bone_geom.py").read_text(encoding="utf-8")
        self.assertIn("aw @ bone.head_local", geom)


if __name__ == "__main__":
    unittest.main()