"""test_regression.py — `_rigcheck/` 的第一张回归网（纯 stdlib unittest，不依赖 Blender）。

为什么要有：90 个脚本、1.4 万行，四条闸门是唯一验收口径，但闸门自己零测试。
`docs/132` 记录 `EMPTY_CHAIN` 判词被自己推翻四次——这类易错逻辑必须有 golden 用例，
否则「顺手优化」一次就静默改掉判据。

跑法：
    python _rigcheck\test_regression.py -v
    python -m unittest discover -s _rigcheck -p "test_*.py"
"""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import status_scan  # noqa: E402
import manifest  # noqa: E402
import rig_families  # noqa: E402
import glb_gate  # noqa: E402
import blender_path  # noqa: E402


# ───────────────────────── status_scan ─────────────────────────
class TestStatusScan(unittest.TestCase):
    def _make_asset(self, tmp, name, with_model_dir):
        root = Path(tmp)
        asset = root / name
        (asset / "校服-三视图").mkdir(parents=True)
        (asset / "校服-三视图" / "front.png").write_bytes(b"x")
        if with_model_dir:
            (asset / "obj原始模型").mkdir()   # 目录在但空 → 生成件曾经有、现在丢了
        return root, asset

    def test_empty_model_dir_is_input_missing_not_scan_error(self):
        """旧版读未定义的 obj_dir → NameError → 被吞成 SCAN_ERROR 假黄旗。"""
        with tempfile.TemporaryDirectory() as tmp:
            root, asset = self._make_asset(tmp, "占位-角色", with_model_dir=True)
            rec = status_scan.scan_asset(root, asset)
            self.assertFalse(any("SCAN_ERROR" == f["code"] for f in rec["flags"]),
                             "不应再落到 SCAN_ERROR 分支")
            self.assertTrue(any("输入丢失" in a for a in rec["actions"]),
                            f"空模型目录应判输入丢失，实际 actions={rec['actions']}")

    def test_no_model_dir_is_s0_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, asset = self._make_asset(tmp, "占位-角色2", with_model_dir=False)
            rec = status_scan.scan_asset(root, asset)
            self.assertTrue(any("S0 待生成" in a for a in rec["actions"]),
                            f"无模型目录应判 S0 待生成，实际 actions={rec['actions']}")


# ───────────────────────── manifest.merge_limits ─────────────────────────
class TestMergeLimits(unittest.TestCase):
    def test_empty_new_keeps_old(self):
        self.assertEqual(manifest.merge_limits(["a", "b"], [], False), ["a", "b"])

    def test_nonempty_new_replaces(self):
        self.assertEqual(manifest.merge_limits(["a"], ["c"], False), ["c"])

    def test_reset_clears(self):
        self.assertEqual(manifest.merge_limits(["a"], ["c"], True), ["c"])
        self.assertEqual(manifest.merge_limits(["a"], [], True), [])

    def test_none_safe(self):
        self.assertEqual(manifest.merge_limits(None, None, False), [])


# ───────────────────────── rig_families 判词 ─────────────────────────
class TestRigFamilies(unittest.TestCase):
    _CORE_NAMES = ["DEF-upper_arm.L", "DEF-forearm.L", "DEF-thigh.L", "DEF-calf.L"]

    def _levels(self, findings, code):
        return [lvl for lvl, c, *_ in findings if c == code]

    def test_core_empty_is_fail(self):
        v = rig_families.verdict({}, names=self._CORE_NAMES)
        self.assertIn("FAIL", self._levels(v["findings"], "EMPTY_CHAIN"))
        self.assertEqual(v["verdict"], "SUSPECT")

    def test_extremity_empty_is_warn_only(self):
        mass = {"DEF-upper_arm.L": 25, "DEF-forearm.L": 25,
                "DEF-thigh.L": 25, "DEF-calf.L": 25}
        # names 里没有 hand/foot/toe 等末梢骨 → 它们整族 0 权重
        v = rig_families.verdict(mass, names=self._CORE_NAMES)
        w = [m for lvl, c, m in v["findings"] if c == "EMPTY_CHAIN" and lvl == "WARN"]
        self.assertTrue(any("hand" in m or "toe" in m or "foot" in m for m in w),
                        f"末梢空族应为 WARN，findings={v['findings']}")
        self.assertNotIn("FAIL", self._levels(v["findings"], "EMPTY_CHAIN"))

    def test_twist_fed_is_fail(self):
        mass = {
            "DEF-hip": 10, "DEF-spine": 10, "DEF-neck": 10, "DEF-head": 10,
            "DEF-clavicle.L": 10,
            "DEF-upper_arm.L": 0.5, "DEF-upper_arm_twist.L": 40,
            "DEF-forearm.L": 10, "DEF-hand.L": 10,
            "DEF-thigh.L": 10, "DEF-calf.L": 10, "DEF-foot.L": 10, "DEF-toe.L": 10,
        }
        v = rig_families.verdict(mass, names=list(mass.keys()))
        self.assertIn("FAIL", self._levels(v["findings"], "TWIST_FED"))
        self.assertEqual(v["verdict"], "SUSPECT")


