# -*- coding: utf-8 -*-
"""G1 SELF_INTERSECT evidence 接查看器的来源闸门。

面号只有在「当前登记源件 = G1 测过的同一份字节 + 同一解析格式 + 可核对三角化面数」
时才允许进入 3D 高亮；任一环不确定都必须返回 UNKNOWN/REJECT，不按文件名猜。
"""
from __future__ import annotations

import copy
import importlib.util
import json
import os
import struct
import tempfile
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.viewer import viewer_serve as vs  # noqa: E402
from tools.part import part_peek  # noqa: E402

# 几何库在分层布局的 tools/ 族目录下（tools/geometry、tools/part、tools/glb）。
# 一律走包路径 import（module 段是 "tools"）：裸顶层名 import 会被 cleanroom_audit
# 的 A1 闸当成未声明的第三方依赖（A1 只认一级目录下的本地件，分层后认不到）。
from tools.geometry import self_intersect as _si  # noqa: E402
from tools.part import obj_three as _obj_three  # noqa: E402
from tools.glb import glbchunk as _glbchunk  # noqa: E402

triangulate = _si.triangulate

_spec = importlib.util.spec_from_file_location(
    "_test_obj_three_uv", str(HERE / "tests" / "test_obj_three_uv.py"))
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
_write_glb = _mod._write_glb


SHA = "abcdef0123456789"
FULL_SHA = SHA + "1" * 48


def _g1(*, ext=".glb", face_count=20, evidence=None, src_sha=SHA):
    tri_key = "tri" if ext == ".glb" else "tri_equiv"
    return {
        "verdict": "BLOCKED",
        "tool_rev": 9,
        "src_file": "源件" + ext,
        "src_sha256": src_sha,
        "readouts": {tri_key: face_count},
        "checks": [{
            "code": "SELF_INTERSECT",
            "level": "BLOCKED",
            "exec": "OK",
            "face_order": {"encoding":"u32le-v1", "source_sha256": FULL_SHA,
                           "indices_sha256":"2" * 64, "source_snapshot":1},
            "detail": "深穿 1 处",
            "action": "修深穿",
            "evidence": evidence if evidence is not None else [{
                "face_a": 7,
                "face_b": 12851,
                "type": "TRANSVERSE",
                "position": [0.089848, 0.539027, 0.071807],
                "depth_mm": 26.53,
                "pen_mm": 26.53,
                "out_mm": 12.18,
            }],
        }],
    }


