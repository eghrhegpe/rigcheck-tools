"""humanoid 承重判据的三态用例（第五十二轮）

三态各一条，全部纯 stdlib + 合成 glb，不依赖 Blender：
  1. SUBTREE —— 骨自己 0 权重、**续段子骨**承重：合法，不许判空（Koharu 前臂就是这样，误判过一次）
  2. DETACHED —— 同父同基名的**平行副本**承重：改挂副本并报 REMAP
  3. EMPTY —— 子树一根承重都没有：判空，`--allow-empty` 之外一律 FAIL
"""
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from vrm import vrm_inject as vi  # noqa: E402
from vrm import vrm_node_audit as vna  # noqa: E402


def _glb(path, nodes, verts_per_joint, humanoid=None):
    """nodes: [(name, parent)]；verts_per_joint: {骨名: 顶点数}，每顶点 1.0 权重落在该骨。"""
    names = [n for n, _ in nodes]
    idx = {n: i for i, n in enumerate(names)}
    gl_nodes = [{"name": n} for n in names]
    for i, (n, p) in enumerate(nodes):
        if p is not None:
            gl_nodes[idx[p]].setdefault("children", []).append(i)
    rows = []
    for name, cnt in verts_per_joint.items():
        rows += [idx[name]] * cnt
    nv = len(rows)
    joints = b"".join(struct.pack("<4B", r, 0, 0, 0) for r in rows)
    weights = b"".join(struct.pack("<4f", 1.0, 0.0, 0.0, 0.0) for _ in rows)
    buf = joints + b"\x00" * ((4 - len(joints) % 4) % 4) + weights
    j_off = 0
    w_off = len(joints) + ((4 - len(joints) % 4) % 4)
    g = {"asset": {"version": "2.0"}, "nodes": gl_nodes, "buffers": [{"byteLength": len(buf)}],
         "bufferViews": [{"buffer": 0, "byteOffset": j_off, "byteLength": len(joints)},
                         {"buffer": 0, "byteOffset": w_off, "byteLength": len(weights)}],
         "accessors": [
             {"bufferView": 0, "componentType": 5121, "count": nv, "type": "VEC4"},
             {"bufferView": 1, "componentType": 5126, "count": nv, "type": "VEC4"},
             {"bufferView": 1, "componentType": 5126, "count": nv, "type": "VEC3"}],
         "meshes": [{"primitives": [{"attributes": {"JOINTS_0": 0, "WEIGHTS_0": 1, "POSITION": 2}}]}],
         "skins": [{"joints": [idx[n] for n, _ in nodes]}]}
    if humanoid:
        g["extensions"] = {"VRMC_vrm": {"humanoid": {"humanBones":
            {k: {"node": idx[v]} for k, v in humanoid.items()}}}}
    js = json.dumps(g).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js
    body += struct.pack("<II", len(buf), 0x004E4942) + buf
    Path(path).write_bytes(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body)


class HumanoidWeight(unittest.TestCase):
    def test_subtree_child_weights_is_ok(self):
        """续段子骨承重 = 合法（`.001` 是串联，不是副本）。"""
        nodes = [("root", None), ("DEF-forearm.L", "root"), ("DEF-forearm.L.001", "DEF-forearm.L")]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.vrm"
            _glb(p, nodes, {"DEF-forearm.L.001": 10}, {"leftLowerArm": "DEF-forearm.L"})
            rows, bad = vna.audit_humanoid_weights(str(p))
            self.assertEqual(bad, [], "子骨承重不该判空：%s" % rows)
            self.assertEqual(rows[0]["subtree_dom"], 10)

    def test_parallel_duplicate_is_remapped(self):
        """同父同基名的平行副本承重 → REMAP 到副本。"""
        nodes = [("root", None), ("DEF-hand.L", "root"), ("DEF-hand.L.001", "root")]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "b.glb"
            _glb(p, nodes, {"DEF-hand.L.001": 7})
            g, bn = vna.load_glb_full(str(p))
            counts = vi._dominant_counts(g, bn)
            human = {"leftHand": {"node": 1}}
            remapped, empty = vi._remap_to_weighted(g, human, counts, verbose=False)
            self.assertEqual(empty, [])
            self.assertEqual(len(remapped), 1)
            self.assertEqual(human["leftHand"]["node"], 2, "应改挂承重副本")

    def test_empty_subtree_fails_without_allow(self):
        """子树真没权重 → 判空；没登记 allow 就是 FAIL。"""
        nodes = [("root", None), ("DEF-hand.L", "root")]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "c.vrm"
            _glb(p, nodes, {"root": 5}, {"leftHand": "DEF-hand.L"})
            rows, bad = vna.audit_humanoid_weights(str(p))
            self.assertTrue(bad and "HUMANOID-EMPTY" in bad[0], bad)
            self.assertEqual(rows[0]["subtree_dom"], 0)


if __name__ == "__main__":
    res = unittest.main(exit=False, verbosity=2).result
    raise SystemExit(0 if res.wasSuccessful() else 1)
