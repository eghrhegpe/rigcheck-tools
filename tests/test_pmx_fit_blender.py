# -*- coding: utf-8 -*-
"""pmx_fit 真实 Blender 契约测试：合成 PMX 骨架 + 薄壳人形 OBJ，不依赖库内 PMX 资产。

钉住 docs/1080 的验收口径：
  1. clean：19/19 FIT，yaw=0，axes sign=+x，emit-joints 的 19 骨父子/单位/格式完整；
  2. yaw37 + scale 0.6 + shift：解析朝向能解回 yaw≈37、scale≈0.6，仍 19/19 FIT；
  3. 侧倾 20°：必须报 TILTED，不能冒充 19/19 通过（负控）；
  4. emit-joints --format riguj：规范系 lat=+X、L=+X，父先于子；
  5. rig_stub --joints 能直接消费 emit-joints 表建 19 骨（下游契约）。

夹具由本文件生成：合成 PMX（408 顶点 / 768 三角 / 22 骨，满足 pmx_peek 的
≥50 顶点 / ≥100 面 / ≥5 骨自检），含 D 变体与诱饵骨，验证候选骨优先级。

用法：
    python3 -m unittest tests.test_pmx_fit_blender
找不到本机 Blender 时整类跳过（不算通过）。
"""
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from infrastructure.registry.blender_path import try_find  # noqa: E402

SCRIPT = ROOT / "pmx" / "pmx_fit.py"
RIG_STUB = ROOT / "tools" / "rig" / "rig_stub.py"

# Blender 坐标（H≈1.47m，面朝 -Y，T-pose，左=+X）→ PMX 名。D 变体优先于普通名。
BONES = [
    ("hips", "下半身", (0, 0, 0.80), (0, 0, 0.94), None),
    ("spine", "上半身", (0, 0, 0.80), (0, 0, 0.95), "hips"),
    ("chest", "上半身2", (0, 0, 0.95), (0, 0, 1.15), "spine"),
    ("neck", "首", (0, 0, 1.15), (0, 0, 1.25), "chest"),
    ("head", "頭", (0, 0, 1.25), (0, 0, 1.45), "neck"),
    ("shoulder.L", "左肩", (0.05, 0, 1.12), (0.18, 0, 1.12), "chest"),
    ("upper_arm.L", "左腕", (0.18, 0, 1.12), (0.42, 0, 1.12), "shoulder.L"),
    ("forearm.L", "左ひじ", (0.42, 0, 1.12), (0.68, 0, 1.12), "upper_arm.L"),
    ("hand.L", "左手首", (0.68, 0, 1.12), (0.78, 0, 1.12), "forearm.L"),
    ("shoulder.R", "右肩", (-0.05, 0, 1.12), (-0.18, 0, 1.12), "chest"),
    ("upper_arm.R", "右腕", (-0.18, 0, 1.12), (-0.42, 0, 1.12), "shoulder.R"),
    ("forearm.R", "右ひじ", (-0.42, 0, 1.12), (-0.68, 0, 1.12), "upper_arm.R"),
    ("hand.R", "右手首", (-0.68, 0, 1.12), (-0.78, 0, 1.12), "forearm.R"),
    ("thigh.L", "左足D", (0.09, 0, 0.80), (0.09, 0, 0.44), "hips"),
    ("shin.L", "左ひざD", (0.09, 0, 0.44), (0.09, 0, 0.07), "thigh.L"),
    ("foot.L", "左足首D", (0.09, 0, 0.07), (0.09, -0.10, 0.04), "shin.L"),
    ("thigh.R", "右足D", (-0.09, 0, 0.80), (-0.09, 0, 0.44), "hips"),
    ("shin.R", "右ひざD", (-0.09, 0, 0.44), (-0.09, 0, 0.07), "thigh.R"),
    ("foot.R", "右足首D", (-0.09, 0, 0.07), (-0.09, -0.10, 0.04), "shin.R"),
    ("toe.L", "左足先", (0.09, -0.10, 0.04), (0.09, -0.16, 0.04), "foot.L"),
    ("toe.R", "右足先", (-0.09, -0.10, 0.04), (-0.09, -0.16, 0.04), "foot.R"),
    # 诱饵：非 D 的「左足」放远处；pick_joints 必须优先取「左足D」
    ("decoy_thigh", "左足", (3.0, 3.0, 3.0), (3.0, 3.0, 3.1), "hips"),
]