class TestG1EvidencePayload(unittest.TestCase):
    def _call(self, g1, *, src="C:/fake/source.glb", rel="原始/source.glb",
              cur_sha=SHA, full_sha=FULL_SHA, ledger=None, **kwargs):
        rec = {"dir": "测试资产", "model_dirs": []}
        doc = ledger if ledger is not None else {"checks": {"g1gate": g1}}
        with mock.patch.object(vs, "_status_asset", return_value=rec), \
             mock.patch.object(vs, "_whitelist_obj", return_value=src), \
             mock.patch.object(vs, "_src_sha", return_value=cur_sha), \
             mock.patch.object(vs, "_source_sha256", return_value=full_sha), \
             mock.patch.object(vs, "_ledger_file", return_value="C:/fake/asset.json"), \
             mock.patch.object(vs, "_load_json_checked", return_value=doc):
            return vs._g1_evidence_payload("测试资产", rel, **kwargs)

    def test_safe_returns_real_evidence_and_faces(self):
        body, code = self._call(_g1(face_count=20000))
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["verdict"], "SAFE")
        self.assertIs(body["face_mapping_safe"], True)
        self.assertEqual(body["face_count"], 20000)
        self.assertEqual(body["faces"], [7, 12851])

    def test_safe_dedupes_and_allows_null_face_b(self):
        g1 = _g1(face_count=12, evidence=[
            {"face_a": 7, "face_b": 7},
            {"face_a": 3, "face_b": None, "type": "DEGENERATE_GEOMETRY"},
        ])
        body, code = self._call(g1)
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"], body)
        self.assertEqual(body["faces"], [3, 7])
        self.assertEqual(len(body["evidence"]), 2)

    def test_sha_mismatch_rejects_without_evidence(self):
        body, code = self._call(_g1(evidence=[{"face_a": 1, "face_b": 2}]),
                                cur_sha="0000000000000000")
        self.assertEqual(code, 200)
        self.assertFalse(body["ok"])
        self.assertEqual(body["verdict"], "REJECT")
        self.assertIs(body["face_mapping_safe"], False)
        self.assertEqual(body["evidence"], [])
        self.assertEqual(body["faces"], [])
        self.assertIn("SHA 不一致", body["reason"])

    def test_legacy_without_order_witness_is_read_only(self):
        g1 = _g1(face_count=20, evidence=[{"face_a": 1, "face_b": 2}])
        g1["checks"][0].pop("face_order")
        body, code = self._call(g1)
        self.assertEqual(code, 200)
        self.assertEqual(body["verdict"], "UNKNOWN")
        self.assertIn("面序", body["reason"])
        self.assertEqual(body["faces"], [])

    def test_exact_path_does_not_accept_basename_or_ambiguous_registrations(self):
        rec = {"dir":"角色","model_dirs":[{"dir":"角色/常服","objs":["v1.obj"]},
                                         {"dir":"角色/礼服","objs":["v1.obj"]}]}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for group in ("常服","礼服"):
                p = root / "角色" / group / "v1.obj"
                p.parent.mkdir(parents=True)
                p.write_text("v 0 0 0", encoding="ascii")
            with mock.patch.object(vs,"_asset_file",side_effect=lambda _a,p: str(root/p)):
                self.assertEqual(vs._whitelist_obj(rec,"常服/v1.obj",strict=True),
                                 str(root/"角色/常服/v1.obj"))
                self.assertIsNone(vs._whitelist_obj(rec,"v1.obj",strict=True))
                rec["model_dirs"].append(rec["model_dirs"][0])
                self.assertIsNone(vs._whitelist_obj(rec,"常服/v1.obj",strict=True))

    def test_partmap_and_strict_lookup_agree_for_model_at_asset_root(self):
        rec = {"dir": "角色", "model_dirs": [{"dir": "角色", "objs": ["v1.obj"]},
                                         {"dir": "角色/常服", "objs": ["v1.obj"]}]}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for rel in ("角色/v1.obj", "角色/常服/v1.obj"):
                src = root / rel
                src.parent.mkdir(parents=True, exist_ok=True)
                src.write_text("v 0 0 0", encoding="ascii")
            with mock.patch.object(vs, "_status_asset", return_value=rec), \
                 mock.patch.object(vs, "REPORTS", td), \
                 mock.patch.object(vs, "_asset_file", side_effect=lambda _a, p: str(root / p)):
                models = {row["model_ref"] for row in vs._partmap("角色")["variants"]}
                self.assertEqual(models, {"v1.obj", "常服/v1.obj"})
                legacy = "角色/v1.obj"
                self.assertEqual(vs._whitelist_obj(rec, legacy), str(root / legacy))
                self.assertIsNotNone(vs._parts_json_for(rec, rec["model_dirs"][0], "v1.obj"))
                self.assertIsNone(vs._whitelist_obj(rec, legacy, strict=True))
                for ref in models:
                    self.assertEqual(vs._whitelist_obj(rec, ref, strict=True), str(root / "角色" / ref))

    def test_strict_ref_requires_exact_registered_model_and_evidence_row(self):
        from core.gate_codes import g1_finding_ref
        rel = "常服/源件.glb"
        g1 = _g1(evidence=[{"face_a":1, "face_b":2}])
        g1["source_ref"] = {"asset":"测试资产", "model":rel}
        ref = g1_finding_ref(g1["source_ref"], SHA, g1["tool_rev"], g1["verdict"], g1["checks"])
        exact, _ = self._call(g1,rel=rel,evidence_id=ref["id"])
        self.assertTrue(exact["ok"],exact)
        other, _ = self._call(g1,rel="礼服/源件.glb",evidence_id=ref["id"])
        self.assertFalse(other["ok"])
        self.assertEqual(other["faces"],[])
        g1["checks"][0]["evidence"][0]["face_a"] = 3
        changed, _ = self._call(g1,rel=rel,evidence_id=ref["id"])
        self.assertFalse(changed["ok"])
        self.assertEqual(changed["faces"],[])

    def test_pre_snapshot_witness_does_not_grant_highlight(self):
        g1 = _g1(evidence=[{"face_a":1, "face_b":2}])
        g1["checks"][0]["face_order"].pop("source_snapshot")
        body, _ = self._call(g1)
        self.assertEqual(body["verdict"], "UNKNOWN")
        self.assertEqual(body["msg"], "深穿 1 处")
        self.assertFalse(body["faces"])

    def test_same_prefix_different_source_rejects_without_faces(self):
        body, code = self._call(_g1(evidence=[{"face_a": 1, "face_b": 2}]),
                                full_sha=SHA + "0" * 48)
        self.assertEqual(code, 200)
        self.assertEqual(body["verdict"], "REJECT")
        self.assertEqual(body["faces"], [])

    def test_unexecuted_with_face_numbers_is_not_locatable(self):
        for state in ("UNVERIFIED", "SKIPPED", None):
            g1 = _g1(face_count=20, evidence=[{"face_a": 1, "face_b": 2}])
            g1["checks"][0]["exec"] = state
            body, code = self._call(g1)
            self.assertEqual(code, 200)
            self.assertEqual(body["verdict"], "UNKNOWN")
            self.assertEqual(body["faces"], [])

    def test_missing_g1_is_unknown_not_safe(self):
        body, code = self._call(None, ledger={})
        self.assertEqual(code, 200)
        self.assertFalse(body["ok"])
        self.assertEqual(body["verdict"], "UNKNOWN")
        self.assertIsNone(body["face_mapping_safe"])
        self.assertEqual(body["evidence"], [])

    def test_missing_evidence_is_unknown_not_guessed(self):
        body, code = self._call(_g1(evidence=[]))
        self.assertEqual(code, 200)
        self.assertFalse(body["ok"])
        self.assertEqual(body["verdict"], "UNKNOWN")
        self.assertIsNone(body["face_mapping_safe"])

    def test_out_of_range_or_invalid_face_rejects(self):
        for bad in (20, -1, "7", 1.5):
            with self.subTest(face_a=bad):
                body, code = self._call(_g1(face_count=20,
                                            evidence=[{"face_a": bad, "face_b": 1}]))
                self.assertEqual(code, 200)
                self.assertFalse(body["ok"])
                self.assertEqual(body["verdict"], "REJECT")
                self.assertIs(body["face_mapping_safe"], False)
                self.assertEqual(body["faces"], [])

    def test_extension_mismatch_rejects(self):
        body, code = self._call(_g1(ext=".glb", evidence=[{"face_a": 1, "face_b": 2}]),
                                src="C:/fake/source.obj", rel="原始/source.obj")
        self.assertEqual(code, 200)
        self.assertEqual(body["verdict"], "REJECT")
        self.assertIs(body["face_mapping_safe"], False)
        self.assertIn("格式不一致", body["reason"])

    def test_missing_triangle_count_is_unknown(self):
        g1 = _g1(evidence=[{"face_a": 1, "face_b": 2}])
        g1["readouts"] = {}
        body, code = self._call(g1)
        self.assertEqual(code, 200)
        self.assertEqual(body["verdict"], "UNKNOWN")
        self.assertIn("tri 缺失", body["reason"])

    def test_obj_uses_tri_equiv(self):
        g1 = _g1(ext=".obj", face_count=12,
                 evidence=[{"face_a": 2, "face_b": 5}])
        body, code = self._call(g1, src="C:/fake/source.obj",
                                rel="原始/source.obj")
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"], body)
        self.assertEqual(body["face_count"], 12)
        self.assertEqual(body["faces"], [2, 5])

    def test_payload_is_not_aliased_to_ledger(self):
        evidence = [{"face_a": 1, "face_b": 2}]
        g1 = _g1(face_count=3, evidence=evidence)
        original = copy.deepcopy(g1)
        body, _ = self._call(g1)
        body["evidence"][0]["face_a"] = 99
        self.assertEqual(g1, original)


