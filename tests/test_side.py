# -*- coding: utf-8 -*-
"""test_side.py — 侧别判定的唯一口径（系统 python 直接跑，不碰 bpy）

抽共享前这条存在**三种算法**：骨名版认 `.L.`/结尾 `.L`，件名版用 `".L" in name` 子串，
绑定版用正则但认不出时默认 "L"。后果是同一份资产在不同脚本里"左件"不是同一批。
"""
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from rigcheck_util import side_of, side_or_x  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

RIGIFY = ["DEF-shin.L.001", "DEF-upper_arm.R", "DEF-thigh.L", "DEF-hand.R.002",
          "ORG-foot.L.001", "foot_fk.L", "thigh_ik.R", "torso", "DEF-spine.006", "spine.005"]
PARTS = ["leg_L_01", "arm_R_03", "hand_L", "hair_long_R_01", "coat_01", "cloth_top_15"]
TRAPS = ["LeftArm", "RightSide", "Spine", "head_01", "shoulderR", "_L", "L_hand"]

CASES = [(n, "L") for n in ("DEF-shin.L.001", "DEF-thigh.L", "foot_fk.L", "leg_L_01", "hand_L")]
CASES += [(n, "R") for n in ("DEF-upper_arm.R", "DEF-hand.R.002", "thigh_ik.R", "arm_R_03",
                             "hair_long_R_01")]
CASES += [(n, None) for n in ("torso", "DEF-spine.006", "spine.005", "coat_01",
                              "LeftArm", "RightSide", "head_01", "shoulderR")]


def no_local_side_copies():
    """除 `part_split`（绑前要 x 兜底）与 `weight_rebind`（默认 "L"）两张薄壳外，
    不许再自己写 `def side_of`——三种算法之差就是这么来的。"""
    # core/side.py 是实现本体；rigcheck_util/part_split/weight_rebind 是薄壳；
    # 三个"名字撞了但语义不同"的（批30 实测，不并）：
    #   peak_band.side_of(x)      几何口径（沿两髋连线投影），参数是 x 不是名字
    #   weight_joint_band_probe   多认"左/右"中文字样，是超集之外的另一类
    #   weight_xside_legs.side_of_e 查已建好的 bone_side 字典，不解析名字
    ALLOW = {"part_split.py", "weight_rebind.py", "rigcheck_util.py", "side.py",
             "tools/weight/peak_band.py", "weight_joint_band_probe.py", "weight_xside_legs.py",
             # TODO(批31)：这两处是**漏判**不是语义不同（批30 实测：foot_cross_repair 漏 101 个、
             # piece_split 漏 803 个名字，全部是"旧体说 C/None、core 说 L/R"，反向冲突 0）。
             # 换成 core 会移动拆分/修复结果，必须各自单批 A/B 后再并，故先留在白名单里。
             "weight_foot_cross_repair.py", "split_piece_split.py"}
    # HERE.rglob 在 846M 的 reports/ 上要 21s（只为了找 .py）；os.walk + 剪枝 6.5s。
    # 剪掉的这几处不会有 `def side_of`：reports/ 是读数产物，archive/ 是已归档，
    # .work/ 与 rigcheck-assets/ 是料不是工具。
    PRUNE = {"reports", ".work", "archive", "upstream", "__pycache__", ".git",
             "node_modules", "shots", "rigcheck-assets", "rigcheck-dist"}
    pat = re.compile(r"def _?side_of\b")
    bad = []
    for root, dirs, files in os.walk(HERE):
        dirs[:] = sorted(d for d in dirs if d not in PRUNE)
        for fn in sorted(files):
            if not fn.endswith(".py") or fn in ALLOW or fn.startswith("test_"):
                continue
            f = Path(root) / fn
            if pat.search(f.read_text(encoding="utf-8", errors="replace")):
                bad.append(str(f.relative_to(HERE)))
    assert not bad, "重写了 side_of：%s（改用 rigcheck_util.side_of）" % bad


def main(argv=None):
    bad = 0
    for name, want in CASES:
        got = side_of(name)
        if got != want:
            bad += 1
            print("FAIL %-22s want=%r got=%r" % (name, want, got))
    # 绑定侧默认值（认不出 → "L"，不是 None）
    for name in ("coat_01", "spine.005"):
        if side_of(name, default="L") != "L":
            bad += 1
            print("FAIL default %s" % name)
    # 绑前口径：名字优先，其次重心 x
    checks = [(("DEF-thigh.R", -0.10), "R"),   # 骨名说右，x 说左 → 以名字为准
              (("DEF-thigh.L", 0.10), "L"),
              (("DEF-spine", -0.02), "L"),
              (("DEF-spine", 0.02), "R"),
              (("coat_01", -0.30), "L")]
    for (name, x), want in checks:
        got = side_or_x(name, x)
        if got != want:
            bad += 1
            print("FAIL x %s x=%.2f want=%r got=%r" % (name, x, want, got))
    try:
        no_local_side_copies()
    except AssertionError as e:
        bad += 1
        print("FAIL %s" % e)
    # 子串陷阱：英文单词里的 L/R 不算侧别
    assert side_of("LeftArm") is None and side_of("shoulderR") is None
    print("%d/%d" % (len(CASES) + len(checks) + 2 - bad, 0) if False else
          "side 判据 %d 项%s" % (len(CASES) + len(checks) + 2,
                                "全过" if not bad else "，坏 %d" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
