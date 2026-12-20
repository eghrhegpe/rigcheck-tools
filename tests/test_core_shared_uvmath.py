# -*- coding: utf-8 -*-
"""架构治理：UV 纯数学/语义/视图共享原语下沉 core，旧路径保持兼容转发。"""
import unittest
import numpy as np

from core import uv_geom, uv_injectivity, uv_overlap, uv_semantic_core, uv_weld_view


class CoreSharedUvMathTest(unittest.TestCase):
    def test_old_paths_forward_same_objects(self):
        from tools.uv import uv_geom as G, uv_injectivity as I, uv_semantic_core as S, uv_weld_view as W, uv_overlap as O
        self.assertIs(O.clip_area, uv_overlap.clip_area)
        self.assertIs(G.signed_area2, uv_geom.signed_area2)
        self.assertIs(I.audit_faces, uv_injectivity.audit_faces)
        self.assertIs(S.load_obj, uv_semantic_core.load_obj)
        self.assertIs(W.weld_vertex_map, uv_weld_view.weld_vertex_map)

    def test_pure_uv_geom_and_semantic_load(self):
        uv = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]])
        self.assertAlmostEqual(float(uv_geom.signed_area2(uv)), 0.5)
        V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
        VT = np.array([[0, 0], [1, 0], [0, 1]], float)
        F = np.array([[0, 1, 2]], dtype=object)
        FT = np.array([[0, 1, 2]], dtype=object)
        V2, VT2, F2, FT2 = V, VT, F, FT
        self.assertEqual(uv_semantic_core.flip_stats_obj(V2, VT2, F2, FT2, [0])["flips"], 0)
        aud = uv_injectivity.audit_faces(V2, VT2, F2, FT2)
        self.assertEqual(aud.get("flipped_faces"), 0)
        self.assertEqual(aud.get("overlap_faces"), 0)
        remap, Vw, _dup = uv_weld_view.weld_vertex_map(V2)
        self.assertEqual(len(Vw), 3)
        self.assertEqual(len(remap), 3)


if __name__ == "__main__":
    unittest.main()
