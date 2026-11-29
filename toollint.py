# AI生成
"""toollint.py — 工具仓静态规则闸门（索引覆盖 / 单一来源旁路 / 薄壳副本 / 入口约定 / docs引用的.work）

五条规则（2026-11-29 锐评 R9-F4/F7/F9 落地）：

1. **索引覆盖**（原 run.py cmd_toollint 迁入）：`_rigcheck/*.py` 是否都在 `docs/016-*.md` 挂过一行。
   人肉维护的索引一旦过期，新工具就等于不存在。
2. **Blender 路径旁路**（R9-F4）：除 `blender_path.py`（与规则定义自身）外，任何脚本硬编码/glob
   Blender 安装路径即失败。原文注释称 blender_path 是「唯一实现」，但实测四处绕开——
   声明型单一来源没有机器强制就会分叉。
3. **薄壳副本**（R9-F7）：资产 `.work/` 下与 `_rigcheck/*.py` **同名**、却**不是薄壳**
   （不含 `runpy.run_path`）的脚本，报为警告。首次施行只告警不阻断——250 个存量副本
   一次转红会把 toollint 变成噪音；收敛到低水位后再升级为硬失败。
4. **入口约定**（R9-F9 收尾）：`def main():` 裸摸 `sys.argv` 的探针无法脱离 Blender 进程测试。
   约定 `def main(argv=None)`，guard 里只做 `--` 切段。存量 12 个只告警——Blender 下
   sys.argv 语义特殊，批量改入口是集体风险，只挡增量。
5. **docs 引用的 .work 脚本**（接 R7-F22）：`docs/*.md` 把 `.work/*.py` 引为工具/公共方法时，
   该脚本按「存在即有主」核对——任何资产目录下都找不到的引用即告警（文档引用死路径）；
   找得到的列出（影子实现的检索入口）。只告警不阻断。

退出码：索引缺失或 Blender 旁路 → 1；其余只告警。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

# `Blender */blender.exe` / `Blender 5.2\blender.exe` 都算路径硬编码。
RE_BLENDER_PATH = re.compile(r"Blender[^\"'\n]{0,20}blender\.exe")
SHIM_MARK = "runpy.run_path"
SKIP_DIRS = {".git", "upstream", "node_modules", "__pycache__", "legacy", "papers", "reference", "vendor"}


def _scripts(here: Path):
    return sorted(p.stem for p in here.glob("*.py") if p.name != "__init__.py")


# ------------------------------------------------------------------ 规则 1
def check_index(root: Path, here: Path):
    docs_dir = root / "docs"
    doc = next(iter(sorted(docs_dir.glob("016-*.md"))), None) if docs_dir.is_dir() else None
    if doc is None:
        return None, [], [], []   # 工具仓单独 checkout，属正常
    text = doc.read_text(encoding="utf-8", errors="replace")
    scripts = _scripts(here)
    missing, temps = [], []
    for stem in scripts:
        if stem.startswith("_"):
            temps.append(stem)
        elif not re.search(rf"(?<![A-Za-z0-9_]){re.escape(stem)}(?![A-Za-z0-9_])", text):
            missing.append(stem)
    return doc.name, scripts, missing, temps


# ------------------------------------------------------------------ 规则 2
def check_blender_bypass(here: Path):
    hits = []
    for p in sorted(here.glob("*.py")):
        if p.name in ("blender_path.py", "toollint.py"):
            continue
        for no, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            if RE_BLENDER_PATH.search(line):
                hits.append((p.name, no, line.strip()[:100]))
    return hits


# ------------------------------------------------------------------ 规则 3
def check_shim_copies(root: Path, here: Path):
    shared = set(_scripts(here))
    hits = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        if os.path.basename(dirpath) != ".work":
            continue
        for f in filenames:
            if not f.endswith(".py") or f == "__init__.py":
                continue
            stem = f[:-3]
            if stem not in shared:
                continue
            p = os.path.join(dirpath, f)
            try:
                txt = open(p, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            if SHIM_MARK not in txt:
                hits.append(os.path.relpath(p, root))
    return hits


# ------------------------------------------------------------------ 规则 4
def check_entry_convention(here: Path):
    """`def main():` 且紧后函数体（2KB 窗口）内摸 sys.argv → 无法脱离进程测试。"""
    hits = []
    for p in sorted(here.glob("*.py")):
        if p.name == "toollint.py":
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^def main\(\):\s*$", t, re.M)
        if m and re.search(r"sys\.argv", t[m.end():m.end() + 2000]):
            hits.append(p.name)
    return hits


# ------------------------------------------------------------------ 规则 5
def check_docs_work_refs(root: Path):
    """docs/*.md 引用的 `.work/....py`：全树找不到实体的引用 = 文档死路径。"""
    text = ""
    docs_dir = root / "docs"
    if not docs_dir.is_dir():
        return []
    for f in docs_dir.glob("*.md"):
        text += f.read_text(encoding="utf-8", errors="replace")
    refs = sorted(set(re.findall(r"\.work/[\w\-./]+\.py", text)))
    stale = []
    for ref in refs:
        # 引用形如 <资产>/.work/....；逐资产目录试拼一遍
        found = any((root / a / ref).exists() for a in os.listdir(root) if (root / a / ".work").is_dir())
        if not found:
            stale.append(ref)
    return stale


# ------------------------------------------------------------------ 规则 6
NONGBK = "✓⚠→❌✅✗"
BPY_RE = re.compile(r"^\s*(import .*\bbpy\b|from mathutils)", re.M)


def check_stdio_guard(here: Path):
    """纯 Python 直跑件（有 `__main__` 入口）打印 GBK 之外的符号 → 必须兜底 stdout 编码。

    成因（docs/143 修复 #6、docs/146 §四-2）：`python _rigcheck\\x.py | tail` 时子进程 stdout
    按 locale（本机实测 cp936，且 `python -I` 会连脚本目录一并摘掉，别指望环境变量）编码，
    `✓/⚠/→` 不在 GBK 里 → UnicodeEncodeError 直接把工具打断。
    Blender 侧脚本（import bpy）不在名单里：它们的输出走 Blender 自己的 stdio。"""
    hits = []
    for p in sorted(here.glob("*.py")):
        if p.name == "toollint.py":
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        if '__main__' not in t or not any(c in t for c in NONGBK):
            continue
        if BPY_RE.search(t):
            continue
        if "ensure_utf8_stdio" in t or "reconfigure(" in t:
            continue
        hits.append(p.name)
    return hits


def run(root: Path, here: Path) -> int:
    rc = 0

    doc_name, scripts, missing, temps = check_index(root, here)
    if doc_name is None:
        print("[SKIP] 找不到 docs/016-*.md（工具仓库单独 checkout 时属正常）")
    else:
        if missing:
            rc = 1
            print(f"× 未挂进 {doc_name} 的工具 {len(missing)} 个：")
            for s in missing:
                print("   - " + s)
        if temps:
            print("· 临时脚本 " + str(len(temps)) + " 个（_tmp_*，请清理或改名）：" + " ".join(temps))
        print(f"toollint/index：{len(scripts)} 个脚本 / 未挂 {len(missing)} / 临时 {len(temps)}")

    bypass = check_blender_bypass(here)
    if bypass:
        rc = 1
        print(f"× Blender 路径旁路 {len(bypass)} 处（唯一实现是 blender_path.py，R9-F4）：")
        for f, no, line in bypass:
            print(f"   - {f}:{no}  {line}")
    print(f"toollint/blender-path：旁路 {len(bypass)}")

    shims = check_shim_copies(root, here)
    if shims:
        print(f"· .work 同名副本非薄壳 {len(shims)} 个（只告警，R9-F7）：")
        for s in shims[:20]:
            print("   - " + s)
        if len(shims) > 20:
            print(f"   …… 其余 {len(shims) - 20} 个略")
    print(f"toollint/shim-copies：{len(shims)}")

    entries = check_entry_convention(here)
    if entries:
        print(f"· `def main():` 裸摸 sys.argv {len(entries)} 个（只告警；新脚本请用 def main(argv=None)，R9-F9）：")
        for s in entries:
            print("   - " + s)
    print(f"toollint/entry-conv：{len(entries)}")

    stale = check_docs_work_refs(root)
    if stale:
        print(f"· docs 引用的 .work 脚本找不到实体 {len(stale)} 条（只告警，接 R7-F22）：")
        for s in stale[:20]:
            print("   - " + s)
        if len(stale) > 20:
            print(f"   …… 其余 {len(stale) - 20} 条略")
    print(f"toollint/docs-work-refs：{len(stale)}")

    unguarded = check_stdio_guard(here)
    if unguarded:
        rc = 1
        print(f"× 直跑件打印 ✓⚠→ 却没有 stdio 编码兜底 {len(unguarded)} 个"
              "（入口加 rigcheck_util.ensure_utf8_stdio()，见 docs/143 修复 #6）：")
        for s in unguarded[:20]:
            print("   - " + s)
        if len(unguarded) > 20:
            print(f"   …… 其余 {len(unguarded) - 20} 个略")
    print(f"toollint/stdio-guard：缺兜底 {len(unguarded)}")
    return rc


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    # 可独立跑：python _rigcheck/toollint.py（不依赖 run.py 子命令注册）
    import sys

    _here = Path(__file__).resolve().parent
    sys.exit(run(_here.parent, _here))