EXPECTED_ROLES = {
    "hips", "spine", "chest", "neck", "head",
    "shoulder.L", "shoulder.R", "upper_arm.L", "upper_arm.R",
    "forearm.L", "forearm.R", "hand.L", "hand.R",
    "thigh.L", "thigh.R", "shin.L", "shin.R", "foot.L", "foot.R",
}


def _to_pmx(p):
    """Blender (x,y,z) Z-up → PMX/OBJ 文件 (x,z,-y) Y-up。"""
    return (p[0], p[2], -p[1])


def _tube_z(cx, cy, rings, sides=10):
    verts, faces = [], []
    for z, rx, ry in rings:
        for i in range(sides):
            a = 2.0 * math.pi * i / sides
            verts.append((cx + rx * math.cos(a), cy + ry * math.sin(a), z))
    for j in range(len(rings) - 1):
        a0, b0 = j * sides, (j + 1) * sides
        for i in range(sides):
            p, q = a0 + i, a0 + (i + 1) % sides
            r, s = b0 + (i + 1) % sides, b0 + i
            faces.append((p, q, r))
            faces.append((p, r, s))
    c0 = len(verts)
    verts.append((cx, cy, rings[0][0]))
    c1 = len(verts)
    verts.append((cx, cy, rings[-1][0]))
    for i in range(sides):
        faces.append((c0, (i + 1) % sides, i))
        last = (len(rings) - 1) * sides
        faces.append((c1, last + i, last + (i + 1) % sides))
    return verts, faces


def _tube_x(xs, cy, cz, ry, rz, sides=10):
    verts, faces = [], []
    for x in xs:
        for i in range(sides):
            a = 2.0 * math.pi * i / sides
            verts.append((x, cy + ry * math.cos(a), cz + rz * math.sin(a)))
    for j in range(len(xs) - 1):
        a0, b0 = j * sides, (j + 1) * sides
        for i in range(sides):
            p, q = a0 + i, a0 + (i + 1) % sides
            r, s = b0 + (i + 1) % sides, b0 + i
            faces.append((p, q, r))
            faces.append((p, r, s))
    c0 = len(verts)
    verts.append((xs[0], cy, cz))
    c1 = len(verts)
    verts.append((xs[-1], cy, cz))
    for i in range(sides):
        faces.append((c0, i, (i + 1) % sides))
        last = (len(xs) - 1) * sides
        faces.append((c1, last + (i + 1) % sides, last + i))
    return verts, faces


def _box(x0, x1, y0, y1, z0, z1):
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    f = [(0, 1, 2), (0, 2, 3), (4, 6, 5), (4, 7, 6),
         (0, 4, 5), (0, 5, 1), (3, 2, 6), (3, 6, 7),
         (0, 3, 7), (0, 7, 4), (1, 5, 6), (1, 6, 2)]
    return v, f


def _merge(parts):
    verts, faces = [], []
    for v, f in parts:
        off = len(verts)
        verts.extend(v)
        faces.extend(tuple(off + i for i in face) for face in f)
    return verts, faces


