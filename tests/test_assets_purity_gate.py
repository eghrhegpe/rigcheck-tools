"""assets_purity_gate 的正负用例（钉住：目录名绕不过、只看字节）。"""
import json, os, struct, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import assets_purity_gate as g


def write_glb(path, gltf):
    js = json.dumps(gltf).encode()
    js += b" " * (-len(js) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js
    hdr = struct.pack("<III", 0x46546C67, 2, 12 + len(body))
    with open(path, "wb") as f:
        f.write(hdr + body)


CLEAN = {"meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}]}
SKINNED = {"skins": [{"joints": [1, 2, 3]}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "JOINTS_0": 1,
                                                     "WEIGHTS_0": 2}}]}]}
ORPHAN = {"meshes": [{"primitives": [{"attributes": {"POSITION": 0, "JOINTS_0": 1}}]}]}


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def mk(self, rel, content=None, gltf=None):
        p = os.path.join(self.d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if gltf is not None:
            write_glb(p, gltf)
        else:
            with open(p, "wb") as f:
                f.write(content or b"x")
        return p

    def test_clean_source_passes(self):
        self.mk("某角/生成源（tripo）/a.obj", b"v 0 0 0\n")
        self.mk("某角/生成源（tripo）/a.glb", gltf=CLEAN)
        fails, st = g.scan(self.d)
        self.assertEqual(fails, [])
        self.assertEqual((st["obj"], st["glb"], st["glb_no_skin"]), (1, 1, 1))

    def test_blend_fails_even_in_innocent_dir(self):
        self.mk("某角/随便一个不叫绑定成品的目录/x.blend", b"BLENDER")
        fails, _ = g.scan(self.d)
        self.assertEqual([f["rule"] for f in fails], ["F1"])

    def test_skinned_glb_fails_under_绑定基线(self):
        # 正是这次的复发路径：目录名不在黑名单里
        self.mk("某角/绑定基线/x.vrm.glb", gltf=SKINNED)
        fails, _ = g.scan(self.d)
        self.assertEqual([f["rule"] for f in fails], ["F2"])
        self.assertIn("joints=3", fails[0]["why"])

    def test_joints_without_skin_fails(self):
        self.mk("某角/a.glb", gltf=ORPHAN)
        fails, _ = g.scan(self.d)
        self.assertEqual([f["rule"] for f in fails], ["F3"])

    def test_exit_code(self):
        self.mk("某角/x.blend", b"BLENDER")
        real = os.path.join(self.d, "real")
        os.makedirs(real, exist_ok=True)
        sys.argv = ["x", real]
        self.assertEqual(g.main(), 0)


if __name__ == "__main__":
    unittest.main(verbosity=1)
