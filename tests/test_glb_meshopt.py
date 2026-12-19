"""test_glb_meshopt.py — meshopt 压缩 glb 的读取守卫（不静默给错数据）。

为什么钉：`read_accessor` 在压缩 bufferView 上只会 `struct.error`，看上去像文件坏；
Tripo H3.5 的 glb 正是 4/5 视图压缩。守卫必须**显式**报「压缩未解」，且给出解法。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.glb import glbchunk


class CompressedViewsTest(unittest.TestCase):
    def test_detects_extension_on_buffer_view(self):
        js = {"bufferViews": [{"buffer": 0}, {"buffer": 0, "extensions": {
            "EXT_meshopt_compression": {"buffer": 0, "byteLength": 4, "count": 4,
                                        "byteStride": 4, "mode": "ATTRIBUTES"}}}]}
        self.assertEqual(glbchunk.compressed_views(js), [1])

    def test_plain_doc_has_none(self):
        self.assertEqual(glbchunk.compressed_views({"bufferViews": [{"buffer": 0}]}), [])

    def test_refuse_message_points_to_unpack(self):
        with self.assertRaises(glbchunk.MeshoptCompressed) as cm:
            glbchunk._refuse_compressed({"bufferViews": [{"buffer": 0, "extensions": {
                "EXT_meshopt_compression": {}}}]}, "x.glb")
        self.assertIn("unpack", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
