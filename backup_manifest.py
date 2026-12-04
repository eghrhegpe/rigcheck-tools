"""backup_manifest.py — 重算 _rigcheck/reports/backup_manifest.sha256（重资产二进制指纹）

清单口径 `.blend/.glb/.fbx/.npz`：既覆盖资源区在库的生成源，也覆盖不进任何 git 的
石山/成品大字节（`docs/740` 分仓后两者都在盘上，指纹仍按同一张清单留底）。

    python _rigcheck/backup_manifest.py            # 重算 + 差集自检（丢件 ⇒ rc=1）
    python _rigcheck/backup_manifest.py --dry-run  # 只报差集，不写盘

**R38-F30 两条改口径**（2026-12-04）：
  · 不收 `upstream/`：那是第三方随仓库带的依赖（docs/735 许可要点），多数无再分发授权，
    哈希它既无备份价值（重下即可）也不该进交付指纹账。实测旧清单 604 行里有 5 行是它
    （DeepSeek_Reset_4K_Lite 的 .blend/.glb、voxel-chibi-character 的 rigged.glb）。
  · 不收 `_rigcheck/reports/`：账仓产物（读数/探针 dump）随时可重算，不是原始字节。
  · 新增**差集自检**：旧清单有、本轮没有的件必须逐条报出来。规则排除不算丢件
    （首次按新口径跑时 upstream/reports 那一批会自然消失），真丢件才 rc=1——
    没有这一步，件静默消失和「清单本来就没有它」长得一模一样。

与 001-RIGCHECK.md「备份与校验」pwsh 段同口径（.blend/.glb/.fbx/.npz，跳过 node_modules/legacy，
哈希小写、路径正斜杠）。用 Python 是因为：powershell 5.1 不认 utf8NoBOM（已截断过清单一次），
而从 bash/Git-Bash 调 pwsh 又会吞正则里的反斜杠（2026-11-28 实测）。

入口：main(argv=None) → 0/1。供 run.py doctor 用 subprocess 调用（R10-F2：此前是「导入即执行」
的模块级代码，`hasattr(module,'main')` 恒 False，doctor 靠 import 副作用跑，补个 __main__ 守卫就会静默空跑）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import sha256_of, SNAPSHOT_BACKUP_DIR  # noqa: E402  （分块读，防大文件爆内存）

EXTS = {".blend", ".glb", ".fbx", ".npz"}
# 整夹不收（R38-F30）：第三方依赖 + 快照夹
EXCLUDE_DIRS = ("node_modules", ".git", "upstream")
# 路径前缀不收：账仓产物。`_rigcheck/reports/` 是现行账仓（REPO_MAP:29）；
# 主仓根的 `reports/` 是六仓分治前的历史残留（REPO_MAP 已不认它，但盘上还有 4.9MB 读数），
# 里面的 glb 同样是派生物（如 reports/gen/fangnai_fbx44.glb = 芳乃 FBX 转换产物）。
EXCLUDE_PREFIXES = ("_rigcheck/reports/", "reports/")


def _excluded_by_rule(rel: str) -> bool:
    """该路径是否因**本脚本的排除规则**而不在清单里（区别于「文件真没了」）。"""
    parts = rel.split("/")
    return ("upstream" in parts or "legacy" in parts
            or ".git" in parts or "node_modules" in parts
            or rel.startswith(EXCLUDE_PREFIXES))


def _read_old(out: str) -> dict:
    old = {}
    if not os.path.isfile(out):
        return old
    with open(out, encoding="utf-8") as f:
        for ln in f:
            h, _, rel = ln.rstrip("\n").partition("  ")
            if rel:
                old[rel] = h
    return old


def _collect(root: str) -> list:
    """扫出该进清单的相对路径（正斜杠）。口径见模块 docstring；不哈希，只列名。"""
    files = []
    for dp, dns, fns in os.walk(root):
        # 快照夹（docs/148，整夹已退出版本控制）不进清单：它不是交付件，
        # 全量哈希只是 doctor 白烧 ~9s（2026-11-30 实测 350/718 行都在里面）。
        dns[:] = [d for d in dns if d not in EXCLUDE_DIRS and d != SNAPSHOT_BACKUP_DIR]
        rel_dp = os.path.relpath(dp, root).replace("\\", "/")
        rel_dp = "" if rel_dp == "." else rel_dp
        if "/legacy/" in f"/{rel_dp}/":
            continue
        # 补尾斜杠再比：否则目录「reports」本身（rel_dp 无尾斜杠）漏过前缀判定
        if f"{rel_dp}/".startswith(EXCLUDE_PREFIXES):
            continue
        for fn in fns:
            if os.path.splitext(fn)[1].lower() in EXTS:
                files.append(f"{rel_dp}/{fn}" if rel_dp else fn)
    return files


def _diff(old: dict, new: dict):
    """(规则排除的消失, 真丢件, 新增)。规则排除不算丢件——见模块 docstring。"""
    gone = sorted(r for r in old if r not in new)
    gone_hard = [r for r in gone if not _excluded_by_rule(r)]
    gone_rule = [r for r in gone if _excluded_by_rule(r)]
    added = sorted(r for r in new if r not in old)
    return gone_rule, gone_hard, added


def main(argv=None, root=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    dry = "--dry-run" in argv
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    files = _collect(root)
    # sha256_of 分块读盘 + hashlib（CPython 对 >2KB 的 update 释放 GIL），
    # docs/188 预哈希同款并行口径：实测 489 文件/5.34GB 串行 15.6s → 4 线程 4.6s。
    # 输出与串行逐字节一致：rows 写盘前 rows.sort()，收集顺序无所谓。
    from concurrent.futures import ThreadPoolExecutor
    def _hash(rel):
        return (rel, sha256_of(os.path.join(root, rel), full=True))
    with ThreadPoolExecutor(max_workers=4) as ex:
        rows = list(ex.map(_hash, files))
    rows.sort()
    out = os.path.join(root, "_rigcheck/reports/backup_manifest.sha256")

    # ── 差集自检（R38-F30）──
    old = _read_old(out)
    new = {rel: h for rel, h in rows}
    gone_rule, gone_hard, added = _diff(old, new)
    print(f"delta = +{len(added)} -{len(gone_rule) + len(gone_hard)}"
          f"（其中规则排除 -{len(gone_rule)}）")
    for r in gone_rule[:8]:
        print(f"  [规则排除] {r}")
    if len(gone_rule) > 8:
        print(f"  [规则排除] …还有 {len(gone_rule) - 8} 条")
    for r in gone_hard:
        print(f"  [丢件] {r}  —— 旧清单有、本轮盘上找不到（删除/移走/被误排除）")

    if dry:
        print("--dry-run：未写盘")
        return 1 if gone_hard else 0

    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        for rel, h in rows:
            f.write(f"{h}  {rel}\n")
    print("count =", len(rows))
    total = sum(os.path.getsize(os.path.join(root, r)) for r, _ in rows)
    print("total = %.2f GB" % (total / 2**30))
    print("koharu rows:")
    for r, _ in rows:
        if "koharu" in r:
            print("  ", r)
    if gone_hard:
        print(f"× {len(gone_hard)} 个件从上轮清单消失——确认是有意删除再用 --dry-run 复核一次；"
              "清单已按本轮盘面重写")
        return 1
    return 0


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
