"""批量校验同批 tripo 资产 joints.json 的左右对称性（只查不改）。

判据：每个 left_*/right_* 关节对，x镜像和(L.x+R.x)应≈0，z差(R.z-L.z)应≈0。
超标对 = ARP 关节定位可疑（侧偏特征挡深度检测）。

判据与修复一体版 fix_joints_sym.py 共用（PAIRS/阈值/check 单点，R14-F6）：
本件保留「多资产批量遍历 + 仓库根自动定位」的入口职责，docs/103 的批量用法不变。

**扫盘而不是点名**（docs/1016，P2）：原来这里写死 5 条
`千恋万花-丛雨/.work/tripo_redo/joints.json`。坏处不是难看——新资产进来、或某件换了
`.work` 子目录，这份名单不会跟着长，于是**它永远不被查**，而输出看起来完全正常
（这是最坏的「静默漏检」形态：绿着，但少看了一件）。现在改为在资产目录下 glob
`.work/*/joints.json`：新的读数一落盘就自动进检查，名单里原来的 5 条一条不丢。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import json
import os
import sys
from pathlib import Path

HERE = str(TOOL_REPO_ROOT)
from tools.rig.rig_fix_joints_sym import check  # noqa: E402  （判据唯一实现，含 PAIRS/X_TOL/Z_TOL）
from rigcheck_util import ensure_utf8_stdio as _u8, asset_dir_candidates, read_json, REPO_ROOT  # noqa: E402
_u8()   # 本文件无 __main__ 入口（模块级直跑），编码兜底放这里；docs/143 修复 #6


def candidates(root):
    """扫盘：资产目录下 `.work/<任意子目录>/joints.json`，跨根去重后按路径排序。

    跨根是必须的（docs/714 账本搬家）：资产目录可能住主仓、`rigcheck-assets` 或
    `rigcheck-dist`，`asset_dir_candidates` 负责把这几头都列出来。
    """
    root = Path(root)
    out, seen = [], set()
    for base in asset_dir_candidates(root):
        for p in sorted(base.glob("*/.work/*/joints.json")):
            k = str(p.resolve())
            if k in seen:
                continue
            seen.add(k)
            out.append(p)
    return sorted(out)


def orphans(root):
    """有 `.work/` 却没有任何 joints.json 的资产目录名（「没扫到」≠「都对称」）。"""
    root = Path(root)
    out, seen = [], set()
    for base in asset_dir_candidates(root):
        for d in sorted(base.glob("*/.work")):
            asset = d.parent
            if not asset.is_dir() or str(asset.resolve()) in seen:
                continue
            if asset.name.startswith("_") or asset.name.startswith("."):
                continue      # 工具仓自己的 .work / 隐藏目录不是资产
            seen.add(str(asset.resolve()))
            if not list(d.glob("*/joints.json")):
                out.append(asset.name)
    return sorted(out)


def main(root=None):
    root = Path(root) if root else REPO_ROOT   # 资产库根由 paths_hash 解析
    paths = candidates(root)
    for p in paths:
        asset = p.parent.parent.parent.name      # <asset>/.work/<sub>/joints.json
        j = read_json(p)["joints"]
        print("===", asset, "===")
        bad = check(j)
        print("  →", ("★%d 对可疑，需修" % bad) if bad else "全部对称 PASS")
        print()
    skip = orphans(root)
    for name in skip:
        print("SKIP", name, "（有 .work 但无 joints.json——这一腿没跑过，不是对称）")
    print(f"扫到 {len(paths)} 份 joints.json / 跳过 {len(skip)} 件无此读数")
    return 0


if __name__ == "__main__":
    main()
