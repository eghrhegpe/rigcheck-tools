# -*- coding: utf-8 -*-
"""tests/test_fbx_sunset.py — FBX→OBJ 覆盖只读扫描的回归（2026-12-29）

钉住三件事：
1) 分类口径：静态 FBX + 同 stem OBJ 面数/quad/tri 全等才 REMOVABLE；带骨/动作 KEEP_RIGGED
   永不提示删；FBX 导入失败但 OBJ 在 → REMOVABLE_CORRUPT_FBX；无 OBJ 静态件 → NEEDS_CONVERT。
2) 只读：扫描前后文件集合与字节不变，不删不改。
3) 缓存：按 size+mtime 命中时不启动 Blender；过期/首次才探测并回写缓存。

跑法：python _rigcheck\\run.py selftest --only fbx_sunset
"""
from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.part import fbx_sunset  # noqa: E402

# 4 顶点 / 5 面（1 quad + 2 tri + 2 ngon），与 _meta() 的面型计数对齐
_OBJ_BYTES = (
    b"v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n"
    b"f 1 2 3 4\nf 1 2 3\nf 1 2 4\nf 1 2 3 4 1\nf 1 2 3 4 2\n"
)


def _meta(**kw):
    base = {"ok": True, "verts": 4, "polys": 5, "quads": 1, "tris": 2, "ngons": 2,
            "uv_layers": 0, "armatures": 0, "bones": 0, "actions": 0, "meshes": 1}
    base.update(kw)
    return base


def _obj(**kw):
    base = {"v": 4, "vt": 0, "faces": 5, "quads": 1, "tris": 2, "ngons": 2}
    base.update(kw)
    return base


class TestObjStats(unittest.TestCase):
    def test_parse_counts(self):
        text = (
            "# comment\n"
            "v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n"
            "vt 0 0\nvt 1 0\n"
            "f 1 2 3\n"
            "f 1/1 2/2 3/1 4/2\n"
            "f 1 2 3 4 5\n"
        )
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.obj"
            p.write_text(text, encoding="utf-8")
            s = fbx_sunset.obj_stats(p)
        self.assertEqual(s, {"v": 4, "vt": 2, "faces": 3, "quads": 1, "tris": 1, "ngons": 1})


class TestClassify(unittest.TestCase):
    def test_removable_match(self):
        st, why = fbx_sunset.classify_fbx(_meta(), _obj())
        self.assertEqual(st, "REMOVABLE")
        self.assertIn("面型一致", why)

    def test_removable_unwelded_obj(self):
        st, why = fbx_sunset.classify_fbx(_meta(verts=4), _obj(v=6))
        self.assertEqual(st, "REMOVABLE")
        self.assertIn("未焊", why)

    def test_rigged_kept_even_with_obj(self):
        for kw in ({"armatures": 1, "bones": 41}, {"actions": 1}):
            st, why = fbx_sunset.classify_fbx(_meta(**kw), _obj())
            self.assertEqual(st, "KEEP_RIGGED", kw)
            self.assertIn("保留", why)

    def test_corrupt_with_and_without_obj(self):
        st, _ = fbx_sunset.classify_fbx({"ok": False, "error": "nested sentinel"}, _obj())
        self.assertEqual(st, "REMOVABLE_CORRUPT_FBX")
        st, why = fbx_sunset.classify_fbx(
            {"ok": False, "error": "Error: Couldn't open file 'D:\\\\x\\\\a.fbx' "
             "(failed to read nested block sentinel, expected all bytes to be 0)"}, None)
        self.assertEqual(st, "CORRUPT_FBX_NO_OBJ")
        self.assertIn("nested block sentinel", why)

    def test_corrupt_no_obj(self):
        st, _ = fbx_sunset.classify_fbx({"ok": False, "error": "nested sentinel"}, None)
        self.assertEqual(st, "CORRUPT_FBX_NO_OBJ")

    def test_needs_convert_with_glb_flag(self):
        st, why = fbx_sunset.classify_fbx(_meta(), None, has_glb=True)
        self.assertEqual(st, "NEEDS_CONVERT")
        self.assertIn("GLB", why)
        st, why = fbx_sunset.classify_fbx(_meta(), None, has_glb=False)
        self.assertEqual(st, "NEEDS_CONVERT")
        self.assertNotIn("GLB", why)

    def test_mismatch_faces_and_uv(self):
        st, why = fbx_sunset.classify_fbx(_meta(), _obj(faces=6))
        self.assertEqual(st, "MISMATCH")
        self.assertIn("面型不一致", why)
        st, why = fbx_sunset.classify_fbx(_meta(uv_layers=1), _obj(vt=0))
        self.assertEqual(st, "MISMATCH")
        self.assertIn("UV", why)
        st, _ = fbx_sunset.classify_fbx(_meta(uv_layers=1), _obj(vt=8))
        self.assertEqual(st, "REMOVABLE")


def _touch(root: Path, rel: str, data: bytes):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _seed_cache(root: Path, cache_path: Path, rels, overrides=None):
    entries = {}
    overrides = overrides or {}
    for rel in rels:
        p = root / rel
        st = p.stat()
        entries[rel] = {
            "size": st.st_size,
            "mtime_ns": st.st_mtime_ns,
            "meta": overrides.get(rel, _meta()),
        }
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps({"version": 1, "entries": entries}, ensure_ascii=False),
                          encoding="utf-8")