# ───────────────────────── glb_gate（合成最小 GLB） ─────────────────────────
class _Glb:
    """极简 GLB 构造器：够 glb_gate 解析即可（三角 primitive + 可选 skin/anim）。"""

    def __init__(self):
        self.bin = bytearray()
        self.bufferViews = []
        self.accessors = []

    def _align(self):
        while len(self.bin) % 4:
            self.bin.append(0)

    def acc(self, values, comp, typ):
        num = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[typ]
        fmt_ch = {5126: "f", 5121: "B", 5123: "H", 5125: "I"}[comp]
        fmt = "<" + fmt_ch * num
        self._align()
        off = len(self.bin)
        for v in values:
            self.bin += struct.pack(fmt, v) if num == 1 else struct.pack(fmt, *v)
        self.bufferViews.append({"buffer": 0, "byteOffset": off,
                                 "byteLength": len(self.bin) - off})
        acc = {"bufferView": len(self.bufferViews) - 1, "componentType": comp,
               "count": len(values), "type": typ}
        if typ == "VEC3":
            cols = list(zip(*values))
            acc["min"] = [min(c) for c in cols]
            acc["max"] = [max(c) for c in cols]
        self.accessors.append(acc)
        return len(self.accessors) - 1

    def bytes(self, meshes, nodes, skins=None, animations=None):
        j = {"asset": {"version": "2.0"},
             "buffers": [{"byteLength": len(self.bin)}],
             "bufferViews": self.bufferViews, "accessors": self.accessors,
             "meshes": meshes, "nodes": nodes}
        if skins is not None:
            j["skins"] = skins
        if animations is not None:
            j["animations"] = animations
        js = json.dumps(j, separators=(",", ":")).encode("utf-8")
        js += b" " * ((4 - len(js) % 4) % 4)
        bb = bytes(self.bin)
        bb += b"\x00" * ((4 - len(bb) % 4) % 4)
        total = 12 + 8 + len(js) + 8 + len(bb)
        out = struct.pack("<III", 0x46546C67, 2, total)
        out += struct.pack("<II", len(js), 0x4E4F534A) + js
        out += struct.pack("<II", len(bb), 0x004E4942) + bb
        return out


_NAMES = ["DEF-hip", "DEF-spine", "DEF-neck", "DEF-head", "DEF-clavicle.L",
          "DEF-upper_arm.L", "DEF-forearm.L", "DEF-hand.L",
          "DEF-thigh.L", "DEF-calf.L", "DEF-foot.L", "DEF-toe.L"]
_VERTS = [(-0.1, 0.0, 0.0), (0.1, 0.0, 0.0), (0.0, 0.2, 0.0)]
_JOINTS = [(0, 1, 2, 3), (4, 5, 6, 7), (8, 9, 10, 11)]


