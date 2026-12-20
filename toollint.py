# AI生成
"""toollint.py — 工具仓静态规则闸门（索引覆盖 / 单一来源旁路 / 薄壳副本 / 入口约定 / docs引用的.work）

十五条规则（1–5 源自 2026-11-29 锐评 R9-F4/F7/F9，6–8 见 `143`/`146`/R15/`147` §五，
9–11 见 `195`/`707` 与 2026-12-01 `--ref-view` 事故，12 见 `215` §五，13 见 `217`，
14 见 `218`，15 见台账 R31）：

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
11. **manifest refs 入口保全**（2026-12-01）：`tools/asset/manifest.py --ref-view/--ref-art` 只许改 `refs`；
   实测单跑一次就把 `bind: ok→-`、`files.blend/glb` 指针清 null、`geometry/rig/checks` 整段洗掉。
   本闸在临时 fixture 上真跑该入口，逐键比对非 refs 段；同时要求「裸重建」与「refs 混重建参数」都拒绝。
12. **未绑定名字**（2026-12-02；2026-12-20 升级 flake8 F821 作用域分析 + 全层级）：
    脚本里「只被读取、从未绑定」的名字即硬失败；`--fast` 对任一 staged .py 的新增行判，
    全量 run() 扫全树。
    R16 收敛把 `tripo_move_to_sym.py` 的 `fr = act.frame_range` 随循环删掉、print 还在读，
    公共脚本当场跑不起来而 `py_compile` 与前 11 条全绿——语法抓不到、对拍靠人自觉，这条补静态兜底（`215` §五）。
13. **读数不含仓内绝对路径**（2026-12-02）：`reports/**/*.json` 与 `*/asset.json` 里，整串以本仓库根
    开头的值即硬失败（写侧单源 `rigcheck_util.repo_rel`，读侧对偶 `resolve`）。**仓外路径允许绝对**
    （PMX 样本合集 / `C:/Users/…` 只能绝对，相对化会变悬空串）——`docs/217`。
14. **reports 根级散件只减不增**（2026-12-02）：根级历史一次性件 328 个冻结进
    `reports_root_baseline.FROZEN`，名单外新散件即硬红；合法落点是 `defect/<资产>/ · part/<资产>/ ·
    <资产>_parts/`，跨资产一次性件进 `legacy/`——`docs/218`。
15. **Blender 宿主声明对得上实现**（2026-12-02，台账 R31-F3）：`rigcheck_tools.TOOLS` 的 `runner`
    决定 run.py 起不起 `blender -b`，所以「文件到底 import 不 import bpy」必须与它一致。
    说 python 却碰 bpy = 进程内 import 当场炸；说 blender 却不碰 = 白起一次 Blender。
    台账只登记 15 件、盘上 66 件 import bpy——差额只报数不判红（一次性试验件无需进编排表），
    但这个数就是「要不要开 Blender 只能读源码」的真实水位，收敛它才算收口。
16. **读数指纹双键**（`docs/720`，实现见 `readout_fp_baseline.py`）：读数 JSON 必须同时带
    输入件指纹（`src_sha*`）与判据版本（`*rev*`），否则读数认不出「是同一份输入的同一套判据出的」。
    判据版本还须**说得清是谁算的**：裸 `rev` 只在与 `tool`（自报生产者）或 `glb_sha256`
    （`glb_uv_peek` 键对）成对时才算，否则判 `rev_unattributed`（R38-F8）。
17. **脚本收编只拦增量**（2026-12-03，docs/738 方案 C / R39-F4）：根级脚本冻结进
    `scripts_root_baseline.FROZEN`，**名单外新增且没有入口**的即硬红；存量未收编只报数。
    「有入口」的口径：进 `rigcheck_tools.TOOLS` 台账 / 被别的根级脚本 import 或字面量引用 /
    `test_*.py`（`run.py selftest` 逐个跑）/ `viewer_*_check.py`（独立 CLI）。
    **为什么不直接「未收编 > 0 就红」**：那会当场红 105 件 ⇒ doctor 立刻 ❌ ⇒ 硬红变噪音
    （`docs/181` §四④）；只罚增量、不罚存量，硬红才可执行（机制照抄 `docs/218` §二）。
18.–23. **R38 审计派生规则组**（`docs/739`，实现体在 `toollint_rules.py`）：
    18 退出码契约（`SystemExit(字符串)` ⇒ rc=1，而 run.py 只拦 rc≥2 ⇒ deliver 假绿）、
    19 脚本式测试的 `__main__` 必须传失败码（否则 selftest 对判据漂移零判别力）、
    20 死兜底（`seq[0] or cand[0]` / `.get(k, {}).get(x)` 不防 None）、
    21 多边形面积须用三角扇（全部顶点对求和会让 quad 1.5×、五边形 2.17×）、
    22 原子写临时名必须唯一（固定 `.tmp` 并发互踩）、
    23 `asset.json` 的 `files.*` 指针必须是仓根相对（资产目录相对会被
    `_resolve_ptr` 三态容错藏住）。
    存量按**文件计数**冻结在 `toollint_rules_baseline.STOCK`（只减不增）。
24. **静默吞异常只罚增量**（R43-F5）：`except Exception/BaseException`（或裸 except）后函数体
    仅 `pass/continue` ＝把未知异常降级成「看起来正常」，是「假读数 / 静默 skip」的温床。
    存量按文件计数冻结在 `toollint_rules_baseline.STOCK["silent-broad-except"]`，同一文件变多即红。
25. **判词横幅必须落在台账 digest 里**（2026-12-09，R44）：`run.py` 的 keep 摘要只放行
    `rigcheck_tools.TOOLS[名].digest` 关键词，横幅首字面量不在名单 = 子进程打了终端看不到
    （`AUTOSEC` 实撞）。stderr 豁免；存量按文件计数冻结在 `STOCK["banner-visible"]`，只罚增量。

退出码：索引缺失或 Blender 旁路或台账不一致或存盘件踩默认或 UV 镜像漂移或判据镜像漂移
或 manifest refs 入口洗交付段或未绑定名字或读数含仓内绝对路径或 reports 根级冒出名单外散件
或宿主声明分叉或**新增未收编的根级脚本**或**规则 18–25 出现基线外新增** → 1；其余只告警。
"""
from __future__ import annotations

from proc_io import read_json, run_capture, git_argv, git_run, py_argv  # noqa: E402
from paths_hash import text_digest  # noqa: E402  摘要唯一实现

import ast
from tools.animation import fastast

import os
import re
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.gitdiff import added_line_numbers  # noqa: E402
from rigcheck_util import SNAPSHOT_BACKUP_DIR  # 快照夹（docs/148）单一来源，勿手写中文全名
from rigcheck_util import asset_dir_candidates  # 账本搬家：规则 13 跨候选根扫账本（2026-12-03）
import rigcheck_util  # 规则 16 指纹判定单源（R38-F8：judge_readout_fingerprint）
from rigcheck_util import reports_root, effective_tool_root  # 规则 13/14 扫工具仓，不随 --path 资产根漂（docs/753）
from proc_io import write_json  # noqa: E402

# Blender 安装路径硬编码。三条形态都要认——2026-12-11 实测：旧版只有 Windows 那条
# (`Blender 5.2\blender.exe`)；本机 7 处 Linux 硬编码（`…/blender-5.2.5-linux-x64/blender`）
# 在云主机上**全数漏判**，规则 2 命中 0，规则形同虚设。凡「字面量里出现安装目录」即红，
# 运行时取值一律走 blender_path.try_find()（唯一实现）。
RE_BLENDER_PATH = re.compile(
    r"Blender[^\"'\n]{0,20}blender\.exe"                          # Windows 安装位
    r"|[\w~./\-]*blender-\d[^\"'\s]*/(?:blender|python[0-9.]*)"   # blender-5.2.5-linux-x64/blender
    r"|[\w~./\-]*blender\*/blender"                               # 通配 blender*/blender
    r"|[\"'][^\"'\n]*/blender[\"']"                                # 引号内绝对/相对安装路径
)
SHIM_MARK = "runpy.run_path"
SKIP_DIRS = {".git", "upstream", "node_modules", "__pycache__", "legacy", "papers", "reference",
             "vendor", ".venv"}   # .venv：3116 行的第二份定义被并进来（2026-12-13）
SKIP_DIRS.add(SNAPSHOT_BACKUP_DIR)   # 快照夹整夹退出版本控制，.work 影子副本扫描别把它当第二份（149）
# ⚠ 本名字只许在这一处赋值：原先 3116 行还有一份（含 .work），静默覆盖了这份，
# 导致 check_shim_copies 看不到任何 `.work` 影子副本、恒绿（2026-12-13 实测）。
# 引用索引那条另有口径，叫 REF_SKIP_DIRS，不要复用本名。

# 读盘缓存：27 条规则各自 glob 再读一遍，同一份文件被开 2~4 次；实测 7933 次 open / 42s，
# 其中约 2/3 是重复读。本闸是一次性 CLI、进程即退，所以直接给 Path.read_text 挂一层缓存，
# 不去逐处改 30 个调用点（`errors=` 不同的读法各自成键，语义不变）。
_TEXT: dict[tuple, str] = {}
_READ_TEXT = Path.read_text
_TMP_ROOT = tempfile.gettempdir()


def _cached_read_text(self, *a, **kw):
    # 临时目录不缓存：规则 11 会在同一路径上「写一版 → 读回来比对」，缓存会让它读旧内容
    if str(self).startswith(_TMP_ROOT):
        return _READ_TEXT(self, *a, **kw)
    k = (str(self), a, tuple(sorted(kw.items())))
    try:
        st = self.stat()
    except OSError:
        return _READ_TEXT(self, *a, **kw)
    # 键里再带 (mtime, size)：doctor 进程里别的检查会写盘（status.json 等），
    # 只按路径记会读到上一次的内容
    hit = _TEXT.get(k)
    if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2]
    v = _READ_TEXT(self, *a, **kw)
    _TEXT[k] = (st.st_mtime_ns, st.st_size, v)
    return v


Path.read_text = _cached_read_text
_WRITE_TEXT, _WRITE_BYTES = Path.write_text, Path.write_bytes


def _invalidate(p):
    for k in [k for k in _TEXT if k[0] == str(p)]:
        del _TEXT[k]


def _cached_write_text(self, *a, **kw):
    _invalidate(self)
    return _WRITE_TEXT(self, *a, **kw)


def _cached_write_bytes(self, *a, **kw):
    _invalidate(self)
    return _WRITE_BYTES(self, *a, **kw)


Path.write_text = _cached_write_text
Path.write_bytes = _cached_write_bytes

# ── facts 缓存 + racy 守卫（2026-12-17）────────────────────────────────────
# gate_cache.facts_* 用 (mtime_ns, size) 当签名，命中就不读盘/不 parse（省掉每条规则
# 全量读 478~700 个文件 + AST 的 2~4s）。但实测本机文件系统 mtime 精度是「同一时刻
# 两次写同尺寸文件 mtime_ns 完全相同」——直接用会读到旧结论。照 git 的 racy-git 思路：
# 文件 mtime 距现在 <2s 视为「刚改过」，不信任缓存也不写缓存；旧文件才走缓存。
_RACY_NS = 2_000_000_000


def _facts_get(tag, key, sig, mtime_ns, gc=None):
    import time
    if abs(time.time_ns() - mtime_ns) < _RACY_NS:
        return None
    if gc is None:
        from infrastructure.ci import gate_cache as gc
    return gc.facts_get(tag, key, sig)


def _facts_put(tag, key, sig, mtime_ns, val, gc=None):
    import time
    if abs(time.time_ns() - mtime_ns) < _RACY_NS:
        return
    if gc is None:
        from infrastructure.ci import gate_cache as gc
    gc.facts_put(tag, key, sig, val)


# 一次遍历、多条规则共用：规则 3 走全树、规则 13/16 各自 rglob 一遍 reports，
# 本机每次 stat ~2ms，同一棵树走三遍就是三倍盘耗。缓存键带 skip 集，语义与各自口径一致。
_WALK: dict[tuple, list] = {}


def _walk(root: Path, skip: frozenset = frozenset()) -> list:
    # 默认剪掉 .git / __pycache__ / node_modules（2026-12-13 实测：_json_files 走全树
    # 把 .git 的 18 万对象也 stat 一遍，单次 check_readout_abs_paths 十几秒）。
    # 这三处没有 .json 读数，剪掉不改变任何判据的结果集。
    skip = skip or frozenset({".git", "__pycache__", "node_modules"})
    key = (str(root), skip)
    hit = _WALK.get(key)
    if hit is None:
        hit = []
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if d not in skip]
            hit.append((dp, tuple(dn), tuple(fn)))
        _WALK[key] = hit
    return hit


def _json_files(root: Path) -> list[Path]:
    """root 下全部 *.json（等价 rglob，但走共用遍历）。"""
    return [Path(dp) / f for dp, _dn, fn in _walk(root) for f in fn if f.endswith(".json")]


def _scripts(here: Path):
    """根级脚本词干（git 提交过的优先）。口径在 registry：tracked_only 的取舍与回退都在那儿，
    这里只声明"我要的是提交过的"。"""
    import registry
    return registry.script_stems(here, tracked_only=True)


def _canonical_py(here: Path, only=None):
    """语义判据的统一扫描面（2026-12-19）：默认=registry.script_paths 全脚本口径。

    根级 `*.py` 在族/分层目录化后只剩 ~10 件；旧规则各自 `here.glob("*.py")` 会让
    2093 个子目录脚本静默逃出视野。这里单点解析：
      · 默认：根级 + 族目录 + architecture.json 声明的分层子树（1109 件）；
      · `TOOLLINT_SCOPE=all`：rglob 全树（外部对照树/显式全量调试）；
      · `only`：按 basename / 相对路径 / stem 匹配，供 pre-commit 增量窄化。
    任何规则不得再自行 `here.glob("*.py")` 决定语义视野。
    """
    import os as _os, registry
    scope = (_os.environ.get("TOOLLINT_SCOPE") or "").strip().lower()
    if scope == "all":
        files = [p for p in here.rglob("*.py") if p.is_file() and ".git" not in p.parts]
    else:
        files = [p for p in registry.script_paths(here) if p.is_file()]
    if only is not None:
        only_set = set(only)
        def _hit(p: Path) -> bool:
            rel = p.relative_to(here).as_posix()
            return (p.name in only_set or p.stem in only_set
                    or rel in only_set or rel[:-3] in only_set)
        files = [p for p in files if _hit(p)]
    return sorted(set(files))


_REFS_CACHE: dict = {}   # 一次门禁跑里 _script_refs 被 3 条规则各要一遍，量一次 8s → 缓存


def _script_refs(here: Path):
    """每个根级脚本「提到」了哪些别的脚本 stem（import / "x.py" 字面量）。

    单源：规则 7（tools-registry 的孤儿候选）、规则 17（增量收编闸）、规则 36（公共层）都用它。
    一次 `toollint.py` 进程内按 `here` 缓存：三条规则各调一遍，全树扫三次没有意义；
    门禁跑的过程中不会改写源码，缓存不会读到旧树。
    """
    _key = str(Path(here).resolve())
    if _key in _REFS_CACHE:
        return _REFS_CACHE[_key]
    import registry                     # 族目录判定单源（2026-12-12 分层）
    refs = {}
    _roots = sorted(here.glob("*.py"))
    # 覆盖档（include_partial=True）：族目录里混进一个不合前缀的杂件时，整族仍要被扫；
    # 否则杂件会让同族合规脚本的 import 全部从引用表里消失，把旧库误报成「新增未收编」。
    # 命名不干净由 family-health 单独报红，不该连坐引用扫描（2026-12-17 实测）。
    _roots += [q for d in registry.family_dirs(here, include_partial=True) for q in sorted(d.glob("*.py"))]
    for _sub in ("tests",):
        _d = here / _sub
        if _d.is_dir():
            _roots += sorted(_d.glob("test_*.py"))
    # probes/ 不是族目录（文件名是 probe_ 单数，族目录按 dirname + "_" 判定），
    # 但里面的等价性探针确实在引用根级脚本与公共层；漏扫会把「有引用」误判成
    # 「未收编新增」/「生产扇入腰斩」。
    _pd = here / "probes"
    if _pd.is_dir():
        _roots += sorted(_pd.glob("*.py"))
    # manifest 声明的分层目录（infrastructure/…）：搬迁后的治理件同样会引用根级
    # 公共层与彼此；漏扫会让「有引用」变成「未收编新增」或「生产扇入腰斩」。
    _roots += registry.layered_script_paths(here)
    from infrastructure.ci import gate_cache                  # 按文件事实的通用小缓存（mtime+size 键）
    for p in _roots:
        if p.name == "__init__.py":
            continue
        # 基线/豁免清单是**声明**不是引用：name_lint_baseline 的键写成 `"x.py"` 字面量，
        # 曾被 `_mentions_of` 当成「有人引用了 x」，替 uv_diag_viz 伪造了入口。
        # 清单只决定存量是否放行，不能反过来制造引用边（2026-12-20 prune 暴露）。
        if p.name.endswith("_baseline.py"):
            continue
        entry = _mentions_of(p, gate_cache)
        refs[p.stem] = entry
    gate_cache.facts_flush()
    _REFS_CACHE[_key] = refs
    return refs


def _mentions_of(p: Path, gate_cache) -> set:
    """单个文件「提到了哪些 stem」。

    抽出来只为挂缓存：2026-12-15 实测 `--fast` 每次提交都把 1070 个 .py（9MB）读一遍
    再跑三条正则，5s 有 2.7s 是纯读盘——而一次提交改不了几个文件。
    键是 (相对路径, mtime_ns, size)，v2 同时识别带括号的多行导入。
    """
    rel = p.as_posix()               # 绝对路径当键：同一个文件在不同仓根下不会串味
    try:
        st = p.stat()
    except OSError:
        st = None
    sig = (st.st_mtime_ns, st.st_size) if st else None
    if sig is not None:
        hit = gate_cache.facts_get("toollint_mentions_v4", rel, sig)
        if hit is not None:
            return set(hit)
    t = p.read_text(encoding="utf-8", errors="replace")
    mentioned = set(re.findall(r"^\s*(?:from|import)\s+([A-Za-z0-9_]+)", t, re.M))
    # 族目录写法（2026-12-12 分层）：`from uv.uv_x import a` 的模块是 `uv.uv_x`，
    # 取末段才是被引用的脚本名；`from uv import uv_x` 由下面一条覆盖。
    # 2026-12-19：多行导入 `from x import (  # comment` 换行再列符号时，括号后可能跟注释，
    # 旧正则要求紧跟符号名 → 整个 import 被漏掉（anim_defect_sweep→anim_defect_protocol 实测）。
    for _m in re.finditer(r"^\s*from\s+([A-Za-z0-9_.]+)\s+import\b", t, re.M):
        mentioned.add(_m.group(1).split(".")[-1])
    for _m in re.finditer(r"^\s*from\s+([A-Za-z0-9_.]+)\s+import\s+(?:\(\s*)?([A-Za-z0-9_]+|\*)", t, re.M):
        mentioned.add(_m.group(1).split(".")[-1])
        mentioned.add(_m.group(2))
    # 字面量引用：既认根级裸名 `"x.py"`，也认分层后的相对路径 `"diagnostics/probes/x.py"`；
    # 分层目录里搬迁后的脚本靠后者维持「有入口」口径（2026-12-19）。
    mentioned |= set(re.findall(r'["\'](?:[A-Za-z0-9_.-]+/)*([A-Za-z0-9_]+)\.py["\']', t))
    if sig is not None:
        gate_cache.facts_put("toollint_mentions_v4", rel, sig, sorted(mentioned))
    return mentioned


def _entry_index(refs: dict) -> dict[str, set]:
    """`{被提到的名字: {提到它的脚本}}` —— `has_entry` 的反查表。

    2026-12-15 实测：判 1597 个脚本有没有入口，原来对每个 stem 都把整张 refs 扫一遍
    （`any(stem in ms for src, ms in refs.items())`），1597×1597 次子串判断 ≈ 2s，
    占 `toollint --fast` 的三分之一。倒排一次，之后每次 O(1)。
    """
    idx: dict[str, set] = {}
    for src, ms in refs.items():
        for m in ms:
            idx.setdefault(m, set()).add(src)
    return idx


def has_entry(stem: str, refs: dict, tool_stems: set[str], index=None) -> bool:
    """脚本「有没有入口」的唯一口径（规则 17 与 `run.py tools --register` 共用）。

    别在这里之外再写一份判断——2026-12-09 登记动作上线时，两处口径不一致会
    让「命令说已登记、闸门说仍无入口」来回打架。
    """
    # pre-commit 传入新件时给的是相对路径 stem（uv/xxx）；TOOLS 台账按 basename 收编。
    rel = stem.replace("\\", "/")
    base = rel.rsplit("/", 1)[-1]
    if base in tool_stems or rel in tool_stems:
        return True
    # core.ci_regression.discover 收根级和 tests/ 下的 test_*.py；
    # 增量 diff 现在给相对路径，不能把 tests/test_x 当成无入口（tools/test_x 仍不算）。
    if rel.startswith("test_") or (rel.startswith("tests/test_") and rel.count("/") == 1):
        return True
    if base.startswith("viewer_") and base.endswith("_check"):
        return True
    names = {rel, base}
    if index is not None:
        return any(any(src != n for src in index.get(n, ())) for n in names)
    return any(n in ms for src, ms in refs.items() if src not in names for n in names)


def _script_path(here: Path, stem: str) -> Path:
    """脚本可能在根，也可能在 `tests/`（2026-12-11 测试整体搬进子目录后的唯一解析入口）。"""
    import registry                     # 族目录判定单源（2026-12-12 分层）
    return registry.script_file(here, stem)


def _entry_kind(here: Path, stem: str) -> str:
    """孤儿脚本「其实怎么被跑」的五分（R40 复核：未收编 112 里只有一小撮真无入口）。

    - test    → `run.py selftest` 逐个 subprocess 跑
    - viewer  → `viewer_*_check.py --json` 独立 CLI
    - blender → `blender -b --python x.py` 直跑（无 `__main__` 守卫也正常）
    - cli     → `python x.py`
    - lib     → 纯库件：既无 `__main__` 也不碰 bpy（真·无入口）

    **别把「没有 Python 入口」直接说成「没有入口」**：Blender 侧脚本靠 `-b --python` 跑，
    它们没有 `if __name__` 守卫是常态（docs/738 病灶 1 的复算就是按这条拆的）。
    """
    path = _script_path(here, stem)
    if not path.exists():
        # 台账有名、盘上无件：要在「缺文件」里报，不该在分类阶段把整轮 lint 打崩。
        # 2026-12-12 实测两次：并发会话提交 phantom_calib 台账条目时，toollint 直接
        # FileNotFoundError（rc=2「没判」），tools-registry 的「缺文件 N」永远印不出来。
        return "missing"
    # 2026-12-17：分桶要 parse 每个孤儿脚本（fastast.uses_bpy 走 AST）；200 个文件实测占
    # tools-registry 1.2~3s。按 (mtime_ns, size) 挂 facts，命中直接给结论。
    try:
        st = path.stat()
    except OSError:
        return "missing"
    from infrastructure.ci import gate_cache
    key = str(path.resolve())
    sig = (st.st_mtime_ns, st.st_size)
    got = _facts_get("entry_kind_v2", key, sig, st.st_mtime_ns, gate_cache)
    if got is not None:
        return got
    text = path.read_text(encoding="utf-8", errors="replace")
    if stem.startswith("test_"):
        kind = "test"
    elif stem.startswith("viewer_") and stem.endswith("_check"):
        kind = "viewer"
    elif fastast.uses_bpy(text, stem):
        kind = "blender"
    elif re.search(r"^if __name__\s*==\s*['\"]__main__['\"]", text, re.M):
        kind = "cli"
    else:
        kind = "lib"
    _facts_put("entry_kind_v2", key, sig, st.st_mtime_ns, kind, gate_cache)
    return kind


# ------------------------------------------------------------------ 规则 1
# 未收编脚本的**形态分桶**（2026-12-05）。此前只有一个数字「存量 66 个」，
# 数字说不出该拿它们怎么办：42 个碰 bpy（只能 Blender 里跑）、16 个有 main（能直接当 CLI）、
# 8 个两者都不是（纯库）。三种处置完全不同，混在一个数字里永远只能「冻结即止损」。
#
# 分桶不改变判红口径（新增且无入口仍然红），只是把存量从「66」变成「42/16/8」，
# 让下一轮能按桶定规则，而不是按数字冻名单。
_KIND_BLENDER = "blender"      # import bpy：只能 Blender 里跑，收编时 entry=None
_KIND_CLI = "cli"              # 无 bpy + 有 def main：能直接当 CLI，收编时要补 --json
_KIND_LIB = "lib"              # 都没有：纯库，登记 lib 或并入调用方


def script_kind(here: Path, stem: str) -> str:
    """→ "blender" / "cli" / "lib"。只看形态，不看内容对错。
    bpy 判定走 `fastast.uses_bpy`（AST 单一口径，2026-12-08 根修：全文正则被 docstring 字面
    与 `import sys, os, bpy` 逗号形态双向误判，docs/2026-12-08-joints_from_skeleton 审查）。"""
    p = _script_path(here, stem)
    try:
        src = p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return _KIND_LIB
    import re as _re
    if fastast.uses_bpy(src, str(p)):
        return _KIND_BLENDER
    if _re.search(r"^\s*def\s+main\s*\(", src, _re.M):
        return _KIND_CLI
    return _KIND_LIB


class Skipped(list):
    """判据「不适用」的唯一形状（2026-12-12）。

    能被当空列表遍历（调用方的 for 不会炸），也能 `.get("skipped")` 拿原因。
    为什么需要：拿判据去跑别人的仓时，`FileNotFoundError` 会被 rc=2 读成「没判」，
    空列表会被读成「全绿」——两者都不是「这条规则对他不适用」。三种状态必须可区分。
    """

    def __init__(self, reason: str):
        super().__init__()
        self.reason = reason

    def get(self, key, default=None):
        return self.reason if key == "skipped" else default


def scan_stats(here: Path) -> dict:
    """静态判据的视野：#根级 / #全树 / #未纳入（子目录）。

    2026-12-12：`hello-3dneko` 上跑 20 条判据，16 条空结果读起来全绿，实际一个文件都没看
    （对方 168 个 .py 全在 pipeline/ 与 blender_scripts/）。失明必须可数。
    """
    root = [p for p in here.glob("*.py") if p.is_file()]
    # 为什么不用 rglob（2026-12-13 实测 21.9s → 0.2s）：rglob 会把 `.git` 的 18 万对象、
    # `reports/` 的上万 json 全部走一遍才按 parts 过滤，而 run() 每次启动都调本函数——
    # test_regression 里 4 个 case 各一次 = 88s，撞 selftest 600s 上限被判"卡住"。
    # 语义不变（仍是「全树 .py 数」）：这些目录里根本没有 .py，剪掉不影响计数。
    # reports 是账仓（独立 git）的读数，5240 个文件里只有 2 个 py，也都不是判据对象；
    # 遍历它要 3.1s（2026-12-13 实测 5.04s → 1.90s）。排除不缩小任何判据的视野。
    skip = {".git", "__pycache__", "node_modules", "reports", ".work"}
    hidden = 0
    for _dp, dns, fns in os.walk(here):
        dns[:] = [d for d in dns if d not in skip]
        hidden += sum(1 for f in fns if f.endswith(".py"))
    try:
        canonical = len([p for p in _canonical_py(here) if p.is_file()])
    except Exception:
        canonical = len(root)
    return {"root": len(root), "canonical": canonical, "all": hidden, "hidden": hidden - len(root)}


