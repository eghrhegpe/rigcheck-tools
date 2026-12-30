# -*- coding: utf-8 -*-
"""test_glb_export.py — 交付必经件 blend→glb 的拒绝与出口契约（桩 bpy + 桩 riglib，不开 Blender）

为什么要有：`glb_export` 是 `.glb` 从零到一的唯一入口（repo 已不存 glb），
它拒导时要 `SystemExit(2)`——`run.py` 只把 rc=2 当硬失败，`SystemExit("字符串")` 会
退成 rc=1 被当成软警告（源码注释记着这条假绿）。这几条一旦被改坏，交付会静默缺件。

跑法：`python3 _rigcheck/test_glb_export.py`（或 `run.py selftest`）
"""
from __future__ import annotations

import ast
import importlib
import io
import contextlib
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


class NS:
    def __init__(self, **kw): self.__dict__.update(kw)


class FakeBpy:
    def __init__(self):
        self.data = NS(objects=[], images=[])
        self.context = NS(view_layer=NS(objects=NS(active=None)))
        self.ops = NS(object=NS(select_all=lambda **k: None))
        self.path = NS(abspath=lambda p: p)
        self.log = []

    def install(self, objects):
        self.data.objects = objects


def _arm(name="Rig", n_def=5):
    bones = [NS(name=f"DEF-b{i}") for i in range(n_def)] + [NS(name="CTRL-root")]
    return NS(name=name, type="ARMATURE", data=NS(bones=bones),
              select_set=lambda v: None)


def _mesh(name="Body", skinned=True, verts=100):
    mods = [NS(type="ARMATURE")] if skinned else []
    return NS(name=name, type="MESH", modifiers=mods, data=NS(vertices=[0] * verts),
              select_set=lambda v: None)


class ObjList(list):
    def get(self, name):
        for o in self:
            if o.name == name: return o
        return None


def _minimal_glb(images=0):
    """一份能被 json chunk 读到的假 glb（只为数 images，不追求可渲染）。"""
    j = {"asset": {"version": "2.0"}, "images": [{"uri": f"i{i}.jpg"} for i in range(images)]}
    raw = __import__("json").dumps(j).encode()
    raw += b" " * ((4 - len(raw) % 4) % 4)
    return (b"glTF" + (2).to_bytes(4, "little") + (20 + len(raw)).to_bytes(4, "little")
            + len(raw).to_bytes(4, "little") + b"JSON" + raw)


class RiglibStub:
    payload = b"glTF-fake"
    def __init__(self, tmp):
        self.tmp = tmp; self.calls = []
    def export_glb(self, out, **kw):
        self.calls.append((out, dict(kw)))     # 记 kw：`--keep-all-bones` 必须翻掉 def_bones
        Path(out).write_bytes(self.payload)
    def pick_biggest_mesh(self, meshes):
        return max(meshes, key=lambda o: len(o.data.vertices))


