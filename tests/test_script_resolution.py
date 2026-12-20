# -*- coding: utf-8 -*-
"""脚本解析与侧别口径：分层搬迁后最容易断的两类引用。

背景（2026-12-12 摸排）：族目录化（part/ anim/ uv/ core/ hair/）之后，
全仓还有 4 处自己拼 `os.path.join(HERE, "x.py")` 的调用点，其中 run.py 的
发件权重场一步会直接崩子命令；`part_roles.bone_side` 则自备了一份只认
".L" 结尾的正则，634 个真实骨名里漏 6 个（DEF-hair_long_L_01_01 这类）。
"""
import os
import sys
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
sys.path.insert(0, str(_ROOT))

import registry  # noqa: E402
from core import part_roles  # noqa: E402  （唯一实现已下沉 core；tools/part/part_roles.py 是转发壳）


class FindScript(unittest.TestCase):
    def test_resolves_family_dir(self):
        """搬到族目录的脚本，按旧名字也要找得到。"""
        for name, fam in (("part_sheet.py", "part"), ("part_peek.py", "part"),
                          ("hair_weight_field.py", "hair")):
            p = registry.find_script(_ROOT, name)
            self.assertTrue(p.exists(), f"{name} 没找到")
            self.assertEqual(p.parent.name, fam, f"{name} 落到了 {p}")

    def test_resolves_manifest_layers(self):
        """manifest 声明层里的脚本，按 stem 也要找得到（diagnostics / tools）。"""
        for name, rel in (("bleed_diag.py", "diagnostics/probes/bleed_diag.py"),
                          ("redraw_candidates.py", "tools/viewer/redraw_candidates.py")):
            p = registry.find_script(_ROOT, name)
            self.assertEqual(p, _ROOT / rel)

    def test_root_wins(self):
        """根目录还在的脚本不受影响。"""
        p = registry.find_script(_ROOT, "toollint.py")
        self.assertEqual(p.parent, _ROOT)

    def test_missing_returns_root_path(self):
        """找不到时原样返回根路径，不静默给个 None。"""
        p = registry.find_script(_ROOT, "no_such_script_xyz.py")
        self.assertEqual(p, _ROOT / "no_such_script_xyz.py")
        self.assertFalse(p.exists())


class FamilyDirIntegrity(unittest.TestCase):
    def test_no_family_drops_silently(self):
        """一个不合规文件名会让整个族目录**静默**失格。

        `family_dirs` 的判据是"目录内 py 全以 `<目录名>_` 开头"。加一个
        `hair_shape_probe.py` 进 `head/`（15 个合规文件 + 1 个不合规）→ head/
        整个掉出族列表 → `find_script("head_align_apply.py")` 静默返回根路径 →
        8 处断链 + 若干测试崩，而错误信息只说"文件读不到"。

        本用例抓的就是这种：多数文件带族前缀、但没被评为族目录的，一律报出来。
        """
        skip = {"tests", "core", "probes", "legacy", "archive", "fixtures",
                "baselines", "criteria", "reports", "docs", "data", "templates"}
        fams = {d.name for d in registry.family_dirs(_ROOT)}
        suspects = []
        for d in _ROOT.iterdir():
            if not d.is_dir() or d.name.startswith((".", "_")) or d.name in skip:
                continue
            pys = [q for q in d.glob("*.py") if q.name != "__init__.py"]
            if len(pys) < 3:
                continue
            pref = [q for q in pys if q.stem.startswith(d.name + "_")]
            if len(pref) >= 0.8 * len(pys) and d.name not in fams:
                odd = [q.name for q in pys if q not in pref]
                suspects.append((d.name, len(pys), len(pref), odd[:3]))
        self.assertEqual(suspects, [], (
            "这些目录多数文件带族前缀却没被评为族目录（一个不合规文件名就会静默整体失格）："
            f"{suspects}"))

    def test_family_dir_does_not_shadow_root_module(self):
        """族目录 `X/` 若带 __init__.py 且根目录还有 `X.py`，import X 会拿到包。

        chain/ 遮蔽 2660 行的 chain.py（wprofile 的 CH.resolve 崩）；
        shot/ 遮蔽 745 行的 shot.py（run.py cmd_shots 的 record_hit 静默失效）。
        两者都已改名，这里锁住"以后不许再建同名族"。
        """
        shadow = []
        for d in registry.family_dirs(_ROOT):
            root_py = _ROOT / f"{d}.py"
            if root_py.is_file() and (d / "__init__.py").is_file():
                shadow.append((d, root_py.name))
        self.assertEqual(shadow, [], f"族目录包遮蔽了根级同名模块：{shadow}")

    def test_known_families_present(self):
        """长期存在的族目录必须都在——防止某次改名把它们推出去。

        2026-12-20：glb/part/uv/weight 已按 architecture.json 的 tools 层并入 tools/<组>/，
        不再满足根级「文件全带 <目录名>_ 前缀」的严格族目录判据；两种合法位置都算在。
        """
        fams = {d.name for d in registry.family_dirs(_ROOT)}
        layered = {d.name for d in (_ROOT / "tools").iterdir() if d.is_dir()}
        for name in ("anim", "bone", "glb", "hair", "head", "part", "pose",
                     "seam", "shot", "uv", "weight"):
            self.assertTrue(name in fams or name in layered,
                            f"族目录 {name}/ 掉队了（根级族目录与 tools/{name}/ 均不存在）")


class BoneSide(unittest.TestCase):
    CASES = (
        ("DEF-shin.L", "L"), ("DEF-hand.R", "R"), ("DEF-upper_arm.L.001", "L"),
        ("DEF-hair_long_L_01_01", "L"), ("DEF-hair_long_R_02_01", "R"),
        ("foot_fk.L", "L"), ("leg_R_01", "R"),
    )

    def test_matches_unique_ruler(self):
        """必须与 core/side.py 的唯一口径一致（含下划线中段写法）。"""
        from core.side import side_of_name
        for name, want in self.CASES:
            self.assertEqual(part_roles.bone_side(name), want, name)
            self.assertEqual(side_of_name(name, ""), want, name)

    def test_center_bone_has_no_side(self):
        for name in ("DEF-spine", "DEF-spine.003", "DEF-pelvis", "DEF-breast"):
            self.assertEqual(part_roles.bone_side(name), "", name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