def _write_quad_obj(path):
    """最小四边形：4 顶点 1 个 4-gon 面（无 vt）——扇形三角化拆 2 个三角形。"""
    lines = [
        "# n-gon triangulation fixture",
        "v 0 0 0", "v 1 0 0", "v 1 1 0", "v 0 1 0",
        "f 1 2 3 4",
    ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _write_ngon_glb(path):
    """最小 GLB：两个 primitive——mode=4 三角（3 顶点，无索引）+ mode=3 线（6 顶点）。
    钉住 G1/viewer 读面链的口径：require_tri=True 必须整块跳过线 primitive，
    两侧（self_intersect.triangulate / obj_three.build）才保持同序同面数；
    若误用 require_tri=False，线 primitive 会被按 3 顶点一组猜成三角形，面号错位。"""
    import json
    tri = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    lin = struct.pack("<18f",
                      0, 0, 0, 1, 0, 0, 0, 1, 0,
                      1, 0, 0, 1, 1, 0, 0, 1, 0)
    binb = tri + lin
    views = [
        {"buffer": 0, "byteOffset": 0, "byteLength": len(tri), "target": 34962},
        {"buffer": 0, "byteOffset": len(tri), "byteLength": len(lin), "target": 34962},
    ]
    accs = [
        {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"},
        {"bufferView": 1, "componentType": 5126, "count": 6, "type": "VEC3"},
    ]
    js = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
          "nodes": [{"mesh": 0}],
          "meshes": [{"primitives": [
              {"attributes": {"POSITION": 0}, "mode": 4},
              {"attributes": {"POSITION": 1}, "mode": 3},
          ]}],
          "buffers": [{"byteLength": len(binb)}],
          "bufferViews": views, "accessors": accs}
    jb = json.dumps(js, ensure_ascii=False).encode("utf-8")
    jb += b" " * ((4 - len(jb) % 4) % 4)
    binb += b"\0" * ((4 - len(binb) % 4) % 4)
    total = 12 + 8 + len(jb) + 8 + len(binb)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, total))
        f.write(struct.pack("<II", len(jb), 0x4E4F534A) + jb)
        f.write(struct.pack("<II", len(binb), 0x004E4942) + binb)