def scan_provenance(here: Path) -> dict:
    """读数门牌：这次扫描面里多少件已入库 / 未跟踪 / 已改未提交。

    口径单源在 `provenance.count`（2026-12-13 收口）：fast 层扫的是
    `ls-files` ∪ `ls-files -o`，CI 检出后后者恒为空，同一读数在两边不同。
    """
    from diagnostics.probes import provenance as _pv
    return _pv.count(here, "*.py")


def provenance_label(r: dict) -> str:
    from diagnostics.probes import provenance as _pv
    return _pv.count_label(r)


def check_scripts_increment(root: Path, here: Path, extra: list | None = None, only=None):
    """规则 17：脚本收编**只拦增量**（docs/738 方案 C / R39-F4）。

    为什么不是「未收编 > 0 就硬红」：那会当场红 105 件 ⇒ doctor 立刻 ❌ ⇒ 硬红变噪音
    （docs/181 §四④）。**只罚增量、不罚存量**，硬红才是可执行的。
    机制照抄 `reports_root_baseline.py`（docs/218 §二）的成熟先例：
    冻结名单 + 「名单外新增 ⇒ 红」+ 「名单缺项随删随更」。

    判据「有入口」的口径（比工具现在的 `unreferenced` 宽，因为**实测那个数虚高**）：
      · 在 `rigcheck_tools.TOOLS` 台账里 ⇒ 收编；
      · 被任何其它根级脚本 import / 字面量引用 ⇒ 有入口；
      · `test_*.py` ⇒ 有入口（`run.py selftest` 的 `HERE.glob("test_*.py")` 逐个跑）；
      · `viewer_*_check.py` ⇒ 有入口（独立 `--json` CLI，AGENTS 明写）。
    ⇒ 存量 105 件里其实只有几十件真的「谁也调不到」；本规则只拦**新增**且真的没入口的。

    `only`（2026-12-11 加）＝只判这批 stem，钩子里传**本次 staged 新增的根级脚本**。
    不给 `only` 才是全树口径：拿 `scripts_root_baseline.FROZEN` 冻结名单去比，名单一旦
    过期，缺口就按天累积成一条恒红的数（当天实测 90 个）——而单次提交的人既修不动它、
    也不是它造成的，只能 `SKIP_PRECOMMIT=1`。闸变成「所有人都学会跳过」，比没有闸更坏。
    钩子要问的其实只有一句「**你这次新加的**这个脚本有入口吗」，答得出、也修得动；
    「全仓还有多少没入口」属于存量盘点，归 `toollint` 全量 / doctor，不归提交。
    """
    res = {"new_unregistered": [], "stock_unregistered": [], "dropped": [],
           "n_scripts": 0, "judged": [], "error": ""}
    if not (here / "run.py").exists():
        # 冻结名单是本仓的资产账。拿去剪别人的树，会把「他的名字我名单里没有」全报成缺项
        # （hello-3dneko 实测 dropped 170 条）——那不是欠账，是拿错尺子。
        res["skipped"] = "无 run.py：冻结名单不适用于外来树"
        return res
    try:
        from infrastructure.ci.scripts_root_baseline import FROZEN
    except Exception as e:  # noqa: BLE001
        res["error"] = f"无法 import scripts_root_baseline：{e}"
        return res
    if not (here / "run.py").exists():
        # 别人的仓没有 run.py（本仓入口在 `_rigcheck/`）：这套契约对他不成立。
        # 跳过并说明，别抛异常冒充「没判」（hello-3dneko 实测 FileNotFoundError → rc=2）。
        res["skipped"] = "无 run.py：入口契约不适用"
        return res
    try:
        import rigcheck_tools
    except Exception as e:  # noqa: BLE001
        res["error"] = f"无法 import rigcheck_tools：{e}"
        return res

    scripts = _scripts(here)
    # pre-commit 形态（D7-7c）：staged 新增件还没进 HEAD，`_scripts` 按 HEAD 取名永远看不到它们
    # ⇒ 增量闸在提交时等于失明。`extra` 只由 run_fast 传入（本次 staged 新增的 stem）。
    if extra:
        scripts = sorted(set(scripts) | {s for s in extra if s})
    res["n_scripts"] = len(scripts)
    tool_stems = {Path(m["file"]).stem for m in rigcheck_tools.TOOLS.values()}   # 族目录下 file 带子路径，不能切片
    refs = _script_refs(here)
    idx = _entry_index(refs)
    unregistered = {s for s in scripts if not has_entry(s, refs, tool_stems, index=idx)}
    res["buckets"] = {s: script_kind(here, s) for s in sorted(unregistered)}
    frozen = set(FROZEN)
    if only is not None:
        # 增量形态：只回这批 stem 的判定，不把「名单过期缺口」算到本次提交头上。
        judged = {s for s in only if s}
        res["judged"] = sorted(judged)
        res["new_unregistered"] = sorted(s for s in judged if s in unregistered and s not in frozen)
        res["stock_unregistered"] = sorted(s for s in judged if s in unregistered and s in frozen)
        res["dropped"] = []  # 名单缺项是全树一致性，增量形态不判（否则删文件的人被无关缺项连坐）
        return res
    res["new_unregistered"] = sorted((unregistered & set(scripts)) - frozen)
    res["stock_unregistered"] = sorted((unregistered & set(scripts)) & frozen)
    res["dropped"] = sorted(frozen - set(scripts))
    return res


from tools.gate.gate_rc import CheckUnavailable  # noqa: E402  单源：gate_rc（本文件不再自建同类）


def _buckets(here: Path, scripts):
    """266 是文件数，不是工具数（docs/797）。分桶：test / 登记工具 / 独立 / 库。"""
    try:
        if str(here) not in sys.path:
            sys.path.insert(0, str(here))
        from rigcheck_tools import TOOLS
        tools = {Path(m["file"]).stem for m in TOOLS.values()}
    except Exception as e:  # noqa: BLE001
        # 不再 tools=set()：那会把工具全算进「独立/库」，计数看着正常却是错的。
        raise CheckUnavailable(f"无法 import rigcheck_tools（{type(e).__name__}: {e}）") from e
    b = {"test": 0, "tool": 0, "standalone": 0, "lib": 0}
    for name in scripts:
        rel = Path(name if name.endswith(".py") else name + ".py")
        stem = rel.stem
        if stem.startswith("test_"):
            b["test"] += 1
        elif stem in tools:
            b["tool"] += 1
        else:
            try:
                txt = (here / rel).read_text(encoding="utf-8", errors="ignore")
            except OSError:
                txt = ""
            main = ('__name__ == "__main__"' in txt) or ("__name__ == '__main__'" in txt)
            b["standalone" if main else "lib"] += 1
    return b


def _index_repair(canonical: bool) -> str:
    if canonical:
        return "在工具仓跑 python3 infrastructure/inventory/script_inventory.py --write-catalog 并暂存 TOOL_CATALOG.txt"
    return "在主仓跑 python3 _rigcheck/run.py table --write 并提交更新后的索引"


def _read_catalog(here: Path):
    import registry
    return registry.catalog_snapshot(here) if registry.catalog_applies(here) else None


def check_index(root: Path, here: Path, *, catalog=None):
    import registry
    if catalog is None:
        catalog = _read_catalog(here)
    if catalog is not None:
        paths, result = catalog
        missing = (([result["error"]] if result["error"] else []) + result["missing"]
                   + [f"多余：{p}" for p in result["extra"]])
        if result["noncanonical"] and not missing:
            missing = ["格式或顺序不一致"]
        return registry.CATALOG_NAME, paths, missing, []
    docs_dir = root / "docs"
    doc = next(iter(sorted(docs_dir.glob("016-*.md"))), None) if docs_dir.is_dir() else None
    if doc is None:
        return None, [], [], []   # 工具仓单独 checkout，属正常
    text = doc.read_text(encoding="utf-8", errors="replace")
    scripts = _scripts(here)
    # 2026-12-17：旧写法对 1070 个 stem 各跑一次全文正则（实测 1.1s）。按边界定义，
    # `(?<![A-Za-z0-9_])stem(?![A-Za-z0-9_])` 等价于「stem 是全文某个 [A-Za-z0-9_]+ 词元」，
    # 一次分词成集合再查成员即可（O(n)）。大小写等语义完全一致。
    tokens = set(re.findall(r"[A-Za-z0-9_]+", text))
    missing, temps = [], []
    for stem in scripts:
        if stem.startswith("_") or stem.startswith("."):
            # 点开头同样是临时件（本仓约定 `_rigcheck/.x.py` 放一次性补丁脚本）：
            # 它们 glob `*.py` 命中却不该进工具索引——按「临时」报出来，而不是把工具计数顶高。
            temps.append(stem)
        elif stem not in tokens:
            missing.append(stem)
    return doc.name, scripts, missing, temps


# ------------------------------------------------------------------ 规则 2
#: 行内豁免标记（与 `# noqa: E402` 同一习惯）。只给「字面量是测试桩、不是真实安装位」用，
#: 例如测 `_ver_key` 排序时喂的 `C:/x/Blender 5.2/blender`、mock 用的 `/fake/blender`。
#: 真实安装位一律走 blender_path.try_find()，不给豁免。
RE_BLENDER_OK = re.compile(r"#\s*noqa:\s*B2\b")


def check_blender_bypass(here: Path):
    """扫根目录 + `tests/` + `probes/`：2026-12-11 前只 glob 根一层，`tests/test_piece_snapshot.py`
    的硬编码在子目录里，规则从没看见它。"""
    hits = []
    files = _canonical_py(here)
    for sub in ("tests", "probes"):
        d = here / sub
        if d.is_dir():
            files += sorted(d.glob("*.py"))
    files = sorted(set(files))
    for p in files:
        if p.name in ("blender_path.py", "toollint.py"):
            continue
        for no, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if line.lstrip().startswith("#") or RE_BLENDER_OK.search(line):
                continue
            if RE_BLENDER_PATH.search(line):
                rel = p.relative_to(here).as_posix()
                hits.append((rel, no, line.strip()[:100]))
    return hits


# ------------------------------------------------------------------ 规则 3
def check_shim_copies(root: Path, here: Path):
    shared = set(_scripts(here))
    hits = []
    # 只找工具脚本的影子副本：资产区三仓（2.4GB/927MB/540MB）里没有 .work 同名件
    # （2026-12-07 实测：全树 .work 下 py 共 4 个，全在 _rigcheck），跳过能把 4.4s 走查砍掉
    shim_skip = frozenset(SKIP_DIRS) | {"rigcheck-assets", "rigcheck-dist", "rigcheck-binding"}
    for dirpath, dirnames, filenames in _walk(root, shim_skip):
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
                from pathlib import Path as _P
                txt = _P(p).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if SHIM_MARK not in txt:
                hits.append(os.path.relpath(p, root))
    return hits


# ------------------------------------------------------------------ 规则 27
def _def_sig(node):
    """取 def 的参数表文本（Python 3.12 有 ast.unparse，能保住 posonly/默认值/vararg 全形态）。"""
    try:
        return ast.unparse(node.args)
    except Exception:  # noqa: BLE001
        return repr(node.args)


def check_def_drift(here: Path):
    """同一模块里「同名、不同签名」的顶层定义 —— 后者静默覆盖前者（R21 事故升级为常驻判据）。

    现场（2026-12-11，`riglib.py`）：`clear_pose` 有 `(arm, keep_mode=False)` 与 `(arm, flush=None)`
    两份，`render_still` 有 4 参与 2 参两份；Python **不报错**，保留后一份 —— 46 处调用全部 TypeError，
    而当时 Blender 侧还没加 `--python-exit-code`，异常退 0，整套 anim 家族"一直绿"。

    判据只认**模块级直接子节点**（`Module.body` 里的 def/class）：写进 `if/else`、`try/except`
    分支里的重定义是**有意为之**（平台分流、可选依赖），不在本判据射程内。
    「同名、同签名」顺序重定义也不算（`hair_bind.find(x)` 那种按脚本顺序覆盖是合法的）。

    返回 `(hits, unparsed)`：`unparsed` 非空表示**有文件没法判**，调用方必须按 rc=2 处理，
    不能因为「没找到命中」就读成合格。
    """
    hits, unparsed = [], []
    files = _canonical_py(here)  # 2026-12-19：根级+族+分层全脚本，不再漏 tools/workflows 等
    # 2026-12-17：按 (mtime_ns, size) + racy 守卫挂 facts 缓存；AST parse + walk 实测
    # 3~6s（含全量读盘），文件没改就复用上次算出的顶层 def/class 签名表。
    from infrastructure.ci import gate_cache
    for f in files:
        rel = str(f.relative_to(here))
        try:
            st = f.stat()
        except OSError:
            continue
        key = str(f.resolve())
        sig = (st.st_mtime_ns, st.st_size)
        got = _facts_get("def_drift_v2", key, sig, st.st_mtime_ns, gate_cache)
        if got is None:
            src = f.read_text(encoding="utf-8", errors="replace")
            try:
                tree = fastast.parse(src)
            except SyntaxError as e:
                got = {"unparsed": {"lineno": e.lineno, "msg": e.msg}}
            else:
                seen = {}
                local_hits = []
                for node in tree.body:                    # 只扫模块级直接子节点
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        kind, sig_d = "def", _def_sig(node)
                    elif isinstance(node, ast.ClassDef):
                        kind, sig_d = "class", ""
                    else:
                        continue
                    prev = seen.get(node.name)
                    if prev and (prev[3] != kind or prev[2] != sig_d):
                        local_hits.append({"file": rel, "name": node.name,
                                           "first": prev[1], "second": node.lineno,
                                           "sig_first": prev[2] or prev[3],
                                           "sig_second": sig_d or kind})
                    seen[node.name] = (kind, node.lineno, sig_d, kind)
                got = {"hits": local_hits}
            _facts_put("def_drift_v2", key, sig, st.st_mtime_ns, got, gate_cache)
        if "unparsed" in got:
            u = got["unparsed"]
            unparsed.append(f"{rel}:{u['lineno']} {u['msg']}")
        else:
            hits.extend(got["hits"])
    gate_cache.facts_flush()
    return hits, unparsed


# ------------------------------------------------------------------ 规则 28
_RC_BAD_WORDS = ("残留", "不一致", "未收编", "违规", "不合格", "有错")
# 含这些词的句子是**说清楚了**的，不该报：「rc=2 是拒判」「不是「有违规」」「读起来像有违规」。
_RC_OK_WORDS = ("拒判", "没判", "没法判", "usage", "infra", "崩溃", "缺", "拒绝执行", "用法",
                "不是", "而非", "读起来像", "误读", "只告警", "口径", "待改")


def check_rc_wording(here: Path):
    """文档/帮助文本里把 `rc=2` 说成「有违规」的地方（口径冲突的存量清单，只告警）。

    为什么要这条：rc 语义已经单源在 `gate_rc`（1=asset_fail 有违规 / 2=usage、infra 没判成），
    但存量帮助文本还写着「有残留时 rc 退 2」「新增未收编 => 退 2」。读的人会据此把「工具没跑成」
    当「代码有问题」，正是 §10.6 第 3 条要收的那类误读。

    这里是**告警不判红**：改这些字符串要同步改调用方（hook / CI 里读 rc 的地方），
    是一次协同改动，不适合做成"谁碰谁红"。
    """
    bad = []
    files = _canonical_py(here)
    # 2026-12-17：读全根级 591 件≈1.5s；按文件挂 racy 缓存（命中只 stat，不读）。
    from infrastructure.ci import gate_cache
    for f in files:
        try:
            st = f.stat()
        except OSError:
            continue
        key = str(f.resolve())
        sig = (st.st_mtime_ns, st.st_size)
        got = _facts_get("rc_wording_v2", key, sig, st.st_mtime_ns, gate_cache)
        if got is None:
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            got = []
            for no, line in enumerate(text.splitlines(), 1):
                if "rc=2" not in line and "rc 2" not in line:
                    continue
                if any(w in line for w in _RC_OK_WORDS):
                    continue
                if any(w in line for w in _RC_BAD_WORDS):
                    try:
                        _relf = f.relative_to(here).as_posix()
                    except ValueError:
                        _relf = f.name
                    got.append((_relf, no, line.strip()[:90]))
            _facts_put("rc_wording_v2", key, sig, st.st_mtime_ns, got, gate_cache)
        bad.extend(got)
    gate_cache.facts_flush()
    return bad


# ------------------------------------------------------------------ 规则 4
def check_entry_convention(here: Path, only=None):
    """`def main():` 且紧后函数体（2KB 窗口）内摸 sys.argv → 无法脱离进程测试。

    `only`（2026-12-15）：提交期只关心**本次新增**的文件；给名字列表时只读这些，
    判据一字未改。
    """
    if not (here / "run.py").exists():
        return Skipped("无 run.py：入口契约不适用")
    hits = []
    # `only`（2026-12-15）：提交期只关心**本次新增**的文件，而这里原来把全仓 586 个 .py
    # 读一遍再交给调用方 `if n in newf` 过滤——1.5s 里 99% 是读完就扔。
    # 判据一个字没改，只是不再算用不上的那些。
    # 2026-12-20：默认也走规范脚本口径（根级 + 族 + 分层），不再只看根级 10 件。
    cand = ([here / n for n in sorted(only)] if only is not None
            else list(_canonical_py(here)))
    # 2026-12-17：读 591 个根级脚本≈1.3s（本机单次 open ~2ms）。按文件挂 racy 缓存，
    # 未改文件只花 stat 费。判据不变。
    from infrastructure.ci import gate_cache
    _pending = []

    def _rel(p):
        try:
            return p.relative_to(here).as_posix()
        except ValueError:
            return p.name

    for p in cand:
        if p.name == "toollint.py" or not p.is_file():
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        key = str(p.resolve())
        sig = (st.st_mtime_ns, st.st_size)
        got = _facts_get("entry_conv_v2", key, sig, st.st_mtime_ns, gate_cache)
        if got is None:
            _pending.append((p, st, key, sig))
        elif got:
            hits.append(_rel(p))
    if _pending:
        for p, st, key, sig in _pending:
            t = p.read_text(encoding="utf-8", errors="replace")
            m = re.search(r"^def main\(\):\s*$", t, re.M)
            hit = bool(m and re.search(r"sys\.argv", t[m.end():m.end() + 2000]))
            _facts_put("entry_conv_v2", key, sig, st.st_mtime_ns, hit, gate_cache)
            if hit:
                hits.append(_rel(p))
        gate_cache.facts_flush()
    return hits


# ------------------------------------------------------------------ 规则 4b
_BANNER_PRINT_RE = re.compile(r'print\s*\(\s*"(?P<w>[A-Z][A-Z0-9_]{2,})\s')


def _stmt_text(lines, i):
    """第 i 行（1 基）开始的 print 语句原文：按括号配平吃到收口，别按固定行窗猜。

    固定 ±3 行窗会把「后面某行的 print(..., file=sys.stderr)」也算进本行，stdout 横幅
    因此被误判成 stderr 而漏报（2026-12-09 自测第一版就吃了这个亏）。
    """
    txt = lines[i - 1]
    bal = txt.count("(") - txt.count(")")
    j = i
    while bal > 0 and j < len(lines):
        txt += lines[j]
        bal += lines[j].count("(") - lines[j].count(")")
        j += 1
    return txt


def check_visible_banner(here: Path, only=None):
    """判词横幅的 print 首字面量必须落在台账 digest 关键词里，否则终端看不到它。

    2026-12-09 实撞：bind_gate 里 `AUTOSEC …` 打出来了，`run.py bindgate` 终端却只有
    GATE 一行——`run()` 的 keep 摘要只放行 `DIGEST` 关键词，非白名单前缀等于没打。
    关键词不另抄名单，直接取 `rigcheck_tools.TOOLS` 的 digest（与 run.py 同源）；
    只扫「首字面量是 `AAAA␠`」的 print（判词横幅形态），stderr 与调试串不罚。
    """
    try:
        import rigcheck_tools
    except Exception:
        return []
    hits = []
    for m in sorted(rigcheck_tools.TOOLS.values(), key=lambda x: str(x.get("file"))):
        if only and str(m.get("file")) not in only:
            continue
        keep = m.get("digest") or ()
        f = here / str(m.get("file") or "")
        if not keep or m.get("file") in (None, "") or not f.is_file():
            continue
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        for i, ln in enumerate(lines, 1):
            mm = _BANNER_PRINT_RE.search(ln)
            if not mm:
                continue
            w = mm.group("w").strip()
            if any(w in str(k) for k in keep):
                continue
            if "stderr" in _stmt_text(lines, i):
                continue
            hits.append((str(m.get("file")), i, "「%s」不在 digest %s" % (w, list(keep))))
    return hits


# ------------------------------------------------------------------ 规则 5
_WORK_REF_RE = re.compile(r"\.work/[\w\-./]+\.py")
WORK_RETIRED_MARK = "已随工作区清仓"


def check_docs_work_refs(root: Path):
    """docs/*.md 引用的 `.work/....py`：全树找不到实体 = 文档死路径。

    销账口径与死证据一致（R7-F22 收口）：**自陈退役**即算结清，两处认——
    ① 文档头部写「退役：…已随工作区清仓」，管全文（历史正文不必逐行改）；
    ② 引用所在行写「已随工作区清仓」，管这一条（索引/死路表里的单点引用）。
    脚本随 .work 清仓后不可恢复，但结论留在正文；读者和机器读的是同一句话。

    → (已退役的 ref 数, 仍未自陈的 ref 列表)
    """
    docs_dir = root / "docs"
    if not docs_dir.is_dir():
        return 0, []
    retired, stale = set(), set()
    for f in sorted(docs_dir.glob("*.md")):
        text = f.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        head = "\n".join(lines[:24])
        doc_declared = "退役" in head and WORK_RETIRED_MARK in head
        for line in lines:
            for ref in _WORK_REF_RE.findall(line):
                # 引用形如 <资产>/.work/....；逐资产目录试拼一遍
                found = any((root / a / ref).exists() for a in os.listdir(root) if (root / a / ".work").is_dir())
                if found:
                    continue
                declared = doc_declared or WORK_RETIRED_MARK in line
                (retired if declared else stale).add(ref)
    # 同一 ref 只要有一篇/一行自陈过就算销账：索引页/旧文重复引用同一脚本是常态
    return len(retired), sorted(stale - retired)


# ------------------------------------------------------------------ 规则 21
DOCS_REF_RE = re.compile(
    r"docs/((?:decisions/|critiques/|vrm-tutorial/)?(?:ADR-\d+|\d{2,4})(?:/[A-Za-z0-9]+)?)")
_SKIP_REF_PREFIX = ("decisions/", "critiques/", "vrm-tutorial/")


def _doc_ids(docs: Path) -> set:
    """主仓 docs 树里的三位/四位编号集合（文件名前缀，到第一个 - _ . 为止）。"""
    ids = set()
    for p in docs.rglob("*.md"):
        m = re.match(r"(\d{2,4})[-_.]", p.name)
        if m:
            ids.add(m.group(1))
        elif re.fullmatch(r"\d{2,4}\.md", p.name):
            ids.add(p.name[:-3])
    return ids


def check_docs_refs(root: Path, here: Path):
    """工具仓注释里引用的 `docs/NNN`：主仓找不到 = 跨仓引用漂移（ADR-005 选项 A 的机器检查）。

    为什么要有（ADR-005 背景 1）：工具仓注释引主仓 docs 编号，主仓改号/改名时没人管，
    漂移是常态（`docs/130` 实际是 `138`，人工核对才发现）。两仓分治下 docslint 只查主仓
    内部互引，跨仓这一半一直是裸奔；这条规则把它补上。

    口径（都是为了不误报，误报一次这条规则就会被关掉）：
      - 只扫 `_rigcheck/*.py` 的**非测试件**：`test_*.py` 里的 `docs/9NN-x.md` 是合成夹具；
      - `docs/173/174` 这种「一句话写两号」按 `/` 拆开分别判；
      - `docs/ADR-00X` 去 `docs/decisions/` 里按前缀找；
      - `docs/142/E7` 这类子项编号不在文件名里，判不了就放过（只判到节号为止）；
      - 找不到主仓 `docs/` 返回 None = 无法判定，**不是通过**（工具仓单独 checkout 属正常）。
    """
    docs = root / "docs"
    if not docs.is_dir():
        return None
    ids = _doc_ids(docs)
    dec = docs / "decisions"
    adrs = {p.name for p in dec.glob("*.md")} if dec.is_dir() else set()
    bad = []
    for p in _canonical_py(here):
        if p.name.startswith("test_"):
            continue
        for no, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for m in DOCS_REF_RE.finditer(line):
                ref = m.group(1)
                if ref.startswith(_SKIP_REF_PREFIX):
                    ref = ref.split("/", 1)[1]
                cands = [ref]
                if "/" in ref and all(re.fullmatch(r"[A-Za-z0-9]+", c) for c in ref.split("/")):
                    cands = ref.split("/")      # 173/174 这类双号缩写
                for c in cands:
                    if c.startswith("ADR-"):
                        ok = any(c in name for name in adrs)
                    elif re.fullmatch(r"\d{2,4}", c):
                        ok = c in ids
                    else:
                        continue                # 142/E7：节号/子项，判不了就不报
                    if not ok:
                        try:
                            _relp = p.relative_to(here).as_posix()
                        except ValueError:
                            _relp = p.name
                        bad.append((_relp, no, c))
    return bad


# ------------------------------------------------------------------ 规则 6
NONGBK = "✓⚠→❌✅✗"
BPY_RE = re.compile(r"^\s*(import .*\bbpy\b|from mathutils)", re.M)


PRINT_RE = re.compile(r"\b(?:print|sys\.stdout\.write)\s*\((?:[^()]|\([^()]*\))*\)", re.S)



