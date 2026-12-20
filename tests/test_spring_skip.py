"""VRM spring 链不该进形变闸门：glb_probe 要从扩展里认出这些骨并跳过。

回归点（2026-12-06）：裙摆改成 12 扇区 × 3 节 SPR 链后，probe 仍把这 36 根骨
当形变骨摆 45°，量到的是扇区接缝剪切（单扇区 83mm），FAIL 从 114 涨到 227。
判据本身没错，错在把这些骨算进 LBS 池子。
"""
import json
import struct
import unittest

from tools.glb import glb_probe


def _glb(doc):
    jb = json.dumps(doc).encode()
    jb += b" " * ((4 - len(jb) % 4) % 4)
    body = struct.pack("<II", len(jb), 0x4E4F534A) + jb
    return b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body


class SpringJointNames(unittest.TestCase):
    def setUp(self):
        import tempfile, os
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "x.glb")

    def _write(self, doc):
        with open(self.path, "wb") as f:
            f.write(_glb(doc))

    def test_reads_joint_names(self):
        self._write({
            "nodes": [{"name": "root"}, {"name": "SPR-skirt.00.001"}, {"name": "SPR-skirt.00.002"}],
            "extensions": {"VRMC_springBone": {"springs": [
                {"name": "s0", "joints": [{"node": 1}, {"node": 2}]}]}},
        })
        self.assertEqual(glb_probe.spring_joint_names(self.path),
                         ["SPR-skirt.00.001", "SPR-skirt.00.002"])

    def test_no_extension_returns_empty(self):
        self._write({"nodes": [{"name": "DEF-spine"}]})
        self.assertEqual(glb_probe.spring_joint_names(self.path), [])

    def test_bad_index_is_skipped(self):
        self._write({"nodes": [{"name": "a"}],
                     "extensions": {"VRMC_springBone": {"springs": [
                         {"joints": [{"node": 7}, {"node": 0}]}]}}})
        self.assertEqual(glb_probe.spring_joint_names(self.path), ["a"])

    def test_missing_file_is_empty(self):
        self.assertEqual(glb_probe.spring_joint_names(self.path + ".nope"), [])


if __name__ == "__main__":
    unittest.main()
