# -*- coding: utf-8 -*-
"""test_part_export.py — export_glb 的 `_PART` 自定义属性契约（2026-12-17）

背景：fixed_outfit 档不拆件，交付件上唯一语义选择键是 `_PART`（源 mesh 的 `part`
逐顶点整型分区）。莲 v24 实测：导出器只在 `export_attributes=True` 且属性带 `_`
前缀时才写入 glTF；`export_attributes=True` 对无 `_PART` 的件逐字节无影响。

钉住：
1. 选中的 mesh 有 `part` → 导出瞬间存在 `_PART`（值逐点拷贝），导出后移除；`part` 不动；
2. 无 `part` 的 mesh → 不建 `_PART`，但 `export_attributes=True` 仍开（对基线字节无影响）；
3. 已有 `_PART` 不覆盖、不删除；
4. `part_attr=False` 不拷贝（排障/旧口径）；
5. 导出抛异常也清理临时 `_PART`；
6. def_bones / animation_mode 等既有参数不丢。

跑法：python3 _rigcheck/testrun.py test_part_export
"""
from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import riglib  # noqa: E402


class _AttrData:
    def __init__(self, vals):
        self.vals = list(vals)

    def __len__(self):
        return len(self.vals)

    def foreach_get(self, key, seq):
        assert key == "value"
        for i, v in enumerate(self.vals):
            seq[i] = v

    def foreach_set(self, key, seq):
        assert key == "value"
        self.vals = list(seq)


class _Attr:
    def __init__(self, name, domain, data, dtype="INT"):
        self.name = name
        self.domain = domain
        self.data_type = dtype
        self.data = _AttrData(data)


class _Attrs:
    def __init__(self, items=None):
        self._d = {}
        for name, a in (items or {}).items():
            self._d[name] = a

    def get(self, name):
        return self._d.get(name)

    def new(self, name, dtype, domain):
        assert name not in self._d, "重复创建属性"
        a = _Attr(name, domain, [0] * self._n)
        self._d[name] = a
        return a

    def remove(self, attr):
        assert self._d.get(attr.name) is attr
        del self._d[attr.name]


class _MeshData:
    def __init__(self, attrs):
        self.attributes = attrs


class _Obj:
    def __init__(self, name, kind="MESH", attrs=None):
        self.name = name
        self.type = kind
        self.data = _MeshData(attrs) if kind == "MESH" else None


class _FakeBpy(types.ModuleType):
    def __init__(self, selected, fail_export=False):
        super().__init__("bpy")
        self._selected = selected
        self._fail = fail_export
        self.calls = []
        self.context = types.SimpleNamespace(selected_objects=list(selected))
        self.ops = types.SimpleNamespace(export_scene=types.SimpleNamespace(gltf=self._gltf))

    def _gltf(self, **kw):
        # 导出瞬间快照：此时应能看到临时 _PART
        self.calls.append((dict(kw), {o.name: sorted(o.data.attributes._d) for o in self._selected if o.type == "MESH"}))
        if self._fail:
            raise RuntimeError("export boom")


class TestPartExport(unittest.TestCase):
    def setUp(self):
        self._saved = sys.modules.get("bpy")

    def tearDown(self):
        if self._saved is not None:
            sys.modules["bpy"] = self._saved
        else:
            sys.modules.pop("bpy", None)

    def _run(self, selected, **kw):
        fake = _FakeBpy(selected, fail_export=kw.pop("fail_export", False))
        sys.modules["bpy"] = fake
        try:
            riglib.export_glb("/tmp/x.glb", **kw)
            err = None
        except RuntimeError as e:
            err = e
        return fake, err

    def _mesh_with(self, vals, prefix="_n", name="Body"):
        n = len(vals)
        attrs = _Attrs()
        attrs._n = n
        attrs._d["part"] = _Attr("part", "POINT", vals)
        return _Obj(name, attrs=attrs)

    def test_part_copied_to_PART_only_during_export_and_cleaned(self):
        m = self._mesh_with([0, 4, 103])
        fake, err = self._run([m])
        self.assertIsNone(err)
        kw, snap = fake.calls[0]
        self.assertEqual(snap["Body"], ["_PART", "part"], "导出瞬间应有临时 _PART")
        self.assertIs(kw.get("export_attributes"), True)
        self.assertEqual(m.data.attributes._d["part"].data.vals, [0, 4, 103], "源 part 不被改")
        self.assertNotIn("_PART", m.data.attributes._d, "导出后必须清理临时属性")

    def test_no_part_mesh_gets_no_PART_but_export_attributes_on(self):
        attrs = _Attrs(); attrs._n = 3
        attrs._d["UVMap"] = _Attr("UVMap", "POINT", [0, 0, 0])
        m = _Obj("Body", attrs=attrs)
        fake, err = self._run([m])
        self.assertIsNone(err)
        kw, snap = fake.calls[0]
        self.assertEqual(snap["Body"], ["UVMap"])
        self.assertIs(kw.get("export_attributes"), True, "无 _PART 时该开关字节无影响，保持一致")

    def test_existing_PART_not_overwritten_or_removed(self):
        m = self._mesh_with([0, 1, 2])
        m.data.attributes._d["part"] = _Attr("part", "POINT", [0, 1, 2])
        m.data.attributes._d["_PART"] = _Attr("_PART", "POINT", [9, 9, 9])
        fake, err = self._run([m])
        self.assertIsNone(err)
        _kw, snap = fake.calls[0]
        self.assertEqual(snap["Body"], ["_PART", "part"])
        self.assertEqual(m.data.attributes._d["_PART"].data.vals, [9, 9, 9], "已有 _PART 原样")
        self.assertIn("_PART", m.data.attributes._d, "已有的不归我们删")

    def test_part_attr_false_skips_copy(self):
        m = self._mesh_with([0, 1])
        fake, err = self._run([m], part_attr=False)
        self.assertIsNone(err)
        _kw, snap = fake.calls[0]
        self.assertEqual(snap["Body"], ["part"])

    def test_cleanup_on_export_exception(self):
        m = self._mesh_with([0, 1])
        _fake, err = self._run([m], fail_export=True)
        self.assertIsInstance(err, RuntimeError)
        self.assertNotIn("_PART", m.data.attributes._d, "导出失败也要清理临时属性")

    def test_non_mesh_and_def_bones_animation_mode_preserved(self):
        m = self._mesh_with([0, 1])
        arm = _Obj("Rig", kind="ARMATURE")
        fake, err = self._run([m, arm], def_bones=False, animation_mode="ACTIONS")
        self.assertIsNone(err)
        kw, _snap = fake.calls[0]
        self.assertIs(kw.get("export_def_bones"), False)
        self.assertEqual(kw.get("export_animation_mode"), "ACTIONS")
        self.assertEqual(kw.get("use_selection"), True)
        self.assertEqual(kw.get("export_apply"), False)


if __name__ == "__main__":
    unittest.main()