def _humanoid():
    """薄壳 T-pose 人形：骨到表面 ≈0.5–1.2%H；背部马尾/前胸/长脚保证前后不对称。"""
    parts = [
        _tube_z(0, 0, [(0.77, 0.11, 0.006), (0.85, 0.125, 0.008), (0.95, 0.13, 0.009),
                       (1.05, 0.135, 0.009), (1.12, 0.145, 0.008), (1.17, 0.11, 0.006)]),
        _tube_z(0, 0, [(1.14, 0.03, 0.007), (1.25, 0.03, 0.007)]),
        _tube_z(0, 0, [(1.24, 0.06, 0.010), (1.35, 0.075, 0.012), (1.47, 0.06, 0.010)]),
        _box(-0.05, 0.05, -0.065, -0.02, 0.98, 1.12),
        _box(-0.03, 0.03, -0.075, -0.02, 1.30, 1.41),
        _tube_z(0, 0.12, [(0.75, 0.03, 0.025), (0.90, 0.035, 0.03), (1.05, 0.035, 0.03),
                          (1.20, 0.03, 0.028), (1.35, 0.025, 0.022)]),
    ]
    for sx in (1, -1):
        xs = [sx * 0.10, sx * 0.18, sx * 0.42, sx * 0.60, sx * 0.79]
        if sx < 0:
            xs = list(reversed(xs))
        parts.append(_tube_x(xs, 0, 1.12, 0.008, 0.009))
    for sx in (1, -1):
        cx = sx * 0.09
        parts.append(_tube_z(cx, 0, [(0.05, 0.028, 0.007), (0.20, 0.03, 0.008),
                                     (0.44, 0.035, 0.009), (0.62, 0.04, 0.009),
                                     (0.80, 0.045, 0.009)]))
        parts.append(_box(cx - 0.035, cx + 0.035, -0.18, 0.06, 0.0, 0.065))
    return _merge(parts)


def _write_obj(path, verts, faces, xf=None):
    lines = []
    for v in verts:
        x, y, z = xf(v) if xf else v
        px, py, pz = _to_pmx((x, y, z))
        lines.append("v %.6f %.6f %.6f" % (px, py, pz))
    for f in faces:
        lines.append("f %d %d %d" % (f[0] + 1, f[1] + 1, f[2] + 1))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _text(s):
    b = s.encode("utf-8")
    return struct.pack("<i", len(b)) + b