def check_stdio_guard(here: Path, only=None):
    """纯 Python 直跑件（有 `__main__` 入口）打印 GBK 之外的符号 → 必须兜底 stdout 编码。

    成因（docs/143 修复 #6、docs/146 §四-2）：`python _rigcheck\\x.py | tail` 时子进程 stdout
    按 locale（本机实测 cp936，且 `python -I` 会连脚本目录一并摘掉，别指望环境变量）编码，
    `✓/⚠/→` 不在 GBK 里 → UnicodeEncodeError 直接把工具打断。
    Blender 侧脚本（import bpy）不在名单里：它们的输出走 Blender 自己的 stdio。"""
    hits = []
    # 2026-12-17：同 rc-wording，读全根级 591 件；按文件挂 racy 缓存，命中不读盘。
    from infrastructure.ci import gate_cache
    _dirty = False
    if only is not None:
        cand = []
        for name in sorted(only):
            q = here / name
            if q.is_file() and q.suffix == ".py":
                cand.append(q)
            else:
                cand.extend(_canonical_py(here, {name}))
        cand = sorted(set(cand))
    else:
        cand = _canonical_py(here)
    for p in cand:
        if p.name == "toollint.py":
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        key = str(p.resolve())
        sig = (st.st_mtime_ns, st.st_size)
        got = _facts_get("stdio_guard_v2", key, sig, st.st_mtime_ns, gate_cache)
        if got is None:
            t = p.read_text(encoding="utf-8", errors="replace")
            hit = False
            # 「有 __main__ 入口」要认**真正的入口块**，不是文件里出现过这个字符串——
            # 讲这条规则的模块（toollint_rules.py 的 docstring 引用了 `if __name__ == "__main__":`）
            # 会被子串判据误判成直跑件（R38 新规则接入时实测）。
            if re.search(r"(?m)^if\s+__name__\s*==", t) and any(c in t for c in NONGBK):
                # 只认**真的打印出去**的 GBK 外字符：注释/断言里的 →×✓ 不会进 stdout
                # （2026-12-06 假红：test_clav_yoke.py 的注释写「z=0.70 切一刀 → 24.98×」被当成直跑打印）
                if any(c in m.group(0) for m in PRINT_RE.finditer(t) for c in NONGBK):
                    if not BPY_RE.search(t) and "ensure_utf8_stdio" not in t and "reconfigure(" not in t:
                        hit = True
            got = hit
            _facts_put("stdio_guard_v2", key, sig, st.st_mtime_ns, got, gate_cache)
            _dirty = True
        if got:
            try:
                hits.append(p.relative_to(here).as_posix())
            except ValueError:
                hits.append(p.name)
    if _dirty:
        gate_cache.facts_flush()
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
           "breakdown": {}, "n_tools": 0, "n_scripts": 0, "error": ""}
    if not (here / "run.py").exists():
        # 别人的仓没有 run.py（本仓入口在 `_rigcheck/`）：这套契约对他不成立。
        # 跳过并说明，别抛异常冒充「没判」（hello-3dneko 实测 FileNotFoundError → rc=2）。
        res["skipped"] = "无 run.py：入口契约不适用"
        return res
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

    run_py = here / "infrastructure" / "registry" / "cli_parser.py"
    # 子命令表的唯一实现在 subcommands.py（2026-12-11，D-04）：这里此前自带一份正则，
    # 不认连字符 → `rebuild-lian` 这种真子命令被判成「不是子命令」，而 run.py 里另一份
    # 正则的写法还不一样。两份判据互相打脸时，红绿都不再是信息。
    from infrastructure.registry import subcommands
    for name, m in tools.items():
        ok, why = subcommands.check(m.get("entry"), run_py)
        if not ok:
            res["bad_entry"].append(f"{name} → {m.get('entry')!r}：{why}")

    scripts = _scripts(here)
    res["n_scripts"] = len(scripts)
    tool_stems = {Path(m["file"]).stem for m in tools.values()}   # 族目录下 file 带子路径，统一取词干
    refs = _script_refs(here)
    orphans_all = []
    for stem in scripts:
        if stem in tool_stems or stem == "rigcheck_tools":
            continue
        referenced_elsewhere = any(stem in ms for src, ms in refs.items() if src != stem)
        if not referenced_elsewhere:
            orphans_all.append(stem)
    res["unreferenced"] = len(orphans_all)
    # R40 复核：「未收编 112」不是 112 个「没有入口」——测试件有 selftest、viewer 检查有 CLI、
    # Blender 侧脚本靠 `-b --python` 跑。按「实际怎么跑」五分，只有 lib 才是真无入口。
    kinds = {"test": 0, "viewer": 0, "blender": 0, "cli": 0, "lib": 0, "missing": 0}
    for stem in orphans_all:
        kinds[_entry_kind(here, stem)] += 1
    res["breakdown"] = kinds
    # 只把「名字套着另一个脚本」的列出来——真正值得人看的重复/包装器气味（如 anim_probe_glb ⊃ anim_probe）。
    # R17-F2：双向前缀——基名在前的变体（xyz_probe 包装 probe）同样算候选，别只认「基名+后缀」一种命名。
    stems = set(scripts)
    for stem in orphans_all:
        for other in stems:
            if other != stem and len(other) >= 4 and (stem.startswith(other) or other.startswith(stem)):
                res["dup_candidates"].append(f"{stem}（疑似 {other} 的变体/副本）")
                break
    from infrastructure.ci import gate_cache
    gate_cache.facts_flush()
    return res


# ------------------------------------------------------------------ 规则 15
# 词表归一在 rigcheck_tools：以前这里写死两个字符串，runner="blender" 的 5 个件就这样漏检了
BLENDER_KINDS = ("blender_file", "blender_script")


# 同一文件在本进程里被三条规则各问一遍（blender-dep / blender-bypass / 台账），
# 每次都是 read_text + ast.parse。2026-12-13 实测 blender-dep 的 9.2s 里 8s 是重复解析。
_BPY_CACHE: dict = {}
_BPY_TOP_CACHE: dict = {}


def _file_sig(path) -> tuple | None:
    """文件指纹（路径, mtime_ns, size）；拿不到 stat 时返回 None = **不许缓存**。

    为什么必须带指纹（2026-12-13）：只按路径做 key 的缓存，在同一进程里
    「读→改文件→再读」会拿回旧结论。`_TREES`、判据缓存、`_BPY_CACHE` 全部踩过。
    负缓存尤其危险：文件当时不存在被记成 False，后来出现了也永远 False。
    """
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (str(path), st.st_mtime_ns, st.st_size)


def _imports_bpy(path: Path) -> bool:
    # 2026-12-08 根修：口径并入 `fastast.uses_bpy`（AST 真 import + runpy 包装器回退，
    # 含 12-02 的 glb_probe 注记），与 script_kind/_entry_kind 同源，不再各扫各的全文。
    key = _file_sig(path)
    if key is not None and key in _BPY_CACHE:
        return _BPY_CACHE[key]
    try:
        raw = path.read_bytes()
    except OSError:
        return False          # 读不到：不写缓存（负缓存会让"文件后来出现"永远 False）
    # 负向快筛：全文没有 `bpy` 也没有 `runpy` 三个字母，就不可能有 import bpy 节点，
    # 也不走 runpy 包装器回退（uses_bpy 对 `import runpy` 直接判 True）。
    # 541 件里 289 件能这样跳过 parse——不是近似，是「连字面都没有」的必否。
    if b"bpy" not in raw and b"runpy" not in raw:
        if key is not None:
            _BPY_CACHE[key] = False
        return False
    v = fastast.uses_bpy(raw.decode("utf-8", "replace"), str(path))
    if key is not None:
        _BPY_CACHE[key] = v
    return v


def _imports_bpy_top(path: Path) -> bool:
    """顶层口径（`fastast.uses_bpy_top`）：runner 说「不开 Blender」= 被进程内 import 时不碰
    bpy；函数内延迟 import 是双模安全写法，不算分叉（2026-12-12 分层修）。"""
    key = _file_sig(path)
    if key is not None and key in _BPY_TOP_CACHE:
        return _BPY_TOP_CACHE[key]
    try:
        raw = path.read_bytes()
    except OSError:
        return False          # 同上：负结果不缓存
    if b"bpy" not in raw:      # 顶层口径不看 runpy（只在模块 body 找 import bpy）
        if key is not None:
            _BPY_TOP_CACHE[key] = False
        return False
    v = fastast.uses_bpy_top(raw.decode("utf-8", "replace"), str(path))
    if key is not None:
        _BPY_TOP_CACHE[key] = v
    return v


def _bpy_via_local_import(path: Path, here: Path, _seen=None) -> bool:
    """声明 blender_* 的薄壳入口：自身不 import bpy，但 import 的族内模块碰 bpy。

    2026-12-19 语义口径补洞：# 实测 anim_ik_walk → anim_ik_gait、anim_probe_nonla →
    anim_probe 两处薄壳被报「声明 blender_script 却不碰 bpy」。这是静态分析只看本文件
    的假阳性——它们用 `blender -b --python` 起，是因为被委托模块要 bpy；改成 runner=py
    反而会在进程内 import 当场炸。这里沿本地 import 闭包（AST Import/ImportFrom）递归
    确认依赖，不按文件名白名单豁免。只用于「已声明要 Blender」的方向，不放宽反向检查。
    """
    if _seen is None:
        _seen = set()
    try:
        key = path.resolve()
    except OSError:
        key = path
    if key in _seen:
        return False
    _seen.add(key)
    try:
        tree = fastast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return False
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                mods.add(a.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                mods.add(node.module)
            if node.level:
                # `from . import anim_probe` 这类相对导入：模块名在 names 里
                for a in node.names:
                    mods.add(a.name)
    if not mods:
        return False
    try:
        import registry
        by_stem = {q.stem: q for q in registry.script_paths(here)}
    except Exception:  # noqa: BLE001
        by_stem = {q.stem: q for q in here.rglob("*.py") if ".git" not in q.parts}
    for raw in mods:
        names = [raw, raw.split(".")[-1]]
        q = None
        for n in names:
            q = by_stem.get(n)
            if q is not None:
                break
        if q is None or q.resolve() == key:
            continue
        if _imports_bpy(q) or _bpy_via_local_import(q, here, _seen):
            return True
    return False


def _self_spawns_blender(path: Path) -> bool:
    """双模脚本：py 宿主，但自己把**同一个文件**交给 `blender -b … -P <本文件>` 跑内部模式（2026-12-11）。

    为什么需要这条：`coverage_lian` 型脚本外层是普通 python（编排、读 asset.json、出表），
    内层用 `subprocess` 起 `blender -b --factory-startup -P __file__ -- --facts` 采集事实。
    它的 `import bpy` 只在内部模式里执行，`runner="py"` 是**对的**；按「碰 bpy 就必须
    runner=blender_*」硬比，会把正确声明判成分叉（实测就是这么被误报的）。
    反过来，判据不能退化成白名单——**缺了这处 spawn 就照样落回分叉**，所以只认结构。

    AST 判据（与 fastast / subcommands 同源口径，不靠正则）：文件里有 spawn
    （`subprocess.*` 或 `run_capture(...)`），且把**本文件**交给 Blender：
    - 旧写法：list 字面量含 `-P`/`--python` 常量与 `__file__`（或本文件名常量）；
    - 统一写法：`blender_argv(blender, <本文件>, ...)`（脚本参数可传 `script=`）。
    **不要求 spawn 与调用在同一行**；只传别人的文件/脚本不算双模。
    """
    try:
        tree = fastast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError):
        return False

    def _refers_to_self(expr):
        for x in ast.walk(expr):
            if isinstance(x, ast.Name) and x.id == "__file__":
                return True
            if isinstance(x, ast.Constant) and isinstance(x.value, str) and x.value == path.name:
                return True
        return False

    has_spawn = False
    has_self_call = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        fname = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
        base = fn
        while isinstance(base, ast.Attribute):
            base = base.value
        if isinstance(base, ast.Name) and base.id == "subprocess":
            has_spawn = True
        if fname in ("run_capture", "run_capture_utf8"):
            has_spawn = True
        if fname == "blender_argv":
            script_arg = node.args[1] if len(node.args) >= 2 else None
            for kw in node.keywords:
                if kw.arg == "script":
                    script_arg = kw.value
            if script_arg is not None and _refers_to_self(script_arg):
                has_self_call = True
    if not has_spawn:
        return False
    if has_self_call:
        return True
    for node in ast.walk(tree):
        if not isinstance(node, ast.List):
            continue
        has_p = any(isinstance(e, ast.Constant) and e.value in ("-P", "--python") for e in node.elts)
        # `-P` 后跟的常是 `os.path.abspath(__file__)` 而不是裸 `__file__`：按元素递归找
        has_file = any(_refers_to_self(e) for e in node.elts)
        if has_p and has_file:
            return True
    return False


def check_family_health(here: Path):
    """规则 35：族目录件的「迁移卫生」+ 未定义名（硬）。

    三条判据，全部来自 2026-12-12 的真实事故，不是假想：

    ① 引导块重复：同一文件出现 ≥2 段 `import os as _os, sys as _sys` —— 迁移脚本对已有
       引导的文件再插一次。冗余但会误导后来者改错那一段。
    ② 引导块在 module docstring **之前**：docstring 于是退化成普通字符串，
       `ast.get_docstring` 返回空，016 里「用途」整列变成「—」（实测 4 例）。
    ③ flake8 F821（未定义名）：迁移按「固定 3 行」删旧引导，吃掉紧随其后的真实 import，
       28 个文件中招（`chain_scan` 丢 `import bpy, sys, json, numpy as np`）。
       **py_compile 全过、其余门禁全绿**——因为多是 bpy 直跑件，破坏只在 Blender 里显形。
       F821 是唯一能在提交前抓到它的静态判据。

    flake8 不可用时跳过（不红）：这是**本仓自带依赖**（`pip install flake8` 已在 setup 里），
    但别人的树没有——拿它判红等于拿错尺子。
    """
    res = {"dup_boot": [], "boot_before_doc": [], "f821": [], "checked": 0,
           "skipped": "", "error": ""}
    try:
        import registry
    except Exception as e:  # noqa: BLE001
        res["error"] = f"无法 import registry：{e}"
        return res
    # 族目录取「覆盖档」而不是严格档：严格档要求目录里**所有** py 都合前缀，
    # 混进 1-2 个杂件就让整族消失。2026-12-13 实测 skirt/ 混入
    # dump_coords.py 与 render_zoom.py（78/80 合前缀），整族掉出判定
    #（2026-12-13 已改名 skirt_dump_coords.py / skirt_render_zoom.py）→
    # family-health 的 checked 从 380 掉到 300，79 个合规件的卫生检查静默消失。
    # 覆盖面必须宽松（过半即纳入），命名是否干净由下面的 stray 单独判。
    fams = [d.name for d in registry.family_dirs(here, include_partial=True)]
    if not fams:
        res["skipped"] = "无族目录：分层尚未开始"
        return res
    res["stray"] = []
    files = []
    for fam in fams:
        pys = [p for p in sorted((here / fam).glob("*.py")) if p.name != "__init__.py"]
        files += pys
        for p in pys:
            if not p.name.startswith(fam + "_"):
                res["stray"].append(f"{fam}/{p.name}")
    # 2026-12-19：族目录只覆盖一级；architecture.json 的分层脚本（tools/…、workflows/…）
    # 同样要过 boot/F821，否则 2093 个子目录脚本里 333+ 件仍逃出视野（已实测抓到 7 处 F821）。
    seen = {p.resolve() for p in files}
    extra = [p for p in _canonical_py(here) if p.resolve() not in seen and p.name != "__init__.py"]
    files += extra
    if not files:
        return res
    import ast as _ast
    from infrastructure.ci import gate_cache
    BOOT = "import os as _os, sys as _sys"
    abs_to_rel = {}
    pending = []
    for p in files:
        rel = str(p.relative_to(here))
        try:
            st = p.stat()
        except OSError:
            continue
        key = str(p.resolve())
        abs_to_rel[key] = rel
        sig = (st.st_mtime_ns, st.st_size)
        got = _facts_get("family_health_v2", key, sig, st.st_mtime_ns, gate_cache)
        if got is None:
            pending.append((p, rel, st, key, sig))
            continue
        if got.get("dup"):
            res["dup_boot"].append(rel)
        if got.get("boot_bad"):
            res["boot_before_doc"].append(rel)
        if got.get("checked"):
            res["checked"] += 1
        res["f821"].extend(got.get("f821") or [])
    if pending:
        # ①② 只对缓存未命中的文件读盘/parse；③ F821 一次 flake8 批量跑这批
        metas = []
        for p, rel, st, key, sig in pending:
            src = p.read_text(encoding="utf-8", errors="replace")
            rec = {"dup": False, "boot_bad": False, "checked": False, "f821": []}
            # 只数**顶格**的：函数内的 `    import os as _os …` 是自包含引导（该函数被单独拷出去跑
            # 时的依赖），不是重复插入。2026-12-12 实测 4 件都是这种合法写法。
            if sum(1 for ln in src.splitlines() if ln.startswith(BOOT)) > 1:
                rec["dup"] = True
                res["dup_boot"].append(rel)
            try:
                tree = fastast.parse(src)
            except SyntaxError:
                metas.append((p, rel, st, key, sig, rec))
                continue
            rec["checked"] = True
            res["checked"] += 1
            doc = _ast.get_docstring(tree)
            if doc:
                boot_at = src.find(BOOT)
                q = '"""' if '"""' in src else "'''"
                doc_end = src.find(q, src.find(q) + 3)
                if 0 <= boot_at < doc_end:
                    rec["boot_bad"] = True
                    res["boot_before_doc"].append(rel)
            else:
                # 2026-12-13：docstring 被引导块顶到第二位后，`get_docstring` 直接返回 None——
                # 旧判据只查「doc 存在但引导插在引号里」，这种最常见的退化反而漏掉。
                # 补一条：module 顶层出现裸字符串表达式但拿不到 docstring = 已经降级成普通字符串。
                for stmt in tree.body:
                    if isinstance(stmt, _ast.Expr) and isinstance(stmt.value, _ast.Constant) \
                            and isinstance(stmt.value.value, str):
                        rec["boot_bad"] = True
                        res["boot_before_doc"].append(rel)
                        break
            metas.append((p, rel, st, key, sig, rec))
        # ③ F821：一次子进程跑这批（逐文件起 flake8 会把秒级门禁拖成分钟级）
        try:
            cp = run_capture(py_argv("-m", "flake8", "--select=F821", "--isolated", "--max-line-length=200", *[str(m[0]) for m in metas]), timeout=180)
        except (OSError, subprocess.SubprocessError):
            res["skipped"] = "flake8 不可用：未定义名判据跳过"
            return res
        if cp.returncode not in (0, 1):        # 1 = 有发现；其它 = 工具本身没跑成
            res["skipped"] = f"flake8 返回 {cp.returncode}：判据跳过"
            return res
        by_rel = {}
        for ln in (cp.stdout or "").splitlines():
            if "F821" not in ln:
                continue
            line = ln.strip()
            path_part = line.split(":", 1)[0]
            try:
                rel = abs_to_rel.get(str(Path(path_part).resolve()), path_part)
            except OSError:
                rel = path_part
            by_rel.setdefault(rel, []).append(line)
        for p, rel, st, key, sig, rec in metas:
            rec["f821"] = by_rel.get(rel, [])
            res["f821"].extend(rec["f821"])
            _facts_put("family_health_v2", key, sig, st.st_mtime_ns, rec, gate_cache)
        gate_cache.facts_flush()
    res["f821"] = sorted(res["f821"])
    return res


def check_public_layer(here: Path):
    """规则 36：隐式公共层不许静默消失 / 退化 / 被切断（2026-12-13）。

    背景是 2026-12-13 的根级盘点：541 件平铺脚本里 146 件「没有台账条目、没有文档、
    但被 ≥2 个脚本 import」。它们不是工具，是公共层。上一轮 28 文件丢 import 的事故
    正落在这个盲区：`py_compile` 过、`toollint` 全绿、355 测试全绿，破坏只在 Blender 里以
    `NameError` 显形。

    登记表是 `rigcheck_tools.PUBLIC_LAYER`，三条判据各拦一种死法：

    ① 登记件在盘上找不到 → 被删 / 被改名 / 被移走却没人改引用。
    ② module docstring 首句 <8 字或为空 → 016 的「用途」列退化。这是 350 件引导块清理时
       踩过的同一种退化（docstring 被顶到引导块后面，`ast.get_docstring` 返回空）。
    ③ 生产扇入 < 登记下界 → 调用方被改掉了。生产扇入**排除 tests 调用者**：只被测试引用的
       库等于已从生产路径摘除（盘点时 94 个「族私有库」里有 85 个是这种假象）。

    扇入只用于**报警**，不用于衡量改善：Murgia 2011 对五个开源系统的实测结论是单次与多次
    重构对 fan-in 的净影响可忽略，当下界指标用会误红。下界取初始测值的 ~50%，只拦腰斩。
    """
    res = {"missing": [], "doc": [], "fanin": [], "checked": 0,
           "skipped": "", "error": ""}
    try:
        import registry
        import rigcheck_tools
    except Exception as e:  # noqa: BLE001
        res["error"] = f"无法 import registry / rigcheck_tools：{e}"
        return res
    table = getattr(rigcheck_tools, "PUBLIC_LAYER", None)
    if not table:
        res["skipped"] = "PUBLIC_LAYER 未登记"
        return res
    try:
        refs = _script_refs(here)
    except Exception as e:  # noqa: BLE001
        res["error"] = f"_script_refs 失败：{e}"
        return res
    fan: dict[str, set] = {}
    for caller, deps in refs.items():
        for d in deps:
            fan.setdefault(d, set()).add(caller)
    import ast as _ast
    for stem, entry in sorted(table.items()):
        role, floor = entry
        p = registry.script_file(here, stem)
        if p is None or not Path(p).exists():
            res["missing"].append(stem)
            continue
        res["checked"] += 1
        try:
            doc = _ast.get_docstring(fastast.parse(p.read_text(encoding="utf-8", errors="replace"))) or ""
        except SyntaxError as e:
            res["doc"].append(f"{stem}: 解析失败（{e.strmsg if hasattr(e, 'strmsg') else e}）")
            continue
        first = (doc.strip().splitlines() or [""])[0].strip()
        if len(first) < 8:
            res["doc"].append(f"{stem}: 首句{'为空' if not first else '过短'}（{first[:30] or '…'}）")
        prod = len({c for c in fan.get(Path(stem).name, ()) if not c.startswith("test_") and c != stem})
        if prod < floor:
            res["fanin"].append(f"{stem}: 生产扇入 {prod} < 登记下界 {floor}（依赖被切断？）")
    # ④ 启动闭包：run.py 顶层 import 的仓内件必须全部登记（2026-12-13）
    # 前三条靠「登记了才检查」，漏掉的是「新增一个启动依赖却没登记」——那件从此是
    # 单点，却没人知道。这条把闭包方向反过来：从 run.py 出发，谁没在表里谁红。
    try:
        boot = _boot_deps(here)
    except Exception as e:  # noqa: BLE001
        res["error"] = f"_boot_deps 失败：{e}"
        return res
    res["boot_n"] = len(boot)
    res["boot_missing"] = sorted(s for s in boot if s not in table and s != "run")
    return res


def _boot_imports_of(here: Path, stem: str):
    """某个脚本**顶层** import 的仓内件（`If`/`Try`/`With` 块内算，函数体内不算）。

    为什么单独量：`run.py` 是唯一入口，它的 module 级 import 就是「开机即依赖」。
    2026-12-13 实测全树 904 件里只有 17 件能被它走到——断供半径 1-2 的那 15 件里，
    扇入低的像 `code_index` 只有 1，可它一坏，run.py 每条子命令全挂。
    """
    import ast as _ast
    import registry
    p = registry.script_file(here, stem)
    if p is None or not Path(p).exists():
        return set()
    try:
        tree = fastast.parse(Path(p).read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return set()
    names: set = set()

    def walk(body):
        for n in body:
            if isinstance(n, _ast.Import):
                names.update(a.name.replace(".", "/") for a in n.names)
            elif isinstance(n, _ast.ImportFrom):
                base = Path(p).relative_to(here).parts[:-n.level] if n.level else ()
                module = "/".join((*base, *(n.module or "").split("."))).rstrip("/")
                if module:
                    names.add(module)
                # Importing a function from a module does not load the root
                # script with the same name. A package can expose submodules.
                if (here / module).is_dir():
                    for a in n.names:
                        child = (Path(module) / a.name).as_posix()
                        if (here / (child + ".py")).is_file():
                            names.add(child)
            elif isinstance(n, (_ast.If, _ast.Try, _ast.With)):
                walk(n.body)
                walk(getattr(n, "orelse", []))
                walk(getattr(n, "finalbody", []))
                for h in getattr(n, "handlers", []):
                    walk(h.body)
    walk(tree.body)
    out = set()
    for n in names:
        q = registry.script_file(here, n)
        if q is None or not Path(q).is_file():
            continue
        if (here / "tests") in Path(q).parents:      # 测试件不是启动依赖
            continue
        out.add(n)
    return out


def _boot_deps(here: Path, depth: int = 2):
    """`run` 的启动闭包（深度 ≤depth）—— 见 `_boot_closure`。"""
    return _boot_closure(here, depth)


def _boot_closure(here: Path, depth: int = 2):
    """`run` 的**启动闭包**：深度 ≤depth 的顶层 import 传递闭包（不含 run 自己）。

    为什么取 2 而不是 1：环 1 的 11 件自己也有顶层 import（`ledger_appended` 被
    `rigcheck_tools` 顶层拉进来，`riglib` 被 `status_scan` 拉进来）。断在环 2 上，
    run.py 一样起不来——闭包必须把这一跳算进去。
    """
    seen = {"run"}
    frontier = {"run"}
    for _ in range(depth):
        nxt = set()
        for s in frontier:
            nxt |= _boot_imports_of(here, s)
        nxt -= seen
        seen |= nxt
        frontier = nxt
    return seen - {"run"}


def check_index_coverage(root: Path, here: Path, *, catalog=None):
    """规则 18：真工具仓校验同仓 Git 目录；旧树才回退到 docs/016。

    文档里一直写着「新脚本没进本表会红（`doctor` 已挂）」，实际没有这条规则——
    实测 278 个脚本里 35 个从未入表（`island_motion_bind` / `xfer_weights` / `smart_*` /
    `arp_*` / `tripo_*` / `redo_*` 与 5 个测试）。**口头纪律 = 没有纪律**，补成硬检：
    脚本名在 016 全文里没有以 `` `x.py` `` 出现过即红，提示去补一行（正文分层，附录 A 承接存量）。
    """
    if catalog is None:
        catalog = _read_catalog(here)
    if catalog is not None:
        return catalog[1]
    res = {"missing": [], "n_scripts": 0, "error": ""}
    cands = sorted((root / "docs").glob("016-*.md"))
    if not cands:
        # 「没有这份文档」≠「规则判失败了」：别人的仓不会长我们的 016。
        res["skipped"] = "无 docs/016-*.md：索引契约不适用"
        return res
    text = "\n".join(c.read_text(encoding="utf-8", errors="ignore") for c in cands)
    named = set(re.findall(r"`([A-Za-z0-9_./-]+\.py)`", text))
    # 族目录分层（2026-12-12）：016 里写 `anim/anim_check.py`，而脚本清单是去前缀的
    # stem（`tracked_stems` 的族目录件与平铺同名同干）——按 basename 对齐，否则整族被判「未覆盖」。
    named |= {n.rsplit("/", 1)[-1] for n in named}
    scripts = [s for s in _scripts(here) if not s.startswith(("tmp_", ".tmp"))]
    res["n_scripts"] = len(scripts)
    res["missing"] = [s + ".py" for s in scripts if s + ".py" not in named]
    return res


def check_blender_dep(here: Path):
    """`TOOLS.runner` 声明 vs 文件到底碰不碰 bpy（R31-F3，接规则 7）。

    runner 是 run.py 的分派依据：`blender_*` 起 `blender -b`，`py`/`module` 走进程内 python。
    两边分叉时「这条命令要不要开 Blender」只能读源码——AGENTS 那句「秒级、不开 Blender」全靠声明。
    `runner=None`（run.py 不直接调用）不判宿主，缺文件由规则 7 报，这里不重复。
    返回 (mismatch, undeclared, n_bpy)；undeclared 只报数——一次性试验件本就无需进编排表（同规则 7 口径）。
    """
    try:
        import rigcheck_tools
    except Exception as e:  # noqa: BLE001
        # 不再返回空：空 = 「0 处分叉」= 合格，而实际一条都没比过。
        raise CheckUnavailable(f"无法 import rigcheck_tools（{type(e).__name__}: {e}）") from e
    bpy_files = [p.relative_to(here).as_posix() for p in _canonical_py(here) if _imports_bpy(p)]
    mismatch, declared = [], set()
    for name, m in rigcheck_tools.TOOLS.items():
        f = here / m["file"]
        runner = m.get("runner")
        try:
            kind = rigcheck_tools.runner_kind(m)
        except ValueError as e:
            # 未知 runner = 这一条「碰不碰 bpy」根本比不了。按仓库铁律不能让异常裸奔成 traceback
            # （退出码会变成 1，读起来像「有违规」，实际是「没跑成」）：转 CheckUnavailable → rc=2。
            # 2026-12-11 实测：data 那条就让本规则在最后一步崩掉，前面二十几条白跑。
            raise CheckUnavailable(
                f"台账 {name} 的 runner={runner!r} 无法识别：{e}"
                "（要么在 rigcheck_tools.ALIASES 补别名，要么把值改对）") from e
        if kind == "none" and runner is None:
            continue                                   # 明确「run.py 不直接调」的遗留摘要
        if not f.is_file():
            continue
        declared.add(m["file"])
        want_blender = rigcheck_tools.is_blender(m)
        # 两个方向的口径不同：声明「不开 Blender」用顶层口径（函数内延迟 import 安全）；
        # 声明 blender_* 用宽松口径（只在某个分支/函数里碰 bpy 也是要开 Blender 的）。
        host_bpy = _imports_bpy(f) if want_blender else _imports_bpy_top(f)
        if want_blender and not host_bpy and _bpy_via_local_import(f, here):
            host_bpy = True
        if host_bpy != want_blender:
            # 双模例外（2026-12-11）：py/module 宿主但自己 spawn blender 跑同一文件 ——
            # 声明「不开 Blender」说的是外层进程，内层那台由脚本自己起，不算分叉。
            if host_bpy and kind in ("python", "module") and _self_spawns_blender(f):
                continue
            mismatch.append((name, runner, host_bpy))
    undeclared = [n for n in bpy_files if n not in declared]
    return mismatch, undeclared, len(bpy_files)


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
    for p in _canonical_py(here):
        if p.name in ("toollint.py", "riglib.py"):
            continue
        src = p.read_text(encoding="utf-8", errors="replace")
        if not any(k in src for k in SAVE_KEYS):
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)   # 脚本里的老式转义别刷屏
                tree = fastast.parse(src)
        except SyntaxError:
            continue
        for node in fastast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", None)
            if name != "clear_pose":
                continue
            km = next((k for k in node.keywords if k.arg == "keep_mode"), None)
            keeps = km is not None and isinstance(km.value, ast.Constant) and km.value.value is True
            if not keeps:
                try:
                    _relp = p.relative_to(here).as_posix()
                except ValueError:
                    _relp = p.name
                hits.append((_relp, node.lineno,
                             (ast.get_source_segment(src, node) or "clear_pose(...)")[:70]))
    return hits