def _build(weights, include_skin=True, anim=False):
    g = _Glb()
    pos = g.acc(_VERTS, 5126, "VEC3")
    jts = g.acc(_JOINTS, 5121, "VEC4")
    wts = g.acc(weights, 5126, "VEC4")
    idx = g.acc([0, 1, 2], 5123, "SCALAR")
    prim = {"attributes": {"POSITION": pos, "JOINTS_0": jts, "WEIGHTS_0": wts},
            "indices": idx, "mode": 4}
    meshes = [{"primitives": [prim]}]
    nodes = [{"name": n} for n in _NAMES]
    nodes.append({"name": "mesh", "mesh": 0})
    skins = [{"joints": list(range(len(_NAMES))), "skeleton": 0}] if include_skin else None
    anims = None
    if anim:
        t = g.acc([0.0, 1.0], 5126, "SCALAR")
        q = g.acc([(0, 0, 0, 1), (0, 0, 0, 1)], 5126, "VEC4")
        anims = [{"name": "dead", "channels": [{"sampler": 0,
                  "target": {"node": 0, "path": "rotation"}}],
                  "samplers": [{"input": t, "output": q}]}]
    return g.bytes(meshes, nodes, skins, anims)


class TestGlbGate(unittest.TestCase):
    def _gate(self, data):
        fd, path = tempfile.mkstemp(suffix=".glb")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            return glb_gate.gate(path)
        finally:
            os.remove(path)

    def _codes(self, rec, level=None):
        return [f["code"] for f in rec["findings"] if level is None or f["level"] == level]

    def test_normal_passes(self):
        rec = self._gate(_build([(0.25, 0.25, 0.25, 0.25)] * 3))
        self.assertEqual(rec["verdict"], "PASS", f"findings={rec['findings']}")

    def test_weights_without_skin_fails(self):
        rec = self._gate(_build([(0.25, 0.25, 0.25, 0.25)] * 3, include_skin=False))
        self.assertIn("RIG_NO_SKIN", self._codes(rec, "FAIL"))

    def test_zero_weights_fails(self):
        rec = self._gate(_build([(0.0, 0.0, 0.0, 0.0)] * 3))
        self.assertIn("UNWEIGHTED_VERTS", self._codes(rec, "FAIL"))

    def test_constant_anim_fails(self):
        rec = self._gate(_build([(0.25, 0.25, 0.25, 0.25)] * 3, anim=True))
        self.assertIn("ANIM_CONSTANT", self._codes(rec, "FAIL"))


class TestDistributionPortability(unittest.TestCase):
    """公开分发/换机器：不依赖某个盘符、当前 CWD，或 gitignore 里的本地产物。"""

    def test_manifest_norm_relative_forward_slash(self):
        rel = manifest._norm(str(HERE.parent / "README.md"))
        self.assertEqual(rel, "README.md")
        self.assertNotIn("\\", rel)

    def test_manifest_norm_outside_repo_unchanged(self):
        p = "Z:/not/our/repo/x.glb"
        self.assertEqual(manifest._norm(p), p)

    def test_blender_path_env_override(self):
        old = {k: os.environ.get(k) for k in ("RIGCHECK_BLENDER", "BLENDER_EXE")}
        try:
            os.environ["RIGCHECK_BLENDER"] = sys.executable
            os.environ.pop("BLENDER_EXE", None)
            self.assertEqual(blender_path.try_find(), sys.executable)
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_ledger_evidence_is_shippable(self):
        """证据必须能被公开 clone 拿到：落在 .gitignore 里的路径当场判红。"""
        import subprocess
        ledger = json.loads((HERE / "reports" / "critique" / "ledger.json")
                            .read_text(encoding="utf-8"))
        evs = [e for r in ledger.get("rounds", []) for f in r.get("findings", [])
               for e in f.get("evidence", [])]

        def ignored(repo, rel):
            try:
                p = subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", rel],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                return None
            if p.returncode == 128:
                return None   # 不是 git 工作区（公开 zip）：无法判定，跳过
            return p.returncode == 0

        for ev in evs:
            if ev.startswith("_rigcheck/"):
                repo, rel = HERE, ev[len("_rigcheck/"):]
            else:
                repo, rel = HERE.parent, ev
            if ignored(repo, rel):
                self.fail(f"证据在 .gitignore 内，公开仓库会缺：{ev}")


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    unittest.main(verbosity=2)
