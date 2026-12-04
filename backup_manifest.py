"""backup_manifest.py — 重算 _rigcheck/reports/backup_manifest.sha256（重资产二进制指纹）

清单口径 `.blend/.glb/.fbx/.npz`：既覆盖资源区在库的生成源，也覆盖不进任何 git 的
石山/成品大字节（`docs/740` 分仓后两者都在盘上，指纹仍按同一张清单留底）。

    python _rigcheck/backup_manifest.py

与 001-RIGCHECK.md「备份与校验」pwsh 段同口径（.blend/.glb/.fbx/.npz，跳过 node_modules/legacy，
哈希小写、路径正斜杠）。用 Python 是因为：powershell 5.1 不认 utf8NoBOM（已截断过清单一次），
而从 bash/Git-Bash 调 pwsh 又会吞正则里的反斜杠（2026-11-28 实测）。

入口：main(argv=None) → 0。供 run.py doctor 用 subprocess 调用（R10-F2：此前是「导入即执行」
的模块级代码，`hasattr(module,'main')` 恒 False，doctor 靠 import 副作用跑，补个 __main__ 守卫就会静默空跑）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import sha256_of, SNAPSHOT_BACKUP_DIR  # noqa: E402  （分块读，防大文件爆内存）


def main(argv=None) -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    exts = {".blend", ".glb", ".fbx", ".npz"}
    files = []
    for dp, dns, fns in os.walk(root):
        # 快照夹（docs/148，整夹已退出版本控制）不进清单：它不是交付件，
        # 全量哈希只是 doctor 白烧 ~9s（2026-11-30 实测 350/718 行都在里面）。
        dns[:] = [d for d in dns
                  if d not in ("node_modules", ".git") and d != SNAPSHOT_BACKUP_DIR]
        rel_dp = dp.replace("\\", "/")
        if "/legacy/" in rel_dp + "/" or "/.git/" in rel_dp + "/":
            continue
        for fn in fns:
            if os.path.splitext(fn)[1].lower() in exts:
                files.append(os.path.join(dp, fn))
    # sha256_of 分块读盘 + hashlib（CPython 对 >2KB 的 update 释放 GIL），
    # docs/188 预哈希同款并行口径：实测 489 文件/5.34GB 串行 15.6s → 4 线程 4.6s。
    # 输出与串行逐字节一致：rows 写盘前 rows.sort()，收集顺序无所谓。
    from concurrent.futures import ThreadPoolExecutor
    def _hash(p):
        rel = os.path.relpath(p, root).replace("\\", "/")
        return (rel, sha256_of(p, full=True))
    with ThreadPoolExecutor(max_workers=4) as ex:
        rows = list(ex.map(_hash, files))
    rows.sort()
    out = os.path.join(root, "_rigcheck/reports/backup_manifest.sha256")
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
    return 0


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
