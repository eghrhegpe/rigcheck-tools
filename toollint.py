# AI生成
"""toollint.py — 工具仓静态规则闸门（索引覆盖 / 单一来源旁路 / 薄壳副本 / 入口约定 / docs引用的.work）

十一条规则（1–5 源自 2026-11-29 锐评 R9-F4/F7/F9，6–8 见 `143`/`146`/R15/`147` §五，
9–11 见 `195`/`707` 与 2026-12-01 `--ref-view` 事故）：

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
10. **可疑件判据镜像**（`docs/707`）：`configs.js` 的 `FLAG_SPEC` 与 `rigcheck_util.FLAG_SPEC`
   逐字段相等（code/name/tokens/action/rank，且顺序一致）。
11. **manifest refs 入口保全**（2026-12-01）：`manifest.py --ref-view/--ref-art` 只许改 `refs`；
   实测单跑一次就把 `bind: ok→-`、`files.blend/glb` 指针清 null、`geometry/rig/checks` 整段洗掉。
   本闸在临时 fixture 上真跑该入口，逐键比对非 refs 段；同时要求「裸重建」与「refs 混重建参数」都拒绝。

退出码：索引缺失或 Blender 旁路或台账不一致或存盘件踩默认或 UV 镜像漂移或判据镜像漂移
或 manifest refs 入口洗交付段 → 1；其余只告警。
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


VIEWER_CONTRACT = Path("defect_viewer") / "js" / "readout_contract.js"


def render_viewer_contract() -> str:
    """把 rigcheck_util 的判据值渲染成前端 ES module。

    2026-12-01 收敛：此前 configs.js 手抄一份 UV 阈值 + FLAG_SPEC，靠两条 mirror lint 比对；
    现在只保留生成件，configs.js 从它 import，显示色留在 configs.js 的 FLAG_STYLE（按 code 合并）。
    真源仍只有 rigcheck_util 一处；改判据后跑 `python _rigcheck/toollint.py --write-viewer-contract`。
    """
    import json
    import rigcheck_util as ru
    flags = ",\n".join(
        "  {{ code: {code}, name: {name}, tokens: {tokens}, action: {action}, rank: {rank} }}".format(
            code=s["code"],
            name=json.dumps(s["name"], ensure_ascii=False),
            tokens=json.dumps(list(s["tokens"]), ensure_ascii=False),
            action=json.dumps(s["action"], ensure_ascii=False),
            rank=s["rank"],
        )
        for s in ru.FLAG_SPEC
    )
    return (
        "// AUTO-GENERATED by _rigcheck/toollint.py --write-viewer-contract. DO NOT EDIT.\n"
        "// Source of truth: _rigcheck/rigcheck_util.py (UV_* / RATIO_BAND_* / BAND_* / FLAG_SPEC).\n"
        "// 前端判据值只从这里 import；显示用色在 configs.js 的 FLAG_STYLE，按 code 合并。\n"
        f"export const UV_BLUR_PX_PER_M = {ru.UV_BLUR_PX_PER_M};\n"
        f"export const UV_AMPLE_PX_PER_M = {ru.UV_AMPLE_PX_PER_M};\n"
        f"export const UV_OVER_PX_PER_M = {ru.UV_OVER_PX_PER_M};\n"
        f"export const RATIO_BAND_SMOOTH = {ru.RATIO_BAND_SMOOTH};\n"
        f"export const RATIO_BAND_DOABLE = {ru.RATIO_BAND_DOABLE};\n"
        f"export const RATIO_BAND_HARD_SPLIT = {ru.RATIO_BAND_HARD_SPLIT};\n"
        "export const BAND_EDGES = [" + ", ".join(str(x) for x in ru.BAND_EDGES) + "];\n"
        "export const BAND_NAMES = [" + ", ".join(json.dumps(n, ensure_ascii=False) for n in ru.BAND_NAMES) + "];\n"
        "export const FLAG_SPEC = [\n" + flags + ",\n];\n"
    )


def write_viewer_contract(here: Path) -> Path:
    p = here / VIEWER_CONTRACT
    p.write_text(render_viewer_contract(), encoding="utf-8")
    return p


def _viewer_duplicate_guards(cfg: str):
    """configs.js 必须 import 生成件，且不许再手写判据值/判据表。

    放行两种合法形态：UV 三值纯 re-export（export { … } from 或 export const X = X 均不出现字面量）；
    FLAG_SPEC 允许 `export const FLAG_SPEC = FLAG_SPEC_JUDGE.map(...)` —— 这是按 code 合并显示色的
    派生，不是手写判据表。判据 = 右边引用了 import 进来的 FLAG_SPEC_JUDGE；若右边是 `[` 字面量数组
    则仍是手抄，红。
    """
    bad = []
    if "from './readout_contract.js'" not in cfg:
        bad.append(("configs.js", "未从 readout_contract.js import", "加 import"))
    for name in ("UV_BLUR_PX_PER_M", "UV_AMPLE_PX_PER_M", "UV_OVER_PX_PER_M",
                 "RATIO_BAND_SMOOTH", "RATIO_BAND_DOABLE", "RATIO_BAND_HARD_SPLIT",
                 "BAND_EDGES", "BAND_NAMES"):
        # BAND_* 是数组/文本，不是数字字面量；按生成件原文逐字比对。
        if name.startswith("BAND_"):
            continue
        # 手写数值（= 数字字面量）才算漂移；re-export / 引用生成件不算
        if re.search(rf"export const {name}\s*=\s*-?\d", cfg):
            bad.append((f"configs.js.{name}", "仍有手写数值", "删掉，改 import/re-export"))
        elif re.search(rf"\b{name}\s*=\s*-?\d", cfg):
            bad.append((f"configs.js.{name}", "顶层另有手写数值赋值", "只允许 import/re-export 生成件"))
    for name in ("BAND_EDGES", "BAND5"):
        if re.search(rf"export const {name}\s*=\s*\[", cfg):
            bad.append((f"configs.js.{name}", "仍有手写身高带阈值表", "删掉字面量，改从生成件 import"))
    m = re.search(r"export const FLAG_SPEC\s*=\s*", cfg)
    if m:
        tail = cfg[m.end():m.end() + 40].lstrip()
        if not tail.startswith("FLAG_SPEC_JUDGE"):
            bad.append(("configs.js.FLAG_SPEC", "仍有手写判据表",
                        "删掉字面量，改 FLAG_SPEC_JUDGE.map(…) 合并显示色"))
    return bad


def check_uv_threshold_mirror(here: Path):
    """9. UV 阈值单源（docs/195）：生成件 readout_contract.js 必须等于 rigcheck_util 的判据值。

    判据单源是 rigcheck_util；前端不再手抄，只 import 生成件。
    没有这道闸时生成件会悄悄过期，页面就会用一套阈值给读数上色、探针用另一套——195 修过一次
    「热区按相对中位数、分色图按绝对值」的对撞，别让它以「生成件过期」的形式复发。
    """
    import json
    import rigcheck_util as ru
    js = here / "defect_viewer" / "js" / "configs.js"
    if not js.is_file():
        return None                      # 单独 checkout 工具仓时没有 viewer
    contract = here / VIEWER_CONTRACT
    if not contract.is_file():
        return [("readout_contract.js", "缺生成件", "python _rigcheck/toollint.py --write-viewer-contract")]
    src = contract.read_text(encoding="utf-8", errors="replace")
    want = (("UV_BLUR_PX_PER_M", ru.UV_BLUR_PX_PER_M),
            ("UV_AMPLE_PX_PER_M", ru.UV_AMPLE_PX_PER_M),
            ("UV_OVER_PX_PER_M", ru.UV_OVER_PX_PER_M),
            ("RATIO_BAND_SMOOTH", ru.RATIO_BAND_SMOOTH),
            ("RATIO_BAND_DOABLE", ru.RATIO_BAND_DOABLE),
            ("RATIO_BAND_HARD_SPLIT", ru.RATIO_BAND_HARD_SPLIT))
    bad = []
    for name, v in want:
        m = re.search(rf"export const {name}\s*=\s*(\d+)\s*;", src)
        if not m:
            bad.append((name, "缺声明", v))
        elif int(m.group(1)) != v:
            bad.append((name, int(m.group(1)), v))
    for name, literal in (
        ("BAND_EDGES", "[" + ", ".join(str(x) for x in ru.BAND_EDGES) + "]"),
        ("BAND_NAMES", "[" + ", ".join(json.dumps(n, ensure_ascii=False) for n in ru.BAND_NAMES) + "]"),
    ):
        m = re.search(rf"export const {name}\s*=\s*([^;]+);", src)
        if not m:
            bad.append((name, "缺声明", literal))
        elif m.group(1).strip() != literal:
            bad.append((name, m.group(1).strip(), literal))
    bad.extend(_viewer_duplicate_guards(js.read_text(encoding="utf-8", errors="replace")))
    return bad


def check_flag_spec_mirror(here: Path):
    """10. 可疑件判据类别单源（2026-12-01）：生成件 FLAG_SPEC 必须与 rigcheck_util.FLAG_SPEC
    的 code/name/tokens/action/rank 完全一致，且顺序相同（顺序 = 处置优先级，取首个命中）。

    判据本体在 Python（obj_three 用 flag_of 铺 3D 顶点色）；前端只 import 生成件，显示色按 code
    在 configs.js 的 FLAG_STYLE 合并。没有这道闸时生成件会过期——页面 3D 分色按「第一个 token」、
    表格处置按优先级，存量 2381 件实测 363 件（15.2%）判成两类。
    与 uv-threshold-mirror 同范式：判据单源在 rigcheck_util，前端只消费生成件。
    """
    import rigcheck_util as ru
    js = here / "defect_viewer" / "js" / "configs.js"
    if not js.is_file():
        return None                      # 单独 checkout 工具仓时没有 viewer
    contract = here / VIEWER_CONTRACT
    if not contract.is_file():
        return [("readout_contract.js", "缺生成件", "python _rigcheck/toollint.py --write-viewer-contract")]
    src = contract.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"export const FLAG_SPEC\s*=\s*\[(.*?)\n\];", src, re.S)
    if not m:
        return [("FLAG_SPEC", "缺声明", "export const FLAG_SPEC = [ ... ];")]
    got = []
    for blk in re.findall(r"\{([^{}]*)\}", m.group(1), re.S):
        def one(pat):
            mm = re.search(pat, blk, re.S)
            return mm.group(1) if mm else None
        code, name = one(r"code:\s*(\d+)"), one(r"name:\s*['\"]([^'\"]*)['\"]")
        action, rank = one(r"action:\s*['\"]([^'\"]*)['\"]"), one(r"rank:\s*(\d+)")
        toks = re.findall(r"['\"]([^'\"]*)['\"]", one(r"tokens:\s*\[(.*?)\]") or "")
        got.append({"code": int(code) if code else None, "name": name, "tokens": tuple(toks),
                    "action": action, "rank": int(rank) if rank is not None else None})
    keys = ("code", "name", "tokens", "action", "rank")
    want = [{k: s[k] for k in keys} for s in ru.FLAG_SPEC]
    bad = []
    if len(got) != len(want):
        bad.append(("FLAG_SPEC 条数", len(got), len(want)))
    for g, w in zip(got, want):
        for k in keys:
            if g.get(k) != w[k]:
                bad.append((f"FLAG_SPEC[{g.get('name') or '?'}].{k}", g.get(k), w[k]))
    cfg = js.read_text(encoding="utf-8", errors="replace")
    bad.extend(_viewer_duplicate_guards(cfg))
    style = re.search(r"(?:export )?const FLAG_STYLE\s*=\s*\{(.*?)\};", cfg, re.S)
    styled = {int(x) for x in re.findall(r"(\d+)\s*:", style.group(1))} if style else set()
    missing = [s["code"] for s in ru.FLAG_SPEC if s["code"] not in styled]
    if missing:
        bad.append(("FLAG_STYLE 缺色", missing, "configs.js FLAG_STYLE 补 code"))
    return bad


def check_outfit_source_alignment(here: Path):
    """主服装事实源传递链静态闸（docs/209）：
    asset.json.files.primary_outfit → status_scan → /api/refimgs → 顶栏 curOutfit → 参考图页。
    2026-12-01 实测 5 个资产在 _refimgs 退化成「默认」，前端又二次退档，
    顶栏显示「校服」而参考图页显示「默认」那套的图。锁住三处，任一回退都被闸抓住。"""
    bad = []
    ss = (here / "status_scan.py").read_text(encoding="utf-8")
    vs = (here / "viewer_serve.py").read_text(encoding="utf-8")
    js = (here / "defect_viewer" / "app.js").read_text(encoding="utf-8")
    if 'files.get("primary_outfit")' not in ss:
        bad.append(("status_scan.py", "不再读 files.primary_outfit",
                    "恢复 rec['primary_outfit'] 的显式声明优先"))
    if 'declared_outfit = (aj.get("files") or {}).get("primary_outfit")' not in vs:
        bad.append(("viewer_serve.py", "_refimgs 未接回 files.primary_outfit",
                    "恢复 declared_outfit 赋值，存量分支也要用声明名"))
    if 'const active = curOutfit || null;' not in js:
        bad.append(("app.js", "参考图页可能又二次选主服装", "恢复 const active = curOutfit || null"))
    if 'const primary = g.primary || outfits[0];' in js:
        bad.append(("app.js", "仍存在 g.primary 退档推导", "删掉二次选主服装"))
    return bad


def check_manifest_ref_surgical(here: Path):
    """11. manifest refs 入口保全（2026-12-01）：`--ref-view`/`--ref-art` 只许改 refs。

    事故实测：单跑 `--ref-view` 会继续走整份 doc 组装，`bind: ok→-`、`files.blend/glb`
    指针变 null、`geometry/rig/checks` 整段消失。这个入口看起来像「只登记」，最容易
    在资产目录里被当成安全命令用——所以用临时 fixture 真跑一次，非 refs 段逐键相等才算过。
    """
    import json
    import subprocess
    import sys
    import tempfile

    mp = here / "manifest.py"
    if not mp.is_file():
        return None                      # 单独 checkout 工具仓且缺文件时跳过
    base = {
        "asset": "t",
        "status": "PASS_WITH_LIMITS",
        "generated": "2026-12-01T00:00:00+08:00",
        "files": {"blend": "t/x.blend", "glb": "t/x.glb",
                  "glb_sha": "0" * 64, "sha_src": "freeze"},
        "bind": {"status": "ok", "bones": 60},
        "geometry": {"triangles": 35000},
        "rig": {"joints": 60},
        "checks": {"glb_gate": {"verdict": "PASS"}},
        "known_limits": ["腋下撕"],
        "refs": {"character_art": "旧立绘.png"},
    }
    fails = []

    def _non_refs(d):
        return {k: v for k, v in d.items() if k != "refs"}

    with tempfile.TemporaryDirectory() as tmp:
        aj = Path(tmp) / "asset.json"

        def reset():
            aj.write_text(json.dumps(base, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return aj.read_bytes()

        def call(*args):
            return subprocess.run([sys.executable, str(mp), "--asset", "t", *args,
                                   "--out", str(aj)],
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace")

        def expect(label, r, mutate_refs):
            if r.returncode != 0:
                detail = (r.stdout + r.stderr).strip().replace("\n", " ")[:120]
                fails.append(f"{label}：rc={r.returncode}（{detail}）")
                return
            after = json.loads(aj.read_text(encoding="utf-8"))
            if _non_refs(after) != _non_refs(base):
                changed = sorted(k for k in set(base) | set(after)
                                 if k != "refs" and base.get(k) != after.get(k))
                fails.append(f"{label}：非 refs 段被改 {changed}")
            want = json.loads(json.dumps(base["refs"], ensure_ascii=False))
            mutate_refs(want)
            if after.get("refs") != want:
                fails.append(f"{label}：refs 结果不符")

        reset()
        r = call("--ref-view", "居家服.tpose=refs/tpose.png")
        def _mut_view(refs):
            refs.setdefault("outfits", {}).setdefault("居家服", {}).setdefault("views", {})[
                "tpose"] = "refs/tpose.png"
        expect("--ref-view", r, _mut_view)

        reset()
        r = call("--ref-art", "refs/new.png")
        expect("--ref-art", r, lambda refs: refs.__setitem__("character_art", "refs/new.png"))

        reset()
        before = aj.read_bytes()
        r = call("--ref-view", "常服.back=b.png", "--glb", "x.glb")
        if r.returncode == 0:
            fails.append("--ref-view 混 --glb：应拒绝却 rc=0")
        elif "不能和重建参数同用" not in (r.stdout + r.stderr):
            fails.append("--ref-view 混 --glb：拒绝文案缺「不能和重建参数同用」")
        if aj.read_bytes() != before:
            fails.append("--ref-view 混 --glb：拒绝前已改盘上文件")

        reset()
        before = aj.read_bytes()
        r = call()
        if r.returncode == 0:
            fails.append("裸重建：应拒绝却 rc=0")
        elif "拒绝重建" not in (r.stdout + r.stderr):
            fails.append("裸重建：拒绝文案缺「拒绝重建」")
        if aj.read_bytes() != before:
            fails.append("裸重建：拒绝前已改盘上文件")

        missing = Path(tmp) / "missing.json"
        r = subprocess.run([sys.executable, str(mp), "--asset", "t",
                            "--ref-view", "常服.back=b.png", "--out", str(missing)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode == 0 or "需要已有 asset.json" not in (r.stdout + r.stderr):
            fails.append("--ref-view 缺 asset.json：应拒绝并提示「需要已有 asset.json」")
    return fails


def check_three_cache_freshness(here: Path):
    """R28-F9：活跃变体的 three.json 不得落后判据真源 part_peek *_parts.json。

    obj_three 是 parts.json 的显示派生，缓存键只看源 OBJ mtime（viewer_serve.py 的
    /api/obj-three，已修为同时看 parts.json）。这道闸挡住历史遗留的旧缓存继续回去
    给「可疑件」计数与颜色——实测修前 24 组活跃变体里 12 组 suspect 分叉。
    """
    import json
    import viewer_serve as vs

    status = here / "reports" / "status.json"
    if not status.is_file():
        return None
    try:
        assets = json.loads(status.read_text(encoding="utf-8", errors="replace")).get("assets", [])
        bad = []
        for rec in assets:
            adir = rec.get("dir")
            if not adir:
                continue
            pm = vs._partmap(adir)
            if pm.get("error"):
                continue
            for v in pm.get("variants") or []:
                if not v.get("registered") or not v.get("name"):
                    continue
                pj = vs._parts_json_for(rec, v["name"])
                if not pj or not os.path.isfile(pj):
                    continue
                stem = os.path.splitext(str(v["name"]).replace("\\", "/"))[0].replace("/", "__")
                tj = here / "reports" / "part" / adir / (stem + "_three.json")
                if tj.is_file() and tj.stat().st_mtime < os.path.getmtime(pj):
                    bad.append((adir, v["name"], round((os.path.getmtime(pj) - tj.stat().st_mtime) / 3600, 1)))
        return bad
    except Exception as e:
        return [("检查自身失败", str(e), "viewer_serve._partmap/_parts_json_for")]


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
        # 8 = UV 三阈值 + 面骨比三档 + 身高带阈值/名称（2026-12-01 刷新审计与职责审计两次扩容）
        print("toollint/uv-mirror：8 个镜像值一致")

    fspec = check_flag_spec_mirror(here)
    if fspec:
        rc = 1
        print(f"× 可疑件判据镜像与 rigcheck_util.FLAG_SPEC 不一致 {len(fspec)} 处"
              "（判据单源在 Python，前端只是显示镜像；改一边必须改另一边）：")
        for name, got, want in fspec:
            print(f"   - configs.js {name} = {got}，rigcheck_util = {want}")
        print(f"toollint/flag-spec-mirror：漂移 {len(fspec)}")
    elif fspec is not None:
        import rigcheck_util as ru
        print(f"toollint/flag-spec-mirror：{len(ru.FLAG_SPEC)} 条类别一致")

    cache_stale = check_three_cache_freshness(here)
    if cache_stale:
        rc = 1
        print(f"× 白模 three.json 落后 part_peek 判据 {len(cache_stale)} 组（R28-F9）：")
        for adir, rel, hours in cache_stale[:20]:
            print(f"   - {adir} / {rel}：parts.json 新 {hours}h → 重新打开 3D tab 刷新缓存")
        if len(cache_stale) > 20:
            print(f"   …… 其余 {len(cache_stale) - 20} 组略")
    print(f"toollint/three-cache-fresh：落后 {len(cache_stale or [])}")

    outfits = check_outfit_source_alignment(here)
    if outfits:
        rc = 1
        print(f"× 主服装事实源传递链断裂 {len(outfits)} 处（顶栏/参考图页会显示不同服装，docs/209）：")
        for f, why, fix in outfits:
            print(f"   - {f}: {why} → {fix}")
    print("toollint/outfit-source：primary_outfit 三处同口径")

    refsafe = check_manifest_ref_surgical(here)
    if refsafe:
        rc = 1
        print(f"× manifest refs 入口会洗交付段或缺少防护 {len(refsafe)} 条"
              "（--ref-view/--ref-art 只许改 refs；2026-12-01 事故）：")
        for s in refsafe:
            print("   - " + s)
        print(f"toollint/manifest-ref-safety：失败 {len(refsafe)}")
    elif refsafe is not None:
        print("toollint/manifest-ref-safety：--ref-view/--ref-art 只改 refs；裸重建被拒")
    return rc


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    # 可独立跑：python _rigcheck/toollint.py（不依赖 run.py 子命令注册）
    import sys

    _here = Path(__file__).resolve().parent
    if "--write-viewer-contract" in _sys.argv:
        print(f"written {write_viewer_contract(_here)}")
        sys.exit(0)
    sys.exit(run(_here.parent, _here))