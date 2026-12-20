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

**R44-F1 第三条口径**（2026-12-05）：**整区不在 ≠ 丢件**。条目最上层目录在本机根本
不存在时报 `[缺区]`（如公开 clone 没有 `.work/`，旧清单里 260 行 `.work/…` 指纹全在别的
机器上写出），不计丢件、不判 rc；目录在而件没了仍是 `[丢件]` + rc=1。没有这一条，
`doctor` 在公开 clone 上首跑必红一次，并顺手按盘面重写清单——一棵树每体一次检就自己
长出未提交改动（体检自带一次假红，见 `test_doctor_readonly.py`）。

与 001-RIGCHECK.md「备份与校验」pwsh 段同口径（.blend/.glb/.fbx/.npz，跳过 node_modules/legacy，
哈希小写、路径正斜杠）。用 Python 是因为：powershell 5.1 不认 utf8NoBOM（已截断过清单一次），
而从 bash/Git-Bash 调 pwsh 又会吞正则里的反斜杠（2026-11-28 实测）。

入口：main(argv=None) → 0/1。供 run.py doctor 用 subprocess 调用（R10-F2：此前是「导入即执行」
的模块级代码，`hasattr(module,'main')` 恒 False，doctor 靠 import 副作用跑，补个 __main__ 守卫就会静默空跑）。
"""
import os as _path_boot_os, sys as _path_boot_sys  # noqa: E402
_path_boot_sys.path.insert(0, _path_boot_os.path.dirname(_path_boot_os.path.dirname(_path_boot_os.path.dirname(_path_boot_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import os
import sys

_TOOL_ROOT = str(TOOL_REPO_ROOT)
if _TOOL_ROOT not in sys.path:
    sys.path.insert(0, _TOOL_ROOT)
from proc_io import read_json  # noqa: E402
from proc_io import write_json  # noqa: E402
from infrastructure.registry.blender_path import WORKSPACE_RUNTIME_DIR  # noqa: E402
from rigcheck_util import LOGICAL_REPORTS_PREFIX_SLASH, REPORTS_DIRNAME, REPO_ROOT, sha256_of, SNAPSHOT_BACKUP_DIR, tool_repo_root, get_roots  # noqa: E402  （分块读，防大文件爆内存）

EXTS = {".blend", ".glb", ".fbx", ".npz"}
# 整夹不收（R38-F30）：第三方依赖 + 快照夹
EXCLUDE_DIRS = ("node_modules", ".git", "upstream")
# 路径前缀不收：账仓产物。`_rigcheck/reports/` 是现行账仓（REPO_MAP:29）；
# 主仓根的 `reports/` 是六仓分治前的历史残留（REPO_MAP 已不认它，但盘上还有 4.9MB 读数），
# 里面的 glb 同样是派生物（如 reports/gen/fangnai_fbx44.glb = 芳乃 FBX 转换产物）。
# 项目本地便携运行时是可重新下载的依赖；Blender 自带的示例也不是资产。
EXCLUDE_PREFIXES = (LOGICAL_REPORTS_PREFIX_SLASH, REPORTS_DIRNAME + "/", f"{WORKSPACE_RUNTIME_DIR}/")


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
            dns[:] = []
            continue
        for fn in fns:
            if os.path.splitext(fn)[1].lower() in EXTS:
                files.append(f"{rel_dp}/{fn}" if rel_dp else fn)
    return files


def _zone_missing(root: str, rel: str) -> bool:
    """该条目的**最上层目录**在本机根本不存在（整区没有，不是件丢了）。

    `.work/` 是入库前的暂存/石山区（不进任何 git），公开 clone 上天然没有；旧清单里
    它的指纹在别的机器上写出，于是本机一跑就被判成「260 个件丢了」。按件判会把
    「这台机器没有那块工作区」和「那件被删了」混成一张脸——2026-12-05 实测正是这条
    让 `doctor --public` 首跑红、并顺手按盘面重写了整份清单。
    """
    return not os.path.exists(os.path.join(root, rel.split("/", 1)[0]))


def _diff(old: dict, new: dict, root: str = ""):
    """(规则排除的消失, 真丢件, 新增, 缺区)。规则排除与整区不在都不算丢件。"""
    gone = sorted(r for r in old if r not in new)
    gone_hard = [r for r in gone if not _excluded_by_rule(r)]
    gone_rule = [r for r in gone if _excluded_by_rule(r)]
    gone_zone = [r for r in gone_hard if _zone_missing(root, r)]
    gone_hard = [r for r in gone_hard if not _zone_missing(root, r)]
    added = sorted(r for r in new if r not in old)
    return gone_rule, gone_hard, added, gone_zone


def main(argv=None, root=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    dry = "--dry-run" in argv
    root = root or REPO_ROOT
    files = _collect(root)
    # sha256_of 分块读盘 + hashlib（CPython 对 >2KB 的 update 释放 GIL），
    # docs/188 预哈希同款并行口径：实测 489 文件/5.34GB 串行 15.6s → 4 线程 4.6s。
    # 输出与串行逐字节一致：rows 写盘前 rows.sort()，收集顺序无所谓。
    from concurrent.futures import ThreadPoolExecutor
    import time
    # 哈希缓存（2026-12-07）：5.34GB 每次体检全量重算是医生里最贵的一项（4 线程 4.6s）。
    # 已知边界：`cp -p` / `git checkout` 后手工回填 mtime 的文件，size+mtime 都可能没动
    # → 会拿旧 sha。真要按字节核对，加 --write 前先 `touch` 一遍或删 .gate_cache/sha256_cache.json。
    # 键 = (size, mtime_ns)；**racy 保护**：mtime 距今不足 2s 的文件一律重算，
    # 挡住"同一秒内改写、尺寸不变"那类边缘。缓存落在 .gate_cache/（gitignore），不进账。
    # 缓存根要认两种布局：从主仓根跑时是 `<root>/_rigcheck/.gate_cache`，
    # 从工具仓本身（`_rigcheck`）里跑时 root 就是工具仓，再拼一层会得到
    # `_rigcheck/_rigcheck/.gate_cache` —— 实测已留下一个只有 gate 日志的空壳目录。
    _cache_root = str(tool_repo_root(root))
    cdir = os.environ.get("GATE_CACHE_DIR") or os.path.join(_cache_root, ".gate_cache")
    cpath = os.path.join(cdir, "sha256_cache.json")
    cache = {}
    try:
        cache = read_json(cpath)
    except (OSError, ValueError):
        cache = {}
    now = time.time()

    def _hash(rel):
        full = os.path.join(root, rel)
        try:
            st = os.stat(full)
        except OSError:
            return (rel, sha256_of(full, full=True))
        ent = cache.get(rel)
        if (ent and ent[0] == st.st_size and ent[1] == st.st_mtime_ns
                and now - st.st_mtime > 2.0):
            return (rel, ent[2])
        return (rel, sha256_of(full, full=True))

    with ThreadPoolExecutor(max_workers=4) as ex:
        rows = list(ex.map(_hash, files))

    try:
        fresh = {}
        for rel, h in rows:
            st = os.stat(os.path.join(root, rel))
            fresh[rel] = [st.st_size, st.st_mtime_ns, h]
        os.makedirs(cdir, exist_ok=True)
        write_json(cpath, fresh)
    except OSError:
        pass
    rows.sort()
    out = str(get_roots(tool_root=tool_repo_root(root)).reports_root / "backup_manifest.sha256")

    # ── 差集自检（R38-F30）──
    old = _read_old(out)
    new = {rel: h for rel, h in rows}
    gone_rule, gone_hard, added, gone_zone = _diff(old, new, root)
    print(f"delta = +{len(added)} -{len(gone_rule) + len(gone_hard) + len(gone_zone)}"
          f"（其中规则排除 -{len(gone_rule)} / 本机缺区 -{len(gone_zone)}）")
    for r in gone_rule[:8]:
        print(f"  [规则排除] {r}")
    if len(gone_rule) > 8:
        print(f"  [规则排除] …还有 {len(gone_rule) - 8} 条")
    zones = sorted({r.split("/", 1)[0] for r in gone_zone})
    for z in zones:
        n = sum(1 for r in gone_zone if r.split("/", 1)[0] == z)
        print(f"  [缺区] {z}/（本机没有这一区，{n} 条指纹不计丢件；重算即按本机盘面收敛）")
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
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