VIEWER_CONTRACT = Path("defect_viewer") / "js" / "readout_contract.js"


# 探针源码里的 glTF 语义名（大写蛇形但不是判据码），AST 收集时要剔除。
_PEEK_CODE_NOISE = {"POSITION", "TEXCOORD_0"}


def _peek_codes(here: Path, rel: str):
    """从探针脚本源码收集它输出的判据码（大写蛇形字符串字面量）。

    2026-12-02 收口（docs/213 同族）：UV/贴图三问的 code 集合此前只活在探针的 if/else 里，
    前端处置表（configs.js 的 UV_DISPOSE/TEX_DISPOSE）手抄一份、app.js 再手抄两份 REV 字符串——
    加一个码忘一处 = 页面静默给「绿 + 不必动」（SPREAD 就是已死的抄漏实证）。
    用 AST 读源码而不是 import 模块：探针 import 有副作用风险，lint 必须秒级、零 import。
    """
    import ast
    import registry
    tree = fastast.parse(registry.script_file(here, rel).read_text(encoding="utf-8", errors="replace"))
    found = set()
    for node in fastast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            v = node.value
            if re.fullmatch(r"[A-Z][A-Z0-9_]{1,}", v) and v not in _PEEK_CODE_NOISE:
                found.add(v)
    return found


def _peek_rev(here: Path, rel: str) -> str:
    """探针脚本自记的 REV 常量（只读源码取字面量，不 import）。"""
    import registry
    m = re.search(r'^REV\s*=\s*"([^"]+)"',
                  registry.script_file(here, rel).read_text(encoding="utf-8", errors="replace"), re.M)
    if not m:
        raise SystemExit(f"toollint: {rel} 缺 REV 常量，生成件无法渲染")
    return m.group(1)


