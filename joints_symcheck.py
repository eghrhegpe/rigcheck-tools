"""批量校验同批 tripo 资产 joints.json 的左右对称性（只查不改）。
判据：每个 left_*/right_* 关节对，x镜像和(L.x+R.x)应≈0，z差(R.z-L.z)应≈0。
超标对 = ARP 关节定位可疑（侧偏特征挡深度检测）。

判据与修复一体版 fix_joints_sym.py 共用（PAIRS/阈值/check 单点，R14-F6）：
本件保留「多资产批量遍历 + 仓库根自动定位」的入口职责，docs/103 的批量用法不变。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from fix_joints_sym import check  # noqa: E402  （判据唯一实现，含 PAIRS/X_TOL/Z_TOL）
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # 本文件无 __main__ 入口（模块级直跑），编码兜底放这里；docs/143 修复 #6

CANDIDATES = [
    "千恋万花-丛雨/.work/tripo_redo/joints.json",
    "千恋万花-常陆茉子/.work/tripo_redo/joints.json",
    "千恋万花-常陆茉子/.work/smart/joints.json",
    "千恋万花-鞍马小春/.work/tripo_redo/joints.json",
    "千恋万花-马庭芦花/.work/tripo_redo/joints.json",
]

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # _rigcheck 的上一级 = 资产库根
for rel in CANDIDATES:
    path = os.path.join(ROOT, rel)
    asset = rel.split("/")[0]
    if not os.path.exists(path):
        print("MISS", asset, rel)
        continue
    j = json.load(open(path, encoding="utf-8"))["joints"]
    print("===", asset, "===")
    bad = check(j)
    print("  →", ("★%d 对可疑，需修" % bad) if bad else "全部对称 PASS")
    print()
