# AI生成
"""toollint.py — 工具仓静态规则闸门（索引覆盖 / 单一来源旁路 / 薄壳副本 / 入口约定 / docs引用的.work）

八条规则（1–5 源自 2026-11-29 锐评 R9-F4/F7/F9，6–8 见 `143`/`146`/R15/`147` §五）：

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

6. **stdio 编码兜底**（`143`/`146`）：纯 Python 直跑件打印 `✓⚠→` 必须有 `ensure_utf8_stdio()`。
7. **编排台账一致**（R15-F1/F4/F8）：`rigcheck_tools.TOOLS` 是 run.py 脚本名的唯一来源；
   台账文件必须在盘上、entry 必须是真实子命令（硬检），盘上既不在台账又无人引用的脚本列为孤儿候选（告警）。
8. **存盘件的姿态清理模式**（`147` §五 B10）：同文件里既有 `save_as_mainfile`/`save_mainfile`
   又调 `clear_pose` 而未显式 `keep_mode=True` → 硬失败。实测 8 件交付 .blend 有 7 件全骨架是
   QUATERNION 骨（四元数通道 136~320 条、euler 通道 0 条），默认值改模式再存盘 = 把活键改成死的。
9. **UV 阈值镜像**（`docs/195`）：`defect_viewer/js/configs.js` 的 UV_BLUR/AMPLE/OVER 三个显示镜像
   必须逐值等于 `rigcheck_util`。热区与岛分色图曾各用一套阈值（相对中位数 vs 绝对），同一座岛在
   同页被判成相反结论；改成绝对后前端仍有镜像，只改一边就是复发口子。

退出码：索引缺失或 Blender 旁路或台账不一致或存盘件踩默认或 UV 镜像漂移 → 1；其余只告警。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from rigcheck_util import SNAPSHOT_BACKUP_DIR  # 快照夹（docs/148）单一来源，勿手写中文全名

# `Blender */blender.exe` / `Blender 5.2\blender.exe` 都算路径硬编码。
RE_BLENDER_PATH = re.compile(r"Blender[^\"'\n]{0,20}blender\.exe")
SHIM_MARK = "runpy.run_path"
SKIP_DIRS = {".git", "upstream", "node_modules", "__pycache__", "legacy", "papers", "reference", "vendor"}
SKIP_DIRS.add(SNAPSHOT_BACKUP_DIR)   # 快照夹整夹退出版本控制，.work 影子副本扫描别把它当第二份（149）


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
        if stem.startswith("_") or stem.startswith("."):
            # 点开头同样是临时件（本仓约定 `_rigcheck/.x.py` 放一次性补丁脚本）：
            # 它们 glob `*.py` 命中却不该进工具索引——按「临时」报出来，而不是把工具计数顶高。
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


# ------------------------------------------------------------------ 规则 7
def check_tools_registry(root: Path, here: Path):
    """run.py 编排台账（rigcheck_tools.TOOLS）三方一致（R15-F1/F4/F8 落地，2026-11-30）。

    ① 硬检：TOOLS 里每个 file 在盘上存在；每个 entry 是 run.py 真实子命令。
       —— 脚本改名只改 TOOLS 即可，漏改由这里兜底（不再靠全局搜替换）。
    ② 告警：盘上 `_rigcheck/*.py` 里既不在 TOOLS、也未被任何其它 `_rigcheck` 脚本
       import/字符串引用的，列为「孤儿候选」——典型如 anim_probe_glb（纯孤儿副本）。
    只告警不阻断：大量一次性试验/独立入口本就无需进编排表，硬红会把 toollint 变噪音。
    """
    res = {"missing": [], "bad_entry": [], "unreferenced": 0, "dup_candidates": [],
           "n_tools": 0, "n_scripts": 0, "error": ""}
    try:
        import rigcheck_tools
    except Exception as e:  # noqa: BLE001
        res["error"] = f"无法 import rigcheck_tools：{e}"
        return res
    tools = rigcheck_tools.TOOLS
    res["n_tools"] = len(tools)

    for name, m in tools.items():
        if not (here / m["file"]).is_file():
            res["missing"].append(f"{name} → {m['file']}")

    run_py = here / "run.py"
    subcmds = set()
    if run_py.is_file():
        subcmds = set(re.findall(r'add_parser\(\s*"([A-Za-z0-9_]+)"',
                                 run_py.read_text(encoding="utf-8", errors="replace")))
    for name, m in tools.items():
        e = m.get("entry")
        if e and e not in subcmds:
            res["bad_entry"].append(f"{name} → {e}")

    scripts = _scripts(here)
    res["n_scripts"] = len(scripts)
    tool_stems = {m["file"][:-3] for m in tools.values()}
    # 每个文件「提到」哪些脚本 stem（import / "x.py" 字面量）
    refs = {}
    for p in here.glob("*.py"):
        if p.name == "__init__.py":
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        mentioned = set(re.findall(r"^\s*(?:from|import)\s+([A-Za-z0-9_]+)", t, re.M))
        mentioned |= set(re.findall(r'["\']([A-Za-z0-9_]+)\.py["\']', t))
        refs[p.stem] = mentioned
    orphans_all = []
    for stem in scripts:
        if stem in tool_stems or stem == "rigcheck_tools":
            continue
        referenced_elsewhere = any(stem in ms for src, ms in refs.items() if src != stem)
        if not referenced_elsewhere:
            orphans_all.append(stem)
    res["unreferenced"] = len(orphans_all)
    # 只把「名字套着另一个脚本」的列出来——真正值得人看的重复/包装器气味（如 anim_probe_glb ⊃ anim_probe）。
    # R17-F2：双向前缀——基名在前的变体（xyz_probe 包装 probe）同样算候选，别只认「基名+后缀」一种命名。
    stems = set(scripts)
    for stem in orphans_all:
        for other in stems:
            if other != stem and len(other) >= 4 and (stem.startswith(other) or other.startswith(stem)):
                res["dup_candidates"].append(f"{stem}（疑似 {other} 的变体/副本）")
                break
    return res


# ------------------------------------------------------------------ 规则 8
SAVE_KEYS = ("save_as_mainfile", "save_mainfile")


def check_pose_mode_on_save(here: Path):
    """会把 .blend 存回去的脚本，调 `clear_pose` 必须显式 `keep_mode=True`（147 §五 B10）。

    实测成因（2026-12-01，不是推演）：8 件交付 .blend 里 **7 件全骨架 pose 骨是 QUATERNION**
    （501/501、410/410；丛雨 500 XYZ + 1 QUATERNION），四元数动画通道 136~320 条、
    `rotation_euler` 通道 **0 条**。`riglib.clear_pose()` 默认强设 XYZ 是给「手写 euler
    合成姿态」的探针用的——探针不存盘所以没错，但同一脚本一存盘，那些 quaternion 通道当场死，
    正是 `fix_anim_modes.py` 记录的案发路径。
    """
    import ast

    hits = []
    for p in sorted(here.glob("*.py")):
        if p.name in ("toollint.py", "riglib.py"):
            continue
        src = p.read_text(encoding="utf-8", errors="replace")
        if not any(k in src for k in SAVE_KEYS):
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", None)
            if name != "clear_pose":
                continue
            km = next((k for k in node.keywords if k.arg == "keep_mode"), None)
            keeps = km is not None and isinstance(km.value, ast.Constant) and km.value.value is True
            if not keeps:
                hits.append((p.name, node.lineno,
                             (ast.get_source_segment(src, node) or "clear_pose(...)")[:70]))
    return hits


def check_uv_threshold_mirror(here: Path):
    """9. UV 阈值镜像（docs/195）：configs.js 的三个显示常量必须等于 rigcheck_util 的判据值。

    判据单源是 rigcheck_util；前端那份是**显示镜像**（页面不引 Python，只能镜像）。
    没有这道闸时两边各改各的，页面就会用一套阈值给读数上色、探针用另一套——195 修过一次
    「热区按相对中位数、分色图按绝对值」的对撞，别让它以「镜像漂移」的形式复发。
    """
    import rigcheck_util as ru
    js = here / "defect_viewer" / "js" / "configs.js"
    if not js.is_file():
        return None                      # 单独 checkout 工具仓时没有 viewer
    src = js.read_text(encoding="utf-8", errors="replace")
    want = (("UV_BLUR_PX_PER_M", ru.UV_BLUR_PX_PER_M),
            ("UV_AMPLE_PX_PER_M", ru.UV_AMPLE_PX_PER_M),
            ("UV_OVER_PX_PER_M", ru.UV_OVER_PX_PER_M))
    bad = []
    for name, v in want:
        m = re.search(rf"export const {name}\s*=\s*(\d+)\s*;", src)
        if not m:
            bad.append((name, "缺声明", v))
        elif int(m.group(1)) != v:
            bad.append((name, int(m.group(1)), v))
    return bad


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
            print("· 临时脚本 " + str(len(temps)) + " 个（_tmp_* 与 . 开头的一次性补丁件，请清理或改名）：" + " ".join(temps))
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

    tres = check_tools_registry(root, here)
    if tres["error"]:
        rc = 1
        print("× " + tres["error"])
    else:
        if tres["missing"]:
            rc = 1
            print(f"× 台账里的脚本不在盘上 {len(tres['missing'])} 个（rigcheck_tools.TOOLS 与实际文件不符）：")
            for s in tres["missing"]:
                print("   - " + s)
        if tres["bad_entry"]:
            rc = 1
            print(f"× 台账 entry 不是真实 run.py 子命令 {len(tres['bad_entry'])} 个：")
            for s in tres["bad_entry"]:
                print("   - " + s)
        if tres["dup_candidates"]:
            print(f"· 未收编且疑似重复的脚本 {len(tres['dup_candidates'])} 个"
                  "（只告警；R15-F4——两套实现干同一件事，收编/合并/确认留档）：")
            for s in tres["dup_candidates"]:
                print("   - " + s)
        print(f"toollint/tools-registry：台账 {tres['n_tools']} / 盘上 {tres['n_scripts']} / "
              f"缺文件 {len(tres['missing'])} / 坏entry {len(tres['bad_entry'])} / "
              f"未收编 {tres['unreferenced']}（疑似重复 {len(tres['dup_candidates'])}）")

    pose_hits = check_pose_mode_on_save(here)
    if pose_hits:
        rc = 1
        print(f"× 存盘脚本调 clear_pose 未显式 keep_mode=True {len(pose_hits)} 处"
              "（默认把 QUATERNION 骨改成欧拉，四元数键当场死，见 147 §五 B10）：")
        for f, no, code in pose_hits:
            print(f"   - {f}:{no}  {code}")
    print(f"toollint/pose-mode：存盘件踩默认 {len(pose_hits)}")

    mirror = check_uv_threshold_mirror(here)
    if mirror:
        rc = 1
        print(f"× UV 阈值镜像与 rigcheck_util 不一致 {len(mirror)} 处（docs/195；改判据必须两边一起改）：")
        for name, got, want in mirror:
            print(f"   - configs.js {name} = {got}，rigcheck_util = {want}")
        print(f"toollint/uv-mirror：漂移 {len(mirror)}")
    elif mirror is not None:
        print("toollint/uv-mirror：3 个镜像值一致")
    return rc


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    # 可独立跑：python _rigcheck/toollint.py（不依赖 run.py 子命令注册）
    import sys

    _here = Path(__file__).resolve().parent
    sys.exit(run(_here.parent, _here))