class TestScanReadOnlyAndCache(unittest.TestCase):
    def test_scan_classifies_and_is_read_only(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "assets"
            fbx = "角色/甲/生成源/a.fbx"
            _touch(root, fbx, b"fbx-a")
            _touch(root, "角色/甲/生成源/a.obj", _OBJ_BYTES)
            _touch(root, "角色/甲/生成源/b.fbx", b"fbx-b")
            _touch(root, "角色/甲/生成源/b.obj", _OBJ_BYTES)
            _touch(root, "角色/甲/动作/c.fbx", b"fbx-c")
            _touch(root, "角色/甲/动作/c.obj", _OBJ_BYTES)
            _touch(root, "角色/甲/生成源/d.fbx", b"fbx-d")
            _touch(root, "角色/甲/生成源/d.obj", _OBJ_BYTES)
            _touch(root, "角色/甲/生成源/e.fbx", b"fbx-e")
            _touch(root, "角色/甲/生成源/e.glb", b"glb-e")
            cache_path = Path(td) / "cache.json"
            rels = [fbx, "角色/甲/生成源/b.fbx", "角色/甲/动作/c.fbx",
                    "角色/甲/生成源/d.fbx", "角色/甲/生成源/e.fbx"]
            _seed_cache(root, cache_path, rels, overrides={
                "角色/甲/生成源/b.fbx": _meta(polys=9),
                "角色/甲/动作/c.fbx": _meta(armatures=1, bones=41),
                "角色/甲/生成源/d.fbx": {"ok": False, "error": "bad nested block"},
            })
            before = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
            with mock.patch.object(fbx_sunset.blender_path, "try_find",
                                   side_effect=AssertionError("cache hit 不该启动 Blender")):
                rep = fbx_sunset.scan(root, cache_path=cache_path)
            after = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
            self.assertEqual(before, after)
            s = rep["summary"]
            self.assertTrue(rep["read_only"])
            self.assertEqual(s["fbx_total"], 5)
            self.assertEqual(s["probed_now"], 0)
            self.assertEqual(s["status_counts"]["REMOVABLE"], 1)
            self.assertEqual(s["status_counts"]["MISMATCH"], 1)
            self.assertEqual(s["status_counts"]["KEEP_RIGGED"], 1)
            self.assertEqual(s["status_counts"]["REMOVABLE_CORRUPT_FBX"], 1)
            self.assertEqual(s["status_counts"]["NEEDS_CONVERT"], 1)
            self.assertEqual(s["removable_total"], 2)
            by_path = {it["path"]: it for it in rep["items"]}
            self.assertTrue(by_path["角色/甲/生成源/e.fbx"]["has_glb"])
            txt = fbx_sunset.render_text(rep, list_limit=1)
            self.assertIn("FBX_SUNSET", txt)
            self.assertIn("可提醒移除", txt)
            self.assertIn("KEEP_RIGGED", txt)
            self.assertIn("不执行删除", txt)

    def test_missing_blender_is_reported(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "assets"
            _touch(root, "角色/甲/x.fbx", b"fbx-x")
            with mock.patch.object(fbx_sunset.blender_path, "try_find", return_value=None):
                with self.assertRaises(fbx_sunset.FbxSunsetError):
                    fbx_sunset.scan(root, cache_path=Path(td) / "cache.json")

    def test_probe_runs_on_miss_and_caches_result(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "assets"
            fbx = "角色/甲/生成源/x.fbx"
            _touch(root, fbx, b"fbx-x")
            _touch(root, "角色/甲/生成源/x.obj", _OBJ_BYTES)
            cache_path = Path(td) / "cache.json"

            def fake_capture(cmd, **kw):
                li = cmd.index("--_probe-list") + 1
                oi = cmd.index("--_probe-out") + 1
                paths = Path(cmd[li]).read_text(encoding="utf-8").splitlines()
                Path(cmd[oi]).write_text(json.dumps(
                    [{"path": p, "ok": True, "verts": 4, "polys": 5, "quads": 1,
                      "tris": 2, "ngons": 2, "uv_layers": 0, "meshes": 1,
                      "armatures": 0, "bones": 0, "actions": 0} for p in paths]),
                    encoding="utf-8")
                return types.SimpleNamespace(returncode=0, stdout="")

            def real_argv(exe, script, *args, **kw):
                out = [exe, "-b", "--factory-startup", "-P", script, "--"]
                out.extend(str(a) for a in args)
                return out

            with mock.patch.object(fbx_sunset, "CACHE_DIR", Path(td) / "work"), \
                 mock.patch.object(fbx_sunset.blender_path, "try_find", return_value="blender-x"), \
                 mock.patch.object(fbx_sunset.blender_path, "blender_argv", side_effect=real_argv), \
                 mock.patch.object(fbx_sunset, "run_capture", side_effect=fake_capture):
                rep = fbx_sunset.scan(root, cache_path=cache_path)
                self.assertEqual(rep["summary"]["probed_now"], 1)
                self.assertEqual(rep["summary"]["status_counts"]["REMOVABLE"], 1)
                rep2 = fbx_sunset.scan(root, cache_path=cache_path)
                self.assertEqual(rep2["summary"]["probed_now"], 0)
                self.assertEqual(rep2["summary"]["status_counts"]["REMOVABLE"], 1)


if __name__ == "__main__":
    unittest.main()