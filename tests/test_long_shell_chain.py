# -*- coding: utf-8 -*-
"""test_long_shell_chain.py — 长壳手术的五条硬契约（纯 stdlib + numpy 桩，不开 Blender）

为什么要有：`tools/geometry/long_shell_chain.py` 改的是 **DEF- 链骨**，错一次所有长裙摆/大袖/长发绑废，
而它零测试。docs/601 记了四连坑：骨名必须 `DEF-` 前缀（`rig_fixup` 只认它）、
`use_deform=True`、第一根挂 ANCHOR（长发是 `DEF-spine.006`）、第二根 `use_connect`。
再加一条行为契约：**0 候选时不写输出**（否则下游把没手术的 blend 当成做过）。

跑法：`python3 _rigcheck/test_long_shell_chain.py`（或 `run.py selftest`）
"""
from __future__ import annotations

import contextlib
import io
import runpy
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


class NS:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class V3:
    def __init__(self, t): self.x, self.y, self.z = t
SCRIPT = HERE / "tools/geometry/long_shell_chain.py"

STUB_BPY = '''
from types import SimpleNamespace as NS

class V3:
    def __init__(self, t): self.x, self.y, self.z = t

class Vert:
    def __init__(self, i, co, groups=()):
        self.index = i; self.co = V3(co); self.groups = list(groups)

class GroupRef:
    def __init__(self, g, w): self.group = g; self.weight = w

class Edges:
    def __init__(self, pairs): self._p = list(pairs)
    def __len__(self): return len(self._p)
    def foreach_get(self, kind, buf):
        assert kind == "vertices"
        for i, (a, b) in enumerate(self._p):
            buf[i * 2], buf[i * 2 + 1] = a, b
    def __iter__(self):
        for a, b in self._p: yield NS(vertices=(a, b))

class Verts(list):
    def foreach_get(self, kind, buf):
        assert kind == "co"
        for i, v in enumerate(self):
            buf[i*3], buf[i*3+1], buf[i*3+2] = v.co.x, v.co.y, v.co.z

class VGroups(list):
    def get(self, name):
        for g in self:
            if g.name == name: return g
        return None
    def new(self, name=""):
        g = NS(name=name, _i=len(self), add=lambda idx, w, mode: None,
               remove=lambda idx: None)
        self.append(g); return g

class MeshData:
    def __init__(self, verts, edges):
        self.vertices = Verts(verts); self.edges = Edges(edges); self.polygons = []

class Obj:
    def __init__(self, name, typ):
        self.name = name; self.type = typ; self.modifiers = []; self.data = None
        self.matrix_world = [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)]
    def select_set(self, v): pass

class Bone:
    def __init__(self, name):
        self.name = name; self.head = (0,0,0); self.tail = (0,0,0)
        self.use_deform = False; self.parent = None; self.use_connect = False

class EditBones(list):
    def __init__(self, names):
        super().__init__([Bone(n) for n in names]); self.created = []
    def get(self, name):
        for b in self: 
            if b.name == name: return b
        return None
    def new(self, name):
        b = Bone(name); b.created = True; self.append(b); self.created.append(name); return b

class Ops:
    def __init__(self, log): self.log = log
    @property
    def wm(self): return self
    @property
    def object(self): return self
    def open_mainfile(self, filepath=None): self.log.append(("open", filepath))
    def save_as_mainfile(self, filepath=None): self.log.append(("save", filepath))
    def mode_set(self, mode=None): self.log.append(("mode", mode))

def build(scene):
    log = []
    objs = []
    arm = Obj("Rig", "ARMATURE")
    arm.data = NS(bones=[Bone("DEF-spine"), Bone("DEF-thigh.L")],
                  edit_bones=EditBones(["DEF-spine", "DEF-spine.006", "DEF-thigh.L"]))
    mesh = Obj("Body", "MESH")
    vg = VGroups([NS(name="DEF-thigh.L", add=lambda *a: None, remove=lambda *a: None),
                  NS(name="DEF-spine", add=lambda *a: None, remove=lambda *a: None)])
    vg[0]._i, vg[1]._i = 0, 1
    mesh.vertex_groups = vg
    mesh.data = MeshData(scene["verts"], scene["edges"])
    mesh.modifiers = [NS(type="ARMATURE", object=arm)]
    objs += [arm, mesh]
    bpy = NS(data=NS(objects=objs),
             context=NS(view_layer=NS(objects=NS(active=None))),
             ops=Ops(log))
    return bpy, log
'''


