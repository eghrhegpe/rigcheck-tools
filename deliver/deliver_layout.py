# -*- coding: utf-8 -*-
"""deliver_layout.py — 新交付件的产物目录落点（R39-F5 / docs/738 方案 F / docs/740）

**规约**：成品区 `rigcheck-dist/<资产>/<服装>/绑定工作区（<生成线>）/`。
平铺的 `绑定成品/` 把「服装 × 生成线 × 版本」三维压在一层，只能靠文件名约定区分——
AGENTS 那条「**文件名 ≠ 指针**」硬规矩就是它的症状。

**边界（本轮只算路径，不动存量）**：
- **老件不迁**：既有资产的指针**逐位不变**，不批量改任何既有 `asset.json`
  （`docs/218` §二「存量不迁移、冻结即止损」同向；一次全迁 = 一次改 8 件交付指针）。
- **迁移动机 = 业务需要**：只有该资产要出第二套服装时才迁（多服饰机制本来就要求先读断点矩阵）。
- 本模块**只算路径 + 给命令**，不搬文件、不改指针。
- 资产目录按仓布局解析（成品区优先、资源区兜底），不写死主仓根（`docs/738` §四·补之二）。

用法：
    python _rigcheck\\deliver_layout.py --asset 碧蓝航线-独角兽 --outfit 常服 --line tripo-p2
    python _rigcheck\\deliver_layout.py --asset X --check <blend路径> <glb路径>   # 判是否平铺
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json  # noqa: E402
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent   # 工具仓根（_rigcheck）
ROOT = REPO.parent                              # 资产库根（rigcheck-dist 所在层）

from rigcheck_util import auto_bind_root, default_asset_root, repo_rel  # noqa: E402
from infrastructure.registry import slots  # noqa: E402  （槽位名单一事实源，2026-12-03；别再写第三份「绑定成品」字面量）

WORKDIR_PREFIX = slots.DELIVER[1]      # `绑定工作区（<生成线>）`：新交付目录
# 生成线缺省名：AGENTS 的目录约定里生成源叫「生成源（tripo3d-p2）」等，
# 但**具体线名由人给**——猜线名会造出一堆别名目录（同一族：别造新别名）。
DEFAULT_LINE = "line"


def _dist_root() -> Path:
    """成品区根：按布局推断（`auto_bind_root`），推不出按主仓下 `rigcheck-dist/` 约定。"""
    return auto_bind_root(ROOT) or (ROOT / "rigcheck-dist")


def _asset_candidates():
    """资产目录枚举域：成品区优先、资源区兜底（同名以成品区为准）。"""
    seen = {}
    for root in (_dist_root(), default_asset_root()):
        if not root.is_dir():
            continue
        for d in sorted(root.iterdir()):
            if d.is_dir() and not d.name.startswith((".", "_")):
                seen.setdefault(d.name, d)
    return list(seen.values())


def asset_dir(asset: str) -> Path:
    """按目录名找资产目录（支持子串，唯一命中才行）。"""
    hits = [d for d in _asset_candidates() if asset in d.name]
    if not hits:
        raise SystemExit(f"没找到匹配「{asset}」的资产目录")
    if len(hits) > 1:
        raise SystemExit(f"「{asset}」匹配 {len(hits)} 个：" +
                         "、".join(h.name for h in hits) + "——写全名")
    return hits[0]


def _primary_outfit(asset_root: Path) -> str:
    """从成品区权威台账读主服装名；读不到返回空串（调用方兜底）。"""
    ledger = asset_root / "asset.json"
    if not ledger.exists():
        return ""
    try:
        files = read_json(ledger).get("files") or {}
    except (OSError, ValueError):
        return ""
    return str(files.get("primary_outfit") or "")


def target_dir(asset: str, outfit: str = "", line: str = "") -> Path:
    """新交付件的目标目录：成品区 <资产>/<服装>/绑定工作区（<生成线>）/。

    服装缺省读 `files.primary_outfit`；成品区没台账时用「主服装」占位（要人确认）。
    """
    ad = asset_dir(asset)
    droot = _dist_root()
    root = droot / ad.name
    out = outfit or _primary_outfit(root) or "主服装"
    ln = line or DEFAULT_LINE
    return root / out / f"{WORKDIR_PREFIX}（{ln}）"


def is_flat(p: Path) -> bool:
    """指针文件是否平铺：直接坐在裸 `绑定成品/` 或裸 `绑定工作区/` 里（缺服装/生成线层）。

    只看父目录名、不相对仓根——跨机布局（dist 是兄弟还是子目录）不影响判定。
    """
    return Path(p).parent.name in slots.DELIVER


def check(paths: list) -> int:
    """判给定路径是否平铺；返回 0 = 全不分层，1 = 有平铺。"""
    flat = []
    for s in paths:
        p = Path(s)
        if not p.exists():
            print(f"  ? {s}（不在盘上，跳过）")
            continue
        if is_flat(p):
            flat.append(s)
            print(f"  平铺 {repo_rel(p)}")
        else:
            print(f"  分层 {repo_rel(p)}")
    if flat:
        print(f"\n平铺件：AGENTS「文件名 ≠ 指针」的来源。新规约 = {WORKDIR_PREFIX}（<生成线>）/，"
              "且上面还要有 <服装>/ 层（docs/740）。")
        print("老件不迁（指针逐位不动）；要出第二套服装时再按需搬 + 同步改 asset.json 指针。")
        return 1
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    asset = outfit = line = ""
    paths = []
    i = 0
    while i < len(argv):
        if argv[i] == "--asset":
            asset = argv[i + 1]; i += 2
        elif argv[i] == "--outfit":
            outfit = argv[i + 1]; i += 2
        elif argv[i] == "--line":
            line = argv[i + 1]; i += 2
        elif argv[i] == "--check":
            i += 1
            while i < len(argv) and not argv[i].startswith("--"):
                paths.append(argv[i]); i += 1
        else:
            print(f"未知参数：{argv[i]}")
            return 2
    if paths:
        return check(paths)
    if not asset:
        print("用法：--asset <资产名> [--outfit <服装>] [--line <生成线>] | --check <路径...>")
        return 2
    td = target_dir(asset, outfit, line)
    droot = _dist_root()
    ledger = droot / asset_dir(asset).name / "asset.json"
    print(f"新交付件落点：{repo_rel(td)}/")
    print("  搬件：")
    for kind in ("blend", "glb"):
        print(f"    shutil.copy2(<源 {kind}>, {repo_rel(td)}/<件名>.{kind})")
    print(f"  然后跑：python _rigcheck\\run.py deliver --asset <资产> --blend <新 blend> "
          f"--glb <新 glb> --out {repo_rel(ledger)} --poses")
    print("（deliver 只固化指针、不搬文件——搬不搬由人决定；不搬就别改指针。）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
