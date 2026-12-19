"""status_scan 对 files.part_map 的新鲜度检查（2026-12-17）。

覆盖：新鲜映射不报、映射 glb_sha256 陈旧报 PART_MAP_STALE、
映射文件缺失报 PART_MAP_MISSING、判据版本漂移报 RULE_REV_OLD。
"""
import hashlib
import json
import struct
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.registry import status_scan  # noqa: E402


def _make_glb(parts):
    n = len(parts)
    pos = b"".join(struct.pack("<3f", i * 0.01, 0.0, 0.0) for i in range(n))
    pv = b"".join(struct.pack("<f", 1.0) for _ in range(n))
    part_bin = b"".join(struct.pack("<I", int(v)) for v in parts)
    views = []
    data = b""
    for blob in (pos, part_bin, pv):
        off = len(data)
        data += blob
        while len(data) % 4:
            data += b"\x00"
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(blob)})
    doc = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(data)}],
        "bufferViews": views,
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": n, "type": "VEC3",
             "min": [0.0, 0.0, 0.0], "max": [1.0, 0.0, 0.0]},
            {"bufferView": 1, "componentType": 5125, "count": n, "type": "SCALAR"},
            {"bufferView": 2, "componentType": 5126, "count": n, "type": "SCALAR"},
        ],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "_PART": 1},
                                    "indices": 2}]}],
        "nodes": [{"mesh": 0}],
        "scenes": [{"nodes": [0]}],
        "scene": 0,
    }
    jb = json.dumps(doc, separators=(",", ":")).encode()
    while len(jb) % 4:
        jb += b" "
    total = 12 + 8 + len(jb) + 8 + len(data)
    out = bytearray()
    out += b"glTF" + struct.pack("<II", 2, total)
    out += struct.pack("<I", len(jb)) + b"JSON" + jb
    out += struct.pack("<I", len(data)) + b"BIN\x00" + data
    return bytes(out)


class TestPartMapStatus(unittest.TestCase):
    def setUp(self):
        status_scan._SHA_MANIFEST = None
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.adir = self.root / "测试-角色"
        self.bdir = self.adir / "绑定成品"
        self.bdir.mkdir(parents=True)
        self.glb = self.bdir / "x.glb"
        self.blend = self.bdir / "x.blend"
        self.map = self.bdir / "x.partmap.json"
        self.glb.write_bytes(_make_glb([0, 0, 1]))
        self.blend.write_bytes(b"blend-v1")
        sha = hashlib.sha256(self.glb.read_bytes()).hexdigest()
        bsha = hashlib.sha256(self.blend.read_bytes()).hexdigest()
        self.map.write_text(json.dumps({
            "schema": 1, "asset": "test_x", "attr": "_PART", "map_rev": 1,
            "updated": "2026-12-17", "glb_sha256": sha,
            "source_blend_sha256": bsha,
            "declared_ids": [0, 1],
            "roles": {"0": {"role": "hair"}, "1": {"role": "shoe"}},
        }, ensure_ascii=False), encoding="utf-8")
        now = datetime.now(timezone.utc).astimezone()
        (self.adir / "asset.json").write_text(json.dumps({
            "asset": "test_x", "status": "PASS_WITH_LIMITS",
            "generated": now.isoformat(timespec="seconds"),
            "files": {
                "blend": "测试-角色/绑定成品/x.blend",
                "glb": "测试-角色/绑定成品/x.glb",
                "glb_sha": sha,
                "part_map": "测试-角色/绑定成品/x.partmap.json",
            },
            "checks": {"part_map": {"verdict": "PASS", "tool_rev": 1,
                                    "map_rev": 1, "total_parts": 2,
                                    "mapped_parts": 2, "total_vertices": 3,
                                    "mapped_vertices": 3, "coverage": 1.0,
                                    "codes": []}},
            "geometry": {"triangles": 1}, "rig": {"joints": 1},
            "known_limits": [],
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        man = self.root / "_rigcheck" / "reports" / "backup_manifest.sha256"
        man.parent.mkdir(parents=True)
        man.write_text("", encoding="utf-8")

    def tearDown(self):
        status_scan._SHA_MANIFEST = None
        self.tmp.cleanup()

    def _codes(self):
        return [f["code"] for f in status_scan.scan_asset(self.root, self.adir)["flags"]]

    def test_fresh_map_no_part_map_flag(self):
        codes = self._codes()
        self.assertNotIn("PART_MAP_STALE", codes)
        self.assertNotIn("PART_MAP_MISSING", codes)

    def test_stale_sha_flagged(self):
        d = json.loads(self.map.read_text(encoding="utf-8"))
        d["glb_sha256"] = "0" * 64
        self.map.write_text(json.dumps(d), encoding="utf-8")
        codes = self._codes()
        self.assertIn("PART_MAP_STALE", codes)
        f = [x for x in status_scan.scan_asset(self.root, self.adir)["flags"]
             if x["code"] == "PART_MAP_STALE"][0]
        self.assertIn("GLB_SHA_MISMATCH", f["msg"])

    def test_blend_sha_drift_flagged(self):
        self.blend.write_bytes(b"blend-v2-different")
        rec = status_scan.scan_asset(self.root, self.adir)
        hits = [f for f in rec["flags"] if f["code"] == "PART_BLEND_STALE"]
        self.assertTrue(hits, rec["flags"])
        self.assertIn("part_select_apply", hits[0]["msg"])

    def test_ledger_map_rev_drift_flagged(self):
        p = self.adir / "asset.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        d["checks"]["part_map"]["map_rev"] = 0
        d["checks"]["part_map"]["mapped_parts"] = 1
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        rec = status_scan.scan_asset(self.root, self.adir)
        hits = [f for f in rec["flags"] if f["code"] == "PART_MAP_LEDGER_STALE"]
        self.assertTrue(hits, rec["flags"])
        self.assertIn("map_rev:0→1", hits[0]["msg"])

    def test_missing_map_flagged(self):
        self.map.unlink()
        self.assertIn("PART_MAP_MISSING", self._codes())

    def test_tool_rev_drift_flagged(self):
        p = self.adir / "asset.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        d["checks"]["part_map"]["tool_rev"] = 999
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        rec = status_scan.scan_asset(self.root, self.adir)
        hits = [f for f in rec["flags"] if f["code"] == "RULE_REV_OLD"
                and "part_map" in f["msg"]]
        self.assertTrue(hits, rec["flags"])


if __name__ == "__main__":
    unittest.main()
