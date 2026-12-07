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

HERE = Path(__file__).resolve().parent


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


class RiglibStub:
    def __init__(self, tmp):
        self.tmp = tmp; self.calls = []
    def export_glb(self, out):
        self.calls.append(out)
        Path(out).write_bytes(b"glTF-fake")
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
            sys.modules.pop("glb_export", None)
            mod = importlib.import_module("glb_export")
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
        src = (HERE / "glb_export.py").read_text(encoding="utf-8")
        self.assertIn("export_glb(str(out))", src)
        bad = [n for n in ast.walk(ast.parse(src))
               if isinstance(n, ast.Attribute) and n.attr == "export_scene"]
        self.assertFalse(bad, "导出参数必须只有 riglib 一份实现（AST 判，注释不算）")

    # ── --all：拆件件多对象交付（2026-12-07 芦花实测：72 件导出，单件导出会坍缩判词）──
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


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
