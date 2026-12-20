# -*- coding: utf-8 -*-
"""clearance_apply 的回归：cluster 模式的方向、种子口径与拒答。

负控重点（2026-12-16）：
  · cluster 模式曾掉进 translate 的 else 分支，被默认轴 (0,0,1) 整片平移——
    移到合成体上就是「位移方向是 +z，而不是最近伙伴面的外法线 +x」；
  · `--dir normal` 的数得是伙伴三角外法线，不能是「顶点 − 最近点」（顶点陷在
    伙伴实体里时后者指向内部）；
  · `--seeds rep+bbox` 要把簇 bbox 内的本件顶点并进种子，`--seeds rep` 只取代表面；
  · 越界/未知簇号/超 --max-mm 必须拒答（rc 2），不能悄悄照做。
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "part"))
from tools.weight import clearance_apply as CA   # noqa: E402


# 立方体 0..10 mm（6 个四边面按外法线朝外绕向）+ 一件 12 mm 外的两三角薄片
# 顶点坐标写成米（模型单位），--mm 2 应只沿 +x 推 0.002。
_V = [
    (10, 0, 0), (10, 10, 0), (10, 10, 10), (10, 0, 10),
    (0, 0, 0), (0, 10, 0), (0, 10, 10), (0, 0, 10),
    (12, 4, 4), (12, 6, 4), (12, 5, 6), (12, 7, 6),
]
_F = [
    (1, 2, 3, 4), (5, 8, 7, 6), (1, 4, 8, 5),
    (2, 6, 7, 3), (1, 5, 6, 2), (4, 3, 7, 8),
    (9, 10, 11), (10, 11, 12),
]


def _write_synthetic(d):
    p = os.path.join(d, "syn.obj")
    with open(p, "w", encoding="utf-8") as f:
        for x, y, z in _V:
            f.write("v %.6f %.6f %.6f\n" % (x * 0.001, y * 0.001, z * 0.001))
        for q in _F:
            f.write("f " + " ".join(str(i) for i in q) + "\n")
    ev = {"cluster_rows": [{
        "cid": "P1-1#0", "part_ids": [0, 1],
        "bbox_mm": [12, 12, 4, 6], "y_min": 0.4, "y_max": 0.7,
        "representative_faces": [[13, 0]],
    }]}
    ep = os.path.join(d, "ev.json")
    with open(ep, "w", encoding="utf-8") as f:
        json.dump(ev, f)
    return p, ep


def _verts(path):
    out = []
    with open(path, "r", encoding="utf-8") as f:
        for ln in f:
            if ln.startswith("v "):
                out.append([float(x) for x in ln.split()[1:4]])
    return out


class _Base(unittest.TestCase):
    def run_main(self, extra, ev_patch=None):
        d = tempfile.mkdtemp()
        src, ep = _write_synthetic(d)
        if ev_patch:
            with open(ep, "r", encoding="utf-8") as f:
                ev = json.load(f)
            ev["cluster_rows"][0].update(ev_patch)
            with open(ep, "w", encoding="utf-8") as f:
                json.dump(ev, f)
        out = os.path.join(d, "out.obj")
        jp = os.path.join(d, "j.json")
        argv = [src, out, "--evidence", ep, "--json", jp] + extra
        rc = CA.main(argv)
        summ = None
        if os.path.exists(jp):
            with open(jp, "r", encoding="utf-8") as f:
                summ = json.load(f)
        return rc, out, summ


class ClusterDirectionTest(_Base):
    def test_cluster_follows_partner_normal_not_default_axis(self):
        """回归：cluster 不许掉进 translate 的 else 分支沿 (0,0,1) 平移。"""
        rc, out, summ = self.run_main([
            "--part", "1", "--mode", "cluster", "--cid", "P1-1#0",
            "--mm", "2", "--dir", "normal", "--seeds", "rep", "--rings", "0"])
        self.assertEqual(rc, 0)
        v = _verts(out)
        for i in (9, 10, 11):                 # 代表面 (10,11,12) 的三个顶点
            dx, dy, dz = (v[i][k] - _V[i][k] * 0.001 for k in range(3))
            self.assertAlmostEqual(dx, 0.002, places=6)
            self.assertAlmostEqual(dy, 0.0, places=6)
            self.assertAlmostEqual(dz, 0.0, places=6)
        self.assertEqual(summ["verts_moved"], 3)
        self.assertEqual(summ["dir"], "normal")
        self.assertTrue(summ["verify"]["faces_equal"])

    def test_unnamed_vertex_not_moved(self):
        """不在种子/环带里的本件顶点保持原样。"""
        rc, out, _ = self.run_main([
            "--part", "1", "--mode", "cluster", "--cid", "P1-1#0",
            "--mm", "2", "--dir", "normal", "--seeds", "rep", "--rings", "0"])
        self.assertEqual(rc, 0)
        v = _verts(out)
        self.assertAlmostEqual(v[8][0], 0.012, places=6)   # 顶点 9 不属于代表面

    def test_unknown_dir_rejected(self):
        rc, _, _ = self.run_main([
            "--part", "1", "--mode", "cluster", "--cid", "P1-1#0", "--mm", "1", "--dir", "up"])
        self.assertEqual(rc, 2)


class ClusterSeedTest(_Base):
    def test_rep_seeds_only_representative_faces(self):
        rc, _, summ = self.run_main([
            "--part", "1", "--mode", "cluster", "--cid", "P1-1#0",
            "--mm", "1", "--seeds", "rep", "--rings", "0"])
        self.assertEqual(rc, 0)
        self.assertEqual(summ["seed_count"], 3)

    def test_bbox_seeds_add_vertices_inside_cluster_bbox(self):
        rc, _, summ = self.run_main([
            "--part", "1", "--mode", "cluster", "--cid", "P1-1#0",
            "--mm", "1", "--seeds", "rep+bbox", "--rings", "0"])
        self.assertEqual(rc, 0)
        self.assertEqual(summ["seed_count"], 4)   # bbox 把不在代表面里的顶点 9 也并进来
        self.assertEqual(summ["verts_moved"], 4)

    def test_ring_dilation_weights_decay(self):
        rc, _, summ = self.run_main([
            "--part", "1", "--mode", "cluster", "--cid", "P1-1#0",
            "--mm", "2", "--seeds", "rep", "--rings", "1"])
        self.assertEqual(rc, 0)
        self.assertGreater(summ["verts_moved"], 3)
        self.assertLess(summ["displacement_min_mm"], summ["displacement_max_mm"])


class ClusterGuardTest(_Base):
    def test_unknown_cid_rejected(self):
        rc, _, _ = self.run_main([
            "--part", "1", "--mode", "cluster", "--cid", "P0-9#0", "--mm", "1"])
        self.assertEqual(rc, 2)

    def test_part_outside_cluster_rejected(self):
        rc, _, _ = self.run_main(
            ["--part", "0", "--mode", "cluster", "--cid", "P1-1#0", "--mm", "1"],
            ev_patch={"part_ids": [1]})
        self.assertEqual(rc, 2)

    def test_over_max_mm_rejected_without_force(self):
        rc, _, _ = self.run_main([
            "--part", "1", "--mode", "cluster", "--cid", "P1-1#0", "--mm", "20"])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()