class TestStageSourceSnapshot(unittest.TestCase):
    def _query(self, adir, rel, *, exact=True):
        handler = mock.Mock()
        handler.path = "/api/obj-three?" + urlencode(
            dict(dir=adir, obj=rel, **({"exact": 1} if exact else {})))
        handler._json.side_effect = lambda data, code=200: (data, code)
        stage, code = vs.Handler._get_obj_three(handler)
        self.assertEqual(code, 200, stage)
        return json.loads(stage) if isinstance(stage, bytes) else stage

    def test_same_stem_formats_and_flattened_paths_have_independent_caches(self):
        from paths_hash import sha256_file
        adir = "spring"
        rec = {"dir": adir, "model_dirs": [
            {"dir": "spring", "objs": ["a__b.obj"], "glbs": ["a__b.glb"]},
            {"dir": "spring/a", "objs": ["b.obj"]}]}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            names = ["a__b.obj", "a__b.glb", "a/b.obj"]
            for rel in names:
                path = root / adir / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                (_write_glb if path.suffix == ".glb" else _write_quad_obj)(path)
            with mock.patch.multiple(vs, REPORTS=td, _status_asset=mock.Mock(return_value=rec),
                                     _asset_file=mock.Mock(side_effect=lambda _, p: str(root / p))), \
                    mock.patch.object(_obj_three, "build", wraps=_obj_three.build) as build:
                cold = [self._query(adir, rel) for rel in names]
                warm = [self._query(adir, rel) for rel in names]
                self.assertEqual(build.call_count, len(names))
                self.assertEqual(cold, warm)
                alias = self._query(adir, "b.obj", exact=False)
                self.assertEqual(alias, cold[2])
                self.assertEqual(build.call_count, len(names))
            self.assertEqual([s["stage_source_sha256"] for s in warm],
                             [sha256_file(root / adir / rel) for rel in names])

    def test_warm_response_uses_verified_bytes_after_concurrent_replacement(self):
        adir = "spring"
        rec = {"dir": adir, "model_dirs": [{"dir": adir, "objs": ["a.obj"]}]}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / adir / "a.obj"
            src.parent.mkdir()
            _write_quad_obj(src)
            with mock.patch.multiple(vs, REPORTS=td, _status_asset=mock.Mock(return_value=rec),
                                     _asset_file=mock.Mock(return_value=str(src))), \
                    mock.patch.object(_obj_three, "build", wraps=_obj_three.build) as build:
                cold = self._query(adir, "a.obj")
                out, = (root / "part" / adir).rglob("*_three.json")
                original = vs._source_sha256

                def replace_during_validation(path):
                    result = original(path)
                    swap = out.with_suffix(".test-tmp")
                    changed = dict(cold, positions=[[999, 999, 999]], stage_source_sha256="0" * 64)
                    swap.write_text(json.dumps(changed), encoding="utf-8")
                    os.utime(swap, ns=(out.stat().st_atime_ns, out.stat().st_mtime_ns + 1_000_000_000))
                    swap.replace(out)
                    return result

                with mock.patch.object(vs, "_source_sha256", side_effect=replace_during_validation):
                    warm = self._query(adir, "a.obj")
                self.assertEqual(warm, cold)
                self.assertEqual(json.loads(out.read_bytes())["positions"], [[999, 999, 999]])
                build.assert_called_once()

    def test_touched_source_with_identical_bytes_reuses_verified_stage(self):
        adir = "spring"
        rec = {"dir": adir, "model_dirs": [{"dir": adir, "objs": ["a.obj"]}]}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / adir / "a.obj"
            src.parent.mkdir()
            _write_quad_obj(src)
            with mock.patch.multiple(vs, REPORTS=td, _status_asset=mock.Mock(return_value=rec),
                                     _asset_file=mock.Mock(return_value=str(src))), \
                    mock.patch.object(_obj_three, "build", wraps=_obj_three.build) as build:
                cold = self._query(adir, "a.obj")
                later = src.stat().st_mtime_ns + 5 * 1_000_000_000
                os.utime(src, ns=(later, later))   # 只动 mtime，字节不变
                warm = self._query(adir, "a.obj")
                self.assertEqual(warm, cold)
                build.assert_called_once()
                # 反向：字节变了但 mtime 比缓存旧，仍必须按内容指纹重建
                changed = src.read_text(encoding="utf-8").replace("v 0 0 0", "v 3 0 0")
                src.write_text(changed, encoding="utf-8")
                os.utime(src, ns=(1_000_000_000, 1_000_000_000))
                rebuilt = self._query(adir, "a.obj")
                self.assertEqual(rebuilt["positions"][0], [3.0, 0.0, 0.0])
                self.assertEqual(build.call_count, 2)

    def test_same_size_same_mtime_content_change_is_not_cached_by_stat(self):
        from paths_hash import sha256_file

        adir = "spring"
        rec = {"dir": adir, "model_dirs": [{"dir": adir, "objs": ["a.obj"]}]}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / adir / "a.obj"
            src.parent.mkdir()
            _write_quad_obj(src)
            st = src.stat()
            with mock.patch.multiple(vs, REPORTS=td, _status_asset=mock.Mock(return_value=rec),
                                     _asset_file=mock.Mock(return_value=str(src))), \
                    mock.patch.object(_obj_three, "build", wraps=_obj_three.build) as build:
                cold = self._query(adir, "a.obj")
                before = vs._source_sha256(str(src))
                src.write_text(src.read_text(encoding="utf-8").replace("v 0 0 0", "v 2 0 0"), encoding="utf-8")
                os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns))
                self.assertEqual((src.stat().st_size, src.stat().st_mtime_ns), (st.st_size, st.st_mtime_ns))
                after = vs._source_sha256(str(src))
                self.assertNotEqual(after, before)
                self.assertEqual(after, sha256_file(src))
                warm = self._query(adir, "a.obj")
                self.assertNotEqual(warm["stage_source_sha256"], cold["stage_source_sha256"])
                self.assertEqual(warm["stage_source_sha256"], after)
                self.assertEqual(warm["positions"][0], [2.0, 0.0, 0.0])
                self.assertEqual(build.call_count, 2)

    def test_source_replaced_during_fingerprint_computation_rebuilds_from_new_bytes(self):
        from paths_hash import sha256_file

        adir = "spring"
        rec = {"dir": adir, "model_dirs": [{"dir": adir, "objs": ["a.obj"]}]}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / adir / "a.obj"
            src.parent.mkdir()
            _write_quad_obj(src)
            changed = src.read_text(encoding="utf-8").replace("v 0 0 0", "v 3 0 0")
            real_sha = vs.sha256_file
            fired = []

            def racing_sha(path, *args, **kwargs):
                digest = real_sha(path, *args, **kwargs)
                if not fired and Path(path) == src:
                    fired.append(1)
                    swap = src.with_suffix(".swap")
                    swap.write_text(changed, encoding="utf-8")
                    swap.replace(src)
                return digest

            with mock.patch.multiple(vs, REPORTS=td, _status_asset=mock.Mock(return_value=rec),
                                     _asset_file=mock.Mock(return_value=str(src))), \
                    mock.patch.object(_obj_three, "build", wraps=_obj_three.build) as build:
                cold = self._query(adir, "a.obj")
                vs._SRC_SHA_CACHE.pop(str(src), None)
                with mock.patch.object(vs, "sha256_file", side_effect=racing_sha):
                    rebuilt = self._query(adir, "a.obj")
                self.assertEqual(fired, [1])
                self.assertEqual(rebuilt["positions"][0], [3.0, 0.0, 0.0])
                self.assertEqual(rebuilt["stage_source_sha256"], sha256_file(src))
                self.assertNotEqual(rebuilt["stage_source_sha256"], cold["stage_source_sha256"])
                self.assertEqual(build.call_count, 2)

    def test_source_replaced_during_build_keeps_identity_and_rebuilds_next(self):
        from paths_hash import sha256_file

        adir = "spring"
        rec = {"dir": adir, "model_dirs": [{"dir": adir, "objs": ["a.obj"]}]}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / adir / "a.obj"
            src.parent.mkdir()
            _write_quad_obj(src)
            old_sha = sha256_file(src)
            changed = src.read_text(encoding="utf-8").replace("v 0 0 0", "v 3 0 0")
            real_build = _obj_three.build

            def swap_during_build(snapshot, **kwargs):
                result = real_build(snapshot, **kwargs)
                swap = src.with_suffix(".swap")
                swap.write_text(changed, encoding="utf-8")
                swap.replace(src)
                return result

            with mock.patch.multiple(vs, REPORTS=td, _status_asset=mock.Mock(return_value=rec),
                                     _asset_file=mock.Mock(return_value=str(src))), \
                    mock.patch.object(_obj_three, "build", side_effect=swap_during_build) as build:
                first = self._query(adir, "a.obj")
                self.assertEqual(first["stage_source_sha256"], old_sha)
                self.assertEqual(first["positions"][0], [0.0, 0.0, 0.0])
                second = self._query(adir, "a.obj")
                self.assertEqual(second["stage_source_sha256"], sha256_file(src))
                self.assertEqual(second["positions"][0], [3.0, 0.0, 0.0])
                self.assertEqual(build.call_count, 2)

    def test_concurrent_cold_requests_share_one_build(self):
        adir = "spring"
        rec = {"dir": adir, "model_dirs": [{"dir": adir, "objs": ["a.obj"]}]}
        n = 4
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / adir / "a.obj"
            src.parent.mkdir()
            _write_quad_obj(src)
            barrier = threading.Barrier(n)
            results, errors = [], []

            def slow_build(snapshot, **kwargs):
                time.sleep(0.05)
                return {"facing": {}, "uv_density": [], "defect_edges": [],
                        "positions": [[0.0, 0.0, 0.0]], "stage_source_sha256": "x"}

            def worker():
                try:
                    handler = mock.Mock()
                    handler.path = "/api/obj-three?" + urlencode(dict(dir=adir, obj="a.obj"))
                    handler._json.side_effect = lambda data, code=200: (data, code)
                    barrier.wait(timeout=10)
                    results.append(vs.Handler._get_obj_three(handler))
                except Exception as e:          # noqa: BLE001 - 线程异常要带回主线程断言
                    errors.append(e)

            with mock.patch.multiple(vs, REPORTS=td, _status_asset=mock.Mock(return_value=rec),
                                     _asset_file=mock.Mock(return_value=str(src))), \
                    mock.patch.object(_obj_three, "build", side_effect=slow_build) as build:
                threads = [threading.Thread(target=worker) for _ in range(n)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=10)
                self.assertEqual(errors, [])
                self.assertEqual(len(results), n)
                self.assertEqual(build.call_count, 1)
                bodies = [json.loads(body) if isinstance(body, bytes) else body for body, _code in results]
                codes = {code for _body, code in results}
                self.assertEqual(codes, {200})
                self.assertEqual(len({b.get("stage_source_sha256") for b in bodies}), 1)

    def test_failed_build_signals_waiters_and_is_not_pinned(self):
        adir = "spring"
        rec = {"dir": adir, "model_dirs": [{"dir": adir, "objs": ["a.obj"]}]}
        n = 3
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / adir / "a.obj"
            src.parent.mkdir()
            _write_quad_obj(src)
            barrier = threading.Barrier(n)
            results, errors = [], []
            calls = []

            def flaky_build(snapshot, **kwargs):
                calls.append(1)
                time.sleep(0.05)
                if len(calls) == 1:
                    raise RuntimeError("boom")
                return {"facing": {}, "uv_density": [], "defect_edges": [],
                        "positions": [[0.0, 0.0, 0.0]]}

            def worker():
                try:
                    handler = mock.Mock()
                    handler.path = "/api/obj-three?" + urlencode(dict(dir=adir, obj="a.obj"))
                    handler._json.side_effect = lambda data, code=200: (data, code)
                    barrier.wait(timeout=10)
                    results.append(vs.Handler._get_obj_three(handler))
                except Exception as e:          # noqa: BLE001
                    errors.append(e)

            with mock.patch.multiple(vs, REPORTS=td, _status_asset=mock.Mock(return_value=rec),
                                     _asset_file=mock.Mock(return_value=str(src))), \
                    mock.patch.object(_obj_three, "build", side_effect=flaky_build):
                threads = [threading.Thread(target=worker) for _ in range(n)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=10)
                self.assertEqual(errors, [])
                self.assertEqual(len(results), n)
                self.assertEqual(len(calls), 1)
                self.assertEqual({code for _body, code in results}, {500})
                retry = self._query(adir, "a.obj")
                self.assertEqual(retry["positions"][0], [0.0, 0.0, 0.0])
                self.assertEqual(len(calls), 2)

    def test_parts_removed_during_build_does_not_mix_old_and_new_evidence(self):
        adir = "spring"
        md = {"dir": adir, "objs": ["a.obj"]}
        rec = {"dir": adir, "model_dirs": [md]}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / adir / "a.obj"
            src.parent.mkdir()
            _write_quad_obj(src)
            pj = None
            real_build = _obj_three.build

            def remove_parts_during_build(snapshot, **kwargs):
                result = real_build(snapshot, **kwargs)
                pj.unlink(missing_ok=True)
                return result

            with mock.patch.multiple(vs, REPORTS=td, _status_asset=mock.Mock(return_value=rec),
                                     _asset_file=mock.Mock(return_value=str(src))), \
                    mock.patch.object(_obj_three, "build", side_effect=remove_parts_during_build) as build:
                pj = Path(vs._parts_json_for(rec, md, "a.obj"))
                pj.parent.mkdir(parents=True)
                pj.write_text(json.dumps({"parts": [{"name": "old"}]}), encoding="utf-8")
                self._query(adir, "a.obj")
                self.assertEqual(build.call_args_list[0].kwargs["parts_override"], [{"name": "old"}])
                cache = Path(vs._viewer_three_cache(adir, "a.obj"))
                self.assertIsNotNone(json.loads(cache.read_bytes())["stage_parts_sha256"])
                self._query(adir, "a.obj")
                self.assertIsNone(build.call_args_list[1].kwargs["parts_override"])
                self.assertIsNone(json.loads(cache.read_bytes())["stage_parts_sha256"])
                self.assertEqual(build.call_count, 2)

    def test_parts_cache_lint_and_viewer_agree_on_content_changes(self):
        import toollint

        adir = "spring"
        md = {"dir": adir, "objs": ["quad.obj"]}
        rec = {"dir": adir, "model_dirs": [md]}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / adir / "quad.obj"
            src.parent.mkdir()
            _write_quad_obj(src)
            (root / "status.json").write_text(json.dumps({"assets": [rec]}), encoding="utf-8")

            def audit():
                before = vs._asset_file.call_count
                rows = toollint.check_three_cache_freshness(HERE)
                self.assertEqual(vs._asset_file.call_count, before)
                vs._partmap.assert_not_called()
                return rows

            with mock.patch.multiple(vs, REPORTS=td, _status_asset=mock.Mock(return_value=rec),
                                     _asset_file=mock.Mock(return_value=str(src)),
                                     _partmap=mock.Mock(return_value={
                                         "variants": [{"registered": True, "name": src.name,
                                                       "model_ref": src.name}]})), \
                    mock.patch.object(toollint, "get_roots", return_value=mock.Mock(reports_root=root)), \
                    mock.patch.object(_obj_three, "build", return_value={
                        "facing": {}, "uv_density": [], "defect_edges": []}) as build:
                pj = Path(vs._parts_json_for(rec, md, src.name))
                pj.parent.mkdir(parents=True)
                pj.write_text('{"parts":["old"]}', encoding="utf-8")
                legacy = pj.parent / "quad_three.json"
                legacy.write_text("legacy CLI output", encoding="utf-8")
                os.utime(legacy, (1, 1))
                self.assertEqual(audit(), [])
                self._query(adir, src.name)
                cache = Path(vs._viewer_three_cache(adir, src.name))
                self.assertTrue(cache.is_file())

                stamp = cache.stat().st_mtime_ns + 1_000_000_000
                os.utime(pj, ns=(stamp, stamp))
                self.assertEqual(audit(), [])
                self._query(adir, src.name)
                self.assertEqual(build.call_count, 1)

                def assert_reports_stale(reason):
                    before = cache.read_bytes(), cache.stat().st_mtime_ns
                    rows = audit()
                    self.assertEqual(rows, [(adir, src.name, reason)])
                    self.assertEqual((cache.read_bytes(), cache.stat().st_mtime_ns), before)

                pj.write_text('{"parts":["new"]}', encoding="utf-8")
                os.utime(pj, ns=(1_000_000_000, 1_000_000_000))
                assert_reports_stale("部件报告内容与缓存不一致")
                self._query(adir, src.name)
                self.assertEqual(build.call_args.kwargs["parts_override"], ["new"])
                pj.unlink()
                assert_reports_stale("部件报告已移除")
                self._query(adir, src.name)
                self.assertIsNone(build.call_args.kwargs["parts_override"])
                for corrupt, reason in ((b"{", "舞台缓存损坏或不可读"),
                                        (b"[]", "缓存不是 JSON 对象"),
                                        (b'{"stage_source_snapshot": 1}', "缓存缺少部件报告指纹")):
                    cache.write_bytes(corrupt)
                    assert_reports_stale(reason)
                    self._query(adir, src.name)
                self.assertEqual(audit(), [])
                self.assertEqual(build.call_count, 6)
                self.assertEqual(legacy.read_text(encoding="utf-8"), "legacy CLI output")

    def test_exact_root_model_uses_its_own_parts_and_invalidates_when_removed(self):
        adir = "spring"
        sub = {"dir": "spring/nested", "objs": ["a.obj"]}
        top = {"dir": adir, "objs": ["a.obj"]}
        rec = {"dir": adir, "model_dirs": [sub, top]}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for m in (sub, top):
                src = root / m["dir"] / "a.obj"
                src.parent.mkdir(parents=True, exist_ok=True)
                _write_quad_obj(src)
            with mock.patch.multiple(vs, REPORTS=td, _status_asset=mock.Mock(return_value=rec),
                                     _asset_file=mock.Mock(side_effect=lambda _, p: str(root / p))), \
                    mock.patch.object(_obj_three, "build", return_value={
                        "facing": {}, "uv_density": [], "defect_edges": []}) as build:
                reports = [Path(vs._parts_json_for(rec, m, "a.obj")) for m in (sub, top)]
                self.assertNotEqual(*reports)
                for fp, label in zip(reports, ("sub", "top")):
                    fp.parent.mkdir(parents=True, exist_ok=True)
                    fp.write_text(json.dumps({"parts": [label]}), encoding="utf-8")
                self._query(adir, "a.obj")
                self.assertEqual(build.call_args.kwargs["parts_override"], ["top"])
                self._query(adir, "a.obj", exact=False)
                self.assertEqual(build.call_args.kwargs["parts_override"], ["sub"])
                stamp = reports[1].stat()
                reports[1].write_text(json.dumps({"parts": ["new"]}), encoding="utf-8")
                os.utime(reports[1], ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                self._query(adir, "a.obj")
                self.assertEqual(build.call_args.kwargs["parts_override"], ["new"])
                reports[1].unlink()
                self._query(adir, "a.obj")
                self.assertIsNone(build.call_args.kwargs["parts_override"])
                self.assertEqual(build.call_count, 4)

    def test_rebuilds_legacy_cache_and_uses_one_snapshot_for_full_stage(self):
        from paths_hash import sha256_file
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "quad.obj"
            _write_quad_obj(src)
            a = src.read_text(encoding="utf-8")
            b = a.replace("v 0 0 0", "v 2 0 0")
            sha = sha256_file(src)
            out = root / "part" / "spring" / "quad_three.json"
            out.parent.mkdir(parents=True)
            out.write_text(json.dumps(dict(facing={}, uv_density=[], defect_edges=[],
                                          stage_source_sha256=sha)), encoding="utf-8")
            legacy_bytes = out.read_bytes()
            handler = mock.Mock()
            handler.path = "/api/obj-three?" + urlencode(dict(dir="spring", obj=src.name))
            handler._json.side_effect = lambda data, code=200: (data, code)
            original = _obj_three.build

            def during_build(snapshot, **kwargs):
                swap = src.with_suffix(".part")
                swap.write_text(b, encoding="utf-8")
                swap.replace(src)
                try:
                    if Path(snapshot) == src:
                        return original(snapshot, **kwargs)
                    self.assertEqual(Path(snapshot).name, src.name)
                    self.assertEqual(sha256_file(snapshot), sha)
                    return original(snapshot, **kwargs)
                finally:
                    swap.write_text(a, encoding="utf-8")
                    swap.replace(src)

            with mock.patch.multiple(vs, REPORTS=td, _status_asset=mock.Mock(return_value={"dir": "spring",
                                         "model_dirs": [{"dir": "spring", "objs": [src.name]}]}),
                                     _asset_file=mock.Mock(return_value=str(src))), \
                    mock.patch.object(_obj_three, "build", side_effect=during_build) as built:
                stage, code = vs.Handler._get_obj_three(handler)
                self.assertEqual(code, 200, stage)
                warm, code = vs.Handler._get_obj_three(handler)
                self.assertEqual(code, 200)
                built.assert_called_once()
            self.assertEqual(out.read_bytes(), legacy_bytes)
            self.assertEqual(stage["positions"][0], [0., 0., 0.])
            self.assertEqual(stage["stage_source_sha256"], sha)
            self.assertEqual(stage["stage_source_snapshot"], 1)
            self.assertEqual(stage["triangles"], [0,1,2,0,2,3])
            self.assertEqual(stage, json.loads(warm) if isinstance(warm, bytes) else warm)
            self.assertNotIn("rigcheck-mesh-", json.dumps(stage))
            self.assertNotIn("PosixPath", json.dumps(stage.get("facing")))
            self.assertEqual(stage["facing"], original(str(src))["facing"])


class TestTriangulationOrderConsistency(unittest.TestCase):
    """G1 面号来自 self_intersect.triangulate（扇形，0-based），viewer 阶段来自
    obj_three.build 的扁平三角表。面号只有在两边**逐位同序**时才允许画 3D 高亮。
    """

    def _obj_order(self, path):
        build = _obj_three.build
        _nv, (xs, ys, zs), faces = part_peek.load_mesh(path)
        g1_tris = triangulate(faces).ravel().tolist()
        built = build(path)
        self.assertEqual(built.get("error") or "ok", "ok")
        viewer_tris = built["triangles"]
        self.assertEqual(len(viewer_tris), len(g1_tris),
                         "扁平表长度必须 1:1，否则 G1 面号越界")
        self.assertEqual(len(viewer_tris) % 3, 0)
        self.assertEqual(viewer_tris, g1_tris,
                         "viewer 与 G1 三角化序不一致：面号高亮不可用")
        self.assertEqual(built["n_tris"], len(g1_tris))

    def test_obj_ngon_fan_order(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "quad.obj")
            _write_quad_obj(path)
            self._obj_order(path)
            _nv, (xs, ys, zs), faces = part_peek.load_mesh(path)
            g1 = triangulate(faces)
            self.assertEqual(g1.shape, (2, 3))
            self.assertEqual(g1[0].tolist(), [0, 1, 2])
            self.assertEqual(g1[1].tolist(), [0, 2, 3])

    def test_exact_uv_correspondence(self):
        a, b, c, d = (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)
        src = ([a, b, c, d], [[0, 1, 2], [0, 2, 3]])
        dst = ([c, d, a, b, c, a], [[0, 1, 2], [3, 4, 5]])
        self.assertEqual(vs._exact_uv_faces(src, dst, [0]), {0: 1})
        for bad in ([[0, 2, 1], [3, 4, 5]], [[0, 1, 2]] * 2, [[0, 1, 2]]):
            self.assertIsNone(vs._exact_uv_faces(src, (dst[0], bad), [0]))
        moved = ([(0, 0, 1e-9), b, c, d], src[1])
        self.assertIsNone(vs._exact_uv_faces(src, moved, [0]))

    def test_obj_to_uv_glb(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "tri.glb")
            _write_glb(path)
            obj = Path(td) / "white.obj"
            obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 2 3 1\n")
            g = dict(dir="demo", obj=obj.name, src_sha=vs._src_sha(str(obj)),
                     faces=[0], face_count=1)
            with mock.patch.object(vs, "_status_asset", return_value={}), \
                    mock.patch.object(vs, "_whitelist_obj", return_value=str(obj)), \
                    mock.patch.object(vs, "_uv_glb_for", return_value=(path, "exact")):
                proof = vs._uv_correspondence(g, "tri")
                self.assertEqual(proof, dict(target_sha=vs._src_sha(path), mapping={0: 0}))
                g["src_sha"] = SHA
                self.assertIsNone(vs._uv_correspondence(g, "tri"))

    def test_uv_mesh_keeps_g1_source_and_triangle_order(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "tri.glb")
            _write_glb(path)
            with mock.patch.object(vs, "_uv_glb_for", return_value=(path, "exact")), \
                    mock.patch.object(vs, "_uv_pbr_maps", return_value=None):
                mesh = vs._uv_mesh("demo", "tri")
            self.assertNotIn("error", mesh)
            self.assertEqual(mesh["indices"], [0, 1, 2])
            self.assertFalse(mesh["truncated"])
            self.assertEqual(vs._compact_uv_mesh(mesh)["src_sha"], vs._src_sha(path))

    def test_glb_triangle_order(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "tri.glb")
            _write_glb(path)   # 单三角 GLB
            self._obj_order(path)
            _nv, (xs, ys, zs), faces = part_peek.load_mesh(path)
            g1 = triangulate(faces)
            self.assertEqual(g1.tolist(), [[0, 1, 2]])

    def test_glb_line_primitive_is_skipped_by_require_tri(self):
        """GLB 读面单源 glbchunk.mesh_cloud：mode=4 之外整块跳过（require_tri=True
        口径），两侧（triangulate / obj_three.build）才保持同序同面数。"""
        mesh_cloud = _glbchunk.mesh_cloud
        build = _obj_three.build
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "mixed.glb")
            _write_ngon_glb(path)
            # G1 侧与 viewer 侧共用 part_peek.load_mesh（1-based OBJ 契约；内部走 mesh_cloud）
            _nv, (_xs, _ys, _zs), faces = part_peek.load_mesh(path)
            self.assertEqual(faces, [[1, 2, 3]])   # 线 primitive 已被跳过
            self.assertEqual(mesh_cloud(path, require_tri=True)[2], [[0, 1, 2]])
            g1_tris = triangulate(faces).ravel().tolist()
            built = build(path)
            self.assertEqual(built["triangles"], g1_tris)
            self.assertEqual(built["n_tris"], len(g1_tris))
            # 负控：require_tri=False 会把线 primitive 按 3 顶点一组猜成三角形
            loose = mesh_cloud(path, require_tri=False)[2]
            self.assertNotEqual(loose, [[0, 1, 2]])
            self.assertEqual(len(loose), 3,
                             "线 primitive（6 顶点）被误读成 2 个三角形 + 原 1 个")



if __name__ == "__main__":
    unittest.main()
