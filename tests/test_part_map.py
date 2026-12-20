# -*- coding: utf-8 -*-
"""test_part_map.py — `_PART` 部件映射表校验器（纯 stdlib，合成 GLB 负控）

钉住：sha 绑定、属性/计数/整数校验、声明 ID 集与实际 `_PART` 集一致、
角色名走 part_roles 单一真源、覆盖率只统计实际顶点。
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from tools.part import part_map as pm  # noqa: E402

# CLI 子进程按 UTF-8 出字（仓库全程 PYTHONIOENCODING=utf-8），
# 父进程别用本地代码页解码：Windows 上默认 GBK 会把中文诊断读崩（fail.stdout 变 None）。
_CLI_ENV = dict(os.environ, PYTHONIOENCODING="utf-8")


def _make_glb(path: Path, values, *, attr="_PART", pos_count=None, with_attr=True, indices=None):
    raw = struct.pack("<%df" % len(values), *[float(v) for v in values]) if values else b""
    # 第二段 bufferView 充当 POSITION 的占位（只读 count，不读数据）
    pos = raw[: 4 * len(values)]
    bin_chunk = raw + (b"\0" * ((4 - len(raw) % 4) % 4))
    views = [{"buffer": 0, "byteOffset": 0, "byteLength": len(raw)}]
    accs = [{"bufferView": 0, "componentType": 5126, "count": len(values), "type": "SCALAR"}]
    attrs = {}
    if with_attr:
        attrs[attr] = 0
    # POSITION 用第二个 accessor 指向同一 view（count 可单独指定）
    views.append({"buffer": 0, "byteOffset": 0, "byteLength": len(pos)})
    accs.append({"bufferView": 1, "componentType": 5126, "count": pos_count if pos_count is not None else len(values), "type": "SCALAR"})
    attrs["POSITION"] = 1
    prim = {"attributes": attrs}
    if indices is not None:
        ib = struct.pack("<%dI" % len(indices), *[int(x) for x in indices])
        off = len(bin_chunk)
        bin_chunk += ib
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(ib)})
        accs.append({"bufferView": 2, "componentType": 5125, "count": len(indices), "type": "SCALAR"})
        prim["indices"] = 2
    doc = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(bin_chunk)}],
        "bufferViews": views,
        "accessors": accs,
        "meshes": [{"primitives": [prim]}],
    }
    js = json.dumps(doc).encode("utf-8")
    js += b" " * ((4 - len(js) % 4) % 4)
    bin_chunk += b"\0" * ((4 - len(bin_chunk) % 4) % 4)
    total = 12 + 8 + len(js) + 8 + len(bin_chunk)
    data = struct.pack("<4sII", b"glTF", 2, total)
    data += struct.pack("<II", len(js), 0x4E4F534A) + js
    data += struct.pack("<II", len(bin_chunk), 0x004E4942) + bin_chunk
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


class TestPartMap(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.td = Path(self._td.name)
        self.glb = self.td / "x.glb"
        self.map = self.td / "x.partmap.json"

    def tearDown(self):
        self._td.cleanup()

    def _map(self, sha, ids=(0, 1, 2), roles=None, **kw):
        d = {
            "schema": 1, "asset": "ch_x", "attr": "_PART", "map_rev": 1,
            "updated": "2026-12-17", "glb_sha256": sha,
            "declared_ids": list(ids),
            "roles": roles if roles is not None else {
                "0": {"role": "hair", "label": "头发", "side": "M", "conf": "high"},
                "1": "cloth_skirt",
            },
        }
        d.update(kw)
        return d

    def _codes(self, res):
        return {c["code"] for c in res["codes"]}

    def test_pass_with_partial_roles_and_coverage(self):
        sha = _make_glb(self.glb, [0, 0, 1, 1, 1, 2])
        res = pm.validate(str(self.glb), self._map(sha))
        self.assertEqual(res["verdict"], "PASS", res["codes"])
        self.assertEqual(res["total_parts"], 3)
        self.assertEqual(res["mapped_parts"], 2)
        self.assertEqual(res["mapped_vertices"], 5)
        self.assertAlmostEqual(res["coverage"], 0.8333, places=4)
        self.assertEqual(res["roles"]["1"], {"role": "cloth_skirt"})

    def test_glb_sha_mismatch_fails(self):
        _make_glb(self.glb, [0, 1])
        res = pm.validate(str(self.glb), self._map("0" * 64, ids=(0, 1)))
        self.assertEqual(res["verdict"], "FAIL")
        self.assertIn("GLB_SHA_MISMATCH", self._codes(res))
        self.assertFalse(res["sha_match"])

    def test_missing_part_attr_fails(self):
        sha = _make_glb(self.glb, [0, 1], with_attr=False)
        res = pm.validate(str(self.glb), self._map(sha, ids=(0, 1)))
        self.assertEqual(res["verdict"], "FAIL")
        self.assertIn("PART_ATTR_MISSING", self._codes(res))

    def test_non_integer_and_negative_values_fail(self):
        sha = _make_glb(self.glb, [0.5, -1.0])
        res = pm.validate(str(self.glb), self._map(sha, ids=(0, 1), roles={}))
        self.assertEqual(res["verdict"], "FAIL")
        self.assertIn("PART_NON_INTEGER", self._codes(res))
        self.assertIn("PART_NEGATIVE", self._codes(res))

    def test_unknown_and_missing_ids_fail(self):
        sha = _make_glb(self.glb, [0, 0, 3])
        res = pm.validate(str(self.glb), self._map(sha, ids=(0, 1, 2)))
        self.assertEqual(res["verdict"], "FAIL")
        self.assertIn("IDS_UNKNOWN", self._codes(res))
        self.assertIn("IDS_MISSING", self._codes(res))
        self.assertEqual(res["unknown_ids"], [3])
        self.assertEqual(res["missing_ids"], [1, 2])

    def test_role_name_and_id_validation(self):
        sha = _make_glb(self.glb, [0, 1])
        d = self._map(sha, ids=(0, 1), roles={"0": "hat", "9": "hair", "1": "shoe"})
        res = pm.validate(str(self.glb), d)
        self.assertEqual(res["verdict"], "FAIL")
        codes = self._codes(res)
        self.assertIn("MAP_ROLE_BAD", codes)
        self.assertIn("MAP_ROLE_UNKNOWN", codes)

    def test_side_and_conf_validation(self):
        sha = _make_glb(self.glb, [0])
        d = self._map(sha, ids=(0,), roles={"0": {"role": "hair", "side": "X", "conf": "certain"}})
        res = pm.validate(str(self.glb), d)
        self.assertEqual(res["verdict"], "FAIL")
        msgs = " ".join(c["msg"] for c in res["codes"])
        self.assertIn("side", msgs)
        self.assertIn("conf", msgs)

    def test_position_count_mismatch_fails(self):
        sha = _make_glb(self.glb, [0, 1, 2], pos_count=5)
        res = pm.validate(str(self.glb), self._map(sha, ids=(0, 1, 2)))
        self.assertEqual(res["verdict"], "FAIL")
        self.assertIn("PART_COUNT_MISMATCH", self._codes(res))

    def test_select_by_role_and_part(self):
        sha = _make_glb(self.glb, [0, 0, 0, 1, 1, 2, 2, 2],
                        indices=[0, 1, 2, 3, 4, 3, 5, 6, 7])
        doc = self._map(sha, ids=(0, 1, 2), roles={"0": "hair", "1": "shoe"})
        r = pm.select(str(self.glb), doc, roles=["hair"])
        self.assertEqual(r["verdict"], "PASS", r)
        self.assertEqual(r["selected_parts"], [0])
        self.assertEqual(r["total_selected_vertices"], 3)
        self.assertEqual(r["total_selected_triangles"], 1)
        self.assertEqual(r["primitives"][0]["vertex_runs"], [[0, 3]])
        self.assertEqual(r["primitives"][0]["triangle_runs"], [[0, 1]])
        self.assertEqual(r["per_part"]["0"], {"role": "hair", "vertices": 3, "triangles": 1})
        r2 = pm.select(str(self.glb), doc, parts=[2])
        self.assertEqual(r2["selected_parts"], [2])
        self.assertEqual(r2["total_selected_vertices"], 3)
        self.assertEqual(r2["total_selected_triangles"], 1)
        self.assertIsNone(r2["per_part"]["2"]["role"])

    def test_select_rejects_invalid_map(self):
        sha = _make_glb(self.glb, [0, 1])
        doc = self._map(sha, ids=(0, 1), roles={"0": "hair"})
        doc["glb_sha256"] = "f" * 64
        r = pm.select(str(self.glb), doc, roles=["hair"])
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("GLB_SHA_MISMATCH", {c["code"] for c in r["codes"]})

    def test_resolve_selection_union_unknowns(self):
        sha = _make_glb(self.glb, [0, 1, 2])
        doc = self._map(sha, ids=(0, 1, 2), roles={"0": "hair", "1": "shoe"})
        r = pm.resolve_selection(doc, roles=["hair"], parts=[2, 99])
        self.assertEqual(r["verdict"], "PASS", r)
        self.assertEqual(r["selected_parts"], [0, 2, 99])
        self.assertEqual(r["unknown_parts"], [99])
        self.assertEqual(r["unknown_roles"], [])
        self.assertEqual(r["role_parts"], [0])
        r2 = pm.resolve_selection(doc, roles=["hat"])
        self.assertEqual(r2["unknown_roles"], ["hat"])
        self.assertEqual(r2["selected_parts"], [])
        r3 = pm.resolve_selection(doc)
        self.assertEqual(r3["selected_parts"], [0, 1])

    def test_resolve_selection_shape_fail(self):
        r = pm.resolve_selection({"schema": 9, "declared_ids": [0], "roles": {}}, roles=["hair"])
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("MAP_SHAPE_BAD", {c["code"] for c in r["codes"]})

    def test_role_taxonomy_single_source(self):
        from tools.part import part_roles as pr
        self.assertEqual(set(pm.ALLOWED_ROLES), set(pr._ROLE_FAMILIES.keys()))

    def test_select_rejects_unknown_and_empty(self):
        sha = _make_glb(self.glb, [0, 1])
        doc = self._map(sha, ids=(0, 1), roles={"0": "hair"})
        r = pm.select(str(self.glb), doc, roles=["hat"])
        self.assertEqual(r["verdict"], "FAIL")
        self.assertIn("ROLE_UNKNOWN", {c["code"] for c in r["codes"]})
        r2 = pm.select(str(self.glb), doc, parts=[9])
        self.assertEqual(r2["verdict"], "FAIL")
        self.assertIn("PART_REQUEST_UNKNOWN", {c["code"] for c in r2["codes"]})
        doc_empty = self._map(sha, ids=(0, 1), roles={})
        r3 = pm.select(str(self.glb), doc_empty)
        self.assertEqual(r3["verdict"], "FAIL")
        self.assertIn("SELECT_EMPTY", {c["code"] for c in r3["codes"]})

    def test_cli_exit_codes(self):
        sha = _make_glb(self.glb, [0, 1])
        self.map.write_text(json.dumps(self._map(sha, ids=(0, 1)), ensure_ascii=False), encoding="utf-8")
        ok = subprocess.run([sys.executable, str(HERE / "tools" / "part" / "part_map.py"),
                             "check", str(self.glb), str(self.map)],
                            capture_output=True, text=True, timeout=30,
                            encoding="utf-8", env=_CLI_ENV)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("PART_MAP PASS", ok.stdout)
        bad = dict(self._map(sha, ids=(0, 1)), glb_sha256="f" * 64)
        self.map.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        fail = subprocess.run([sys.executable, str(HERE / "tools" / "part" / "part_map.py"),
                               "check", str(self.glb), str(self.map)],
                              capture_output=True, text=True, timeout=30,
                              encoding="utf-8", env=_CLI_ENV)
        self.assertEqual(fail.returncode, 1)
        self.assertIn("GLB_SHA_MISMATCH", fail.stdout)
        # 合法映射 + 未知角色：select 必须 rc=1，不能把空选择当 PASS
        self.map.write_text(json.dumps(self._map(sha, ids=(0, 1), roles={"0": "hair"}),
                                       ensure_ascii=False), encoding="utf-8")
        bad_role = subprocess.run([sys.executable, str(HERE / "tools" / "part" / "part_map.py"),
                                   "select", str(self.glb), str(self.map), "--role", "hat"],
                                  capture_output=True, text=True, timeout=30,
                                  encoding="utf-8", env=_CLI_ENV)
        self.assertEqual(bad_role.returncode, 1, bad_role.stdout + bad_role.stderr)
        self.assertIn("ROLE_UNKNOWN", bad_role.stdout)


if __name__ == "__main__":
    unittest.main()
