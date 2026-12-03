# -*- coding: utf-8 -*-
"""deliver_layout.py — 新交付件的产物目录落点（R39-F5 / docs/738 方案 F）

**规约**：`绑定成品/<服装>/<生成线>/`。
平铺的 `绑定成品/` 把「服装 × 生成线 × 版本」三维压在一层，只能靠文件名约定区分——
AGENTS 那条「**文件名 ≠ 指针**」硬规矩就是它的症状。

**边界（本轮只立规约，不动存量）**：
- **老件不迁**：8 件既有资产的指针**逐位不变**，不批量改任何既有 `asset.json`
  （`docs/218` §二「存量不迁移、冻结即止损」同向；一次全迁 = 一次改 8 件交付指针）。
- **迁移动机 = 业务需要**：只有该资产要出第二套服装时才迁（多服饰机制本来就要求先读断点矩阵）。
- 本模块**只算路径 + 给命令**，不搬文件、不改指针。

用法：
    python _rigcheck\\deliver_layout.py --asset 碧蓝航线-独角兽 --outfit 常服 --line tripo-p2
    python _rigcheck\\deliver_layout.py --asset X --check <blend路径> <glb路径>   # 判是否平铺
"""
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from rigcheck_util import repo_rel  # noqa: E402
import slots  # noqa: E402  （槽位名单一事实源，2026-12-03；别再写第三份「绑定成品」字面量）

BIND_DIR = slots.DELIVER_CANON
# 生成线缺省名：AGENTS 的目录约定里生成源叫「生成源（tripo3d-p2）」等，
# 但**具体线名由人给**——猜线名会造出一堆别名目录（同一族：别造新别名）。
DEFAULT_LINE = "line"


def asset_dir(asset: str) -> Path:
    """按目录名找资产目录（支持子串，唯一命中才行）。"""
    hits = [d for d in ROOT.iterdir()
            if d.is_dir() and not d.name.startswith((".", "_")) and asset in d.name]
    if not hits:
        raise SystemExit(f"没找到匹配「{asset}」的资产目录")
    if len(hits) > 1:
        raise SystemExit(f"「{asset}」匹配 {len(hits)} 个：" +
                         "、".join(h.name for h in hits) + "——写全名")
    return hits[0]


def target_dir(asset: str, outfit: str = "", line: str = "") -> Path:
    """新交付件的目标目录：<资产>/绑定成品/<服装>/<生成线>/。

    服装缺省用「主服装」——顶层指针那一套就是主服装（`files.primary_outfit`）。
    """
    ad = asset_dir(asset)
    out = outfit or "主服装"
    ln = line or DEFAULT_LINE
    return ad / BIND_DIR / out / ln


def is_flat(p: Path) -> bool:
    """指针文件是否直接坐在某个 绑定成品/ 里（= 平铺）。"""
    try:
        rel = p.resolve().relative_to(ROOT)
    except ValueError:
        return False
    parts = rel.parts
    return BIND_DIR in parts and parts.index(BIND_DIR) == len(parts) - 2


def check(paths: list) -> int:
    """判给定路径是否平铺；返回 0 = 全不��铺，1 = 有平铺。"""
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
        print("\n平铺件：AGENTS「文件名 ≠ 指针」的来源。新规约 = 绑定成品/<服装>/<生成线>/。")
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
    print(f"新交付件落点：{repo_rel(td)}/")
    print("  搬件：")
    for kind in ("blend", "glb"):
        print(f"    shutil.copy2(<源 {kind}>, {repo_rel(td)}/<件名>.{kind})")
    print("  然后跑：python _rigcheck\\run.py deliver --asset <资产> --blend <新 blend> "
          "--glb <新 glb> --out <资产>\\asset.json --poses")
    print("（deliver 只固化指针、不搬文件——搬不搬由人决定；不搬就别改指针。）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