def _scene(verts, edges, groups):
    """verts: [(x,y,z)]；groups: [(bone_index, weight)] 与 verts 等长。"""
    vs = [NS(index=i, co=V3(c), groups=[NS(group=g, weight=w) for g, w in groups[i]])
          for i, c in enumerate(verts)]
    return {"verts": vs, "edges": edges}


class LongShellChain(unittest.TestCase):
    def _run(self, scene, argv_extra=None, expect_exit=None):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "bpy.py").write_text(STUB_BPY, encoding="utf-8")
        (tmp / "mathutils.py").write_text("class Vector(tuple): pass\n", encoding="utf-8")
        sys.path.insert(0, str(tmp))
        try:
            import bpy  # noqa: F401  （桩模块，只为占住 import）
            stub, log = self._build(scene)
            mod = sys.modules["bpy"]
            mod.data, mod.context, mod.ops = stub.data, stub.context, stub.ops
            argv = ["tools/geometry/long_shell_chain.py", "--", "--blend", "in.blend", "--out", "out.blend"]
            argv += argv_extra or []
            old = sys.argv
            sys.argv = argv
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    runpy.run_path(str(SCRIPT), run_name="__main__")
            except SystemExit as e:
                if expect_exit is None:
                    raise
                self.assertEqual(e.code, expect_exit)
            finally:
                sys.argv = old
            return buf.getvalue(), log
        finally:
            sys.path.remove(str(tmp))
            for m in ("bpy", "mathutils"):
                sys.modules.pop(m, None)

    def _build(self, scene):
        ns = {}
        exec(STUB_BPY, ns)
        return ns["build"](scene)

    # ---- 场景：一个候选壳（200 点，z 0.30..0.79，两根 hostile 骨分食）+ 一个窗口外壳 ----
    def _candidate_scene(self, n_shell=200, zlo=0.30, zhi=0.79):
        verts, groups, edges = [], [], []
        for i in range(n_shell):
            z = zlo + (zhi - zlo) * (i / max(1, n_shell - 1))
            verts.append((0.0, 0.0, z))
            groups.append([(0, 1.0)] if i < n_shell // 2 else [(1, 1.0)])
            if i:
                edges.append((i - 1, i))
        # 第二个壳：z 0.90..0.95，窗口外
        base = n_shell
        for i in range(20):
            verts.append((0.0, 0.0, 0.90 + 0.05 * i / 19))
            groups.append([(0, 1.0)])
            if i:
                edges.append((base + i - 1, base + i))
        return _scene(verts, edges, groups)

    def test_candidate_is_found(self):
        out, _ = self._run(self._candidate_scene())
        self.assertIn("candidates=1", out)
        self.assertIn("hostile=DEF-spine,DEF-thigh.L", out)

    def test_chain_bones_follow_four_traps(self):
        scene = self._candidate_scene()
        out, log = self._run(scene)
        self.assertIn("DEF-shell01_01", out)
        self.assertIn("DEF-shell01_02", out)
        self.assertIn(("save", "out.blend"), log)

    def test_prefix_must_be_def(self):
        src = SCRIPT.read_text(encoding="utf-8")
        line = next(l for l in src.splitlines() if l.startswith('PREFIX = kv("--prefix"'))
        self.assertIn('"DEF-', line, "默认骨名必须以 DEF- 开头（docs/601 四连坑）")

    def test_use_deform_and_parent_set(self):
        src = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("b1.use_deform=True", src)
        self.assertIn("b2.use_deform=True", src)
        self.assertIn("b1.parent=anchor", src)
        self.assertIn("b2.parent=b1", src)
        self.assertIn("b2.use_connect=True", src)

    def test_zero_candidate_writes_nothing(self):
        out, log = self._run(self._candidate_scene(n_shell=50),
                             argv_extra=["--min-verts", "500"], expect_exit=3)
        self.assertIn("0 候选", out)
        self.assertNotIn("save", [a for a, _ in log], "0 候选不许写输出")

    def test_weights_are_replaced_not_added(self):
        src = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("remove([i])", src, "权重必须先移除原组再写新组")
        self.assertIn("w1 = 1.0-w2", src, "两段权重必须互补")


if __name__ == "__main__":
    unittest.main(verbosity=2)
