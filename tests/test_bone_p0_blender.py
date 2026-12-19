# -*- coding: utf-8 -*-
"""test_bone_p0_blender.py — 骨架检测工具族审查 P0 的合成缺陷注入回归（真 Blender·几何内核组）。

对照 2026-12-19 审查「bone 系列骨架检测工具链」逐条钉住：
  1) bone_align_audit：法线朝外时体内点 dot<0 才是 inside（原来判反）；base/moved 结论不变；
  2) 坐标系：base 与「arm+mesh 同乘一个刚体变换」的 moved 跑 bone_inside / bone_solid /
     bone_inside_parity / bone_align_audit，读数必须一致（旧版骨用局部、网格用世界会偏）；
  3) bone_inside：闭合壳内 → OK；只有开口壳（面片） → UNVERIFIED（不给假绿 OK）；
     空网格（无面） → NO_EVIDENCE（旧版把哨兵重置成 0.0 判 OK）；
  4) bone_inside_parity：12 个对称方向（旧 11）；
  5) bone_solid：嵌套双壳 w≈2；SOLID 带 closed_piece/confidence/n_out/w_samples；
  6) bone_extent：网格被移走时均距是世界距离（旧版网格局部 vs 骨局部）。
cover/trim 在 test_bone_p0_blender_cover_trim.py；liveness/map_check 在
test_bone_p0_blender_live_map.py（拆三个文件是为了各自 <90s 的 testrun 超时）。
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

# 一次 Blender 进程生成 base 家族全部夹具：base / moved / open / empty / nested / split
_MAKE_FAMILY = r'''
import bpy, sys, math
from mathutils import Matrix
args = sys.argv[sys.argv.index('--')+1:]
outdir, root = args[0], args[1]
sys.path.insert(0, root)
from mathutils import Vector
from bone import bone_align_audit as ba
from bone import bone_inside_parity as bp
print('SIGN', ba.inside_by_normal(Vector((0.0,0.0,0.0)), Vector((1.0,0.0,0.0)), Vector((1.0,0.0,0.0))),
      ba.inside_by_normal(Vector((2.0,0.0,0.0)), Vector((1.0,0.0,0.0)), Vector((1.0,0.0,0.0))))
print('NDIRS', len(bp.DIRS))

for mode in ('base', 'moved', 'open', 'empty', 'nested', 'split'):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad); sc.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    def mk(name, h, t):
        eb = ad.edit_bones.new(name); eb.head = h; eb.tail = t; return eb
    mk('DEF-spine', (0,0,-0.1), (0,0,0.1))
    mk('DEF-center', (-0.1,0,0), (0.1,0,0))
    mk('DEF-outside', (1.0,0,-0.05), (1.0,0,0.05))
    bpy.ops.object.mode_set(mode='OBJECT')
    if mode == 'empty':
        me = bpy.data.meshes.new('Empty'); me.from_pydata([(0,0,0),(0.1,0,0),(0,0.1,0)], [(0,1),(1,2)], [])
        me.update(); ob = bpy.data.objects.new('Empty', me); sc.collection.objects.link(ob)
        ob.modifiers.new('Armature', 'ARMATURE').object = arm
    elif mode == 'open':
        me = bpy.data.meshes.new('Plane')
        me.from_pydata([(-0.1,-0.1,0.001),(0.1,-0.1,0.001),(0.1,0.1,0.001),(-0.1,0.1,0.001)], [], [(0,1,2,3)])
        me.update(); ob = bpy.data.objects.new('Plane', me); sc.collection.objects.link(ob)
        ob.modifiers.new('Armature', 'ARMATURE').object = arm
    else:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.5, location=(0,0,0))
        body = bpy.context.object; body.name = 'Body'
        body.modifiers.new('Armature', 'ARMATURE').object = arm
        vg = body.vertex_groups.new(name='DEF-center')
        vg.add(list(range(len(body.data.vertices))), 1.0, 'REPLACE')
        if mode == 'nested':
            bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=0.25, location=(0,0,0))
            inner = bpy.context.object; inner.name = 'Inner'
            inner.modifiers.new('Armature', 'ARMATURE').object = arm
        if mode == 'moved':
            M = Matrix.Translation((2.0, 1.0, 0.5)) @ Matrix.Rotation(math.radians(40), 4, 'Z')
            arm.matrix_world = M
            body.matrix_world = M
        if mode == 'split':
            body.matrix_world = Matrix.Translation((5.0, 0.0, 0.0))
    bpy.ops.wm.save_as_mainfile(filepath=outdir + '/' + mode + '.blend')
print('FAMILY_DONE')
'''


def _json_after(text, marker):
    i = text.find(marker)
    if i < 0:
        raise AssertionError("missing %s in output:\n%s" % (marker, text[-2000:]))
    dec = json.JSONDecoder()
    obj, _ = dec.raw_decode(text[i + len(marker):].lstrip())
    return obj


class BoneP0BlenderCore(unittest.TestCase):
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

    def _family(self, tmp):
        out = self._blender(tmp, _MAKE_FAMILY, args=[tmp, ROOT])
        self.assertIn("FAMILY_DONE", out)
        self.assertIn("SIGN True False", out, "align 法线符号：体内点 dot<0 才是 inside")
        self.assertIn("NDIRS 12", out, "parity 应为 12 个对称方向")
        return {m: Path(tmp) / ("%s.blend" % m) for m in
                ("base", "moved", "open", "empty", "nested", "split")}

    def test_align_sign_and_rigid_invariance(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = self._family(tmp)
            outs = {}
            for tag in ("base", "moved"):
                j = Path(tmp) / ("align_%s.json" % tag)
                self._blender(tmp, BONE / "bone_align_audit.py", args=["--json", j], blend=fx[tag])
                outs[tag] = json.loads(j.read_text(encoding="utf-8"))
            for tag in ("base", "moved"):
                self.assertEqual(outs[tag]["closed_shells"], 1, outs[tag].get("closed_shells"))
                self.assertEqual(outs[tag]["inside_method"], "closed_shell_enclosure")
                rows = outs[tag]["rows"]
                self.assertEqual(rows["DEF-center"]["inside_ratio"], 1.0, (tag, rows["DEF-center"]))
                self.assertEqual(rows["DEF-spine"]["inside_ratio"], 1.0, (tag, rows["DEF-spine"]))
                self.assertEqual(rows["DEF-outside"]["inside_ratio"], 0.0, (tag, rows["DEF-outside"]))
            self.assertEqual(outs["base"]["rows"], outs["moved"]["rows"], "刚体变换后读数应一致")

    def test_align_nearest_surface_not_vertex(self):
        """第二轮：align 的 dist 是到最近三角面的距离。2m 大平面 + 平面上方 100mm 的骨：
        表面距正好 100mm；旧版找最近顶点（四角 1m+ 外）会报 1100mm+。"""
        script = r'''
import bpy, sys
args = sys.argv[sys.argv.index('--')+1:]
outdir = args[0]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad); sc.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
eb = ad.edit_bones.new('DEF-plane'); eb.head = (-0.5, 0.0, 0.1); eb.tail = (0.5, 0.0, 0.1)
bpy.ops.object.mode_set(mode='OBJECT')
me = bpy.data.meshes.new('Plane')
me.from_pydata([(-1.0,-1.0,0.0),(1.0,-1.0,0.0),(1.0,1.0,0.0),(-1.0,1.0,0.0)], [], [(0,1,2,3)])
me.update()
ob = bpy.data.objects.new('Plane', me); sc.collection.objects.link(ob)
ob.modifiers.new('Armature', 'ARMATURE').object = arm
bpy.ops.wm.save_as_mainfile(filepath=outdir + '/plane.blend')
print('PLANE_DONE')
'''
        with tempfile.TemporaryDirectory() as tmp:
            out = self._blender(tmp, script, args=[tmp])
            self.assertIn("PLANE_DONE", out)
            j = Path(tmp) / "align_plane.json"
            self._blender(tmp, BONE / "bone_align_audit.py", args=["--json", j], blend=Path(tmp) / "plane.blend")
            doc = json.loads(j.read_text(encoding="utf-8"))
            # 单张面片不是闭合壳：没有闭合壳证据，退回最近面法线启发式，并在 JSON 里写明
            self.assertEqual(doc["closed_shells"], 0, doc.get("closed_shells"))
            self.assertEqual(doc["inside_method"], "nearest_surface_normal")
            r = doc["rows"]["DEF-plane"]
            self.assertAlmostEqual(r["dist_mean_mm"], 100.0, delta=0.5, msg=r)
            self.assertAlmostEqual(r["dist_max_mm"], 100.0, delta=0.5, msg=r)
            self.assertEqual(r["inside_ratio"], 0.0, r)

    def test_align_multilayer_between_shells_is_inside(self):
        """第三轮：外皮(r=0.5) + 内衬(r=0.25) 双层。骨在内衬外、外皮内（z=0.30..0.40）：
        最近表面是内衬外侧（旧版 inside_ratio=0.0），但它在闭合外皮内 → 应判 inside=1.0。"""
        script = r'''
import bpy, sys
args = sys.argv[sys.argv.index('--')+1:]
outdir = args[0]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad); sc.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
eb = ad.edit_bones.new('DEF-gap'); eb.head = (0.0, 0.0, 0.30); eb.tail = (0.0, 0.0, 0.40)
bpy.ops.object.mode_set(mode='OBJECT')
for nm, seg, ring, rad in (('Body', 48, 24, 0.5), ('Inner', 32, 16, 0.25)):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=seg, ring_count=ring, radius=rad, location=(0, 0, 0))
    o = bpy.context.object; o.name = nm
    o.modifiers.new('Armature', 'ARMATURE').object = arm
bpy.ops.wm.save_as_mainfile(filepath=outdir + '/layer.blend')
print('LAYER_DONE')
'''
        with tempfile.TemporaryDirectory() as tmp:
            out = self._blender(tmp, script, args=[tmp])
            self.assertIn("LAYER_DONE", out)
            j = Path(tmp) / "align_layer.json"
            self._blender(tmp, BONE / "bone_align_audit.py", args=["--json", j], blend=Path(tmp) / "layer.blend")
            doc = json.loads(j.read_text(encoding="utf-8"))
            self.assertEqual(doc["closed_shells"], 2, doc.get("closed_shells"))
            self.assertEqual(doc["inside_method"], "closed_shell_enclosure")
            r = doc["rows"]["DEF-gap"]
            self.assertEqual(r["inside_ratio"], 1.0, r)
            # 距离仍量到最近表面（内衬 z=0.25，骨 z=0.30..0.40 → 均距 100mm 左右）
            self.assertLess(r["dist_mean_mm"], 120.0, r)

    def test_inside_closed_open_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = self._family(tmp)

            def run_inside(mode):
                j = Path(tmp) / ("inside_%s.json" % mode)
                self._blender(tmp, BONE / "bone_inside.py", args=["--out", j], blend=fx[mode])
                return {r["bone"]: r for r in json.loads(j.read_text(encoding="utf-8"))["bones"]}

            closed = run_inside("base")
            self.assertEqual(closed["DEF-center"]["verdict"], "OK")
            self.assertEqual(closed["DEF-center"]["cover"], 1.0)
            self.assertEqual(closed["DEF-outside"]["verdict"], "BARE")
            opened = run_inside("open")
            # 开口面片：点距面 1mm（旧版 bare<skin → OK 假绿）；无闭合壳证明 → UNVERIFIED
            self.assertEqual(opened["DEF-center"]["verdict"], "UNVERIFIED", opened["DEF-center"])
            empty = run_inside("empty")
            for r in empty.values():
                self.assertEqual(r["verdict"], "NO_EVIDENCE", r)
                self.assertEqual(r["n_valid"], 0, r)

    def test_inside_solid_parity_invariant_under_rigid_transform(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = self._family(tmp)
            rows = {}
            for tag in ("base", "moved"):
                ji = Path(tmp) / ("i_%s.json" % tag)
                js = Path(tmp) / ("s_%s.json" % tag)
                jp = Path(tmp) / ("p_%s.json" % tag)
                self._blender(tmp, BONE / "bone_inside.py", args=["--out", ji], blend=fx[tag])
                self._blender(tmp, BONE / "bone_solid.py", args=["--out", js], blend=fx[tag])
                self._blender(tmp, BONE / "bone_inside_parity.py", args=[fx[tag], jp])
                rows[tag] = (
                    {r["bone"]: (r["bare_mm"], r["cover"], r["verdict"])
                     for r in json.loads(ji.read_text())["bones"]},
                    {r["bone"]: (r["w"], r["verdict"])
                     for r in json.loads(js.read_text())["bones"]},
                    {r["bone"]: r["in"] for r in json.loads(jp.read_text())["rows"]},
                )
            self.assertEqual(rows["base"], rows["moved"])
            self.assertEqual(rows["base"][1]["DEF-center"][1], "SOLID")
            self.assertEqual(rows["base"][1]["DEF-outside"][1], "OUT")
            self.assertEqual(rows["base"][2]["DEF-spine"], "5/5")

    def test_solid_nested_shells_and_confidence_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = self._family(tmp)
            js = Path(tmp) / "nested.json"
            self._blender(tmp, BONE / "bone_solid.py", args=["--out", js], blend=fx["nested"])
            rows = {r["bone"]: r for r in json.loads(js.read_text())["bones"]}
            self.assertAlmostEqual(rows["DEF-center"]["w"], 2.0, places=1)
            self.assertEqual(rows["DEF-center"]["verdict"], "SOLID")
            self.assertTrue(rows["DEF-center"]["closed_piece"])
            self.assertEqual(rows["DEF-center"]["confidence"], "high")
            self.assertIn("w_samples", rows["DEF-center"])

    def test_extent_world_coords(self):
        """bone_extent：网格移到 x=+5m 时，骨到顶点均距必须是世界距离（≈4.9m，不是局部 ≈0.4m）。"""
        with tempfile.TemporaryDirectory() as tmp:
            fx = self._family(tmp)
            out = self._blender(tmp, BONE / "bone_extent.py", blend=fx["split"])
            line = next((ln for ln in out.splitlines() if ln.startswith("DEF-center")), "")
            self.assertTrue(line, out[-1500:])
            mean_d = float(line.split()[4])
            self.assertGreater(mean_d, 3000.0, line)


    def test_skin_mesh_filter_excludes_hidden_and_wgt(self):
        """第六轮：同一场景里可见开口片(1mm) + 隐藏闭合球 + 可见 WGT- 闭合球。
        若不分别排除隐藏件/WGT-，inside 会凭闭合球判 OK、solid 会把球当皮、align 会数到 2 个闭合壳；
        过滤后三者只看到 Plane：inside=UNVERIFIED、solid 归属 Plane、align closed_shells=0。"""
        script = r'''
import bpy, sys
outdir = sys.argv[sys.argv.index('--')+1:][0]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
ad = bpy.data.armatures.new('Rig'); arm = bpy.data.objects.new('Rig', ad); sc.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
eb = ad.edit_bones.new('DEF-center'); eb.head = (-0.1, 0, 0); eb.tail = (0.1, 0, 0)
bpy.ops.object.mode_set(mode='OBJECT')
me = bpy.data.meshes.new('Plane')
me.from_pydata([(-0.1,-0.1,0.001),(0.1,-0.1,0.001),(0.1,0.1,0.001),(-0.1,0.1,0.001)], [], [(0,1,2,3)])
me.update(); plane = bpy.data.objects.new('Plane', me); sc.collection.objects.link(plane)
plane.modifiers.new('Armature', 'ARMATURE').object = arm
bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.5, location=(0,0,0))
hid = bpy.context.object; hid.name = 'HiddenCage'
hid.modifiers.new('Armature', 'ARMATURE').object = arm
hid.hide_viewport = True
bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=0.5, location=(0,0,0))
wgt = bpy.context.object; wgt.name = 'WGT-Bone'
wgt.modifiers.new('Armature', 'ARMATURE').object = arm
bpy.ops.wm.save_as_mainfile(filepath=outdir + '/hidden5.blend')
print('H5_DONE')
'''
        with tempfile.TemporaryDirectory() as tmp:
            out = self._blender(tmp, script, args=[tmp])
            self.assertIn("H5_DONE", out)
            bl = Path(tmp) / "hidden5.blend"
            ji = Path(tmp) / "i.json"; js = Path(tmp) / "s.json"; jc = Path(tmp) / "c.json"
            ja = Path(tmp) / "a.json"
            self._blender(tmp, BONE / "bone_inside.py", args=["--out", ji], blend=bl)
            self._blender(tmp, BONE / "bone_solid.py", args=["--out", js], blend=bl)
            self._blender(tmp, BONE / "bone_cover.py", args=["--out", jc], blend=bl)
            self._blender(tmp, BONE / "bone_align_audit.py", args=["--json", ja], blend=bl)
            row = {r["bone"]: r for r in json.loads(ji.read_text())["bones"]}["DEF-center"]
            self.assertEqual(row["verdict"], "UNVERIFIED", row)
            srow = {r["bone"]: r for r in json.loads(js.read_text())["bones"]}["DEF-center"]
            self.assertTrue(str(srow["piece"]).startswith("Plane"), srow)
            cdoc = json.loads(jc.read_text())
            self.assertEqual(cdoc["hidden_skipped"], 1, cdoc.get("hidden_skipped"))
            adoc = json.loads(ja.read_text())
            self.assertEqual(adoc["closed_shells"], 0, adoc.get("closed_shells"))


if __name__ == "__main__":
    unittest.main()