def _write_pmx(path, verts, faces, bones):
    out = bytearray(b"PMX ")
    out += struct.pack("<f", 2.0)
    out += bytes([8]) + bytes([1, 0, 4, 4, 4, 4, 4, 4])  # utf8 / add_uv=0 / 4B indices
    for s in ("synth", "synth", "", ""):
        out += _text(s)
    out += struct.pack("<i", len(verts))
    for v in verts:
        px, py, pz = _to_pmx(v)
        out += struct.pack("<3f", px, py, pz)
        out += struct.pack("<3f", 0.0, 1.0, 0.0)  # normal
        out += struct.pack("<2f", 0.0, 0.0)       # uv
        out += bytes([0])                          # BDEF1
        out += struct.pack("<i", 0)
        out += struct.pack("<f", 1.0)              # edge scale
    out += struct.pack("<i", len(faces) * 3)
    for f in faces:
        for i in f:
            out += struct.pack("<i", i)
    out += struct.pack("<i", 0)  # textures
    out += struct.pack("<i", 1)  # materials
    out += _text("mat") + _text("")
    out += struct.pack("<4f", 1, 1, 1, 1)
    out += struct.pack("<3f", 0, 0, 0) + struct.pack("<f", 0.0)
    out += struct.pack("<3f", 0, 0, 0) + bytes([0])
    out += struct.pack("<5f", 0, 0, 0, 1, 1.0)
    out += struct.pack("<i", -1) + struct.pack("<i", -1) + bytes([0, 0]) + struct.pack("<i", -1)
    out += _text("")
    out += struct.pack("<i", len(faces) * 3)
    out += struct.pack("<i", len(bones))
    idx = {jp: i for i, (_role, jp, _h, _t, _par) in enumerate(bones)}
    for _role, jp, head_b, tail_b, parent in bones:
        out += _text(jp) + _text("")
        p = _to_pmx(head_b)
        t = _to_pmx(tail_b)
        out += struct.pack("<3f", *p)
        out += struct.pack("<i", idx.get(parent, -1))
        out += struct.pack("<i", 0)
        out += struct.pack("<H", 0)
        out += struct.pack("<3f", t[0] - p[0], t[1] - p[1], t[2] - p[2])
    out += struct.pack("<4i", 0, 0, 0, 0)  # morphs / frames / rigid / joints
    Path(path).write_bytes(bytes(out))


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class TestPmxFitBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = try_find()
        if not cls.exe:
            raise unittest.SkipTest("跳过（不算通过）：找不到 blender")
        cls._td = tempfile.TemporaryDirectory()
        cls.td = Path(cls._td.name)
        cls.verts, cls.faces = _humanoid()
        cls.pmx = cls.td / "human.pmx"
        cls.clean = cls.td / "human.obj"
        cls.yaw37 = cls.td / "human_yaw37.obj"
        cls.tilt = cls.td / "human_tilt.obj"
        _write_pmx(cls.pmx, cls.verts, cls.faces, BONES)
        _write_obj(cls.clean, cls.verts, cls.faces)

        th = math.radians(37.0)
        c, s = math.cos(th), math.sin(th)

        def xf_yaw(v):
            x, y, z = v
            x, y = x * c - y * s, x * s + y * c
            return (x * 0.6 + 0.5, y * 0.6 + 0.2, z * 0.6 + 0.1)

        _write_obj(cls.yaw37, cls.verts, cls.faces, xf_yaw)
        th2 = math.radians(20.0)
        c2, s2 = math.cos(th2), math.sin(th2)

        def xf_tilt(v):
            x, y, z = v
            return (x * c2 + z * s2, y, -x * s2 + z * c2)

        _write_obj(cls.tilt, cls.verts, cls.faces, xf_tilt)

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()

    def _run(self, script, extra, timeout=240):
        cmd = [self.exe, "-b", "--factory-startup", "--python", str(script), "--"] + extra
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        out = (r.stdout or "") + "\n" + (r.stderr or "")
        self.assertNotIn("Traceback (most recent call last)", out)
        return r.returncode, out

    def test_clean_fit_and_emit_joints_contract(self):
        js = self.td / "clean.json"
        ej = self.td / "joints.json"
        rc, out = self._run(SCRIPT, [
            str(self.pmx), str(self.clean), "--json", str(js), "--emit-joints", str(ej),
        ])
        self.assertEqual(rc, 0, out[-2000:])
        self.assertIn("PMXFIT verdict FIT=19/19", out)
        self.assertNotIn("YAW-AMBIGUOUS", out)
        data = _load_json(js)
        self.assertEqual(data["fit"], 19)
        self.assertEqual(data["total"], 19)
        self.assertEqual(data["bad"], [])
        self.assertEqual(data["open_edges"], 0)
        self.assertAlmostEqual(data["scale"], 1.0, places=3)
        self.assertEqual(int(round(data["yaw"])) % 360, 0)
        self.assertLessEqual(max(r["dist_pctH"] for r in data["rows"]), 2.0)

        tab = _load_json(ej)
        self.assertEqual(set(tab["joints"]), EXPECTED_ROLES)
        self.assertEqual(tab["axes"]["up"], "z")
        self.assertEqual(tab["axes"]["lat"], "x")
        self.assertEqual(tab["axes"]["l_axis_sign"], "+x")
        jt = tab["joints"]
        # 候选骨优先级：D 变体/上半身2，不被诱饵「左足」抢走
        self.assertEqual(jt["thigh.L"]["pmx_bone"], "左足D")
        self.assertEqual(jt["chest"]["pmx_bone"], "上半身2")
        # 父子固定层级
        self.assertEqual(jt["spine"]["parent"], "hips")
        self.assertEqual(jt["chest"]["parent"], "spine")
        self.assertEqual(jt["upper_arm.L"]["parent"], "shoulder.L")
        self.assertEqual(jt["foot.L"]["parent"], "shin.L")
        for j in jt.values():
            self.assertEqual(len(j["head_mm"]), 3)
            self.assertEqual(len(j["tail_mm"]), 3)
            self.assertNotEqual(j["head_mm"], j["tail_mm"])
        self.assertGreater(jt["shoulder.L"]["head_mm"][0], 0)
        self.assertLess(jt["shoulder.R"]["head_mm"][0], 0)

    def test_yaw37_scale_shift_recovers(self):
        js = self.td / "yaw37.json"
        rc, out = self._run(SCRIPT, [
            str(self.pmx), str(self.yaw37), "--json", str(js),
        ])
        self.assertEqual(rc, 0, out[-2000:])
        self.assertIn("PMXFIT verdict FIT=19/19", out)
        self.assertNotIn("YAW-AMBIGUOUS", out)
        data = _load_json(js)
        self.assertEqual(data["fit"], 19)
        self.assertEqual(data["bad"], [])
        self.assertAlmostEqual(data["scale"], 0.6, places=2)
        yaw_diff = abs((data["yaw"] - 37.0 + 180.0) % 360.0 - 180.0)
        self.assertLessEqual(yaw_diff, 2.0, "yaw=%s" % data["yaw"])
        self.assertLessEqual(max(r["dist_pctH"] for r in data["rows"]), 2.0)

    def test_emit_joints_riguj_canonical_contract(self):
        ej = self.td / "joints_riguj.json"
        rc, out = self._run(SCRIPT, [
            str(self.pmx), str(self.clean), "--no-search", "--format", "riguj",
            "--emit-joints", str(ej),
        ])
        self.assertEqual(rc, 0, out[-2000:])
        payload = _load_json(ej)
        self.assertEqual(payload["rev"], 1)
        self.assertEqual(payload["axes"]["lat"], "x")
        self.assertEqual(payload["axes"]["l_axis_sign"], "+x")
        bones = payload["bones"]
        self.assertEqual(len(bones), 19)
        pos = {b["name"]: i for i, b in enumerate(bones)}
        for i, b in enumerate(bones):
            if b["parent"] is None:
                continue
            self.assertIn(b["parent"], pos)
            self.assertLess(pos[b["parent"]], i, "父必须先于子：%s" % b["name"])
        by_name = {b["name"]: b for b in bones}
        self.assertEqual(by_name["DEF-upper_arm.L"]["parent"], "DEF-shoulder.L")
        self.assertGreater(by_name["DEF-shoulder.L"]["head"][0], 0)
        self.assertLess(by_name["DEF-shoulder.R"]["head"][0], 0)
        self.assertTrue(0.5 < by_name["DEF-spine"]["head"][2] < 1.5)

    def test_tilt_is_flagged_not_passed(self):
        js = self.td / "tilt.json"
        rc, out = self._run(SCRIPT, [
            str(self.pmx), str(self.tilt), "--json", str(js),
        ])
        self.assertEqual(rc, 0, out[-2000:])
        self.assertIn("TILTED 20.0", out)
        data = _load_json(js)
        self.assertEqual(data["total"], 19)
        self.assertLess(data["fit"], 19)
        self.assertTrue(data["bad"])
        self.assertGreater(max(r["dist_pctH"] for r in data["rows"]), 5.0)

    def test_rig_stub_consumes_emitted_joints(self):
        ej = self.td / "stub_joints.json"
        js = self.td / "stub_fit.json"
        rc, out = self._run(SCRIPT, [
            str(self.pmx), str(self.clean), "--json", str(js), "--emit-joints", str(ej),
        ])
        self.assertEqual(rc, 0, out[-2000:])
        self.assertTrue(ej.is_file())
        out_blend = self.td / "stub.blend"
        out_json = self.td / "stub.json"
        rc, out = self._run(RIG_STUB, [
            str(self.clean), "--joints", str(ej), "--out", str(out_blend),
            "--json", str(out_json),
        ])
        self.assertEqual(rc, 0, out[-2000:])
        self.assertIn("STUB joints 表", out)
        self.assertIn("19 骨", out)
        self.assertTrue(out_blend.is_file() and os.path.getsize(out_blend) > 0)
        data = _load_json(out_json)
        self.assertEqual(data["preset"], "pmx")
        self.assertEqual(data["bones"], 19)
        self.assertEqual(len(data["joints"]), 19)
        self.assertEqual(data["zero_weight"], [])


if __name__ == "__main__":
    unittest.main()