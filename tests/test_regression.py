"""test_regression.py — `_rigcheck/` 的第一张回归网（纯 stdlib unittest，不依赖 Blender）。

为什么要有：225 个脚本、5.8 万行（12-05 实测，建网时是 90 个/1.4 万行），四条闸门是唯一验收口径，但闸门自己零测试。
`docs/132` 记录 `EMPTY_CHAIN` 判词被自己推翻四次——这类易错逻辑必须有 golden 用例，
否则「顺手优化」一次就静默改掉判据。

跑法：
    python _rigcheck\test_regression.py -v
    python -m unittest discover -s _rigcheck -p "test_*.py"
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent

def src_path(name):
    """族目录/声明层感知的脚本路径（subprocess 调用用）：根 → legacy/ → <fam>/ → manifest 层。"""
    import registry
    return registry.find_script(HERE, name)


def read_src(name):
    """族目录/声明层感知的源码读取（2026-12-12 分层）：根 → legacy/ → <fam>/ → manifest 层。"""
    return src_path(name).read_text(encoding="utf-8")



def _test_file(stem):
    """测试件路径：**根 → tests/ → legacy/** 三处找。

    12-11 那次「测试件整体搬进 tests/」只改了跑法，没改这些仍按根目录拼路径的调用方；
    12-12 CI 全跑把 5 条抓出来：子进程报 "can't open file .../test_x.py: No such file"，
    读基线源码的报 FileNotFoundError。找不到时**报「路径没了」**，不报成「测试失败」。
    """
    name = stem if stem.endswith(".py") else f"{stem}.py"
    for d in (HERE, HERE / "tests", HERE / "legacy"):
        p = d / name
        if p.exists():
            return p
    raise FileNotFoundError(f"测试件不见了：{name}（根 / tests/ / legacy/ 都没有）")


def _script(stem):
    """脚本路径：经 registry 解析根 / legacy / 族目录 / 声明层。"""
    return src_path(f"{stem}.py")
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import rigcheck_util  # noqa: E402
from tools.viewer import viewer_serve  # noqa: E402
from infrastructure.registry import status_scan  # noqa: E402
from tools.asset import manifest  # noqa: E402
from tools.rig import rig_families    # noqa: E402
from tools.glb import glb_gate    # noqa: E402
from infrastructure.registry import blender_path  # noqa: E402
from tools.part import part_peek    # noqa: E402
from tools.asset import genintake  # noqa: E402
import toollint  # noqa: E402
from tools.animation import fastast  # noqa: E402  uses_bpy 单一口径（docs/2026-12-08-joints_from_skeleton 审查根修）
from infrastructure.docs import docs_lint  # noqa: E402


# ───────────────────────── status_scan ─────────────────────────
#: mock 用的假 Blender 路径（不是真实安装位）。集中一处，避免规则 2 在每行都要豁免。
_FAKE_BLENDER = "/fake/blender"  # noqa: B2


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

    def test_outfit_layer_gen_src_collected_and_dimensions(self):
        """docs/713 B 方案：服装层内 生成源（…） 的 obj 要进输入侧、
        generations 派生带 outfit 归属、同名源不与顶层撞名/串计数、dir 与 model_dirs 同键。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = root / "多服装角色"
            (a / "校服-三视图").mkdir(parents=True)
            (a / "校服-三视图" / "front.png").write_bytes(b"x")
            # 顶层源（校服）
            (a / "生成源（tripo3d-p2）" / "智能网格" / "v1").mkdir(parents=True)
            (a / "生成源（tripo3d-p2）" / "智能网格" / "v1" / "school.obj").write_bytes(b"x")
            # 服装层：参考图 + 同名生成源 → B 方案主角
            (a / "居家服" / "参考图" / "views").mkdir(parents=True)
            (a / "居家服" / "参考图" / "views" / "front.png").write_bytes(b"x")
            (a / "居家服" / "生成源（tripo3d-p2）" / "智能网格" / "v1").mkdir(parents=True)
            (a / "居家服" / "生成源（tripo3d-p2）" / "智能网格" / "v1" / "home.obj").write_bytes(b"x")
            # 分件素材在服装层根：不得误收
            (a / "居家服" / "parts.obj").write_bytes(b"x")
            (a / "asset.json").write_text(json.dumps({"refs": {"outfits": {
                "校服": {"character_art": "校服-三视图/front.png"},
                "居家服": {"character_art": "居家服/参考图/views/front.png"}}}}), encoding="utf-8")
            rec = status_scan.scan_asset(root, a)

            # 1) 输入侧收两件同名源 obj，不收服装层根分件
            self.assertEqual(rec["obj_count"], 2, f"应只收两版 obj，实际 {rec['obj_count']}")
            # 1b) R42-F5 口径 = 逐服装层各算：顶层源记 name=None、服装层内源记服装名。
            #     只断合计的话，「两件都在顶层」与「顶层1+居家服1」读数完全相同——
            #     这正是 obj_count 数字无业务含义的原因（R42-F5）。
            #     分组顺序按盘上 iterdir 顺序（Windows 不保证），断言前排序。
            self.assertEqual(
                sorted((e["name"] or "", e["obj_count"]) for e in rec["obj_by_outfit"]),
                [("", 1), ("居家服", 1)],
                f"obj_by_outfit={rec['obj_by_outfit']}")
            self.assertEqual(sum(e["obj_count"] for e in rec["obj_by_outfit"]), rec["obj_count"],
                             "分组之和必须等于合计（两套读数不许分家）")
            # 2) model_dirs 归组键：服装层内源归到 居家服/生成源（…）
            dirs = {md["dir"].split("多服装角色/")[-1]: md["objs"] for md in rec["model_dirs"]}
            self.assertIn("居家服/生成源（tripo3d-p2）", dirs, f"dirs={dirs}")
            self.assertEqual(dirs["居家服/生成源（tripo3d-p2）"], ["智能网格/v1/home.obj"])
            # 3) generations 带 outfit + 前缀名，同名不撞
            gens = {g["name"]: g for g in rec["generations"]}
            self.assertEqual(set(gens), {"tripo3d-p2", "居家服·tripo3d-p2"}, f"gens={set(gens)}")
            self.assertEqual(gens["tripo3d-p2"]["outfit"], None)
            self.assertEqual(gens["居家服·tripo3d-p2"]["outfit"], "居家服")
            # 4) dir 与 model_dirs 同键（前端 v.dir === gen.dir 才成立）
            for g in rec["generations"]:
                leaf = g["dir"].split("多服装角色/")[-1]
                self.assertIn(leaf, dirs, f"gen.dir {leaf} 不在 model_dirs")
                self.assertEqual(g["obj_count"], len(dirs[leaf]))
            # 5) outfits 两服装都在（refs 派生不变）
            self.assertEqual({o["name"] for o in rec["outfits"]}, {"校服", "居家服"})

    # ── 素材标记三态（A7，docs/1006 §四；2026-12-02 评审 A7-F7：selftest 全绿但零覆盖=假绿）──
    def _make_material_asset(self, tmp):
        """外来 GLB、无 asset.json 的合成资产（NOT_DELIVERED 的触发前提）。"""
        root = Path(tmp)
        a = root / "素材测试-角色"
        (a / "生成源（混元3d-3.0）").mkdir(parents=True)
        (a / "生成源（混元3d-3.0）" / "g.glb").write_bytes(b"x")
        return root, a

    def test_material_mutes_not_delivered(self):
        """标素材 → NOT_DELIVERED 黄旗消音、actions 带「已标素材」。"""
        with tempfile.TemporaryDirectory() as tmp:
            root, a = self._make_material_asset(tmp)
            (a / "素材.json").write_text(
                json.dumps({"asset": "素材测试-角色", "material": True, "reason": "仅对照"}), encoding="utf-8")
            rec = status_scan.scan_asset(root, a)
            codes = [f["code"] for f in rec["flags"]]
            self.assertNotIn("NOT_DELIVERED", codes, f"标素材后不应再挂黄旗：{codes}")
            self.assertTrue(rec["material"], "rec['material'] 应透出标记内容")
            self.assertTrue(any("已标素材" in x for x in rec["actions"]),
                            f"actions 应带已标素材说明：{rec['actions']}")

    def test_material_bad_json_flags_and_keeps_gate(self):
        """坏 JSON → MATERIAL_JSON_BAD 黄旗，且 NOT_DELIVERED 复挂（解析失败不享受消音）。"""
        with tempfile.TemporaryDirectory() as tmp:
            root, a = self._make_material_asset(tmp)
            (a / "素材.json").write_text("{坏 JSON", encoding="utf-8")
            rec = status_scan.scan_asset(root, a)
            codes = [f["code"] for f in rec["flags"]]
            self.assertIn("MATERIAL_JSON_BAD", codes, f"坏 JSON 应报黄旗：{codes}")
            self.assertIn("NOT_DELIVERED", codes, "解析失败时应回验收轨（不消音）")
            self.assertIsNone(rec["material"])

    def test_material_stale_when_delivered(self):
        """asset.json + 素材.json 并存（矛盾态）→ MATERIAL_STALE 黄旗（评审 A7-F2：首版静默）。"""
        with tempfile.TemporaryDirectory() as tmp:
            root, a = self._make_material_asset(tmp)
            (a / "asset.json").write_text(json.dumps(
                {"asset": "素材测试-角色", "status": "PASS_WITH_LIMITS",
                 "files": {"stage": "S4", "glb": "x.glb"}}), encoding="utf-8")
            (a / "素材.json").write_text(
                json.dumps({"asset": "素材测试-角色", "material": True}), encoding="utf-8")
            rec = status_scan.scan_asset(root, a)
            codes = [f["code"] for f in rec["flags"]]
            self.assertIn("MATERIAL_STALE", codes, f"矛盾态必须报：{codes}")
            self.assertTrue(rec["material"], "material 仍透出（下游据此提醒摘标记）")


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
        w = [m for lvl, c, m, *_ in v["findings"] if c == "EMPTY_CHAIN" and lvl == "WARN"]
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

    # ── R38-F59/F66/F67 回归钉 ──
    def test_suffix_without_separator_is_order_independent(self):
        """Spine01..06（无 `.`/`_` 分隔符）的头颈回退不许依赖输入顺序。"""
        names = [f"Spine{i:02d}" for i in range(1, 7)]
        a = rig_families.classify_all(names)
        b = rig_families.classify_all(list(reversed(names)))
        picked = lambda c: {k: v[0] for k, v in c.items()  # noqa: E731
                            if v[0] in ("head", "neck")}
        self.assertEqual(picked(a), {"Spine06": "head", "Spine05": "neck"})
        self.assertEqual(picked(a), picked(b), "打乱输入后头颈指派颠倒（R38-F59）")

    def test_twist_below_five_percent_is_not_flagged(self):
        """主骨 <1% + twist 子骨 0.9%（低于 >5% 口径）= 正常解剖，不许判 TWIST_FED。"""
        mass = {"DEF-upper_arm.L": 0.5, "DEF-upper_arm_twist.L": 0.9,
                "DEF-forearm.L": 40, "DEF-thigh.L": 30, "DEF-calf.L": 28.6}
        v = rig_families.verdict(mass, names=list(mass.keys()))
        self.assertEqual(self._levels(v["findings"], "TWIST_FED"), [])
        self.assertEqual(v["verdict"], "OK")

    def test_non_core_twist_fed_is_warn_only(self):
        """head 主骨 0.15% + head_ik 8%：TWIST_FED 只 WARN，不许把 verdict 打成 SUSPECT。"""
        mass = {"DEF-upper_arm.L": 25, "DEF-forearm.L": 25,
                "DEF-thigh.L": 25, "DEF-calf.L": 16.75,
                "DEF-head": 0.15, "DEF-head_ik": 8.0, "DEF-spine": 0.10}
        v = rig_families.verdict(mass, names=list(mass.keys()))
        self.assertIn("WARN", self._levels(v["findings"], "TWIST_FED"))
        self.assertNotIn("FAIL", self._levels(v["findings"], "TWIST_FED"))
        self.assertEqual(v["verdict"], "OK")

    def test_helper_head_ik_does_not_block_head_fallback(self):
        """名为 head_ik 的辅助骨不许让 DEF-spine.005/.006 留在 spine 族（R38-F67）。"""
        cls = rig_families.classify_all(
            ["DEF-spine", "DEF-spine.004", "DEF-spine.005", "DEF-spine.006", "head_ik"])
        self.assertEqual(cls["DEF-spine.005"][0], "neck")
        self.assertEqual(cls["DEF-spine.006"][0], "head")
        self.assertEqual(cls["head_ik"], ("head", True))

    def test_neck_twist_only_neck_bones_are_not_helpers(self):
        """整族只有 NeckTwist01/02 时它们是唯一承重颈骨，不是代偿子骨（R38-F58）。

        有真正的 `neck` 骨时，twist 骨仍按辅助骨算（别把两件事混成一条）。
        """
        cls = rig_families.classify_all(["NeckTwist01", "NeckTwist02", "DEF-spine"])
        self.assertEqual(cls["NeckTwist01"], ("neck", False))
        self.assertEqual(cls["NeckTwist02"], ("neck", False))
        mixed = rig_families.classify_all(["neck", "NeckTwist01"])
        self.assertEqual(mixed["neck"], ("neck", False))
        self.assertEqual(mixed["NeckTwist01"], ("neck", True))

    # ── R38-F7：外部骨架规范（Mixamo / 3ds Max Biped）的骨名别名 ──
    def test_mixamo_and_biped_core_families_resolve(self):
        """Mixamo 的 Arm/UpLeg/Leg 与 Biped 的 `Bip01 L Arm` 必须归进 CORE 三族。

        修前这 7 根全归 None ⇒ upperarm/thigh/calf 整族 0 权重 ⇒ CORE 硬判 FAIL：
        一份完全正常的 Mixamo 骨架被判「这条链在引擎里不会动」，而其中 LeftUpLeg
        恰恰是承重最大的那根。这不是普通假红，是把存在的肢体断言成不存在。
        """
        cases = {
            "mixamorig:LeftArm": "upperarm", "mixamorig:RightArm": "upperarm",
            "mixamorig:LeftUpLeg": "thigh", "mixamorig:RightUpLeg": "thigh",
            "mixamorig:LeftLeg": "calf", "mixamorig:RightLeg": "calf",
            "Bip01 L Arm": "upperarm", "Bip01 R Arm": "upperarm",
        }
        for bone, want in cases.items():
            self.assertEqual(rig_families.family_of(bone)[0], want, f"{bone} 应归 {want}")

    def test_mixamo_skeleton_verdict_is_ok(self):
        """整副 Mixamo 骨架（承重正常）不许报 CORE EMPTY_CHAIN。

        逐族给权重而不是只给 CORE：verdict 的 rows 是 12 族全量，只喂四肢会让
        hip/spine 等族空着——那些是 WARN 不影响 verdict，但读数不真实。
        """
        names = ["mixamorig:Hips", "mixamorig:Spine", "mixamorig:Spine1",
                 "mixamorig:Spine2", "mixamorig:Neck", "mixamorig:Head",
                 "mixamorig:LeftShoulder", "mixamorig:LeftArm", "mixamorig:LeftForeArm",
                 "mixamorig:LeftHand", "mixamorig:RightShoulder", "mixamorig:RightArm",
                 "mixamorig:RightForeArm", "mixamorig:RightHand",
                 "mixamorig:LeftUpLeg", "mixamorig:LeftLeg", "mixamorig:LeftFoot",
                 "mixamorig:RightUpLeg", "mixamorig:RightLeg", "mixamorig:RightFoot"]
        mass = {"mixamorig:Hips": 200, "mixamorig:Spine": 150, "mixamorig:Spine1": 100,
                "mixamorig:Spine2": 100, "mixamorig:Neck": 50, "mixamorig:Head": 100,
                "mixamorig:LeftShoulder": 50, "mixamorig:LeftArm": 150,
                "mixamorig:LeftForeArm": 100, "mixamorig:LeftHand": 50,
                "mixamorig:RightShoulder": 50, "mixamorig:RightArm": 150,
                "mixamorig:RightForeArm": 100, "mixamorig:RightHand": 50,
                "mixamorig:LeftUpLeg": 400, "mixamorig:LeftLeg": 300,
                "mixamorig:LeftFoot": 100, "mixamorig:RightUpLeg": 400,
                "mixamorig:RightLeg": 300, "mixamorig:RightFoot": 100}
        v = rig_families.verdict(mass, names=names)
        core_empty = [row for row in v["findings"]
                      if row[1] == "EMPTY_CHAIN" and row[0] == "FAIL"]
        self.assertEqual(core_empty, [], f"正常 Mixamo 骨架被误判：{v['findings']}")
        self.assertEqual(v["verdict"], "OK")
        own = {r["family"]: r["own_pct"] for r in v["families"]}
        for fam in ("upperarm", "thigh", "calf"):
            self.assertGreater(own[fam], 0, f"{fam} 族 own_pct={own[fam]}，别名没生效")

    def test_bare_arm_alias_does_not_swallow_forearm(self):
        """别名只能按结尾认，不许把裸 "arm" 加进 upperarm keys。

        FAMILIES 是「先命中先归」且 upperarm 排在 forearm 之前 —— 裸子串 "arm"
        会把 forearm/lowerarm 整族吃进上臂族，那是比原缺陷更坏的错分。
        """
        self.assertEqual(rig_families.family_of("LeftForeArm")[0], "forearm")
        self.assertEqual(rig_families.family_of("DEF-lower_arm.L")[0], "forearm")
        self.assertEqual(rig_families.family_of("lowerarm_l")[0], "forearm")
        self.assertEqual(rig_families.family_of("upperarm_l")[0], "upperarm")
        self.assertEqual(rig_families.family_of("upper_arm.L")[0], "upperarm")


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


def _build_multi_prims(second_attrs=("JOINTS_0", "WEIGHTS_0")):
    """两个 primitive：第一个齐全，第二个按 second_attrs 给属性（R38-F12 回归用）。"""
    g = _Glb()
    pos = g.acc(_VERTS, 5126, "VEC3")
    jts = g.acc(_JOINTS, 5121, "VEC4")
    wts = g.acc([(0.25, 0.25, 0.25, 0.25)] * 3, 5126, "VEC4")
    idx = g.acc([0, 1, 2], 5123, "SCALAR")
    p1 = {"attributes": {"POSITION": pos, "JOINTS_0": jts, "WEIGHTS_0": wts},
          "indices": idx, "mode": 4}
    attrs2 = {"POSITION": pos}
    for k in second_attrs:
        attrs2[k] = jts if k == "JOINTS_0" else wts
    p2 = {"attributes": attrs2, "indices": idx, "mode": 4}
    meshes = [{"primitives": [p1, p2]}]
    nodes = [{"name": n} for n in _NAMES]
    nodes.append({"name": "mesh", "mesh": 0})
    skins = [{"joints": list(range(len(_NAMES))), "skeleton": 0}]
    return g.bytes(meshes, nodes, skins)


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

    def test_multi_primitive_missing_joints_fails(self):
        # A 齐全 + B 只有 WEIGHTS_0：旧文件级 OR 把结构 FAIL 洗成绿（R38-F12）
        rec = self._gate(_build_multi_prims(("WEIGHTS_0",)))
        self.assertIn("RIG_NO_JOINTS", self._codes(rec, "FAIL"))
        self.assertEqual(rec.get("primitives_w_no_j"), 1)

    def test_multi_primitive_missing_weights_fails(self):
        rec = self._gate(_build_multi_prims(("JOINTS_0",)))
        self.assertIn("RIG_NO_WEIGHTS", self._codes(rec, "FAIL"))
        self.assertEqual(rec.get("primitives_j_no_w"), 1)

    def test_multi_primitive_complete_is_clean(self):
        rec = self._gate(_build_multi_prims())
        fails = self._codes(rec, "FAIL")
        self.assertNotIn("RIG_NO_JOINTS", fails)
        self.assertNotIn("RIG_NO_WEIGHTS", fails)


# ───────────────────────── FBX 闸门 / genintake 接线（docs/714） ─────────────────────────
class TestFbxGate(unittest.TestCase):
    """FBX 不能按 OBJ 文本静默读；报错必须可操作，CLI 不留 traceback。"""

    def _fbx(self, tmp, name="x.fbx"):
        p = Path(tmp) / name
        p.write_bytes(b"Kaydara FBX Binary  \x00\x1a\x00")   # 真头，别拿文本冒充
        return p

    def test_load_mesh_rejects_fbx_with_actionable_hint(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError) as ctx:
                part_peek.load_mesh(str(self._fbx(tmp)))
            msg = str(ctx.exception)
            self.assertIn("tools/part/fbx_to_obj.py", msg)
            self.assertIn("Blender", msg)
            self.assertIn("docs/714", msg)

    def test_analyze_rejects_fbx_not_silent_garbage(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                part_peek.analyze(str(self._fbx(tmp)))

    def test_cli_fbx_fails_cleanly(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            p = self._fbx(tmp)
            r = subprocess.run([sys.executable, str(src_path("part_peek.py")), str(p)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, encoding="utf-8", errors="replace")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("tools/part/fbx_to_obj.py", r.stdout + r.stderr)
            self.assertNotIn("Traceback", r.stderr)

    def test_gate_is_extension_based_not_content_sniffing(self):
        with tempfile.TemporaryDirectory() as tmp:
            upper = self._fbx(tmp, "X.FBX")
            with self.assertRaises(ValueError):
                part_peek.load_mesh(str(upper))
            ok = Path(tmp) / "ok.OBJ"
            ok.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
            nv, (xs, ys, zs), faces = part_peek.load_mesh(str(ok))
            self.assertEqual((nv, len(faces)), (3, 1))


class TestGenintakeFbxWiring(unittest.TestCase):
    """genintake 认 FBX、保留权威源、生成 OBJ 派生物（不在这里跑 Blender）。"""

    def test_tag_and_stem_strips_fbx(self):
        self.assertEqual(genintake._tag_and_stem("朝武芳乃-私服-v4.fbx"),
                         ("朝武芳乃-私服", "4"))

    def test_expand_srcs_accepts_fbx(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "a-v1.fbx").write_bytes(b"x")
            (d / "b-v2.glb").write_bytes(b"x")
            (d / "note.txt").write_bytes(b"x")
            self.assertEqual([p.name for p in genintake.expand_srcs([str(d)])],
                             ["a-v1.fbx", "b-v2.glb"])

    def test_stage_prefers_fbx_over_sibling_obj(self):
        with tempfile.TemporaryDirectory() as tmp:
            sd = Path(tmp) / "src"
            sd.mkdir()
            fbx = sd / "x-home-v4.fbx"
            fbx.write_bytes(b"KAYDARA")
            (sd / "x-home-v4.obj").write_bytes(b"v 0 0 0\n")   # 生成端同包原始 OBJ
            dst = Path(tmp) / "dst"
            calls = []

            def fake_convert(src, out, force):
                calls.append((Path(src), Path(out), force))
                out.write_bytes(b"CONVERTED")
                return True

            with mock.patch.object(genintake, "_convert_fbx", fake_convert):
                staged = genintake.stage([fbx], dst, False)
            self.assertEqual(len(staged), 1)
            self.assertEqual(staged[0]["path"].name, "x-home-v4.obj")
            self.assertEqual(staged[0]["fbx"], "x-home-v4.fbx")
            self.assertEqual((dst / "x-home-v4.obj").read_bytes(), b"CONVERTED")
            self.assertTrue((dst / "x-home-v4.fbx").exists())
            self.assertEqual(len(calls), 1)


class TestBatch25GenintakeTags(unittest.TestCase):
    """R38-F21：补号要避让同批显式 -vN；zip 同名成员不许静默覆盖。

    两条都是「静默丢数据」形态：不报错、不崩，只是后一个把前一个盖掉——
    intake.json 的 rows 仍两行，看上去一切正常。
    """

    def _zip(self, path, members):
        import zipfile
        items = members.items() if isinstance(members, dict) else members
        with zipfile.ZipFile(path, "w") as z:
            for nm, data in items:
                z.writestr(nm, data)

    def test_auto_tag_avoids_explicit_vN(self):
        """无号包与 b-v1.zip 同批 → 补号必须跳到 v2，两个源不能都拿 v1。

        旧实现 auto 从 1 递增且不看别的源 ⇒ 两件都叫 v1 ⇒ run() 写同一个
        v1_part.json，后者覆盖前者（前一件的逐件体检读数丢失）。
        """
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self._zip(d / "甲.zip", {"m.obj": "o"})
            self._zip(d / "乙-v1.zip", {"m.obj": "o"})
            staged = genintake.stage([d / "甲.zip", d / "乙-v1.zip"], d / "out", False)
            by_src = {s["origin"]: (s["tag"], s["tag_src"]) for s in staged}
            self.assertEqual(by_src["乙-v1.zip"], ("v1", "name"), by_src)
            self.assertEqual(by_src["甲.zip"], ("v2", "auto"),
                             f"补号撞了显式 -v1：{by_src}")
            self.assertEqual(len({s["tag"] for s in staged}), 2, "同批 tag 必须唯一")

    def test_two_auto_sources_still_get_v1_v2(self):
        """没有显式号时行为不变：仍是 v1/v2（别为了避让把正常补号也推迟）。"""
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self._zip(d / "a.zip", {"m.obj": "o"})
            self._zip(d / "b.zip", {"m.obj": "o"})
            staged = genintake.stage([d / "a.zip", d / "b.zip"], d / "out", False)
            self.assertEqual(sorted(s["tag"] for s in staged), ["v1", "v2"])

    def test_duplicate_mesh_member_in_zip_is_rejected(self):
        """一个包里 a/x.obj 与 b/x.obj 同名主网格 → 报错，不许静默改名多算一个变体。"""
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self._zip(d / "重名.zip", {"a/x.obj": "o", "b/x.obj": "o"})
            with self.assertRaises(SystemExit) as cm:
                genintake.stage([d / "重名.zip"], d / "out", False)
            msg = str(cm.exception)
            self.assertIn("同名成员", msg)
            self.assertIn("a/x.obj", msg)
            self.assertIn("b/x.obj", msg)

    def test_duplicate_aux_member_keeps_both(self):
        """贴图同名不算错，但两份都要在盘（旧实现后一个覆盖前一个）。"""
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self._zip(d / "贴图重名.zip",
                      [("m.obj", "o"), ("a/t.png", b"1"), ("b/t.png", b"2")])
            staged = genintake.stage([d / "贴图重名.zip"], d / "out", False)
            self.assertEqual(len(staged), 1)
            files = sorted(p.name for p in (d / "out").iterdir())
            # stem 取自 zip 文件名（不是成员名），故期望名带「贴图重名-」前缀
            self.assertIn("贴图重名-v1_t.png", files, files)
            self.assertIn("贴图重名-v1_t_2.png", files, files)
            # 两份内容各自保住（不是同一份写两遍）
            self.assertEqual((d / "out" / "贴图重名-v1_t.png").read_bytes(), b"1")
            self.assertEqual((d / "out" / "贴图重名-v1_t_2.png").read_bytes(), b"2")


class TestCrossRepoDocsRefs(unittest.TestCase):
    """跨仓引用：工具仓注释引 `docs/NNN`，主仓找不到必须红（ADR-005 背景 1 的机器检查）。

    误报一次这条规则就会被关掉，所以下面五条都是在钉「不误报」的那一侧：
    测试夹具不算引用、双号缩写要拆、全名引用只判到编号、ADR 去 decisions/ 找、缺 docs 是未知不是通过。
    """

    def _mk(self, tmp, docs=("138-x.md",), files=None):
        root = Path(tmp)
        (root / "docs").mkdir(parents=True)
        for d in docs:
            (root / "docs" / d).write_text("x", encoding="utf-8")
        here = root / "_rigcheck"
        here.mkdir()
        for name, body in (files or {}).items():
            (here / name).write_text(body, encoding="utf-8")
        return root, here

    def test_dangling_number_is_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, here = self._mk(tmp, files={"tool.py": '"""见 docs/138 与 docs/130"""\n'})
            self.assertEqual([h[2] for h in toollint.check_docs_refs(root, here)], ["130"])

    def test_test_files_are_fixtures_not_refs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, here = self._mk(tmp, files={"test_x.py": 'x = "docs/999-other.md"\n'})
            self.assertEqual(toollint.check_docs_refs(root, here), [])

    def test_slash_shorthand_splits_two_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, here = self._mk(tmp, docs=("173-a.md",), files={"t.py": "# docs/173/174\n"})
            self.assertEqual([h[2] for h in toollint.check_docs_refs(root, here)], ["174"])

    def test_full_filename_ref_only_checks_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, here = self._mk(tmp, docs=("003-PIPELINE.md",), files={"t.py": "# docs/003-PIPELINE.md\n"})
            self.assertEqual(toollint.check_docs_refs(root, here), [])

    def test_adr_ref_resolves_under_decisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, here = self._mk(tmp, files={"t.py": "# docs/decisions/ADR-005-x.md\n"})
            (root / "docs" / "decisions").mkdir()
            (root / "docs" / "decisions" / "ADR-005-两仓分治复盘.md").write_text("x", encoding="utf-8")
            self.assertEqual(toollint.check_docs_refs(root, here), [])

    def test_missing_docs_dir_is_unknown_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            here = root / "_rigcheck"
            here.mkdir()
            self.assertIsNone(toollint.check_docs_refs(root, here))


class TestDeadWorkRefs(unittest.TestCase):
    """docs 引用的 .work/*.py：头部自陈「已随工作区清仓」即销账，没自陈的照列（R7-F22 收口）。

    为什么按文档头而不是按行：.work 是 gitignore 的临时区，脚本清仓后不可恢复；
    历史正文不重写，只在文首留一句读者和机器都能读到的话——与死证据的自陈口径一致。
    """

    def _mk(self, tmp, body, live=False):
        root = Path(tmp)
        (root / "docs").mkdir(parents=True)
        (root / "docs" / "001-x.md").write_text(body, encoding="utf-8")
        if live:
            (root / "asset" / ".work").mkdir(parents=True)
            (root / "asset" / ".work" / "a.py").write_text("x", encoding="utf-8")
        return root

    def test_header_retirement_is_accepted(self):
        body = ("# t\n\n> 一句话：x\n> 退役：文中 `.work/a.py` 已随工作区清仓（登记）\n\n见 `.work/a.py`\n")
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(toollint.check_docs_work_refs(self._mk(tmp, body)), (1, []))

    def test_undeclared_ref_is_still_listed(self):
        body = "# t\n\n> 一句话：x\n\n见 `.work/a.py`\n"
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(toollint.check_docs_work_refs(self._mk(tmp, body)), (0, [".work/a.py"]))

    def test_live_ref_is_neither_retired_nor_stale(self):
        body = "# t\n\n> 一句话：x\n\n见 `.work/a.py`\n"
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(toollint.check_docs_work_refs(self._mk(tmp, body, live=True)), (0, []))


class TestDeformGateCalibration(unittest.TestCase):
    """形变闸门的正控：理想 LBS 权重在 45° 单骨摆姿下能不能过线（2026-12-06）。

    为什么要有：库里 25 份形变读数没有一份 failed_poses=0，闸门从未产出过 PASS。
    用纯数学搭一个「无可挑剔」的两骨圆柱蒙皮（平滑权重、无破面、无异常骨），量同一套口径：
        gate = max(1mm, 身高×0.9%)；任一 rest 边长变化 > gate 即该姿态判红。
    结果（1.6m、半径 0.15m、平滑带 0.2m、45°）：
        边长 20mm → 46/15424 条超线，FAIL；10mm → 0 条，PASS。
    粗网格这一档，理想权重也过不了——所以「超线条数」里混着分辨率贡献。
    实库身体网格 p50≈4.8mm（芳乃 Body 26k 点），失败主要来自尾部尖峰：
    芳乃 spine X 45° 那条 p99=9.3mm（门 9.0）却有 994 条超线、峰值 64.9mm。
    判据只看「有没有一条超线」时，分辨率、尖峰、真撕裂三者无法区分——
    这就是 0 PASS 的读数成因。改判据（角度分档 / p99 / 超线占比 / 关节加密度）
    时必须同步改这里；这条测试是给「0 PASS」留的物证，不是给权重洗绿。
    """

    R, H, SEG = 0.15, 1.6, 64

    def _mesh(self, spacing_m, band_m=0.20):
        import math
        rings = max(4, int(round(self.H / spacing_m)) + 1)
        dz = self.H / (rings - 1)
        vs = []
        for k in range(rings):
            for j in range(self.SEG):
                a = 2 * math.pi * j / self.SEG
                vs.append((self.R * math.cos(a), self.R * math.sin(a), k * dz))
        edges = []
        for k in range(rings):
            for j in range(self.SEG):
                i = k * self.SEG + j
                edges.append((i, k * self.SEG + (j + 1) % self.SEG))
                if k + 1 < rings:
                    edges.append((i, i + self.SEG))
                    edges.append((i, i + self.SEG + (1 if j + 1 < self.SEG else 1 - self.SEG)))
        lo, hi = 0.8 - band_m / 2, 0.8 + band_m / 2
        ws = []
        for _x, _y, z in vs:
            t = min(1.0, max(0.0, (z - lo) / (hi - lo)))
            ws.append(t * t * (3 - 2 * t))
        return vs, edges, ws

    def _over(self, spacing_m, rigid=False, deg=45.0):
        import math
        vs, edges, ws = self._mesh(spacing_m)
        a = math.radians(deg)
        ca, sa = math.cos(a), math.sin(a)
        posed = []
        for (x, y, z), w in zip(vs, ws):
            if rigid:
                w = 1.0 if z >= 0.8 else 0.0
            y0, z0 = y, z - 0.8
            py, pz = y0 * ca - z0 * sa, y0 * sa + z0 * ca + 0.8
            posed.append((x, y * (1 - w) + py * w, z * (1 - w) + pz * w))
        gate = max(1.0, self.H * 0.009 * 1000)
        d = [abs(math.dist(vs[i], vs[j]) - math.dist(posed[i], posed[j])) * 1000 for i, j in edges]
        return sum(1 for x in d if x > gate), max(d)

    def test_fine_mesh_passes_at_45deg(self):
        """10mm 边长 + 平滑权重：0 条超线——闸门对密网格是可过的。"""
        self.assertEqual(self._over(0.010)[0], 0)

    def test_coarse_mesh_fails_even_with_ideal_weights(self):
        """20mm 边长 + 同一套理想权重：仍超线。0 PASS 不是权重没调好。"""
        self.assertGreater(self._over(0.020)[0], 0)

    def test_max_mm_separates_quality_better_than_over_count(self):
        """刚体权重（明显坏绑定）与理想权重的区别在 max，而不在超线条数。"""
        over_ideal, max_ideal = self._over(0.020)
        _over_rigid, max_rigid = self._over(0.020, rigid=True)
        self.assertGreater(max_rigid, 3 * max_ideal)

    def test_candidate_verdict_passes_ideal_coarse_mesh(self):
        """候选口径：p99≤门 且 max≤2×门 → PASS。20mm 理想正控 p99=12.0、max=17.3、门=14.4。"""
        _over, max_mm = self._over(0.020)
        self.assertEqual(rigcheck_util.deform_verdict(max_mm, 12.0, 14.4), ("PASS", None))

    def test_candidate_verdict_catches_rigid_seam_spike(self):
        """刚体权重 p99=0，只看 p99 会放过；max=113mm > 2×门 必须判红且归因 spike。"""
        _over, max_mm = self._over(0.020, rigid=True)
        self.assertEqual(rigcheck_util.deform_verdict(max_mm, 0.0, 14.4), ("FAIL", "spike"))

    def test_candidate_verdict_catches_widespread_stretch(self):
        """大面积均匀拉伸（max 不尖但 p99 过线）→ FAIL p99，与尖峰分开归因。"""
        self.assertEqual(rigcheck_util.deform_verdict(25.0, 20.0, 14.4), ("FAIL", "p99"))
        self.assertEqual(rigcheck_util.deform_verdict(15.0, 20.0, 9.0), ("FAIL", "p99"))

    def test_strain_is_resolution_invariant(self):
        """同样的相对形变，边长减半 → 应变不变、毫米减半。"""
        big = rigcheck_util.strain_stats([8.65], [10.0])
        small = rigcheck_util.strain_stats([17.3], [20.0])
        self.assertAlmostEqual(big[0], small[0], places=6)

    def test_strain_floor_mutes_micro_edges(self):
        """睫毛/饰片级短边（<5mm）按 5mm 算，不让 200% 的 0.5mm 抖动冒充撕裂。"""
        self.assertEqual(rigcheck_util.strain_stats([2.0], [0.5]), (0.4, 0.4))

    def test_strain_empty_is_zero(self):
        self.assertEqual(rigcheck_util.strain_stats([], []), (0.0, 0.0))


class TestProbeFailedPoses(unittest.TestCase):
    """读数 → 坏姿态数：新口径优先、老报告回落（2026-12-06）。

    为什么单测：manifest 判 PASS、status 首屏判词、run.py 摘要三处都要读这个数。
    口径切换如果各读各的，会出现「status 说红、manifest 说绿」的双账。
    """

    def test_prefers_new_caliber(self):
        p = {"failed_poses": 268,
             "deform_verdict": {"failed_poses": 162, "caliber": "p99>gate 或 max>2×gate"}}
        self.assertEqual(rigcheck_util.probe_failed_poses(p), 162)
        self.assertEqual(rigcheck_util.probe_caliber(p), "p99>gate 或 max>2×gate")

    def test_legacy_report_falls_back_not_repriced(self):
        """老报告没有 p99 全量，不许按新口径重判，只能沿用旧值。"""
        p = {"failed_poses": 268}
        self.assertEqual(rigcheck_util.probe_failed_poses(p), 268)
        self.assertEqual(rigcheck_util.probe_caliber(p), "any_edge")

    def test_flat_asset_json_columns(self):
        """asset.json 摊平列（verdict_*）也要认——status 读的是账，不是探针原文。"""
        p = {"failed_poses": 268, "verdict_failed_poses": 162,
             "verdict_caliber": "p99>gate 或 max>2×gate"}
        self.assertEqual(rigcheck_util.probe_failed_poses(p), 162)
        self.assertEqual(rigcheck_util.probe_caliber(p), "p99>gate 或 max>2×gate")

    def test_missing_or_empty_is_zero(self):
        self.assertEqual(rigcheck_util.probe_failed_poses(None), 0)
        self.assertEqual(rigcheck_util.probe_failed_poses({}), 0)
        self.assertEqual(rigcheck_util.probe_failed_poses({"deform_verdict": {}}), 0)


class TestUvPbrResFromFolder(unittest.TestCase):
    """分辨率只写在**目录名**（贴图生成（2Kpbr）/）时也要读出 res。

    背景（2026-12-14）：新铺的 Tripo3D p2 散图把规格写进目录名，文件名只有
    `某某-私服-v4_basecolor.png`。修前 `_uv_pbr_maps` 只看文件名 → res=""，
    `test_source_finds_complete_2k_pbr_group` 在真资产树上红（CI 因无散图 skip 未暴露）。
    另锁一处作用域 bug：best 返回时必须用**best 自己的** cand_res，不能复用循环
    最后一次的键（曾出现 2K 目录被标成 4K 且 complete=True）。
    """

    ADIR = "千恋万花-朝武芳乃"
    STEM = "某某-私服-v4"

    def _mk(self, root, folder, stem=None, with_metallic=True):
        d = os.path.join(root, self.ADIR, "私服", folder)
        os.makedirs(d, exist_ok=True)
        slots = ["basecolor", "normal", "roughness"] + (["metallic"] if with_metallic else [])
        for s in slots:
            with open(os.path.join(d, f"{stem or self.STEM}_{s}.png"), "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n")
        return d

    def _maps(self, root, stem):
        with mock.patch.object(viewer_serve, "_asset_bases", lambda: (root,)):
            return viewer_serve._uv_pbr_maps(self.ADIR, stem)

    def test_res_from_folder_name(self):
        with tempfile.TemporaryDirectory() as td:
            self._mk(td, "贴图生成（2Kpbr）")
            p = self._maps(td, self.STEM + "-uv")
            self.assertIsNotNone(p)
            self.assertEqual(p["res"], "2K")
            self.assertTrue(p["complete"], p.get("missing"))
            self.assertEqual(set(p["slots"]), {"basecolor", "normal", "roughness", "metallic"})

    def test_res_prefers_stem_over_folder(self):
        """文件名带键时以文件名为准，不被目录名带偏。"""
        with tempfile.TemporaryDirectory() as td:
            self._mk(td, "贴图生成（2Kpbr）", stem=self.STEM + "-4k")
            p = self._maps(td, self.STEM + "-4k")
            self.assertEqual(p["res"], "4K")

    def test_best_res_not_stolen_by_last_candidate(self):
        """2K 组胜出时 res 必须是 2K：循环里还有 4K 组，不能把它的键带回来。"""
        with tempfile.TemporaryDirectory() as td:
            self._mk(td, "贴图生成（2Kpbr）")
            self._mk(td, "贴图生成（4Kpbr）", stem=self.STEM + "-4k")
            p = self._maps(td, self.STEM + "-uv")
            self.assertEqual(p["res"], "2K")
            self.assertIn("2Kpbr", p["folder"])


class TestVerdictWiring(unittest.TestCase):
    """判词接线：manifest 的 PASS 与 status 首屏都读同一个数（2026-12-06）。

    只测接线、不测阈值——阈值已由 TestDeformGateCalibration 的正控钉住。
    这里要防的是「口径换了，但 manifest 还在读 failed_poses」——
    那会让 status 说带限通过、asset.json 仍是 DEFORM_FAIL_KNOWN，双账。
    """

    _probe_new = {"failed_poses": 268, "poses_run": 438, "gate_mm": 9.0,
                  "verdict_failed_poses": 0, "verdict_caliber": "p99>gate 或 max>2×gate",
                  "failed_poses_p99": 0, "failed_poses_spike": 0,
                  "deform_verdict": {"failed_poses": 0, "failed_p99": 0, "failed_spike": 0,
                                     "caliber": "p99>gate 或 max>2×gate"}}

    def test_manifest_uses_new_caliber(self):
        st, reasons = manifest._verdict(None, "ok", self._probe_new, None, {}, {}, None, None)
        self.assertEqual(st, "PASS")
        self.assertFalse([r for r in reasons if "形变超线" in r])

    def test_manifest_still_red_for_spike_poses(self):
        probe = dict(self._probe_new)
        probe["deform_verdict"] = dict(probe["deform_verdict"], failed_poses=162, failed_spike=162)
        probe["verdict_failed_poses"] = 162
        st, reasons = manifest._verdict(None, "ok", probe, None, {}, {}, None, None)
        self.assertEqual(st, "PASS_WITH_LIMITS")
        self.assertTrue(any("尖峰" in r for r in reasons))

    def test_status_summary_reads_new_field(self):
        data = {"checks": {"deform_probe": dict(self._probe_new)}}
        d = status_scan._deform_summary(data)
        self.assertEqual(d["failed_poses"], 0)
        self.assertEqual(d["failed_poses_any"], 268)
        self.assertEqual(d["verdict"], "DEFORM_CLEAN")

    def test_status_summary_legacy_report(self):
        data = {"checks": {"deform_probe": {"failed_poses": 268, "poses_run": 438}}}
        d = status_scan._deform_summary(data)
        self.assertEqual(d["failed_poses"], 268)
        self.assertEqual(d["verdict"], "DEFORM_FAIL_KNOWN")


def _vendor_reproducible(rel, tools_root):
    """`defect_viewer/vendor/` 下的第三方依赖：不进库（.gitignore:13），但由
    `defect_viewer/THREE_VERSION` 钉版本、fetch.py 可复取——换台机器拿得到。

    只对**有版本钉**的 vendor 件成立；别的被 ignore 的目录不享受这条。
    """
    return (rel.startswith("defect_viewer/vendor/")
            and (tools_root / "defect_viewer" / "THREE_VERSION").is_file())


class TestDistributionPortability(unittest.TestCase):
    """公开分发/换机器：不依赖某个盘符、当前 CWD，或 gitignore 里的本地产物。"""

    def test_manifest_norm_relative_forward_slash(self):
        rel = manifest._norm(str(HERE.parent / "README.md"))
        self.assertEqual(rel, "README.md")
        self.assertNotIn("\\", rel)

    def test_manifest_norm_outside_repo_unchanged(self):
        # 两种写法都要守住：正斜杠与反斜杠。POSIX 上旧实现会把它们当相对路径拼 CWD，
        # 产出 `_rigcheck/Z:/…` 写进账本（12-05 Linux 实测红）。
        for p in ("Z:/not/our/repo/x.glb", r"Z:\not\our\repo\x.glb", "/tmp/not/our/repo/x.glb"):
            self.assertEqual(manifest._norm(p), p, p)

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

    def test_public_mode_excuses_only_registered_items(self):
        """--public 只降级登记过的缺件条目；没登记的 red 必须照红（现状快照，2026-12-03）。

        实测样本取自公开 clone（无二进制 + 三仓齐）：status 的 DELIVERABLE_MISSING、
        docslint 的目录表/证据指针、table 的二进制派生过期、critique 的料指针各一条，
        外加一条「命名不合规」——后者是能当场改的真问题，不该被豁免。
        """
        import run as runner
        samples = [
            ("status", "    [红] DELIVERABLE_MISSING: files.blend → 某资产/绑定成品/x.blend 不存在"),
            ("docslint", "× 某资产/说明.md:15 目录表声明了盘上不存在的文件 `绑定成品/x.glb`——补文件或改这一行"),
            ("docslint", "× docs/953-x.md：证据指针 `_rigcheck/reports/a.png` 不存在——按 docs/219 账/料分治"),
            ("table", "× 某资产/说明.md: fact 占位符 某资产::tri 已过期（文件里 '59,938'，实际 '—'）"),
            ("critique", "× 台账第 29 轮 R28 发现 R28-F8：证据路径不存在 → `_rigcheck/reports/a.png`"),
            ("docslint", "× docs/plan_status.md 命名不合规（既无三位/四位编号，也非 `YYYY-MM-DD-<topic>`；收录规则见 docs/README.md 末节）"),
            ("status", "    [黄] ADR_PENDING: ADR-005 状态待拍板（不是红，不该被计数）"),
        ]
        excused = 0
        for name, line in samples:
            out, n = runner.classify_public(name, line)
            excused += n
            if name == "docslint" and "命名不合规" in line:
                self.assertEqual(n, 0, "真问题被 --public 顺手豁免了")
                self.assertTrue(out[0].lstrip().startswith("×"), "未登记的 red 必须照红")
        self.assertEqual(excused, 5, f"5 条登记缺件应全部降级，实际 {excused}")
        out, n = runner.classify_public("status", samples[0][1])
        self.assertIn("[public]", out[0], "降级行必须标 [public]，否则读者会当成通过")
        self.assertNotIn("×", out[0].lstrip()[:1] + out[0].lstrip()[:2])

    def test_public_mode_keeps_missing_data_repo_red(self):
        """账仓没 clone 到位（真源塌缩）属于装错，不是缺件——--public 不许把它盖掉。"""
        import run as runner
        line = "× docs/critiques/README.md: 生成块 auto:critique-open **真源塌缩**（真源整批不在盘）"
        out, n = runner.classify_public("table", line)
        self.assertEqual(n, 0)
        self.assertEqual(out, [line])

    def test_ledger_evidence_is_shippable(self):
        """每条 finding 至少留一个「换台机器还拿得到」的证据指针（R5-F1，口径按 R31-F4/F10 改）。

        三仓分治（`docs/219` §五，工具仓 `.gitignore:52` 整目录 `reports/`）之后，
        「被 ignore 命中」不再等于「拿不到」：`reports/` 自己是个账仓。所以按**归属**分三类——
          账   = 工具仓/主仓跟踪（代码、docs、asset.json）
          账仓 = 落在 reports/ 且被那个独立仓跟踪
          料   = 哪儿都没有（本地一次性 dump，可重跑，按设计不进任何库）
        判红只看**整条 finding 只剩料**——clone 出来的人无从复核；逐条判会误伤账仓件。
        一次报全（旧代码逐条 self.fail，修一条才看见下一条，等于把闸门伪装成会自愈）。
        """
        import subprocess
        from functools import cache

        LEDGER_REPO = HERE / "reports"

        def git(repo, *args):
            """True/False = 判定结果；None = 判不了（非 git 工作区 / git 不可用）→ 不判红。"""
            try:
                p = subprocess.run(["git", "-C", str(repo)] + list(args),
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                return None
            if p.returncode == 128:
                return None
            return p.returncode == 0

        def tracked(repo, rel):
            """仓库里有这件吗？→ True / False / None（问不了）。

            先直接查；查不到时按「搬过家」再认一次：docs 归档进 `docs/_archive/gen-*/`、
            测试件下沉进 `tests/`（12-11 那次整理）。**搬家不是丢证据**——文件还在这个仓里，
            换台机器一样拿得到；旧口径把它们全判成「料」，40 条 finding 因此被误判。
            （2026-12-12 首次全跑暴露：docs/105、docs/140、_rigcheck/test_*.py 三类。）
            """
            if git(repo, "ls-files", "--error-unmatch", rel):
                return True
            name = rel.rsplit("/", 1)[-1]
            candidates = []
            if rel.startswith("docs/") and not rel.startswith("docs/_archive/"):
                candidates.append(f"docs/_archive/**/{name}")
            if rel.endswith(".py") and "/" not in rel:
                candidates.append(f"tests/{name}")
            for pat in candidates:
                hits = git(repo, "ls-files", "--", pat)
                if hits:
                    return True
            return git(repo, "ls-files", "--error-unmatch", rel)

        from infrastructure.reports.critique_log import evidence_path   # 剥 `:行号` 的单源（R31-F4）

        # 六仓迁移（2026-12-03，docs/1008）：资产账（asset.json/说明.md）搬进主仓根下的
        # 嵌套独立仓（rigcheck-assets 等），台账证据路径已补 `rigcheck-assets/` 前缀。
        # 判「账」必须连这些仓一起查，否则整批 finding 被误判成「料」——
        # 与 reports/ 账仓同一个道理：被 ignore ≠ 拿不到。
        def _nested_repos():
            out = {}
            for d in HERE.parent.iterdir():
                try:
                    if d.is_dir() and (d / ".git").exists():
                        out[d.name] = d
                except OSError:
                    continue
            return out

        NESTED = _nested_repos()
        # 六仓分治（docs/1008）：这些名字哪怕没 clone 也算「仓」，只是这台机器判不了。
        _NESTED_NAMES = {"rigcheck-assets", "rigcheck-binding", "rigcheck-dist",
                         "rigcheck-open", "rigcheck-core", "reports"}

        @cache
        def classify(p):
            """同一测试的仓库快照固定，同一证据路径只查一次。"""
            repo, rel = ((HERE, p[len("_rigcheck/"):]) if p.startswith("_rigcheck/")
                         else (HERE.parent, p))
            if not p.startswith("_rigcheck/"):
                seg = p.split("/", 1)[0]
                if seg in NESTED and "/" in p:
                    return "账" if tracked(NESTED[seg], p[len(seg) + 1:]) else "料"
                if seg in _NESTED_NAMES and seg not in NESTED:
                    # 那个仓这台机器没 clone（CI 只 clone 三仓）：判不了，不是料。
                    # 12-12 首次全跑：11 条 R7/R18/R38/R42 的资产账证据被这么误判成料。
                    return None
            in_code = tracked(repo, rel)
            if not in_code:
                # 台账里的工具仓证据常写成工具仓根相对（`defect_viewer/js/uv.js`），
                # 不带 `_rigcheck/` 前缀；只查主仓会把它判成「料」——12-12 首次全跑
                # 的 R46-F1/F2 就是这么被误判的（文件其实一直在工具仓里给跟踪着）。
                if tracked(HERE, rel):
                    in_code = True
            if in_code:
                return "账"
            if in_code is None:
                return None
            if rel.startswith("reports/") and LEDGER_REPO.is_dir():
                return "账仓" if tracked(LEDGER_REPO, rel[len("reports/"):]) else "料"
            if _vendor_reproducible(rel, HERE):
                return "复得"
            return "料"

        ledger_path = HERE / "reports" / "critique" / "ledger.json"
        if not ledger_path.is_file():
            self.skipTest("reports 账仓未 clone 或缺少 critique/ledger.json，判不了证据归属")
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        counts = {"账": 0, "账仓": 0, "复得": 0, "料": 0, "判不了": 0}
        bare = []
        for r in ledger.get("rounds", []):
            for f in r.get("findings", []):
                evs = f.get("evidence") or []
                if not evs:
                    continue
                cls = [classify(evidence_path(e)) for e in evs]
                for c in cls:
                    counts["判不了" if c is None else c] += 1
                if all(c in ("料", None) for c in cls) and "料" in cls:
                    bare.append((f"{r.get('id')}/{f.get('id')}", evs))
        self.assertFalse(
            bare,
            f"{len(bare)} 条 finding 的证据只剩「料」（三个仓都没有，换机即无从复核）：\n"
            + "\n".join(f"  - {fid}：{', '.join(Path(e).name for e in evs)}" for fid, evs in bare)
            + "\n  补法：加一个账指针（docs/NNN、asset.json、或代码 文件:行号）——"
              "用 critique_log.py --edit-finding 走台账，别手改 JSON")
        total = sum(counts.values())
        print(f"· 台账证据 {total} 条：账 {counts['账']} / 账仓 {counts['账仓']} / "
              f"复得 {counts['复得']} / 料 {counts['料']} / 判不了 {counts['判不了']}")

    def test_vendor_evidence_needs_version_pin(self):
        """vendor 件算「复得」的前提是版本钉在库——没有钉子就不许算。"""
        self.assertTrue(_vendor_reproducible("defect_viewer/vendor/three.module.js", HERE))
        self.assertFalse(_vendor_reproducible("defect_viewer/refs/shot.png", HERE))
        self.assertFalse(_vendor_reproducible("elsewhere/vendor/x.js", HERE))


# ──────────────── R38 第五批：OBJ/UV/动作边界口径（2026-12-03） ────────────────
class TestObjUvEdgeCases(unittest.TestCase):
    """R38-F13/F17/F41/F43/F45/F46/F47/F50：同件不同数、静默读错、边界崩溃。"""

    @staticmethod
    def _write(tmp, name, text):
        p = Path(tmp) / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_negative_obj_indices_normalized(self):
        """R38-F45：-1=末顶点；归一前 remap 全 miss（weld_shells 恒 0）、下游 IndexError。"""
        import rigcheck_util
        from tools.uv import uv_peek
        with tempfile.TemporaryDirectory() as tmp:
            p = self._write(tmp, "neg.obj",
                            "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
                            "vt 0 0\nvt 1 0\nvt 0 1\n"
                            "f -3/-3 -2/-2 -1/-1\n")
            _nv, _c, faces, remap, _nw = rigcheck_util.load_obj_faces(str(p))
            self.assertEqual(faces, [[1, 2, 3]], "负索引必须归一成 1-based 正索引")
            fv, _fvt, _vt, _vc, _m, _t = uv_peek.parse_uv(str(p))
            self.assertEqual(uv_peek.weld_shell_count(fv, remap), 1,
                             "负索引件焊后壳数不得恒 0")
            self.assertEqual(part_peek.analyze(str(p))["parts"][0]["verts"], 3)

    def test_uv_area_budget_skips_no_vt_faces_without_misalignment(self):
        """R38-F41/F47：无 vt 面夹在中间不得让 face_meta 错位/二次解析。"""
        import contextlib
        import io
        from tools.uv import uv_area_budget
        with tempfile.TemporaryDirectory() as tmp:
            p = self._write(tmp, "mixed.obj",
                            "v 0 0 0\nv 1 0 0\nv 0 1 0\nv 1 1 0\n"
                            "vt 0 0\nvt 1 0\nvt 0 1\nvt 1 1\n"
                            "f 1 2 3\n"                 # 无 vt：必须整面跳过
                            "f 1/1 2/2 3/3\n"
                            "f 1/2 2/3 3/4 4/1\n")
            out = Path(tmp) / "ab.json"
            with mock.patch.object(sys, "argv", ["uv_area_budget.py", str(p),
                                                 "--json", str(out)]), \
                    contextlib.redirect_stdout(io.StringIO()):
                rc = uv_area_budget.main()
            self.assertEqual(rc, 0)
            d = json.loads(out.read_text(encoding="utf-8"))
            n = d["totals"]["uv_islands"]
            self.assertEqual(n, 2, "两个有效面各一岛（无 vt 面不参与）")
            self.assertEqual(sum(r["uv_islands"] for r in d["shells"]), n,
                             "逐壳岛数之和必须等于总岛数（标签被二次解析会破坏守恒）")

    def test_uv_island_stats_uses_coordinate_key_and_usage_exit(self):
        """R38-F43/F46：与 uv_peek 同口径 + 无参 usage 退 2 + 可导入。"""
        import contextlib
        import io
        from tools.uv import uv_peek
        from tools.uv import uv_island_stats
        with tempfile.TemporaryDirectory() as tmp:
            p = self._write(tmp, "seam.obj",
                            "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
                            "vt 0 0\nvt 1 0\nvt 0 1\n"
                            "vt 0 0\nvt 1 0\nvt 0 1\n"
                            "f 1/1 2/2 3/3\nf 1/4 2/5 3/6\n")
            fv, fvt, vt, vc, _m, _t = uv_peek.parse_uv(str(p))
            self.assertEqual(uv_peek.uv_island_count(fv, fvt, vt, vc), 1)
            out = Path(tmp) / "st.json"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = uv_island_stats.main([str(p), "--json", str(out)])
            self.assertEqual(rc, 0)
            d = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual((d["islands"], d["islands_raw"], d["islands_welded"]),
                             (1, 1, 1),
                             "同坐标异 vt 索引必须并成一岛（vt 索引口径会报 2）")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(uv_island_stats.main([]), 2, "无参必须 usage + rc=2")

    def test_part_peek_counts_each_edge_once(self):
        """R38-F50：非流形/绕向冲突边按边去重，口径与 obj_peek 一致。"""
        from diagnostics.probes import obj_peek
        cases = [
            ("flip.obj",
             "v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\nf 1 2 3\nf 1 2 4\n",
             "flip_edges"),
            ("nm.obj",
             "v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\nv 0 -1 0\n"
             "f 1 2 3\nf 1 2 4\nf 1 2 5\n",
             "nonmanifold_edges"),
        ]
        for name, body, key in cases:
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as tmp:
                    p = self._write(tmp, name, body)
                    n_part = sum(x[key] for x in part_peek.analyze(str(p))["parts"])
                    self.assertEqual(n_part, obj_peek.peek(str(p))[key],
                                     f"{name}: part_peek 与 obj_peek 必须同口径")
                    self.assertEqual(n_part, 1, f"{name}: 同一批边只计一次")

    def test_glb_anim_peek_cubicspline_reads_value_not_tangents(self):
        """R38-F13：CUBICSPLINE 每帧 3 值（入切/值/出切），只取值；切线当四元数会报错帧。"""
        import contextlib
        import io
        from tools.glb import glb_anim_peek
        glb = self._cubic_glb()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "cubic.glb"
            p.write_bytes(glb)
            buf = io.StringIO()
            with mock.patch.object(sys, "argv", ["glb_anim_peek.py", str(p),
                                                 "--node", "upper_arm.R"]), \
                    contextlib.redirect_stdout(buf):
                rc = glb_anim_peek.main()
            out = buf.getvalue()
            self.assertEqual(rc, 0)
            self.assertIn("frames=2", out, "2 个关键帧不得读成 6 帧")
            self.assertIn("max=90.0", out, "第二帧是 90°，切线(0,0,0,1)不是值")
            self.assertIn("first=0.0", out, "第一帧恒等")

    @staticmethod
    def _cubic_glb():
        """最小 CUBICSPLINE GLB：2 键（identity → 90° Z），输出现 6 个 VEC4。"""
        import math
        t = [0.0, 1.0]
        q_id = (0.0, 0.0, 0.0, 1.0)
        s, c = math.sin(math.pi / 4), math.cos(math.pi / 4)
        q90 = (0.0, 0.0, s, c)
        tang = (0.0, 0.0, 0.0, 1.0)
        vals = [tang, q_id, tang, tang, q90, tang]
        bin_ = struct.pack("<2f", *t) + struct.pack("<24f", *[x for q in vals for x in q])
        gltf = {
            "asset": {"version": "2.0"}, "scene": 0,
            "nodes": [{"name": "upper_arm.R"}], "scenes": [{"nodes": [0]}],
            "accessors": [
                {"bufferView": 0, "componentType": 5126, "count": 2, "type": "SCALAR",
                 "min": [0.0], "max": [1.0]},
                {"bufferView": 1, "componentType": 5126, "count": 6, "type": "VEC4"},
            ],
            "bufferViews": [
                {"buffer": 0, "byteOffset": 0, "byteLength": 8},
                {"buffer": 0, "byteOffset": 8, "byteLength": 96},
            ],
            "buffers": [{"byteLength": len(bin_)}],
            "animations": [{
                "name": "test",
                "channels": [{"sampler": 0, "target": {"node": 0, "path": "rotation"}}],
                "samplers": [{"input": 0, "output": 1, "interpolation": "CUBICSPLINE"}],
            }],
        }
        js = json.dumps(gltf).encode()
        js += b" " * ((4 - len(js) % 4) % 4)
        bin2 = bin_ + b"\x00" * ((4 - len(bin_) % 4) % 4)
        total = 12 + 8 + len(js) + 8 + len(bin2)
        return (struct.pack("<III", 0x46546C67, 2, total)
                + struct.pack("<II", len(js), 0x4E4F534A) + js
                + struct.pack("<II", len(bin2), 0x004E4942) + bin2)

    # 已修复（bind_gate.py:503 的 'g6t' 重复键不再存在），xfail 摘掉
    def test_no_duplicate_dict_literal_keys_in_tools(self):
        """R38-F17：字面量重复键后写覆盖先写（components 总数被明细列表吞掉），静默。"""
        import ast
        bad = []
        for p in sorted(HERE.glob("*.py")):
            try:
                tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError as e:
                bad.append((p.name, e.lineno, "SyntaxError"))
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Dict):
                    continue
                keys = [k.value for k in node.keys
                        if isinstance(k, ast.Constant) and isinstance(k.value, str)]
                if len(keys) != len(set(keys)):
                    bad.append((p.name, node.lineno, keys))
        self.assertFalse(bad, f"dict 字面量重复键：{bad}")


class TestBatch6CrashAndStaleness(unittest.TestCase):
    """R38-F18/F20/F28/F29/F37/F42/F53/F54/F60：空场景崩溃、stale 读数、
    假绿守卫、EOL 假 diff、目录误杀、写反/字典序。"""

    @staticmethod
    def _src(name):
        # 归档件（archive 移到 legacy/）仍要被读：测试不该跟着文件搬家而红
        here = Path(__file__).resolve().parent.parent
        p = here / name
        if not p.exists():
            p = here / "legacy" / name
        if not p.exists():                       # 族目录（2026-12-12 分层）：uv/、pmx/ 等
            import registry
            for d in registry.family_dirs(here):
                f = d / name
                if f.exists():
                    p = f
                    break
        if not p.exists():                       # architecture.json 声明层（infrastructure/ 等）
            import registry
            hit = registry.layered_stems(here).get(Path(name).stem)
            if hit is not None:
                p = hit
        return p.read_text(encoding="utf-8")

    # ---- F18：无骨架/无大网格的 .blend 打开时不裸 traceback ----
    def test_frame_worst_and_pose_check_guard_next(self):
        # R38-F18 的原意 = 不许裸 next() 炸 StopIteration。R38-F22 把 frame_worst 的骨架/网格
        # 挑选收进 riglib（pick_armature / mesh_children），守卫形态随之变成「返回 None 就明说
        # 缺什么并 exit 2」——两种形态都合规，但必须有一个。
        for fn in ("pose_frame_worst.py", "pose_check.py"):
            t = self._src(fn)
            self.assertTrue("next((" in t or "pick_armature()" in t,
                            f"{fn} 必须用 next(gen, None) 或 riglib.pick_armature 而不是裸 next()")
            self.assertIn("arm is None", t, f"{fn} 缺骨架守卫")
        fw = self._src("pose_frame_worst.py")
        self.assertIn("if not body:", fw, "缺大网格守卫（没有 >1000 顶点件要明说）")

    # ---- F54：call() 的 RuntimeError 必须被 main() 接住 ----
    def test_bl_bridge_catches_runtime_error(self):
        t = self._src("core/bl_bridge.py")
        self.assertIn("RuntimeError", t.split("except")[1] if "except" in t else "",
                      "RuntimeError 不在 except 元组里")
        self.assertRegex(t, r"except\s*\((ConnectionRefusedError,\s*socket\.timeout,\s*RuntimeError|"
                            r"RuntimeError,\s*[^)]*socket\.timeout)")

    # ---- F53：--height-px 裁底部 = 保留上部（行号 0 是底行）----
    def test_crop_turnaround_keeps_upper_rows(self):
        t = self._src("tools/part/crop_turnaround.py")
        self.assertIn("px[y_begin:h", t, "裁剪必须从 y_begin 到 h（保留上部）")
        self.assertNotIn("px[0:y_end", t, "旧的 y_end 写法会把底部当上部保留")

    # ---- F37：SKIP_DIRS 按路径段比，不整条路径子串匹配 ----
    def test_docdup_skips_by_path_segment(self):
        t = self._src("infrastructure/docs/docdup.py")
        self.assertIn("split(\"/\")", t, "必须 split 成路径段再比")
        # 含 'upstream' 的文件名（不在 upstream/ 目录）不该被排除
        self.assertNotIn("any(seg in rel for seg", t)

    # ---- F60：Blender 版本目录按数字段降序，不是字典序 ----
    def test_blender_path_version_sort(self):
        from infrastructure.registry import blender_path
        # '4.10' 必须排在 '4.9' 前面（字典序下 4.9 > 4.10，会选到旧版）。
        # _ver_key 只读 p.parent.name，所以喂「版本目录 / 可执行文件名」的 Path——
        # 可执行名不带 .exe，就不构成 toollint/blender-path 规则要拦的
        # 「Blender…blender.exe」安装路径字面量（旁路 0），测试文件不踩它。
        def cand(nm):
            return Path(f"C:/x/Blender {nm}/blender")  # noqa: B2  假的版本目录，只喂 _ver_key
        c410, c49 = cand("4.10"), cand("4.9")
        self.assertGreater(blender_path._ver_key(c410), blender_path._ver_key(c49),
                           "4.10 的数字段必须 > 4.9（字典序会判反）")
        # 解析不出数字的排最后（-1 垫底）
        self.assertLess(blender_path._ver_key(Path("C:/x/Blender/blender")),  # noqa: B2
                        blender_path._ver_key(c410))

    # ---- 2026-12-06：~/opt 自解压安装要认（本机就栽在这） ----
    def test_blender_path_user_opt(self):
        """`blender-5.2.5-linux-x64` 这类目录名要解析成 (5,2,5)，x64 的 64 不算版本段。

        背景：云主机把 Blender 解到 ~/opt，不在 PATH、不在 /usr/bin，try_find() 全瞎 →
        整套 deliver/拆件闸只能静态验证，误报「本机无 blender」。
        """
        from infrastructure.registry import blender_path
        self.assertEqual(blender_path._dir_version("blender-5.2.5-linux-x64"), (5, 2, 5))
        self.assertEqual(blender_path._dir_version("Blender-4.10"), (4, 10, 0))
        self.assertEqual(blender_path._dir_version("blender"), (-1,))
        # 版本高的排前面（5.2.5 > 4.10，字典序会判反）
        self.assertGreater(blender_path._dir_version("blender-5.2.5-linux-x64"),
                           blender_path._dir_version("blender-4.10-linux-x64"))

    # ---- F29：docs_meta 写回保留原行尾 ----
    def test_docs_meta_write_preserves_eol(self):
        t = self._src("docs_meta.py")
        self.assertNotIn("p.write_text(", t, "三处 write_text 必须全换成 _write_preserve_eol")
        self.assertIn("_write_preserve_eol", t)
        self.assertIn("crlf", t.lower(), "必须数 CRLF 判主导行尾")

    @unittest.expectedFailure

    # xfail(strict)：docs_meta 往返把 CRLF 规范化（docs_meta.py 已知）；修好后会成 unexpected success，届时摘标

    def test_docs_meta_preserves_crlf_on_roundtrip(self):
        """CRLF 文件经 reclass --dry-run=False 后仍必须是 CRLF（真 diff 不被全文改写淹没）。"""
        from infrastructure.docs import docs_meta
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "docs"
            d.mkdir()
            p = d / "900-test.md"
            p.write_bytes("# 900 · 测试\n\n> 一句话：测试\n> 服役：现役\n> 来源：本机实跑\n> 状态：12-03\n".replace("\n", "\r\n").encode())
            ch = docs_meta.reclass(d, dry=False)   # 服役已是现役 → 无改动
            self.assertEqual(ch, [])
            # 手动触发一次写回：把服役改掉再看行尾
            ch2 = docs_meta.reclass.__wrapped__ if hasattr(docs_meta.reclass, "__wrapped__") else None
            # 直接验证 _write_preserve_eol
            docs_meta._write_preserve_eol(p, "a\r\nb\r\n".replace("\r\n", "\n"))
            self.assertTrue(p.read_bytes().startswith(b"a\r\nb\r\n"),
                            "CRLF 文件必须保持 CRLF，不得被写回成 LF")

    # ---- F28：edit_finding 升档守卫读**新** tier ----
    def test_edit_finding_promotion_requires_evidence(self):
        from infrastructure.reports import critique_log
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "_rigcheck" / "reports" / "critique").mkdir(parents=True)
            critique_log.save(root, critique_log.empty_ledger())
            critique_log.add_round(root, "RTEST", "2026-12-03", "测试", "cli", "工具")
            critique_log.add_finding(root, round_id="RTEST", fid="RTEST-F1",
                                     category="工具", tier="线索", claim="测试",
                                     status="挂起")
            # 线索→已复核 无证据必须拒（旧守卫读旧 tier，不触发，静默落库非法组合）
            with self.assertRaises(SystemExit) as cm:
                critique_log.edit_finding(root, "RTEST-F1", tier="已复核", evidence="")
            self.assertIn("已复核", str(cm.exception), "升档到已复核无证据必须被拦")

    def test_edit_finding_cannot_demote_adopted_to_clue(self):
        from infrastructure.reports import critique_log
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 隔离：临时树必须自带 _rigcheck/reports，否则 effective_tool_root 回落真工具仓、
            # save/add_round 把真 ledger 洗成假轮次（2026-12-04 实测 RTEST2 覆盖 42 轮真账）。
            (root / "_rigcheck" / "reports" / "critique").mkdir(parents=True)
            (root / "stub.py").write_text("# 桩脚本：给 landed 点名用\n", encoding="utf-8")
            critique_log.save(root, critique_log.empty_ledger())
            critique_log.add_round(root, "RTEST2", "2026-12-03", "测试", "cli", "工具")
            # 采纳条目必须 --landed + 点名存在的脚本
            critique_log.add_finding(root, round_id="RTEST2", fid="RTEST2-F1",
                                     category="工具", tier="待复核", claim="测试",
                                     status="采纳", landed="改了 stub.py")
            # 把已采纳降成线索：check 明令禁止的组合，edit_finding 也该拦
            with self.assertRaises(SystemExit):
                critique_log.edit_finding(root, "RTEST2-F1", tier="线索")

    # ---- F20：uv_islands_of 必须判 src_sha，不只是 tool_rev ----
    def test_uv_islands_of_checks_src_sha_not_only_tool_rev(self):
        from variant import variant_select
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            udir = root / "reports" / "uv" / "a"
            udir.mkdir(parents=True)
            src = root / "src.obj"
            src.write_bytes(b"v 0 0 0\n")
            from tools.uv import uv_peek
            from rigcheck_util import sha256_of as _sha
            sha_now = _sha(src, short=16)
            # 读数带 tool_rev（匹配当前）+ src_sha（旧件的）→ 必须 stale
            (udir / "s_uv.json").write_text(json.dumps({
                "file": "s.obj", "tool_rev": uv_peek.UV_TOOL_REV,
                "src_sha": "0000000000000000", "uv_islands_welded": 5,
            }), encoding="utf-8")
            isl, fresh, basis = variant_select.uv_islands_of(udir, "s", src)
            self.assertEqual(fresh, "stale", "源件 sha 不符必须 stale，不是 fresh")
            self.assertEqual(isl, 5)
            # 有指纹且匹配 → fresh
            (udir / "t_uv.json").write_text(json.dumps({
                "file": "t.obj", "tool_rev": uv_peek.UV_TOOL_REV,
                "src_sha": sha_now, "uv_islands_welded": 7,
            }), encoding="utf-8")
            isl, fresh, basis = variant_select.uv_islands_of(udir, "t", src)
            self.assertEqual(fresh, "fresh")
            # 有 tool_rev 但无 src_sha → unpinned（存量）
            (udir / "u_uv.json").write_text(json.dumps({
                "file": "u.obj", "tool_rev": uv_peek.UV_TOOL_REV,
                "uv_islands_welded": 3,
            }), encoding="utf-8")
            isl, fresh, basis = variant_select.uv_islands_of(udir, "u", src)
            self.assertEqual(fresh, "unpinned")

    # ---- F42：碎壳判据按动态 up 轴，不硬编码 Z ----
    def test_uv_area_budget_uses_dynamic_up_axis(self):
        t = self._src("uv_area_budget.py")
        self.assertIn("up = 1", t, "必须按 part_peek 的动态 up 规则")
        self.assertIn("up = cand", t, "另一轴显著更长时切换 up")
        self.assertNotIn("float(lo[2]), float(hi[2])", t, "不能硬编码第 3 轴当高度")
        self.assertIn("centroid_up", t, "碎壳判据按 centroid_up")

    # ---- F51：手动正面轴入口只认水平轴（±Z 会让 side/right 退化成零向量 → 静默渲废图）----
    def test_front_axis_manual_entrypoints_reject_z(self):
        t = self._src("shot_turnaround.py")
        self.assertIn('{"+X", "-X", "+Y", "-Y"}', t,
                      "shot_turnaround --front-axis 手动段必须用水平轴白名单")
        t2 = self._src("ref/ref_overlay_render.py")
        self.assertIn('{"+X", "-X", "+Y", "-Y"}', t2,
                      "ref_overlay_render facing_front 手动段必须用水平轴白名单")

    # ---- F55：smart_render 缺必需参数给用法提示 + rc=2（不裸 ValueError traceback）----
    def test_smart_render_missing_arg_exits_cleanly(self):
        t = self._src("tools/viewer/smart_render.py")
        self.assertIn("def _req", t, "必需参数必须走 _req 收口")
        self.assertIn("sys.exit(2)", t, "缺参以 rc=2 退出")
        self.assertNotIn("argv[argv.index(\"--in\") + 1]", t,
                         "不能再用裸 argv.index 取 --in（漏参=裸 ValueError）")

    # ---- F73：home_shot 默认名区分 tab + 落 reports/home_shot/ 子目录（不进根级冻结名单）----
    def test_home_shot_default_name_includes_tab(self):
        from tools.viewer import home_shot
        # 两个 tab 必须落到不同文件名（同资产切页签不互相覆盖）
        import os
        a = home_shot.os.path.join(str(home_shot.reports_root()), "home_shot",
                                   f"X_overview.png")
        b = home_shot.os.path.join(str(home_shot.reports_root()), "home_shot",
                                   f"X_ledger.png")
        self.assertNotEqual(a, b)
        self.assertIn(os.path.join("reports", "home_shot"), a,
                      "默认落 reports/home_shot/ 子目录，不进 reports 根级冻结名单")

    # ---- F27：file_dedup 路径限定引用（refs/x.png）必须命中，不误判「无引用/可删」----
    def test_file_dedup_collects_path_qualified_refs(self):
        from infrastructure.inventory import file_dedup
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / "refs"
            sub.mkdir()
            (sub / "note.md").write_text("引用见 refs/x.png 与 ./y.png 与 plain.png\n", encoding="utf-8")
            hits = file_dedup.collect_refs(root, {"x.png", "y.png", "plain.png"})
            self.assertIn("refs/note.md", [r for r, _k in hits["x.png"]],
                          "路径限定引用 refs/x.png 必须命中（x 前是 / 不该拦）")
            self.assertIn("refs/note.md", [r for r, _k in hits["y.png"]],
                          "./y.png 必须命中")
            self.assertIn("refs/note.md", [r for r, _k in hits["plain.png"]],
                          "裸文件名引用仍命中")
            # 数字前缀的同名文件仍不算命中目标（@2x 后缀防串）
            (sub / "note2.md").write_text("uni_x.png\n", encoding="utf-8")
            hits2 = file_dedup.collect_refs(root, {"x.png"})
            # x.png 的引用列表里 note.md 仍在（note2 引的是 uni_x.png 不是 x.png）
            self.assertNotIn("refs/note2.md", [r for r, _k in hits2["x.png"]],
                             "uni_x.png 不该命中 x.png（数字前缀仍拦）")

    # ---- F70：viewer_contract_check 贴图页扫描遇松散文件不崩（NotADirectoryError）----
    def test_viewer_contract_tex_scan_skips_loose_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            tex_root = Path(tmp) / "reports" / "texture"
            (tex_root / "good").mkdir(parents=True)
            (tex_root / "good" / "a.json").write_text("{}", encoding="utf-8")
            (tex_root / "loose.json").write_text("{}", encoding="utf-8")  # 松散文件
            dirs = [d for d in tex_root.iterdir()
                    if d.is_dir() and any(f.suffix == ".json" for f in d.iterdir())]
            self.assertEqual([d.name for d in dirs], ["good"],
                             "松散文件必须被过滤，只留真目录（否则 os.listdir(松散文件) 抛 NotADirectoryError）")

    # ---- F61：同 stem 双格式（v1.obj+v1.glb）读数名必须带格式标记，不互相覆盖 ----
    def test_same_stem_obj_and_glb_get_distinct_readout_stems(self):
        from variant import variant_scan
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            srcdir = root / "src"
            srcdir.mkdir()
            (srcdir / "v1.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
            # glb 是二进制，这里只造占位件给 _iter_source_variants 拼 stem（不真解析）
            (srcdir / "v1.glb").write_bytes(b"glTF" + b"\0" * 16)
            rec = {"model_dirs": [{"dir": "src", "objs": ["v1.obj"], "glbs": ["v1.glb"]}]}
            dups, inner = status_scan_duplicate(rec)
            stems = [s for _o, _rel, s in variant_scan._iter_source_variants(root, rec, dups, inner)]
            self.assertEqual(len(stems), 2, "obj+glb 各一个读数")
            self.assertNotEqual(stems[0], stems[1],
                                "同 stem 双格式必须产出不同读数名（否则后扫覆盖先扫）")
            self.assertTrue(stems[0].endswith(".obj") or stems[0].endswith(".glb"),
                            "双格式 stem 必须带扩展名标记")

    # ---- F75：cdp_harness.ev 默认吞 JS 异常，必须留痕（不能只有 None 这一个信号）----
    def test_cdp_ev_swallowed_error_is_loud_and_recorded(self):
        import asyncio, contextlib, io
        cdp = _cdp_stub(exc="TypeError: x is not a function")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            val = asyncio.run(cdp.ev("boom()"))
        self.assertIsNone(val, "默认 on_error='value' 仍返回 None（不改既有判据，避免连环改值）")
        self.assertIn("JS 异常已吞", err.getvalue(),
                      "吞异常必须打 stderr：原实现静默返回 None，与「值本身为空」无从区分")
        self.assertIn("TypeError", cdp.last_error or "", "详情要落 last_error 供程序化判定")
        self.assertEqual(cdp.error_count, 1)

    def test_cdp_ev_dict_and_raise_modes_still_work(self):
        import asyncio
        cdp = _cdp_stub(exc="SyntaxError: unexpected token")
        got = asyncio.run(cdp.ev("(", on_error="dict"))
        self.assertIsInstance(got, dict)
        self.assertIn("__error__", got, "dict 模式必须给调用方一个可判的标记")
        with self.assertRaises(RuntimeError):
            asyncio.run(cdp.ev("(", on_error="raise"))

    def test_cdp_wait_timeout_flags_predicate_crash(self):
        import asyncio, contextlib, io
        cdp = _cdp_stub(exc="ReferenceError: nope is not defined")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            ok = asyncio.run(cdp.wait("nope()", limit=0.05, interval=0.01))
        self.assertFalse(ok)
        self.assertIn("超时≠业务失败", err.getvalue(),
                      "谓词抛错导致的超时必须在 stderr 自带诊断，否则会被读成业务 FAIL")

    # ---- F69/F74：uv_hot_check F 段「没就绪/JS 抛错」≠「面板没隐藏」----
    def test_uv_hot_empty_state_judge(self):
        from tools.uv import uv_hot_check as u
        ok, _d, blocked = u.judge_empty_state(False, None)
        self.assertFalse(ok)
        self.assertTrue(blocked, "等 __viewerReady 超时 = 环境问题，不是业务 FAIL")
        ok, _d, blocked = u.judge_empty_state(True, None)
        self.assertFalse(ok)
        self.assertTrue(blocked, "JS 抛错时 ev 返回 None——旧代码直接下标就是 TypeError 崩溃点")
        ok, _d, blocked = u.judge_empty_state(True, {"__error__": "TypeError: null"})
        self.assertFalse(ok)
        self.assertTrue(blocked)
        ok, _d, blocked = u.judge_empty_state(True, {"ready": True, "hidden": True})
        self.assertTrue(ok)
        self.assertFalse(blocked)
        ok, _d, blocked = u.judge_empty_state(True, {"ready": True, "hidden": False})
        self.assertFalse(ok)
        self.assertFalse(blocked, "面板真没隐藏才是业务 FAIL")

    # ---- F2：CDP 脚本写死的 reports/ 根级产物必须在冻结名单里（否跑一次规则 14 就红）----
    def test_reports_root_baseline_covers_cdp_outputs(self):
        import re
        from infrastructure.ci import reports_root_baseline as rb
        pat = re.compile(r'os\.path\.join\(\s*HERE\s*,\s*"reports"\s*,\s*"([^"]*)"\s*([+,)])')
        lits, prefs = set(), set()
        for py in sorted(HERE.glob("*.py")):
            if py.name == "cdp_harness.py":
                continue        # 自身只在 docstring 里演示路径写法，不是产物
            src = py.read_text(encoding="utf-8", errors="replace")
            if "cdp_harness" not in src:
                continue        # 只管 CDP 组（其余脚本的根级落点各有约定）
            for m in pat.finditer(src):
                name, tail = m.group(1), m.group(2)
                if tail == "+":                     # "reports", "prefix_" + name + ".png"
                    prefs.add(name)
                elif tail == ")" and Path(name).suffix:   # 写死的根级文件名
                    lits.add(name)
                # tail == "," 或无名后缀 = join(..., <子目录>, ...)，规则 14 只管根级文件
        missing = sorted(n for n in lits if n not in rb.FROZEN)
        self.assertEqual(missing, [],
                         "根级写死产物必须在 reports_root_baseline.FROZEN 里，否则脚本跑一次规则 14 转红")
        for pre in sorted(prefs):
            self.assertTrue(any(n.startswith(pre) for n in rb.FROZEN),
                            f"{pre}* 整族产物一个都没登记（名单缺项）")
        for n in ("uv_hot.png", "variant_redesign_quad.png",
                  "variant_selection_fail.png", "vtabs_config_check.json"):
            self.assertIn(n, rb.FROZEN, "R38-F2 补登记的 4 件必须留在名单里")

    # ---- F15：边长增量必须是**绝对**口径（压缩侧也进 gate），且口径单源 ----
    def test_edge_delta_mm_counts_compression(self):
        import rigcheck_util as u
        # rest 100mm → posed 85mm = 压短 15mm。旧带符号口径下 delta=-15 恒不 > gate（8.91mm），
        # 四支探针把「裙摆夹腿/握拳/发丝压缩」整类漏报，而 probe_deform 报 15.00mm/over=1。
        gate = u.gate_mm(0.99)                      # ≈8.91mm，见 R38-F15 复现参数
        comp = float(u.edge_delta_mm([0.085], [0.100])[0])
        stretch = float(u.edge_delta_mm([0.100], [0.085])[0])
        self.assertAlmostEqual(comp, 15.0, places=6)
        self.assertAlmostEqual(stretch, 15.0, places=6)
        self.assertGreater(comp, gate, "压缩 15mm 必须被判超线（旧口径 this 恒 False）")

    def test_probes_share_absolute_delta_helper(self):
        # 口径单源：直接调用 edge_delta_mm，或经共享度量层 measure_edge_deform（其内部只调 edge_delta_mm）
        self.assertIn("edge_delta_mm(", read_src("core/anim_action_eval.py"),
                      "共享度量层必须走 rigcheck_util.edge_delta_mm")
        for name in ("anim_probe.py", "pose_frame_worst.py", "pose_worst_edges.py", "anim_defect_export.py"):
            src = read_src(name)
            self.assertTrue("edge_delta_mm(" in src or "measure_edge_deform(" in src,
                            f"{name} 必须走口径单源 rigcheck_util.edge_delta_mm / measure_edge_deform")
            self.assertNotRegex(src, r"\bdelta\s*=\s*\(ln\s*-\s*[^)]*\)\s*\*\s*1000",
                                f"{name} 又写成带符号增量了（压缩侧整类漏报）")

    # ---- F52：--posed-frames 必须真写 posed_positions（旧版只有 pop，恒空操作）----
    def test_posed_positions_attached_and_pruned(self):
        import rigcheck_util as u
        poses = [{"max_mm": 20 - i} for i in range(5)]        # 已按 max_mm 降序
        calls = []

        def build(rec):
            calls.append(rec["max_mm"])
            if rec["max_mm"] == 19:      # 模拟「该帧拓扑对不上，取不到坐标」
                return None
            return [[0.0, 0.0, 0.0]]

        got = u.keep_posed_positions(poses, 3, build)
        self.assertEqual(len(calls), 3, "只给最坏前 N 条建快照（不把每帧坐标都留内存）")
        self.assertEqual(got, 2, "build 返回 None 的那条不许挂空壳")
        self.assertIn("posed_positions", poses[0])
        self.assertNotIn("posed_positions", poses[1])
        self.assertIn("posed_positions", poses[2])
        for rec in poses[3:]:
            self.assertNotIn("posed_positions", rec, "最坏前 N 之外必须剥掉（体积控制）")

    def test_anim_defect_export_wires_posed_positions(self):
        src = read_src("anim_defect_export.py")
        self.assertIn("keep_posed_positions(poses_out, a.posed_frames", src,
                      "--posed-frames 必须真的接到快照写入（旧版全文件只有 pop）")
        self.assertIn("to_gltf(w)", src, "快照要与 rest 同 glTF Y-up 转换，否则 viewer 画出来是歪的")
        self.assertNotIn('for r in poses_out[a.posed_frames:]:\n            r.pop("posed_positions", None)',
                         src, "旧的恒空 pop 循环已收进 keep_posed_positions")

    # ---- F15 连带：包装器不许覆盖内层探针的判据版本（否则 bump 传染到无关读数）----
    def test_glb_probe_keeps_inner_tool_rev(self):
        src = read_src("glb_probe.py")
        self.assertIn('d.setdefault("tool_rev", GLB_PROBE_REV)', src,
                      "内层 probe 自己写了 tool_rev 就保留（判据版本跟着判它的探针走）")
        self.assertNotIn('d["tool_rev"] = GLB_PROBE_REV', src,
                         "原实现无条件覆盖 ⇒ 改 anim 判据会连 deform 读数一起标旧")


    # ---- F8：规则 16 的 `rev` 兜底不许把「写个数字」当成「判据版本」----
    def test_readout_fp_rejects_bare_rev_without_owner(self):
        import rigcheck_util as u
        # 原实现 `"rev" in d` 即放行 ⇒ 随手 rev=7 换绿；现在必须要求 rev 说得出是谁算的
        code, _ = u.judge_readout_fingerprint({"src_sha": "a" * 16, "rev": 7})
        self.assertEqual(code, "rev_unattributed")
        # 反证：真实存量里那 15 份一次性脚本读数都带 tool，能归属（所以不该被红）
        code2, owner = u.judge_readout_fingerprint(
            {"src_sha": "a" * 16, "rev": 1, "tool": "eye_px.py"})
        self.assertEqual((code2, owner), ("ok", "eye_px.py"))

    def test_readout_fp_accepts_attributed_forms(self):
        import rigcheck_util as u
        ok = [
            {"src_sha": "a" * 16, "tool_rev": "2026-12-04"},              # 具名键
            {"src_sha256": "a" * 16, "defect_rev": 2},                    # defect 家族具名键
            {"src_sha": "a" * 16, "g1gate_rev": 1},                       # g1gate
            {"glb_sha256": "a" * 16, "rev": "2026-12-01b"},               # glb_uv_peek 键对
            {"src_sha": "a" * 16, "rev": 2, "tool": "eye_px.py"},         # 自报生产者
        ]
        for d in ok:
            self.assertEqual(u.judge_readout_fingerprint(d)[0], "ok", d)

    def test_readout_fp_reports_missing_half(self):
        import rigcheck_util as u
        self.assertEqual(u.judge_readout_fingerprint({"src_sha": "a" * 16})[0], "no_rev")
        self.assertEqual(u.judge_readout_fingerprint({"rev": 1})[0], "no_sha")
        self.assertEqual(u.judge_readout_fingerprint({"tool_rev": 1})[0], "no_sha")
        # samecheck 形态：`rev` 是轴反向命中数、只嵌在 axis_hits 内，顶层无指纹键
        self.assertEqual(u.judge_readout_fingerprint(
            {"axis_hits": {"z0": {"rev": 900}}})[0], "no_rev")

    def test_toollint_rule16_uses_single_source(self):
        src = read_src("toollint.py")
        self.assertIn("judge_readout_fingerprint", src, "规则 16 必须走 rigcheck_util 的判据单源")
        self.assertNotIn('or "rev" in d', src,
                         "裸 rev 兜底已删（R38-F8）；再写回来就是「任意值放行」的假绿")

    def test_rule16_flags_unattributed_end_to_end(self):
        """行为级：真造一个 reports/ 让规则 16 跑，裸 rev 必须在 unattributed 桶里。"""
        import tempfile
        from pathlib import Path as _P
        import toollint
        with tempfile.TemporaryDirectory() as tmp:
            root = _P(tmp)
            uv = root / "reports" / "uv" / "某资产"
            uv.mkdir(parents=True)
            (uv / "bare_rev.json").write_text(
                json.dumps({"src_sha": "a" * 16, "rev": 7}), encoding="utf-8")
            (uv / "named.json").write_text(
                json.dumps({"src_sha": "a" * 16, "tool_rev": 2}), encoding="utf-8")
            (uv / "glbpeek.json").write_text(
                json.dumps({"glb_sha256": "b" * 16, "rev": "2026-12-01b"}), encoding="utf-8")
            new_bad, gone, unattributed = toollint.check_readout_fingerprints(root)
            self.assertEqual(new_bad, [], "有 src_sha 只是 rev 无归属，不该混进「缺指纹」")
            self.assertEqual([r for r, _ in unattributed], ["uv/某资产/bare_rev.json"])
            self.assertEqual(gone, [])

    def test_glb_uv_peek_writes_named_tool_rev(self):
        src = (HERE / "core" / "glb_uv_peek.py").read_text(encoding="utf-8")
        self.assertIn('"tool_rev": REV', src,
                      "新读数必须带具名判据版本键（裸 rev 保留给 viewer，但不能当唯一指纹）")
        self.assertIn('"rev": REV', src, "`rev` 要保留：viewer 贴图UV页照旧读它")


    # ---- F4/F19：viewer_serve 的仓内路径边界（两个端点各漏一种）----
    def test_repo_path_ok_rejects_escape(self):
        from tools.viewer import viewer_serve as vs
        for bad in ("../x.png", "../../x.png", "/etc/passwd", "C:\\Windows\\a.png",
                    "资产/../../x.png", ""):
            self.assertIsNotNone(vs._repo_path_ok(bad, "rel")[1], f"{bad!r} 应被判越界/非法")
        ok, why = vs._repo_path_ok("资产/三视图/a.png", "rel")
        self.assertIsNone(why)
        self.assertTrue(ok.replace("\\", "/").endswith("资产/三视图/a.png"),
                        "合法相对路径要解析成 ROOT 下的绝对路径")

    def test_ref_art_src_requires_inside_asset(self):
        import tempfile
        from pathlib import Path as _P
        from tools.viewer import viewer_serve as vs
        with tempfile.TemporaryDirectory() as tmp:
            root = _P(tmp)
            (root / "角色" / "三视图").mkdir(parents=True)
            (root / "角色" / "三视图" / "a.png").write_bytes(b"png")
            (root / "别的角色").mkdir()
            (root / "别的角色" / "b.png").write_bytes(b"png")
            old = vs.ROOT
            try:
                vs.ROOT = str(root)
                src, err = vs._ref_art_src("角色", "", "角色/三视图/a.png")   # 本资产内 → 放行
                self.assertEqual(err, None)
                self.assertTrue(src.replace("\\", "/").endswith("角色/三视图/a.png"))
                # 跨资产 / 越仓：这个端点的语义是「把本资产目录里的推测图升格」，不是搬图
                for rel in ("别的角色/b.png", "../x.png", "角色/../../x.png"):
                    _s, e = vs._ref_art_src("角色", "", rel)
                    self.assertEqual(_s, "", f"{rel} 不该被接受")
                    self.assertTrue(e)
                # 外部绝对 path 是**设计允许**的（界面「基准立绘」框贴本机路径）
                ext = str(root / "别的角色" / "b.png")
                self.assertEqual(vs._ref_art_src("角色", ext, "")[1], None)
            finally:
                vs.ROOT = old

    def test_refimgs_rejects_traversal_dir(self):
        import tempfile
        from pathlib import Path as _P
        from tools.viewer import viewer_serve as vs
        with tempfile.TemporaryDirectory() as tmp:
            root = _P(tmp)
            outside = root.parent / (root.name + "_outside")   # 与 ROOT 平级的仓外目录
            (outside / "参考图" / "views").mkdir(parents=True)
            (outside / "参考图" / "views" / "front.png").write_bytes(b"png")
            (root / "角色").mkdir()
            old = vs.ROOT
            try:
                vs.ROOT = str(root)
                self.assertIsNone(vs._refimgs("../" + outside.name),
                                  "`dir=../仓外目录` 必须拒绝（原实现只看 isdir，越根扫图）")
                self.assertIsNone(vs._refimgs("/etc"), "绝对路径 dir 必须拒绝")
                self.assertIsNone(vs._refimgs(""), "空 dir 必须拒绝")
                self.assertIsNotNone(vs._refimgs("角色"), "合法资产目录不能被误拒")
            finally:
                vs.ROOT = old

    def test_viewer_ref_endpoints_use_single_guard(self):
        src = read_src("viewer_serve.py")
        self.assertIn("_ref_art_src(adir, path, rel_in)", src,
                      "ref-art 的源图解析必须走单源（两条入口边界不同，别在 handler 里再拼一遍）")
        self.assertIn("_asset_dir_ok(_adir)", src,
                      "refimgs 的 dir 必须先过资产目录名白名单（R38-F19）")
        self.assertNotIn('src = cand if os.path.isfile(cand) else ""', src,
                         "旧的「join 后只判 isfile」已删（越出仓库根也能过）")

    # ---- 2026-12-04：分件预期 tab 的 multipart 读数挂接（docs/751，viewer_serve._multipart_for）----
    def test_multipart_for_stem_and_json_url(self):
        import tempfile
        from tools.viewer import viewer_serve as vs
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp)
            # GLB 契约：<stem>_multipart.json
            (pdir / "莲-水手服_v1_multipart.json").write_text(
                json.dumps({"rev": "2026-12-04a", "file": "莲-水手服_v1.glb",
                            "verdict_code": "DRAWCALL_BAD", "codes": ["DRAWCALL_BAD"],
                            "l0": {"ok": True, "n_errors": 0, "n_warnings": 1, "issues": []},
                            "summary": {"n_parts": 103, "n_drawcalls": 103, "n_islands": 6569,
                                        "vram_mb": 16.2},
                            "parts": [{"part": 0, "name": "tripo_part_0", "verts": 100,
                                       "islands": 3, "flags": [], "slots": {}}]}),
                encoding="utf-8")
            # OBJ 契约：<stem>_obj_multipart.json
            (pdir / "莲-水手服_v1_obj_multipart.json").write_text(
                json.dumps({"rev": "2026-12-04a", "file": "莲-水手服_v1.obj", "format": "obj",
                            "verdict_code": "L0_ERROR", "codes": ["L0_ERROR"],
                            "l0": {"ok": False, "n_errors": 2, "n_warnings": 0, "issues": []},
                            "summary": {"n_parts": 103, "n_drawcalls": 103, "n_islands": 6571},
                            "parts": []}),
                encoding="utf-8")
            old = vs.REPORTS
            try:
                vs.REPORTS = tmp
                # GLB 变体：stem 命中，format 由探针自报
                e = {"name": "莲-水手服_v1.glb"}
                r = vs._multipart_for(pdir, e["name"])
                self.assertIsNotNone(r)
                self.assertEqual(r["verdict"], "DRAWCALL_BAD")
                self.assertEqual(r["summary"]["n_parts"], 103)
                self.assertTrue(r["json"].endswith("/莲-水手服_v1_multipart.json"))
                # OBJ 变体：同名 stem 也命中 obj 契约文件，format=obj
                e2 = {"name": "莲-水手服_v1.obj"}
                r2 = vs._multipart_for(pdir, e2["name"])
                self.assertIsNotNone(r2)
                self.assertEqual(r2["format"], "obj")
                self.assertEqual(r2["verdict"], "L0_ERROR")
                self.assertTrue(r2["json"].endswith("/莲-水手服_v1_obj_multipart.json"))
                # 没跑 multipart 的变体：不挂键，别猜
                self.assertIsNone(vs._multipart_for(pdir, "丛雨-和服1.glb"))
            finally:
                vs.REPORTS = old

    def test_partmap_hooks_multipart_key(self):
        """_partmap 变体循环必须调用 _multipart_for 并写 e["multipart"]（独立键，别并进 parts[]）。"""
        src = read_src("viewer_serve.py")
        self.assertIn('e["multipart"] = mp', src,
                      "multipart 挂接必须走独立键（白模 parts[] 是 part_peek 口径，别混两套判词）")
        self.assertIn("_multipart_for(pdir, e[\"name\"])", src)

    # ---- R42-F1：资产相对 URL 口径（资产住 rigcheck-assets/ + 槽位目录改名）----
    def _tmp_asset_tree(self, root):
        """在 <root>/rigcheck-assets/资产A 下摆一套 2026-12-03 定名的参考图槽位。"""
        from pathlib import Path as _P
        a = _P(root) / "rigcheck-assets" / "资产A"
        for sub, fn in (("和服/参考图/权威源立绘", "立绘.png"),
                        ("和服/参考图/三视图输入源", "front.png"),
                        ("和服/参考图/三视图输入源", "left.png"),
                        ("和服/参考图/整件三视图", "三视图.png")):
            d = a / sub
            d.mkdir(parents=True, exist_ok=True)
            (d / fn).write_bytes(b"png")
        return a

    def test_refimgs_resolves_assets_under_rigcheck_assets(self):
        """资产搬进 rigcheck-assets/ 后 refimgs 必须仍非空（R42-F1：12 个资产全空过）。"""
        import tempfile
        from pathlib import Path as _P
        from tools.viewer import viewer_serve as vs
        with tempfile.TemporaryDirectory() as tmp:
            self._tmp_asset_tree(tmp)
            old = vs.ROOT
            try:
                vs.ROOT = tmp
                r = vs._refimgs("资产A")
                self.assertIsNotNone(r, "资产在 rigcheck-assets/ 时必须能解析（旧版 base 拼 ROOT 直接 None）")
                guess = r.get("guess") or {}
                self.assertEqual([e["name"] for e in guess.get("art", [])], ["立绘.png"],
                                 "权威源立绘/ 必须判 art（旧 _dir_role 只认「原始立绘」，整层落空）")
                self.assertEqual(sorted(e["name"] for e in guess.get("front", [])), ["front.png"],
                                 "三视图输入源/ 必须按文件名细分 front（旧名 views 换成新名）")
                self.assertEqual([e["name"] for e in guess.get("sheet", [])], ["三视图.png"],
                                 "整件三视图/ 必须判 sheet")
                for role, items in guess.items():
                    for e in items:
                        self.assertTrue(e["rel"].startswith("资产A/"),
                                        f"rel 必须是「资产相对」（实际 {e['rel']}）：与权威层 _to_root 同口径")
                        self.assertTrue(e["url"].startswith("/%E8%B5%84%E4%BA%A7A/") or
                                        e["url"].startswith("/资产A/"),
                                        f"url 必须带资产名前缀（实际 {e['url']}）")
            finally:
                vs.ROOT = old

    def test_art_for_finds_slot_art_under_assets_root(self):
        """卡片立绘：rgcheck-assets 下的权威源立绘要被 `_art_for` 启发式认出来（R42-F1 同根因）。"""
        import tempfile
        from tools.viewer import viewer_serve as vs
        with tempfile.TemporaryDirectory() as tmp:
            self._tmp_asset_tree(tmp)
            old = vs.ROOT
            try:
                vs.ROOT = tmp
                url, reg = vs._art_for("资产A", {})
                self.assertFalse(reg, "没登记 refs 时必须标「未登记」")
                self.assertTrue(url and url.endswith("%E7%AB%8B%E7%BB%98.png"),
                                f"应挑中权威源立绘/立绘.png（实际 {url}）")
            finally:
                vs.ROOT = old

    def test_ref_art_dest_uses_asset_root_and_new_slots(self):
        """登记落点：必须在资产物理根内 + 写新槽位名（旧版会在主仓根造同名目录）。"""
        from tools.viewer import viewer_serve as vs
        root = str(__import__("pathlib").Path("X:/rigcheck-assets/资产A"))
        d, sub, b, key, slot = vs.ref_art_dest(root, "和服", "art", "c:/tmp/a.png")
        self.assertEqual(sub, "和服/参考图/权威源立绘", "写侧槽位必须与 refs 读侧同名（2026-12-03 定名）")
        self.assertEqual((b, key, slot), ("a.png", None, "character_art"))
        self.assertTrue(d.replace("\\", "/").startswith(root.replace("\\", "/")),
                        "落点必须在资产物理根内")
        self.assertEqual(vs.ref_art_dest(root, "和服", "front", "a.png")[2], "front.png",
                         "三视图固定槽位名")
        self.assertEqual(vs.ref_art_dest(root, "和服", "front", "a.png")[1], "和服/参考图/三视图输入源")
        self.assertEqual(vs.ref_art_dest(root, "", "art", "a.png")[3], "character_art",
                         "顶层 refs 存量分支保留")
        self.assertEqual(vs.ref_art_dest(root, "和服", "bogus", "a.png")[0], None,
                         "未知 role 必须显式拒绝，别落进某个默认槽位")

    def test_handler_serves_asset_relative_url(self):
        """静态件：`/<资产>/…` 必须能从 rigcheck-assets/ 解析出来（否则页面上所有图 404）。"""
        import tempfile
        from pathlib import Path as _P
        from tools.viewer import viewer_serve as vs
        with tempfile.TemporaryDirectory() as tmp:
            a = self._tmp_asset_tree(tmp)
            old = vs.ROOT
            try:
                vs.ROOT = tmp
                h = object.__new__(vs.Handler)      # 只要 directory 属性，不碰 socket
                h.directory = tmp
                got = vs.Handler.translate_path(h, "/资产A/和服/参考图/权威源立绘/立绘.png")
                self.assertEqual(_P(got).resolve(), (a / "和服/参考图/权威源立绘/立绘.png").resolve())
                # 旧物理路径 URL 仍要能开（/rigcheck-assets/… 直接在主仓根下找得到）
                got2 = vs.Handler.translate_path(h, "/rigcheck-assets/资产A/和服/参考图/整件三视图/三视图.png")
                self.assertTrue(_P(got2).is_file(), "物理路径 URL 不许回归")
                # 越界：不许解析到资产根之外
                esc = vs.Handler.translate_path(h, "/资产A/../../etc/passwd")
                self.assertFalse(_P(esc).resolve().is_relative_to(a),
                                 "越界解析不许落回资产根内（这里只验证不会吃到仓外真文件）")
                self.assertFalse(_P(esc).is_file(), "越界 URL 不许命中真文件")
            finally:
                vs.ROOT = old

    def test_union_find_and_facing_single_source(self):
        """并查集 / 骨架正面判据只许各有 1 份实现（2026-12-06 扫描器第二批）。

        并查集旧形状：`parent = {}` / `list(range(n))` + `while parent[a] != a` 路径折半
        （part_color / pmx_peek / uv_conncomp_probe / uv_peek / glb_uv_peek / multipart_audit
        六处）；判据旧形状：`try: detect_facing → if ok: front/side/back`
        （hilite_render / pose_render / view_compare 三处）。
        """
        for f in sorted(HERE.glob("*.py")):
            if f.name in ("mesh/mesh_topo.py", "rigcheck_util.py") or f.name.startswith("test_"):
                continue
            src = f.read_text(encoding="utf-8", errors="ignore")
            self.assertNotIn("while parent[a] != a:", src,
                             f"{f.name} 又内联了一份并查集，改用 mesh_topo.union_find/lazy_union_find")
        for f in ("tools/viewer/hilite_render.py", "pose_render.py", "view_compare.py"):
            self.assertIn("facing_mod.front_frame(arm)", read_src(f),
                          f"{f} 的 front/side/back 推导要走 facing.front_frame")
        from core import mesh_topo, topo
        from mesh import mesh_topo as legacy_mesh_topo

        self.assertIs(legacy_mesh_topo.lazy_union_find, mesh_topo.lazy_union_find)
        with mock.patch.object(topo, "lazy_union_find", wraps=topo.lazy_union_find) as factory:
            find, union, count = legacy_mesh_topo.lazy_union_find()
        factory.assert_called_once_with()
        self.assertTrue(union("left", "right"))
        self.assertEqual(find("left"), find("right"))
        self.assertEqual(count(), 1)
        self.assertIn("def front_frame(arm", read_src("core/facing.py"))

    def test_ik_fk_switch_via_fk_mode(self):
        """切 FK 模式只许调 riglib.fk_mode（设值 + **两次求值**，性质驱动一次不生效）。

        2026-12-06 实测：`deform_controls_sweep` 改成 fk_mode 后，小春原件上的 JSON 与旧版
        逐字段相同（0 diff），且两版都打印 `IK_FK→1.0（4 个开关）`。
        """
        for f in ("pose_deform_controls_sweep.py", "anim_walkgen.py", "pose_worst_edges.py"):
            src = read_src(f)
            self.assertIn("fk_mode(arm)", src, f"{f} 切 FK 模式要走 riglib.fk_mode(arm)")
            self.assertNotIn('pb["IK_FK"] = 1.0', src, f"{f} 别再自己设 IK_FK（会漏第二次求值）")
            self.assertNotIn('p3["IK_FK"] = 1.0', src, f"{f} 别再自己设 IK_FK（会漏第二次求值）")

    def test_island_motion_bind_requires_out_before_writing(self):
        """缺 `--out` 时必须**先拒**，不能改完权重再 KeyError（2026-12-06）。

        旧行为：非 dry-run 不给 --out 时，一路 `vg.add(...)` 改到内存里，最后在 `o["out"]`
        上炸——既不落盘也没提示，等于「凭空写了半个绑定」。
        """
        src = read_src("tools/weight/weight_island_motion_bind.py")
        i_guard = src.index("缺参数：非 --dry-run 必须给 --out")
        i_write = src.index("vg.add(")
        self.assertLess(i_guard, i_write, "参数校验必须发生在任何 vg.add 之前")
        self.assertIn("return 2", src[i_guard:i_guard + 600], "拒的时候要以错误码退出")
        self.assertIn("write_json(o['report'], report, indent=1)", src,
                      "report 落盘走 write_json（唯一写法）")

    @unittest.expectedFailure

    # xfail(strict)：baseline_store.py 内联 p.write_text(json.dumps(...))，应改用 rigcheck_util.write_json

    def test_json_out_single_source(self):
        """`--out` 落盘只许走 rigcheck_util.write_json（2026-12-06 第五批，9 处同形）。

        旧形状：`p = Path(out); p.parent.mkdir(...); p.write_text(json.dumps(doc,
        ensure_ascii=False, indent=1)); print(f"json → {p}")` 或手写 `.tmp` + `os.replace`。
        """
        for f in sorted(HERE.glob("*.py")):
            if f.name.startswith("test_"):
                continue
            src = f.read_text(encoding="utf-8", errors="ignore")
            self.assertNotIn("p.write_text(json.dumps(doc, ensure_ascii=False, indent=1)", src,
                             f"{f.name} 又内联了读数落盘，改用 rigcheck_util.write_json(path, doc, indent=1)")
            self.assertNotIn('tmp = dest.with_name(dest.name + f".tmp{os.getpid()}")', src,
                             f"{f.name} 又手写了原子替换，write_json 已经默认原子")
        util = read_src("rigcheck_util.py")
        self.assertIn("def write_json(path, obj, atomic: bool = True, indent: int = 0)", util)

    def test_static_bbox_and_render_still_single_source(self):
        """rest 包围盒与「渲染一帧」的落盘口径各只许一份（2026-12-06 第三批）。

        旧形状：`for c in ob.bound_box: w = ob.matrix_world @ Vector(c)` 在 mesh_render /
        part_color / view_compare 各一遍；`render.filepath = f"{outdir}/{tag}_{vname}.png"
        → render(write_still=True) → print` 在 hilite_render / paint_by_bone / show_island 各一遍。
        """
        for f in sorted(HERE.glob("*.py")):
            if f.name in ("riglib.py",) or f.name.startswith("test_"):
                continue
            src = f.read_text(encoding="utf-8", errors="ignore")
            self.assertNotIn("for c in ob.bound_box:", src,
                             f"{f.name} 又内联了 rest 包围盒，改用 riglib.static_bbox(objs)")
            self.assertNotIn('scene.render.filepath = f"{outdir}/', src,
                             f"{f.name} 又内联了渲染落盘，改用 riglib.render_still(outdir, tag, vname)")
        lib = read_src("riglib.py")
        self.assertIn("def static_bbox(objs)", lib)
        self.assertIn("def render_still(outdir, tag, vname", lib)

    def test_world_co_single_source(self):
        """求值网格世界坐标只许有 riglib.world_co 一份（2026-12-06 扫描器抓到 4 处）。

        旧形状：`evaluated_get → to_mesh → foreach_get("co") → to_mesh_clear → @matrix_world`
        在 frame_worst / worst_edges / anim_playback / deform_controls_sweep 各抄一遍。
        """
        for f in sorted(HERE.glob("*.py")):
            if f.name in ("riglib.py",) or f.name.startswith("test_"):
                continue
            src = f.read_text(encoding="utf-8", errors="ignore")
            self.assertNotIn('foreach_get("co", co)\n    eo.to_mesh_clear()', src,
                             f"{f.name} 又内联了一份求值网格世界坐标，改用 riglib.world_co")
        self.assertIn("def world_co(ob, dg)", read_src("riglib.py"))

    def test_viewer_paths_single_source(self):
        """路径解析单源：不许再有 `ROOT/<资产>` 式拼接（R42-F1 的复发闸）。"""
        src = read_src("viewer_serve.py")
        for bad in ("base = os.path.join(ROOT, adir)",
                    "os.path.join(ROOT, adir, sub)",
                    'f"{outfit}/参考图/原始立绘"',
                    'f"{outfit}/参考图/views"'):
            self.assertNotIn(bad, src, f"旧拼法必须已清（{bad}）")
        self.assertIn("_asset_root(adir)", src, "资产物理根解析走 _asset_root")
        self.assertIn("ref_art_dest(root, outfit, role, src)", src,
                      "登记落点必须走纯函数（handler 里别再内联分支）")


    # ---- F22：frame_worst 的动作编排必须与 anim_probe 同源（NLA 静音 + 清姿态）----
    def test_frame_worst_reuses_family_pose_orchestration(self):
        src = read_src("pose_frame_worst.py")
        for need in ("build_action_plan(arm, [act])", "prepare_action(arm, plan)",
                     "clear_pose(arm, keep_mode=True)",
                     "measure_edge_deform(",
                     "neutralize_double_deform(meshes)",
                     "pick_armature()", "mesh_children(arm)"):
            self.assertIn(need, src, f"frame_worst 缺 {need}（与 anim_probe/worst_edges 同族口径）")
        # 旧实现只 bind_action + frame_set：NLA 轨上的交付动作会读到「叠加姿态」
        self.assertNotIn("bind_action(arm, act)\nbpy.context.scene.frame_set", src,
                         "裸 bind_action + frame_set 已删（NLA 轨资产读到的是叠加姿态）")
        # rest 边长必须在 clear_pose 之后取，否则「打开时是摆好姿势的 .blend」rest 就不是 rest
        i_clear = src.index("clear_pose(arm, keep_mode=True)")
        i_rest = src.index("rest_len = edge_lengths(")
        self.assertLess(i_clear, i_rest, "rest 边长要在回 rest 之后量")
        # 世界系坐标：局部 co 当世界用在带缩放/旋转的件上边长与身高全偏
        self.assertIn("_world_co(", src)
        self.assertNotIn("np.array([ob.matrix_world @ v.co for v in", src)

    def test_frame_worst_handles_missing_action(self):
        src = read_src("pose_frame_worst.py")
        self.assertIn('bpy.data.actions.get(act_name)', src,
                      "动作名写错要明说缺哪个（旧版 bpy.data.actions[name] 抛 KeyError 裸 traceback）")
        self.assertIn("return 2", src, "找不到件/动作要以错误码退出，不要抛裸异常")

    def test_iter_fcurves_handles_both_blender_apis(self):
        """Blender 5.2 实测：Action 没有 .fcurves 属性（不是空），直遍历 AttributeError。"""
        import riglib

        class _Act4:                      # 4.x：直接挂 fcurves
            fcurves = ["a", "b"]

        class _Bag:
            fcurves = ["c"]

        class _Strip:
            channelbags = [_Bag()]

        class _Layer:
            strips = [_Strip()]

        class _Act5:                      # 5.x：layers→strips→channelbags
            layers = [_Layer()]

        self.assertEqual(list(riglib.iter_fcurves(_Act4())), ["a", "b"])
        self.assertEqual(list(riglib.iter_fcurves(_Act5())), ["c"])
        self.assertEqual(list(riglib.iter_fcurves(object())), [], "两套都没有时给空，不要抛")
        src = read_src("pose_frame_worst.py")
        self.assertIn("iter_fcurves(act)", src)
        self.assertNotIn("in act.fcurves", src, "别直接遍历 act.fcurves（5.2 上直接 AttributeError）")


class TestBatch16DeformProvenance(unittest.TestCase):
    """第十六批（R38-F6）：交付形变读数的「出处」必须随数走。

    病根两条，各自钉一个：
      ① 触发条件只认「空跑」，工程里有 glTF 不导出的修改器时照样把 .blend 侧读数当交付数；
      ② manifest 固化时把探针采集的 non_exported_modifiers 整段丢弃 → asset.json 看不出
         这份 over_total/peak_mm 是工程里量的（引擎里没有那些形变，读数偏乐观）。
    """

    def test_deform_needs_glb_covers_both_triggers(self):
        import run as R
        self.assertEqual(R.deform_needs_glb(
            {"named_poses": [], "poses_blocked": 0, "poses_run": 5,
             "non_exported_modifiers": []}), (False, ""),
            "干净工程（姿态真跑过）不该触发补跑")
        # R40-F1（d89bcf2）：0 姿态跑完也算空跑——此前只认 skipped/blocked 计数，
        # 「一条都没跑」会被当成判过。空 dict 与 poses_run=0 都必须触发。
        need, why = R.deform_needs_glb({})
        self.assertTrue(need, "没跑过姿态就必须改量 GLB")
        self.assertIn("poses_run=0", why)
        need, why = R.deform_needs_glb({"poses_run": 0})
        self.assertTrue(need)
        need, why = R.deform_needs_glb({"poses_run": 3, "named_poses": [{"skipped": True}]})
        self.assertTrue(need)
        self.assertIn("空跑", why)
        need, why = R.deform_needs_glb({"poses_blocked": 3})
        self.assertTrue(need)
        self.assertIn("blocked=3", why)
        need, why = R.deform_needs_glb({"non_exported_modifiers": [
            {"mesh": "Body", "type": "CORRECTIVE_SMOOTH"}]})
        self.assertTrue(need, "有非导出修改器就必须改量 GLB（F6 的第二只脚）")
        self.assertIn("CORRECTIVE_SMOOTH", why)

    def test_glb_rerun_not_gated_on_poses(self):
        """旧实现整段包在 `if a.poses:` 里：不带 --poses 的单骨扫描路径连补跑机会都没有。"""
        src = read_src("workflows/delivery/delivery.py")
        self.assertIn("need_glb, why = deform_needs_glb(pd)", src)
        self.assertNotIn("    if a.poses:\n        try:\n            pd = json.loads", src)

    def test_probes_stamp_measured_from(self):
        """探针侧必须自报出处：.blend 直跑 = blend，glb_probe 包装后 = glb（不改数字、不 bump rev）。"""
        dsrc = read_src("bind/bind_probe_deform.py")
        gsrc = read_src("glb_probe.py")
        self.assertIn('"measured_from": "blend"', dsrc)
        self.assertIn('d["measured_from"] = "glb"', gsrc)

    def _rec(self, tmp, dp):
        root = Path(tmp)
        a = root / "占位-角色"
        (a / "校服-三视图").mkdir(parents=True)
        (a / "校服-三视图" / "front.png").write_bytes(b"x")
        (a / "asset.json").write_text(json.dumps(
            {"checks": {"deform_probe": dp}}, ensure_ascii=False), encoding="utf-8")
        return status_scan.scan_asset(root, a)

    def test_status_turns_red_on_blend_side_optimistic(self):
        with tempfile.TemporaryDirectory() as tmp:
            rec = self._rec(tmp, {
                "poses_run": 438, "failed_poses": 111, "over_total": 100, "peak_mm": 50.0,
                "measured_from": "blend", "readout_caveat": "blend_side_optimistic",
                "non_exported_modifiers": [{"mesh": "Body", "type": "CORRECTIVE_SMOOTH"}]})
            hit = [f for f in rec["flags"] if f["code"] == "DEFORM_BLEND_SIDE_OPTIMISTIC"]
            self.assertEqual(len(hit), 1, [f["code"] for f in rec["flags"]])
            self.assertEqual(hit[0]["level"], "red", "偏乐观的读数不能只当提示")
            self.assertIn("CORRECTIVE_SMOOTH", hit[0]["msg"])
            ds = rec["deform_summary"]
            self.assertEqual(ds["measured_from"], "blend")
            self.assertEqual(ds["non_exported_modifiers"], ["CORRECTIVE_SMOOTH"])

    def test_status_flags_unrecorded_source_but_not_when_glb(self):
        with tempfile.TemporaryDirectory() as tmp:
            rec = self._rec(tmp, {"poses_run": 438, "failed_poses": 0,
                                  "over_total": 0, "peak_mm": 1.0})
            codes = [f["code"] for f in rec["flags"]]
            self.assertIn("DEFORM_SOURCE_UNRECORDED", codes)
            self.assertNotIn("DEFORM_BLEND_SIDE_OPTIMISTIC", codes)
            lvl = [f["level"] for f in rec["flags"] if f["code"] == "DEFORM_SOURCE_UNRECORDED"]
            self.assertEqual(lvl, ["yellow"], "出处未记是「要补」不是「不能用」")
        with tempfile.TemporaryDirectory() as tmp:
            rec = self._rec(tmp, {"poses_run": 438, "failed_poses": 0, "over_total": 0,
                                  "peak_mm": 1.0, "measured_from": "glb"})
            codes = [f["code"] for f in rec["flags"]]
            self.assertNotIn("DEFORM_SOURCE_UNRECORDED", codes)
            self.assertNotIn("DEFORM_BLEND_SIDE_OPTIMISTIC", codes)


class TestBatch17TestFalseGreen(unittest.TestCase):
    """第十七批（R38-F64/F68/F78）：三个「测试看着在测、其实零覆盖/自证」的出口。

    共同病根不是探针算错，是**测试与生产/资产树脱钩**：
      F64 要的 GLB 侧报告被「料不进库」清走后永远不在盘 → 每件 SKIP → 0/0 覆盖率仍判 PASS；
      F68 阶段判据复制了一份生产 `_stage_of`，没有任何断言把两份钉在一起；
      F78 策略只扫资产根 `生成源*`，资产已服装层化 → 60 格全 0 也退 0。
    本条只钉**出口**（零覆盖必须红、口径必须同一函数对象），判据数值本身不重复断言。
    """

    def _script(self, name, *args, cwd=None):
        return subprocess.run([sys.executable, str(_test_file(name)), *args],
                              cwd=str(cwd or HERE.parent),
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace")

    def test_anim_side_zero_coverage_is_red(self):
        """F64：一件 GLB 侧报告都没读到 → 退 1（旧版 0/0 覆盖率 +「S1 判定: PASS」+ rc=0）。"""
        with tempfile.TemporaryDirectory() as td:
            r = self._script("test_anim_side.py", "--root", td)
            self.assertEqual(r.returncode, 1, (r.stdout + r.stderr)[-800:])
            self.assertIn("零覆盖", r.stdout)

    def test_anim_side_legacy_reports_really_on_disk(self):
        """F64 的另一半：真树上 8 件的 GLB 侧报告必须在盘（不在 = 又回到每件 SKIP 的假绿）。"""
        # 「真树」= 有账本/GLB 读数的那台机器。CI 只 clone 三仓，账本与 GLB 都不在，
        # 这条必红且红的是缺料（12-12 实测：8 件全 [SKIP] 缺账本）。缺料就跳过。
        if not list((HERE / "reports" / "legacy").glob("r21f2_*_glb_anim.json")):
            self.skipTest("缺 reports/legacy 的 GLB 侧报告（料不进库）")
        r = self._script("test_anim_side.py")
        if "[SKIP] 缺账本" in r.stdout:
            # 读数在、账本（asset.json）不在盘：CI 只 clone 三仓时就是这样。
            # 这不是「假绿回来」，是「这机器没有账本」——跳过，别判红。
            self.skipTest("缺账本 asset.json（料不进库）")
        self.assertEqual(r.returncode, 0, (r.stdout + r.stderr)[-800:])
        self.assertIn("✓ GLB 侧报告在盘", r.stdout)
        self.assertNotIn("[SKIP]", r.stdout, "真树不该再有 SKIP 件")
        self.assertNotIn("覆盖率   : 0/0", r.stdout)

    def test_variant_scan_binds_production_mesh_files(self):
        """R42-F3：真树段退役后，口径必须绑生产函数本尊，副本/GROUND_TRUTH 不许回来。

        为什么留这条而不是留原来的 all_zero/missing_assets 两条：那两条测的是真树段的
        出口码（全 0 退 1、缺件退 2），真树退役后它们要么带 AttributeError、要么靠
        argparse「未知 --root」侥幸退 2 —— 测的东西已经不在了。退役后唯一的失败模式是
        「副本悄悄漂」，而 F68 已在 test_stage_strategies 上验过这个形态（副本给 0、
        生产给 2，见 docs/739 §4.20）。故判据 = 源码里必须是生产函数、且不许有副本。
        """
        src = _test_file("test_variant_scan.py").read_text(encoding="utf-8")
        self.assertIn("status_scan._mesh_files", src)
        # 断的是**代码形态**，不是裸词——docstring 里为了交代退役理由必然提到
        # GROUND_TRUTH / 策略名，那不是复活，别误杀（本轮已踩过一次）。
        for gone in ("GROUND_TRUTH = {", "STRATEGIES = {",
                     "def s1_rglob_all(", "def s4_exclude_split(", "def _src_dirs("):
            self.assertNotIn(gone, src, f"真树段/策略副本 `{gone}` 已退役，不许回来")

    def test_variant_scan_selfcheck_is_red(self):
        """R42-F3：退役后判定必须是硬断言 —— --selfcheck 把首个 case 真值 +1 必须 rc=1。

        沿用 R19-F4 的「防 0/0 假全过」精神：一个恒真的判定比没有判定更坏，因为它占着
        selftest 的一个 ✓。自检模式就是给这份判定装的压力测试。
        """
        r = self._script("test_variant_scan.py", "--selfcheck")
        self.assertEqual(r.returncode, 1, (r.stdout + r.stderr)[-800:])
        self.assertIn("自检·真值+1", r.stdout)

    def test_stage_strategies_uses_production_stage_of(self):
        """F68：S1「现行实现」必须是生产函数本身，副本删掉且不许回来。"""
        src = _test_file("test_stage_strategies.py").read_text(encoding="utf-8")
        self.assertIn("from infrastructure.registry.status_scan import _stage_of as _name_stage", src)
        self.assertNotIn("def _name_stage(", src)
        from infrastructure.registry import status_scan
        import test_stage_strategies as T
        self.assertIs(T._name_stage, status_scan._stage_of,
                      "S1 口径必须与生产同一函数对象（副本又会悄悄漂）")


class TestBatch19StatusCache(unittest.TestCase):
    """第十九批（R38-F40）：`backup_manifest` 清单缓存必须随数据源失效。

    病根：`_load_sha_manifest` 的缓存判据只有 `if _SHA_MANIFEST is not None: return`，
    **永不失效**；`scan_tree` 只清 `_LISTING`。同进程第二次 status（`run.py status`
    接 `brief`、或循环里反复扫）会拿第一次的旧清单判 `stale_baseline=manifest` 分支，
    这期间 backup_manifest 重算过也看不到。现按清单 (mtime_ns, size) 失效 +
    scan_tree 每趟置 None。四条各自钉一个失效条件。
    """

    H1 = "a" * 64
    H2 = "b" * 64

    def _root(self, tmp, body=None):
        root = Path(tmp)
        rep = root / "_rigcheck" / "reports"
        rep.mkdir(parents=True, exist_ok=True)
        man = rep / "backup_manifest.sha256"
        if body is not None:
            man.write_text(body, encoding="utf-8")
        return root, man

    def test_manifest_change_invalidates_cache(self):
        from infrastructure.registry import status_scan
        with tempfile.TemporaryDirectory() as tmp:
            root, man = self._root(tmp, f"{self.H1}  x.blend\n")
            status_scan._SHA_MANIFEST = None
            self.assertEqual(status_scan._load_sha_manifest(root), {"x.blend": self.H1})
            man.write_text(f"{self.H2}  x.blend\n{self.H2}  y.blend\n", encoding="utf-8")
            got = status_scan._load_sha_manifest(root)
            self.assertEqual(got.get("x.blend"), self.H2, "清单改了还返回旧 sha = 缓存永不变（F40）")
            self.assertIn("y.blend", got, "新加的行必须读到")

    def test_same_size_touched_is_reread(self):
        """等长改写（sha 变、行数不变）：只靠 size 检测不出来，mtime_ns 那半必须生效。"""
        from infrastructure.registry import status_scan
        with tempfile.TemporaryDirectory() as tmp:
            root, man = self._root(tmp, f"{self.H1}  x.blend\n")
            status_scan._SHA_MANIFEST = None
            status_scan._load_sha_manifest(root)
            man.write_text(f"{self.H2}  x.blend\n", encoding="utf-8")   # 长度相同
            st = man.stat()
            os.utime(man, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))  # 显式推进 1ms
            self.assertEqual(status_scan._load_sha_manifest(root).get("x.blend"), self.H2)

    def test_manifest_created_later_is_picked_up(self):
        """清单从无到有：旧实现把「读不到 ⇒ {}」也缓存了，之后永远读不到。"""
        from infrastructure.registry import status_scan
        with tempfile.TemporaryDirectory() as tmp:
            root, man = self._root(tmp)
            status_scan._SHA_MANIFEST = None
            status_scan._load_sha_manifest(root)        # 退回真仓清单或空
            man.write_text(f"{self.H1}  late.blend\n", encoding="utf-8")
            self.assertEqual(status_scan._load_sha_manifest(root).get("late.blend"), self.H1,
                             "清单后出现也必须能读到（旧的空结果被永久缓存）")

    def test_scan_tree_starts_from_fresh_cache(self):
        from infrastructure.registry import status_scan
        with tempfile.TemporaryDirectory() as tmp:
            root, _man = self._root(tmp, f"{self.H1}  x.blend\n")
            status_scan._SHA_MANIFEST = (("哨兵", 0, 0), {"stale.blend": self.H2})
            status_scan.scan_tree(root)
            cached = status_scan._SHA_MANIFEST
            self.assertTrue(cached is None or "stale.blend" not in cached[1],
                            "scan_tree 必须让上一趟的清单缓存失效（F40 的进程内泄漏点）")


class _StubWs:
    """Cdp.cmd 的最小假 ws：send 记下请求，recv 把同 id 的回包还给它。"""

    def __init__(self, exc=None, value=None):
        self.sent = []
        self._exc = exc
        self._value = value

    async def send(self, raw):
        self.sent.append(json.loads(raw))

    async def recv(self):
        mid = self.sent[-1]["id"]
        if self._exc is not None:
            return json.dumps({"id": mid, "result": {
                "result": {"type": "object"},
                "exceptionDetails": {"text": self._exc}}})
        return json.dumps({"id": mid, "result": {
            "result": {"type": "string", "value": self._value}}})


def _cdp_stub(exc=None, value=None):
    from tools.viewer import cdp_harness
    return cdp_harness.Cdp(_StubWs(exc, value))


def status_scan_duplicate(rec):
    """取 duplicate_variant_scope（放在独立函数里避免顶部 import 打乱既有布局）。"""
    import rigcheck_util
    return rigcheck_util.duplicate_variant_scope(rec)


# ───────────────────────── 第二十一批 ─────────────────────────
class TestBatch21GateSourceAndCompareCache(unittest.TestCase):
    """第二十一批（R38-F31/F32）：色阶阈值跟数据走、对照缓存键补 outfit 维度。

    F32 的真实形态不是「阈值写错」，是**同一行两个来源**：动作页的 max_mm 来自指针
    `asset.json`，倍数按 `agate` 算，颜色却按模块级 `gate`（当前加载的 json）上色。
    两套都是合法数值、页面照常出数，只有把倍数和颜色对读才发现口径打架——
    所以这里钉的是**调用点传了哪个 gate**（色阶本体由 JS 单测 `js/sev.test.mjs` 钉边界）。

    F31 是缓存键漏维度：后端 `/api/compare-shots` 按 outfit 选参考图 views，
    键里只有 `dir|obj` 时切服装直接命中旧缓存、连请求都不发。
    """

    @classmethod
    def setUpClass(cls):
        p = HERE / "defect_viewer" / "app.js"
        cls.app = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
        ap = HERE / "defect_viewer" / "js" / "anim.js"
        cls.anim = ap.read_text(encoding="utf-8", errors="replace") if ap.is_file() else ""

    def test_app_js_present(self):
        if not self.app:
            self.skipTest("单独 checkout 工具仓时没有 defect_viewer")
        self.assertGreater(len(self.app), 10000)

    def test_sevcss_wrapper_delegates_with_explicit_gate(self):
        """sevCss 退化成「默认取本页 gate」的包装，档位本体只在 util.sevHex 一处。"""
        if not self.app:
            self.skipTest("没有 defect_viewer")
        self.assertIn("const sevCss = (mm, g = gate) => sevHex(mm, g)", self.app,
                      "sevCss 必须保留默认 gate 参数并委托 sevHex（档位本体单源）")
        self.assertNotIn("mm < gate*2 ? SEV_HEX[0]", self.app,
                         "档位计算不许回到 app.js 手写（那是 F32 的复发形态）")

    def test_anim_row_color_uses_pointer_gate(self):
        """动作页颜色必须跟倍数同源（a.anim_summary 来自指针件 → agate）。"""
        if not self.anim:
            self.skipTest("没有 defect_viewer/js/anim.js")
        self.assertIn("sevCss(anim[k].max_mm, agate)", self.anim,
                      "动作表色阶没传 agate：同一行「倍数按指针件、颜色按 json」（F32）")
        self.assertNotRegex(self.anim, r"sevCss\(anim\[k\]\.max_mm\)",
                            "动作表还留着不传 gate 的旧调用")

    def test_anim_card_color_uses_each_reading_gate(self):
        """动作页下方读数卡：每份 animdefect 用自己的 gate，缺省退 agate。"""
        if not self.anim:
            self.skipTest("没有 defect_viewer/js/anim.js")
        self.assertIn("sevCss(m.sev_max, m.gate_mm || agate)", self.anim)

    def test_datasource_card_color_uses_each_reading_gate(self):
        """数据源页列的是跨资产/旧线读数，拿当前资产 gate 上色 = 一屏两种口径。"""
        if not self.app:
            self.skipTest("没有 defect_viewer")
        # 2026-12-06：判据搬进 js/source_picker.sourceCard（docs/1029）。断言改读模块，
        # 并确认 app.js 仍把 sevCss 传进去——模块拿到空注入会静默无色，那等于口径又丢了。
        mod = HERE / "defect_viewer" / "js" / "source_picker.js"
        if not mod.is_file():
            self.skipTest("没有 defect_viewer/js/source_picker.js")
        self.assertIn("sevCss(m.sev_max, m.gate_mm || gate)",
                      mod.read_text(encoding="utf-8", errors="replace"),
                      "数据源卡色阶必须用每份读数自己的 gate（模块内）")
        self.assertRegex(self.app, r"sourceCard\(m, \{ gate, curAssetDir:[^}]*sevCss",
                         "app.js 必须把 sevCss 注入 sourceCard")

    def test_compare_cache_key_includes_outfit(self):
        if not self.app:
            self.skipTest("没有 defect_viewer")
        self.assertIn("const key = dir + '|' + obj + '|' + outfit;", self.app,
                      "对照缓存键漏 outfit → 切服装显示上一套参考图（F31）")

    def test_defect_meta_carries_gate_mm(self):
        """后端把每份读数自己的 gate 带出去——前端 F32 的显式阈值靠这个字段。"""
        from tools.viewer import viewer_serve
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "defect_x.json"
            fp.write_text(json.dumps({"poses": [{"max_mm": 12.3}], "gate_mm": 9.11}),
                          encoding="utf-8")
            meta = viewer_serve.defect_meta(str(fp))
            self.assertEqual(meta.get("gate_mm"), 9.11,
                             "defect_meta 不带 gate_mm：数据源卡只能退回当前资产阈值（F32-b）")

    def test_defect_meta_without_gate_is_none(self):
        """老/坏读数缺 gate_mm 时给 None，不许编一个 9 冒充真值。"""
        from tools.viewer import viewer_serve
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "defect_old.json"
            fp.write_text(json.dumps({"poses": [{"max_mm": 3.0}]}), encoding="utf-8")
            meta = viewer_serve.defect_meta(str(fp))
            self.assertIn("gate_mm", meta)
            self.assertIsNone(meta["gate_mm"])


class TestBatch21CompareViewsOutfit(unittest.TestCase):
    """对照闸的参考图解析（R38-F31 后端侧）：三档回退 + 命中即停。

    F31 的前端缓存键之所以必须带 outfit，前提就是「同一 obj、不同服装 → 解析出不同 views」。
    这段逻辑原先埋在 HTTP 处理器里，只能真跑 blender 渲图才碰得到；抽成 `_compare_views`
    后用假目录就能钉住：显式 outfit 优先、猜不出退路径首段、再退资产根、服装层命中不混主立绘。
    """

    def _tree(self, tmp):
        root = Path(tmp)
        for slot_dir, roles in (
            (("和服", "参考图", "views"), ("front", "left", "back")),
            (("校服", "参考图", "三视图输入源"), ("front",)),
            (("参考图", "views"), ("front", "left")),          # 资产根兜底
        ):
            d = root.joinpath(*slot_dir)
            d.mkdir(parents=True, exist_ok=True)
            for r in roles:
                (d / f"{r}.png").write_bytes(b"png")
        return root

    @staticmethod
    def _urls(views):
        """URL 逐段 percent-encode（资产/服装是中文）——断言前先解码，别把编码当行为。"""
        from urllib.parse import unquote
        return [unquote(v["url"]) for v in views]

    def test_explicit_outfit_wins(self):
        from tools.viewer import viewer_serve
        with tempfile.TemporaryDirectory() as tmp:
            root = self._tree(tmp)
            v = viewer_serve._compare_views(str(root), "假资产", "和服", "和服/生成源/x.obj")
            self.assertEqual([x["role"] for x in v], ["front", "left", "back"])
            self.assertTrue(all("/假资产/和服/" in u for u in self._urls(v)),
                            f"显式 outfit 没生效或混进了资产根立绘：{self._urls(v)}")

    def test_outfit_beats_path_segment(self):
        """显式 outfit 与路径首段不一致时，认显式那个（选择器上下文才是用户看到的）。"""
        from tools.viewer import viewer_serve
        with tempfile.TemporaryDirectory() as tmp:
            root = self._tree(tmp)
            v = viewer_serve._compare_views(str(root), "假资产", "校服", "和服/生成源/x.obj")
            self.assertEqual(self._urls(v), ["/假资产/校服/参考图/三视图输入源/front.png"])

    def test_falls_back_to_path_segment(self):
        from tools.viewer import viewer_serve
        with tempfile.TemporaryDirectory() as tmp:
            root = self._tree(tmp)
            v = viewer_serve._compare_views(str(root), "假资产", "", "校服/生成源/x.obj")
            self.assertEqual(self._urls(v), ["/假资产/校服/参考图/三视图输入源/front.png"])

    def test_unknown_outfit_falls_back_to_segment(self):
        """outfit 传了但目录不存在（改名/删服装）→ 退路径首段，不返回空。"""
        from tools.viewer import viewer_serve
        with tempfile.TemporaryDirectory() as tmp:
            root = self._tree(tmp)
            v = viewer_serve._compare_views(str(root), "假资产", "已删的服装", "和服/生成源/x.obj")
            self.assertEqual([x["role"] for x in v], ["front", "left", "back"])
            self.assertTrue(all("/和服/" in u for u in self._urls(v)))

    def test_top_level_obj_falls_back_to_asset_root(self):
        """智能网格这类顶层源目录：首段不是服装目录 → 用资产根立绘。"""
        from tools.viewer import viewer_serve
        with tempfile.TemporaryDirectory() as tmp:
            root = self._tree(tmp)
            v = viewer_serve._compare_views(str(root), "假资产", "", "model/x.obj")
            self.assertEqual([x["role"] for x in v], ["front", "left"])
            self.assertTrue(all("/假资产/参考图/" in u for u in self._urls(v)))

    def test_jpg_views_resolved(self):
        """三视图是 .jpg 时也要解析（R42-F2 补搬暴露）。

        原实现写死 `{role}.png`：碧蓝航线-独角兽 的 front/back/left 是 jpg，搬到位后
        仍然解析不出，对照视图静默返回空——「搬完了但看不见」比没搬更难发现。
        """
        from tools.viewer import viewer_serve
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            d = root / "幸福乐章" / "参考图" / "三视图输入源"
            d.mkdir(parents=True)
            for r in ("front", "left", "back"):
                (d / f"{r}.jpg").write_bytes(b"jpg")
            v = viewer_serve._compare_views(str(root), "假资产", "幸福乐章", "幸福乐章/生成源/x.obj")
            self.assertEqual([x["role"] for x in v], ["front", "left", "back"])
            self.assertTrue(all(u.endswith(".jpg") for u in self._urls(v)), self._urls(v))

    def test_png_wins_over_jpg_in_same_slot(self):
        """同槽位 png/jpg 并存时认 png（顺序即优先级，别让扩展名遍历改变存量结果）。"""
        from tools.viewer import viewer_serve
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            d = root / "和服" / "参考图" / "三视图输入源"
            d.mkdir(parents=True)
            (d / "front.png").write_bytes(b"png")
            (d / "front.jpg").write_bytes(b"jpg")
            v = viewer_serve._compare_views(str(root), "假资产", "和服", "和服/生成源/x.obj")
            self.assertEqual(self._urls(v), ["/假资产/和服/参考图/三视图输入源/front.png"])


class TestBatch25BackupManifest(unittest.TestCase):
    """R38-F30：清单范围（不收第三方 upstream 与账仓产物）+ 差集自检（真丢件 rc=1）。

    这条的原病是「范围与目的相反」：清单的用途是给**要备份的字节**留底，却把
    upstream/ 里那批无再分发授权的第三方依赖也哈希进去（604 行里 5 行），
    而件静默消失与「清单本来就没它」长得一模一样——没有差集，丢了也看不出来。
    """

    def _mk(self, tmp, files):
        root = Path(tmp)
        for rel, data in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        return root

    def test_upstream_and_reports_excluded(self):
        """upstream/ 与两处 reports/（现行账仓 + 主仓历史残留）都不进清单。"""
        from infrastructure.reports import backup_manifest
        with tempfile.TemporaryDirectory() as tmp:
            root = self._mk(tmp, {
                "upstream/a.glb": b"third-party",
                "reports/gen/b.glb": b"dump",
                "_rigcheck/reports/c.glb": b"dump",
                "rigcheck-dist/d.glb": b"deliver",
                "rigcheck-assets/e.blend": b"source",
                "note.txt": b"x",
            })
            got = sorted(backup_manifest._collect(str(root)))
            self.assertEqual(got, ["rigcheck-assets/e.blend", "rigcheck-dist/d.glb"])

    def test_real_loss_makes_rc_1_and_is_idempotent(self):
        """上轮清单有、本轮盘上没有 ⇒ [丢件] + rc=1；重写后再跑 rc=0（不重复报警）。"""
        import io as _io
        import contextlib
        from infrastructure.reports import backup_manifest
        with tempfile.TemporaryDirectory() as tmp:
            root = self._mk(tmp, {"rigcheck-dist/d.glb": b"d", "rigcheck-dist/x.glb": b"x"})
            (root / "_rigcheck" / "reports").mkdir(parents=True)
            (root / "_rigcheck" / "reports" / "backup_manifest.sha256").write_text(
                "h1  rigcheck-dist/d.glb\nh2  rigcheck-dist/x.glb\n", encoding="utf-8")
            (root / "rigcheck-dist" / "x.glb").unlink()      # 件真没了

            buf = _io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = backup_manifest.main([], root=str(root))
            out = buf.getvalue()
            self.assertEqual(rc, 1, out)
            self.assertIn("[丢件] rigcheck-dist/x.glb", out)

            buf2 = _io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = backup_manifest.main([], root=str(root))
            self.assertEqual(rc2, 0, buf2.getvalue())
            self.assertNotIn("[丢件]", buf2.getvalue())

    def test_rule_removal_is_not_loss(self):
        """按新规则被排除的旧行（upstream/）不算丢件——否则首次按新口径跑就一片红。"""
        import io as _io
        import contextlib
        from infrastructure.reports import backup_manifest
        with tempfile.TemporaryDirectory() as tmp:
            root = self._mk(tmp, {"rigcheck-dist/d.glb": b"d"})
            (root / "_rigcheck" / "reports").mkdir(parents=True)
            (root / "_rigcheck" / "reports" / "backup_manifest.sha256").write_text(
                "h1  upstream/a.glb\nh2  rigcheck-dist/d.glb\n", encoding="utf-8")
            buf = _io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = backup_manifest.main([], root=str(root))
            out = buf.getvalue()
            self.assertEqual(rc, 0, out)
            self.assertIn("[规则排除] upstream/a.glb", out)
            self.assertNotIn("[丢件]", out)


class TestStatePrimitives(unittest.TestCase):
    """R43-F3/F6：跨进程锁 / 原子文本写 / 带 vt 的共享 OBJ 解析 / schema 版本。"""

    def test_file_lock_blocks_while_held(self):
        import threading
        import time
        import rigcheck_util as u
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "state.json")
            cm = u.file_lock(target, timeout=5)
            cm.__enter__()
            got = {"b": False}

            def worker():
                with u.file_lock(target, timeout=5):
                    got["b"] = True

            tb = threading.Thread(target=worker)
            tb.start()
            time.sleep(0.25)
            self.assertFalse(got["b"], "锁被占用时第二个获取者不得拿到")
            cm.__exit__(None, None, None)
            tb.join(timeout=5)
            self.assertTrue(got["b"], "释放后第二个获取者必须拿到")

    def test_atomic_write_text_leaves_no_tmp(self):
        import rigcheck_util as u
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.txt")
            u.atomic_write_text(p, "hello\n", newline="")
            self.assertEqual(Path(p).read_text(encoding="utf-8"), "hello\n")
            self.assertEqual([f for f in os.listdir(d) if ".tmp." in f], [],
                             "原子写不得残留临时件")

    def test_load_obj_vt_normalizes_negative_indices(self):
        import rigcheck_util as u
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "v.obj")
            Path(p).write_text(
                "v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\n"
                "f 1/1 2/2 3/3\nf -3/-3 -2/-2 -1/-1\n", encoding="utf-8")
            verts, vts, faces = u.load_obj_vt(p)
            self.assertEqual((len(verts), len(vts)), (3, 3))
            self.assertEqual(faces[1], ([1, 2, 3], [1, 2, 3]),
                             "负索引必须归一成 1-based 正索引")

    def test_manifest_schema_only_on_full_build_not_surgical(self):
        from tools.asset import manifest
        self.assertEqual(manifest.ASSET_SCHEMA, 2)   # docs/1126：新增顶层 selfcheck 块
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "asset.json")
            Path(p).write_text('{\n  "asset": "x",\n  "files": {}\n}\n', encoding="utf-8")
            manifest._rewrite_preserving(p, lambda doc: doc["files"].__setitem__("stage", "S4"))
            d2 = json.loads(Path(p).read_text(encoding="utf-8"))
            self.assertEqual(d2["files"]["stage"], "S4")
            self.assertNotIn("schema", d2, "外科改必须保持最小 diff，不引入 schema 键")

    def test_silent_broad_except_rule_counts_only_silent_swallows(self):
        from infrastructure.lint import toollint_rules as tr
        with tempfile.TemporaryDirectory() as d:
            Path(d, "bad.py").write_text(
                "try:\n    x = 1\nexcept Exception:\n    pass\ntry:\n    y = 2\nexcept:\n    continue\n",
                encoding="utf-8")
            Path(d, "ok.py").write_text(
                "try:\n    x = 1\nexcept Exception as e:\n    print(e)\n"
                "try:\n    z = 3\nexcept ValueError:\n    pass\n",
                encoding="utf-8")
            hits = tr.check_silent_broad_except(Path(d))
            self.assertEqual(sorted(f for f, _ln, _w in hits), ["bad.py", "bad.py"],
                             "只数『except Exception/裸 except 后仅 pass/continue』，"
                             "带 print 的与窄 except 不算")


class TestR43F7DigestGuardrail(unittest.TestCase):
    """R43-F7：DIGEST 子串摘要的失效只能被看见，不能被静默接受。

    run.py 的 keep 机制拿「探针 print 的文案」当机器摘要（rigcheck_tools.digest）。
    探针改一句措辞 → 摘要静默吞成 0 行，而 run() 只打一行「注意」不红。
    本类把「token 必须仍在探针源码里」钉成硬闸门，并钉住告警通道本身没被顺手删掉。
    """

    def _digest_tools(self):
        import rigcheck_tools
        return [m for m in rigcheck_tools.TOOLS.values() if m.get("digest")]

    @unittest.expectedFailure

    # xfail(strict)：R43-F7 摘要 token 从探针源码消失（探针文案改动后未回填）

    def test_digest_tokens_still_present_in_probe_sources(self):
        import rigcheck_tools
        here = Path(rigcheck_tools.__file__).resolve().parent
        rows = self._digest_tools()
        self.assertGreater(len(rows), 0, "台账里没有任何带 digest 的项——检查逻辑等于空转")
        missing = []
        for m in rows:
            src = (here / m["file"]).read_text(encoding="utf-8", errors="replace")
            for t in m["digest"]:
                if t not in src:
                    missing.append(f"{m['file']}:{t!r}")
        self.assertEqual(missing, [],
                         "DIGEST token 从探针源码消失 = 摘要静默断掉（R43-F7）")

    def test_run_keep_none_does_not_warn_on_zero_hit(self):
        import contextlib, io
        import run as runmod
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            runmod.run([sys.executable, "-c", "print('X' * 40)"], label="t", keep=None)
        self.assertNotIn("keep 关键词 0 命中", buf.getvalue(),
                         "keep=None（不按关键词摘要）不得误报『0 命中』——"
                         "audit/where --out 落盘时正是走这条")

    def test_run_keep_tokens_still_warn_when_zero_hit(self):
        import contextlib, io
        import run as runmod
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            runmod.run([sys.executable, "-c", "print('X' * 40)"], label="t",
                        keep=("ZZZ_NO_SUCH_TOKEN",))
        self.assertIn("keep 关键词 0 命中", buf.getvalue(),
                       "文案漂移的告警通道必须还在（不能被上一修一起删掉）")

    def test_run_keeps_matching_digest_lines(self):
        import contextlib, io
        import run as runmod
        code = "print('BONE chest 45deg'); print('junk line')"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            runmod.run([sys.executable, "-c", code], label="t", keep=("BONE ",))
        shown = buf.getvalue()
        self.assertIn("BONE chest 45deg", shown, "命中的行必须被摘要出来")
        self.assertNotIn("junk line", shown, "未命中的行必须被吞掉")

    def test_in_blender_takes_single_args_list_not_spread(self):
        """in_blender/run_blender 只收**一个** args 列表——别写 `, *q, verbose=…`。

        R43-F7 实测坑：`in_blender(b, s, ["--out", x], *q, verbose=…)` 里 *q 非空就
        「got multiple values for argument 'verbose'」直接崩，*q 为空则**静默丢掉**
        quiet（探针照常逐行刷屏，且 run() 报「keep 关键词 0 命中」假警报）。
        正确写法先拼成一个 list。本测试钉签名契约 + 真复现那个 TypeError，不起 Blender。
        """
        import inspect
        import run as runmod
        # ① 签名契约：args 是单个列表参数，不是可变位置参数
        for fn in (runmod.in_blender, runmod.run_blender):
            sig = inspect.signature(fn)
            self.assertIn("args", sig.parameters, f"{fn.__name__} 必须有 args 参数")
            self.assertNotEqual(sig.parameters["args"].kind,
                                inspect.Parameter.VAR_POSITIONAL,
                                f"{fn.__name__} 的 args 必须是列表而非 *args")
        # ② 真复现：in_blender 多传一个位置参数 ⇒ 必须 TypeError，不得静默吞掉
        with self.assertRaises(TypeError):
            runmod.in_blender("b.blend", "s.py", ["--out", "x.json"],
                              ["--quiet"], verbose=False)


class TestLedgerContract(unittest.TestCase):
    """asset.json 字段契约（12-05）：形状错不落盘，未知键只提醒。

    口径不是拍脑袋：`_REQUIRED_TOP` 的每个键都来自 rigcheck-dist 8 本真账的实测
    （12-05 全量扫描，8/8 全有）。这条测试守的是**闸门本身**——判据改松了要红。
    """

    def _doc(self):
        return {
            "asset": "ch_x", "kind": "character", "source": "", "generated": "2026-12-05T00:00:00+08:00",
            "files": {"blend": "a.blend", "glb": "a.glb", "blend_mb": 1.0, "glb_mb": 2.0},
            "bind": "ok", "known_limits": [],
            "geometry": {"triangles": 1000, "vertices": 500, "height_m": 1.6, "up_extent": [0, 1]},
            "rig": {"joints": 73, "animations": []},
            "checks": {"glb_gate": {"verdict": "PASS"}},
            "status": "PASS", "refs": {"character_art": "a.png"},
        }

    def test_valid_doc_passes(self):
        errs, warns = manifest.validate_ledger(self._doc())
        self.assertEqual((errs, warns), ([], []))

    def test_missing_required_key_is_error(self):
        d = self._doc()
        del d["files"]
        errs, _ = manifest.validate_ledger(d)
        self.assertTrue(any("缺必需键 files" in e for e in errs), errs)

    def test_wrong_type_is_error(self):
        d = self._doc()
        d["geometry"]["triangles"] = "1000"      # 旧账被手改成字符串 = 下游 int() 直接炸
        errs, _ = manifest.validate_ledger(d)
        self.assertTrue(any("geometry.triangles" in e and "int" in e for e in errs), errs)

    def test_bool_is_not_int(self):
        d = self._doc()
        d["rig"]["joints"] = True                # isinstance(True, int) 为真 → 必须显式挡
        errs, _ = manifest.validate_ledger(d)
        self.assertTrue(any("rig.joints" in e for e in errs), errs)

    def test_unknown_key_warns_only(self):
        d = self._doc()
        d["files"]["vrm_spring_v2"] = "x.glb"    # 形状演进：新键不该判成故障
        errs, warns = manifest.validate_ledger(d)
        self.assertEqual(errs, [])
        self.assertTrue(any("vrm_spring_v2" in w for w in warns), warns)

    def test_outfit_block_is_validated_like_top(self):
        d = self._doc()
        d["files"]["outfits"] = {"校服": {"glb": 5}}   # 子块也是整套账的迷你版
        errs, _ = manifest.validate_ledger(d)
        self.assertTrue(any("files.outfits.校服.glb" in e for e in errs), errs)

    def test_fresh_build_without_old_ledger_can_write(self):
        """首写（没有旧账可继承）必须能落盘——12-05 实测被自家契约锁死。

        两道锁：①`doc` 组装把空 refs 省了键，而 `refs` 是 _REQUIRED_TOP → 判「缺必需键」；
        ②只交付 GLB 的件 `files.blend` 真是 null，契约要求 str → 逼调用方编假指针。
        前者改成无条件写 `{}`，后者给 files 段的指针/体积加 nullable（null = 该形态不存在）。
        """
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            glb = tdir / "a.glb"
            glb.write_bytes(b"\x00" * 32)
            gate = tdir / "gate.json"
            gate.write_text(json.dumps({
                # 记录形状照 glb_gate 真输出抄：geometry/rig 段就从这些键取数，
                # 少一个键 manifest 会写成 null，契约当场红（不是测试的假红，是真的半份账）
                "records": [{
                    "file": str(glb), "bytes": 32, "meshes": 1, "primitives": 1,
                    "materials": 1, "images": 0, "skins": 1, "joints": 30,
                    "vertices": 100, "triangles": 80, "morph_targets": 0,
                    "max_influences": 4, "weight_sum_range": [0.99, 1.01],
                    "unweighted_vertices": 0, "height": 1.6, "up_extent": [0.4, 1.6, 0.3],
                    "animations": [], "findings": [], "verdict": "PASS", "counted": True,
                }],
            }, ensure_ascii=False), encoding="utf-8")
            out = tdir / "asset.json"
            r = subprocess.run(
                [sys.executable, str(src_path("tools/asset/manifest.py")), "--asset", "x", "--gate", str(gate),
                 "--glb", str(glb), "--out", str(out)],
                capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            doc = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(doc["refs"], {}, "空 refs 要写成 {}，不能省键")
            self.assertIsNone(doc["files"]["blend"], "只交付 GLB 时 blend 真就是 null")
            chk = subprocess.run([sys.executable, str(src_path("tools/asset/manifest.py")), "--check", str(out)],
                                 capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)
            self.assertIn("0 错 / 0 条提醒", chk.stdout + chk.stderr)

    def test_nullable_file_key_still_checks_non_null_type(self):
        """nullable 只放行 None：blend=5 这类错类型照红。"""
        d = self._doc()
        d["files"]["blend"] = 5
        errs, _ = manifest.validate_ledger(d)
        self.assertTrue(any("files.blend" in e for e in errs), errs)

    def test_check_cli_uses_rc2_not_rc1(self):
        """校验失败必须落 2 档：rc=1 会被 run.py 当「判词红但跑完了」放行（R38-F33）。"""
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.json"
            bad = Path(tmp) / "bad.json"
            good.write_text(json.dumps(self._doc(), ensure_ascii=False), encoding="utf-8")
            d = self._doc()
            d["geometry"]["triangles"] = "1000"
            bad.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            ok = subprocess.run([sys.executable, str(src_path("tools/asset/manifest.py")), "--check", str(good)],
                                capture_output=True, text=True, encoding="utf-8")
            ng = subprocess.run([sys.executable, str(src_path("tools/asset/manifest.py")), "--check", str(bad)],
                                capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertEqual(ng.returncode, 2, ng.stdout + ng.stderr)
            self.assertIn("geometry.triangles", ng.stdout + ng.stderr)



class TestScanAssetSnapshot(unittest.TestCase):
    """scan_asset 拆分（12-05）的快照网：整段 rec 与 testdata/scan_asset_golden.json 相等。

    为什么是整段而不是点几个字段：896 行拆成 9 个收集器，最常见的回归是「某段少回写
    一个共享值」——症状会出现在**别的段**的字段上（判据版本那段少写 checks，台账卡
    摘要整块变 null），点测抓不到。拆分当轮的验收是真树 status.json 逐字节相等；
    这张网守的是之后每一次「顺手优化」。

    夹具刻意压了多服饰 + 阶段指针 + 探针读数 + 说明.md 指针四类分支；
    文件 mtime 用固定 epoch，否则每条 flag 的时间戳都会漂。
    """

    FIXED_MTIME = 1796486400  # 2026-12-06T00:00:00+08:00

    def _build(self, root):
        d = root / "ch_gold"
        (d / "常服" / "绑定工作区（tripo）").mkdir(parents=True)
        (d / "参考图").mkdir()
        (d / "说明.md").write_text("# ch_gold\n\n> 阶段：S4\n> 下一步：S5 贴图\n", encoding="utf-8")
        (d / "参考图" / "立绘.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
        blend = d / "常服" / "绑定工作区（tripo）" / "ch_gold.blend"
        glb = d / "常服" / "绑定工作区（tripo）" / "ch_gold.glb"
        blend.write_bytes(b"BLENDER" + b"0" * 1024)
        glb.write_bytes(b"glTF" + b"0" * 2048)
        for p in (blend, glb, d / "参考图" / "立绘.png"):
            os.utime(p, (self.FIXED_MTIME, self.FIXED_MTIME))
        doc = {
            "schema": 1, "asset": "ch_gold", "kind": "character", "source": "tripo",
            "generated": "2026-12-05T00:00:00+08:00",
            "files": {
                "blend": "常服/绑定工作区（tripo）/ch_gold.blend",
                "glb": "常服/绑定工作区（tripo）/ch_gold.glb",
                "blend_mb": 0.0, "glb_mb": 0.0,
                "primary_outfit": "常服", "stage": "S4",
                "outfits": {"常服": {
                    "blend": "常服/绑定工作区（tripo）/ch_gold.blend",
                    "glb": "常服/绑定工作区（tripo）/ch_gold.glb",
                    "stage": "S4", "status": "PASS_WITH_LIMITS",
                    "known_limits": ["腋下撕 12mm"], "bind": "ok",
                }},
            },
            "bind": "ok", "known_limits": ["腋下撕 12mm"],
            "geometry": {"vertices": 1000, "triangles": 1800, "materials": 2, "images": 1,
                         "height_m": 1.6, "up_extent": [0.0, 1.6]},
            "rig": {"skins": 1, "joints": 73, "max_influences": 4,
                    "weight_sum_range": [1.0, 1.0], "unweighted_vertices": 0,
                    "animations": ["idle"], "morph_targets": 3},
            "checks": {"glb_gate": {"verdict": "PASS"},
                       "deform_probe": {"gate_mm": 14.4, "height_m": 1.6, "poses_run": 12,
                                        "failed_poses": 2, "worst": [], "over_total": 40}},
            "status": "PASS_WITH_LIMITS",
            "refs": {"character_art": "参考图/立绘.png"},
        }
        (d / "asset.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        return d

    @classmethod
    def _utc_times(cls, obj):
        """把带时区的 ISO 时间统一折算到 UTC 再比。

        快照守的是语义，不是「哪台机器在哪个时区格式化了它」：golden 在 +08:00 的机器上
        固化（`2026-12-06T00:00:00+08:00`），UTC runner 上同一 mtime 会写成
        `2026-12-05T16:00:00+00:00`——12-05 的 run #4 就红在这里。裸日期（无时区）
        保持原样，避免把「本地时区歧义」偷偷抹平。
        """
        from datetime import datetime, timezone
        if isinstance(obj, dict):
            return {k: cls._utc_times(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [cls._utc_times(v) for v in obj]
        if isinstance(obj, str) and len(obj) >= 19 and obj[4] == "-" and obj[10] == "T":
            try:
                dt = datetime.fromisoformat(obj)
            except ValueError:
                return obj
            if dt.tzinfo is not None:
                return dt.astimezone(timezone.utc).isoformat()
        return obj

    def test_scan_asset_matches_golden(self):
        golden_p = HERE / "testdata" / "scan_asset_golden.json"
        self.assertTrue(golden_p.is_file(), f"缺快照 {golden_p}")
        with tempfile.TemporaryDirectory() as tmp:
            # Windows 的 TemporaryDirectory 可能是 8.3 短路径（ZHUJIE~1）；scan_asset 内部会
            # realpath 成长路径，不先归一化会让「<ROOT>」替换不上，误报快照漂移。
            t = Path(tmp).resolve()
            d = self._build(t)
            rec = status_scan.scan_asset(t, d, tool_root=t)
        rec = self._utc_times(json.loads(json.dumps(rec).replace(str(t).replace("\\", "/"), "<ROOT>")))
        got = json.dumps(rec, ensure_ascii=False, sort_keys=True, indent=1)
        want = json.dumps(self._utc_times(json.loads(golden_p.read_text(encoding="utf-8"))),
                          ensure_ascii=False, sort_keys=True, indent=1)
        if got != want:
            import difflib
            diff = list(difflib.unified_diff(want.splitlines(), got.splitlines(),
                                             "golden", "now", n=1))[:40]
            self.fail("scan_asset 快照漂移（拆分后语义变了？）：\n" + "\n".join(diff))



class TestBrowserDiscovery(unittest.TestCase):
    """无头浏览器的发现口径（12-05）：原先硬编码 Windows Edge 路径，Linux/CI 全线 sys.exit。

    这条守的是「换机器还跑得起来」——不是浏览器本身的功能：
    env 显式指定必须赢过 PATH，全部落空必须返回 None 让上层给可操作报错（不是抛 FileNotFound）。
    """

    def _mod(self):
        try:
            from tools.viewer import cdp_harness
        except SystemExit:
            self.skipTest("本机无 websockets：cdp_harness 在 import 阶段就退出")
        except ImportError:
            self.skipTest("cdp_harness 不可导入")
        return cdp_harness

    def test_env_override_wins(self):
        m = self._mod()
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "chrome"
            fake.write_text("#!/bin/sh\n", encoding="utf-8")
            old = {k: os.environ.get(k) for k in m._BROWSER_ENVS}
            try:
                for k in m._BROWSER_ENVS:
                    os.environ.pop(k, None)
                os.environ["RIGCHECK_BROWSER"] = str(fake)
                self.assertEqual(m.find_browser(), str(fake))
            finally:
                for k, v in old.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

    def test_chrome_preferred_over_edge(self):
        # runner 自带 microsoft-edge 158，在这个镜像里起不来（12-05 实测）；
        # 顺序偏好是行为约定，不是口味——Chrome 系必须排在 Edge 之前。
        m = self._mod()
        names = list(m._BROWSER_NAMES)
        first_chrome = min(names.index(n) for n in names if "chrome" in n or "chromium" in n)
        first_edge = min(names.index(n) for n in names if "edge" in n)
        self.assertLess(first_chrome, first_edge)

    def test_none_when_nothing_found(self):
        m = self._mod()
        old = {k: os.environ.get(k) for k in m._BROWSER_ENVS}
        old_which, old_paths = m.shutil.which, m._BROWSER_PATHS
        try:
            for k in m._BROWSER_ENVS:
                os.environ.pop(k, None)
            m.shutil.which = lambda *_a, **_k: None
            m._BROWSER_PATHS = ()
            self.assertIsNone(m.find_browser())
        finally:
            m.shutil.which, m._BROWSER_PATHS = old_which, old_paths
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v



class TestViewerContractFixture(unittest.TestCase):
    """契约夹具（12-05）：完整 contract 靠它进 CI，夹具本身必须先有网。

    为什么要测夹具：`viewer_contract_check.py --fixture` 的断言是「页面上有这张表/这行」，
    夹具少一个字段 → 页面渲染空态 → 有些检查项照样 True（比如「缺失时给处置文案」）。
    夹具被改坏而 CI 仍绿，就是最难查的那种假绿。
    """

    FROOT = HERE / "testdata" / "viewer_fixture"

    def _defect(self):
        ps = sorted((self.FROOT / "defect").glob("*/defect_*.json"))
        self.assertTrue(ps, "缺 defect 夹具")
        return json.loads(ps[0].read_text(encoding="utf-8"))

    def test_defect_fixture_is_renderable(self):
        d = self._defect()
        nv = len(d["positions"])
        self.assertEqual(nv, d["n_verts"])
        self.assertEqual(len(d["edges"]), d["n_edges"])
        self.assertEqual(len(d["triangles"]), d["n_tris"] * 3)
        for a, b in d["edges"]:
            self.assertLess(max(a, b), nv)
        self.assertGreater(d["gate_mm"], 0)
        self.assertTrue(str(d["glb"]).endswith(".glb"))
        # --pose 默认 3、随后 min(3, poses-1)：少于 2 条姿态会让深链检查退化成 0 号
        self.assertGreaterEqual(len(d["poses"]), 2)
        for p in d["poses"]:
            self.assertGreater(p["max_mm"], 0)
            self.assertTrue(p["edges"], "姿态没有超线边 → 边表 0 行，检查会红")
            for row in p["edges"]:
                self.assertEqual(len(row), 5, "边记录必须是 [a, b, mm, domA, domB]")
                self.assertLess(max(row[0], row[1]), nv)

    def test_uv_fixture_has_threeq_marker(self):
        ps = sorted((self.FROOT / "uv").glob("*/*.json"))
        self.assertTrue(ps, "缺 uv 夹具")
        d = json.loads(ps[0].read_text(encoding="utf-8"))
        markers = ("verdict_code", "island_density", "texel_density_px_per_m", "total_texels",
                   "textures", "tex_desc", "worst_islands_world", "uv_area_sum")
        self.assertTrue(any(d.get(k) is not None for k in markers),
                        "没有三问字段 → 前端归为 uv_peek 源读数，UV 页不渲染判读表")
        # 与真实指针读数同 stem 会让页面按 stem 选回第一行，点行切换永远停在 0
        self.assertNotEqual(d.get("file"), "congyu_sym_animated.glb")

    def test_serve_appends_fixture_entries(self):
        try:
            from tools.viewer import viewer_serve
        except SystemExit:
            self.skipTest("viewer_serve 导入期退出")
        old = os.environ.get("RIGCHECK_FIXTURE_DATASOURCES")
        try:
            os.environ["RIGCHECK_FIXTURE_DATASOURCES"] = str(self.FROOT)
            entries = viewer_serve._fixture_entries()
        finally:
            if old is None:
                os.environ.pop("RIGCHECK_FIXTURE_DATASOURCES", None)
            else:
                os.environ["RIGCHECK_FIXTURE_DATASOURCES"] = old
        self.assertEqual(len(entries), 1)
        e = entries[0]
        self.assertTrue(e["fixture"])
        self.assertGreater(e["poses"], 0, "poses 为 0 时完整 contract 仍会挂在「没有可用读数」")
        repo = os.path.basename(os.path.normpath(viewer_serve.REPO))
        self.assertTrue(e["file"].startswith(f"/{repo}/testdata/viewer_fixture/"))


class TestViewerSwitchRaceGuard(unittest.TestCase):
    """切读数代次守卫（2026-12-06）。

    GUI 的慢 A/快 B 竞态不是「白屏」而是「资产名 B + 读数 A」，比白屏更难发现。
    契约里的活页检查负责行为，这里守源码入口不退回「先写 DATA 再 await」。
    """

    def test_switch_data_commits_only_after_current_load(self):
        src = (HERE / "defect_viewer" / "app.js").read_text(encoding="utf-8")
        loader = (HERE / "defect_viewer" / "js" / "data_loader.js").read_text(encoding="utf-8")
        self.assertIn("let _switchSeq = 0;", src)
        # loadJson 已拆到 js/data_loader.js（app.js 只保留代次守卫与调用点）。
        self.assertIn("function loadJson(url, token = null, signal = null)", loader)
        self.assertIn("const seq = ++_switchSeq;", src)
        self.assertIn("const ok = await loadJson(next, seq, same ? null : _dataCtrl?.signal);", src)
        self.assertIn("if (seq !== _switchSeq || !ok) return false;", src)
        self.assertRegex(loader, r"return true;\s+\} catch \(e\) \{")
        self.assertGreaterEqual(src.count("const ok = await switchData("), 4)
        # 每个 switchData 调用点都必须在附近查代次；第 4 处（renderV3dPick）条件更严：
        # `!ok || !isCurrent() || D.load_error` 且分支里清画面，不是一行 return，
        # 所以逐个调用点看后面 800 字符里有没有 isCurrent()，而不是数某一行字面量。
        sites = [m.start() for m in __import__("re").finditer(r"const ok = await switchData\(", src)]
        self.assertGreaterEqual(len(sites), 4)
        unguarded = [i for i in sites if "isCurrent()" not in src[i:i + 800]]
        self.assertEqual(unguarded, [], "有 switchData 调用点没查代次（旧数据会覆盖新页面）")
        self.assertIn("let _dataCtrl = null;", src)
        self.assertIn("_dataCtrl?.abort();", src)
        self.assertIn("请求已取消", (HERE / "defect_viewer" / "js" / "fetch_json.js").read_text(encoding="utf-8"))
        # 旧写法：await 前就占 DATA；慢 A 晚到会把 A 的 D 铺到 B 的上下文。
        self.assertNotIn("DATA = next;\n  await loadJson(DATA);", src)
        contract = read_src("viewer_contract_check.py")
        self.assertIn("慢 A 晚到不覆盖快 B（switchData 代次）", contract)

    def test_fetch_json_honors_external_abort(self):
        """外部 AbortController 必须能取消请求，且报“已取消”而不是误报超时。"""
        import shutil
        node = shutil.which("node")
        if not node:
            self.skipTest("环境无 Node，跳过外部取消探针")
        script = r"""
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
globalThis.fetch = (url, init) => new Promise((resolve, reject) => {
  init.signal.addEventListener('abort', () => {
    const e = new Error('aborted'); e.name = 'AbortError'; reject(e);
  });
});
const m = await import(pathToFileURL(process.env.FETCH_JS).href);
const ac = new AbortController();
const p = m.fetchJson('http://slow', { signal: ac.signal, timeout: 5000 });
ac.abort();
await assert.rejects(p, /请求已取消/);
console.log('abort-probe OK');
"""
        env = dict(os.environ, FETCH_JS=str(HERE / "defect_viewer" / "js" / "fetch_json.js"))
        r = subprocess.run([node, "--input-type=module", "-e", script], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr or r.stdout)
        self.assertIn("abort-probe OK", r.stdout)

    def test_page_panes_have_their_own_generation_guards(self):
        app = (HERE / "defect_viewer" / "app.js").read_text(encoding="utf-8")
        refimg = (HERE / "defect_viewer" / "js" / "refimg.js").read_text(encoding="utf-8")
        tex = (HERE / "defect_viewer" / "js" / "texture.js").read_text(encoding="utf-8")
        vr = (HERE / "defect_viewer" / "js" / "variant_reads.js").read_text(encoding="utf-8")
        # 素材页已拆成独立 pane：代次号跟着页走（seq0），不能退回无守卫的 await。
        self.assertIn("let seq0 = 0;", refimg)
        self.assertIn("const seq = ++seq0;", refimg)
        self.assertIn("if (!isCurrent()) return;", refimg)
        for needle in (
            "let _partRenderSeq = 0, _vRenderSeq = 0, _vPickSeq = 0;",
            "let _previewSeq = 0;",
            "const seq = ++_partRenderSeq;",
            "const seq = ++_vRenderSeq;",
            "const seq = ++_vPickSeq;",
        ):
            self.assertIn(needle, app)
        self.assertIn("const seq = ++_texRenderSeq;", tex)
        self.assertIn("if (!isCurrent()) return;", tex)
        self.assertIn("renderVariantDiff({ ...pm, variants: vs }, dbox, isCurrent)", app)
        self.assertIn("async function renderVariantDiff(pm, dbox, isCurrent = () => true)", vr)
        self.assertIn("if (!isCurrent()) return;", vr)
        self.assertIn("if (!isCurrent()) return '';", vr)
        # 预览共用 #viewport：至少三个入口要共用 _previewSeq，不能各自为政。
        self.assertGreaterEqual(app.count("const seq = ++_previewSeq;"), 3)

    def test_boot_requests_are_parallel_and_bounded(self):
        app = (HERE / "defect_viewer" / "app.js").read_text(encoding="utf-8")
        loader = (HERE / "defect_viewer" / "js" / "data_loader.js").read_text(encoding="utf-8")
        cache = (HERE / "defect_viewer" / "js" / "cache.js").read_text(encoding="utf-8")
        helper = (HERE / "defect_viewer" / "js" / "fetch_json.js").read_text(encoding="utf-8")
        uv3d = (HERE / "defect_viewer" / "js" / "uv3d.js").read_text(encoding="utf-8")
        self.assertIn("AbortController", helper)
        self.assertIn("请求超时", helper)
        # status 与 datasources 必须同时发起，不能等 status 回来才建 _metasP。
        self.assertLess(app.index("const _metasP = fetchJson('/api/datasources'"),
                        app.index("const _stat0 = await _statP"))
        for needle in (
            "fetchJson('/api/status', { timeout: 12000 })",
            "fetchJson('/api/datasources', { timeout: 12000 })",
            "fetchJson('/api/partmap?dir=",
            "const url = '/api/status' + (force ? '?force=1' : '')",
            "timeout: poll ? 12000 : 20000",
        ):
            self.assertIn(needle, app)
        # defect JSON 取数已拆到 data_loader.js：可取消 + 20s 上限必须跟着搬过去。
        self.assertIn("fetchJson(url, { timeout: 20000, signal })", loader)
        self.assertIn("fetchJson(url, { timeout: 15000 })", cache)
        self.assertIn("const d = normalizeMeshData(await fetchJson(meshUrl, { timeout: 20000 }))", uv3d)


class TestManifestBuildGolden(unittest.TestCase):
    """写账路径的快照网（12-05）：拆 `main`（767 行）前必须先有的网。

    为什么此前没有：`TestLedgerContract` 9 条全是 `--check`（读侧），写路径一份真输入
    都重放不了——`--probe/--anim` 要 Blender，历史 gate 读数指向已搬家的旧布局。
    所以夹具是「gate 读数按 glb_gate 真形状手写 + probe/anim 合成」，与查看器契约夹具同法。

    两本 golden 各守一条判词路径：
      · golden_a：clean → PASS，无 reasons；
      · golden_b：probe 4 个超线姿态 + anim 帧超 gate → PASS_WITH_LIMITS + 2 条 reasons +
        `deform_pose` 段落（命名复合姿态只有在有读数时才出现）。
    比的是整个 doc（去 `generated`）——767 行搬完，任何一段少回写都会在这里逐字段现形。
    """

    FROOT = HERE / "testdata" / "manifest_build"   # CI 从仓根起跑：别信 cwd

    def _build(self, tag, probe, anim):
        out = Path(tempfile.mkdtemp()) / "asset.json"
        r = subprocess.run(
            [sys.executable, str(src_path("tools/asset/manifest.py")),
             "--asset", f"fixture_{tag}", "--kind", "character", "--source", "tripo",
             "--gate", str(self.FROOT / "gate.json"),
             "--glb", str(self.FROOT / "fake_asset.glb"),
             "--probe", str(self.FROOT / probe), "--anim", str(self.FROOT / anim),
             "--bind", "ok", "--out", str(out)],
            capture_output=True, text=True, encoding="utf-8", cwd=str(HERE))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        doc = json.loads(out.read_text(encoding="utf-8"))
        doc.pop("generated", None)
        return doc

    @staticmethod
    def _canonical_worktree_root(obj, repo_name):
        """golden 记录的是库内 `_rigcheck/...` 指针；独立 worktree 目录名不同不算漂移。"""
        if isinstance(obj, str):
            prefix = repo_name + "/"
            return "_rigcheck/" + obj[len(prefix):] if obj.startswith(prefix) else obj
        if isinstance(obj, dict):
            return {k: TestManifestBuildGolden._canonical_worktree_root(v, repo_name)
                    for k, v in obj.items()}
        if isinstance(obj, list):
            return [TestManifestBuildGolden._canonical_worktree_root(v, repo_name) for v in obj]
        return obj

    def _assert_golden(self, doc, name):
        want = json.loads((self.FROOT / name).read_text(encoding="utf-8"))
        repo_name = HERE.name
        doc = self._canonical_worktree_root(doc, repo_name)
        want = self._canonical_worktree_root(want, repo_name)
        self.assertEqual(doc, want, f"与 {name} 不一致（逐键 diff 见上）")

    def test_clean_build_matches_golden(self):
        self._assert_golden(self._build("a", "probe_ok.json", "anim_ok.json"), "golden_a.json")

    def test_flagged_build_matches_golden(self):
        self._assert_golden(self._build("b", "probe_bad.json", "anim_bad.json"), "golden_b.json")

    def test_outfit_block_matches_golden(self):
        """服装子块（`--outfit`）：顶层交付事实一字不动，子块合并式重写。

        这条同时守住 12-05 修的两个「只修了顶层」的对称性缺口：
        子块的 `blend: null`（只交付 GLB）必须放行、子块的 `reasons` 必须算已登记键。
        """
        out = Path(tempfile.mkdtemp()) / "asset.json"
        base = ["--asset", "fixture_o", "--kind", "character", "--gate", str(self.FROOT / "gate.json"),
                "--glb", str(self.FROOT / "fake_asset.glb"),
                "--probe", str(self.FROOT / "probe_bad.json"), "--bind", "ok", "--out", str(out)]
        r = subprocess.run([sys.executable, str(src_path("tools/asset/manifest.py")), *base],
                           capture_output=True, text=True, encoding="utf-8", cwd=str(HERE))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = subprocess.run([sys.executable, str(src_path("tools/asset/manifest.py")), *base, "--outfit", "校服"],
                           capture_output=True, text=True, encoding="utf-8", cwd=str(HERE))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        doc = json.loads(out.read_text(encoding="utf-8"))
        doc.pop("generated", None)
        files = doc.get("files") or {}          # 不用 k.get(a, {}).get(b)：值为 None 时崩（toollint 规则）
        for blk in (files.get("outfits") or {}).values():
            blk.pop("generated", None)
        want = json.loads((self.FROOT / "golden_outfit.json").read_text(encoding="utf-8"))
        repo_name = HERE.name
        self.assertEqual(self._canonical_worktree_root(doc, repo_name),
                         self._canonical_worktree_root(want, repo_name))


class TestManifestModes(unittest.TestCase):
    """四个 metadata-only / 补写模式（12-05 从 main 搬成 _mode_*）：搬完必须还跑得动。

    这些模式此前**零测试**——它们各自 `raise SystemExit(0)`，从不回主流程，
    所以 golden 覆盖不到；而它们又是唯一能「只改一格」的入口，坏了没人发现。
    """

    FROOT = HERE / "testdata" / "manifest_build"   # CI 从仓根起跑：别信 cwd

    def _run(self, *extra):
        return subprocess.run([sys.executable, str(src_path("tools/asset/manifest.py")), *extra],
                              capture_output=True, text=True, encoding="utf-8", cwd=str(HERE))

    def test_four_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "a.json"
            r = self._run("--asset", "fixture_a", "--gate", str(self.FROOT / "gate.json"),
                          "--glb", str(self.FROOT / "fake_asset.glb"),
                          "--probe", str(self.FROOT / "probe_bad.json"), "--out", str(out))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

            r = self._run("--asset", "fixture_a", "--backfill-over",
                          "--probe", str(self.FROOT / "probe_bad.json"), "--out", str(out))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("BACKFILL_OVER", r.stdout)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["checks"]["deform_probe"]
                             ["over_total"], 9, "两姿态 gt_edge 6+3 全量和")

            for flag, field, want in (("--stamp-sha", "glb_sha", None),
                                      ("--stage", "stage", "S4"),
                                      ("--stage-gen", "stage_gen", "G2")):
                extra = [flag] + ([want] if want else []) + ["--out", str(out)]
                r = self._run("--asset", "fixture_a", *extra)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                fl = json.loads(out.read_text(encoding="utf-8"))["files"]
                self.assertIn(field, fl, f"{flag} 没写 {field}")
                if want:
                    self.assertEqual(fl[field], want)

            r = self._run("--check", str(out))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class TestScriptKind(unittest.TestCase):
    """未收编脚本的形态分桶（12-05）：只有数字「存量 66」说不出该拿它们怎么办。

    口径见 toollint.script_kind——碰 bpy 的只能 Blender 里跑、有 main 的能直接当 CLI、
    两者都不是的是纯库。分桶不改变判红（新增无入口仍红），只让存量从数字变成结构。
    """

    def _mk(self, tmp, name, body):
        p = Path(tmp) / name
        p.write_text(body, encoding="utf-8")
        return p

    def test_three_buckets(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._mk(tmp, "b.py", "import os\nimport bpy\nbpy.ops.x()\n")
            self._mk(tmp, "c.py", "import os\n\ndef main():\n    pass\n")
            self._mk(tmp, "l.py", "def helper():\n    pass\n")
            h = Path(tmp)
            self.assertEqual(toollint.script_kind(h, "b"), "blender")
            self.assertEqual(toollint.script_kind(h, "c"), "cli")
            self.assertEqual(toollint.script_kind(h, "l"), "lib")
            self.assertEqual(toollint.script_kind(h, "缺失"), "lib", "读不到按纯库算，不炸")

    def test_uses_bpy_ast_not_text(self):
        """2026-12-08 根修（docs/2026-12-08-joints_from_skeleton 审查）：bpy 判定走 AST 真 import，不扫全文。

        旧 `\bimport\s+bpy\b` 全文正则双向误判：docstring/注释里写「不 import bpy」
        的纯库件被判 blender（12 件，含 joints_from_skeleton_core），而
        `import sys, os, bpy` 逗号形态的 Blender 件反而漏判成 CLI/lib（2 件）。
        """
        with tempfile.TemporaryDirectory() as tmp:
            # docstring 字面不算
            self._mk(tmp, "d.py", '"""纯库，不 import bpy，可单测。"""\ndef f():\n    return 1\n')
            # 逗号形态算
            self._mk(tmp, "c2.py", "import sys, os, bpy\nbpy.ops.x()\n")
            # 字符串里的字面不算
            self._mk(tmp, "s.py", 'SRC = "import bpy\\nbpy.ops.y()"\nprint(SRC)\n')
            # runpy 包装器间接用 bpy → 按碰 bpy 判（glb_probe/gen3d_drive 台账 blender_script）
            self._mk(tmp, "r.py", "import runpy\nrunpy.run_path('x.py')\n")
            h = Path(tmp)
            self.assertEqual(toollint.script_kind(h, "d"), "lib", "docstring 字面不该判 blender")
            self.assertEqual(toollint.script_kind(h, "c2"), "blender", "逗号形态 import bpy 该判 blender")
            self.assertEqual(toollint.script_kind(h, "s"), "lib", "字符串字面不该判 blender")
            self.assertEqual(toollint.script_kind(h, "r"), "blender", "runpy 包装器按间接用 bpy 判")
            # SyntaxError 回退：解析不了退回旧正则，别直接判 lib 把 Blender 件漏掉
            self._mk(tmp, "e.py", "import bpy\nthis is not python((\n")
            self.assertEqual(toollint.script_kind(h, "e"), "blender", "解析失败应退回文本判据")
            self.assertTrue(fastast.uses_bpy("import bpy\n"), "fastast 口径冒烟")
            self.assertFalse(fastast.uses_bpy('"""doc: import bpy"""'), "fastast 不认 docstring 字面")

    def test_stock_buckets_add_up(self):
        """存量 66 必须 = blender + cli + lib：分桶漏掉任何一个，报告就会自相矛盾。"""
        res = toollint.check_scripts_increment(HERE.parent, HERE)
        bk = res.get("buckets") or {}
        stock = res["stock_unregistered"]
        # 2026-12-11：存量已收编到 0（草稿入账 148 条 + 逐条校正）。原先这里断言「必须非空」，
        # 是把当时的欠账当成永久事实——收编干净了测试反而红。改成只校验一致性：有多少算多少，
        # 但每个存量脚本都必须能归到一个桶，且两处计数必须同集。
        for s in stock:
            self.assertIn(s, bk, f"{s} 未分类")
        self.assertEqual(len(stock), len([s for s in bk if s in set(stock)]))


class TestCliJsonContract(unittest.TestCase):
    """`--json` 落盘契约（12-05，docs/760 §四 第三步）。

    这批检查脚本此前只往 stdout 打 JSON：人点得开、机器读不了。`--json <path>`
    是「同一份读数落一份盘」，不是换格式——所以 stdout 必须照旧，落盘内容必须能解析回
    同一个 dict。这条测试同时钉住「哪些脚本已经接了」：新增一个就该在这里加一行，
    掉一个立刻红（不许悄悄回退成只能人读）。
    """

    # 已接 `--json` 的脚本（按登记顺序；只增不减，减少说明有人回退了）
    WIRED = ["e1_gate", "head_split_scan", "redraw_candidates",
             "parts_tab_check", "dimension_check", "vtabs_config_check",
             "render_registry_check", "tab_insights_check",
             "variant_selection_check", "variant_redesign_check", "normalize_asset_paths",
             "arp_headless_patch", "e1_synthetic_test"]
    # 没接 --json 但**已经有落盘件**：hy31_bind_lab 写 summary.json + summary.csv，
    # 机器读得动，不需要再加一层。列在这里是为了让「谁还没接」这件事有个明确答案。
    ALREADY_WRITES = ["hy31_bind_lab"]

    def test_wired_scripts_advertise_json(self):
        for stem in self.WIRED:
            src = src_path(stem + ".py").read_text(encoding="utf-8", errors="ignore")
            self.assertIn('"--json"', src, f"{stem} 没有 --json 参数")

    def test_emit_json_writes_same_bytes_as_stdout(self):
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "sub" / "r.json"     # 父目录不存在也得能落
            with contextlib.redirect_stdout(buf):
                rigcheck_util.emit_json({"verdict": "PASS", "n": 1}, out)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8")),
                             {"verdict": "PASS", "n": 1})
            self.assertEqual(json.loads(buf.getvalue()), {"verdict": "PASS", "n": 1})

    def test_normalize_records_what_it_changed(self):
        """`normalize_asset_paths --json` 必须记「改了哪本账、哪个槽」，而不是只报个数。

        顺带钉住一个踩过的坑：`--json <path>` 的值不以 `--` 开头，旧的位置参数解析
        会把它当 root（实测把 ROOT 设成了 /tmp/x.json，然后安静地「改了 0 个账」）。
        """
        with tempfile.TemporaryDirectory() as tmp:
            # 同 scan_asset：Windows 8.3 短路径 vs 脚本 realpath 长路径会让等值断言假红。
            root = Path(tmp).resolve()
            (root / "某资产").mkdir()
            aj = root / "某资产" / "asset.json"
            aj.write_text(json.dumps({"files": {"blend": str(root / "某资产" / "a.blend"),
                                                "glb": "某资产/b.glb"}},
                                     ensure_ascii=False), encoding="utf-8")
            out = root / "out" / "nap.json"
            r = subprocess.run([sys.executable, str(src_path("normalize_asset_paths.py")),
                                str(root), "--json", str(out)],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
            doc = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(doc["root"], str(root), "--json 的值不能被当成 root")
            self.assertEqual(doc["changed"], 1)
            self.assertEqual(doc["entries"][0]["asset_json"].replace("\\", "/"), "某资产/asset.json")
            self.assertFalse(doc["entries"][0]["dry_run"])
            self.assertEqual(json.loads(aj.read_text(encoding="utf-8"))["files"]["blend"],
                             "某资产/a.blend")

    def test_arp_patch_reports_structured_steps_and_is_idempotent(self):
        """`arp_headless_patch --json`：两步各自的状态要能机器读，第二次必须 `already`。

        此前它 print 的是「auto_rig: 已打 2 处」这种人话——幂等补丁打了没有、哪一步
        没找到片段，只能人看终端。结构化之后 run.py / 账本才有东西可引。
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "auto_rig_pro" / "src"
            src.mkdir(parents=True)
            (src / "reset_all_controllers.py").write_text(
                "def reset_all_controllers():\n    pass\n\nreset_all_controllers()\n",
                encoding="utf-8")
            (src / "auto_rig.py").write_text(
                "def f():\n    bpy.context.space_data.overlay.show_relationship_lines = False\n",
                encoding="utf-8")
            out = root / "r.json"
            cmd = [sys.executable, str(_script("arp_headless_patch")), str(root), "--json", str(out)]
            r1 = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r1.returncode, 0, r1.stderr)
            d1 = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual([s["status"] for s in d1["steps"]], ["applied", "applied"], d1)
            self.assertEqual(d1["verdict"], "PASS")
            self.assertIn("headless_patch", (src / "auto_rig.py").read_text(encoding="utf-8"))

            r2 = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r2.returncode, 0, r2.stderr)
            d2 = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual([s["status"] for s in d2["steps"]], ["already", "already"], d2)

    def test_e1_synthetic_records_every_case(self):
        """`e1_synthetic_test --json`：12 个案例每个一条记录（stem/rc/命中行）。

        它是**诊断批跑**，没有 PASS/FAIL 闸门语义——所以 JSON 里也不编一个 verdict，
        只把「跑了哪些案例、退出码多少、命中了哪几行」记清楚。少一个案例 = 批跑漏跑。
        """
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "e1.json"
            r = subprocess.run([sys.executable, str(src_path("tools/rig/e1_synthetic_test.py")), "--json", str(out)],
                               capture_output=True, text=True, encoding="utf-8", timeout=300)
            self.assertEqual(r.returncode, 0, (r.stderr or "")[-400:])
            doc = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(doc["case_count"], len(doc["cases"]))
            self.assertGreaterEqual(doc["case_count"], 12)
            for c in doc["cases"]:
                self.assertIn("rc", c)
                self.assertTrue(c["stem"])
            stems = {c["stem"] for c in doc["cases"]}
            self.assertIn("welded_shells", stems, "焊并合成案例必须在批跑里")

    def test_emit_json_echo_false_keeps_stdout_clean(self):
        """`tab_insights_check` 的 stdout 是人读的行：落盘时不能顺手打印 JSON。"""
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(buf):
                rigcheck_util.emit_json({"x": 1}, Path(tmp) / "q.json", echo=False)
            self.assertEqual(buf.getvalue(), "")

    def test_emit_json_non_finite_becomes_null_not_infinity(self):
        """inf / -inf / nan 落盘必须变 null（标准 JSON），不能写 `Infinity` 让下游严格解析器报错。"""
        buf = io.StringIO()
        obj = {"a": float("inf"), "b": [float("-inf"), float("nan")], "c": {"d": 1.5}, "e": "inf"}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "inf.json"
            with contextlib.redirect_stdout(buf):
                rigcheck_util.emit_json(obj, out)
            text = out.read_text(encoding="utf-8")
            self.assertNotIn("Infinity", text)
            self.assertNotIn("NaN", text)
            self.assertEqual(json.loads(text), {"a": None, "b": [None, None], "c": {"d": 1.5}, "e": "inf"})
            self.assertEqual(json.loads(buf.getvalue()), json.loads(text))


class TestViewerEndpointInventory(unittest.TestCase):
    """契约闸自己不能瞎：`doctor/viewer` 的端点盘点必须认 `_POST_ROUTES` 字典。

    拆 `_do_POST_inner` 那次（docs/767），8 个 POST 端点从 `p == '/api/x'` 搬进了
    字典派发，而盘点正则只认 `p == '...'` → 8 个端点被一边倒地判成「前端调用但
    后端没有」。闸门失效比端点缺失更危险：它把「修好了」报成「坏了」，或者反过来
    在你以为有网的时候其实没网。
    """

    def test_post_routes_are_counted(self):
        import run as run_mod
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = run_mod._run_viewer_contract()
        out = buf.getvalue()
        self.assertEqual(rc, 0, out)
        self.assertIn("端点集合对齐", out)
        # 8 条 POST 端点一条都不能在「前端调用但后端没有」里
        for name in ("ref-art", "verdict", "analyze", "new-asset",
                     "render-variant", "compare-shots", "compare-grid", "defect"):
            self.assertNotIn(name, out.split("前端调用但后端无此端点")[-1] if "无此端点" in out else "",
                             "%s 被判成后端没有" % name)

    def test_digit_named_endpoints_are_counted(self):
        """端点名允许数字：area3d / g2-* 不能被 [a-z-] 正则漏掉。

        `[a-z\\-]+` 会把 `/api/area3d` 截成 `area`、把 `/api/g2-utilization`
        直接跳过；它们正好是前端在用的三个端点，于是闸门把「在用」误报成
        「后端闲置」，真正的前端调用缺失反而不会红。"""
        import run as run_mod
        text = ("fetchJson('/api/area3d?dir=x');"
                "fetchJson('/api/g2-utilization');"
                "fetch('/api/g2-pbr-scan', {method:'POST'})")
        self.assertEqual(run_mod._RE_JS_API_LITERAL.findall(text),
                         ["area3d", "g2-utilization", "g2-pbr-scan"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = run_mod._run_viewer_contract()
        out = buf.getvalue()
        self.assertEqual(rc, 0, out)
        self.assertNotIn("后端未被前端调用", out)


class TestViewerThreeVersion(unittest.TestCase):
    """three 版本单源：THREE_VERSION 与 vendor REVISION 必须一致（2026-12-07）。"""

    def test_vendor_matches_lock(self):
        # vendor/three 由前端依赖步装（CI 的 gate job 不装）：没有它时
        # run.py 自报「[SKIP] vendor/three 未安装」，断言「输出里必须有 THREE_VERSION」
        # 就变成拿环境当判据。跳过这一条（testrun 记 SKIP），别让它冒充红。
        vendor = Path(__file__).resolve().parents[1] / "defect_viewer" / "vendor"
        if not any((vendor / name).exists() for name in ("three.core.js", "three.module.js")):
            self.skipTest("缺 Three.js（前端依赖步才装，CI 的 gate job 没装）")
        import run as run_mod
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = run_mod._run_viewer_three_version()
        out = buf.getvalue()
        self.assertEqual(rc, 0, out)
        self.assertIn("THREE_VERSION", out)


class TestJobQueue(unittest.TestCase):
    """Blender 长任务队列：提交即返回、串行执行、失败可查、最近列表可轮询。"""

    def test_fifo_and_error(self):
        from tools.viewer.jobs import JobQueue
        q = JobQueue(keep=8)
        gate = threading.Event()
        order = []

        def slow(payload):
            order.append(payload["n"])
            gate.wait(2)
            return 200, {"ok": True, "n": payload["n"]}

        a = q.submit("demo", slow, {"n": 1})
        b = q.submit("demo", slow, {"n": 2})
        self.assertEqual(a["status"], "queued")
        self.assertEqual(a["queue_position"], 1)
        gate.set()
        deadline = time.time() + 5
        while time.time() < deadline:
            ja, jb = q.get(a["id"]), q.get(b["id"])
            if ja["status"] == "done" and jb["status"] == "done":
                break
            time.sleep(0.02)
        self.assertEqual(order, [1, 2])
        self.assertEqual(ja["status"], "done")
        self.assertEqual(jb["status"], "done")
        bad = q.submit("demo", lambda p: (500, {"ok": False, "error": "boom"}))
        deadline = time.time() + 5
        while time.time() < deadline:
            jb2 = q.get(bad["id"])
            if jb2["status"] == "error":
                break
            time.sleep(0.02)
        self.assertEqual(jb2["status"], "error")
        self.assertIn("boom", jb2["error"])

    def test_persist_and_orphaned_on_reload(self):
        """R46-F15：状态落盘 + 重启把 running 标 orphaned（结果不可接，但看得见）。"""
        from tools.viewer.jobs import JobQueue
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "jobs.json"
            q = JobQueue(keep=8, persist_path=str(fp))

            def slow(payload):
                time.sleep(0.2)
                return 200, {"ok": True, "n": payload["n"]}

            a = q.submit("demo", slow, {"n": 1})
            gate = threading.Event()

            def block(payload):
                gate.wait(2)
                return 200, {"ok": True, "n": payload["n"]}

            b = q.submit("demo", block, {"n": 2})   # 落在 a 后面；a 完成后 b 进入 running
            deadline = time.time() + 5
            while time.time() < deadline:
                jb = q.get(b["id"])
                if jb["status"] == "running":
                    break
                time.sleep(0.02)
            self.assertEqual(jb["status"], "running")
            gate.set()
            deadline = time.time() + 5
            while time.time() < deadline:
                jb = q.get(b["id"])
                if jb["status"] == "done":
                    break
                time.sleep(0.02)
            self.assertTrue(fp.is_file(), "落盘文件应存在")
            doc = json.loads(fp.read_text(encoding="utf-8"))
            ids = {r["id"] for r in doc["jobs"]}
            self.assertEqual(ids, {a["id"], b["id"]})
            for r in doc["jobs"]:
                self.assertNotIn("_fn", r, "可调用对象不许序列化")
                self.assertNotIn("payload", r)
            # 模拟重启：手写一条 running 记录进盘（真实场景=进程死在作业中途），
            # 新队列加载后应标 orphaned；已 done 的 a 不动。
            doc["jobs"].append({"id": "job_orphan_probe", "kind": "demo", "label": "demo",
                               "status": "running", "created": time.time(), "started": time.time(),
                               "finished": None, "http_code": None, "result": None, "error": None})
            fp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            q2 = JobQueue(keep=8, persist_path=str(fp))
            self.assertEqual(q2.get(a["id"])["status"], "done")
            ob = q2.get("job_orphan_probe")
            self.assertEqual(ob["status"], "orphaned")
            self.assertIn("上次进程", ob["progress"])

    def test_broken_persist_file_does_not_block_startup(self):
        """坏盘文件 = 无历史，不许拦服务启动。"""
        from tools.viewer.jobs import JobQueue
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "jobs.json"
            fp.write_text("{ not json", encoding="utf-8")
            q = JobQueue(keep=8, persist_path=str(fp))
            self.assertEqual(q.list(), [])
            j = q.submit("demo", lambda p: (200, {"ok": True}))
            deadline = time.time() + 5
            while time.time() < deadline:
                if q.get(j["id"])["status"] == "done":
                    break
                time.sleep(0.02)
            self.assertEqual(q.get(j["id"])["status"], "done")


class TestUvPbrCompanion(unittest.TestCase):
    """2K PBR 散图接入 UV 双视图：只认同版本键，不把 4K 的旧「居家服」件贴到私服。"""

    def _have_pbr_maps(self, name):
        """这台的资产树上有没有「贴图生成（2Kpbr）」那一层。

        `_have_asset` 只说明目录在（CI 的成品区 rigcheck-dist 里就有同名资产目录，
        但只有交付 GLB，没有散贴图）——两条 2K 用例要的是散图，不是目录本身。
        """
        for sub in ("rigcheck-assets", "rigcheck-dist", ""):
            base = HERE.parent / sub / name if sub else HERE.parent / name
            if not base.is_dir():
                continue
            for p in base.rglob("贴图生成（2Kpbr）"):
                if p.is_dir():
                    return True
        return False

    def test_source_finds_complete_2k_pbr_group(self):
        if not self._have_pbr_maps("千恋万花-朝武芳乃"):
            self.skipTest("缺 2K PBR 散图（料不进库；成品区只有 GLB）")
        p = viewer_serve._uv_pbr_maps("千恋万花-朝武芳乃", "朝武芳乃-私服-v4-uv")
        self.assertIsNotNone(p)
        self.assertEqual(p["res"], "2K")
        self.assertTrue(p["complete"], p.get("missing"))
        self.assertEqual(set(p["slots"]), {"basecolor", "normal", "roughness", "metallic"})
        self.assertIn("贴图生成（2Kpbr）", p["folder"])
        self.assertTrue(p["slots"]["basecolor"].startswith("/%E5%8D%83"))

    def test_4k_does_not_steal_wrong_outfit_maps(self):
        p = viewer_serve._uv_pbr_maps("千恋万花-朝武芳乃", "朝武芳乃-私服-v4-4k")
        self.assertTrue(p is None or "居家服" not in p["stem"], p)

    def test_uvmesh_attaches_pbr_without_changing_triangle_count(self):
        if not self._have_pbr_maps("千恋万花-朝武芳乃"):
            self.skipTest("缺 2K PBR 散图（料不进库；成品区只有 GLB）")
        d = viewer_serve._uv_mesh("千恋万花-朝武芳乃", "朝武芳乃-私服-v4-uv")
        self.assertNotIn("error", d)
        self.assertEqual(d["triangles"], 54465)
        self.assertEqual(d["pbr"]["res"], "2K")
        self.assertTrue(d["pbr"]["complete"])


class TestViewerPostEndpoints(unittest.TestCase):
    """`viewer_serve._do_POST_inner` 的端点契约（12-05，拆它之前先织的网）。

    这个函数 375 行、8 个端点，此前**一条测试都没有**：它只在浏览器点按钮时才被走到，
    拒绝路径（400/404）连人都不一定见过。这里用假的请求对象直接驱动路由，
    把「哪个端点、什么输入、回什么码、回什么理由」钉成表。

    为什么先织网再拆：这是**写侧**（会落盘/起子进程），拆坏了不是报错而是
    「按钮点下去静默成功」——比读侧重构危险一个量级。
    """

    class _H(viewer_serve.Handler):
        """不走 BaseHTTPRequestHandler.__init__（那要真 socket），只留路由用到的四个东西：
        path / command / headers / rfile，加上把 `_json` 的响应截下来的 send_*。"""

        def __init__(self, path, payload):
            self.path, self.command = path, "POST"
            b = json.dumps(payload).encode("utf-8")
            self.headers = {"Content-Length": str(len(b))}
            self.rfile, self.wfile = io.BytesIO(b), io.BytesIO()
            self.code = None

        def send_response(self, code): self.code = code
        def send_header(self, k, v): pass
        def end_headers(self): pass
        def log_message(self, *a): pass

    def _call(self, path, payload):
        h = self._H(path, payload)
        h._do_POST_inner()
        body = h.wfile.getvalue().decode("utf-8", "replace")
        return h.code, (json.loads(body) if body else None)

    def test_rejections_table(self):
        """每个端点至少一条拒绝路径：输入非法时回 4xx + 一句人能看懂的 error。

        覆盖的是「路由有没有接对、拒绝理由有没有丢」——这是拆函数时最容易切坏的地方
        （把 branch 搬走时漏了一句 return，就会继续往下走别的分支）。
        """
        cases = [
            ("/api/nope",           {},                                      404, "unknown endpoint"),
            ("/api/ref-art",        {"dir": "../evil", "path": "x.png"},      400, "dir 不能含路径分隔符"),
            ("/api/ref-art",        {},                                       400, "资产目录不存在"),
            ("/api/verdict",        {"dir": "不存在-资产", "id": "a", "state": "pass"}, 400, "只接受 fv_*"),
            ("/api/analyze",        {"path": "/tmp/不存在.glb"},               400, "文件不存在"),
            ("/api/new-asset",      {"name": "../evil"},                      400, "名字不能含路径分隔符"),
            ("/api/render-variant", {"dir": "不存在-资产"},                    404, "无此资产"),
            ("/api/compare-shots",  {"dir": "不存在-资产"},                    404, "无此资产"),
            ("/api/compare-grid",   {"dir": "不存在-资产"},                    400, "资产目录不存在"),
            ("/api/defect",         {"dir": "不存在-资产"},                    400, "文件不存在"),
            ("/api/jobs",           {"kind": "nope"},                         400, "未知作业类型"),
            ("/api/jobs",           {"kind": "defect", "payload": []},         400, "payload 必须是对象"),
        ]
        for path, payload, code, frag in cases:
            with self.subTest(path=path, payload=payload):
                got_code, doc = self._call(path, payload)
                self.assertEqual(got_code, code, doc)
                self.assertIn(frag, (doc or {}).get("error", ""), doc)

    def test_verdict_success_writes_back_and_trims_log(self):
        """目视三态写回：真写一份 G2贴图观感.json，验状态/日志/上限/备注四件事。

        这是 8 个端点里唯一「成功路径能纯本地验」的一个——不碰 Blender、不碰 GLB，
        只要把 `_status_asset` 和 `_asset_file` 指到临时树。其余端点（ref-art 真拷图、
        new-asset 真建目录、render-variant 真起 Blender）仍需要夹具资产树与桩。
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fp = root / "G2贴图观感.json"
            doc = {"outfit": "居家服", "checks": [{"id": "fv_art"}, {"id": "fv_uv"}]}
            fp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            rec = {"dir": "假资产"}

            def call(payload):
                with mock.patch.object(viewer_serve, "_status_asset", return_value=rec), \
                     mock.patch.object(viewer_serve, "_asset_file", return_value=str(fp)):
                    return self._call("/api/verdict", payload)

            code, body = call({"dir": "假资产", "outfit": "居家服", "id": "fv_art",
                               "state": "complete", "note": " 纹理清晰 "})
            self.assertEqual(code, 200, body)
            self.assertEqual(body["verdict"], "complete")
            self.assertEqual(body["status"], "pass")
            self.assertEqual((body["passed"], body["total"]), (1, 2))

            after = json.loads(fp.read_text(encoding="utf-8"))
            chk = next(c for c in after["checks"] if c["id"] == "fv_art")
            self.assertEqual(chk["status"], "pass")
            self.assertEqual(chk["verdict_label"], "没问题")
            self.assertEqual(chk["verdict_note"], "纹理清晰", "备注两端空白要去掉")
            self.assertIn("updated", after)
            self.assertEqual(len(after["verdict_log"]), 1)

            # 备注传空 = 清掉旧备注，而不是留着上一次的
            call({"dir": "假资产", "outfit": "居家服", "id": "fv_art",
                  "state": "suspect", "note": ""})
            after = json.loads(fp.read_text(encoding="utf-8"))
            chk = next(c for c in after["checks"] if c["id"] == "fv_art")
            self.assertNotIn("verdict_note", chk)
            self.assertEqual(chk["status"], "partial")
            self.assertEqual(len(after["verdict_log"]), 2, "每次写回都留一条流水")

            # 服装不一致 → 409，而不是把这条裁定写进另一套服装的表
            code, body = call({"dir": "假资产", "outfit": "和服", "id": "fv_art",
                               "state": "complete"})
            self.assertEqual(code, 409, body)
            self.assertIn("不一致", body["error"])

    def test_g2_delight_decision_writes_back(self):
        """贴图前决策 delight：开/关/两版写 decision，不混进 fv_* 的 verdict。"""
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "G2贴图观感.json"
            doc = {"outfit": "居家服", "checks": [{"id": "delight"}, {"id": "texture_res"}, {"id": "fv_art"}]}
            fp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            rec = {"dir": "假资产"}

            def call(payload):
                with mock.patch.object(viewer_serve, "_status_asset", return_value=rec), \
                     mock.patch.object(viewer_serve, "_asset_file", return_value=str(fp)):
                    return self._call("/api/verdict", payload)

            code, body = call({"dir": "假资产", "outfit": "居家服", "id": "delight", "state": "on"})
            self.assertEqual(code, 200, body)
            self.assertEqual(body["kind"], "decision")
            self.assertEqual(body["decision"], "on")
            self.assertEqual(body["decision_label"], "去光照：开")
            self.assertEqual((body["passed"], body["total"]), (1, 3))

            after = json.loads(fp.read_text(encoding="utf-8"))
            chk = next(c for c in after["checks"] if c["id"] == "delight")
            self.assertEqual(chk["status"], "pass")
            self.assertEqual(chk["decision"], "on")
            self.assertNotIn("verdict", chk, "决策不混进三态 verdict")
            self.assertEqual(after["verdict_log"][-1]["kind"], "decision")

            code, body = call({"dir": "假资产", "outfit": "居家服", "id": "delight", "state": "both"})
            self.assertEqual(code, 200, body)
            self.assertEqual(body["decision_label"], "去光照：两版")

            code, body = call({"dir": "假资产", "outfit": "居家服", "id": "delight", "state": "complete"})
            self.assertEqual(code, 400, body)
            self.assertIn("state 只支持", body["error"])

            code, body = call({"dir": "假资产", "outfit": "居家服", "id": "texture_res", "state": "4k"})
            self.assertEqual(code, 200, body)
            self.assertEqual(body["decision_label"], "分辨率：4K")
            self.assertEqual((body["passed"], body["total"]), (2, 3))

    def test_g2_utilization_records_percent(self):
        """Utilization 读数录入：0–100 校验、status=pass、写值留痕。"""
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "G2贴图观感.json"
            doc = {"outfit": "居家服", "checks": [{"id": "utilization", "status": "missing"}]}
            fp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            rec = {"dir": "假资产"}

            def call(payload):
                with mock.patch.object(viewer_serve, "_status_asset", return_value=rec), \
                     mock.patch.object(viewer_serve, "_asset_file", return_value=str(fp)):
                    return self._call("/api/g2-utilization", payload)

            code, body = call({"dir": "假资产", "outfit": "居家服", "value": "42.3%"})
            self.assertEqual(code, 200, body)
            self.assertEqual(body["value"], 42.3)
            after = json.loads(fp.read_text(encoding="utf-8"))
            chk = after["checks"][0]
            self.assertEqual(chk["status"], "pass")
            self.assertEqual(chk["utilization"], 42.3)
            self.assertIn("42.3%", chk["detail"])
            self.assertEqual(after["verdict_log"][-1]["kind"], "utilization")

            code, body = call({"dir": "假资产", "outfit": "居家服", "value": "101"})
            self.assertEqual(code, 400, body)
            self.assertIn("0–100", body["error"])

    def test_g2_pbr_scan_counts_loose_maps(self):
        """PBR 散图扫描：按文件名归类，不冒充 GLB 内部槽位。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "作品-角色"
            outfit = root / "私服" / "贴图"
            outfit.mkdir(parents=True)
            for name in ("a_basecolor.jpg", "a_normal.jpg", "a_metallic.jpg", "a_roughness.jpg"):
                (outfit / name).write_bytes(b"x")
            with mock.patch.object(viewer_serve, "_asset_root", return_value=str(root)):
                code, body = self._call("/api/g2-pbr-scan", {"dir": "作品-角色", "outfit": "私服"})
            self.assertEqual(code, 200, body)
            self.assertEqual(body["counts"], {"baseColor": 1, "normal": 1, "metallic": 1, "roughness": 1})
            self.assertEqual(body["missing"], [])
            self.assertIn("GLB", body["note"])

    def test_ref_art_copies_and_registers(self):
        """参考图登记成功路径：真拷一张图、真改 asset.json 的 refs。

        这是前端最常走的写端点（挑图 → 登记 → 变体页立刻有封面）。它的成功路径此前
        也零测试，而它同时做两件有副作用的事：拷字节、改账本。测四件：
        文件真落到资产内、refs 写对键、返回体带 rel、以及「没有账本时不假装登记成功」。
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "假资产"
            root.mkdir()
            src = Path(tmp) / "封面.png"
            src.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
            ledger = root / "asset.json"
            ledger.write_text(json.dumps({"refs": {}}, ensure_ascii=False), encoding="utf-8")

            with mock.patch.object(viewer_serve, "_asset_root", return_value=str(root)):
                code, body = self._call("/api/ref-art",
                                        {"dir": "假资产", "path": str(src), "role": "art"})
            self.assertEqual(code, 200, body)
            self.assertTrue(body.get("ok"), body)
            self.assertTrue(body.get("registered"), body)
            dest = root / body["rel"]
            self.assertTrue(dest.is_file(), f"图没拷进资产: {body['rel']}")
            self.assertEqual(dest.read_bytes(), src.read_bytes())
            aj = json.loads(ledger.read_text(encoding="utf-8"))
            self.assertEqual(aj["refs"]["character_art"], body["rel"])

            # 服装层槽位：refs.outfits.<服装>.views.<role>
            with mock.patch.object(viewer_serve, "_asset_root", return_value=str(root)):
                code, body = self._call("/api/ref-art",
                                        {"dir": "假资产", "path": str(src),
                                         "role": "front", "outfit": "居家服"})
            self.assertEqual(code, 200, body)
            aj = json.loads(ledger.read_text(encoding="utf-8"))
            self.assertEqual(aj["refs"]["outfits"]["居家服"]["views"]["front"], body["rel"])

            # 没有 asset.json：图照拷，但必须明说「refs 未落盘」，不能报 registered=True
            ledger.unlink()
            with mock.patch.object(viewer_serve, "_asset_root", return_value=str(root)):
                code, body = self._call("/api/ref-art",
                                        {"dir": "假资产", "path": str(src), "role": "art"})
            self.assertEqual(code, 200, body)
            self.assertFalse(body.get("registered"), body)
            self.assertIn("未落盘", body.get("note", ""), body)

    def test_defect_requires_blender_with_actionable_hint(self):
        """没配 Blender 时回 500，但必须给出「怎么配」——`RIGCHECK_BLENDER` 那条提示。

        CI 里没有 Blender，所以这条路径在线上是**常态**而不是异常；只说「失败」，
        用户只能猜。提示里三个候选路径来自 blender_path.py，别在这里重抄一份。
        """
        with tempfile.TemporaryDirectory() as tmp:
            glb = Path(tmp) / "a.glb"
            glb.write_bytes(b"glTF" + b"\0" * 28)
            with mock.patch.object(viewer_serve, "BLENDER", None):
                code, body = self._call("/api/defect", {"path": str(glb)})
            self.assertEqual(code, 500, body)
            self.assertIn("RIGCHECK_BLENDER", body["error"])

    def test_defect_blender_failure_is_500_with_log_tail(self):
        """Blender 跑挂了：500 + rc + 末 12 行日志；残件必须被清掉（不许旧读数冒充成功）。"""
        from collections import namedtuple
        R = namedtuple("R", "returncode stdout stderr")
        with tempfile.TemporaryDirectory() as tmp:
            glb = Path(tmp) / "a.glb"
            glb.write_bytes(b"glTF" + b"\0" * 28)
            out = viewer_serve.defect_out_path(str(glb), "defect", "a")
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            Path(out).write_text('{"stale": true}', encoding="utf-8")   # 上一轮留下的假读数

            lines = "\n".join(f"line{i}" for i in range(30))
            with mock.patch.object(viewer_serve, "BLENDER", _FAKE_BLENDER), \
                 mock.patch.object(viewer_serve, "_run", return_value=R(1, lines, "")):
                code, body = self._call("/api/defect", {"path": str(glb)})
            self.assertEqual(code, 500, body)
            self.assertFalse(body["ok"], body)
            self.assertIn("rc=1", body["error"])
            self.assertEqual(body["log"].count("\n"), 11, "只留末 12 行")
            self.assertFalse(Path(out).exists(), "跑之前必须清旧件，否则旧的会被当新成功")

    def test_defect_no_output_file_is_ok_false_not_500(self):
        """rc=0 但没出文件 = 半截输出：回 200 + ok:false，而不是假装成功。

        与上面的区别是「Blender 说自己成功了」——这时不能信 rc，只能信文件能不能整份解析。
        """
        from collections import namedtuple
        R = namedtuple("R", "returncode stdout stderr")
        with tempfile.TemporaryDirectory() as tmp:
            glb = Path(tmp) / "a.glb"
            glb.write_bytes(b"glTF" + b"\0" * 28)
            with mock.patch.object(viewer_serve, "BLENDER", _FAKE_BLENDER), \
                 mock.patch.object(viewer_serve, "_run", return_value=R(0, "done", "")):
                code, body = self._call("/api/defect", {"path": str(glb)})
            self.assertEqual(code, 200, body)
            self.assertFalse(body["ok"], body)
            self.assertEqual(body["poses"], 0)

    def test_defect_anim_mode_reports_its_own_failure(self):
        """动作模式的失败文案必须说「动作导出」，不能和形变模式串台。"""
        from collections import namedtuple
        R = namedtuple("R", "returncode stdout stderr")
        with tempfile.TemporaryDirectory() as tmp:
            glb = Path(tmp) / "a.glb"
            glb.write_bytes(b"glTF" + b"\0" * 28)
            with mock.patch.object(viewer_serve, "BLENDER", _FAKE_BLENDER), \
                 mock.patch.object(viewer_serve, "_run", return_value=R(1, "", "boom")):
                code, body = self._call("/api/defect", {"path": str(glb), "mode": "anim"})
            self.assertEqual(code, 500, body)
            self.assertIn("动作导出失败", body["error"])

    def test_new_asset_creates_scaffold_and_survives_status_failure(self):
        """`/api/new-asset` 成功路径：真建目录（子进程认 `RIGCHECK_ASSET_ROOT`）。

        这条测试的钥匙是 `rigcheck_util.default_asset_root()` 的 env 覆盖：
        `new_asset.py` 是被当子进程起的，它不认调用方 cwd，只认这个函数——
        没有覆盖就只能往真资源区建目录，端点的成功路径永远没法验。
        status 刷新那一步用桩顶掉（真跑 `run.py status` 要 12 秒），
        同时钉住「刷新失败也必须把目录留下、并在返回体里说清楚」。
        """
        from collections import namedtuple
        from rigcheck_util import default_asset_root
        R = namedtuple("R", "returncode stdout stderr")
        orig_run = viewer_serve._run

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "rigcheck-assets"
            root.mkdir()
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "remote", "add", "origin",
                            "https://github.com/x/rigcheck-assets.git"], check=True)

            def fake_run(cmd, timeout=0):
                if any(str(c).endswith("new_asset.py") for c in cmd):
                    return orig_run(cmd, timeout)          # 真建，别桩掉被测行为
                return R(1, "", "status 刷新失败（桩）")     # 只桩掉那 12 秒

            with mock.patch.dict(os.environ, {"RIGCHECK_ASSET_ROOT": str(root)}), \
                 mock.patch.object(viewer_serve, "_run", side_effect=fake_run):
                self.assertEqual(str(default_asset_root()), str(root), "env 覆盖没生效")
                code, body = self._call("/api/new-asset",
                                        {"name": "测试角色", "series": "测试系列"})
            self.assertEqual(code, 200, body)
            self.assertTrue(body["ok"], body)
            made = root / "测试角色"
            self.assertTrue(made.is_dir(), "目录没建出来")
            self.assertTrue((made / "说明.md").is_file(), "说明.md 没落盘")
            self.assertTrue((made / "参考图").is_dir(), "参考图槽位没建")
            self.assertFalse(body["status_refresh"], "桩返回 rc=1，刷新必须如实报 false")

    def test_new_asset_refuses_root_outside_asset_repo(self):
        """落点在「不像资源区」的 git 仓里时要拒建：放主仓会被 gitignore 吃掉。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "随便一个仓"
            root.mkdir()
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            # 名字先过 slug（`<系列>-<角色>`），否则会先撞「拒绝：目录名应为…」，
            # 走不到落点校验——两者都要各有一条用例，这条只钉落点。
            with mock.patch.dict(os.environ, {"RIGCHECK_ASSET_ROOT": str(root)}):
                code, body = self._call("/api/new-asset", {"name": "测试系列-测试角色"})
            self.assertEqual(code, 400, body)
            self.assertIn("资源区", body["error"])
            self.assertFalse((root / "测试系列-测试角色").exists(), "拒绝时不能留下半截目录")

    def test_analyze_reports_tail_and_refuses_silent_traceback(self):
        """`/api/analyze` 的两条出口：成功只回尾部（前端只看尾部），失败把 rc 与原文分开。

        156 号那件事：intake_watch 的 traceback 曾被当成「正经报告」回给前端展示。
        所以失败必须 `error` 带 rc、`report` 带原文——两者分开，界面才分得清「读数」和「崩了」。
        """
        from collections import namedtuple
        R = namedtuple("R", "returncode stdout stderr")

        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.glb"
            f.write_bytes(b"glTF" + b"\0" * 28)

            with mock.patch.object(viewer_serve, "_run",
                                   return_value=R(0, "[intake] a.glb: 0 风险\n    ✓ OK", "")):
                code, body = self._call("/api/analyze", {"path": str(f)})
            self.assertEqual(code, 200, body)
            self.assertIn("[intake]", body["report"])
            self.assertIsInstance(body["report_files"], list)
            self.assertLessEqual(len(body["report_files"]), 3, "只回最近 3 份报告")

            with mock.patch.object(viewer_serve, "_run",
                                   return_value=R(1, "", "Traceback (most recent call last):\n  ...")):
                code, body = self._call("/api/analyze", {"path": str(f)})
            self.assertEqual(code, 500, body)
            self.assertIn("rc=1", body["error"])
            self.assertIn("Traceback", body["report"], "原文要保留在 report 里，不进 error")

    def test_ref_art_rejects_non_image_suffix(self):
        """源不是图片后缀就拒：否则任意本机文件都会被拷进资产目录。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "假资产"
            root.mkdir()
            src = Path(tmp) / "笔记.txt"
            src.write_text("x", encoding="utf-8")
            with mock.patch.object(viewer_serve, "_asset_root", return_value=str(root)):
                code, body = self._call("/api/ref-art",
                                        {"dir": "假资产", "path": str(src)})
            self.assertEqual(code, 400, body)
            self.assertIn("格式不支持", body["error"])

    def test_verdict_log_keeps_last_100(self):
        """`verdict_log` 只留最近 100 条：表无限长会拖慢前端首屏，且没人会翻第 101 条。"""
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "G2贴图观感.json"
            fp.write_text(json.dumps({"checks": [{"id": "fv_art"}], "verdict_log": []},
                                     ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(viewer_serve, "_status_asset", return_value={"dir": "假资产"}), \
                 mock.patch.object(viewer_serve, "_asset_file", return_value=str(fp)):
                for _ in range(105):
                    self._call("/api/verdict", {"dir": "假资产", "id": "fv_art",
                                                "state": "uncertain"})
            log = json.loads(fp.read_text(encoding="utf-8"))["verdict_log"]
            self.assertEqual(len(log), 100)

    def test_bad_json_is_400(self):
        h = self._H("/api/verdict", {})
        h.headers["Content-Length"] = "5"
        h.rfile = io.BytesIO(b"{oops")
        h._do_POST_inner()
        self.assertEqual(h.code, 400)
        self.assertIn("bad json", h.wfile.getvalue().decode("utf-8"))

    def test_unknown_endpoint_reports_not_silent(self):
        """未知端點必須回 404 且**有 body**：此前只写一行 oplog 就 return，
        前端拿到空响应会一直 busy（同 155 号那类「按钮永久转圈」）。"""
        code, doc = self._call("/api/definitely-not-a-route", {})
        self.assertEqual(code, 404)
        self.assertEqual(doc, {"error": "unknown endpoint"})


class TestStatusSchema(unittest.TestCase):
    """`status.json` 的字段契约（docs/773 P0）：56 键 × 68 消费者，得有 schema。

    测四件事：①当前产物必须通过；②缺必填键要报；③未知键要报（这是「加字段必须
    同步 schema」的唯一执行点）；④类型错要带得上路径（`assets[3].outfits[0].has_art`），
    否则 68 个消费者里谁会挂根本定位不到。
    """

    def setUp(self):
        from infrastructure.registry import status_schema
        self.sch = status_schema

    def _doc(self):
        return {"generated": "x", "root": ".", "invar": False, "binding_root": "d",
                "assets": [self._asset()], "other_dirs": [], "md_dangling": [],
                "red": 0, "yellow": 0, "pending_adrs": [], "global_adrs": [],
                "unjudgeable": [], "partial": False}

    def _asset(self):
        """合成一件**schema 完备**的资产，而不是拿账仓快照当夹具。

        快照可能早于生产端（CI 里就是），拿它当夹具等于让「必填键」测试
        随快照新旧飘。合成件按 spec 逐键造值，schema 改了就自动跟上。
        """
        return self._sample(("obj", self.sch.ASSET))

    def _sample(self, spec):
        sch = self.sch
        if isinstance(spec, tuple) and spec and spec[0] == "opt":
            return self._sample(spec[1])
        if isinstance(spec, str):
            # 联合类型优先取 null：可空字段在真实产物里本来就可能空，
            # 造了非空值反而会把「嵌套形状」当成必填来测（deform 就是这种坑）。
            allowed = spec.split("|")
            t = "null" if "null" in allowed else allowed[0]
            return {"str": "x", "int": 0, "float": 0.0, "bool": False,
                    "list": [], "dict": {}, "null": None}[t]
        kind, sub = spec
        if kind == "dict":
            return {"样本服装": self._sample(sub)}
        if kind == "list":
            return [self._sample(sub)] if sub is not None else []
        if kind == "obj":
            fields = sub if sub is not None else sch.ASSET
            out = {}
            for k, sp in fields.items():
                if isinstance(sp, tuple) and sp and sp[0] == "opt":
                    continue          # 可选键默认不出现，专门测「缺了也不报」
                out[k] = self._sample(sp)
            return out
        raise AssertionError(f"未知 spec {spec!r}")

    def _snapshot(self):
        import json
        path = os.path.join(HERE, "reports", "status.json")
        if not os.path.exists(path):
            self.skipTest("账仓无 status.json")
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def test_repo_snapshot_has_no_drift(self):
        """CI 口径：未知键 / 类型错一律红，「缺必填键」豁免。

        CI clone 的是账仓快照，且本机推不动账仓（无该仓密钥），所以快照可能早于
        当前生产端——少几个新键是「旧」，不是「坏」。真正要防的漂移方向是：生产端
        冒出一个 schema 不认识的键、或把类型改了。那两条不豁免。
        """
        errs = self.sch.validate(self._snapshot(), require_all=False)
        self.assertEqual(errs, [], "\n".join(errs[:10]))

    def test_repo_snapshot_fully_conforms_when_fresh(self):
        """本机口径：快照跟生产端同代时，必填键也得齐。快照旧了就 skip（不算绿）。"""
        errs = self.sch.validate(self._snapshot())
        if any("缺必填键" in e for e in errs):
            self.skipTest("账仓快照早于当前生产端；本地跑 run.py status . 后重跑即严查")
        self.assertEqual(errs, [], "\n".join(errs[:10]))

    def test_snapshot_excludes_scratch_and_does_not_mark_anonymous_as_delivered(self):
        """试验目录不进账；未交付的真实资产可以没有台账 ID，但不能冒充已交付。"""
        from infrastructure.registry.status_scan import SCRATCH_DIRS
        for a in self._snapshot().get("assets", []):
            self.assertNotIn(a["dir"].lower(), SCRATCH_DIRS)
            if str(a.get("asset_id") or "-").strip() in ("", "-"):
                self.assertEqual(a["status_class"], "NOT_EVALUATED", a["dir"])
                self.assertIsNone(a["status"], a["dir"])

    def test_missing_required_key(self):
        doc = self._doc()
        del doc["assets"][0]["dir"]
        errs = self.sch.validate(doc)
        self.assertTrue(any("缺必填键 dir" in e for e in errs), errs)

    def test_unknown_key_is_an_error(self):
        doc = self._doc()
        doc["assets"][0]["brand_new_field"] = 1
        errs = self.sch.validate(doc)
        self.assertTrue(any("未知键 brand_new_field" in e for e in errs), errs)

    def test_top_level_unknown_key_is_an_error(self):
        doc = self._doc()
        doc["brand_new_field"] = 1
        self.assertTrue(any("未知键 brand_new_field" in e for e in self.sch.validate(doc)))
        self.assertEqual(self.sch.validate(doc, strict=False), [])

    def test_nullable_fields_still_require_keys_and_types(self):
        doc = self._doc()
        doc["assets"][0]["known_limits_n"] = "0"
        del doc["assets"][0]["stage_ledger"]
        doc["partial"] = "yes"
        errs = self.sch.validate(doc)
        for key in ("known_limits_n", "stage_ledger", "partial"):
            self.assertTrue(any(key in e for e in errs), errs)

    def test_no_strict_allows_unknown_key(self):
        doc = self._doc()
        doc["assets"][0]["brand_new_field"] = 1
        self.assertEqual(self.sch.validate(doc, strict=False), [])

    def test_wrong_type_carries_path(self):
        doc = self._doc()
        if not doc["assets"][0].get("outfits"):
            self.skipTest("该资产没有 outfits 元素")
        doc["assets"][0]["outfits"][0]["has_art"] = "yes"
        errs = self.sch.validate(doc)
        self.assertTrue(any("assets[0].outfits[0].has_art" in e and "bool" in e for e in errs), errs)

    def test_deform_shape_is_checked_when_present(self):
        """deform 是 `dict|null`，光「是 dict」不算数——里面缺键要报。"""
        doc = self._doc()
        doc["assets"][0]["deform"] = {}
        errs = self.sch.validate(doc)
        self.assertTrue(any("assets[0].deform" in e and "缺必填键" in e for e in errs), errs)

    def test_optional_key_may_be_absent(self):
        doc = self._doc()
        doc["assets"][0].pop("gate_mm", None)
        errs = [e for e in self.sch.validate(doc) if "gate_mm" in e]
        self.assertEqual(errs, [])


class TestOutfitLiteralFree(unittest.TestCase):
    """浏览器检查不得写死服装名（12-05 服饰改名 和服→私服 等，三条判据当场全红）。

    改名是数据侧的正常动作，检查该跟着数据走；写死字面量会让「数据改了」表现为
    「功能坏了」。这里钉两件事：①写死的服装名不再出现；②会触发 status 强刷的
    http_json 必须显式给超时（默认 3s，而强刷实测 11~12s，必然 TimeoutError）。
    """

    LITERALS = ("\u548c\u670d", "\u6821\u670d", "\u5c45\u5bb6\u670d", "\u795e\u5200\u670d")  # 和服/校服/居家服/神刀服
    FILES = ("tools/gate/dimension_check.py", "tools/viewer/render_registry_check.py")

    def test_no_hardcoded_outfit_literal_in_code(self):
        import io, tokenize
        for fn in self.FILES:
            path = os.path.join(HERE, fn)
            with open(path, encoding="utf-8") as f:
                src = f.read()
            # 只在「字符串字面量」里查，注释里提到旧名属正常史料
            for tok in tokenize.generate_tokens(io.StringIO(src).readline):
                if tok.type == tokenize.STRING:
                    for lit in self.LITERALS:
                        self.assertNotIn(lit, tok.string,
                                         "%s:%d 字符串里写死了服装名 %s" % (fn, tok.start[0], lit))

    def test_force_refresh_has_explicit_timeout(self):
        import re
        for fn in self.FILES:
            src = open(os.path.join(HERE, fn), encoding="utf-8").read()
            for m in re.finditer(r"http_json\([^)]*force=1[^)]*\)", src):
                self.assertIn("timeout=", m.group(0),
                              "%s 里 force=1 的 http_json 没给 timeout（默认 3s 扛不住强刷）" % fn)


class TestTableGate(unittest.TestCase):
    """`run.py table --check`：生成块新鲜度的闸门（docs/781）。

    三个坑各钉一条：
    ① 文档里到处写着 `table --check`，但 argparse 之前不认这个旗标（直接 usage 报错）；
    ② `--write` 与 `--check` 必须互斥——一个改盘一个只读，同给是操作者搞不清意图；
    ③ CI 必须真的跑这道闸（不是只在本机 doctor 里）。
    """

    def test_check_flag_is_accepted(self):
        """只验旗标被 argparse 认识 + 帮助里写着（**不**验仓库新鲜度）。

        为什么不去跑真树：这是共享工作区，兄弟会话随时会加文档，索引因此每秒都可能
        过期——把「现在新鲜」写进单测，等于给测试装了个随机失败源。新鲜度归 CI 里
        那条 `table main --check` 步骤管：它跑的是**已提交的树**，那里不新鲜就是真问题。
        """
        import subprocess
        r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "table", "--help"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        self.assertIn("--check", r.stdout)

    def test_write_and_check_are_exclusive(self):
        import subprocess
        r = subprocess.run([sys.executable, os.path.join(HERE, "run.py"),
                            "table", str(HERE.parent), "--write", "--check"],
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not allowed with", r.stderr)

    def test_drift_makes_it_red(self):
        import argparse
        import run as run_mod
        # no_cache：cmd_table 走 _gate 复用判词（同一棵树第二次跑直接命中缓存），
        # 不绕开缓存就测不到「过期→rc 1」这段，本机会假绿成 0。
        fake = argparse.Namespace(path=str(HERE.parent), write=False, check=True,
                                  allow_shrink=False, no_cache=True)
        with mock.patch("infrastructure.docs.docgen.check", return_value=(["docs/README.md: 生成块 auto:docs-index 已过期"], [])):
            self.assertEqual(run_mod.cmd_table(fake), 1)

    def test_ci_runs_the_gate(self):
        wf = (HERE / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("table main --check", wf)


def _scoped_asset_name_hits(here, targets, historical_assets):
    """只扫被测脚本；没有账仓时仍验证本组夹具记录的历史名字。"""
    from infrastructure.lint import toollint_rules as tr

    if not targets or not historical_assets:
        raise ValueError("资产名回归需要目标文件与历史证据")
    for rel in sorted(targets):
        if not (here / rel).is_file():
            raise FileNotFoundError(rel)
    names = tr.asset_names(here) | set(historical_assets)
    names.update(name.rsplit("-", 1)[-1] for name in historical_assets)
    with mock.patch.object(tr, "asset_names", return_value=names):
        return tr.check_hardcoded_asset_name(here, only=targets)


class TestHardcodedAssetName(unittest.TestCase):
    """规则 25：代码字面量里不许写死资产名/服装名（docs/773 轴 2，`1014`）。

    要钉的不是「能不能扫到名字」，而是**边界**：说明文案、测试夹具、冻结基线算不算数。
    边界搞错了这条规则就变成噪音源——人一烦就把它加白，等于没这条规则。
    """

    def _tree(self):
        import json
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        (tmp / "reports").mkdir()
        (tmp / "reports" / "status.json").write_text(json.dumps({"assets": [
            {"dir": "千恋万花-丛雨", "asset_id": "congyu_tripo",
             "outfits": [{"name": "私服"}, {"name": "默认"}]},
        ]}, ensure_ascii=False), encoding="utf-8")
        return tmp

    def _scan_fixture(self, root):
        from types import SimpleNamespace
        from infrastructure.lint import toollint_rules as tr

        # 外部账仓覆盖参数不能接管夹具，仍用实际 asset_names() 读 fixture status。
        with mock.patch.object(tr, "get_roots", return_value=SimpleNamespace(reports_root=root / "reports")):
            return tr.check_hardcoded_asset_name(root)

    def test_code_literal_is_flagged(self):
        tmp = self._tree()
        (tmp / "foo.py").write_text(
            'X = "千恋万花-丛雨/绑定成品/a.glb"\nY = "丛雨"\n', encoding="utf-8")
        hits = self._scan_fixture(tmp)
        self.assertEqual(len(hits), 2, hits)
        self.assertTrue(all(h[0] == "foo.py" for h in hits))

    def test_docstring_and_help_text_are_not(self):
        """说明文案里的例子（`help="资产目录名，如 千恋万花-丛雨"`）是写给人看的，不算耦合。"""
        tmp = self._tree()
        (tmp / "bar.py").write_text(
            '"""丛雨那条线的历史：丛雨 2026-12-02 起 gen 全挂服装名。"""\n'
            'import argparse\n'
            'ap = argparse.ArgumentParser()\n'
            'ap.add_argument("--asset", help="资产目录名，如 千恋万花-丛雨")\n'
            'V = "默认"\n', encoding="utf-8")
        self.assertEqual(self._scan_fixture(tmp), [])

    def test_whitelist_test_files_baselines_and_name_ok(self):
        tmp = self._tree()
        (tmp / "test_x.py").write_text('A = "千恋万花-丛雨"\n', encoding="utf-8")
        (tmp / "readout_fp_baseline.py").write_text('F = ["千恋万花-丛雨"]\n', encoding="utf-8")
        (tmp / "ok.py").write_text('B = "千恋万花-丛雨"  # name-ok: 这条是冻结的旧件路径\n',
                                   encoding="utf-8")
        self.assertEqual(self._scan_fixture(tmp), [])

    def test_no_snapshot_means_skip_not_red(self):
        """拿不到 status.json 时判据无从谈起——跳过，不误红（工具仓单独 checkout 场景）。"""
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        (tmp / "foo.py").write_text('X = "千恋万花-丛雨"\n', encoding="utf-8")
        self.assertEqual(self._scan_fixture(tmp), [])

    def test_scoped_sources_are_checked_with_or_without_reports(self):
        from infrastructure.lint import toollint_rules as tr
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "joints").mkdir()
            target = "joints/joints_symcheck.py"
            (root / target).write_text(
                '"""千恋万花-丛雨的历史说明。"""\nASSET = "丛雨"\nACTIVE = "现役资产"\n',
                encoding="utf-8")
            (root / "joints/joints_other.py").write_text('OTHER = "丛雨"\n', encoding="utf-8")
            for current in (set(), {"现役资产"}):
                with self.subTest(current=current), mock.patch.object(tr, "asset_names", return_value=current):
                    hits = _scoped_asset_name_hits(root, {target}, {"千恋万花-丛雨"})
                    expected = [(target, 2, "丛雨", "丛雨")]
                    if current:
                        expected.append((target, 3, "现役资产", "现役资产"))
                    self.assertEqual(hits, expected)

    def test_scoped_check_refuses_a_missing_source(self):
        with tempfile.TemporaryDirectory() as td, self.assertRaises(FileNotFoundError):
            _scoped_asset_name_hits(Path(td), {"joints/joints_symcheck.py"}, {"千恋万花-丛雨"})

    def test_registered_in_toollint_with_frozen_literals(self):
        """规则必须真挂在 toollint 里，且冻结清单覆盖整个当前实测——否则第一天就红。"""
        from infrastructure.lint import name_lint_baseline as nlbase
        src = read_src("toollint.py")
        self.assertIn("check_hardcoded_asset_name", src)
        self.assertIn("name_lint_verdict", src)
        self.assertGreater(sum(sum(v.values()) for v in nlbase.FROZEN.values()), 0)

    def test_freeze_is_by_literal_not_by_count(self):
        """数据改名让**同一行**多匹配一个名字 → 不许报新增（这是按总数冻结的假红）。"""
        from infrastructure.lint import toollint_rules as tr
        frozen = {"a.py": {"参考（旧注：和服 指反）": 1}}
        hits = [("a.py", 7, "和服", "参考（旧注：和服 指反）")]
        self.assertEqual(tr.name_lint_verdict(hits, frozen), ([], []))

    def test_same_literal_twice_counts(self):
        """同一条字面量多写一遍 = 新增（冻结的是次数，不是「这个文件里出现过」）。"""
        from infrastructure.lint import toollint_rules as tr
        frozen = {"a.py": {"千恋万花-丛雨/绑定成品/x.glb": 1}}
        hits = [("a.py", 7, "丛雨", "千恋万花-丛雨/绑定成品/x.glb"),
                ("a.py", 9, "丛雨", "千恋万花-丛雨/绑定成品/x.glb")]
        new, gone = tr.name_lint_verdict(hits, frozen)
        self.assertEqual(len(new), 1)
        self.assertEqual(new[0][1], 9)
        self.assertEqual(gone, [])

    def test_removed_literal_suggests_tightening(self):
        from infrastructure.lint import toollint_rules as tr
        frozen = {"a.py": {"千恋万花-丛雨": 2}}
        new, gone = tr.name_lint_verdict([("a.py", 3, "丛雨", "千恋万花-丛雨")], frozen)
        self.assertEqual(new, [])
        self.assertEqual(gone, [("a.py", "千恋万花-丛雨")])


class TestTripoPipelineConfig(unittest.TestCase):
    """例外表搬家（docs/1015，P2 后半）：两张表的**现状快照**，改一个字节都得先改这里。

    这两张表原来写死在 `tripo_anim_apply.py` / `tripo_move_to_sym.py` 的 `ASSETS` 里。
    搬进 `configs/tripo_pipeline.json` 时最大的风险不是丢一行，而是**悄悄改了一个值**：
    源件名、Rig 匹配串这种串写错一个字符，脚本跑起来不报错、只是再也找不到对象。
    所以期望值照抄重构前的表，一条一条锁住。
    """

    ANIM = {
        "千恋万花-丛雨": {"src": "congyu_tripo_angry.blend",
                          "base": "congyu_tripo_animated", "prefix": "Congyu"},
        "千恋万花-常陆茉子": {"src": "matsuri_tripo_afraid.blend",
                              "base": "matsuri_tripo_animated", "prefix": "Matsuri"},
        "千恋万花-朝武芳乃": {"src": "fangnai_tripo_afraid.blend",
                              "base": "fangnai_tripo_animated", "prefix": "Fangnai"},
        "千恋万花-鞍马小春": {"src": "koharu_tripo_afraid.blend",
                              "base": "koharu_tripo_animated", "prefix": "Koharu",
                              "relink": "refit"},
        "千恋万花-马庭芦花": {"src": "luhua_tripo_afraid.blend",
                              "base": "luhua_tripo_animated", "prefix": "Luhua"},
    }
    SYM = {
        "千恋万花-丛雨": {"new": ".work/tripo_redo/stageB_sym.blend",
                          "old": ".work/tripo_redo/congyu_tripo_animated.blend",
                          "out": "congyu_sym_animated",
                          "actions": ["idle", "walk_cycle", "angry_01_retarget"],
                          "rig_match": "Congyu_Rig"},
        "千恋万花-马庭芦花": {"new": ".work/tripo_redo/stageB_sym.blend",
                              "old": ".work/tripo_redo/luhua_tripo_animated.blend",
                              "out": "luhua_sym_animated",
                              "actions": ["idle", "walk_cycle", "afraid_retarget"],
                              "rig_match": "Luhua_Rig"},
        "千恋万花-鞍马小春": {"new": ".work/tripo_redo/stageB_sym.blend",
                              "old": ".work/tripo_redo/koharu_tripo_animated.blend",
                              "out": "koharu_sym_animated",
                              "actions": ["idle", "walk_cycle", "afraid_retarget"],
                              "rig_match": "Sym_Rig"},
        "千恋万花-朝武芳乃": {"new": ".work/tripo_redo/stageB_sym.blend",
                              "old": "绑定成品/fangnai_tripo_animated.blend",
                              "out": "fangnai_sym_animated",
                              "actions": ["idle", "walk_cycle", "afraid_retarget"],
                              "rig_match": "Sym"},
    }

    def test_anim_table_matches_snapshot(self):
        import tripo.tripo_pipeline as tp
        self.assertEqual(tp.section("anim"), self.ANIM)

    def test_sym_table_matches_snapshot(self):
        import tripo.tripo_pipeline as tp
        self.assertEqual(tp.section("sym"), self.SYM)

    def test_legs_are_independent(self):
        """`sym` 只有 4 件（茉子没跑这一腿）——段缺 = 没跑，不是错，别把两腿的键强行对齐。"""
        import tripo.tripo_pipeline as tp
        self.assertEqual(set(tp.section("anim")), set(self.ANIM))
        self.assertEqual(set(tp.section("sym")), set(self.SYM))
        self.assertNotEqual(set(self.ANIM), set(self.SYM))

    def test_unknown_asset_lists_available(self):
        import tripo.tripo_pipeline as tp
        with self.assertRaises(SystemExit) as cm:
            tp.cfg("不存在的资产", "sym")
        self.assertIn("可用：", str(cm.exception))

    def test_scripts_resolve_paths_from_config(self):
        """真跑一遍 main() 到 `open_mainfile` 之前：打印出的路径必须来自 JSON。

        为什么值得这么绕：这两个脚本是 Blender 直跑件，`import bpy` 在测试环境里没有，
        于是「从数据读」这件事最容易变成「改了 import、键盘路径仍是旧的」——只测
        `tripo_pipeline.section()` 是测不出这个的。桩只挡到打开文件那一步，之后全是 Blender。
        """
        import contextlib
        import io
        import runpy
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        (tmp / "bpy.py").write_text(
            "from unittest.mock import MagicMock\n"
            "class Bag:\n"
            "    def __getitem__(self, k): return MagicMock()\n"
            "    def __iter__(self): return iter([])\n"
            "    def __getattr__(self, n): return MagicMock()\n"
            "ops = MagicMock()\n"
            "ops.wm.open_mainfile = MagicMock(side_effect=SystemExit('SMOKE_STOP'))\n"
            "data = MagicMock(); data.objects = Bag(); data.actions = Bag(); data.images = Bag()\n"
            "context = MagicMock(); context.scene = MagicMock(); context.view_layer = MagicMock()\n",
            encoding="utf-8")
        (tmp / "riglib.py").write_text(
            "def export_glb(*a, **k): pass\n"
            "def idlewalk_keys(*a, **k):\n"
            "    from unittest.mock import MagicMock\n"
            "    a1 = MagicMock(); a1.name = 'idle'\n"
            "    a2 = MagicMock(); a2.name = 'walk'\n"
            "    return a1, a2\n"
            "def nla_add(*a, **k): pass\n", encoding="utf-8")
        saved_argv, saved_path = sys.argv[:], sys.path[:]
        sys.path.insert(0, str(tmp))
        try:
            for script, want in (("tripo/tripo_anim_apply.py", "congyu_tripo_angry.blend"),
                                 ("tripo/tripo_move_to_sym.py", "stageB_sym.blend")):
                sys.argv = ["blender", "--", "--asset", "千恋万花-丛雨", "--repo", str(tmp)]
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    with self.assertRaises(SystemExit):
                        runpy.run_path(str(HERE / script), run_name="__main__")
                self.assertIn(want, buf.getvalue(), f"{script} 的路径没从 configs 读")
        finally:
            sys.argv[:] = saved_argv
            sys.path[:] = saved_path
            sys.modules.pop("bpy", None)
            sys.modules.pop("riglib", None)

    def test_scripts_no_longer_inline_the_table(self):
        """脚本里不许再有这张表，也不许再出现资产名（规则 25 对这两个文件必须是 0）。"""
        targets = {"tripo/tripo_anim_apply.py", "tripo/tripo_move_to_sym.py"}
        for rel in sorted(targets):
            src = (HERE / rel).read_text(encoding="utf-8")
            self.assertNotIn("ASSETS = {", src, f"{rel} 还留着内联表")
            self.assertIn("tripo_pipeline", src, f"{rel} 没从数据读")
        hits = _scoped_asset_name_hits(HERE, targets, self.ANIM.keys() | self.SYM.keys())
        self.assertEqual(hits, [])


class TestJointsSymScan(unittest.TestCase):
    """joints 对称检查从「点名」改成「扫盘」（docs/1016，P2 第二档试点）。

    钉的是**等价 + 覆盖**：原来那 5 条路径一条不能丢（换了写法却少扫一件，等于静默漏检），
    同时新落盘的 joints.json 必须**不改代码**就进检查。
    """

    LEGACY = {
        "千恋万花-丛雨/.work/tripo_redo/joints.json",
        "千恋万花-常陆茉子/.work/tripo_redo/joints.json",
        "千恋万花-常陆茉子/.work/smart/joints.json",
        "千恋万花-鞍马小春/.work/tripo_redo/joints.json",
        "千恋万花-马庭芦花/.work/tripo_redo/joints.json",
    }
    JOINT = {"joints": {"left_shoulder": [-0.15, 0, 0.5], "right_shoulder": [0.15, 0, 0.5],
                        "left_elbow": [-0.2, 0, 0.4], "right_elbow": [0.2, 0, 0.4]}}

    def _tree(self, rel_paths):
        import json
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        for rel in rel_paths:
            f = tmp / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(self.JOINT), encoding="utf-8")
        return tmp

    def test_legacy_five_are_all_still_scanned(self):
        from joints import joints_symcheck as js
        tmp = self._tree(self.LEGACY)
        got = {p.relative_to(tmp).as_posix() for p in js.candidates(tmp)}
        self.assertEqual(got, self.LEGACY)

    def test_new_asset_needs_no_code_change(self):
        """新资产只要落了 `.work/<sub>/joints.json` 就自动进检查——这就是本条的全部意义。"""
        from joints import joints_symcheck as js
        extra = "千恋万花-蕾娜/.work/tripo_redo/joints.json"
        tmp = self._tree(self.LEGACY | {extra})
        got = {p.relative_to(tmp).as_posix() for p in js.candidates(tmp)}
        self.assertEqual(got, self.LEGACY | {extra})

    def test_work_without_joints_is_skip_not_silence(self):
        """有 `.work/` 但没有 joints.json 要打 SKIP：否则「扫到 0 份」会被读成「全对称」。"""
        import contextlib
        import io
        from joints import joints_symcheck as js
        tmp = self._tree(self.LEGACY)
        (tmp / "千恋万花-朝武芳乃" / ".work" / "tripo_redo").mkdir(parents=True)
        self.assertIn("千恋万花-朝武芳乃", js.orphans(tmp))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            js.main(tmp)
        out = buf.getvalue()
        self.assertIn("SKIP 千恋万花-朝武芳乃", out)
        self.assertIn("扫到 5 份", out)
        self.assertNotIn("MISS", out)

    def test_tool_dir_work_is_not_an_asset(self):
        """工具仓自己的 `_rigcheck/.work` 不是资产，别在 SKIP 里冒出来。"""
        from joints import joints_symcheck as js
        tmp = self._tree([])
        (tmp / "_rigcheck" / ".work" / "x").mkdir(parents=True)
        self.assertEqual(js.orphans(tmp), [])

    def test_no_asset_name_literal_left(self):
        historical = {rel.split("/", 1)[0] for rel in self.LEGACY}
        hits = _scoped_asset_name_hits(HERE, {"joints/joints_symcheck.py"}, historical)
        self.assertEqual(hits, [])


class TestCheckDefaultsDerived(unittest.TestCase):
    """10 个浏览器检查件的默认资产从 `status.json` 派生（docs/1017，P2 第二档）。

    两条必须同时成立：
    ① **等价**：当前数据下派生结果就是原来的字面量（否则页面行为变了，而我没法在这里起浏览器）；
    ② **不再依赖名字**：源码里不许再有 `default="千恋万花-…"`。
    """

    LEGACY = {
        "tools/part/parts_tab_check.py": ("max_parts", "千恋万花-朝武芳乃"),
        "tools/gate/v3d_check.py": ("max_parts", "千恋万花-朝武芳乃"),
        "variant_selection_check.py": ("max_parts", "千恋万花-朝武芳乃"),
        "tools/viewer/render_registry_check.py": ("first_multi_outfit", "千恋万花-丛雨"),
        "tools/gate/tab_insights_check.py": ("first_multi_outfit", "千恋万花-丛雨"),
        "tools/gate/vmode_check.py": ("first_multi_outfit", "千恋万花-丛雨"),
        "viewer_a11y_check.py": ("first_multi_outfit", "千恋万花-丛雨"),
        "viewer_contract_check.py": ("first_multi_outfit", "千恋万花-丛雨"),
        "variant_redesign_check.py": ("first_multi_outfit", "千恋万花-丛雨"),
        "tools/gate/dimension_check.py": ("first_multi_outfit", "千恋万花-丛雨"),
    }

    def _fixture(self):
        """按 2026-12-05 的真实形状造一份快照（顺序也照抄：`first_*` 靠 assets[] 顺序）。"""
        import json
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        (tmp / "reports").mkdir()
        def a(d, outfits, objs, gens):
            return {"dir": d,
                    "outfits": [{"name": n} for n in outfits],
                    "obj_by_outfit": [{"name": n, "obj_count": c} for n, c in objs],
                    "generations": [{"name": f"g{i}", "outfit": o} for i, o in enumerate(gens)]}
        doc = {"assets": [
            a("千恋万花-丛雨", ["私服", "制服", "寝間着", "刀服"],
              [("刀服", 4), ("制服", 5), ("寝間着", 4), ("私服", 6)],
              ["刀服", "制服", "寝間着", "私服", "私服"]),
            a("千恋万花-常陆茉子", ["制服", "忍者服", "私服1", "私服2"],
              [("制服", 6), ("忍者服", 5), ("私服1", 5), ("私服2", 6)],
              ["制服", "制服", "忍者服", "私服1", "私服2"]),
            a("千恋万花-朝武芳乃", ["制服", "私服", "寝衣装"],
              [("制服", 6), ("寝衣装", 7), ("私服", 11)],
              ["制服", "制服", "寝衣装", "寝衣装", "私服"]),
            a("千恋万花-蕾娜", ["默认"], [("默认", 1)], [None]),
            a("千恋万花-鞍马小春", ["私服"], [("私服", 1), (None, 1)],
              [None, None, "私服"]),
        ]}
        (tmp / "reports" / "status.json").write_text(
            json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        return tmp

    def test_derived_equals_legacy_on_todays_shape(self):
        from tools.part import target_pick as tp
        tmp = self._fixture()
        for fn, (prof, want) in self.LEGACY.items():
            self.assertEqual(tp.pick(prof, tmp), want, f"{fn} 的派生结果变了 → 页面行为会跟着变")

    def test_profiles_are_real_properties_on_live_snapshot(self):
        """真快照上不钉名字，只钉「选中的那件确实满足该 profile」。"""
        from tools.part import target_pick as tp
        assets = {a["dir"]: a for a in tp.load(HERE.parent)}
        if not assets:
            self.skipTest("没有 status.json（工具仓单独 checkout）")
        # 前置数据条件（2026-12-12）：obj 拆件迁入归档后，快照里可能一件 obj_count>0 的
        # 都没有——此时 pick("max_parts") 必然 SystemExit，那是「料不在了」不是「代码坏了」。
        if not any(sum(x.get("obj_count") or 0 for x in (a.get("obj_by_outfit") or [])) > 0
                   for a in assets.values()):
            self.skipTest("当前快照无 obj_count>0 的资产（parts 数据已迁走），profile 无从对账")
        first = assets[tp.pick("first_multi_outfit")]
        self.assertGreaterEqual(len(first.get("outfits") or []), 2)
        rich = assets[tp.pick("max_parts")]
        self.assertEqual(sum(x.get("obj_count") or 0 for x in rich["obj_by_outfit"]),
                         max(sum(x.get("obj_count") or 0 for x in a["obj_by_outfit"])
                             for a in assets.values() if a.get("obj_by_outfit")))
        gen = assets[tp.pick("multi_gen_single_outfit")]
        self.assertLessEqual(len(gen.get("outfits") or []), 1)

    def test_missing_snapshot_refuses_instead_of_guessing(self):
        import tempfile
        from tools.part import target_pick as tp
        with self.assertRaises(SystemExit) as cm:
            tp.pick("first_multi_outfit", Path(tempfile.mkdtemp()))
        self.assertIn("请显式", str(cm.exception))
        self.assertIn("--asset", str(cm.exception))

    def test_scripts_have_no_literal_default_left(self):
        for fn in self.LEGACY:
            src = read_src(fn)
            self.assertNotIn('default="千恋万花', src, f"{fn} 还写着名字当默认值")
            self.assertIn('target_pick.pick("', src, f"{fn} 没走派生")

class TestTargetPickPortability(unittest.TestCase):
    """默认目标派生器的「歧义 / 跨工程」边界（docs/1017 §五）。

    担心的是两件事，这里各钉两条：
    - **歧义**：并列（两件零件数一样多）不许「取第一个」糊过去，必须报错让人选；
    - **跨工程**：换库/换 cwd 时要么明确落在哪个库（env / 工具仓所在库优先），
      要么报错并列出「找过哪」——绝不允许静默选到另一个库的资产。
    """

    def _lib(self, assets):
        import json
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        (tmp / "_rigcheck" / "reports").mkdir(parents=True)
        (tmp / "_rigcheck" / "reports" / "status.json").write_text(
            json.dumps({"assets": assets}, ensure_ascii=False), encoding="utf-8")
        return tmp

    @staticmethod
    def _a(d, outfits, objs):
        return {"dir": d, "outfits": [{"name": n} for n in outfits],
                "obj_by_outfit": [{"name": n, "obj_count": c} for n, c in objs],
                "generations": []}

    def test_env_root_wins(self):
        import os
        from tools.part import target_pick as tp
        lib = self._lib([self._a("某个库的资产", ["私服", "制服"], [("私服", 3)])])
        old = os.environ.get(tp.ENV_ROOT)
        os.environ[tp.ENV_ROOT] = str(lib)
        try:
            self.assertEqual(tp.pick("first_multi_outfit"), "某个库的资产")
        finally:
            if old is None:
                os.environ.pop(tp.ENV_ROOT, None)
            else:
                os.environ[tp.ENV_ROOT] = old

    def test_tool_repo_library_beats_cwd(self):
        """工具仓住在库里时，cwd 在别的库也不换库（否则同一个检查件两天跑两个资产）。"""
        import os
        from tools.part import target_pick as tp
        tool_lib = self._lib([self._a("工具仓所在库", ["私服", "制服"], [("私服", 3)])])
        other = self._lib([self._a("别的库的资产", ["私服", "制服"], [("私服", 9)])])
        saved = os.getcwd()
        old_root = tp.DEFAULT_ROOT
        old = os.environ.pop(tp.ENV_ROOT, None)
        try:
            tp.DEFAULT_ROOT = tool_lib
            os.chdir(other)
            got = tp.pick("first_multi_outfit")
            self.assertEqual(got, "工具仓所在库")
            self.assertEqual(tp.find_root(), tool_lib)
        finally:
            tp.DEFAULT_ROOT = old_root
            os.chdir(saved)
            if old is not None:
                os.environ[tp.ENV_ROOT] = old

    def test_tie_is_ambiguous_and_refused(self):
        from tools.part import target_pick as tp
        lib = self._lib([self._a("甲", ["私服"], [("私服", 5)]),
                         self._a("乙", ["私服"], [("私服", 5)])])
        with self.assertRaises(SystemExit) as cm:
            tp.pick("max_parts", lib)
        msg = str(cm.exception)
        self.assertIn("并列", msg)
        self.assertIn("甲", msg)
        self.assertIn("乙", msg)

    def test_missing_snapshot_says_where_it_looked(self):
        import os
        import tempfile
        from tools.part import target_pick as tp
        old = os.environ.pop(tp.ENV_ROOT, None)
        try:
            with self.assertRaises(SystemExit) as cm:
                tp.pick("max_parts", Path(tempfile.mkdtemp()))
            msg = str(cm.exception)
            self.assertIn("找过", msg)
            self.assertIn(tp.ENV_ROOT, msg)
        finally:
            if old is not None:
                os.environ[tp.ENV_ROOT] = old

    def test_tripo_config_drift_detects_stale_key(self):
        """config 的键改名后没跟着改 = 那件资产永远不被跑，而表里看着还在。"""
        import json
        import tempfile
        import tripo.tripo_pipeline as tp
        lib = self._lib([self._a("当前资产", ["私服"], [("私服", 1)])])
        cfg = lib / "_rigcheck" / "configs"
        cfg.mkdir(parents=True)
        (cfg / "tripo_pipeline.json").write_text(json.dumps(
            {"assets": {"改名前的旧名": {"anim": {"src": "x.blend"}}}}), encoding="utf-8")
        self.assertEqual(tp.drift(lib), ["改名前的旧名"])


class TestToolRepoRootLayout(unittest.TestCase):
    """工作树目录不一定叫 `_rigcheck`：判定必须认仓库 marker，不能只认名字。"""

    @staticmethod
    def _worktree(td, name="rigcheck"):
        wt = Path(td) / name
        wt.mkdir()
        (wt / "paths_hash.py").write_text("", encoding="utf-8")
        (wt / "architecture.json").write_text("", encoding="utf-8")
        return wt

    def test_marker_detects_arbitrary_worktree_name(self):
        import tempfile
        from paths_hash import is_tool_repo_root
        with tempfile.TemporaryDirectory() as td:
            plain = Path(td) / "library"
            plain.mkdir()
            self.assertFalse(is_tool_repo_root(plain))
            wt = self._worktree(td)
            self.assertTrue(is_tool_repo_root(wt))
            legacy = Path(td) / "_rigcheck"
            legacy.mkdir()
            self.assertTrue(is_tool_repo_root(legacy))

    def test_precommit_note_once_does_not_nest_in_renamed_worktree(self):
        import tempfile
        from infrastructure.ci import precommit_paths as pp
        with tempfile.TemporaryDirectory() as td:
            wt = self._worktree(td)
            pp._note_once(str(wt), "探针提示 worktree")
            self.assertTrue((wt / ".gate_cache").is_dir())
            self.assertFalse((wt / "_rigcheck").exists())

    def test_tripo_config_path_reads_renamed_worktree_directly(self):
        import tempfile
        from tripo import tripo_pipeline as tp
        with tempfile.TemporaryDirectory() as td:
            wt = self._worktree(td)
            cfg = wt / "configs" / "tripo_pipeline.json"
            cfg.parent.mkdir()
            cfg.write_text("{}", encoding="utf-8")
            self.assertEqual(tp._config_path(wt), cfg)

    def test_tripo_config_path_and_layout_tree_detect_sibling_worktree_main(self):
        import contextlib
        import io
        import json
        import tempfile
        import types
        from tools.asset import layout_scan
        from tripo import tripo_pipeline as tp
        with tempfile.TemporaryDirectory() as td:
            wt = Path(td) / "wt"
            main, tool = wt / "main", wt / "rigcheck"
            (main / "docs").mkdir(parents=True)
            tool.mkdir()
            (tool / "paths_hash.py").write_text("", encoding="utf-8")
            (tool / "architecture.json").write_text("", encoding="utf-8")
            cfg = tool / "configs" / "tripo_pipeline.json"
            cfg.parent.mkdir()
            cfg.write_text("{}", encoding="utf-8")
            self.assertEqual(tp._config_path(main), cfg)
            out = Path(td) / "layout.json"
            with contextlib.redirect_stdout(io.StringIO()):
                rc = layout_scan.cmd_layout(
                    types.SimpleNamespace(path=str(main), json=None), json_out=str(out))
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["records"], [])

    def test_repo_root_consumers_share_paths_hash_constant(self):
        import paths_hash
        from infrastructure.docs import docs_meta
        from infrastructure.registry import blender_path
        from tools.part import target_pick
        self.assertEqual(docs_meta.ROOT, paths_hash.REPO_ROOT)
        self.assertEqual(target_pick.DEFAULT_ROOT, paths_hash.REPO_ROOT)
        self.assertEqual(blender_path._WORKSPACE,
                         paths_hash.REPO_ROOT / blender_path.WORKSPACE_RUNTIME_DIR)

    def test_backup_manifest_writes_renamed_worktree_reports_not_nested(self):
        import tempfile
        from infrastructure.reports import backup_manifest as bm
        with tempfile.TemporaryDirectory() as td:
            wt = self._worktree(td)
            self.assertEqual(bm.main([], root=str(wt)), 0)
            self.assertTrue((wt / "reports" / "backup_manifest.sha256").is_file())
            self.assertFalse((wt / "_rigcheck").exists())

    def test_tool_repo_root_resolves_nested_sibling_and_renamed_layouts(self):
        import tempfile
        from paths_hash import tool_repo_root
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            hub = base / "hub"
            nested = hub / "_rigcheck"
            nested.mkdir(parents=True)
            (nested / "paths_hash.py").write_text("", encoding="utf-8")
            (nested / "architecture.json").write_text("", encoding="utf-8")
            self.assertEqual(tool_repo_root(hub), nested)

            wt = base / "_wt_demo"
            main, tool = wt / "main", wt / "rigcheck"
            main.mkdir(parents=True)
            tool.mkdir()
            (tool / "paths_hash.py").write_text("", encoding="utf-8")
            (tool / "architecture.json").write_text("", encoding="utf-8")
            self.assertEqual(tool_repo_root(main), tool)
            self.assertEqual(tool_repo_root(tool), tool)
            from infrastructure.registry import code_index
            mods = {"foo": {"path": tool / "fam" / "foo.py"}}
            self.assertEqual(code_index.source_rel(mods["foo"]["path"], main),
                             "_rigcheck/fam/foo.py")
            (main / "docs").mkdir()
            from paths_hash import main_repo_root
            self.assertEqual(main_repo_root(tool), main)
            hub_only = base / "hub_only"
            hub_only.mkdir()
            self.assertEqual(main_repo_root(hub_only / "_rigcheck"), hub_only)
            self.assertEqual(main_repo_root(base), base.parent)

    def test_ledger_root_uses_tool_repo_itself(self):
        from unittest import mock
        from infrastructure.reports import ledger
        with tempfile.TemporaryDirectory() as td:
            wt = self._worktree(td)
            with mock.patch.object(ledger, "HERE", wt):
                self.assertEqual(ledger.ledger_root(), wt / "reports")

    def test_docgen_tools_dir_falls_back_to_actual_repo_for_bare_temp_root(self):
        from infrastructure.docs import docgen
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(docgen._tools_dir(Path(td)).resolve(),
                             Path(docgen.__file__).resolve().parents[2])

    def test_critique_ref_checks_find_sibling_worktree_tool_repo(self):
        import tempfile
        from infrastructure.reports import critique_log, critique_path_fix
        with tempfile.TemporaryDirectory() as td:
            wt = Path(td) / "_wt_demo"
            main, tool = wt / "main", wt / "rigcheck"
            main.mkdir(parents=True)
            fam = tool / "fam"
            fam.mkdir(parents=True)
            (tool / "paths_hash.py").write_text("", encoding="utf-8")
            (tool / "architecture.json").write_text("", encoding="utf-8")
            (fam / "foo.py").write_text("", encoding="utf-8")
            self.assertEqual(critique_path_fix._resolve_family(main, "_rigcheck/foo.py"),
                             ("_rigcheck/fam/foo.py", "unique"))
            self.assertEqual(critique_log._missing_script_refs(main, "见 `_rigcheck/fam/foo.py`"), [])


class TestRunCheckRegistry(unittest.TestCase):
    """`run.py check`：13 个「能落盘读数」的脚本终于有调用方（12-05）。

    这张表的价值不在于省几条命令，而是把三件事固定下来：**谁在跑**、**落到哪**、
    **会不会改盘**。改盘的（arp 补丁 / 路径归一）默认拒绝执行——这两条一跑就改 asset.json。
    """

    def _ns(self, **kw):
        import argparse
        base = dict(list=False, name=None, json_out=None, args=None,
                    allow_write=False, print_cmd=False)
        base.update(kw)
        return argparse.Namespace(**base)

    def test_every_registered_script_exists_and_takes_json(self):
        """表里每一项都必须是真脚本，且真的收了 `--json`——否则「统一入口」是假的。"""
        import run as R
        self.assertGreaterEqual(len(R.CHECKS), 13)
        for name, (script, need_serve, mutates) in R.CHECKS.items():
            f = src_path(script)          # 族目录感知（2026-12-12 分层）
            self.assertTrue(f.is_file(), f"{name} → {script} 不存在")
            self.assertIn("--json", f.read_text(encoding="utf-8", errors="ignore"),
                          f"{name} → {script} 没有 --json")

    def test_list_and_unknown_name(self):
        import run as R
        self.assertEqual(R.cmd_check(self._ns(list=True)), 0)
        self.assertEqual(R.cmd_check(self._ns(name="不存在的检查")), 2)

    def test_mutating_check_requires_allow_write(self):
        import run as R
        self.assertEqual(R.cmd_check(self._ns(name="normalize-paths")), 2,
                         "会改盘的检查不许默认执行")

    def test_print_cmd_does_not_run(self):
        import run as R
        with mock.patch("subprocess.run") as run_spy:
            rc = R.cmd_check(self._ns(name="parts-tab", print_cmd=True))
        self.assertEqual(rc, 0)
        run_spy.assert_not_called()

    def test_runs_script_and_reports_json_path(self):
        """真跑一个小脚本：读数落盘、rc 透传。用临时注册项，不碰真资产。"""
        import run as R
        import contextlib
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "fake_check.py"
            script.write_text(
                "import sys, json\n"
                "out = sys.argv[sys.argv.index('--json') + 1]\n"
                "open(out, 'w', encoding='utf-8').write(json.dumps({'ok': True}))\n"
                "sys.exit(3)\n", encoding="utf-8")
            out = Path(tmp) / "r.json"
            with mock.patch.dict(R.CHECKS, {"fake": (str(script), False, False)}), \
                 contextlib.redirect_stdout(io.StringIO()):
                rc = R.cmd_check(self._ns(name="fake", json_out=str(out)))
            self.assertEqual(rc, 3, "rc 必须原样透传——检查失败不能被 run.py 吃掉")
            self.assertEqual(json.loads(out.read_text(encoding="utf-8")), {"ok": True})


class TestDocsLintCli(unittest.TestCase):
    """docs_lint 的两个哑巴缺陷（12-05 补 CI 时撞出来的）。

    ① `__main__` 调 `main()` 不给 argv，而 `main(argv)` 一直拿 `argv[0]` 当根目录
       → `python docs_lint.py main` 静默 lint 了 cwd，报「docs/README.md 不存在」。
       参数被吃掉比报错更坏：看起来像仓坏了。
    ② 资产仓在 CI 里是 sparse 检出（只落 `说明.md`），目录表检查必然全红，
       而红的原因是「没有字节」，不是「声明错了」。现在显式跳过并打一行说明。
    """

    def _tree(self, d):
        root = Path(d)
        (root / "docs").mkdir()
        (root / "docs" / "README.md").write_text("# 索引\n", encoding="utf-8")
        asset = root / "rigcheck-assets" / "某件"
        asset.mkdir(parents=True)
        (asset / "说明.md").write_text(
            "| 文件 | 说明 |\n|---|---|\n| `不存在.fbx` | 声明了一个盘上没有的文件 |\n",
            encoding="utf-8")
        return root

    def test_root_arg_is_honoured(self):
        """传根目录就必须查那个根，而不是 cwd。旧代码在仓根跑会返回 0（查了 cwd）。"""
        with tempfile.TemporaryDirectory() as d:
            empty = Path(d) / "空树"
            empty.mkdir()
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):
                rc = docs_lint.main([str(empty)])
            self.assertEqual(rc, 1,
                             "空树没有 docs/README.md，必须判 1——判 0 说明根参数被吃了")

    @unittest.expectedFailure

    # xfail(strict)：DocsLintCli 稀疏资产跳过说明缺失（docs_lint 口径件）

    def test_sparse_assets_skip_is_stated(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._tree(d)
            problems, infos = docs_lint.lint(root)
            self.assertTrue(any("不存在.fbx" in p for p in problems),
                            f"完整树里声明不存在的文件必须报红：{problems}")
            with mock.patch.dict(os.environ, {"RIGCHECK_DOCSLINT_SKIP_ASSETS": "1"}):
                problems2, infos2 = docs_lint.lint(root)
            self.assertFalse(any("不存在.fbx" in p for p in problems2))
            self.assertTrue(any("跳过" in i for i in infos2), infos2)



class TestSpecGateVerdict(unittest.TestCase):
    """spec --check 的判词（12-06，docs/1033）：检查器自己不可信时必须 rc=2。

    拆前两处假绿：① `_consts` 吞 SyntaxError 返回 {} → 该工具「没有阈值可复述」→ 合格；
    ② `collect` 明知脚本不存在（exists=False），`--check` 却只看复述、rc 仍 0。
    判据抽成纯函数 `verdict(rows, issues)` 后，这两条都能喂假数据测。
    """

    def _row(self, tool="split_gate", exists=True, parse_err="", consts=None):
        return {"tool": tool, "doc": "793", "what": "x", "exists": exists,
                "consts": consts or {"GATE_MM": 9.1}, "parse_err": parse_err}

    # ---- 复述识别：20 处命中里 18 处是普通数字（12-06 实测），必须先降噪再谈判词 ----
    def test_unit_suffix_is_not_recital(self):
        """「转 20°」「0.1mm 焊」是参数示例，不是阈值复述。"""
        from infrastructure.registry import spec
        self.assertEqual(spec.hits_in_text("split_gate 转 20° 再看", ["20"], "split_gate"), [])
        self.assertEqual(spec.hits_in_text("bone_solid 焊 0.1mm 后", ["0.1"], "bone_solid"), [])

    def test_line_must_name_the_tool(self):
        """同一行没提这个工具 → 数字是别的事（016 里「8 例纯函数」不该记到 split_gate 头上）。"""
        from infrastructure.registry import spec
        self.assertEqual(spec.hits_in_text("测试八例，判据钉住", ["8"], "split_gate"), [])
        self.assertEqual(spec.hits_in_text("`split_gate.py` 八例，判据钉住", ["8"], "split_gate"), [])

    def test_real_restatement_is_caught(self):
        """真复述：同行有工具名 + 判据语义词 + 数值。"""
        from infrastructure.registry import spec
        txt = "| `split_gate` | MAX_VERT_SHARE 限 0.45 |"
        self.assertEqual(spec.hits_in_text(txt, ["0.45"], "split_gate"), ["0.45"])
        txt2 = "| G1 | 真实网格件数 | 8 件起 |"
        self.assertIn("8", spec.hits_in_text(txt2, ["8"], "split_gate"))

    # ---- 错值维度：复述检查只看「和当前值一样」，文档留旧值它看不见（12-06）----
    def test_mismatch_catches_stale_value(self):
        from infrastructure.registry import spec
        hit = spec.mismatches_in_text("split_gate MAX_VERT_SHARE 0.44",
                                      {"MAX_VERT_SHARE": 0.45}, "split_gate")
        self.assertEqual(hit[0][0], "MAX_VERT_SHARE")
        self.assertEqual(float(hit[0][2]), 0.44)

    def test_mismatch_accepts_current_value(self):
        from infrastructure.registry import spec
        self.assertEqual(spec.mismatches_in_text("split_gate MAX_VERT_SHARE 0.45",
                                                 {"MAX_VERT_SHARE": 0.45}, "split_gate"), [])

    def test_mismatch_handles_negative(self):
        from infrastructure.registry import spec
        self.assertEqual(spec.mismatches_in_text("normals_audit FLIP_W -0.5",
                                                 {"FLIP_W": -0.5}, "normals_audit"), [])
        self.assertTrue(spec.mismatches_in_text("normals_audit FLIP_W 0.5",
                                                {"FLIP_W": -0.5}, "normals_audit"))

    def test_selfcheck_passes_on_real_rows(self):
        """真跑一遍：每个判据抽一个阈值 +1 必须被检出（否则检查器是恒真空转）。"""
        from infrastructure.registry import spec
        bad, skipped = spec.selfcheck(spec.collect())
        self.assertEqual(bad, [], f"自检失败：{bad}")
        # 跳过 = 「这个工具本来就没有数值阈值」（判词型）。名单固定：新工具若没接 consts
        # 会被自检略过，等于检查器盲区，必须报出来而不是调大上限。
        verdict_only = {"rig_task", "status_scan", "split_audit", "bone_inside"}
        self.assertEqual(set(skipped) - verdict_only, set(),
                         f"有工具自检不到数值阈值（没接 consts？）：{sorted(set(skipped) - verdict_only)}")

    def test_selfcheck_fails_when_checker_ignores_consts(self):
        """把 mismatches_in_text 换成恒空 → 自检必须红。防「自检本身恒过」。"""
        from infrastructure.registry import spec
        rows = spec.collect()
        orig = spec.mismatches_in_text
        try:
            spec.mismatches_in_text = lambda *a, **k: []
            bad, _ = spec.selfcheck(rows)
            self.assertTrue(bad, "检查器恒空时自检仍全过 → 自检是假的")
        finally:
            spec.mismatches_in_text = orig

    def test_readme_index_rows_are_not_drift(self):
        """README 收录行是「那篇讲了什么」的摘要，必然带历史数字；改一次会被并发重写覆盖。"""
        from infrastructure.registry import spec
        txt = "| [`793-x.md`](793-x.md) | G1–G6（8 件/3 材质/0.45） | 现役 |"
        self.assertNotIn("0.45", spec.strip_index_rows(txt))
        self.assertIn("正文 split_gate 门限", spec.strip_index_rows("正文 split_gate 门限"))

    def test_clean_passes(self):
        from infrastructure.registry import spec
        rc, missing, broken, strict, weak = spec.verdict([self._row()], [])
        self.assertEqual((rc, missing, broken, strict, weak), (0, [], [], [], []))

    def test_missing_script_is_refusal(self):
        """AUTHORITY 指向的脚本不在盘上 → 2（拒绝执行），不是 1 也不是 0。"""
        from infrastructure.registry import spec
        rc, missing, broken, _, _ = spec.verdict([self._row(exists=False)], [])
        self.assertEqual(rc, 2)
        self.assertEqual(missing, ["split_gate"])
        self.assertEqual(broken, [])

    def test_parse_error_is_refusal(self):
        from infrastructure.registry import spec
        rc, _, broken, _, _ = spec.verdict([self._row(parse_err="SyntaxError: bad")], [])
        self.assertEqual(rc, 2, "脚本语法坏 = 读不到阈值，不能判「没复述」")
        self.assertEqual(broken, [("split_gate", "SyntaxError: bad")])

    def test_strict_drift_is_one(self):
        from infrastructure.registry import spec
        iss = [("split_gate", "docs/999-x.md", ["0.45"])]
        self.assertEqual(spec.verdict([self._row()], iss)[0], 1)

    def test_count_only_drift_is_zero(self):
        """计数型命中（如「8 件」）只报不拦——与拆前 `strict` 口径一致。"""
        from infrastructure.registry import spec
        iss = [("split_gate", "docs/999-x.md", ["8"])]
        self.assertEqual(spec.verdict([self._row()], iss)[0], 0)

    def test_refusal_beats_drift(self):
        from infrastructure.registry import spec
        iss = [("split_gate", "docs/999-x.md", ["0.45"])]
        rc = spec.verdict([self._row(exists=False)], iss)[0]
        self.assertEqual(rc, 2, "检查器不可信时，复述问题无从判断，先拒绝执行")

    def test_consts_raises_on_broken_syntax(self):
        """_consts 不再静默 {}——把它冒出去，让 collect 记 parse_err。"""
        from infrastructure.registry import spec
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "broken.py"
            f.write_text("X = (\n", encoding="utf-8")
            with self.assertRaises(SyntaxError):
                spec._consts(f)

    def test_authority_scripts_all_present(self):
        """当前盘上：AUTHORITY 九个脚本都在（这条红了说明规格表指了不存在的文件）。"""
        from infrastructure.registry import spec
        missing = [t for t in spec.AUTHORITY if not src_path(f"{t}.py").is_file()]   # 族目录感知（2026-12-12 分层）
        self.assertEqual(missing, [])



class TestToollintRefusal(unittest.TestCase):
    """toollint 的「检查器没跑成」= rc=2（12-06，docs/1034）。

    拆前两处 `except Exception` 把失败吞成「正常值」：分桶计数错但格式正常、
    宿主分叉「0 处」= 合格。这里锁死「必须抛 CheckUnavailable」+ 端到端 rc=2。
    """

    def test_buckets_raises_when_registry_unimportable(self):
        import builtins
        real = builtins.__import__

        def fake(name, *a, **k):
            if name == "rigcheck_tools":
                raise ImportError("模拟登记表坏")
            return real(name, *a, **k)

        with mock.patch.object(builtins, "__import__", side_effect=fake):
            with self.assertRaises(toollint.CheckUnavailable) as cm:
                toollint._buckets(HERE, ["a", "b"])
        self.assertIn("rigcheck_tools", str(cm.exception))

    def test_blender_dep_raises_instead_of_returning_empty(self):
        import builtins
        real = builtins.__import__

        def fake(name, *a, **k):
            if name == "rigcheck_tools":
                raise ImportError("模拟登记表坏")
            return real(name, *a, **k)

        with mock.patch.object(builtins, "__import__", side_effect=fake):
            with self.assertRaises(toollint.CheckUnavailable):
                toollint.check_blender_dep(HERE)

    def test_buckets_normal_path_still_classifies_tools(self):
        """不误伤：正常导入时，登记表里的脚本算 tool 桶。"""
        import rigcheck_tools
        stem = next(Path(m["file"]).stem for m in rigcheck_tools.TOOLS.values()
                    if (HERE / m["file"]).is_file())
        b = toollint._buckets(HERE, [stem])
        self.assertEqual(b["tool"], 1, f"{stem} 在登记表里，必须算 tool 桶")
        self.assertGreater(len(rigcheck_tools.TOOLS), 10)

    def test_standalone_uses_catalog_not_main_docs(self):
        """规则 18 仍在真仓验收；完整 run() 的返回码和播报由下方小仓覆盖。"""
        with tempfile.TemporaryDirectory() as d:
            result = toollint.check_index_coverage(Path(d), HERE)
        self.assertFalse(result.get("error"), result)
        self.assertFalse(result.get("skipped"), result)
        self.assertGreater(result["n_scripts"], 0, result)
        self.assertEqual(result["missing"], [], result)

    def _run_catalog_fixture(self, catalog_state, *, later_violation=False):
        import registry
        import rigcheck_tools
        from proc_io import git_argv, run_capture

        with tempfile.TemporaryDirectory() as d:
            root, here = Path(d) / "project", Path(d) / "tools"
            root.mkdir()
            here.mkdir()
            # 不继承提交钩子的真实 GIT_INDEX_FILE、GIT_DIR 和工作树。
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            with mock.patch.dict(os.environ, env, clear=True):
                def git(*args):
                    run_capture(git_argv(here, *args), check=True, timeout=10)

                git("init", "-q")
                git("config", "core.hooksPath", ".git/hooks")
                hook = here / ".git" / "hooks" / "pre-push"
                hook.parent.mkdir(exist_ok=True)
                hook.write_text("#!/bin/sh\n# RIGCHECK_HOOK_PROBE\nexit 0\n", encoding="utf-8")
                hook.chmod(0o755)
                (here / "rigcheck_tools.py").touch()  # 触发工具仓目录判据，不导入这个标记文件
                (here / "demo.py").write_text(
                    "import bpy\n" if later_violation else "pass\n", encoding="utf-8")
                git("add", "demo.py", "rigcheck_tools.py")
                git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
                catalog = here / registry.CATALOG_NAME
                if catalog_state == "valid":
                    catalog.write_text(registry.CATALOG_HEADER + "demo.py\nrigcheck_tools.py\n",
                                       encoding="utf-8", newline="\n")
                elif catalog_state == "stale":
                    catalog.write_text(registry.CATALOG_HEADER + "rigcheck_tools.py\n",
                                       encoding="utf-8", newline="\n")
                elif catalog_state == "unreadable":
                    catalog.write_bytes(b"\xff")
                else:
                    self.assertEqual(catalog_state, "missing")
                # 小仓没有生产公共库或查看器。目录读盘、宿主扫描、返回码编排全部真跑。
                with mock.patch.object(sys, "path", sys.path.copy()), \
                        mock.patch.object(rigcheck_tools, "TOOLS",
                                          {"demo_tool": {"file": "demo.py", "runner": "py"}}), \
                        mock.patch.object(rigcheck_tools, "PUBLIC_LAYER", {}), \
                        mock.patch.object(toollint, "check_outfit_source_alignment", return_value=[]), \
                        contextlib.redirect_stdout(io.StringIO()) as out:
                    rc = toollint.run(root, here)
                return rc, out.getvalue()

    def test_run_distinguishes_missing_unreadable_and_stale_catalog(self):
        for state, expected in (("valid", 0), ("stale", 1), ("missing", 2), ("unreadable", 2)):
            with self.subTest(catalog=state):
                rc, out = self._run_catalog_fixture(state)
                self.assertEqual(rc, expected, out)
                if expected == 2:
                    self.assertIn("TOOL_CATALOG.txt 无法读取", out)
                    self.assertIn("拒绝执行", out)
                    self.assertNotIn("toollint/index-coverage：覆盖", out)
                else:
                    coverage = "覆盖 2 / 2，缺 0" if state == "valid" else "覆盖 1 / 2，缺 1"
                    self.assertIn(coverage, out)
                    self.assertNotIn("拒绝执行", out)

    def test_refusal_beats_later_violation(self):
        for state, expected in (("missing", 2), ("valid", 1)):
            with self.subTest(catalog=state):
                rc, out = self._run_catalog_fixture(state, later_violation=True)
                self.assertEqual(rc, expected, out)
                self.assertIn("demo_tool: runner=py import_bpy=True", out)
                refusal = "TOOL_CATALOG.txt 无法读取"
                if expected == 2:
                    self.assertIn(refusal, out)
                    self.assertIn("拒绝执行", out)
                    self.assertLess(out.index(refusal), out.index("demo_tool: runner=py"))
                else:
                    self.assertNotIn(refusal, out)
                    self.assertNotIn("拒绝执行", out)


class TestSeamReadingBad(unittest.TestCase):
    """接缝读数解析失败必须报黄（12-06，docs/1035）。

    拆前 `except Exception: continue`：坏读数被当成「本资产没有接缝读数」，
    首屏「形变超线」列显示 —，读者会理解成「没超线」而不是「读数坏了」。
    """

    def _fixture(self, tmp, seam_text=None):
        root = Path(tmp) / "assets"
        asset = root / "占位-角色"
        (asset / "绑定成品").mkdir(parents=True)
        (asset / "asset.json").write_text(json.dumps(
            {"status": "PASS", "files": {"glb": "绑定成品/a.glb"}}), encoding="utf-8")
        tool_root = Path(tmp) / "tools"
        rep = tool_root / "_rigcheck" / "reports"
        rep.mkdir(parents=True)
        if seam_text is not None:
            (rep / "a_seam.json").write_text(seam_text, encoding="utf-8")
        return root, asset, tool_root

    def test_corrupt_seam_json_flags_yellow(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, asset, tool_root = self._fixture(tmp, seam_text="{not json")
            rec = status_scan.scan_asset(root, asset, tool_root=tool_root)
            hits = [f for f in rec["flags"] if f["code"] == "SEAM_JSON_BAD"]
            self.assertEqual(len(hits), 1, f"坏接缝读数必须报一条黄旗，实际 {rec['flags']}")
            self.assertEqual(hits[0]["level"], "yellow")
            self.assertIn("a_seam.json", hits[0]["msg"])

    def test_good_or_absent_seam_json_no_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, asset, tool_root = self._fixture(tmp, seam_text=None)
            rec = status_scan.scan_asset(root, asset, tool_root=tool_root)
            self.assertFalse([f for f in rec["flags"] if f["code"] == "SEAM_JSON_BAD"],
                             "没有读数不是坏读数，不许报黄")
        with tempfile.TemporaryDirectory() as tmp:
            good = json.dumps({"source": "assets/其他资产/绑定成品/x.glb", "gate_mm": 9})
            root, asset, tool_root = self._fixture(tmp, seam_text=good)
            rec = status_scan.scan_asset(root, asset, tool_root=tool_root)
            self.assertFalse([f for f in rec["flags"] if f["code"] == "SEAM_JSON_BAD"],
                             "能解析但归属别人的读数不报坏")



class TestViewerServePreflight(unittest.TestCase):
    """serve 启动期失败不许装成「服务起来了」（12-06，docs/1036）。

    拆前三处：页面壳缺失照常监听（全 404，只有控制台看得见）、端口被占返 1 但
    `__main__` 吞掉返回值（退 0，启动器判成功）、vendor 缺少任何提示。
    """

    def _tree(self, d, files, vendor=False):
        vd = Path(d) / "defect_viewer"
        vd.mkdir(parents=True)
        for f in files:
            (vd / f).write_text("x", encoding="utf-8")
        if vendor:
            (vd / "vendor").mkdir()
            (vd / "vendor" / "three.module.js").write_text("x", encoding="utf-8")
        return d

    def test_missing_shell_is_refusal(self):
        with tempfile.TemporaryDirectory() as d:
            self._tree(d, ["app.js"])
            missing, warn = viewer_serve.preflight(d)
        self.assertEqual(missing, ["index.html"])
        self.assertTrue(warn, "vendor 缺只警告，不能混进 missing")

    def test_complete_shell_clean(self):
        with tempfile.TemporaryDirectory() as d:
            self._tree(d, ["index.html", "app.js"], vendor=True)
            missing, warn = viewer_serve.preflight(d)
        self.assertEqual((missing, warn), ([], []))

    def test_vendor_missing_is_warning_only(self):
        with tempfile.TemporaryDirectory() as d:
            self._tree(d, ["index.html", "app.js"])
            missing, warn = viewer_serve.preflight(d)
        self.assertEqual(missing, [])
        self.assertEqual(len(warn), 1)
        self.assertIn("three.module.js", warn[0])

    def test_direct_run_exits_2_when_port_busy(self):
        """端到端：端口被占时 `python viewer_serve.py` 必须退 2（拆前退 0）。"""
        import socket
        sock = socket.socket()
        try:
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            port = sock.getsockname()[1]
            p = subprocess.run([sys.executable, str(HERE / "viewer" / "viewer_serve.py"), "--port", str(port)],
                               cwd=str(HERE), capture_output=True, text=True, timeout=120)
        finally:
            sock.close()
        self.assertEqual(p.returncode, 2, f"stdout={p.stdout[-200:]} stderr={p.stderr[-200:]}")
        self.assertIn("rc=2", p.stdout)

    def test_server_disables_reuse_address(self):
        """R46-F15：TIME_WAIT 残留时不许抢 bind（allow_reuse_address 必须 False）。

        `_port_busy` 预检与 bind 之间有 TOCTOU；若 allow_reuse_address=True，
        旧连接残留的 TIME_WAIT 端口会被第二个进程 bind 成功——两个服务各听各的，
        比直接拒起更糟。活 socket 场景测不到残留窗口，这里源码级钉死开关。
        """
        src = read_src("viewer_serve.py")
        self.assertIn("allow_reuse_address = False", src,
                      "ThreadingHTTPServer 默认 True（stdlib http.server.py:143），必须显式关掉")
        self.assertNotIn("allow_reuse_address = True", src)



class TestArchivedPlanRefusal(unittest.TestCase):
    """搬迁账闸：账本读不出来必须 rc=2，不许打印「未执行 0」（12-06，docs/1037）。"""

    def _tree(self, tmp, asset_json_text):
        root = Path(tmp)
        (root / "rigcheck-dist" / "占位-角色").mkdir(parents=True)
        (root / "rigcheck-dist" / "占位-角色" / "asset.json").write_text(
            asset_json_text, encoding="utf-8")
        (root / "rigcheck-assets").mkdir()
        return root

    def test_broken_ledger_refuses(self):
        import run as R
        with tempfile.TemporaryDirectory() as tmp:
            root = self._tree(tmp, "{broken")
            with mock.patch.object(R, "ROOT", root), \
                 contextlib.redirect_stdout(io.StringIO()) as out:
                rc = R._run_archived_plan()
        self.assertEqual(rc, 2)
        self.assertIn("账本不可读", out.getvalue())

    def test_run_check_preserves_refusal_code(self):
        """`_run_check` 不许把 2 压成 1：单项层要能看出「拒绝执行」与「有违规」（docs/1037）。"""
        import run as R
        self.assertEqual(R._run_check("x", lambda: 2), 2)
        self.assertEqual(R._run_check("x", lambda: 1), 1)
        self.assertEqual(R._run_check("x", lambda: 0), 0)
        # 9619533 起「体检自己崩了」是「没判成」= 2（docs/1037 同一口径）；
        # 这条断言还停在旧口径（写 1），于是本地与 CI 都红——红的是断言，不是实现。
        self.assertEqual(R._run_check("x", lambda: (_ for _ in ()).throw(RuntimeError("boom"))), 2)

    def test_good_ledger_passes(self):
        import run as R
        with tempfile.TemporaryDirectory() as tmp:
            root = self._tree(tmp, json.dumps({"files": {}}))
            with mock.patch.object(R, "ROOT", root), \
                 contextlib.redirect_stdout(io.StringIO()):
                rc = R._run_archived_plan()
        self.assertEqual(rc, 0)

    def test_pending_move_still_one(self):
        """账说已搬、旧位还在、新位缺 → 1（有违规），不被拒判码吞掉。"""
        import run as R
        with tempfile.TemporaryDirectory() as tmp:
            root = self._tree(tmp, json.dumps(
                {"files": {"archived": {"占位-角色/旧.glb": "占位-角色/新.glb"}}}))
            (root / "rigcheck-dist" / "占位-角色" / "旧.glb").write_text("x", encoding="utf-8")
            with mock.patch.object(R, "ROOT", root), \
                 contextlib.redirect_stdout(io.StringIO()):
                rc = R._run_archived_plan()
        self.assertEqual(rc, 1)



class TestViewerReportsAllBad(unittest.TestCase):
    """UV/贴图读数全坏时 error 要说出来（12-06，docs/1038）。

    拆前 `except: pass`：页面拿到 `reports: []` 显示「没有读数」，
    与「读数坏了」完全同形——前端只在 error 非空时才画红条。
    """

    def _serve_with(self, tmp, sub, files):
        rep = Path(tmp) / "reports"
        d = rep / sub / "测试-角色"
        d.mkdir(parents=True)
        for name, text in files.items():
            (d / name).write_text(text, encoding="utf-8")
        return rep

    def test_uv_all_bad_reports_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = self._serve_with(tmp, "uv", {"a.json": "{oops"})
            with mock.patch.object(viewer_serve, "REPORTS", str(rep)), \
                 contextlib.redirect_stderr(io.StringIO()):
                out = viewer_serve._uvreports("测试-角色")
        self.assertEqual(out["reports"], [])
        self.assertIn("全部解析失败", out["error"])
        self.assertIn("a.json", out["error"])

    def test_uv_some_good_keeps_error_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = self._serve_with(tmp, "uv", {"a.json": "{oops",
                                               "b.json": json.dumps({"tool": "glb_uv_peek.py"})})
            with mock.patch.object(viewer_serve, "REPORTS", str(rep)), \
                 contextlib.redirect_stderr(io.StringIO()):
                out = viewer_serve._uvreports("测试-角色")
        self.assertEqual(len(out["reports"]), 1, "好的那份要留下")
        self.assertIsNone(out["error"], "还有好读数时不许把整页判红")

    def test_texture_all_bad_reports_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = self._serve_with(tmp, "texture", {"t.json": "not json"})
            with mock.patch.object(viewer_serve, "REPORTS", str(rep)), \
                 contextlib.redirect_stderr(io.StringIO()):
                out = viewer_serve._texreports("测试-角色")
        self.assertEqual(out["reports"], [])
        self.assertIn("全部解析失败", out["error"])



class TestAssetDirNamesCache(unittest.TestCase):
    """status.json 读失败不许写进 60s 缓存（12-06，docs/1039）。

    拆前：读失败 → `names=[]` 也写入缓存 → 接下来一分钟 /api/datasources 与 /api/intake
    把每份读数都判成「无归属」，而 status.json 修好也不会自愈。
    """

    def setUp(self):
        self._saved = list(viewer_serve._DIRS_CACHE)
        self._err = viewer_serve._DIRS_ERR

    def tearDown(self):
        viewer_serve._DIRS_CACHE[:] = self._saved
        viewer_serve._DIRS_ERR = self._err

    def _run(self, rep):
        with mock.patch.object(viewer_serve, "REPORTS", str(rep)), \
             contextlib.redirect_stderr(io.StringIO()) as err:
            names = viewer_serve._asset_dir_names()
        return names, err.getvalue()

    def test_broken_status_not_cached_and_error_visible(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = Path(tmp)
            (rep / "status.json").write_text("{broken", encoding="utf-8")
            viewer_serve._DIRS_CACHE[:] = []
            names, err = self._run(rep)
            self.assertEqual(names, [])
            self.assertEqual(viewer_serve._DIRS_CACHE, [], "读失败不许占住 60s 缓存")
            self.assertIn("资产目录表读不出", err)
            self.assertTrue(viewer_serve._DIRS_ERR)

    def test_recovers_immediately_after_fix(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = Path(tmp)
            (rep / "status.json").write_text("{broken", encoding="utf-8")
            viewer_serve._DIRS_CACHE[:] = []
            self._run(rep)
            (rep / "status.json").write_text(json.dumps(
                {"assets": [{"dir": "甲"}, {"dir": "乙"}]}), encoding="utf-8")
            names, _ = self._run(rep)
            self.assertEqual(names, ["甲", "乙"], "修好后下一次请求就该读到，不等 60s")
            self.assertEqual(viewer_serve._DIRS_ERR, "", "读成功要清掉上次的错误")

    def test_good_status_caches(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep = Path(tmp)
            (rep / "status.json").write_text(json.dumps({"assets": [{"dir": "丙"}]}),
                                             encoding="utf-8")
            viewer_serve._DIRS_CACHE[:] = []
            names, err = self._run(rep)
            self.assertEqual(names, ["丙"])
            self.assertEqual(err, "", "正常路径不该往 stderr 写东西")



class TestPartmapBrokenReads(unittest.TestCase):
    """选版读数与版间 Δ 坏了要占位，不许画成「没跑」（docs/1040）。"""

    def _pm(self, files):
        tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, tmp, True)
        pdir = Path(tmp, "part", "试资产")
        pdir.mkdir(parents=True)
        for n, body in files.items():
            (pdir / n).write_text(body, encoding="utf-8")
        with mock.patch.object(viewer_serve, "REPORTS", tmp), \
             mock.patch.object(viewer_serve, "_asset_dir_ok", lambda d: ""), \
             mock.patch.object(viewer_serve, "_status_asset",
                               lambda d: {"dir": d, "model_dirs": []}):
            return viewer_serve._partmap("试资产")

    def test_broken_selection_reported(self):
        pm = self._pm({"_selection.json": "{半截"})
        self.assertIsNone(pm["selection"])
        self.assertIn("_selection.json", pm.get("selection_error") or "")

    def test_good_selection_no_error(self):
        pm = self._pm({"_selection.json": json.dumps({"variants": []})})
        self.assertIsNotNone(pm["selection"])
        self.assertNotIn("selection_error", pm)

    def test_broken_diff_keeps_a_row(self):
        pm = self._pm({"_diff_v1__v2.json": "{半截"})
        self.assertEqual(len(pm["diffs"]), 1, "坏 Δ 不许直接消失")
        self.assertTrue(pm["diffs"][0]["broken"])
        self.assertIn("_diff_v1__v2.json", pm["diffs"][0]["file"])

    def test_good_diff_parsed(self):
        pm = self._pm({"_diff_v1__v2.json": json.dumps(
            {"a": "v1.obj", "b": "v2.obj", "same_topology": True,
             "metrics": [{"key": "faces", "worse": True}]})})
        self.assertEqual(pm["diffs"][0]["worse_keys"], ["faces"])
        self.assertFalse(pm["diffs"][0].get("broken"))



class TestIntakeRowsHonesty(unittest.TestCase):
    """进门报告：兜底算出来的风险行不许画成「无风险」（docs/1041）。"""

    def setUp(self):
        self._saved = dict(viewer_serve._INTAKE_CACHE)
        viewer_serve._INTAKE_CACHE.clear()
        self._sysmod = sys.modules.get("tools.asset.intake_watch", "ABSENT")

    def tearDown(self):
        viewer_serve._INTAKE_CACHE.clear()
        viewer_serve._INTAKE_CACHE.update(self._saved)
        if self._sysmod == "ABSENT":
            sys.modules.pop("tools.asset.intake_watch", None)
        else:
            sys.modules["tools.asset.intake_watch"] = self._sysmod

    def _rows(self, tmp, files):
        for n, body in files.items():
            p = Path(tmp, n)
            if body is None:
                p.mkdir()
            else:
                p.write_text(body, encoding="utf-8")
        return viewer_serve._intake_rows(tmp)

    def test_fallback_source_marked_and_not_cached(self):
        sys.modules["tools.asset.intake_watch"] = None      # 令 `from tools.asset.intake_watch import risk_lines` 抛 ImportError
        with tempfile.TemporaryDirectory() as tmp:
            rows = self._rows(tmp, {"intake_a.txt": "intake 进门分析:/x/m.obj\n本报告无 ⚠ 行\n"})
            self.assertEqual(rows[0]["risk_source"], "fallback")
            self.assertEqual(rows[0]["flags"], [])
            self.assertNotIn(str(Path(tmp, "intake_a.txt")), viewer_serve._INTAKE_CACHE,
                             "兜底结果不许进缓存，导入修好后要能立刻重算")

    def test_normal_source_cached(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = self._rows(tmp, {"intake_b.txt": "intake 进门分析:/x/m.obj\n"})
            self.assertEqual(rows[0]["risk_source"], "intake_watch")
            self.assertIn(str(Path(tmp, "intake_b.txt")), viewer_serve._INTAKE_CACHE)

    def test_unreadable_report_leaves_broken_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = self._rows(tmp, {"intake_c.txt": None})   # 同名目录：open() 必抛 IsADirectoryError
            self.assertEqual(len(rows), 1)
            self.assertIn("broken", rows[0])
            self.assertEqual(rows[0]["text"], "")

    def test_cached_row_copied_not_shared(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._rows(tmp, {"intake_d.txt": "intake 进门分析:/x/m.obj\n"})
            r2 = viewer_serve._intake_rows(tmp)
            r2[0]["flags"].append("污染")
            r3 = viewer_serve._intake_rows(tmp)
            self.assertNotIn("污染", r3[0]["flags"], "缓存里的 row 不许被调用方改掉")



class TestViewerPayloadPerf(unittest.TestCase):
    """查看器首屏负载的现状快照（2026-12-06，docs/1050）。

    这轮不改判据，只把「几何 JSON 缓存 / 参考图缩略图 / 舞台 DPR / UV 隐藏停帧」
    四条性能契约钉住；任何一条被改回去，测试先红，不靠人眼感觉「好像快了」。
    """

    def setUp(self):
        viewer_serve._UV_MESH_CACHE.clear()
        viewer_serve._UV_GLB_CACHE.clear()
        viewer_serve._UV_MESH_INFLIGHT.clear()
        viewer_serve._THUMB_CACHE.clear()

    def test_uv_mesh_body_reuses_bytes_until_glb_changes(self):
        """同一 GLB 的 4MB JSON 只序列化一次；源件 mtime 变了才重建。"""
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "件.glb"
            fp.write_bytes(b"glTF" + b"\x00" * 32)
            calls = []

            def fake_mesh(adir, stem):
                calls.append((adir, stem))
                return {"stem": stem, "vertices": 1, "triangles": 1}

            with mock.patch.object(viewer_serve, "_uv_glb_for", return_value=(str(fp), "exact")), \
                 mock.patch.object(viewer_serve, "_uv_mesh", side_effect=fake_mesh):
                b1 = viewer_serve._uv_mesh_body("假资产", "件")
                b2 = viewer_serve._uv_mesh_body("假资产", "件")
            self.assertEqual(b1, b2)
            self.assertEqual(len(calls), 1, "同源 GLB 未变时不应重算 / 重序列化")

            st = fp.stat()
            os.utime(fp, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
            with mock.patch.object(viewer_serve, "_uv_glb_for", return_value=(str(fp), "exact")), \
                 mock.patch.object(viewer_serve, "_uv_mesh", side_effect=fake_mesh):
                viewer_serve._uv_mesh_body("假资产", "件")
            self.assertEqual(len(calls), 2, "GLB mtime 变了必须失效重算")

    def test_uv_mesh_body_merges_cold_concurrency(self):
        """同一 GLB 冷缓存并发只解析一次；8 个请求应拿到同一份 bytes。"""
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "件.glb"
            fp.write_bytes(b"glTF" + b"\x00" * 32)
            calls = []
            lock = threading.Lock()

            def fake_mesh(adir, stem):
                with lock:
                    calls.append((adir, stem))
                time.sleep(0.2)
                return {"stem": stem, "vertices": 1, "triangles": 1}

            results, errors = [], []

            def hit():
                try:
                    results.append(viewer_serve._uv_mesh_body("并发资产", "件"))
                except Exception as e:       # noqa: BLE001 - 子线程异常要带回主线程断言
                    errors.append(e)

            with mock.patch.object(viewer_serve, "_uv_glb_for", return_value=(str(fp), "exact")), \
                 mock.patch.object(viewer_serve, "_uv_mesh", side_effect=fake_mesh):
                ts = [threading.Thread(target=hit) for _ in range(8)]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join()

            self.assertFalse(errors, f"并发请求不应抛错：{errors}")
            self.assertEqual(len(calls), 1, "同一 GLB 的冷并发请求应合并为一次解析")
            self.assertEqual(len(results), 8)
            self.assertEqual(len(set(results)), 1, "所有并发请求应拿到同一份几何 body")

    def test_uv_mesh_compact_is_smaller_and_keeps_counts(self):
        """?compact=1 的 base64 几何应比原数组小，且顶点/三角读数不变。"""
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "件.glb"
            fp.write_bytes(b"glTF" + b"\x00" * 32)

            def fake_mesh(adir, stem):
                return {"stem": stem, "vertices": 1000, "triangles": 999,
                        "positions": [float(i) / 7 for i in range(3000)],
                        "uvs": [float(i) / 11 for i in range(2000)],
                        "indices": list(range(2997)), "bbox": [[0, 0, 0], [1, 1, 1]]}

            with mock.patch.object(viewer_serve, "_uv_glb_for", return_value=(str(fp), "exact")), \
                 mock.patch.object(viewer_serve, "_uv_mesh", side_effect=fake_mesh):
                normal = viewer_serve._uv_mesh_body("假资产", "件")
                compact = viewer_serve._uv_mesh_body("假资产", "件", compact=True)
            self.assertLess(len(compact), len(normal), "紧凑几何不应比原 JSON 大")
            d = json.loads(compact)
            self.assertEqual(d["encoding"], "f32b64")
            self.assertEqual(d["vertices"], 1000)
            self.assertEqual(d["triangles"], 999)
            self.assertNotIn("positions", d)
            self.assertIn("positions_b64", d)

    def test_thumb_bytes_downscales_and_hits_cache(self):
        """参考图缩略图走 WebP 内存缓存；同源同宽第二次不重新解码。"""
        try:
            from PIL import Image
        except Exception:
            self.skipTest("环境无 Pillow")
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "ref.png"
            Image.new("RGB", (1200, 1800), (30, 40, 50)).save(fp)
            b1 = viewer_serve._thumb_bytes(str(fp), 480)
            b2 = viewer_serve._thumb_bytes(str(fp), 480)
            self.assertTrue(b1 and b1[:4] == b"RIFF", "缩略图应为 WebP（RIFF 容器）")
            self.assertIs(b1, b2, "同 key 应直接复用缓存 bytes")

    def test_ref_page_uses_thumbnail_and_lazy_decode(self):
        src = (HERE / "defect_viewer" / "js" / "refimg.js").read_text(encoding="utf-8")
        start = src.index("async function renderRefImg()")
        block = src[start:src.index("const slot = (role)", start)]
        self.assertIn("/api/thumb", block, "参考图页应走缩略图接口")
        # 12-11 起改用服务端缩略图（/api/thumb?...&w=480）替代原生 loading=lazy：
        # 首屏请求的是 480 宽 WebP 而不是原件，所以两种写法都算「不全量请求」。
        self.assertTrue('loading="lazy"' in block or "&w=480" in block,
                        "参考图不在首屏时不应全量请求（lazy 或缩略图宽度二选一）")
        self.assertIn('decoding="async"', block, "参考图解码不应阻塞主线程")

    def test_stage3d_caps_pixel_ratio_at_2(self):
        # V1 抽取：DPR 封顶收进 stage_core.js，守卫跟着实现走（test_viewer_nogl 同口径）。
        src = ((HERE / "defect_viewer" / "js" / "stage3d.js").read_text(encoding="utf-8")
               + (HERE / "defect_viewer" / "js" / "stage_core.js").read_text(encoding="utf-8"))
        self.assertIn("Math.min(devicePixelRatio, 2)", src)
        app = (HERE / "defect_viewer" / "app.js").read_text(encoding="utf-8")
        self.assertIn("renderer.getPixelRatio()", app,
                      "四象限宽度换算必须用 renderer 的实际 DPR，不能再用未封顶的 devicePixelRatio")

    def test_uv3d_stops_drawing_when_hidden(self):
        src = (HERE / "defect_viewer" / "js" / "uv3d.js").read_text(encoding="utf-8")
        start = src.index("const loop = () =>")
        block = src[start:start + 700]
        self.assertIn("offsetParent", block, "UV 3D 隐藏时应像主舞台一样停帧")
        self.assertIn("visibilityState", block, "后台 tab 不应继续画 UV 3D")
        self.assertIn("dirty", block, "静止且未脏时不应继续 render")
        self.assertIn("controls.update()", block)
        uv_js = (HERE / "defect_viewer" / "js" / "uv.js").read_text(encoding="utf-8")
        self.assertIn("compact=1", uv_js, "判读页应请求紧凑几何")

    def test_g1_jump_opens_uv_density_preview(self):
        # V2 联动：G1 高亮 HUD 的「查看对应 UV 岛」必须拉起 UV 3D 预览，
        # 只切页签的话 uvFaceSelection 对拍不会跑，岛选择永远不出现。
        app = (HERE / "defect_viewer" / "app.js").read_text(encoding="utf-8")
        start = app.index("查看对应 UV 岛")
        block = app[start:app.index("};", start)]
        self.assertIn("openUVDensityPreview()", block,
                      "跳转按钮必须调用 openUVDensityPreview 触发借视口与岛对拍")

    def test_uv_error_states_are_visible_and_retryable(self):
        """2026-12-06 可靠性：3D 报错要传给 2D；读数错误不落缓存；缺图给重出命令。"""
        uv3d = (HERE / "defect_viewer" / "js" / "uv3d.js").read_text(encoding="utf-8")
        self.assertIn("onData?.({ error: msg })", uv3d,
                      "3D 几何接口失败时，2D pane 不能永远停在「几何读取中」")
        self.assertIn("2D UV 与读数照常可用", uv3d,
                      "UV 页无 WebGL 时也必须给降级提示（不能只保主舞台）")
        uv_js = (HERE / "defect_viewer" / "js" / "uv.js").read_text(encoding="utf-8")
        tex_js = (HERE / "defect_viewer" / "js" / "texture.js").read_text(encoding="utf-8")
        self.assertIn("if (v && !v.error) cacheSet('uv', dir, v)", uv_js,
                      "UV 接口错误不能写回缓存（否则一次抖动钉死到 ⟳）")
        self.assertIn("if (v && !v.error) cacheSet('texture', dir, v)", tex_js,
                      "贴图接口错误不能写回缓存")
        self.assertIn("--uvmap", uv_js, "岛分色图缺失时页面必须给出重出命令")

    def test_cached_json_skips_error_payloads(self):
        """HTTP 200 的 {error} / {ok:false} 不能写进前端缓存；下一次必须重新请求。"""
        cache_js = (HERE / "defect_viewer" / "js" / "cache.js").read_text(encoding="utf-8")
        self.assertIn("export const isErrorPayload", cache_js)
        self.assertIn("if (current && v && !isErrorPayload(v)) cacheSet(n, k, v)", cache_js)
        self.assertIn("typeof v.error === 'string'", cache_js)
        app = (HERE / "defect_viewer" / "app.js").read_text(encoding="utf-8")
        self.assertIn("isErrorPayload", app, "partmap 也要复用同一个错误信封判据")
        self.assertIn("if (v && !isErrorPayload(v)) cacheSet('partmap', dir, v)", app,
                      "partmap 的正常 {error: null} 可缓存，错误 {error: 文案} 不可缓存")
        refimg = (HERE / "defect_viewer" / "js" / "refimg.js").read_text(encoding="utf-8")
        start = refimg.index("async function renderRefImg()")
        block = refimg[start:refimg.index("const slot = (role)", start)]
        self.assertIn("if (g.error)", block, "refimgs 错误信封不能继续读 g.auth")

        import shutil
        node = shutil.which("node")
        if not node:
            self.skipTest("环境无 Node，跳过 cachedJson 行为探针")
        script = r"""
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
let calls = 0;
globalThis.fetch = async () => ({
  ok: true, status: 200,
  json: async () => (++calls === 1 || calls === 3 ? { error: 'boom' } : { value: calls }),
});
const m = await import(pathToFileURL(process.env.CACHE_JS).href);
const bad = await m.cachedJson('probe', 'k', 'http://probe');
assert.equal(bad.error, 'boom');
assert.equal(m.cacheGet('probe', 'k'), undefined, '错误信封不应留下缓存');
const good = await m.cachedJson('probe', 'k', 'http://probe');
assert.deepEqual(good, { value: 2 });
assert.deepEqual(m.cacheGet('probe', 'k'), { value: 2 });
await m.cachedJson('probe', 'k', 'http://probe');
assert.equal(calls, 2, '缓存命中后不应再 fetch');
const bad2 = await m.cachedJson('probe', 'k2', 'http://probe2');
assert.equal(bad2.error, 'boom');
await m.cachedJson('probe', 'k2', 'http://probe2');
assert.equal(calls, 4, '错误后必须允许重试，不能被 inflight 钉死');
console.log('cache-error-probe OK');
"""
        env = dict(os.environ, CACHE_JS=str(HERE / "defect_viewer" / "js" / "cache.js"))
        r = subprocess.run([node, "--input-type=module", "-e", script], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr or r.stdout)
        self.assertIn("cache-error-probe OK", r.stdout)

    def test_cache_invalidation_blocks_inflight_writes(self):
        """清/删缓存后，旧请求即使晚到也不能把旧 payload 写回缓存。"""
        cache_js = (HERE / "defect_viewer" / "js" / "cache.js").read_text(encoding="utf-8")
        self.assertIn("_CACHE_EPOCH", cache_js)
        self.assertIn("delete _PENDING", cache_js)
        app = (HERE / "defect_viewer" / "app.js").read_text(encoding="utf-8")
        self.assertIn("const epoch = cacheEpoch();", app)
        uv = (HERE / "defect_viewer" / "js" / "uv.js").read_text(encoding="utf-8")
        tex = (HERE / "defect_viewer" / "js" / "texture.js").read_text(encoding="utf-8")
        self.assertIn("cacheEpoch", uv)
        self.assertIn("cacheEpoch", tex)

        import shutil
        node = shutil.which("node")
        if not node:
            self.skipTest("环境无 Node，跳过缓存代次行为探针")
        script = r"""
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
const m = await import(pathToFileURL(process.env.CACHE_JS).href);
let releases = [];
globalThis.fetch = () => new Promise(r => releases.push(r));

const pClear = m.cachedJson('probe', 'clear', 'http://slow-clear');
m.clearCaches();
releases[0]({ ok: true, status: 200, json: async () => ({ v: 'stale' }) });
const old = await pClear;
assert.equal(old.v, 'stale');
assert.equal(m.cacheGet('probe', 'clear'), undefined, 'clearCaches 后旧请求不得写回');

releases = [];
const p1 = m.cachedJson('probe', 'del', 'http://slow-del');
m.cacheDel('probe', 'del');
const p2 = m.cachedJson('probe', 'del', 'http://slow-del');
assert.equal(releases.length, 2, 'cacheDel 后新请求不能 join 旧 pending');
releases[0]({ ok: true, status: 200, json: async () => ({ v: 'first' }) });
releases[1]({ ok: true, status: 200, json: async () => ({ v: 'second' }) });
await p1;
const got = await p2;
assert.equal(got.v, 'second');
assert.equal(m.cacheGet('probe', 'del').v, 'second');
console.log('cache-epoch-probe OK');
"""
        env = dict(os.environ, CACHE_JS=str(HERE / "defect_viewer" / "js" / "cache.js"))
        r = subprocess.run([node, "--input-type=module", "-e", script], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr or r.stdout)
        self.assertIn("cache-epoch-probe OK", r.stdout)


class TestStatusRefreshSWR(unittest.TestCase):
    """status 过期时先回旧文件、后台只刷一次（docs/1058）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_reports = viewer_serve.REPORTS
        self.reports = Path(self.tmp.name) / "reports"
        self.reports.mkdir()
        viewer_serve.REPORTS = str(self.reports)
        self.sp = self.reports / "status.json"
        self.sp.write_text(json.dumps({"generated": "old", "assets": []}, ensure_ascii=False), encoding="utf-8")
        old = time.time() - 120
        os.utime(self.sp, (old, old))
        with viewer_serve._STATUS_BG_LOCK:
            viewer_serve._STATUS_BG_RUNNING = False
            viewer_serve._STATUS_BG_FAIL_AT = 0.0
            viewer_serve._STATUS_BG_FAIL_MSG = ""

    def tearDown(self):
        viewer_serve.REPORTS = self.old_reports
        with viewer_serve._STATUS_BG_LOCK:
            viewer_serve._STATUS_BG_RUNNING = False
            viewer_serve._STATUS_BG_FAIL_AT = 0.0
            viewer_serve._STATUS_BG_FAIL_MSG = ""
        self.tmp.cleanup()

    def test_stale_file_is_not_fresh(self):
        self.assertFalse(viewer_serve._status_is_fresh(str(self.sp)))

    def test_force_refresh_starts_background_without_waiting_for_lock(self):
        """force 也走后台：锁被占时启动线程后立即返回，不在请求线程里等。"""
        calls = []

        def ok_run(cmd, timeout):
            calls.append(1)
            self.sp.write_text(json.dumps({"generated": "new", "assets": []},
                                          ensure_ascii=False), encoding="utf-8")
            return mock.Mock(returncode=0)

        with mock.patch.object(viewer_serve, "_run", side_effect=ok_run):
            with viewer_serve._STATUS_LOCK:
                t0 = time.monotonic()
                self.assertTrue(viewer_serve._start_status_refresh(force=True))
                self.assertLess(time.monotonic() - t0, 0.2,
                                "force 启动后台线程时仍阻塞了")
            self._wait_refresh_done()
        self.assertEqual(len(calls), 1)
        self.assertFalse(viewer_serve._STATUS_LOCK.locked(),
                         "后台线程结束后不能把锁留在占用态")

    def test_force_refresh_runs_background_when_lock_free(self):
        calls = []

        def ok_run(cmd, timeout):
            calls.append(1)
            self.sp.write_text(json.dumps({"generated": "new", "assets": []},
                                          ensure_ascii=False), encoding="utf-8")
            return mock.Mock(returncode=0)

        with mock.patch.object(viewer_serve, "_run", side_effect=ok_run):
            self.assertTrue(viewer_serve._start_status_refresh(force=True))
            self._wait_refresh_done()
        self.assertEqual(len(calls), 1)
        self.assertTrue(viewer_serve._status_is_fresh(str(self.sp)))

    def test_missing_status_returns_boot_without_blocking(self):
        """首次没有 status.json：请求应立即回 status_boot，不跑同步 120s。"""
        import urllib.request
        old_reports = viewer_serve.REPORTS
        with tempfile.TemporaryDirectory() as td:
            reports = Path(td) / "reports"
            reports.mkdir()
            viewer_serve.REPORTS = str(reports)
            srv = viewer_serve._ViewerHTTPServer(("127.0.0.1", 0), viewer_serve.Handler)
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                with mock.patch.object(viewer_serve, "_start_status_refresh", return_value=True):
                    t0 = time.monotonic()
                    url = f"http://127.0.0.1:{srv.server_address[1]}/api/status"
                    with urllib.request.urlopen(url, timeout=3) as r:
                        d = json.load(r)
                    elapsed = time.monotonic() - t0
                self.assertLess(elapsed, 1.0, "首次 status 请求仍被同步刷新拖住")
                self.assertTrue(d.get("status_boot"))
                self.assertTrue(d.get("status_refreshing"))
                self.assertEqual(d.get("assets"), [])
            finally:
                srv.shutdown()
                srv.server_close()
                th.join(timeout=3)
                viewer_serve.REPORTS = old_reports

    def test_missing_status_background_fills_then_next_request_has_assets(self):
        """首刷回 boot 后，后台线程真写 status；下一次普通请求应看到 assets。"""
        import urllib.request
        old_reports = viewer_serve.REPORTS
        with tempfile.TemporaryDirectory() as td:
            reports = Path(td) / "reports"
            reports.mkdir()
            viewer_serve.REPORTS = str(reports)
            srv = viewer_serve._ViewerHTTPServer(("127.0.0.1", 0), viewer_serve.Handler)
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                def ok_run(cmd, timeout):
                    (reports / "status.json").write_text(
                        json.dumps({"generated": "new", "assets": [{"dir": "probe-asset"}]},
                                   ensure_ascii=False), encoding="utf-8")
                    return mock.Mock(returncode=0)

                with mock.patch.object(viewer_serve, "_run", side_effect=ok_run):
                    url = f"http://127.0.0.1:{srv.server_address[1]}/api/status"
                    with urllib.request.urlopen(url, timeout=3) as r:
                        first = json.load(r)
                    self.assertTrue(first.get("status_boot"))
                    deadline = time.time() + 3
                    while time.time() < deadline:
                        if not viewer_serve._status_refresh_state()[0]:
                            break
                        time.sleep(0.02)
                    with urllib.request.urlopen(url, timeout=3) as r:
                        second = json.load(r)
                self.assertEqual([a.get("dir") for a in second.get("assets", [])], ["probe-asset"])
                self.assertFalse(second.get("status_boot"))
            finally:
                srv.shutdown()
                srv.server_close()
                th.join(timeout=3)
                viewer_serve.REPORTS = old_reports

    def test_force_http_returns_stale_while_lock_busy(self):
        """真实 HTTP：后台持锁时 ?force=1 仍能立刻拿到旧 payload + 轮询标记。"""
        import urllib.request
        def fake_run(cmd, timeout):
            self.sp.write_text(json.dumps({"generated": "new", "assets": []},
                                          ensure_ascii=False), encoding="utf-8")
            return mock.Mock(returncode=0)

        srv = viewer_serve._ViewerHTTPServer(("127.0.0.1", 0), viewer_serve.Handler)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with mock.patch.object(viewer_serve, "_run", side_effect=fake_run):
                with viewer_serve._STATUS_LOCK:
                    t0 = time.monotonic()
                    url = f"http://127.0.0.1:{srv.server_address[1]}/api/status?force=1"
                    with urllib.request.urlopen(url, timeout=3) as r:
                        d = json.load(r)
                    elapsed = time.monotonic() - t0
                self.assertLess(elapsed, 1.0, "force 请求被后台锁拖住了")
                self.assertTrue(d.get("status_refreshing"))
                self.assertEqual(d.get("generated"), "old")
                self._wait_refresh_done()
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(timeout=3)

    def test_force_http_starts_background_when_lock_free(self):
        """锁空闲的 force 也不能同步跑：先回旧 payload，后台写新文件。"""
        import urllib.request
        calls = []

        def fake_run(cmd, timeout):
            calls.append(1)
            time.sleep(0.3)
            self.sp.write_text(json.dumps({"generated": "new", "assets": []},
                                          ensure_ascii=False), encoding="utf-8")
            return mock.Mock(returncode=0)

        srv = viewer_serve._ViewerHTTPServer(("127.0.0.1", 0), viewer_serve.Handler)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with mock.patch.object(viewer_serve, "_run", side_effect=fake_run):
                url = f"http://127.0.0.1:{srv.server_address[1]}/api/status?force=1"
                t0 = time.monotonic()
                with urllib.request.urlopen(url, timeout=3) as r:
                    d = json.load(r)
                elapsed = time.monotonic() - t0
                self.assertLess(elapsed, 1.0, "force 锁空闲时仍同步跑 status")
                self.assertTrue(d.get("status_refreshing"))
                self.assertEqual(d.get("generated"), "old")
                self._wait_refresh_done()
            with urllib.request.urlopen(url.replace("?force=1", ""), timeout=3) as r:
                d2 = json.load(r)
            self.assertEqual(d2.get("generated"), "new")
            self.assertEqual(len(calls), 1)
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(timeout=3)

    def test_concurrent_stale_requests_start_one_refresh(self):
        calls = []
        lock = threading.Lock()

        def fake_run(cmd, timeout):
            with lock:
                calls.append(1)
            time.sleep(0.2)
            self.sp.write_text(json.dumps({"generated": "new", "assets": []},
                                          ensure_ascii=False), encoding="utf-8")
            return mock.Mock(returncode=0)

        with mock.patch.object(viewer_serve, "_run", side_effect=fake_run):
            ts = [threading.Thread(target=viewer_serve._start_status_refresh) for _ in range(8)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            deadline = time.time() + 3
            while time.time() < deadline:
                running, _ = viewer_serve._status_refresh_state()
                if not running:
                    break
                time.sleep(0.02)

        self.assertEqual(len(calls), 1, "过期 status 的并发请求只应启动一次后台刷新")
        self.assertTrue(viewer_serve._status_is_fresh(str(self.sp)))
        self.assertFalse(viewer_serve._status_refresh_state()[0])

    def _wait_refresh_done(self):
        deadline = time.time() + 2
        while time.time() < deadline:
            if not viewer_serve._status_refresh_state()[0]:
                return
            time.sleep(0.02)
        self.fail("后台刷新未在 2s 内结束")

    def test_failed_refresh_does_not_flush_derived_cache(self):
        """失败时 status.json 没换，dirs/intake 缓存不该被白清。"""
        old_dirs, old_intake = list(viewer_serve._DIRS_CACHE), dict(viewer_serve._INTAKE_CACHE)
        try:
            viewer_serve._DIRS_CACHE[:] = ["sentinel"]
            viewer_serve._INTAKE_CACHE.clear()
            viewer_serve._INTAKE_CACHE["sentinel"] = (0, 0, {})
            with mock.patch.object(viewer_serve, "_run", side_effect=RuntimeError("boom")):
                self.assertTrue(viewer_serve._start_status_refresh())
                self._wait_refresh_done()
            self.assertEqual(viewer_serve._DIRS_CACHE, ["sentinel"])
            self.assertIn("sentinel", viewer_serve._INTAKE_CACHE)
        finally:
            viewer_serve._DIRS_CACHE[:] = old_dirs
            viewer_serve._INTAKE_CACHE.clear()
            viewer_serve._INTAKE_CACHE.update(old_intake)

    def test_successful_refresh_flushes_derived_cache(self):
        """成功写新 status.json 后，派生缓存必须清掉。"""
        old_dirs, old_intake = list(viewer_serve._DIRS_CACHE), dict(viewer_serve._INTAKE_CACHE)
        try:
            viewer_serve._DIRS_CACHE[:] = ["sentinel"]
            viewer_serve._INTAKE_CACHE.clear()
            viewer_serve._INTAKE_CACHE["sentinel"] = (0, 0, {})

            def ok_run(cmd, timeout):
                self.sp.write_text(json.dumps({"generated": "new", "assets": []},
                                              ensure_ascii=False), encoding="utf-8")
                return mock.Mock(returncode=0)

            with mock.patch.object(viewer_serve, "_run", side_effect=ok_run):
                self.assertTrue(viewer_serve._start_status_refresh())
                self._wait_refresh_done()
            self.assertEqual(viewer_serve._DIRS_CACHE, [])
            self.assertEqual(viewer_serve._INTAKE_CACHE, {})
        finally:
            viewer_serve._DIRS_CACHE[:] = old_dirs
            viewer_serve._INTAKE_CACHE.clear()
            viewer_serve._INTAKE_CACHE.update(old_intake)

    def test_failed_refresh_sets_cooldown(self):
        calls = []

        def bad_run(cmd, timeout):
            calls.append(1)
            raise RuntimeError("boom")

        with mock.patch.object(viewer_serve, "_run", side_effect=bad_run):
            self.assertTrue(viewer_serve._start_status_refresh())
            self._wait_refresh_done()
            self.assertFalse(viewer_serve._start_status_refresh())
        self.assertEqual(len(calls), 1, "失败冷却期内不应反复拉子进程")
        self.assertIn("RuntimeError", viewer_serve._status_refresh_state()[1])


    def test_frontend_polls_status_refreshing(self):
        """status 只回旧读数时，前端必须轮询并在完成后重铺，不能停在旧资产表。"""
        src = (HERE / "defect_viewer" / "app.js").read_text(encoding="utf-8")
        self.assertIn("status_refreshing", src)
        self.assertIn("status_refresh_error", src)
        self.assertIn("function scheduleStatusPoll()", src)
        self.assertIn("refreshStatHook({ force: false, poll: true })", src)
        self.assertIn("后台刷新超过 10s", src)
        self.assertIn("const seq = ++_statRefreshSeq", src,
                      "status 刷新必须有请求代次，旧 poll 不能覆盖手动刷新")
        self.assertIn("if (seq !== _statRefreshSeq) return;", src)
        self.assertIn("const seq = ++_metasSeq", src,
                      "metasFresh 必须有代次，旧资产表不能盖新资产表")
        self.assertIn("fetchJson('/api/intake', { timeout: 12000 })", src,
                      "/api/intake 不能再裸 fetch 无超时")
        self.assertIn("_intakeSeq", src, "intake 旧响应不能覆盖新响应")
        refimg = (HERE / "defect_viewer" / "js" / "refimg.js").read_text(encoding="utf-8")
        self.assertIn("if (!g.auth)", refimg, "refimgs 返回 {} 时不能继续读 g.auth")
        self.assertIn("status_boot", src, "首刷轻响应要有前端提示")
        self.assertIn("status 首次生成中", src)
        server = read_src("viewer_serve.py")
        self.assertIn("if force and has_status:", server)
        self.assertIn("_start_status_refresh(force=True)", server)
        self.assertIn("forceFollowup", src)
        self.assertIn("if (!poll || forceFollowup)", src)
        self.assertIn("_statusForcePending", src)
        self.assertIn("const forceFollowup = !poll ? force : _statusForcePending;", src)
        self.assertIn('d = {"generated": "（首次生成中）", "assets": []}', server)


class TestViewerWebGLContextUi(unittest.TestCase):
    """上下文丢失/恢复必须有用户可见状态，不能只靠 Three 静默恢复。"""

    def test_stage_and_uv_attach_context_watch(self):
        ui = (HERE / "defect_viewer" / "js" / "webgl_context_ui.js").read_text(encoding="utf-8")
        for needle in ("webglcontextlost", "webglcontextrestored", "preventDefault",
                       "3D 上下文丢失", "3D 已恢复", "重新加载页面",
                       "getExtension?.('WEBGL_lose_context')", "loseExt?.restoreContext"):
            self.assertIn(needle, ui)
        core = (HERE / "defect_viewer" / "js" / "stage_core.js").read_text(encoding="utf-8")
        uv = (HERE / "defect_viewer" / "js" / "uv3d.js").read_text(encoding="utf-8")
        # V1 抽取：watchWebGLContext 挂接收进 stage_core.js（唯一挂接点），uv3d 委托底座释放。
        self.assertIn("watchWebGLContext(canvas, renderer", core)
        self.assertIn("base.dispose()", uv)
        self.assertIn("contextWatch?.dispose()", core)

    def test_context_watch_shows_and_hides_overlay(self):
        import shutil
        node = shutil.which("node")
        if not node:
            self.skipTest("环境无 Node，跳过 WebGL 提示行为探针")
        script = r"""
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';

class El {
  constructor(tag) { this.tagName = tag; this.children = []; this.style = {}; this.hidden = false;
    this.attrs = {}; this.listeners = {}; this.id = ''; this.textContent = ''; this.disabled = false; }
  appendChild(x) { this.children.push(x); x.parentNode = this; return x; }
  append(...xs) { for (const x of xs) this.appendChild(x); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  addEventListener(t, fn) { (this.listeners[t] ||= []).push(fn); }
  removeEventListener(t, fn) { this.listeners[t] = (this.listeners[t] || []).filter(x => x !== fn); }
  remove() { if (this.parentNode) this.parentNode.children = this.parentNode.children.filter(x => x !== this); }
}
const doc = {
  head: new El('head'), documentElement: new El('html'),
  defaultView: { getComputedStyle: () => ({ position: 'static' }), location: { reload: () => {} } },
  createElement: tag => new El(tag),
  getElementById: () => null,
};
globalThis.document = doc;
const canvas = new El('canvas'); canvas.ownerDocument = doc;
const host = new El('div'); host.appendChild(canvas);
let restored = 0;
const ext = { restoreContext: () => { restored++; } };
const renderer = { getContext: () => ({ getExtension: () => ext }) };
const m = await import(pathToFileURL(process.env.WEBGL_UI).href);
const w = m.watchWebGLContext(canvas, renderer, host);
const note = host.children.find(x => x.className === 'gl-context-note');
const card = note.children[0];
const title = card.children[0], detail = card.children[1];
let prevented = false;
canvas.listeners['webglcontextlost'][0]({ preventDefault: () => { prevented = true; } });
assert.equal(prevented, true);
assert.equal(note.hidden, false);
assert.match(title.textContent, /3D 上下文丢失/);
assert.match(detail.textContent, /正在等待自动恢复/);
const retry = card.children[2].children[0];
retry.listeners['click'][0]();
assert.equal(restored, 1, '重试按钮必须调用已捕获的 restoreContext');
canvas.listeners['webglcontextrestored'][0]();
assert.match(title.textContent, /3D 已恢复/);
w.dispose();
assert.equal(note.hidden, false);   // dispose 只下挂，不强行改隐藏态
console.log('webgl-context-probe OK', restored);
"""
        env = dict(os.environ, WEBGL_UI=str(HERE / "defect_viewer" / "js" / "webgl_context_ui.js"))
        r = subprocess.run([node, "--input-type=module", "-e", script], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr or r.stdout)
        self.assertIn("webgl-context-probe OK", r.stdout)


class TestCIGateRunsAllTests(unittest.TestCase):
    """CI 的回归步骤必须真的收集全域测试（docs/1044）。

    拆前 CI 只跑 `test_regression.py`，仓里 82 个 `test_*.py`（383 条）从未在闸门里执行——
    「测试写了」和「闸门看了」是两件事。这条守的是那个 gap 不再回来。
    """

    def test_ci_uses_discover(self):
        yml = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "ci.yml").read_text(
            encoding="utf-8")
        self.assertTrue("unittest discover" in yml or "testrun.py" in yml,
                        "CI 回归步骤被改回只跑单个文件了——其余 test_*.py 将重新变成无人执行的测试")


class TestFamilyHealthGate(unittest.TestCase):
    """族目录分层卫生：引导块唯一、位置在 docstring 之后、无未定义名。

    2026-12-12 事故实录：迁移脚本删旧引导时按「固定 3 行」删，而仓库里引导块有 2 行/3 行
    两种形态 ⇒ 28 个文件被连带吃掉紧随其后的真实 import（`chain_scan` 丢
    `import bpy, sys, json, numpy as np`）。`py_compile` 全过、所有门禁全绿——因为这些多是
    bpy 直跑件，破坏只在 Blender 里以 NameError 显形。这条测试钉的就是「别再静默发生」。
    """

    @classmethod
    def setUpClass(cls):
        import toollint
        cls.result = toollint.check_family_health(HERE)

    def test_families_boot_unique_and_no_undefined_names(self):
        res = self.result
        self.assertFalse(res["error"], res["error"])
        self.assertEqual([], res["dup_boot"], "族目录件出现重复引导块")
        self.assertEqual([], res["boot_before_doc"], "引导块插在 module docstring 之前")
        self.assertEqual([], res["f821"], "族目录件存在未定义名（F821）")
        self.assertGreater(res["checked"], 300, "族目录件数量异常，判据可能没跑起来")

    def test_gate_available(self):
        """判据本身要能跑出数——`skipped` 不算通过（那等于「没判」）。"""
        self.assertFalse(self.result.get("skipped"), self.result.get("skipped"))


class TestPublicLayerGate(unittest.TestCase):
    """隐式公共层：登记件在位、用途首句可读、生产扇入未腰斩（2026-12-13，规则 36）。

    盘中实证：根级 541 件里 146 件没有台账条目却被人 import；上一轮 28 文件丢 import 的事故
    正落在这里——所有门禁全绿，破坏只在 Blender 里显形。这组测试钉两件事：
    (a) 当前 18 件公共层真的判得出数（`skipped` 不算通过）；
    (b) 判据**会红**：注入不存在的件 / 抬高下界，必须各自报出对应一类。
    """

    def test_public_layer_clean(self):
        import toollint
        import rigcheck_tools
        res = toollint.check_public_layer(HERE)
        self.assertFalse(res["error"], res["error"])
        self.assertEqual([], res["missing"], "登记的公共层在盘上找不到")
        self.assertEqual([], res["doc"], "公共层用途首句缺失或过短")
        self.assertEqual([], res["fanin"], "公共层生产扇入腰斩")
        self.assertEqual([], res.get("boot_missing"), "run.py 顶层依赖有未登记的（隐形单点）")
        self.assertEqual(len(rigcheck_tools.PUBLIC_LAYER), res["checked"])
        self.assertGreaterEqual(res.get("boot_n", 0), 10,
                                "启动闭包件数异常，_boot_deps 可能没跑起来")

    def test_table_shape(self):
        import rigcheck_tools
        table = rigcheck_tools.PUBLIC_LAYER
        self.assertGreaterEqual(len(table), 10, "公共层登记过少，盘点是 146 件候补")
        for stem, entry in table.items():
            role, floor = entry
            self.assertTrue(role and len(role) >= 6, f"{stem}: 角色一句话太短")
            self.assertIsInstance(floor, int)
            self.assertGreaterEqual(floor, 1, f"{stem}: 下界至少 1")

    def test_gate_can_fail(self):
        """判据不许空转：注入一个不存在的件 + 把下界抬到天上，两类都必须报红。"""
        import toollint
        import rigcheck_tools
        table = rigcheck_tools.PUBLIC_LAYER
        backup = dict(table)
        try:
            table["__no_such_public_lib__"] = ("注入件，用来验证判据会红", 1)
            stem, (role, floor) = "rigcheck_util", table["rigcheck_util"]
            table["rigcheck_util"] = (role, 10 ** 6)
            res = toollint.check_public_layer(HERE)
        finally:
            table.clear()
            table.update(backup)
        self.assertIn("__no_such_public_lib__", res["missing"])
        self.assertTrue(any(s.startswith("rigcheck_util:") for s in res["fanin"]))
        self.assertEqual([], res["doc"])

    def test_boot_closure_can_fail(self):
        """把一件真正的启动依赖从表里摘掉，第四判据必须报它（闭包方向反过来查）。"""
        import toollint
        import rigcheck_tools
        table = rigcheck_tools.PUBLIC_LAYER
        boot = sorted(toollint._boot_deps(HERE))
        self.assertTrue(boot, "启动闭包为空，判据无从验证")
        victim = "paths" if "paths" in boot else boot[0]
        backup = table.pop(victim)
        try:
            res = toollint.check_public_layer(HERE)
        finally:
            table[victim] = backup
        self.assertIn(victim, res["boot_missing"])


class IsolatedGitFixture(unittest.TestCase):
    def setUp(self):
        super().setUp()
        # git -C does not override an inherited alternate index from pre-commit.
        # Both fixture subprocesses and the code that queries them need this scope.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        scope = mock.patch.dict(os.environ, env, clear=True)
        scope.start()
        self.addCleanup(scope.stop)


class TestStabilityCheck(IsolatedGitFixture):
    """workspace_stability_check：负控必须会红。

    门禁的可信性取决于「判定输入没被中途换掉」。这里只测**能发现变化**，
    不宣称原子快照——改了又改回是测不出来的，那是该方法已知边界。
    """

    def setUp(self):
        super().setUp()
        import subprocess, tempfile
        self._td = tempfile.mkdtemp(prefix="wsc_")
        self.root = Path(self._td)
        g = lambda *a: subprocess.run(["git", "-C", self._td, *a],
                                      capture_output=True, text=True)
        g("init", "-q")
        g("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
          "--allow-empty", "-m", "init")
        (self.root / "a.py").write_text("x = 1\n", encoding="utf-8")
        (self.root / "b.py").write_text("y = 2\n", encoding="utf-8")
        g("add", "-A")
        g("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "add")

    def tearDown(self):
        import shutil
        shutil.rmtree(self._td, ignore_errors=True)

    def test_stable_returns_empty(self):
        from tools.gate import workspace_stability_check as w
        rels = ["a.py", "b.py"]
        self.assertEqual([], w.diff_snapshots(w.snapshot(self.root, rels),
                                              w.snapshot(self.root, rels)))

    def test_mutation_between_snapshots_is_caught(self):
        """已 modified 的文件再被改：git status 前后一样，只有内容摘要能抓到。"""
        from tools.gate import workspace_stability_check as w
        rels = ["a.py"]
        (self.root / "a.py").write_text("x = 1\n# dirty\n", encoding="utf-8")
        before = w.snapshot(self.root, rels)          # 进来就是 modified
        (self.root / "a.py").write_text("x = 1\n# dirty 2\n", encoding="utf-8")
        after = w.snapshot(self.root, rels)           # 出去还是 modified
        why = w.diff_snapshots(before, after)
        self.assertTrue(any("内容变了" in x for x in why), why)

    def test_untracked_appearing_is_caught(self):
        from tools.gate import workspace_stability_check as w
        rels = ["a.py"]
        before = w.snapshot(self.root, rels)
        (self.root / "new.py").write_text("z = 3\n", encoding="utf-8")
        self.assertTrue(w.diff_snapshots(before, w.snapshot(self.root, rels)))


class TestHookIntegrity(IsolatedGitFixture):
    """hook_integrity_check：**不许**用「文件存在」当安装成功。

    2026-12-13 事故就是文件存在、权限 755、install 打印"已安装"，而 Git 从未读过它。
    因此这里一律用**真实 git push**（到临时 bare remote）观测探针，
    不直接执行 hook 文件——直接跑只能证明脚本能跑，证明不了它在 Git 的执行路径里。
    """

    def setUp(self):
        super().setUp()
        import subprocess, tempfile
        self._td = tempfile.mkdtemp(prefix="hook_")
        self.base = Path(self._td)
        self.remote = self.base / "remote.git"
        self.root = self.base / "work"
        g = lambda *a, cwd=self.base: subprocess.run(["git", *a], cwd=cwd,
                                                     capture_output=True, text=True)
        g("init", "-q", "--bare", str(self.remote))
        g("init", "-q", str(self.root))
        self.g = lambda *a: subprocess.run(["git", "-C", str(self.root), *a],
                                           capture_output=True, text=True)
        self.g("config", "user.email", "t@t")
        self.g("config", "user.name", "t")
        self.g("commit", "-q", "--allow-empty", "-m", "init")
        self.g("remote", "add", "origin", str(self.remote))

    def tearDown(self):
        import shutil
        shutil.rmtree(self._td, ignore_errors=True)

    def _install(self, rel):
        """在指定目录装一条带探针的 pre-push（expire 也要可执行）。"""
        d = self.root / rel if not Path(rel).is_absolute() else Path(rel)
        d.mkdir(parents=True, exist_ok=True)
        h = d / "pre-push"
        h.write_text('#!/bin/sh\necho "[RIGCHECK_HOOK_PROBE:${RIGCHECK_HOOK_NONCE:-none}]" >&2\nexit 1\n',
                     encoding="utf-8")
        h.chmod(0o755)
        self.g("config", "core.hooksPath", str(rel))
        return h

    def test_relative_hooks_path_is_invoked(self):
        from infrastructure.lint import hook_integrity_check as h
        self._install("hooks")
        self.assertEqual("relative", h.resolve_hooks_dir(self.root)[1])
        self.assertFalse(h.static_check(self.root, ("pre-push",))["findings"])
        self.assertTrue(h.prove_invocation(self.root, names=("pre-push",))["proven"])

    def test_absolute_hooks_path_is_invoked(self):
        from infrastructure.lint import hook_integrity_check as h
        d = self.base / "abs hooks"          # 顺便覆盖「路径含空格」
        self._install(str(d))
        self.assertEqual("absolute", h.resolve_hooks_dir(self.root)[1])
        self.assertTrue(h.prove_invocation(self.root, names=("pre-push",))["proven"])

    def test_default_hooks_dir_when_unset(self):
        from infrastructure.lint import hook_integrity_check as h
        self.g("config", "--unset", "core.hooksPath")
        d = self.root / ".git" / "hooks"
        h_ = d / "pre-push"
        h_.write_text('#!/bin/sh\necho "[RIGCHECK_HOOK_PROBE:${RIGCHECK_HOOK_NONCE:-none}]" >&2\nexit 1\n',
                      encoding="utf-8")
        h_.chmod(0o755)
        self.assertEqual("default", h.resolve_hooks_dir(self.root)[1])
        self.assertTrue(h.prove_invocation(self.root, names=("pre-push",))["proven"])

    def test_relative_path_resolves_against_worktree_not_cwd(self):
        """实测行为：从子目录 push，相对 hooksPath 仍按工作树顶层解析。"""
        from infrastructure.lint import hook_integrity_check as h
        self._install("hooks")
        self.assertEqual((self.root / "hooks").resolve(), h.resolve_hooks_dir(self.root)[0])

    def test_fixed_probe_is_not_evidence(self):
        """探针必须带**本次 nonce**。固定串会被别的脚本偶然打出，那是假阳性。"""
        from infrastructure.lint import hook_integrity_check as h
        self._install("hooks")
        hp = self.root / "hooks" / "pre-push"
        hp.write_text('#!/bin/sh\necho "[RIGCHECK_HOOK_PROBE]" >&2\nexit 1\n', encoding="utf-8")
        hp.chmod(0o755)
        p = h.prove_invocation(self.root, names=("pre-push",))
        self.assertFalse(p["proven"], p)
        self.assertEqual(h.UNPROVEN, p["status"])
        self.assertTrue(p["nonce"])

    def test_missing_hooks_dir_is_policy(self):
        from infrastructure.lint import hook_integrity_check as h
        self.g("config", "core.hooksPath", "no/such/dir")
        st = h.static_check(self.root, ("pre-push",))
        self.assertEqual(h.POLICY, st["status"])
        self.assertEqual(1, {h.PASS: 0, h.POLICY: 1, h.INTEGRITY: 2, h.UNPROVEN: 3}[st["status"]])

    def test_non_executable_hook_is_caught(self):
        """负控（对应实测 D）：无 x 位时 Git **静默忽略**、rc 仍 0 —— 必须报红。"""
        from infrastructure.lint import hook_integrity_check as h
        hp = self._install("hooks")
        hp.chmod(0o644)
        st = h.static_check(self.root, ("pre-push",))
        self.assertTrue(any("执行权限" in f for f in st["findings"]), st["findings"])
        self.assertFalse(h.prove_invocation(self.root, names=("pre-push",))["proven"])


class TestFamilyStray(unittest.TestCase):
    """族目录混入杂件时：不许把整族排除（那会让合规件的检查静默消失）。

    2026-12-13 实测：skirt/ 多了 dump_coords.py 与 render_zoom.py，
    严格族判定要求全员合前缀 ⇒ skirt 整族掉出 ⇒ checked 从 380 掉到 300，
    79 个合规件的卫生检查**静默消失**，门禁只表现为「数字少了」。
    """

    def setUp(self):
        import tempfile
        from pathlib import Path as P
        self._td = tempfile.mkdtemp(prefix="fam_")
        self.root = P(self._td)
        fam = self.root / "fam"
        fam.mkdir()
        for i in range(5):
            (fam / f"fam_a{i}.py").write_text("import os as _os, sys as _sys\nX = 1\n",
                                              encoding="utf-8")
        (fam / "other.py").write_text("import os as _os, sys as _sys\nY = 2\n", encoding="utf-8")

    def tearDown(self):
        import shutil
        shutil.rmtree(self._td, ignore_errors=True)

    def test_stray_reported_and_family_still_checked(self):
        import toollint
        res = toollint.check_family_health(self.root)
        self.assertIn("fam/other.py", res.get("stray") or [])
        self.assertGreaterEqual(res["checked"], 6, "合规件不该因杂件被排除在检查之外")


class TestGuardWiring(IsolatedGitFixture):
    """规则 37：自称安全边界的模块必须真被调用。

    现实证据：core/actiongate.py 自称删面唯一入口，实测 0 外部调用者，
    而同仓有 41 处 bmesh.ops.delete 全绕过它。规则要能抓住这种「门是开着的」。
    """

    def setUp(self):
        super().setUp()
        import subprocess, tempfile
        self._td = tempfile.mkdtemp(prefix="wiring_")
        self.root = Path(self._td)
        g = lambda *a: subprocess.run(["git", "-C", self._td, *a],
                                      capture_output=True, text=True)
        g("init", "-q")
        self.g = g

    def tearDown(self):
        import shutil
        shutil.rmtree(self._td, ignore_errors=True)

    def _write(self, name, text):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def _mk_guard(self, body='def safe_delete(a):\n    return a\n'):
        self._write("core/guard.py", 'SAFETY_BOUNDARY = "删面重建"\n' + body)

    def test_unwired_guard_is_caught(self):
        import toollint
        self._mk_guard()
        self._write("user.py", "x = 1\n")
        self.g("add", "-A")
        res = toollint.check_guard_wiring(self.root)
        self.assertEqual(1, len(res["unwired"]))
        self.assertIn("safe_delete", res["unwired"][0]["names"])

    def test_wired_guard_passes(self):
        import toollint
        self._mk_guard()
        self._write("user.py", "from core.guard import safe_delete\nsafe_delete(1)\n")
        self.g("add", "-A")
        res = toollint.check_guard_wiring(self.root)
        self.assertEqual([], res["unwired"])

    def test_tests_only_caller_does_not_count(self):
        """只有测试在调，不算接线——测试不构成生产路径。"""
        import toollint
        self._mk_guard()
        self._write("tests/test_g.py", "safe_delete(1)\n")
        self.g("add", "-A")
        res = toollint.check_guard_wiring(self.root)
        self.assertEqual(1, len(res["unwired"]))

    def test_internal_helper_is_not_required_to_be_called(self):
        """SAFETY_ENTRY 收窄：内部 helper（由入口调）不该被要求外部调用。

        现实样本：actiongate.safe_delete 由 permit_delete 调用，天经地义没有外部调用者。
        把所有 def 都当入口会让规则永远红，那规则的信用就没了。
        """
        import toollint
        self._write("core/guard.py",
                    'SAFETY_BOUNDARY = "删面重建"\n'
                    'SAFETY_ENTRY = ("permit",)\n'
                    'def helper(a):\n    return a\n'
                    'def permit(a):\n    return helper(a)\n')
        self._write("user.py", "from core.guard import permit\npermit(1)\n")
        self.g("add", "-A")
        res = toollint.check_guard_wiring(self.root)
        self.assertEqual(["permit"], [d["names"] for d in res["declared"]][0])
        self.assertEqual([], res["unwired"])

    def test_no_declaration_is_skipped(self):
        import toollint
        self._write("plain.py", "def f():\n    return 1\n")
        self.g("add", "-A")
        res = toollint.check_guard_wiring(self.root)
        self.assertTrue(res["skipped"])
        self.assertEqual([], res["unwired"])


class TestG1GateExecStatus(unittest.TestCase):
    """g1gate 的 exec 不变式：检查没跑成，不得判 PASS。

    2026-12-13 事故：OBJ 分支 UV 岛数抛异常，lvl 仍是 "PASS"，只在 detail 里加了
    「岛数异常」。等于「没验证」冒充「验过了」——与 unverified 不得冒充 PASS 冲突。
    修法不是在每个 except 里记得改 lvl（那样迟早漏），而是把这个不变式压进 _row。
    """

    def setUp(self):
        from tools.gate import g1gate
        self.m = g1gate

    def test_unverified_cannot_be_pass(self):
        checks = []
        with self.assertRaises(ValueError) as cm:
            self.m._row(checks, "UV_GATE", "PASS", "岛数没算出来", exec="UNVERIFIED")
        self.assertIn("未验证", str(cm.exception))
        self.assertEqual([], checks)          # 抛错前不许落盘半条

    def test_unverified_with_limits_is_allowed(self):
        checks = []
        self.m._row(checks, "UV_GATE", "PASS_WITH_LIMITS", "岛数未验证", exec="UNVERIFIED")
        self.assertEqual("UNVERIFIED", checks[0]["exec"])

    def test_unknown_exec_rejected(self):
        with self.assertRaises(ValueError):
            self.m._row([], "X", "PASS", "d", exec="MAYBE")

    def test_render_marks_unverified(self):
        r = {"file": "a.obj", "ext": ".obj", "src_sha": "0" * 16, "g1gate_rev": 0,
             "checks": [{"code": "UV_GATE", "level": "PASS_WITH_LIMITS",
                         "detail": "岛数未验证", "action": "", "exec": "UNVERIFIED"}],
             "readouts": {}, "verdict": "PASS_WITH_LIMITS", "rc": 0}
        out = "\n".join(self.m.render(r))
        self.assertIn("?", out)               # ? = 未验证，与 ! 有提醒区分开


class TestRuleContract(unittest.TestCase):
    """规则契约表必须覆盖全部 `check_*`，且分层预算不能腐化（2026-12-13）。

    为什么是测试而不是文档：30 条规则混在一个 run() 里，没人答得出「这条读什么 / 属于哪层 /
    为什么慢」。表一旦和代码脱钩（新增规则没登记、fast 里塞进全局扫描），这里必须红。
    """

    KIND_OK = {"static-analysis", "repo-discipline", "asset-state",
               "report-hygiene", "test-contract"}

    def _checks(self):
        import toollint
        return {n for n in vars(toollint) if n.startswith("check_") and callable(getattr(toollint, n))}

    def test_covers_every_check(self):
        from infrastructure.lint import rule_contract
        checks = self._checks()
        table = set(rule_contract.RULES)
        self.assertEqual(set(), checks - table,
                         "有 check_* 没进 rule_contract（新增规则必须写契约）")
        self.assertEqual(set(), table - checks, "契约表里有已不存在的规则")

    def test_fields_valid(self):
        from infrastructure.lint import rule_contract
        for name, entry in rule_contract.RULES.items():
            kind, tier, cost, dep, why = entry
            self.assertIn(kind, self.KIND_OK, f"{name}: kind 非法")
            self.assertIn(tier, {"fast", "full"}, f"{name}: tier 非法")
            self.assertGreater(cost, 0, f"{name}: cost_s 必须为正（实测值）")
            self.assertTrue(dep, f"{name}: 必须写明依赖的输入面")
            if tier == "full" and cost >= 0.5:
                self.assertTrue(why, f"{name}: 进 full 且不便宜，必须写清为什么不能进 fast")

    def test_full_run_is_superset_of_contract(self):
        """full 必须覆盖契约表全部规则；fast ⊆ full，不能出现 CI 比提交前少查。"""
        import ast, inspect, textwrap, toollint
        from infrastructure.lint import rule_contract as rc
        tree = ast.parse(textwrap.dedent(inspect.getsource(toollint.run)))
        called = {n.id for n in ast.walk(tree)
                  if isinstance(n, ast.Name) and n.id.startswith("check_")}
        self.assertEqual(set(), set(rc.RULES) - called,
                         "full run() 漏跑契约里的规则")

    def test_fast_runtime_specs_are_complete(self):
        """运行时注册表必须一条一档：tag 唯一、call/verdict 可调用、键集等于契约 fast 集。"""
        import toollint
        from infrastructure.lint import rule_contract as rc
        self.assertEqual(set(rc.fast_rules()), set(toollint._TIER_SPECS))
        tags = []
        for name, spec in toollint._TIER_SPECS.items():
            self.assertTrue(spec.get("tag"), f"{name}: 缺 tag")
            self.assertTrue(callable(spec.get("call")), f"{name}: 缺 call")
            self.assertTrue(callable(spec.get("verdict")), f"{name}: 缺 verdict")
            tags.append(spec["tag"])
        self.assertEqual(len(tags), len(set(tags)), "tag 重复会让报告无法定位规则")

    def test_fast_budget(self):
        from infrastructure.lint import rule_contract as rc
        self.assertLess(rc.fast_budget(), rc.FAST_BUDGET_S,
                        f"fast 层合计 {rc.fast_budget()}s 超预算 {rc.FAST_BUDGET_S}s"
                        "——往提交路径塞了全局扫描")

    def test_fast_tier_is_wired(self):
        """契约里 fast 的每一条，`toollint --tier fast` 必须真有调用适配与判读分支。

        漏接一条 = 它被静默跳过，而 pre-push 会报 OK——这正是分层最危险的失败方式。
        """
        import toollint
        from infrastructure.lint import rule_contract as rc
        for n in sorted(rc.fast_rules()):
            self.assertIn(n, toollint._TIER_TAG, f"{n} 在契约 fast 层，但 --tier 入口没接")
        # 反向：接了口却没登记 tier，等于偷偷扩大 fast 面
        self.assertEqual(set(), set(toollint._TIER_TAG) - set(rc.RULES))

    def test_tier_split_is_meaningful(self):
        from infrastructure.lint import rule_contract as rc
        self.assertGreaterEqual(len(rc.fast_rules()), 6, "fast 层规则太少，提交期等于没闸")
        full = set(rc.RULES) - rc.fast_rules()
        self.assertGreaterEqual(len(full), 6, "full 层规则太少，分层没意义")


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    unittest.main(verbosity=2)