def render_viewer_contract(here: Path) -> str:
    """把 rigcheck_util 的判据值渲染成前端 ES module。

    2026-12-01 收敛：此前 configs.js 手抄一份 UV 阈值 + FLAG_SPEC，靠两条 mirror lint 比对；
    现在只保留生成件，configs.js 从它 import，显示色留在 configs.js 的 FLAG_STYLE（按 code 合并）。
    真源仍只有 rigcheck_util 一处；改判据后跑 `python _rigcheck/toollint.py --write-viewer-contract`。

    2026-12-02 扩容：UV/贴图判据码集合与两个 REV 指纹的真源在探针脚本
    （glb_uv_peek / glb_texture_peek），由 _peek_codes/_peek_rev 从源码收集后一并导出。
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
        "// Source of truth: _rigcheck/rigcheck_util.py (UV_* / RATIO_BAND_* / BAND_* / FLAG_SPEC /"
        " BUDGET_TIERS / BONES_MIN / GATE_HEIGHT_RATIO);\n"
        "// _rigcheck/glb/glb_uv_peek.py / _rigcheck/glb/glb_texture_peek.py (UV_CODES / TEX_CODES / UV_REV / TEX_REV).\n"
        "// 前端判据值只从这里 import；显示用色在 configs.js 的 FLAG_STYLE，按 code 合并。\n"
        f"export const UV_BLUR_PX_PER_M = {ru.UV_BLUR_PX_PER_M};\n"
        f"export const UV_AMPLE_PX_PER_M = {ru.UV_AMPLE_PX_PER_M};\n"
        f"export const UV_OVER_PX_PER_M = {ru.UV_OVER_PX_PER_M};\n"
        f"export const UV_ISLAND_GATE = {ru.UV_ISLAND_GATE};\n"
        f"export const GATE_HEIGHT_RATIO = {ru.GATE_HEIGHT_RATIO};\n"
        f"export const BONES_MIN = {ru.BONES_MIN};\n"
        f"export const RATIO_BAND_SMOOTH = {ru.RATIO_BAND_SMOOTH};\n"
        f"export const RATIO_BAND_DOABLE = {ru.RATIO_BAND_DOABLE};\n"
        f"export const RATIO_BAND_HARD_SPLIT = {ru.RATIO_BAND_HARD_SPLIT};\n"
        "export const BUDGET_TIERS = " + json.dumps(ru.BUDGET_TIERS, ensure_ascii=False) + ";\n"
        "export const BAND_EDGES = [" + ", ".join(str(x) for x in ru.BAND_EDGES) + "];\n"
        "export const BAND_NAMES = [" + ", ".join(json.dumps(n, ensure_ascii=False) for n in ru.BAND_NAMES) + "];\n"
        "export const FLAG_SPEC = [\n" + flags + ",\n];\n"
        "export const UV_CODES = [" + ", ".join(json.dumps(c) for c in sorted(_peek_codes(here, "glb_uv_peek.py"))) + "];\n"
        "export const TEX_CODES = [" + ", ".join(json.dumps(c) for c in sorted(_peek_codes(here, "glb_texture_peek.py"))) + "];\n"
        f"export const UV_REV = {json.dumps(_peek_rev(here, 'glb_uv_peek.py'))};\n"
        f"export const TEX_REV = {json.dumps(_peek_rev(here, 'glb_texture_peek.py'))};\n"
    )


def write_viewer_contract(here: Path) -> Path:
    p = here / VIEWER_CONTRACT
    p.write_text(render_viewer_contract(here), encoding="utf-8")
    return p


# 判据常量的「名字形状」：含这些词根的声明 = 判据值，右边必须是引用生成件，不许写数字。
# 只按名字不按值——`200` 在前端还出现在 top-seam 默认值、5,200 这类文案里，按值锁会误伤。
_JUDGE_NAME_DECL = re.compile(
    r"(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*"
    r"(?:GATE|ISLAND|BONES_MIN|BUDGET|RATIO_BAND)[A-Za-z0-9_$]*)\s*=\s*-?[\d.]"
)
# 少数判据值前端是**裸字面量**用的（没有名字），只能按值锁；先实测过误伤面再往里加。
_JUDGE_VALUE_LOCKS = (
    (r"(?<![\d.,])80000\b", "BUDGET_TIERS.pc.tri"),
    (r"80,000", "BUDGET_TIERS.pc.tri（文案也别写死，用 ${} 取常量）"),
    # 处置标签数组：app.js 曾抄两份，改 FLAG_SPEC.action 措辞时静默漏项（现由 configs.js 派生）
    (r"'回生成端补面'\s*,\s*'本地翻法线'", "PART_ACTION_LABELS（configs.js 从 FLAG_SPEC 派生）"),
    # UV/贴图读数 REV：app.js 曾手抄 '2026-12-01b'/'2026-12-01a' 两份，探针升 REV 不重生成契约就静默失配
    # （2026-12-02 收口：值改由生成件 UV_REV/TEX_REV 导出，字面量再现即红）
    (r"const\s+(?:UV|TEX)_REV_EXPECT\s*=\s*['\"]", "UV_REV / TEX_REV（生成件从探针 REV 导出）"),
)


def _contract_names(here: Path):
    """生成件里导出的常量名（守卫按这个名字集判定「该 import 而不是声明」）。"""
    p = here / VIEWER_CONTRACT
    if not p.is_file():
        return set()
    return set(re.findall(r"export const ([A-Za-z0-9_$]+)", p.read_text(encoding="utf-8", errors="replace")))


def _viewer_duplicate_guards(cfg: str, here: Path, fname: str = "configs.js"):
    """前端文件必须 import 生成件，且不许再手写判据值/判据表。

    放行两种合法形态：UV 三值纯 re-export（export { … } from 或 export const X = X 均不出现字面量）；
    FLAG_SPEC 允许 `export const FLAG_SPEC = FLAG_SPEC_JUDGE.map(...)` —— 这是按 code 合并显示色的
    派生，不是手写判据表。判据 = 右边引用了 import 进来的 FLAG_SPEC_JUDGE；若右边是 `[` 字面量数组
    则仍是手抄，红。

    2026-12-01 补：守卫原先只扫 configs.js 且名字白名单写死，app.js 的 `UV_GATE_ISLAND = 200`
    与裸 `80000` 因此一路绿（docs/213）。现在按「名字形状 + 值锁」两条通吃，且调用方逐个传文件。
    """
    bad = []
    if fname == "configs.js" and "from './readout_contract.js'" not in cfg:
        bad.append(("configs.js", "未从 readout_contract.js import", "加 import"))
    exported = _contract_names(here)
    code = re.sub(r"/\*.*?\*/", "", re.sub(r"^[\t ]*//.*$", "", cfg, flags=re.M), flags=re.S)
    for m in _JUDGE_NAME_DECL.finditer(code):
        name = m.group(1)
        how = f"改 import 生成件的 {name}" if name in exported else "改 import 生成件的同源常量"
        bad.append((f"{fname}.{name}", "判据常量写成数字字面量", how))
    for pat, src_name in _JUDGE_VALUE_LOCKS:
        if re.search(pat, code):
            bad.append((fname, f"裸写判据值（{src_name} 的手抄）", f"import 后引用 {src_name}"))
    for name in ("UV_BLUR_PX_PER_M", "UV_AMPLE_PX_PER_M", "UV_OVER_PX_PER_M",
                 "RATIO_BAND_SMOOTH", "RATIO_BAND_DOABLE", "RATIO_BAND_HARD_SPLIT",
                 "BAND_EDGES", "BAND_NAMES"):
        # BAND_* 是数组/文本，不是数字字面量；按生成件原文逐字比对。
        if name.startswith("BAND_"):
            continue
        # 手写数值（= 数字字面量）才算漂移；re-export / 引用生成件不算
        if re.search(rf"export const {name}\s*=\s*-?\d", cfg):
            bad.append((f"{fname}.{name}", "仍有手写数值", "删掉，改 import/re-export"))
        elif re.search(rf"\b{name}\s*=\s*-?\d", cfg):
            bad.append((f"{fname}.{name}", "顶层另有手写数值赋值", "只允许 import/re-export 生成件"))
    for name in ("BAND_EDGES", "BAND5"):
        if re.search(rf"export const {name}\s*=\s*\[", cfg):
            bad.append((f"{fname}.{name}", "仍有手写身高带阈值表", "删掉字面量，改从生成件 import"))
    m = re.search(r"export const FLAG_SPEC\s*=\s*", cfg)
    if m:
        tail = cfg[m.end():m.end() + 40].lstrip()
        if not tail.startswith("FLAG_SPEC_JUDGE"):
            bad.append((f"{fname}.FLAG_SPEC", "仍有手写判据表",
                        "删掉字面量，改 FLAG_SPEC_JUDGE.map(…) 合并显示色"))
    return bad


def _uv_mirror_items(ru):
    """uv-mirror 比对的镜像项：返回 (标量项, 原文比对项)。

    两道检查共用这一份清单（比对 + 打印计数），别在别处再抄一遍名字表——
    上一版把「8 个镜像值」写死在 print 里，扩容两次后那句话就成了假话。
    """
    import json
    scalars = (("UV_BLUR_PX_PER_M", ru.UV_BLUR_PX_PER_M),
               ("UV_AMPLE_PX_PER_M", ru.UV_AMPLE_PX_PER_M),
               ("UV_OVER_PX_PER_M", ru.UV_OVER_PX_PER_M),
               ("UV_ISLAND_GATE", ru.UV_ISLAND_GATE),
               ("BONES_MIN", ru.BONES_MIN),
               ("RATIO_BAND_SMOOTH", ru.RATIO_BAND_SMOOTH),
               ("RATIO_BAND_DOABLE", ru.RATIO_BAND_DOABLE),
               ("RATIO_BAND_HARD_SPLIT", ru.RATIO_BAND_HARD_SPLIT),
               # 0.009 是小数：比 float，别按 int 截断
               ("GATE_HEIGHT_RATIO", ru.GATE_HEIGHT_RATIO))
    literals = (("BUDGET_TIERS", json.dumps(ru.BUDGET_TIERS, ensure_ascii=False)),
                ("BAND_EDGES", "[" + ", ".join(str(x) for x in ru.BAND_EDGES) + "]"),
                ("BAND_NAMES", "[" + ", ".join(json.dumps(n, ensure_ascii=False) for n in ru.BAND_NAMES) + "]"))
    return scalars, literals


def check_uv_threshold_names(here: Path):
    """本闸实际比对的镜像值名（打印用，勿写死数量）。"""
    import rigcheck_util as ru
    scalars, literals = _uv_mirror_items(ru)
    return [n for n, _ in scalars] + [n for n, _ in literals]


def check_uv_threshold_mirror(here: Path):
    """9. 判据值单源（docs/195 + docs/213）：生成件 readout_contract.js 必须等于 rigcheck_util，
    且任何 viewer 源里不许再出现判据字面量。

    判据单源是 rigcheck_util；前端不再手抄，只 import 生成件。
    没有这道闸时生成件会悄悄过期，页面就会用一套阈值给读数上色、探针用另一套——195 修过一次
    「热区按相对中位数、分色图按绝对值」的对撞，别让它以「生成件过期」的形式复发。

    镜像值清单在 _uv_mirror_items（唯一一处），打印数量也从它算，别在 print 里写死「N 个」。
    """
    import rigcheck_util as ru
    js = here / "defect_viewer" / "js" / "configs.js"
    if not js.is_file():
        return None                      # 单独 checkout 工具仓时没有 viewer
    contract = here / VIEWER_CONTRACT
    if not contract.is_file():
        return [("readout_contract.js", "缺生成件", "python _rigcheck/toollint.py --write-viewer-contract")]
    src = contract.read_text(encoding="utf-8", errors="replace")
    want = _uv_mirror_items(ru)[0]
    bad = []
    for name, v in want:
        m = re.search(rf"export const {name}\s*=\s*([0-9.]+)\s*;", src)
        if not m:
            bad.append((name, "缺声明", v))
        elif float(m.group(1)) != float(v):
            bad.append((name, m.group(1), v))
    for name, literal in _uv_mirror_items(ru)[1]:
        m = re.search(rf"export const {name}\s*=\s*([^;]+);", src)
        if not m:
            bad.append((name, "缺声明", literal))
        elif m.group(1).strip() != literal:
            bad.append((name, m.group(1).strip(), literal))
    # 前端侧：判据值不许再以字面量形式出现在任何 viewer 源里（app.js 曾一路绿，docs/213）
    for rel, fname in (("defect_viewer/app.js", "app.js"),
                       ("defect_viewer/js/configs.js", "configs.js"),
                       ("defect_viewer/js/util.js", "util.js"),
                       ("defect_viewer/index.html", "index.html")):
        f = here / rel
        if f.is_file():
            bad.extend(_viewer_duplicate_guards(f.read_text(encoding="utf-8", errors="replace"),
                                                here, fname))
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
    bad.extend(_viewer_duplicate_guards(cfg, here, "configs.js"))
    style = re.search(r"(?:export )?const FLAG_STYLE\s*=\s*\{(.*?)\};", cfg, re.S)
    styled = {int(x) for x in re.findall(r"(\d+)\s*:", style.group(1))} if style else set()
    missing = [s["code"] for s in ru.FLAG_SPEC if s["code"] not in styled]
    if missing:
        bad.append(("FLAG_STYLE 缺色", missing, "configs.js FLAG_STYLE 补 code"))
    return bad


def check_uv_code_tables(here: Path):
    """11. UV/贴图判据码表与 REV 单源（2026-12-02 收口，docs/213 同族）：
    ① 生成件 UV_CODES/TEX_CODES/UV_REV/TEX_REV == 探针源码 AST 收集（_peek_codes/_peek_rev）；
    ② configs.js 的 UV_CODE_CLASS/UV_DISPOSE/TEX_CODE_CLASS/TEX_DISPOSE 键集 == 契约码表。
    显式豁免：UV_DISPOSE = UV_CODES − {PASS}（PASS 只在 verdict 出现、从不作轨内 code，
    见 glb_uv_peek.py grade() 返回结构）——豁免写死在这，别靠「表少一键正好对」的巧合。

    没有这道闸的两个实证：SPREAD 探针 2026-12-01b 起不再发、前端死键留到本轮才删；
    REV 字面量手抄两份、探针升 REV 不重生成契约就静默误报「rev 不符」。
    运行时兜底（uvDispose/texDispose 显式警示）已就位，本闸管提交面：加码忘补表 = 红。
    """
    js = here / "defect_viewer" / "js" / "configs.js"
    if not js.is_file():
        return None                      # 单独 checkout 工具仓时没有 viewer
    contract = here / VIEWER_CONTRACT
    if not contract.is_file():
        return [("readout_contract.js", "缺生成件", "python _rigcheck/toollint.py --write-viewer-contract")]
    src = contract.read_text(encoding="utf-8", errors="replace")
    cfg = js.read_text(encoding="utf-8", errors="replace")
    bad = []

    def _contract_list(name):
        m = re.search(rf"export const {name}\s*=\s*\[(.*?)\];", src, re.S)
        return None if m is None else set(re.findall(r'"([^"]+)"', m.group(1)))

    def _contract_str(name):
        m = re.search(rf'export const {name}\s*=\s*"([^"]*)"', src)
        return None if m is None else m.group(1)

    def _table_keys(name):
        m = re.search(rf"export const {name}\s*=\s*\{{(.*?)\}};", cfg, re.S)
        if m is None:
            return None
        body = re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", "", m.group(1))  # 剔字符串值再取裸键
        return set(re.findall(r"\b([A-Z][A-Z0-9_]+)\s*:", body))

    for cname, probe in (("UV_CODES", "glb_uv_peek.py"), ("TEX_CODES", "glb_texture_peek.py")):
        want = _peek_codes(here, probe)
        got = _contract_list(cname)
        if got is None:
            bad.append((cname, "契约缺声明", f"重跑 --write-viewer-contract（真源 {probe}）"))
        elif got != want:
            bad.append((cname, f"缺{sorted(want - got)}/多{sorted(got - want)}", f"={probe} 的 {len(want)} 码"))
    for cname, probe in (("UV_REV", "glb_uv_peek.py"), ("TEX_REV", "glb_texture_peek.py")):
        want = _peek_rev(here, probe)
        got = _contract_str(cname)
        if got != want:
            bad.append((cname, got or "契约缺声明", f"{probe} 的 REV={want}"))
    uv_codes = _peek_codes(here, "glb_uv_peek.py")
    tex_codes = _peek_codes(here, "glb_texture_peek.py")
    for tname, want in (("UV_CODE_CLASS", uv_codes), ("UV_DISPOSE", uv_codes - {"PASS"}),
                        ("TEX_CODE_CLASS", tex_codes), ("TEX_DISPOSE", tex_codes)):
        got = _table_keys(tname)
        if got is None:
            bad.append((f"configs.js.{tname}", "缺声明", "补键集 = 契约码表"))
        elif got != want:
            bad.append((f"configs.js.{tname}", f"缺{sorted(want - got)}/多{sorted(got - want)}",
                        f"契约码表的 {len(want)} 键"))
    return bad


def check_outfit_source_alignment(here: Path):
    """主服装事实源传递链静态闸（docs/209）：
    asset.json.files.primary_outfit → status_scan → /api/refimgs → 顶栏 curOutfit → 参考图页。
    2026-12-01 实测 5 个资产在 _refimgs 退化成「默认」，前端又二次退档，
    顶栏显示「校服」而参考图页显示「默认」那套的图。锁住三处，任一回退都被闸抓住。

    2026-12-07：app.js 拆成 js/ 模块后，参考图页搬进 `js/refimg.js`，取顶栏服装改走
    `getOutfit()` 访问器（`const active = getOutfit() || null`）。闸原来只在 app.js 里找
    `curOutfit` 字面量 → 拆分后恒红，成了「规则没跟上实现」。现在扫 app.js + js/*.js 全量，
    两种写法都认，负向判据（g.primary 退档）仍全文禁。
    """
    bad = []
    ss = (here / "infrastructure/registry/status_scan.py").read_text(encoding="utf-8")
    vs = (here / "viewer" / "viewer_serve.py").read_text(encoding="utf-8")
    js_files = [here / "defect_viewer" / "app.js"]
    js_files += sorted((here / "defect_viewer" / "js").glob("*.js"))
    js = "\n".join(p.read_text(encoding="utf-8") for p in js_files if p.is_file())
    if 'files.get("primary_outfit")' not in ss:
        bad.append(("infrastructure/registry/status_scan.py", "不再读 files.primary_outfit",
                    "恢复 rec['primary_outfit'] 的显式声明优先"))
    if 'declared_outfit = (aj.get("files") or {}).get("primary_outfit")' not in vs:
        bad.append(("viewer_serve.py", "_refimgs 未接回 files.primary_outfit",
                    "恢复 declared_outfit 赋值，存量分支也要用声明名"))
    if not re.search(r"const active = (?:curOutfit|getOutfit\(\)) \|\| null;", js):
        bad.append(("app.js/js/", "参考图页可能又二次选主服装",
                    "恢复 const active = (curOutfit|getOutfit()) || null"))
    if "const primary = g.primary || outfits[0];" in js:
        bad.append(("app.js/js/", "仍存在 g.primary 退档推导", "删掉二次选主服装"))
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

    mp = here / "tools/asset/manifest.py"
    if not mp.is_file():
        return None                      # 单独 checkout 工具仓且缺文件时跳过
    base = {
        "asset": "t",
        "status": "PASS_WITH_LIMITS",
        "generated": "2026-12-01T00:00:00+08:00",
        "files": {"blend": "t/x.blend", "glb": "t/x.glb",
                  "glb_sha": "0" * 64, "sha_src": "freeze"},
        # bind 在真账里是判词字符串（rigcheck-dist 8/8），不是对象——夹具按真形状写，
        # 否则 manifest 的字段契约会先把它挡掉，测不到本意（12-05）
        "bind": "ok",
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
            write_json(aj, base, indent=2, newline=True)
            return aj.read_bytes()

        def call(*args):
            return run_capture(py_argv(mp, "--asset", "t", *args, "--out", aj), encoding="utf-8", errors="replace")

        def expect(label, r, mutate_refs):
            if r.returncode != 0:
                detail = (r.stdout + r.stderr).strip().replace("\n", " ")[:120]
                fails.append(f"{label}：rc={r.returncode}（{detail}）")
                return
            after = read_json(aj)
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
        # 这里的「常服.back=b.png」是 --ref-view 的参数**格式**样本，不是要解析资产名：
        # 改成从 status 派生反而测不到「view.back 这种点号写法」这条路径。
        r = run_capture(py_argv(mp, "--asset", "t", "--ref-view", "常服.back=b.png",  # name-ok: 参数格式样本
                                "--out", missing), encoding="utf-8", errors="replace")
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
    from viewer import viewer_serve as vs

    status = here / "reports" / "status.json"
    if not status.is_file():
        return None
    try:
        assets = read_json(status, errors="replace").get("assets", [])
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


_F821_RE = re.compile(r"^(.+?):(\d+):(\d+): F821 undefined name '([^']+)'")


def _flake8_f821(here: Path, rels):
    """批量跑 flake8 F821（未定义名，pyflakes 作用域分析）。返回 (hits, why)。

    hits = [(相对路径, 行号, 列号, 名字)]；why 非空表示 flake8 不可用/没跑成（hits=None）——
    调用方必须回退旧扫描器或标成跳过，不能把「没跑成」当成「0 处」。
    与 check_family_health 的 F821 同一口径（`--isolated --max-line-length=200`），
    一次子进程批量跑：逐文件起 flake8 会把门禁拖成分钟级。
    """
    if not rels:
        return [], ""
    try:
        cp = run_capture(py_argv("-m", "flake8", "--select=F821", "--isolated",
                                 "--max-line-length=200", *rels),
                         cwd=str(here), timeout=180)
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"flake8 无法执行：{type(e).__name__}: {e}"
    if cp.returncode not in (0, 1) or "No module named" in (cp.stderr or ""):
        return None, f"flake8 返回 {cp.returncode}：{(cp.stderr or '').strip()[:120]}"
    hits = []
    for ln in (cp.stdout or "").splitlines():
        m = _F821_RE.match(ln.strip())
        if not m:
            continue
        rel = m.group(1).replace("\\", "/")
        if rel.startswith("./"):
            rel = rel[2:]
        hits.append((rel, int(m.group(2)), int(m.group(3)), m.group(4)))
    return sorted(hits), ""


def _snippet_of(here: Path, rel: str, ln: int, cache: dict) -> str:
    if rel not in cache:
        try:
            cache[rel] = (here / rel).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            cache[rel] = []
    lines = cache[rel]
    return lines[ln - 1].strip()[:90] if 0 < ln <= len(lines) else ""


def check_unbound_names(here: Path, only=None, scope=None):
    """规则 12：静态抓「只读、从未绑定」的名字（NameError 类回归）。

    动因（2026-12-02 实测）：`e85b670`（R16 重复收敛，11-30）把 `tripo_move_to_sym.py` 的挂轨
    循环换成 `riglib.nla_add()`，赋值 `fr = act.frame_range` 随循环一起删了，紧跟的 print 还在读
    `fr` → 该公共脚本当天起一跑即崩，而 `py_compile` 与此前 11 条规则全绿（语法没错，只是名字没绑）。
    `docs/136` §五 写了「改公共脚本先跑 9 件对拍」却没闸兜着，收敛时没人重跑。

    2026-12-20（全仓脚本质量摸排后的收口）：判据从 `unbound_scan`（按整文件并集收集绑定名）
    升级为 flake8 F821（pyflakes 作用域分析）。旧实现把别处同名局部变量/参数也算「已绑定」
    → 跨函数漏报；且 `--fast` 的 `_diff_py` 只收根级文件，摸排修掉的 14 处真实 undefined name
    全在子目录（tools/ workflows/ diagnostics/ scripts/ tests/ archive/）且全被漏掉。
    flake8 不可用时回退旧扫描器：行为不劣化，也不把「没工具」报成「0 处」。
    `scope`: None = 遵循 TOOLLINT_SCOPE（默认规范脚本）；"root" 仅根级，"all" 扫全树。

    `only` = 文件名或相对路径集合（pre-commit 的 staged 集）；返回 (相对路径, 行号, 「名字  |  片段」)，
    与 run_fast 里其余行级规则同形（按 (文件, 行号) 取本次新增）。
    """
    import os
    _scope = (scope or os.environ.get("TOOLLINT_SCOPE") or "").strip().lower()
    if _scope == "all":
        _it = here.rglob("*.py")
    elif _scope == "root":
        _it = here.glob("*.py")
    else:
        _it = _canonical_py(here)
    cand = []
    for p in sorted(q for q in _it if ".git" not in q.parts and q.is_file()):
        try:
            rel = p.relative_to(here).as_posix()
        except ValueError:
            rel = p.name
        if only is not None and p.name not in only and rel not in only:
            continue
        cand.append((p, rel))
    if not cand:
        return []
    raw, _why = _flake8_f821(here, [rel for _, rel in cand])
    if raw is None:
        from diagnostics.probes import unbound_scan
        hits, seen = [], set()
        for p, rel in cand:
            for ln, name, snippet in unbound_scan.scan_file(str(p)):
                if (rel, ln, name) not in seen:
                    seen.add((rel, ln, name))
                    hits.append((rel, ln, "%s  |  %s" % (name, snippet)))
        return sorted(hits)
    lines_cache, hits, seen = {}, [], set()
    for rel, ln, _col, name in raw:
        if (rel, ln, name) in seen:
            continue
        seen.add((rel, ln, name))
        snippet = _snippet_of(here, rel, ln, lines_cache)
        hits.append((rel, ln, "%s  |  %s" % (name, snippet)))
    return sorted(hits)


# 渲染口径三消费者（2026-12-03 收口：口径单源 render_common.py，`1007`）
# 每条都是盘上相对路径（族目录化后必须带前缀，否则判据读不到文件 → 报「不在盘」）
RENDER_CONSUMERS = ("view/view_compare.py", "mesh/mesh_render.py", "shot/shot_turnaround.py", "section/section_compare.py",
                     "tools/viewer/stretch_view.py", "riglib.py")
# 不许在消费者脚本里内联再抄的光照/相机赋值（值域=render_common 的两套 setup + create_ortho_cam）
RENDER_INLINE_PATTERNS = [
    re.compile(r"\.render\.engine\s*="),
    re.compile(r"sh(ading)?\.\w+\s*="),           # scene.display.shading.* 逐参数
    re.compile(r"\bsingle_color\s*="),
    re.compile(r"\bbackground_color\s*=\s*\("),   # 只盯元组赋值，字符串变量名不误伤
    re.compile(r"\bcurvature_(ridge|valley)_factor\s*="),
    re.compile(r"\btaa_render_samples\s*="),
    re.compile(r"\bview_transform\s*="),
    re.compile(r"""bpy\.data\.lights\.new\(\s*["']sun"""),
    re.compile(r"""bpy\.data\.cameras\.new\([^)]*\)\s*$"""),  # 自建相机走 create_ortho_cam
]


def check_render_common_mirror(here: Path):
    """规则 15：渲染口径单源（2026-12-03 收口，`1007` / docs/016 渲染簇）。

    动因：mesh_render / shot_turnaround / view_compare 各自复制 Workbench/EEVEE 光照参数，
    view_compare 初版就漏抄了 mesh_render 的 `show_object_outline=False` 与 `render_aa="16"`
    ——「复制口径」当场分叉的实例。收口后单源在 render_common.py，消费者只许 import 调用。

    白名单制（不是全仓扫描）：ref_overlay_render 是轮廓蒙版专用通道，灰色值有意不同，
    不归本闸管；以后新增渲染消费者就往 RENDER_CONSUMERS 里加。
    返回漂移列表；render_common.py 本体缺失同样算漂移（防删单源退回各自内联）。
    """
    try:
        import registry as _reg
        rc_file = Path(_reg.script_file(here, "render_common"))
    except Exception:  # noqa: BLE001
        rc_file = here / "render_common.py"
    if not rc_file.is_file():
        if not (here / "run.py").exists():
            return Skipped("无 run.py 且无 render_common.py：口径单源契约不适用")
        return ["render_common.py 缺失（口径单源本体，别删）"]
    rtext = rc_file.read_text(encoding="utf-8", errors="replace")
    bad = []
    for fn in ("setup_gray_workbench", "setup_tex_eevee", "create_ortho_cam"):
        if f"def {fn}(" not in rtext:
            bad.append(f"render_common.py 缺 {fn}()（消费者都在 import 它）")
    for name in RENDER_CONSUMERS:
        p = here / name
        if not p.is_file():
            bad.append(f"{name} 不在盘（登记在册的口径消费者）")
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        if not any(k in text for k in ("import render_common", "from tools.viewer import render_common", "from tools.viewer.render_common import")):
            bad.append(f"{name} 未 import render_common（口径脱源）")
        for i, ln in enumerate(text.splitlines(), 1):
            s = ln.strip()
            if s.startswith("#") or "render_common." in s:
                continue   # 注释与单源调用不算内联
            for pat in RENDER_INLINE_PATTERNS:
                if pat.search(ln):
                    bad.append(f"{name}:{i} 内联渲染参数 `{s[:60]}`（改 render_common 单源，别在此再抄）")
                    break
    return bad


def _repo_prefixes(root: Path) -> tuple:
    """仓根前缀（归一化：反斜杠→正斜杠 + 小写），**运行时算，不写死字面量**。

    R38-F10：本条闸门原先把仓根写死成一台机器的路径字面量 ⇒ 仓 clone 到别处
    （换盘符 / 换目录 / Linux）后，**仓内绝对路径全体漏检**——一条「为可移植性而设」
    的闸门自己绑死了一台机器，与 AGENTS「路径只写仓库相对路径」方向相反。
    写侧单源是 `rigcheck_util.repo_rel()`（运行时按 `__file__` 算），闸门侧现在同源。

    返回 `(带斜杠前缀元组, 仓根整值元组)`：
      ① 带尾斜杠的仓根前缀（「…/assets-3d-model/xxx」形态）；
      ② 仓根**整值**（「"root": "…/assets-3d-model"」，无尾斜杠，前缀匹配抓不到）。

    **两个变体都留**：`root` 原样与 `resolve()` 后各一份。Windows 上短名
    （`C:/Users/ZHUJIE~1/…`）与长名（`c:/users/zhujieling11/…`）指向同一处，
    读数里两种写法都可能出现——只留一份 ⇒ 另一种形态全体漏检。

    仓外路径（PMX 商用样本合集、`C:/Users/…`）**不算违规**——只能存绝对。
    """
    # **非绝对形态一律丢掉**：`_repo_prefixes(Path(".."))` 从前会把 `"../"` 当前缀，
    # 于是读数里每条 `"../.work/x.blend"`（合法的仓内相对路径）都被判成「仓内绝对路径」——
    # 2026-12-11 实测：直接以相对根调用，命中 88 份；lint（传绝对根）只 3 份。
    # 判据口径不该取决于调用方怎么传 root。
    root = Path(root)
    cands = []
    for p in (root.as_posix(), Path(root).resolve().as_posix()):
        q = p.rstrip("/").lower()
        if not (q.startswith("/") or (len(q) >= 3 and q[1] == ":" and q[2] == "/")):
            continue  # 相对形态（"../"、"."、"…/x"）不是可移植性问题的判据
        if q and q not in cands:
            cands.append(q)
    slash = tuple(c + "/" for c in cands)
    return slash, tuple(cands)


def check_readout_abs_paths(root: Path):
    """规则 13：读数里不许再出现「仓内绝对路径」（2026-12-02，`docs/217`）。

    写侧单源是 `rigcheck_util.repo_rel()`，但**存量与新增都可能漂回去**（一句 `os.path.abspath`
    就够）——12-02 实测迁移前 495 份 JSON 里 266 份含绝对路径、519 处指向本仓库内（换机即废）。
    本闸按「整串以仓根开头」判，**仓外路径不算违规**（PMX 商用样本合集、`C:/Users/…` 只能存绝对，
    强行相对化会得到解析不了的悬空串）。
    """
    rep = reports_root(effective_tool_root(root))
    bad = []
    # 账本搬家（2026-12-03）：权威账本可能在 dist，候选根下的 */asset.json 一并扫绝对路径
    ledgers = []
    for base in asset_dir_candidates(root):
        ledgers += [p for p in base.glob("*/asset.json") if p.is_file()]
    files = _json_files(rep) + ledgers
    if not files:
        return None   # 无 reports/ 且无资产台账：判据不适用，调用方显式 SKIP，别冒充 0 处
    slash, roots = _repo_prefixes(root)

    def _one(p):
        try:
            txt = p.read_text(encoding="utf-8", errors="ignore").replace("\\", "/").lower()
            # JSON 里 `\\` 替换后成 `//`，不压叠则「D:\\GameDev」形态的仓内绝对路径全体漏检（218 实测）
            while "//" in txt:
                txt = txt.replace("//", "/")
        except OSError:
            return None
        hit = None
        for pre in slash:
            if pre and pre in txt:
                hit = pre
                break
        if hit:
            ln = next((i for i, l in enumerate(txt.splitlines(), 1) if hit in l), 0)
            seg = txt.split(hit, 1)[1].split('"', 1)[0][:60]
            return (rigcheck_util.repo_rel(p), ln or "?", seg)
        for rv in roots:
            if rv and '"%s"' % rv in txt:
                return (rigcheck_util.repo_rel(p), "?", "<仓根整值>")
        return None

    # 658 件 / 78MB 的顺序读盘是本规则全部成本。两层提速：
    # ① 4 线程（纯读 + 纯正则，同 backup_manifest 口径），ex.map 保序 ⇒ 命中清单与串行一致；
    # ② 逐件结果缓存（键 = 路径 + size + mtime_ns，mtime 距今 <2s 一律重算）：
    #    读数大多一次写成很少改，重复体检不必再读 78MB。缓存落 .gate_cache/，不进账。
    import json, time
    cdir = os.environ.get("GATE_CACHE_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".gate_cache")
    cpath = os.path.join(cdir, "readout_abs.json")
    # 前缀（仓根字符串）变了，判定结论可能整体变 → 一并算进缓存头
    # RULE_VER 改动即必须 +1：判据口径变了但前缀没变时，旧缓存会继续给出旧结论
    # （2026-12-11 实测：口径改窄后 lint 仍报 3 份，绕过缓存实为 88 份）。
    # v3：repo_rel 统一输出逻辑 `_rigcheck/...`，旧缓存里 key 仍带真实检出目录名，必须失效。
    prefix_sig = text_digest(json.dumps(["v3", slash, roots], ensure_ascii=False), "sha1", short=12)
    cache = {}
    try:
        blob = read_json(cpath)
        if blob.get("sig") == prefix_sig:
            cache = blob.get("files") or {}
    except (OSError, ValueError, AttributeError):
        cache = {}
    now = time.time()

    def _one_cached(p):
        key = p.as_posix()
        try:
            st = p.stat()
        except OSError:
            return _one(p)
        ent = cache.get(key)
        if ent and ent[0] == st.st_size and ent[1] == st.st_mtime_ns and now - st.st_mtime > 2.0:
            r = ent[2]
            return tuple(r) if r else None
        r = _one(p)
        return r

    from concurrent.futures import ThreadPoolExecutor
    results = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for p, res in zip(files, ex.map(_one_cached, files)):
            results[p] = res
            if res:
                bad.append(res)

    try:
        fresh = {}
        for p, res in results.items():
            try:
                st = p.stat()
            except OSError:
                continue
            fresh[p.as_posix()] = [st.st_size, st.st_mtime_ns, list(res) if res else None]
        os.makedirs(cdir, exist_ok=True)
        write_json(cpath, {"sig": prefix_sig, "files": fresh})
    except OSError:
        pass
    return bad


def check_reports_root_growth(root: Path):
    """规则 14：`reports/` 根级散件只减不增（2026-12-02，`docs/218`）。

    图生 3D 批量登记后根级历史散件 328 个（11-27~12-01 各轮一次性 survey/trial），
    再散下去每轮整树扫描都要陪跑。冻结名单在 `reports_root_baseline.py`；
    新读数的合法落点：`defect/<资产>/ · part/<资产>/ · <资产>_parts/`（S1 分色渲染约定，
    status_scan 严格认名字），跨资产一次性件进 `legacy/`。名单缺项=散件已归档，提示随删随更。
    """
    rep = reports_root(effective_tool_root(root))
    if not rep.exists():
        return None
    from infrastructure.ci import reports_root_baseline as rb
    # 点开头的仓库基建件（.gitignore 等）不算散件——账仓分家后 reports/ 自带仓库文件
    names = {p.name for p in rep.iterdir() if p.is_file() and not p.name.startswith(".")}
    # 名单缺项：**运行时产物不计**。检查脚本（v3d_check / vmode_check / vtabs_config_check /
    # parts_tab / variant_selection）的必落产物只在跑过之后才在盘上；按"盘上没有=可删名单"
    # 处理，会让名单随"上次跑没跑"抖动，下次一跑就翻红。缺席豁免、出现照旧冻结。
    gone = sorted(set(rb.FROZEN) - names - set(getattr(rb, "RUNTIME_OUT", ())))
    return sorted(names - set(rb.FROZEN)), gone


def check_readout_fingerprints(here: Path):
    """规则 16：`reports/` 读数落盘最小指纹契约（2026-12-02 普查 top3 收口）。

    契约：src_sha*（源件指纹，sha256 short=16）+ *rev*（判据版本）双键。病根是 H3——
    mtime 门控下「判据升级前落盘的旧读数永不重算」，判读翻转无法察觉（uv_peek 只是治了
    一例；Δ 读数 167 份、defect 19 份同病）。名单 `readout_fp_baseline.FROZEN_FILES`
    只减不增（同规则 14 语义）：重跑/补指纹后随手从名单删掉。

    豁免（2026-12-02 定性）：聚合台账类（_selection/_provenance/critique——聚合自带指纹的
    实读数或人工账）、点云料类（*_three 缓存有 R28-F9 mtime 闸、*_selfint 无消费者、
    *_deform/根级散件/legacy 是 docs/219 的「料」——逐份列白名单无意义且三家族已冻结）。
    只管【逐件实读数】：parts / _diff_* / uv / defect / texture / g1gate。
    """
    import fnmatch
    import json as _json
    from readout import readout_fp_baseline as fpb
    rep = here / "reports"
    if not rep.is_dir():
        return None
    frozen = set(fpb.FROZEN_FILES)
    # 逐件实读数的落点（对应普查分类表；其余家族不在此列=不判）
    SCOPES = [
        ("part/*", "*_parts.json"), ("part/*", "_diff_*.json"),
        ("uv/*", "*.json"), ("defect/*", "*.json"),
        ("texture/*", "*.json"), ("g1gate/*", "*.json"),
    ]
    new_bad, frozen_hit, unattributed, ok_rel = [], [], [], set()
    for p in _json_files(rep):
        rel = p.relative_to(rep).as_posix()
        if not any(fnmatch.fnmatch(rel, f"{d}/{f}") for d, f in SCOPES):
            continue
        try:
            d = read_json(p, errors="replace")
        except Exception as e:  # noqa: BLE001
            # 解析不了 = 无法证明它带指纹，不能静默跳过（那是把「没读」记成「合格」）。
            new_bad.append(f"{rel}（JSON 解析失败：{type(e).__name__}）")
            continue
        if not isinstance(d, dict):
            continue
        # 判词卡不是读数（2026-12-12）：`uv/*_uv.json` 里 46 份全文只有 `vt` 一个数
        # （"有没有 UV"的布尔判断），重扫一次就覆盖——要求它们带指纹等于白条护空。
        if not any(isinstance(v, (int, float)) and not isinstance(v, bool) and k != "vt"
                   for k, v in d.items()):
            continue
        # 判据单源在 rigcheck_util（R38-F8）：裸 `rev` 只有在带 `tool`/`glb_sha256` 时
        # 才算「说得出是谁算的」，否则既不能放行（假绿）也不该混进「缺指纹」（看不出该补什么）。
        code, detail = rigcheck_util.judge_readout_fingerprint(d)
        if code == "ok":
            ok_rel.add(rel)
            continue
        if rel in frozen:
            frozen_hit.append(rel)
        elif code == "rev_unattributed":
            unattributed.append((rel, detail))
        else:
            new_bad.append(rel)
    # 名单缺项 = 存量已补指纹 → 提示删名单（只减不增）
    # 名单缺项 = 已补指纹（该删）**或**文件已不存在（幽灵豁免）。
    # 旧写法把「不存在」直接减掉：名单越陈旧，这条读数越漂亮——一个只对存在的文件
    # 对账的检查，会对消失的文件失明（2026-12-12 实测 23 条幽灵）。
    # 只有本仓才拿全局基线对账（2026-12-12）：临时树/外来树没有那份基线所指的文件，
    # 拿 FROZEN_FILES 去比会把「他的树本来就没有」报成「名单缺项」（实测 4 条假幽灵）。
    # 2026-12-12 二次修正：`run.py 在不在` 只是「这是本仓」的近似。调用方显式换了名单
    # （测试、临时对账）时，幽灵必须照报，否则这条判据在测试里恒真、在真仓里恒假。
    shipped = set(getattr(fpb, "_SHIPPED", fpb.FROZEN_FILES))
    is_own_repo = (here / "run.py").exists() or frozen != shipped
    gone = sorted(f for f in frozen if f not in frozen_hit and f not in ok_rel) if is_own_repo else []
    return sorted(new_bad), gone, sorted(unattributed)


def check_accounts_missing(here: Path):
    """规则 15：账仓（`reports/` 独立仓）里**已跟踪却不在盘**的文件 = 未提交的删除。

    为什么要单独一条：账仓分家（docs/219 §五）刻意保持路径不变，脚本照旧按路径读盘，
    于是「本地删了没提交」在三个仓里都不留痕迹，只在下游静默退化——
    `table --write` 把 33 行台账索引写成空表（docs/720 §七）、`run.py critique` 报台账不存在、
    `test_regression.test_ledger_evidence_is_shippable` 直接 FileNotFoundError。
    本条把隐性缺失变成显式红：**要么把删除提交掉（事实落账），要么还原**。
    账仓还没分家的 checkout 返回 None（跳过，不误红）。
    """
    rep = here / "reports"
    if not (rep / ".git").exists():
        return None
    # 口径单源（2026-12-09，D11）：与 `run.py ledger` 同一份读数。原先这里自算一遍
    # （ls-files 全表 + 逐个 exists），ledger 又用 `ls-files --deleted`——两处实现同一判据，
    # 实测两边 14 件同集，但不能保证以后还同集（正是 fastast / docs_lint 收口的同一种病）。
    from infrastructure.reports import ledger
    s = ledger.scan(rep)
    if not s.get("ok"):
        return None
    cp = None
    # NUL 分隔（docs/219 §二 的教训：中文路径走 quotepath 转义会让 stat 全失败，报假账）
    return sorted(s["missing"])


def name_lint_scan(here: Path):
    """规则 25 的检查结果；无 status.json（名字表为空）时返回 None（无法判，别把空命中报成全量可收紧）。"""
    from infrastructure.lint import name_lint_baseline as nlbase, toollint_rules as trules
    if not trules.asset_names(here):
        return None
    hl = trules.check_hardcoded_asset_name(here)
    return trules.name_lint_verdict(hl, nlbase.FROZEN)


def main_rc(root: Path, here: Path, runner=None) -> int:
    """全闸唯一出口：委托 `gate_rc.run_guarded`（0 合格 / 1 有违规 / 2 没判成）。

    历史坑：判据内部抛异常 → 进程 traceback 退出，rc=1；而 rc=1 的语义是「有违规」。
    于是"检查器自己没跑成"被读成"代码有问题"，人去改的是被检查的代码。
    """
    from tools.gate import gate_rc
    return gate_rc.run_guarded(lambda: (runner or run)(root, here))


_PROF = os.environ.get("RIGCHECK_PROFILE") == "1"
_PROF_ROWS: list = []
_PROF_T0: float = 0.0


def _prof_wrap() -> None:
    """`RIGCHECK_PROFILE=1` 时给每个 check_* 包一层计时（单次 run 的耗时账单）。

    为什么做在运行时而不是逐处改写：15 个检查点手改一遍容易漏，且以后新增的
    check_* 自动被覆盖。默认关，零开销（一个 getenv）。
    2026-12-13 实测账单：three_cache 14.1s / tools_registry 7.6s / blender_bypass 5.7s /
    readout_abs_paths 5.5s / blender_dep 4.3s / scan_stats 4.1s，总 90.9s。
    """
    from infrastructure.lint import toollint_rules as _tr

    def mk(f, n):
        def wrapped(*a, **k):
            t = __import__("time").perf_counter()
            try:
                return f(*a, **k)
            finally:
                _PROF_ROWS.append((n, __import__("time").perf_counter() - t))
        wrapped._prof_wrapped = True
        return wrapped

    # 两个模块都要包。2026-12-13 定位「未归因 15.2s」时发现：规则 18–30 的实现体在
    # `toollint_rules` 里，run 通过 `_trules.check_xxx()` 调用，只包本模块 globals 时
    # 它们**照跑但从不计时**——账单因此系统性漏掉 11 条规则，而账单是性能决定的唯一依据。
    for g in (globals(), vars(_tr)):
        for n in [x for x in list(g)
                  if (x.startswith("check_") or x == "scan_stats") and callable(g[x])]:
            f = g[n]
            if getattr(f, "_prof_wrapped", False):
                continue
            g[n] = mk(f, n)


def _prof_report() -> None:
    rows = sorted(_PROF_ROWS, key=lambda r: -r[1])
    accounted = sum(v for _n, v in rows)
    wall = __import__("time").perf_counter() - _PROF_T0 if _PROF_T0 else 0.0
    print(f"[profile] 计到 {accounted:.1f}s / {len(rows)} 项；"
          f"wall {wall:.1f}s；未归因 {max(wall - accounted, 0):.1f}s")
    for n, v in rows:          # 全打：藏掉第 16 项以后的会让「30 项」这个数字无法复核
        print(f"[profile] {v:6.2f}s {n}")


# toollint_rules 的「冻结计数」规则输出模板：顺序即输出顺序。
# 结果 dict 契约：new 必填；debt/files 缺省 0；shrunk 仅带冻结名单的规则有。
# 新增同类规则 = 在表里加一行，不再复制十行 print/for/if。
STOCK_RULE_SPECS = (
    {"key": "open-ww", "check": "check_open_without_with",
     "title": "open() 不在 with 里", "why": "（冻结口径见 open_ww_baseline.py 头注）",
     "limit": 15, "shrunk_title": "冻结清单可收紧",
     "shrunk_why": "（存量已减少，跑 --prune 或手删）", "summary": "with_shrunk"},
    {"key": "json-atomic", "check": "check_inline_json_dump",
     "title": "json.dump 内联裸 open",
     "why": "（改 rigcheck_util.write_json，见 json_atomic_baseline.py 头注）",
     "limit": 15, "shrunk_title": "json 原子写清单可收紧", "shrunk_why": "",
     "summary": "with_shrunk"},
    {"key": "except-pass", "check": "check_except_pass",
     "title": "except …: pass", "why": "（失败被吞成静默继续）",
     "limit": 15, "shrunk_title": "except-pass 清单可收紧", "shrunk_why": "",
     "summary": "with_shrunk"},
    {"key": "dead-defs", "check": "check_dead_defs",
     "title": "重复 def / return 后的死代码", "why": "",
     "limit": 10, "no_new_word": True, "summary": "debt_files"},
    {"key": "open-encoding", "check": "check_open_no_encoding",
     "title": "文本 open 无 encoding", "why": "（换 GBK 环境即炸）",
     "limit": 15, "shrunk_title": "open-encoding 清单可收紧", "shrunk_why": "",
     "summary": "with_shrunk"},
    {"key": "mixed-return", "check": "check_mixed_return",
     "title": "同函数裸 return 与返回值混用", "why": "（调用方可能拿到 None）",
     "limit": 12, "summary": "new_debt_files"},
    {"key": "exit-in-library", "check": "check_exit_in_library",
     "title": "库模块里 sys.exit/input", "why": "（会杀调用方进程/挂住管线）",
     "limit": 10, "summary": "new_debt_files"},
)


def _emit_stock_rules(here: Path, rc: int) -> int:
    """跑 STOCK_RULE_SPECS 中的规则并按其模板打印（命中新增 → rc=1）。"""
    from infrastructure.lint import toollint_rules as trules
    for spec in STOCK_RULE_SPECS:
        res = getattr(trules, spec["check"])(here)
        new = res.get("new") or []
        if new:
            rc = 1
            if spec.get("no_new_word"):
                print(f"× {spec['title']}：{len(new)} 处：")
            else:
                print(f"× {spec['title']}：新增 {len(new)} 处{spec['why']}：")
            for f, ln, why in new[:spec["limit"]]:
                print(f"   - {f}:{ln}  {why}")
        shrunk = res.get("shrunk") or []
        # 只有带冻结名单的规则（spec 里给了 shrunk_title）才播报可收紧项；
        # mixed-return / exit-in-library 结果里也带 shrunk 字段，但按旧口径不打印。
        if shrunk and spec.get("shrunk_title"):
            print(f"· {spec['shrunk_title']} {len(shrunk)} 个文件{spec['shrunk_why']}："
                  + " ".join(shrunk[:8]))
        debt, files = res.get("debt", 0), res.get("files", 0)
        if spec["summary"] == "with_shrunk":
            print(f"toollint/{spec['key']}：新增 {len(new)} / 存量 {debt}（{files} 个文件）"
                  f" / 待收紧 {len(shrunk)}")
        elif spec["summary"] == "debt_files":
            print(f"toollint/{spec['key']}：{debt} 处（{files} 个文件）")
        else:
            print(f"toollint/{spec['key']}：新增 {len(new)} / 存量 {debt}（{files} 个文件）")
    return rc


def run(root: Path, here: Path) -> int:
    global _PROF_T0
    if _PROF:
        _PROF_T0 = __import__("time").perf_counter()
        _prof_wrap()
    rc = 0
    refused = False   # rc=2「没法判」优先于任何「有违规」：后面分项再把 rc 拍成 1 不能盖掉拒跑

    # 视野先报出来：静态判据只看根级，子目录文件数必须显形（2026-12-12，§二十二）。
    st = scan_stats(here)
    _scope_all = (__import__("os").environ.get("TOOLLINT_SCOPE") or "").strip().lower() == "all"
    print(f"[scope] 根级 {st['root']} / 规范脚本 {st.get('canonical', st['root'])} / 全树 {st['all']} 个 .py"
          + (("（TOOLLINT_SCOPE=all 递归全树调试）" if _scope_all else "（语义规则按规范脚本口径）")
             if st['hidden'] else ""))
    print("· " + provenance_label(scan_provenance(here)))
    catalog = _read_catalog(here)
    doc_name, scripts, missing, temps = check_index(root, here, catalog=catalog)
    if doc_name is None:
        # 两种「没有 docs/」要分开（12-06 测试 vs 12-01 SKIP 的长期红，2026-12-12 收口）：
        #   · 树是空的 ⇒ 路径拿错 / 仓没初始化，「覆盖规则无从判」= rc=2 拒跑，别让它冒充正常；
        #   · 树非空（工具仓单独 checkout，无主仓 docs）⇒ 属正常，SKIP 放过（原 12-01 口径）。
        try:
            has_any = any(root.iterdir())
        except OSError:
            has_any = False
        if not has_any:
            rc = 2
            refused = True
            print("× 找不到 docs/016-*.md，且工作树为空：覆盖规则无从判（rc=2，拒绝执行）")
        else:
            print("[SKIP] 找不到 docs/016-*.md（工具仓库单独 checkout 时属正常）")
    else:
        if missing:
            rc = 1
            print(f"× 未挂进 {doc_name} 的工具 {len(missing)} 个：")
            for s in missing:
                print("   - " + s)
        if temps:
            print("· 临时脚本 " + str(len(temps)) + " 个（_tmp_* 与 . 开头的一次性补丁件，请清理或改名）：" + " ".join(temps))
        try:
            b = _buckets(here, scripts)
        except CheckUnavailable as e:
            rc = 2
            refused = True
            print(f"× 脚本分桶无法执行（拒绝判合格，rc=2）：{e}")
        else:
            # 测试件 2026-12-11 搬进 `tests/`：根级口径看不见它们，若只印「测试 0」
            # 读起来像「仓库里没有测试」（实测 338 个）。分两处报，别让搬运把读数抹成 0。
            try:
                import registry
                n_tests = len(registry.tracked_test_stems(here) or [])
            except Exception:  # noqa: BLE001
                n_tests = None
            tail = "" if not n_tests else f" / tests/ {n_tests}"
            print(f"toollint/index：{len(scripts)} 个规范脚本（工具 {b['tool']} / 独立 {b['standalone']} / "
                  f"库 {b['lib']} / 根级测试 {b['test']}{tail}）/ 未挂 {len(missing)} / 临时 {len(temps)}")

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

    rcw = check_rc_wording(here)
    if rcw:
        print(f"· 帮助文本把 `rc=2` 说成「有违规」{len(rcw)} 处（口径：1=有违规 / 2=没判成，改时要同步调用方）：")
        for f, no, line in rcw[:10]:
            print(f"   - {f}:{no}  {line}")
    print(f"toollint/rc-wording：{len(rcw)} 处待改")

    drift, unparsed = check_def_drift(here)
    if drift:
        rc = 1
        print(f"× 同模块「同名不同签名」顶层定义 {len(drift)} 处（后者静默覆盖前者，Python 不报错）：")
        for h in drift:
            print(f"   - {h['file']}:{h['first']} 与 :{h['second']} 都定义 {h['name']}"
                  f"（{h['sig_first']} / {h['sig_second']}）")
    if unparsed:
        rc = 2
        refused = True
        print(f"× 有 {len(unparsed)} 个文件解析不了，本条无法判（rc=2，不是「合格」）：")
        for u in unparsed[:10]:
            print("   - " + u)
    print(f"toollint/def-drift：同名重定义 {len(drift)} 处" + ("" if not unparsed else f" / 未判 {len(unparsed)}"))

    entries = check_entry_convention(here)
    if getattr(entries, "get", None) and entries.get("skipped"):
        print(f"toollint/entry-conv：跳过（{entries.get('skipped')}）")
        entries = []
    elif entries:
        print(f"· `def main():` 裸摸 sys.argv {len(entries)} 个（只告警；新脚本请用 def main(argv=None)，R9-F9）：")
        for s in entries:
            print("   - " + s)
    print(f"toollint/entry-conv：{len(entries)}")

    retired, stale = check_docs_work_refs(root)
    if stale:
        print(f"· docs 引用的 .work 脚本找不到实体且未自陈 {len(stale)} 条（只告警，接 R7-F22）：")
        for s in stale[:20]:
            print("   - " + s)
        if len(stale) > 20:
            print(f"   …… 其余 {len(stale) - 20} 条略")
    print(f"toollint/docs-work-refs：未自陈 {len(stale)} / 已退役 {retired}")

    drefs = check_docs_refs(root, here)
    if drefs is None:
        print("[SKIP] toollint/docs-refs：找不到主仓 docs/（工具仓单独 checkout 属正常）")
    else:
        if drefs:
            rc = 1
            print(f"× 工具仓引用的 docs 编号主仓找不到 {len(drefs)} 处（跨仓引用漂移，ADR-005 背景 1）：")
            for f, no, ref in drefs[:20]:
                print(f"   - {f}:{no}  docs/{ref}")
            if len(drefs) > 20:
                print(f"   …… 其余 {len(drefs) - 20} 处略")
        print(f"toollint/docs-refs：悬空 {len(drefs)}")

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
    if tres.get("skipped"):
        print(f"toollint/tools-registry：跳过（{tres['skipped']}）")
    elif tres["error"]:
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
        bd = tres.get("breakdown") or {}
        if bd:
            print("  未收编口径：" + " / ".join(
                f"{label} {bd.get(key, 0)}"
                for key, label in (("test", "测试(selftest)"), ("viewer", "viewer CLI"),
                                   ("blender", "Blender 直跑"), ("cli", "独立 CLI"),
                                   ("lib", "纯库(真无入口)"))))

    # ── 规则 17：脚本收编只拦增量（存量不罚）──
    sinc = check_scripts_increment(root, here)
    if sinc.get("skipped"):
        print(f"toollint/scripts-increment：跳过（{sinc['skipped']}）")
    elif sinc["error"]:
        rc = 1
        print("× " + sinc["error"])
    else:
        if sinc["new_unregistered"]:
            rc = 1
            print(f"× 新增未收编的根级脚本 {len(sinc['new_unregistered'])} 个"
                  "（基线外新增 = 这次会话写的新件；要么登记进 rigcheck_tools.TOOLS、"
                  "要么挂 run.py 子命令、要么进 docs/016 索引——见 scripts_root_baseline.py 头注）：")
            for s in sinc["new_unregistered"]:
                print("   - " + s + ".py")
        if sinc["stock_unregistered"]:
            bk = sinc.get("buckets") or {}
            n_b = sum(1 for s in sinc["stock_unregistered"] if bk.get(s) == _KIND_BLENDER)
            n_c = sum(1 for s in sinc["stock_unregistered"] if bk.get(s) == _KIND_CLI)
            n_l = sum(1 for s in sinc["stock_unregistered"] if bk.get(s) == _KIND_LIB)
            print(f"· 存量未收编 {len(sinc['stock_unregistered'])} 个"
                  f"（基线内，只报数不红——只罚增量不罚存量，docs/218 §二「冻结即止损」）："
                  f"Blender 直跑 {n_b} / 独立 CLI {n_c} / 纯库 {n_l}"
                  "——三种处置不同，按桶定规则见 docs/760 §四")
        if sinc["dropped"]:
            print(f"· 冻结名单里已不在盘的 {len(sinc['dropped'])} 个"
                  "（基线随删随更；确认已归档再改 scripts_root_baseline.py）：…… 其余略")
        print(f"toollint/scripts-increment：新增未收编 {len(sinc['new_unregistered'])} / "
              f"存量未收编 {len(sinc['stock_unregistered'])} / 名单缺项 {len(sinc['dropped'])}")

    # ── 规则 35：族目录件迁移卫生 + 未定义名（硬）──
    fh = check_family_health(here)
    if fh["error"]:
        rc = 2
        refused = True
        print("× " + fh["error"] + "（rc=2，拒绝执行）")
    else:
        if fh["dup_boot"]:
            rc = 1
            print(f"× 族目录件引导块重复 {len(fh['dup_boot'])} 个（迁移脚本对已有引导的文件再插一次）：")
            for rel in fh["dup_boot"][:8]:
                print("   - " + rel)
        if fh["boot_before_doc"]:
            rc = 1
            print(f"× 引导块插在 module docstring 之前 {len(fh['boot_before_doc'])} 个"
                  "（docstring 退化成普通字符串，016 用途列变「—」）：")
            for rel in fh["boot_before_doc"][:8]:
                print("   - " + rel)
        if fh["f821"]:
            rc = 1
            print(f"× 族目录件未定义名 {len(fh['f821'])} 处（F821：迁移吃掉 import 的典型长相）：")
            for ln in fh["f821"][:10]:
                print("   - " + ln)
        if not (fh["dup_boot"] or fh["boot_before_doc"] or fh["f821"]):
            note = f"，F821 判据跳过（{fh['skipped']}）" if fh["skipped"] else ""
            print(f"toollint/family-health：{fh['checked']} 件引导唯一、位置正确、无未定义名{note}")

    # ── 规则 36：隐式公共层（硬）──
    pl = check_public_layer(here)
    if pl.get("skipped"):
        print(f"toollint/public-layer：跳过（{pl['skipped']}）")
    elif pl["error"]:
        rc = 2   # 判不了 ≠ 没问题
        refused = True
        print("× " + pl["error"] + "（rc=2，拒绝执行）")
    else:
        if pl["missing"]:
            rc = 1
            print(f"× 登记的公共层在盘上找不到 {len(pl['missing'])} 个"
                  "（被删 / 改名 / 移走却没改引用？）：")
            for s in pl["missing"][:10]:
                print("   - " + s)
        if pl["doc"]:
            rc = 1
            print(f"× 公共层用途首句缺失或过短 {len(pl['doc'])} 个"
                  "（docstring 退化成普通字符串时 016 用途列会变「—」）：")
            for s in pl["doc"][:10]:
                print("   - " + s)
        if pl["fanin"]:
            rc = 1
            print(f"× 公共层生产扇入腰斩 {len(pl['fanin'])} 个"
                  "（调用方被改掉 / 库被从生产路径摘除）：")
            for s in pl["fanin"][:10]:
                print("   - " + s)
        if pl.get("boot_missing"):
            rc = 1
            print(f"× 启动依赖未登记 {len(pl['boot_missing'])} 个"
                  "（run.py 顶层 import 的件必须是公共层：新增即须登记，否则是隐形单点）：")
            for s in pl["boot_missing"][:10]:
                print("   - " + s)
        if not (pl["missing"] or pl["doc"] or pl["fanin"] or pl.get("boot_missing")):
            print(f"toollint/public-layer：{pl['checked']} 件公共层在位、用途可读、扇入未腰斩、"
                  f"启动闭包完整（run.py 顶层依赖 {pl.get('boot_n', 0)} 件）")

    # ── 规则 18：脚本目录覆盖（硬）──
    icov = check_index_coverage(root, here, catalog=catalog)
    if icov.get("skipped"):
        print(f"toollint/index-coverage：跳过（{icov['skipped']}）")
    elif icov["error"]:
        rc = 2   # 无法读取目录或 Git 快照 ≠ 覆盖为零
        refused = True
        print("× " + icov["error"] + "（rc=2，拒绝执行）")
    else:
        if icov.get("noncanonical"):
            rc = 1
            print(f"× TOOL_CATALOG.txt 不一致：{_index_repair(True)}")
            for path in icov["extra"][:20]:
                print(f"   - 多余：{path}")
        if icov["missing"]:
            rc = 1
            print(f"× 工具目录未覆盖的脚本 {len(icov['missing'])} 个"
                  f"（{_index_repair('noncanonical' in icov)}）：")
            for s in icov["missing"][:20]:
                print("   - " + s)
            if len(icov["missing"]) > 20:
                print(f"   …… 另 {len(icov['missing']) - 20} 个")
        print(f"toollint/index-coverage：覆盖 {icov['n_scripts'] - len(icov['missing'])} / "
              f"{icov['n_scripts']}，缺 {len(icov['missing'])}")

    try:
        bdep_mis, bdep_undecl, bdep_total = check_blender_dep(here)
    except CheckUnavailable as e:
        rc = 2
        refused = True
        print(f"× 宿主声明检查无法执行（拒绝判「分叉 0」，rc=2）：{e}")
        bdep_mis, bdep_undecl, bdep_total = [], [], 0
    if bdep_mis:
        rc = 1
        print(f"× TOOLS.runner 与「文件碰不碰 bpy」分叉 {len(bdep_mis)} 个"
              "（说 py/module 却 import bpy = 进程内 import 当场炸；"
              "说 blender_* 却不碰 bpy = 白起一个 Blender）：")
        for name, runner, hb in bdep_mis:
            print(f"   - {name}: runner={runner} import_bpy={hb}")
    print(f"toollint/blender-dep：台账宿主声明分叉 {len(bdep_mis)} / "
          f"import bpy 未进台账 {len(bdep_undecl)}（盘上 import bpy 共 {bdep_total} 件，只报数）")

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
            print(f"   - {name} = {got}，rigcheck_util = {want}")
        print(f"toollint/uv-mirror：漂移 {len(mirror)}")
    elif mirror is not None:
        # 计数由查出的项数给，别在 print 里写死「N 个」——扩容时这里已经是第二次说谎（曾写 8）
        print(f"toollint/uv-mirror：{len(check_uv_threshold_names(here))} 个镜像值一致")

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

    uvcodes = check_uv_code_tables(here)
    if uvcodes:
        rc = 1
        print(f"× UV/贴图判据码表与 REV 不同源 {len(uvcodes)} 处（真源 = 探针脚本；"
              "改判据必须重跑 --write-viewer-contract 并补 configs.js 表）：")
        for name, got, want in uvcodes:
            print(f"   - {name} = {got}，应为 {want}")
        print(f"toollint/uv-code-tables：漂移 {len(uvcodes)}")
    elif uvcodes is not None:
        print(f"toollint/uv-code-tables：UV {len(_peek_codes(here, 'glb_uv_peek.py'))} 码 / "
              f"TEX {len(_peek_codes(here, 'glb_texture_peek.py'))} 码 / 两 REV 同源")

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

    absread = check_readout_abs_paths(root)
    if absread is None:
        print("toollint/readout-abs-path：SKIP（无 reports/ 且无资产台账）")
    else:
        # 证据类豁免（readout_abs_baseline）：日志原文 / 台账叙述里的绝对路径不可相对化，
        # 名单内算存量、名单外算新增；名单里已消失的条目点名要求删掉（不留死名单）。
        try:
            from readout import readout_abs_baseline as rab
            frozen = set(rab.FROZEN)
        except ImportError:
            frozen = set()
        new_abs = [h for h in absread if h[0] not in frozen]
        gone = sorted(frozen - {h[0] for h in absread})
        if new_abs:
            rc = 1
            print(f"× 读数里含「仓内绝对路径」新增 {len(new_abs)} 份（换机即废；写侧走 "
                  f"rigcheck_util.repo_rel，存量用 tools/rig/relocate_paths.py --write，`217`）：")
            for rel, ln, seg in new_abs[:15]:
                print(f"   - {rel}:{ln}  …/{seg}")
            if len(new_abs) > 15:
                print(f"   …… 其余 {len(new_abs) - 15} 份略")
        if gone:
            print("· 证据类豁免名单里这些条目已不再命中（文件删了或已相对化 → 把条目删掉）：")
            for rel in gone:
                print("   - " + rel)
        print(f"toollint/readout-abs-path：新增 {len(new_abs)} / 存量豁免 {len(absread) - len(new_abs)}")

    grow = check_reports_root_growth(root)
    if grow is None:
        print("toollint/reports-root-frozen：SKIP（单独 checkout 工具仓时无 reports/）")
    else:
        added, gone = grow
        if added:
            rc = 1
            print(f"× reports/ 根级新增散件 {len(added)} 个（**根级冻结**：新读数进 defect/part/<资产>/ "
                  f"或 <资产>_parts/，一次性件进 legacy/，`218`）：")
            for n in added[:15]:
                print(f"   - {n}")
            if len(added) > 15:
                print(f"   …… 其余 {len(added) - 15} 个略")
        print(f"toollint/reports-root-frozen：新增 {len(added)} / 名单缺项 {len(gone)}")

    gone15 = check_accounts_missing(here)
    if gone15 is None:
        print("toollint/accounts-missing：SKIP（reports/ 未独立成仓或 git 不可用）")
    else:
        if gone15:
            rc = 1
            print(f"× 账仓已跟踪却不在盘 {len(gone15)} 件（**未提交的删除**：要么提交掉，要么还原；"
                  f"留着只会让 table/critique 静默拿空读数——`219`/`720` §七）：")
            for n in gone15[:12]:
                print(f"   - {n}")
            if len(gone15) > 12:
                print(f"   …… 其余 {len(gone15) - 12} 件略")
        print(f"toollint/accounts-missing：缺失 {len(gone15)}")

    fpres = check_readout_fingerprints(here)
    if fpres is None:
        print("toollint/readout-fp：SKIP（无 reports/）")
    else:
        new_bad, fp_gone, unattributed = fpres
        if new_bad:
            rc = 1
            print(f"× 读数缺指纹 {len(new_bad)} 份（最小契约 = src_sha* + *rev* 双键；"
                  f"mtime 门控下旧读数永不重算的病根——2026-12-02 普查，`720`）：")
            for n in new_bad[:12]:
                print(f"   - {n}")
            if len(new_bad) > 12:
                print(f"   …… 其余 {len(new_bad) - 12} 份略")
        if unattributed:
            rc = 1
            print(f"× 读数裸 `rev` 无归属 {len(unattributed)} 份（R38-F8：裸 rev 不是判据版本的"
                  f"同义词——值是什么从不追问，等于「写个数字就换绿」）：")
            for n, det in unattributed[:12]:
                print(f"   - {n}  rev={det}")
            if len(unattributed) > 12:
                print(f"   …… 其余 {len(unattributed) - 12} 份略")
            print("   修法：改用具名键（tool_rev / defect_rev / g1gate_rev）；"
                  "一次性脚本至少写成 {tool: \"<脚本名>.py\", rev: N} 让 rev 说得出是谁算的")
        if fp_gone:
            print(f"· 指纹名单缺项 {len(fp_gone)} 份（已补指纹/已删 → 把 readout_fp_baseline 里的条目删掉）：")
            for n in fp_gone[:12]:
                print(f"   - {n}")
        print(f"toollint/readout-fp：新增缺指纹 {len(new_bad)} / 裸 rev 无归属 "
              f"{len(unattributed)} / 名单缺项 {len(fp_gone)}")

    rc = _emit_stock_rules(here, rc)

    # fast 层的两条元检查（hook / guard-wiring）也必须进 full：full 必须是 fast 的超集，
    # 否则 CI 跑 --tier full 反而比提交前少查两条，且只看 full 的报告会以为全绿。
    for _fn, _tag in ((check_hook_integrity, "hook-integrity"),
                      (check_guard_wiring, "guard-wiring")):
        try:
            _trc, _tmsg = _tier_verdict(_fn.__name__, _fn(here))
        except Exception as e:  # noqa: BLE001
            _trc, _tmsg = 2, f"判不了（{type(e).__name__}: {e}）"
        rc = max(rc, _trc)
        print(f"toollint/{_tag}：{_tmsg}")

    unbound = check_unbound_names(here, scope="all")
    if unbound:
        rc = 1
        print(f"× 脚本里读到从未绑定的名字 {len(unbound)} 处（跑到该行必 NameError，语法检查看不见，`215` §五）：")
        for f, no, what in unbound[:20]:
            print(f"   - {f}:{no}  {what}")
        if len(unbound) > 20:
            print(f"   …… 其余 {len(unbound) - 20} 处略")
    print(f"toollint/unbound-name：未绑定 {len(unbound)}")

    rcm = check_render_common_mirror(here)
    if getattr(rcm, "get", None) and rcm.get("skipped"):
        print(f"toollint/render-common-mirror：跳过（{rcm.get('skipped')}）")
        rcm = []
    elif rcm:
        rc = 1
        print(f"× 渲染口径脱源 {len(rcm)} 处（灰模/带材质光照与正交相机单源在 render_common.py，"
              f"三脚本只许 import 调用，不许内联再抄——2026-12-03 view_compare 漏抄 outline/aa 的教训，`1007`）：")
        for n in rcm[:20]:
            print(f"   - {n}")
        print(f"toollint/render-common-mirror：漂移 {len(rcm)}")
    else:
        print("toollint/render-common-mirror：三脚本口径同源 render_common")

    # ── 规则 18–23：R38 审计派生规则组（实现体 toollint_rules.py；存量按文件计数冻结）──
    # 为什么按「文件计数」而不是逐行白名单：行号会随无关编辑漂移，逐行名单一漂就误报
    # 「新增」；计数只拦「同一文件里这类写法又变多了」。实际 < 允许 ⇒ 提示下调名单。
    from infrastructure.lint import toollint_rules as trules
    from infrastructure.lint import toollint_rules_baseline as trbase
    r38 = [
        ("exit-code", "SystemExit(字符串) 的退出码是 1，而 run.py 只拦 rc≥2（deliver 会假绿）",
         trules.check_exit_code_contract(here)),
        ("test-exit", "test_*.py 的 __main__ 不传失败码（selftest 对判据漂移零判别力）",
         trules.check_test_exit_code(here)),
        ("dead-fallback", "死兜底 seq[0] or cand[0] / .get(k, {}).get(x)（值为 None 时崩）",
         trules.check_dead_fallback(here)),
        ("polygon-fan", "多边形面积按「全部顶点对」求和（应为三角扇：quad 1.5× / 五边形 2.17×）",
         trules.check_polygon_area_fan(here)),
        ("atomic-tmp", "原子写临时名是定值（并发写同一目标互踩，应带 pid/uuid）",
         trules.check_atomic_tmp_unique(here)),
        ("asset-ptr", "files.* 指针是资产目录相对（规范 = 仓根相对，docs/714）",
         trules.check_asset_ptr_canonical(root)),
        ("import-order", "仓内模块的 import 早于路径自举 / 排在模块 docstring 之前（脚本起不来）",
         trules.check_import_order(here)),
        ("silent-broad-except", "静默吞未知异常（except Exception 后仅 pass/continue）只罚增量，R43-F5",
         trules.check_silent_broad_except(here)),
        ("banner-visible", "判词横幅前缀不在台账 digest 里（run.py 的 keep 摘要会整行吞掉，R44）",
         check_visible_banner(here)),
    ]
    for key, why, hits in r38:
        stock = dict(trbase.STOCK.get(key) or {})
        byfile = {}
        for h in hits:
            byfile[h[0]] = byfile.get(h[0], 0) + 1
        new_n = sum(max(0, n - stock.get(f, 0)) for f, n in byfile.items())
        stock_n = sum(min(n, stock.get(f, 0)) for f, n in byfile.items())
        if new_n:
            rc = 1
            print(f"× {why}：新增 {new_n} 处（存量 {stock_n} 处已冻结）：")
            for f, ln, what in hits:
                if byfile.get(f, 0) <= stock.get(f, 0):
                    continue   # 该文件仍在存量内，不逐条打
                print(f"   - {f}:{ln}  {what}")
        down = sorted(f for f, n in byfile.items() if n < stock.get(f, 0))
        if down:
            print(f"· toollint/{key} 名单可下调：{', '.join(down)}"
                  "（实际低于名单值 → 改小 toollint_rules_baseline.STOCK）")
        print(f"toollint/{key}：新增 {new_n} / 存量 {stock_n}")
    # ── 例外表的键必须还是当前资产（改名/删件后那一腿静默不跑，docs/1017 §五）──
    try:
        from tripo import tripo_pipeline as _tpipe
        drift = _tpipe.drift(here)
    except Exception:
        drift = []
    if drift:
        rc = 1
        print(f"× configs/tripo_pipeline.json 有 {len(drift)} 个键不是当前资产"
              "（按全名取配置 → 旧键永远读不到，那件看起来在表里、其实每次都被跳过）：")
        for k in drift:
            print(f"   - {k}")
    print(f"toollint/tripo-config：漂移 {len(drift)}")

    # ── 规则 25：写死资产名（按**字面量**冻结，docs/1017 §七）──
    # 不用「每文件 N 处」的总数口径：名字表从 status 派生，数据一改名，存量代码的旧字面量
    # 会突然多匹配一个名字，总数就变——会对着一行没动过的代码报红（实测 obj_facing 的「和服」注记）。
    from infrastructure.lint import name_lint_baseline as nlbase
    name_res = name_lint_scan(here)
    if name_res is None:
        print("· 规则 25 跳过：无 reports/status.json，名字表为空时不能判字面量是否消失")
        print("toollint/hardcoded-asset-name：跳过（无名字表）")
    else:
        new_h, gone_h = name_res
        if new_h:
            rc = 1
            print(f"× 脚本代码字面量里新写死资产名/服装名 {len(new_h)} 处"
                  "（该从 status 派生，改名会静默失效；docs/773 轴 2）：")
            for f, no, lit in new_h[:20]:
                print(f"   - {f}:{no}  「{lit[:60]}」")
            if len(new_h) > 20:
                print(f"   …… 其余 {len(new_h) - 20} 处略")
            print("   改法三选一：搬进数据（configs/*.json 或 asset.json）/ 改成从 status 派生 / "
                  "确属冻结件就加 `# name-ok: 理由`")
        if gone_h:
            print(f"· 规则 25 名单可收紧 {len(gone_h)} 条（字面量已不在或次数变少 → 改小 name_lint_baseline.FROZEN）：")
            for f, lit in gone_h[:8]:
                print(f"   - {f}  「{lit[:50]}」")
        print(f"toollint/hardcoded-asset-name：新增 {len(new_h)} / 冻结 {sum(sum(v.values()) for v in nlbase.FROZEN.values())}")
    if refused:
        rc = 2   # 末判只看「能不能判」：拒跑优先（12-06，静默吞异常把 rc 盖成 1 暴露的次序 bug）
    if _PROF:
        _prof_report()      # 耗时账单打在总判词之前：guard 只读末行做摘要，别被它带偏
    print(f"toollint：{'OK' if rc == 0 else 'FAIL'}")   # 末行总判词：guard 取 last_line 做摘要，别让它读到分项名
    return rc


def _diff_py(here: Path, since: str = "", *, include_init: bool = False):
    """本次改动的规范脚本：路径、**新增**路径、每文件新增行号（含重命名/复制）。

    `since` 为空 = 只看 staged（pre-commit 形态）；给了 rev = `rev...HEAD`
    （CI 形态：分支相对基线的全部改动）。

    为什么行号：改了老文件的一行，不该被这文件里的历史违规连坐（7a/7b 同一个坑）。
    2026-12-20：旧 `--diff-filter=AM` 漏掉重命名（git 默认检测为 R），族目录里
    `git mv old.py new.py && 改内容` 的提交在 pre-commit 整件跳过；现按 `--name-status -z -M`
    解析 R/C 的目标路径，并用旧+新两路径做行级 diff，避免把重命名误判成「整份新文件」。
    """
    import subprocess

    rng = ["--cached"] if not since else [f"{since}...HEAD"]

    def _keep(p: str) -> bool:
        # 存在性也判：区间里被加又被删的件（并行会话常见）不该参与行级判据；
        # 2026-12-19：不再要求 `"/" not in p`——族/分层目录化后脚本都在子目录。
        return (p.endswith(".py") and (include_init or Path(p).name != "__init__.py")
                and (here / p).is_file())

    r = run_capture(git_argv(str(here), "diff", *rng, "-M", "-z", "--name-status",
                             "--diff-filter=AMCRT"))
    toks = [t for t in (r.stdout or "").split("\0") if t != ""]
    files, newf, olds = [], set(), {}
    i = 0
    while i < len(toks):
        st = toks[i]; i += 1
        if st[:1] in ("R", "C"):
            if i + 1 >= len(toks):
                break
            old, new = toks[i], toks[i + 1]; i += 2
            if _keep(new):
                files.append(new)
                if st[:1] == "R":
                    olds[new] = old
                else:
                    newf.add(new)
        else:
            if i >= len(toks):
                break
            path = toks[i]; i += 1
            if _keep(path):
                files.append(path)
                if st == "A":
                    newf.add(path)
    files = sorted(set(files))
    added = {}
    for rel in files:
        paths = [rel] + ([olds[rel]] if rel in olds else [])
        r = run_capture(git_argv(str(here), "diff", *rng, "-M", "-U0", "--no-color",
                                 "--", *paths))
        added[rel] = added_line_numbers(r.stdout)
    return files, newf, added


def _new_py_all(here: Path, since: str = ""):
    """本次新增（A）的全部 `.py` 相对路径（任意层级）；给 stdio-guard 等新件级规则用。"""
    rng = ["--cached"] if not since else [f"{since}...HEAD"]
    r = run_capture(git_argv(str(here), "diff", *rng,
                             "--name-only", "-z", "--diff-filter=A"))
    return sorted(p for p in (r.stdout or "").split("\0")
                  if p.endswith(".py") and (here / p).is_file())


def _diff_py_all(here: Path, since: str = ""):
    """全层级行级规则保留 __init__.py，并复用同一份重命名行号口径。"""
    files, _, added = _diff_py(here, since, include_init=True)
    return files, added


def _staged_undefined_hits(here: Path, paths, added):
    """本次新增行里的未定义名（flake8 F821，全层级）。返回 (hits, why)。

    只认新增行：老文件没改到的历史问题不连坐（与其余行级规则同一契约）。
    flake8 不可用时回退 unbound_scan（文件级近似）并返回 why 供调用方打印。
    """
    raw, why = _flake8_f821(here, list(paths))
    if raw is None:
        from diagnostics.probes import unbound_scan
        out = []
        for rel in paths:
            for ln, name, snippet in unbound_scan.scan_file(str(here / rel)):
                if ln in (added.get(rel) or ()):
                    out.append((rel, ln, "%s  |  %s" % (name, snippet)))
        return sorted(out), why
    lines_cache, out = {}, []
    for rel, ln, _col, name in raw:
        if ln not in (added.get(rel) or ()):
            continue
        snippet = _snippet_of(here, rel, ln, lines_cache)
        out.append((rel, ln, "%s  |  %s" % (name, snippet)))
    return sorted(out), why


def _staged_py(here: Path):
    """兼容旧名：pre-commit 形态（等价 `_diff_py(here, "")`）。"""
    return _diff_py(here, "")


def run_fast(root: Path, here: Path, since: str = "") -> int:
    """pre-commit 形态（D7-7c；2026-12-20 起覆盖**全部 staged .py**，不限根级）。

    行级判据只认本次新增行；`scripts-increment` / `stdio-guard` 仍只针对新增根级脚本。
    选型：留「新件最容易踩、且能定位到行」的规则——未收编、stdio 兜底、unbound-name
    （flake8 F821，全层级）、退出码契约 / test 退出码 / 死兜底 / 多边形扇 / 原子临时名 /
    静默吞异常 / 写死资产名 / 横幅可见 / open-ww / json-atomic / except-pass / dead-defs /
    open-encoding / mixed-return / exit-in-library。子目录文件的命中坐标统一为相对路径。
    不跑：016 覆盖、台账三方一致、UV/flag 镜像、three 缓存、viewer 契约、docs 跨仓引用——
    这些是全树一致性、且由并行会话共同决定，拿它们拦单人提交只会逼出 SKIP_PRECOMMIT。
    """
    all_py, newf, added = _diff_py(here, since, include_init=True)
    files = [p for p in all_py if Path(p).name != "__init__.py"]
    newf.intersection_update(files)
    new_all = _new_py_all(here, since)
    where = f"相对 {since}" if since else "本次"
    if not files and not all_py:
        print(f"toollint(fast)：{where}没有 .py 改动（跳）")
        return 0
    rc = 0

    # 2026-12-20：staged 只动了子目录脚本时，旧实现直接「没有根级改动（跳）」→
    # tools/ workflows/ diagnostics/ scripts/ tests/ archive/ 的缺陷无人判。
    # 现在行级规则统一只扫本次 staged 的 .py（相对路径），子目录文件的命中按相对路径匹配新增行。
    fileset = set(files)
    staged_only = set(all_py)
    keep_set = set(files) | staged_only

    def _new_hits(hits):
        return [h for h in hits if h[0] in keep_set and h[1] in (added.get(h[0]) or set())]

    if files:
        nf_stems = sorted(p[:-3] for p in newf)
        sinc = check_scripts_increment(root, here, extra=nf_stems, only=set(nf_stems))
        if sinc["error"]:
            rc = 1
            print("× " + sinc["error"])
        else:
            nu = sinc["new_unregistered"]
            if nu:
                rc = 1
                print(f"× 本次新增未收编的根级脚本 {len(nu)} 个（进 rigcheck_tools.TOOLS / 挂 run.py 子命令 / 被根级脚本引用）：")
                for x in nu:
                    print("   - " + x + ".py")
            if nf_stems:
                print(f"toollint(fast)/scripts-increment：本次新增 {len(nf_stems)}，未收编 {len(nu)}")
            else:
                print("toollint(fast)/scripts-increment：本次无新增根级脚本（跳）")

    # 2026-12-20：stdio-guard 不再限根级新件；任意层级本次新增的 .py 只要有 __main__ 且打印
    # GBK 外字符、无 ensure_utf8_stdio/reconfigure 就拦（子目录新脚本同样会 `python x.py | tail`）。
    stdio = check_stdio_guard(here, only=new_all)
    if stdio:
        rc = 1
        print(f"× 本次新增的直跑件打印 ✓⚠→ 却没有 stdio 兜底 {len(stdio)} 个（入口加 rigcheck_util.ensure_utf8_stdio()）：")
        for s in stdio:
            print("   - " + s)
    print(f"toollint(fast)/stdio-guard：{len(stdio)}")

    from infrastructure.lint import toollint_rules as trules
    rules = [
        # 收敛时「删了赋值/import，留下消费」是本仓最高频的真 bug 形状（12-02 `fr`、12-09 `out`、
        # 12-11 `_stretch` / `riglib.*` 七处）。以前它只在全量 toollint 里报 15 条存量、
        # 不在钩子里 → 新的一直进得来。接进 fast 后只判本次 + 行，存量不连坐。
        ("unbound-name", "读到从未绑定的名字（跑到该行必 NameError）",
         _staged_undefined_hits(here, all_py, added)[0]),
        ("exit-code", "SystemExit(字符串) 退出码是 1，run.py 只拦 rc≥2",
         trules.check_exit_code_contract(here, only=staged_only)),
        ("test-exit", "test_*.py 的 __main__ 不传失败码",
         trules.check_test_exit_code(here, only=staged_only)),
        ("dead-fallback", "死兜底 seq[0] or cand[0] / .get(k, {}).get(x)",
         trules.check_dead_fallback(here, only=staged_only)),
        ("polygon-fan", "多边形面积按全部顶点对求和（应三角扇）",
         trules.check_polygon_area_fan(here, only=staged_only)),
        ("atomic-tmp", "原子写临时名是定值（并发互踩）",
         trules.check_atomic_tmp_unique(here, only=staged_only)),
        ("import-order", "仓内模块 import 早于路径自举 / 排在 docstring 之前",
         trules.check_import_order(here, only=staged_only)),
        ("silent-broad-except", "静默吞未知异常（except Exception 仅 pass/continue）",
         trules.check_silent_broad_except(here, only=staged_only)),
        ("asset-name", "代码字面量新写死资产名/服装名",
         trules.check_hardcoded_asset_name(here, only=staged_only)),
        ("banner-visible", "判词横幅前缀不在台账 digest（run.py keep 摘要会吞掉）",
         check_visible_banner(here, only=staged_only)),
        ("open-ww", "open() 不在 with 里（泄漏/半截文件；只拦超出冻结计数的）",
         trules.check_open_without_with(here, only=staged_only, raw=True)["new"]),
        ("json-atomic", "json.dump(..., open(p,'w')) 未走 atomic 写（半截 JSON = 坏读数）",
         trules.check_inline_json_dump(here, only=staged_only, raw=True)["new"]),
        ("except-pass", "except …: pass（失败被吞成静默继续）",
         trules.check_except_pass(here, only=staged_only, raw=True)["new"]),
        ("dead-defs", "重复 def 覆盖 / return 之后的死代码",
         trules.check_dead_defs(here, only=staged_only)["new"]),
        ("open-encoding", "文本 open 无 encoding（locale 依赖）",
         trules.check_open_no_encoding(here, only=staged_only, raw=True)["new"]),
        ("mixed-return", "同函数裸 return 与返回值混用",
         trules.check_mixed_return(here, only=staged_only, raw=True)["new"]),
        ("exit-in-library", "被 import 的模块里 sys.exit/input",
         trules.check_exit_in_library(here, only=staged_only, raw=True)["new"]),
    ]
    for key, why, hits in rules:
        keep = _new_hits(hits)
        if keep:
            rc = 1
            print(f"× {why}：本次新增 {len(keep)} 处：")
            for hit in keep[:10]:
                # 各规则命中形状不一（有 3 元组也有 4 元组：asset-name 多带一个命中的字面量）。
                # 2026-12-11 实测：写死 3 元组解包 → asset-name 一有命中就整条 lint 崩掉，
                # 而崩掉的 rc=1 读起来像「有违规」，实际是「没判完」（同 D-01 家族）。
                print(f"   - {hit[0]}:{hit[1]}  {hit[2]}"
                      + (f"  {hit[3]}" if len(hit) > 3 else ""))
            if len(keep) > 10:
                print(f"   …… 其余 {len(keep) - 10} 处略")
        print(f"toollint(fast)/{key}：{len(keep)}")

    # rc=2 与 rc=1 分开说：前者是「没判成」，后者才是「有违规」，别让人拿着 2 去改代码
    verdict = {0: "OK", 1: "FAIL", 2: "拒判"}.get(rc, f"rc={rc}")
    n_other = sum(1 for p in all_py if "/" in p)
    shown = files or [p for p in all_py if "/" in p]
    print(f"toollint(fast)：{verdict}  （判了 {len(files)} 个根级 + {n_other} 个非根级 .py："
          f"{', '.join(shown[:6])}{' …' if len(shown) > 6 else ''}）")
    return rc


def _prune_text(src: str, block, key: str, value):
    """在基线 .py 源码里删/改一条字面量，返回 (新源码, 是否改到)。

    `block is None` → 平铺集合（`scripts_root_baseline` 的 `    "stem",`，一行一条）；
    `block == "x.py"` → 只动那个文件块里的 `"literal": N`。

    **必须支持单行内联块**：`name_lint_baseline` 里就有
    `"diagnostics/probes/repack_scale_probe.py": {"千恋万花-鞍马小春": 1, "常服": 1, ...},`
    ——第一版按「一行一条」写，对这类块**静默 no-op**（剪了 6 条却一条没落地），
    正是本项目反复出现的「工具说做了、其实没做」。所以这里返回 `hit`，调用方必须核对。
    """
    if block is None:
        pat = re.compile(r'^    "%s",\n' % re.escape(key), re.M)
        new, n = pat.subn("", src)
        return new, n > 0

    if block == "<counts>":
        # 顶层按文件计数冻结：`    'x.py': 3,`（open-ww / except-pass / json-atomic / open-encoding）
        q = "[\"']" + re.escape(key) + "[\"']"
        if value is None:
            pat = re.compile(r"^    %s\s*:\s*\d+,?\s*\n" % q, re.M)
            new, n = pat.subn("", src)
            return new, n > 0
        pat = re.compile(r"^(    %s\s*:\s*)\d+" % q, re.M)
        new, n = pat.subn(lambda m: m.group(1) + str(int(value)), src, count=1)
        return new, n > 0

    # 定位文件块：`    "x.py": {` … 配对的 `},`
    m = re.search(r'^    "%s": \{' % re.escape(block), src, re.M)
    if not m:
        return src, False
    i, depth = m.end(), 1
    while i < len(src) and depth:
        c = src[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                break
        i += 1
    body = src[m.end():i]
    lit = re.escape('"%s"' % key)
    if value is None:
        # 三种形态都要认：后面带逗号 / 它是最后一项（前面带逗号）/ 块里**只有它这一项**
        # （`{"lit": 1}` 既无前逗号也无后逗号——第一版漏了这种，prune 报「计划了没剪到」）。
        nb, n = re.subn(lit + r": \d+,\s*", "", body)
        if not n:
            nb, n = re.subn(r",\s*" + lit + r": \d+", "", body)
        if not n:
            nb, n = re.subn(lit + r": \d+", "", body)
            if n:
                if not nb.strip(" ,\n\t"):
                    # 块空了：整块删掉（缺键等价于 0 额度，比留 `{}` 干净）
                    end = i + 1
                    if src[end:end + 1] == ",":
                        end += 1
                    if src[end:end + 1] == "\n":
                        end += 1
                    return src[:m.start()] + src[end:], True
                nb = re.sub(r",\s*,", ",", nb)
                nb = re.sub(r"\{\s*,", "{", nb)
                nb = re.sub(r",\s*\}", "}", nb)
    else:
        nb, n = re.subn(lit + r": \d+", '"%s": %d' % (key, value), body)
    if not n:
        return src, False
    return src[:m.end()] + nb + src[i:], True


REF_SKIP_DIRS = {".git", ".work", "upstream", "node_modules", "__pycache__", ".venv", "legacy"}


def _refs_index(root: Path, suffixes=(".py", ".md")) -> list:
    """把 .py / .md 全文读一次建成索引。

    用 os.walk 早剪目录（rglob 会把 rigcheck-dist 里的几千张 PNG 也 stat 一遍，
    在虚拟机盘上单个 index 要 3 分钟）；`legacy/` 整支跳过——归档件本身就是被问的对象。
    """
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in REF_SKIP_DIRS]
        for fn in filenames:
            if not fn.endswith(suffixes):
                continue
            p = Path(dirpath) / fn
            if not p.is_file():
                continue
            rel = str(p.relative_to(root))
            if rel.startswith("_rigcheck/reports/legacy/"):
                continue
            try:
                out.append((rel, p.read_text(encoding="utf-8", errors="ignore")))
            except OSError:
                continue
    return out


def _hit(name: str, text: str) -> bool:
    if name in text:
        return True
    stem = name.rsplit(".", 1)[0]
    return len(stem) > 8 and stem in text


def triage_reports_root(root: Path, write: bool = False) -> int:
    """`reports/` 根级散件分诊：能挪的挪进 legacy，动不得的写进冻结名单并说明理由。

    §十七 校准后定的口径：根级散件的判据是「**根级只减不增**」，但一刀切会切到两种活件——
      · 代码按 `reports/<名字>` 读写的（路径就是契约，挪了工具就找不到读数）；
      · 文档按路径引用的证据件（挪了引用失效，而改文档比留件更险）。
    于是分诊而不是硬删：**无引用的挪走 + 有引用的入名单并写明是谁在引用**。
    """
    import json as _json
    import os as _os
    got = check_reports_root_growth(root)
    if got is None:          # 单独 checkout 工具仓时没有 reports/，无件可诊
        print("triage：无 reports/（跳过）")
        return 0
    added, _gone = got
    rep = reports_root(effective_tool_root(root))   # 单源（tests/test_reports_root 钉：不许裸拼）
    idx = _refs_index(root)
    py = [(r, t) for r, t in idx if r.endswith(".py") and not r.endswith("reports_root_baseline.py")]
    md = [(r, t) for r, t in idx if r.endswith(".md")]
    live, docref, orphan = [], [], []
    for name in added:
        rs = [r for r, t in py if _hit(name, t)]
        if rs:
            live.append((name, rs[:3]))
            continue
        ds = [r for r, t in md if _hit(name, t)]
        if ds:
            docref.append((name, ds[:2]))
            continue
        orphan.append(name)

    print(f"reports 根级散件分诊：共 {len(added)} 件")
    print(f"  · 代码引用（路径即契约）{len(live)} 件 → 入冻结名单")
    for n, r in live:
        print(f"      {n}  ← {', '.join(r)}")
    print(f"  · 文档引用（证据件）{len(docref)} 件 → 入冻结名单")
    for n, r in docref:
        print(f"      {n}  ← {', '.join(r)}")
    print(f"  · 无引用 {len(orphan)} 件 → 迁 reports/legacy/root_dump_2026-12-12/")

    if not write:
        print("   （干跑。确认后加 --write：移件 + 补名单；移完重跑 toollint 复核）")
        return 0

    dest = rep / "legacy" / "root_dump_2026-12-12"
    dest.mkdir(parents=True, exist_ok=True)
    moved, miss = [], []
    for name in orphan:
        src = rep / name
        if not src.exists():
            miss.append(name)
            continue
        tracked = run_capture(git_argv(str(rep), "ls-files", "--error-unmatch", name)).returncode == 0
        tgt = dest / name
        if tracked:
            git_run(str(rep), "mv", name, str(tgt.relative_to(rep)), check=True)
        else:
            _os.replace(src, tgt)
        moved.append(name)
    (dest / "INDEX.md").write_text(
        "# 根级散件归档（2026-12-12）\n\n"
        "由 `python _rigcheck/toollint.py --triage-reports --write` 迁出。\n"
        "判据：`reports/` **根级只减不增**（规则 14，docs/218）；这些件在 .py / .md 里都没有引用，\n"
        "属于一次性 survey / trial 读数，进 `legacy/` 归档（内容原样，未改动）。\n\n"
        "## 清单（%d 件）\n\n" % len(moved)
        + "".join(f"- `{n}`\n" for n in moved), encoding="utf-8")

    # 名单：把「有引用」的写进 FROZEN，理由随条目写
    base = here_path = Path(__file__).resolve().parent / "infrastructure" / "ci" / "reports_root_baseline.py"
    src_text = base.read_text(encoding="utf-8")
    tail = "])"
    assert src_text.rstrip().endswith(tail), "名单文件尾部不是 ])"
    lines = [f'    # 2026-12-12 分诊入名单（{len(live)} 件代码契约 + {len(docref)} 件文档证据）：'
             f"挪走会让工具/引用失效，保留根级并写明是谁在引用。"]
    for n, r in live:
        lines.append(f'    #   {n}  ← {", ".join(r)}')
    for n, r in docref:
        lines.append(f'    #   {n}  ← {", ".join(r)}')
    lines += [f'    "{n}",' for n, _ in live + docref]
    idx = src_text.rindex(tail)
    new_text = src_text[:idx] + "\n".join(lines) + "\n" + src_text[idx:]
    compile(new_text, str(base), "exec")
    import rigcheck_util as _u
    _u.atomic_write_text(base, new_text)

    print(f"   已移 {len(moved)} 件；名单 +{len(live) + len(docref)} 条")
    if miss:
        print(f"× {len(miss)} 件在清单里但盘上没有：{miss[:5]}")
        return 2
    print("triage：完成（重跑 toollint 复核 added 应为 0）")
    return 0


def prune_baselines(here: Path, write: bool = False) -> int:
    """把三份基线里「已经不再成立」的条目剪掉（对标 `eslint --prune-suppressions`）。

    为什么要有：三条规则（17 增量收编 / 25 写死名字 / 24 静默吞）都只罚新增、存量冻结，
    存量一旦被修掉，基线里就留下**永远为 0 的额度**——它不报错，只是把「允许再犯」留着。
    人肉维护的结果是本轮实测：名单缺项 25 条、可收紧 6 条，攒成一条只告警的噪声。

    只剪「文件已不在盘 / 字面量次数已变少」，**不新增任何额度**（这是 prune，不是放宽）。
    """
    import json as _json
    edits = []   # (path, block, key, value|None, 说明)
    here = Path(here).resolve()

    # ① 根级脚本冻结名单：文件已不在盘
    try:
        from infrastructure.ci import scripts_root_baseline as srb
        scripts = set(_scripts(here))
        gone = sorted(set(srb.FROZEN) - scripts)
        for stem in gone:
            edits.append((here / "infrastructure" / "ci" / "scripts_root_baseline.py", None, stem, None,
                          f"根级脚本已不在盘：{stem}"))
    except Exception as e:  # noqa: BLE001
        print(f"· scripts_root_baseline 跳过：{e}")

    # ② 写死资产名：字面量已消失 / 次数变少
    try:
        from infrastructure.lint import name_lint_baseline as nlbase
        from infrastructure.lint import toollint_rules as _tr
        if not _tr.asset_names(here):
            print("· name_lint_baseline 跳过：无 reports/status.json，名字表为空时"
                  " check 返回 [] 不能当成「字面量都已消失」（否则会误删全量冻结）")
        else:
            hits = _tr.check_hardcoded_asset_name(here)
            _, gone_h = _tr.name_lint_verdict(hits, nlbase.FROZEN)
            from collections import Counter
            actual = Counter((f, lit) for f, _no, _n, lit in hits)
            for f, lit in gone_h:
                n = actual.get((f, lit), 0)
                edits.append((here / "infrastructure" / "lint" / "name_lint_baseline.py", f, lit, n or None,
                              f"{f} 「{lit[:40]}」→ {'删除' if not n else n}"))
    except Exception as e:  # noqa: BLE001
        print(f"· name_lint_baseline 跳过：{e}")

    # ③ 静默吞异常：名单值可下调
    try:
        from infrastructure.lint import toollint_rules_baseline as trb
        from infrastructure.lint import toollint_rules as _tr
        hit2 = _tr.check_silent_broad_except(here)
        from collections import Counter
        per = Counter(h[0] for h in hit2)
        for fname, cap in list((trb.STOCK.get("silent-broad-except") or {}).items()):
            if per.get(fname, 0) < cap:
                edits.append((here / "infrastructure" / "lint" / "toollint_rules_baseline.py", "silent-broad-except",
                              fname, per.get(fname, 0) or None,
                              f"{fname}: {cap} → {per.get(fname, 0)}"))
    except Exception as e:  # noqa: BLE001
        print(f"· toollint_rules_baseline 跳过：{e}")

    # ④ 其余按文件计数冻结的基线：open-ww / except-pass / json-atomic / open-encoding
    from collections import Counter
    import importlib
    from infrastructure.lint import toollint_rules as tr
    for modname, fn_name, key in (
        ("infrastructure.ci.open_ww_baseline", "check_open_without_with", "open-ww"),
        ("infrastructure.ci.except_pass_baseline", "check_except_pass", "except-pass"),
        ("infrastructure.lint.json_atomic_baseline", "check_inline_json_dump", "json-atomic"),
        ("infrastructure.lint.open_encoding_baseline", "check_open_no_encoding", "open-encoding"),
    ):
        try:
            mod = importlib.import_module(modname)
            check = getattr(tr, fn_name)
            res = check(here)
            shrunk = res.get("shrunk") or []
            if not shrunk:
                continue
            probe = check(here, frozen={f: 0 for f in shrunk})
            actual = Counter(it[0] for it in probe["new"])
            for fname in shrunk:
                n = actual.get(fname, 0)
                cap = int((getattr(mod, "FROZEN", {}) or {}).get(fname, 0))
                edits.append((Path(mod.__file__), "<counts>", fname, n or None,
                              f"{key}: {fname} {cap} -> {n}"))
        except Exception as e:  # noqa: BLE001
            print(f"· {key} 基线剪枝跳过：{e}")

    if not edits:
        print("prune：各基线都已是当前形状，没有可剪条目")
        return 0
    print(f"prune：可剪 {len(edits)} 条")
    for path, _b, _k, _v, note in edits:
        print(f"   - {path.name}: {note}")
    if not write:
        print("   （干跑。确认后加 --write 落盘；`--write` 会按文件原子写）")
        return 0

    import rigcheck_util as _u
    touched, missed = {}, []
    for path, block, key, value, note in edits:
        src = touched.get(path) or path.read_text(encoding="utf-8")
        new, ok = _prune_text(src, block, key, value)
        touched[path] = new
        if not ok:
            missed.append(note)          # 计划了却没剪到 ⇒ 必须出声，不许静默 no-op
    for path, src in touched.items():
        if src == path.read_text(encoding="utf-8"):
            continue
        compile(src, str(path), "exec")      # 剪坏了立刻炸，不写盘
        _u.atomic_write_text(path, src)
        print(f"   写回 {path.name}")
    if missed:
        print(f"× prune：{len(missed)} 条**计划了但没剪到**（格式不认识 ⇒ 改这里的解析，别当成功）：")
        for m_ in missed:
            print("   - " + m_)
        return 2
    print("prune：完成（重跑 toollint 复核）")
    return 0


TREE_RULES = [
    ("unbound-name", "读到从未绑定的名字", lambda h: check_unbound_names(h)),
    ("exit-code", "SystemExit(字符串) 退出码 1", lambda h: _tr().check_exit_code_contract(h)),
    ("test-exit", "test_*.py __main__ 不传失败码", lambda h: _tr().check_test_exit_code(h)),
    ("dead-fallback", "死兜底 seq[0] or / .get(k,{}).get", lambda h: _tr().check_dead_fallback(h)),
    ("polygon-fan", "多边形面积按全顶点对求和", lambda h: _tr().check_polygon_area_fan(h)),
    ("atomic-tmp", "原子写临时名定值", lambda h: _tr().check_atomic_tmp_unique(h)),
    ("import-order", "仓内 import 早于路径自举", lambda h: _tr().check_import_order(h)),
    ("silent-broad-except", "静默吞未知异常", lambda h: _tr().check_silent_broad_except(h)),
    ("def-drift", "同名重定义", lambda h: check_def_drift(h)),
]


def _tr():
    from infrastructure.lint import toollint_rules
    return toollint_rules


def run_tree(path: Path) -> int:
    """拿本仓「与项目约定无关」的 9 条判据去量任意一棵树（2026-12-12，对照参考仓用）。

    为什么单开一个入口：`run()` 假设这里有 run.py / docs/016 / reports/status.json，
    对别人的仓整套跑只产出「跳过」。对照要的是代码卫生本身，并且**必须递归**——
    参考仓 168 个 .py 全在子目录，扁平口径一个也看不见。
    """
    import os
    os.environ["TOOLLINT_SCOPE"] = "all"
    st = scan_stats(path)
    print(f"[tree] {path}")
    print(f"  视野：根级 {st['root']} / 全树 {st['all']} 个 .py（递归）")
    print("· " + provenance_label(scan_provenance(path)))
    total = 0
    for key, why, fn in TREE_RULES:
        try:
            hits = list(fn(path) or [])
        except Exception as e:  # noqa: BLE001
            print(f"  × {key}：判不了（{type(e).__name__}: {e}）")
            continue
        total += len(hits)
        print(f"  {key:20s} {len(hits):4d}  {why}")
        for h in hits[:5]:
            where = f"{h[0]}:{h[1]}" if isinstance(h, tuple) and len(h) >= 2 else str(h)
            print(f"      - {where}")
    print(f"[tree] 合计 {total} 处（形状，不是判决——要抽样定精度）")
    return 1 if total else 0


# ── 契约驱动的层级执行（2026-12-13，pre-push 用）────────────────────────────
# 与 `run_fast`（`--fast`，提交期**增量**口径）不是一回事：
#   · `run_fast`：只看本次 staged 的根级脚本 + 只认本次新增行，约 2.9s，接在 pre-commit
#   · `run_tier("fast")`：跑 `rule_contract` 里 tier=fast 的**全部**规则（全量口径），约 9.7s，接在 pre-push
# 规则集合**只从 rule_contract 取**，这里不再手抄一份名单（两份名单必然漂移）。
# 契约里登记了但没有调用适配 ⇒ 直接 rc=2，不静默跳过——「漏跑一条」比「跑慢」严重得多。
# ── fast 层运行时注册表：一条规则只在一处登记（tag / fix / call / verdict）──
# 旧实现把 tag、修法、调用、判读拆成 4 个平行结构（_TIER_TAG/_TIER_FIX/_tier_call/
# _tier_verdict 的 if 链），新增规则漏登记其中一处就会静默跳过。这里合成单一真源，
# 同时 _TIER_TAG / _TIER_FIX 保留为派生只读视图，兼容既有测试与报告。

def _verdict_family_health(res):
    if res.get("skipped"):
        return 0, f"跳过（{res['skipped']}）"
    if res.get("error"):
        return 2, "判不了：" + res["error"]
    stray = res.get("stray") or []
    if stray:
        return 1, (f"族目录混入不合前缀件 {len(stray)}：{'、'.join(stray)}"
                   "（会让该族掉出判定，其余件检查静默消失）"
                   " → 修：git mv <族>/<旧名>.py <族>/<族>_<旧名>.py，再全仓替换 import/引用")
    bad = len(res["dup_boot"]) + len(res["boot_before_doc"]) + len(res["f821"])
    if bad:
        detail = []
        if res["dup_boot"]:
            detail.append("引导块重复：" + "、".join(res["dup_boot"]))
        if res["boot_before_doc"]:
            detail.append("引导块在 docstring 之前：" + "、".join(res["boot_before_doc"]))
        if res["f821"]:
            detail.append("F821 未定义名 " + str(len(res["f821"])) + " 处（首条：" + res["f821"][0][:120] + "）")
        return 1, f"卫生问题 {bad} 处：" + "；".join(detail)
    return 0, f"{res['checked']} 件引导唯一/位置正确/无未定义名"


def _verdict_def_drift(res):
    drift, unparsed = res
    rc = 1 if drift else (2 if unparsed else 0)
    return rc, f"同名重定义 {len(drift)} 处" + (f" / 未判 {len(unparsed)}" if unparsed else "")


def _verdict_tools_registry(res):
    if res.get("skipped"):
        return 0, f"跳过（{res['skipped']}）"
    if res.get("error"):
        return 1, res["error"]
    bad = len(res["missing"]) + len(res["bad_entry"])
    return (1 if bad else 0), (f"缺文件 {len(res['missing'])} / 坏 entry {len(res['bad_entry'])}"
                               f" / 未收编 {res['unreferenced']}")


def _verdict_index(res):
    from registry import CATALOG_NAME
    doc_name, scripts, missing, _temps = res
    if doc_name is None:
        return 0, "无 docs/016（工具仓单独 checkout 属正常）"
    summary = f"{len(scripts)} 个脚本 / 未挂 {len(missing)}"
    if missing:
        summary += f"（{'、'.join(missing)}） → 修：{_index_repair(doc_name == CATALOG_NAME)}"
    return (1 if missing else 0), summary


def _verdict_index_coverage(res):
    if res.get("skipped"):
        return 0, f"跳过（{res['skipped']}）"
    if res.get("error"):
        return 2, "判不了：" + res["error"]
    missing, extra = res["missing"], res.get("extra", [])
    n = res["n_scripts"]
    summary = f"覆盖 {n - len(missing)} / {n}"
    issues = []
    if missing:
        issues.append("缺：" + "、".join(missing))
    if extra:
        issues.append("多余：" + "、".join(extra))
    if res.get("noncanonical") and not issues:
        issues.append("格式或顺序不一致")
    if issues:
        summary += f"，{'；'.join(issues)} → 修：{_index_repair('noncanonical' in res)}"
    return (1 if issues else 0), summary


def _verdict_scripts_increment(res):
    if res.get("skipped"):
        return 0, f"跳过（{res['skipped']}）"
    if res.get("error"):
        return 1, res["error"]
    nu = res["new_unregistered"]
    if nu:
        return 1, (f"新增未收编 {len(nu)}：{'、'.join(nu)} / 存量 {len(res['stock_unregistered'])}"
                   " → 修：登记进 _rigcheck/rigcheck_tools.py 的 TOOLS、挂 run.py 子命令，或被其它脚本 import")
    return 0, f"新增未收编 0 / 存量 {len(res['stock_unregistered'])}"


def _verdict_entry_convention(res):
    if getattr(res, "get", None) and res.get("skipped"):
        return 0, f"跳过（{res['skipped']}）"
    return 0, f"{len(res)} 个（只告警）"


def _verdict_stdio_guard(res):
    return (1 if res else 0), f"缺兜底 {len(res)}"


def _verdict_rc_wording(res):
    return 0, f"{len(res)} 处待改（只告警）"


def _verdict_guard_wiring(res):
    if res.get("skipped"):
        return 0, f"跳过（{res['skipped']}）"
    bad = res.get("unwired") or []
    if not bad:
        return 0, f"{res['checked']} 个安全边界声明，均已接线"
    m = bad[0]
    return 1, (f"{len(bad)}/{res['checked']} 个安全边界零调用者："
               f"{m['module']} 的 {'/'.join(m['names'][:3])}（写了闸但没人走）")


def _verdict_hook_integrity(res):
    # 三态：已证实违反 → 1（违规）；证明不了 → 2（没判成，不许当通过）。
    # 这条规则对自己的失败**没有豁免**：integrity 坏了就是红了，不降级放行。
    st = res.get("status")
    if st in ("POLICY", "INTEGRITY"):
        f = res.get("findings") or ["未知"]
        return 1, f"门禁不在执行路径 {len(f)} 处：{f[0]}"
    if st == "UNPROVEN":
        return 2, "无法证明被调用（远端不可达/超时），不按通过处理"
    return 0, f"hooks 目录 {res['dir'].rsplit('/', 1)[-1]}（{res['kind']}）/ 存在且可执行"


_TIER_SPECS = {
    "check_family_health": {
        "tag": "family-health",
        "fix": "族目录文件必须以 <族名>_ 开头：git mv <族>/<旧名>.py <族>/<族>_<旧名>.py，再全仓替换 import/引用",
        "call": lambda root, here, catalog=None: check_family_health(here),
        "verdict": _verdict_family_health,
    },
    "check_def_drift": {
        "tag": "def-drift",
        "fix": "同一模块顶层有同名但签名不同的 def/class：删掉被覆盖的那份或改名",
        "call": lambda root, here, catalog=None: check_def_drift(here),
        "verdict": _verdict_def_drift,
    },
    "check_tools_registry": {
        "tag": "tools-registry",
        "fix": "修 _rigcheck/rigcheck_tools.py 的 file/entry：文件不存在就改名/补件，entry 不是真子命令就改对",
        "call": lambda root, here, catalog=None: check_tools_registry(root, here),
        "verdict": _verdict_tools_registry,
    },
    "check_index": {
        "tag": "index",
        "call": lambda root, here, catalog=None: check_index(root, here, catalog=catalog),
        "verdict": _verdict_index,
    },
    "check_index_coverage": {
        "tag": "index-coverage",
        "call": lambda root, here, catalog=None: check_index_coverage(root, here, catalog=catalog),
        "verdict": _verdict_index_coverage,
    },
    "check_scripts_increment": {
        "tag": "scripts-increment",
        "fix": "把新脚本登记进 _rigcheck/rigcheck_tools.py 的 TOOLS、挂 run.py 子命令，或被其它脚本 import",
        "call": lambda root, here, catalog=None: check_scripts_increment(root, here),
        "verdict": _verdict_scripts_increment,
    },
    "check_entry_convention": {
        "tag": "entry-conv",
        "call": lambda root, here, catalog=None: check_entry_convention(here),
        "verdict": _verdict_entry_convention,
    },
    "check_stdio_guard": {
        "tag": "stdio-guard",
        "call": lambda root, here, catalog=None: check_stdio_guard(here),
        "verdict": _verdict_stdio_guard,
    },
    "check_rc_wording": {
        "tag": "rc-wording",
        "call": lambda root, here, catalog=None: check_rc_wording(here),
        "verdict": _verdict_rc_wording,
    },
    "check_hook_integrity": {
        "tag": "hook-integrity",
        "fix": "把 .githooks 钩子按 _rigcheck/hooks/install.sh 装到 core.hooksPath 指向的目录并加可执行位",
        "call": lambda root, here, catalog=None: check_hook_integrity(here),
        "verdict": _verdict_hook_integrity,
    },
    "check_guard_wiring": {
        "tag": "guard-wiring",
        "call": lambda root, here, catalog=None: check_guard_wiring(here),
        "verdict": _verdict_guard_wiring,
    },
}
_TIER_TAG = {k: v["tag"] for k, v in _TIER_SPECS.items()}
_TIER_FIX = {k: v["fix"] for k, v in _TIER_SPECS.items() if v.get("fix")}


def _tier_call(name, root: Path, here: Path, catalog=None):
    spec = _TIER_SPECS.get(name)
    if spec is None:
        raise KeyError(name)
    return spec["call"](root, here, catalog)


def _tier_verdict(name, res):
    """一条规则的原始结果 → (rc, 摘要)。**每条显式适配**，不做通用反射渲染：
    `{"debt": 82}` 这种「正常存量」被通用规则当成违规，是分层最容易翻的车。"""
    spec = _TIER_SPECS.get(name)
    if spec is None:
        raise KeyError(name)
    return spec["verdict"](res)


def check_hook_integrity(here: Path) -> dict:
    """门禁自身是否真的在 Git 的执行路径里（静态三级；--prove 另跑）。

    2026-12-13：core.hooksPath=.githooks 而装到 .git/hooks ⇒ 文件在、权限对、
    install 报「已安装」，Git 从没读过。故本规则只认「问 git 得到的有效目录」。
    """
    from infrastructure.lint import hook_integrity_check as _hic
    # hook 属于**这个仓**（_rigcheck 自己是独立 git 根），不是主仓。
    # 主仓的 core.hooksPath 是它自己的事，不由本规则代管。
    st = _hic.static_check(here, names=("pre-push",))
    return st

def check_guard_wiring(here: Path) -> dict:
    """规则 37：自称安全边界的模块，必须真的有人在走它。

    2026-12-13 实测：core/actiongate.py 写着「这是唯一入口」「删除是事务：快照→
    试删→复查→恶化就回滚」，而全仓 **0 个外部调用者**；同一时刻有 41 处
    bmesh.ops.delete 分布在 24 个文件里，全部绕过它。门写得对，门是开着的。

    为什么不能用关键词猜「自称」：docstring 里「本仓唯一实现」这类句子到处都是，
    一试就红 112 个模块，全是噪音。所以只认**显式常量** SAFETY_BOUNDARY——
    声明是人的动作，规则只核对声明与事实是否一致。

    为什么不用 git grep 找调用者：每个函数名一次 git grep，在 951MB 仓上实测 7.96s。
    改成一次读入全部 py 在内存里查，同机 0.4s 量级。
    """
    res = {"declared": [], "unwired": [], "checked": 0, "skipped": ""}
    import re as _re
    import subprocess as _sp

    raw = run_capture(git_argv(str(here), "ls-files", "-z", "--", "*.py"), text=False).stdout
    rels = [x.decode("utf-8", "replace") for x in raw.split(b"\0") if x]
    # 2026-12-17：整份语料（全仓 tracked py 读入内存）随文件数线性变慢（1.8~4.4s）。
    # 用「路径+大小+mtime_ns」摘要作整规则缓存键：任一被读文件变了/增删了就重算，
    # 否则直接复用上次结果。键里带仓根绝对路径，临时测试仓互不串味。
    from infrastructure.ci import gate_cache
    import time as _time
    _wkey = str(here.resolve())
    _chunks = [_wkey]
    _racy_any = False
    for _rel in sorted(rels):
        try:
            _st = (here / _rel).stat()
            _chunks.append(f"{_rel}|{_st.st_size}|{_st.st_mtime_ns}\n")
            if abs(_time.time_ns() - _st.st_mtime_ns) < _RACY_NS:
                _racy_any = True
        except OSError:
            _chunks.append(f"{_rel}|missing\n")
    _wsig = (text_digest("".join(_chunks), "sha1"),)
    _hit = None if _racy_any else gate_cache.facts_get("guard_wiring_v2", _wkey, _wsig)
    if _hit is not None:
        return _hit
    corpus = {}
    unreadable = []
    for rel in rels:
        try:
            corpus[rel] = (here / rel).read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            # 读不了的件不进语料，但**要记账**：静默跳过会让「声明了却查不到调用者」失真
            unreadable.append(f"{rel}（{type(e).__name__}）")
    if unreadable:
        res["unreadable"] = unreadable[:5] + ([f"… 共 {len(unreadable)} 件"] if len(unreadable) > 5 else [])
    decl = [r for r, t in corpus.items()
            if _re.search(r"^SAFETY_BOUNDARY\s*=", t, _re.M)]
    if not decl:
        res["skipped"] = "无 SAFETY_BOUNDARY 声明"
        return res
    res["checked"] = len(decl)
    for rel in sorted(decl):
        names = _re.findall(r"^def ([a-z]\w*)\(", corpus[rel], _re.M)
        # 有 SAFETY_ENTRY 就只查入口：把内部 helper 也算成「必须被外部调用」是误报，
        # safe_delete 由 permit_delete 调，天经地义没有外部调用者。
        m_entry = _re.search(r"^SAFETY_ENTRY\s*=\s*\(([^)]*)\)", corpus[rel], _re.M)
        if m_entry:
            listed = _re.findall(r"[\"']([A-Za-z_]\w*)[\"']", m_entry.group(1))
            names = [n for n in names if n in listed]
        res["declared"].append({"module": rel, "names": names})
        dead = []
        for n in names:
            pat = n + "("
            if not any(pat in t for r, t in corpus.items()
                       if r != rel and not r.startswith("tests/")):
                dead.append(n)
        if dead:
            res["unwired"].append({"module": rel, "names": dead})
    if not _racy_any:
        gate_cache.facts_put("guard_wiring_v2", _wkey, _wsig, res)
        gate_cache.facts_flush()
    return res


def _tier_scan_paths(here: Path) -> list:
    """本仓受影响范围的 py，路径**相对 git 根**。

    为什么不用 os.walk / rglob（两次都栽了）：
      * rglob 先遍历 .git/objects 再过滤 —— 实测 28s
      * os.walk 剪枝后仍要 stat 11993 个条目（reports/ 里 5240 个文件、仓库 951MB）—— 3.2s
      * `git ls-files` 0.02s，且天然排除 .gitignore 的临时件（那些本来就不该进门禁）
    路径相对 git 根还有第二个好处：与 `git ls-files -s` 的 key 一致，
    content_view 才能命中 blob 快路径，而不是把 1526 件全部真读一遍。
    """
    import subprocess

    def _ls(*args):
        r = run_capture(git_argv(str(here), *args), text=False)
        return [x.decode("utf-8", "replace") for x in r.stdout.split(b"\0") if x]

    tracked = _ls("ls-files", "-z", "--", "*.py")
    untracked = _ls("ls-files", "-o", "--exclude-standard", "-z", "--", "*.py")
    return sorted(set(tracked) | set(untracked))


def run_tier(root: Path, here: Path, tier: str = "fast") -> int:
    """按 `rule_contract` 的 tier 跑一个子集（`--tier fast` / `--tier full`）。

    rc：0 合格 / 1 有违规 / 2 没判成（含「契约登记了但没接上」）。
    """
    if tier == "full":
        # full = 全量 run()（契约全部规则）；fast 才走契约子集。
        # full 必须覆盖契约全部规则（fast ⊆ full），漏一条等于 CI 比提交前少查。
        from infrastructure.lint import rule_contract as _rc
        print(f"[tier=full] 走全量 run()（契约 {len(_rc.RULES)} 条；--tier fast 走契约子集）")
        return run(root, here)
    from infrastructure.lint import rule_contract
    names = sorted(rule_contract.fast_rules())
    orphan = [n for n in names if n not in _TIER_TAG]
    if orphan:
        print(f"× 契约 tier={tier} 里登记了、本入口没有适配：{orphan}（rc=2，不许静默跳过）")
        return 2
    import time as _time
    _t = {}
    _t0 = _time.perf_counter()

    # 判定输入可信性：扫前/扫后各取一次收据。扫描期间工作树变了 ⇒ 结果不可信。
    # 边界：前后相同**不证明**没发生过「改了又改回」；本检查叫 stability，不叫 atomic。
    from tools.gate import workspace_stability_check as _wsc
    _t1 = _time.perf_counter()
    import registry
    if registry.catalog_applies(here):
        index_root, index_inputs = here, [registry.CATALOG_NAME]
    else:
        index_root = root
        index_inputs = sorted(p.relative_to(root).as_posix() for p in (root / "docs").glob("016-*.md"))
    # 2026-12-17：合并取证——原来 git_view + content_view(files) + content_view(docs)
    # 每个快照 8 个 git 子进程（×2 快照 = 16 个，实测 ~4.8s）。现在一次取齐并共用
    # 同一次 git status，只有 5 个 git 子进程，且 rels 也直接从这份输出导出（省 2 次 ls-files）。
    before, rels, _meta = _wsc.snapshot_with_rels(here, index_root, index_inputs)
    _t["before"] = _time.perf_counter() - _t1
    # 2026-12-17：banner 的根级/全树/门牌数原来另起 os.walk + 3 个 git 子进程（~1.4s），
    # 数字与刚取到的快照完全同源（实测 root 592 / all 1835 / tracked 1834 / untracked 1 / dirty 2），
    # 改为直接从快照派生；非 git 树回退旧路径。
    if before.get("git"):
        try:
            _ncanon = len([p for p in registry.script_paths(here) if p.is_file()])
        except Exception:  # noqa: BLE001
            _ncanon = _meta["root"]
        st = {"root": _meta["root"], "canonical": _ncanon,
              "all": len(rels), "hidden": len(rels) - _meta["root"]}
        prov = {"ok": True, "pathspec": "*.py", "tracked": _meta["tracked"],
                "untracked": _meta["untracked"], "dirty": _meta["dirty"]}
    else:
        st = scan_stats(here)
        prov = scan_provenance(here)
    print(f"[tier={tier}] 规则 {len(names)} 条 / 根级 {st['root']} / 规范 {st.get('canonical', st['root'])} 个 .py / 全树 {st['all']} 个")
    print("· " + provenance_label(prov))
    _t["scan_stats"] = _time.perf_counter() - _t0 - _t["before"]

    _t2 = _time.perf_counter()
    rc = 0
    _per = {}
    _fails = []
    catalog = _read_catalog(here) if {"check_index", "check_index_coverage"}.intersection(names) else None
    for n in names:
        _tr = _time.perf_counter()
        try:
            res = _tier_call(n, root, here, catalog)
        except CheckUnavailable as e:
            print(f"× {_TIER_TAG[n]}：无法执行（{e}）")
            _fails.append(n)
            rc = 2
            continue
        _per[_TIER_TAG[n]] = _time.perf_counter() - _tr
        r, msg = _tier_verdict(n, res)
        if r > rc:
            rc = r
        if r > 0:
            _fails.append(n)
        print(f"{'×' if r == 1 else ('!!' if r == 2 else '·')} "
              f"toollint({tier})/{_TIER_TAG[n]}：{msg}")
    if _fails:
        print("[tier-hint] 怎么修（逐条处理后重跑本命令即可）：")
        for n in _fails:
            hint = _TIER_FIX.get(n)
            print(f"  - {_TIER_TAG[n]}：{hint or '看上面这条规则的输出，把违规项修掉后重跑'}")
    _t["rules"] = _time.perf_counter() - _t2
    _t3 = _time.perf_counter()
    after, rels_after, _ = _wsc.snapshot_with_rels(here, index_root, index_inputs)
    if rels_after != rels:
        extra = sorted(set(rels_after) ^ set(rels))
        print(f"!! 扫描期受监视 .py 清单变了（{len(extra)} 项，如 {extra[:3]}）")
        rc = 2
    _t["after"] = _time.perf_counter() - _t3
    why = _wsc.diff_snapshots(before, after)
    if why:
        for w in why:
            print(f"!! 扫描期工作区变动：{w}")
        print("!! workspace_stability_check：判定输入不原子，本次结论不可信（rc=2）。"
              "要真正原子，得对固定 git tree / 独立 worktree 跑。")
        rc = 2

    _t["total"] = _time.perf_counter() - _t0
    # 账单只报实测，不含推断：先有数再谈优化，别把 65s 当成不可解释的黑箱。
    print("[tier-timing] " + " ".join(f"{k}={v:.2f}s" for k, v in _t.items())
          + f" (files={len(rels)})")
    _rank = sorted(_per.items(), key=lambda kv: -kv[1])
    print("[tier-rules] " + " ".join(f"{k}={v:.2f}s" for k, v in _rank))
    print(f"toollint({tier})：{'OK' if rc == 0 else ('FAIL' if rc == 1 else 'UNJUDGED')}")
    return rc


def entry_roots(here: Path):
    """入口根解析：统一走 paths_hash.get_roots（支持 RIGCHECK_* 覆盖与 worktree 布局）。

    返回 (主仓根 root, 工具仓根 tool)。旧实现直接 `_here.parent`，在兄弟 worktree /
    自定义 main 根布局下会拿仓库父目录当主仓，docs 检查静默 SKIP、报告扫描基准也走偏。
    """
    from paths_hash import TOOL_REPO_ROOT, get_roots
    h = Path(here).resolve()
    try:
        if h == Path(TOOL_REPO_ROOT).resolve():
            roots = get_roots()
        else:
            roots = get_roots(tool_root=h)
    except OSError:
        return h.parent, h
    return roots.main_root, roots.tool_root


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    # 可独立跑：python _rigcheck/toollint.py（不依赖 run.py 子命令注册）
    import sys

    _here = Path(__file__).resolve().parent
    _root, _tool = entry_roots(_here)
    if "--tree" in _sys.argv:
        i = _sys.argv.index("--tree")
        tgt = _sys.argv[i + 1] if i + 1 < len(_sys.argv) else ""
        if not tgt:
            sys.exit("用法：toollint.py --tree <目录>（拿通用判据量任意一棵树）")
        sys.exit(run_tree(Path(tgt).resolve()))
    if "--write-viewer-contract" in _sys.argv:
        print(f"written {write_viewer_contract(_here)}")
        sys.exit(0)
    if "--triage-reports" in _sys.argv:
        sys.exit(triage_reports_root(_root, write="--write" in _sys.argv))
    if "--prune" in _sys.argv:
        sys.exit(prune_baselines(_here, write="--write" in _sys.argv))
    if "--fast" in _sys.argv:
        sys.exit(run_fast(_root, _tool))
    if "--tier" in _sys.argv:
        i = _sys.argv.index("--tier")
        tier = _sys.argv[i + 1] if i + 1 < len(_sys.argv) else ""
        if tier not in ("fast", "full"):
            sys.exit("用法：toollint.py --tier fast|full（契约驱动，规则来自 rule_contract.RULES）")
        sys.exit(run_tier(_root, _tool, tier))
    if "--since" in _sys.argv:
        i = _sys.argv.index("--since")
        rev = _sys.argv[i + 1] if i + 1 < len(_sys.argv) else ""
        if not rev:
            sys.exit("用法：toollint.py --since <rev>（判 rev...HEAD 的增量）")
        sys.exit(run_fast(_root, _tool, since=rev))
    sys.exit(main_rc(_root, _tool))