class GlbExport(unittest.TestCase):
    def _run(self, objects, argv, expect_exit=None, tmp=None):
        tmp = tmp or Path(tempfile.mkdtemp())
        bpy = FakeBpy(); bpy.install(ObjList(objects))
        riglib = RiglibStub(tmp)
        sys.modules["bpy"] = bpy
        sys.modules["riglib"] = riglib
        sys.path.insert(0, str(HERE))
        try:
            sys.modules.pop("tools.glb.glb_export", None)
            # 2026-12-13：根件 glb_export.py 已并入 glb/ 族（同名收口），按包路径导入
            mod = importlib.import_module("tools.glb.glb_export")
            old = sys.argv
            sys.argv = ["glb_export.py", "--", str(tmp / "out.glb")] + argv
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                    mod.main()
            except SystemExit as e:
                if expect_exit is None:
                    raise
                self.assertEqual(e.code, expect_exit)
            finally:
                sys.argv = old
            return buf.getvalue(), riglib, tmp
        finally:
            sys.path.remove(str(HERE))
            for m in ("bpy", "riglib", "glb_export"):
                sys.modules.pop(m, None)

    def _run_with_bpy(self, bpy, objects, argv, expect_exit=None, tmp=None):
        tmp = tmp or Path(tempfile.mkdtemp())
        bpy.install(ObjList(objects))
        riglib = RiglibStub(tmp)
        sys.modules["bpy"] = bpy
        sys.modules["riglib"] = riglib
        sys.path.insert(0, str(HERE))
        try:
            sys.modules.pop("tools.glb.glb_export", None)
            # 2026-12-13：根件 glb_export.py 已并入 glb/ 族（同名收口），按包路径导入
            mod = importlib.import_module("tools.glb.glb_export")
            old = sys.argv
            sys.argv = ["glb_export.py", "--", str(tmp / "out.glb")] + argv
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                    mod.main()
            except SystemExit as e:
                if expect_exit is None:
                    raise
                self.assertEqual(e.code, expect_exit)
            finally:
                sys.argv = old
            return buf.getvalue(), riglib, tmp
        finally:
            sys.path.remove(str(HERE))
            for m in ("bpy", "riglib", "glb_export"):
                sys.modules.pop(m, None)

    def test_no_armature_refuses_with_rc2(self):
        out, riglib, _ = self._run([_mesh()], [], expect_exit=2)
        self.assertEqual(riglib.calls, [], "没骨架不许导出")

    def test_no_skinned_mesh_refuses_with_rc2(self):
        _, riglib, _ = self._run([_arm(), _mesh(skinned=False)], [], expect_exit=2)
        self.assertEqual(riglib.calls, [])

    def test_happy_path_exports_and_reports(self):
        out, riglib, tmp = self._run([_arm("Rig"), _mesh("Body", verts=50)], [])
        self.assertEqual(len(riglib.calls), 1)
        self.assertTrue((tmp / "out.glb").exists())
        self.assertIn("DONE|", out)
        self.assertIn("mesh=Body", out)
        self.assertIn("arm=Rig", out)

    def test_relocate_missing_asset_only(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "assets"
            root.mkdir()
            target = root / "tex.jpg"
            target.touch()
            outside = Path(t) / "other.jpg"
            outside.touch()
            bpy = FakeBpy()
            calls = []
            def image(path):
                return NS(filepath=path, source="FILE", packed_file=None, name="tex",
                          reload=lambda: calls.append("reload"), pack=lambda: calls.append("pack"))
            bpy.data.images = [image(p) for p in (
                r"/old\rigcheck-assets\tex.jpg", "/old/rigcheck-assets/../other.jpg",
                "/old/tex.jpg", str(outside))]
            with patch.dict("os.environ", {"RIGCHECK_ASSETS": str(root)}), patch.object(RiglibStub, "payload", _minimal_glb(1)):
                self._run_with_bpy(bpy, [_arm(), _mesh()], [], tmp=Path(t))
            self.assertEqual(calls, ["reload", "pack", "pack"])
            self.assertEqual(Path(bpy.data.images[0].filepath), target.resolve())

    def test_missing_named_mesh_refuses(self):
        _, riglib, _ = self._run([_arm(), _mesh("Body")], ["--mesh", "Nope"], expect_exit=2)
        self.assertEqual(riglib.calls, [])

    def test_missing_named_arm_refuses(self):
        _, riglib, _ = self._run([_arm("Rig"), _mesh()], ["--arm", "Nope"], expect_exit=2)
        self.assertEqual(riglib.calls, [])

    def test_default_arm_picks_most_def_bones(self):
        a1 = _arm("Few", n_def=2); a2 = _arm("Many", n_def=9)
        out, _, _ = self._run([a1, a2, _mesh()], [])
        self.assertIn("arm=Many", out, "默认骨架应取 DEF- 骨最多那副")

    def test_export_uses_riglib_not_own_gltf(self):
        src = (HERE / "tools/glb/glb_export.py").read_text(encoding="utf-8")
        self.assertIn("export_glb(str(out), def_bones=not a.keep_all_bones)", src)
        bad = [n for n in ast.walk(ast.parse(src))
               if isinstance(n, ast.Attribute) and n.attr == "export_scene"]
        self.assertFalse(bad, "导出参数必须只有 riglib 一份实现（AST 判，注释不算）")

    # ── --all：拆件件多对象交付（2026-12-07 芦花实测：72 件导出，单件导出会坍缩判词）──
    def test_keep_all_bones_flips_def_bones(self):
        """`--keep-all-bones` 的语义必须落在 riglib 参数上：def_bones=False。

        五十轮 Koharu：deform-only 会把经 MCH/ORG 过桥的 DEF 骨剪成新根（10 根），
        `vrm_inject` 要单根，于是整类资产出不了 `.vrm`。这里钉住"翻的是同一个参数"，
        而不是在脚本里另写一份 bpy.ops 导出参数。
        """
        for argv, want in (([], True), (["--keep-all-bones"], False)):
            out, riglib, _ = self._run([_arm("Rig"), _mesh("Body", verts=50)], argv)
            kw = riglib.calls[-1][1]
            self.assertEqual(kw.get("def_bones", True), want, "argv=%s" % argv)

    def test_all_exports_every_skinned_mesh(self):
        objs = [_arm("Rig"), _mesh("head_01", verts=90), _mesh("hair_long_L_01", verts=80),
                _mesh("cloth_long_R_01", verts=70), _mesh("unskinned", skinned=False)]
        out, riglib, _ = self._run(objs, ["--all"])
        self.assertEqual(len(riglib.calls), 1)
        self.assertIn("共 3)", out, "DONE 行应报出导出件数")
        self.assertNotIn("unskinned", out)

    def test_all_and_mesh_conflict(self):
        _, riglib, _ = self._run([_arm(), _mesh("Body")], ["--all", "--mesh", "Body"], expect_exit=2)
        self.assertEqual(riglib.calls, [], "--all 与 --mesh 互斥，不许静默取其一")

    # ── 导出后贴图对账（12-07 芦花实测：源有图、glb images=0、glb_gate 仍 PASS）──
    def test_tex_lost_blocks_export(self):
        _img = NS(name="tripo_rgb.jpg")
        mat = NS(node_tree=NS(nodes=[NS(type="TEX_IMAGE", image=_img)]))
        bpy = FakeBpy(); bpy.data.materials = [mat]
        RiglibStub.payload = _minimal_glb(0)
        with tempfile.TemporaryDirectory() as t:
            self._run_with_bpy(bpy, [_arm("Rig"), _mesh("Body", verts=50)], [], expect_exit=3, tmp=Path(t))

    def test_allow_no_tex_passes(self):
        _img = NS(name="tripo_rgb.jpg")
        mat = NS(node_tree=NS(nodes=[NS(type="TEX_IMAGE", image=_img)]))
        bpy = FakeBpy(); bpy.data.materials = [mat]
        RiglibStub.payload = _minimal_glb(0)
        with tempfile.TemporaryDirectory() as t:
            out, _, _ = self._run_with_bpy(bpy, [_arm("Rig"), _mesh("Body", verts=50)],
                                          ["--allow-no-tex"], tmp=Path(t))
        self.assertIn("TEXLINK|blend_images=1|glb_images=0", out)

    def test_textured_export_passes(self):
        _img = NS(name="t.jpg")
        mat = NS(node_tree=NS(nodes=[NS(type="TEX_IMAGE", image=_img)]))
        bpy = FakeBpy(); bpy.data.materials = [mat]
        RiglibStub.payload = _minimal_glb(1)
        with tempfile.TemporaryDirectory() as t:
            out, _, _ = self._run_with_bpy(bpy, [_arm("Rig"), _mesh("Body", verts=50)], [], tmp=Path(t))
        self.assertIn("glb_images=1", out)

    def test_unparsable_glb_is_not_tex_loss(self):
        """读不了 glb（桩产物）不能当贴图丢了，否则所有桩测试都会假红。"""
        _img = NS(name="t.jpg")
        mat = NS(node_tree=NS(nodes=[NS(type="TEX_IMAGE", image=_img)]))
        bpy = FakeBpy(); bpy.data.materials = [mat]
        RiglibStub.payload = b"glTF-fake"
        with tempfile.TemporaryDirectory() as t:
            out, _, _ = self._run_with_bpy(bpy, [_arm("Rig"), _mesh("Body", verts=50)], [], tmp=Path(t))
        self.assertIn("glb_images=?", out)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
