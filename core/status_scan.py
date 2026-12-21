#!/usr/bin/env python3
"""core/status_scan.py — 全树状态扫描（run.py status 的实现体）——纯 stdlib，不开 Blender，秒级。

从磁盘事实推导每资产状态：asset.json 交付指针存在性/新鲜度、绑定成品版本链、
obj 输入、说明.md 阶段指针；再扫 AGENTS.md / docs/*.md / 说明.md 里的交付路径
引用找悬空指针。手写状态（003-PIPELINE 现状表、各说明.md）与它冲突时以这里的
机读事实为准，并回头修手写记录（docs/003-PIPELINE.md 推进规则）。

红（退出码 1）= 交付成品或输入丢失；黄 = 记录/指针可疑，不阻塞。
输出：render() 人读摘要；scan_tree() 返回 dict 供 json 落盘（run.py 默认写
_rigcheck/reports/status.json）。独立调试：python -I _rigcheck/status_scan.py [root]
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__)))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import os as _os, sys as _sys  # layout bootstrap
_rc_ROOT = str(TOOL_REPO_ROOT)

from proc_io import read_json  # noqa: E402
from paths import reports_logical  # noqa: E402
# sha 已走 rigcheck_util.sha256_of（收敛 run._sha16/status_scan._sha256/backup_manifest 三份）
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# `python -I` 下单文件调试时脚本目录不在 sys.path，手动补一次。
sys.path.insert(0, str(Path(__file__).resolve().parent))
from core import slots
from rigcheck_util import pad as _pad  # noqa: E402  纯 Python 侧唯一实现（run.py 共用）
from rigcheck_util import ASSET_VOLUMES, VOLUME_DIST  # noqa: E402  资产卷名单（binding 卷不在其中，见 util 注释）
from rigcheck_util import implicit_main_outfit  # noqa: E402  顶层主服装隐式服装（docs/716）
from rigcheck_util import repo_rel, resolve  # noqa: E402  指针路径写侧相对化 + 读侧对偶（docs/217）
from rigcheck_util import sha256_of  # noqa: E402  文件摘要唯一实现（缺件返回 None）
from rigcheck_util import probe_failed_poses, probe_caliber  # noqa: E402  形变坏姿态数的读侧唯一实现
from rigcheck_util import rule_rev  # noqa: E402  当前判据版本（AST 读常量，不 import 判据文件）
from rigcheck_util import REPO_ROOT, reports_root, effective_tool_root, tool_repo_root, get_roots  # noqa: E402  reports 只住工具仓，与资产根无关（六仓分治）
from rigcheck_util import INVAR_MARK  # noqa: E402  仓根标记单源（paths_hash）


# 时间口径：一律按 +08:00 输出（项目唯一时区，asset.json 的 generated 也是 +08:00）。
# 曾经的 astimezone() 取**机器本地**时区：同一棵树在 CI（UTC）与作者机（+08:00）
# 会写出不同的 msg 文本与 mtime 串，status.json 因此不可复算——12-05 run #4 实测。
_TZ = timezone(timedelta(hours=8))


def _mt(p: Path) -> datetime:
    return datetime.fromtimestamp(p.stat().st_mtime, tz=_TZ)


_SHA_MANIFEST: tuple | None = None   # (清单绝对路径, mtime_ns, size, {rel: sha}) —— 键带数据源指纹


def _load_sha_manifest(tool_root: Path) -> dict:
    """backup_manifest.sha256 → {仓库相对路径(正斜杠): sha256}。

    陈旧判据的复核依据：mtime 新于固化时间只说明「文件被动过」，
    拷贝/备份盘同步也会改 mtime 而不改内容 —— 只有 sha256 变了才是真重导。
    读不到清单时退化为 mtime-only（判据变弱但不会误杀）。

    R38-F40：缓存原来只有 `is not None` 一个条件、**永不失效**。同进程第二次 status
    （`run.py status` 后接 `brief`，或循环里反复调 scan_tree）会拿第一次的旧清单判
    `stale_baseline=manifest` 分支 —— 这期间 backup_manifest 重算过也看不到。
    现按清单文件的 (mtime_ns, size) 失效：缓存键跟数据源走，重算立刻生效；
    清单不存在/读不出时**不写缓存**（退化 mtime-only，下次出现能读到）。
    """
    global _SHA_MANIFEST
    cands = [reports_root(tool_root) / "backup_manifest.sha256",
             get_roots(tool_root=_rc_ROOT).reports_root / "backup_manifest.sha256"]
    for cand in cands:
        try:
            st = cand.stat()
        except OSError:
            continue
        key = (str(cand), st.st_mtime_ns, st.st_size)
        if _SHA_MANIFEST is not None and _SHA_MANIFEST[0] == key:
            return _SHA_MANIFEST[1]
        try:
            text = cand.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        out: dict = {}
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            h, _, p = line.partition("  ")
            if len(h) == 64 and p:
                out[p.replace("\\", "/")] = h.lower()
        _SHA_MANIFEST = (key, out)
        return out
    return {}


def _stage_of(stem: str) -> int:
    """绑定成品文件名 → 阶段：tex*/textured*→S5，animated→S4，rigged→S2。

    **只对绑定侧交付件成立**（调用点只扫 deliver_subdirs 的 .blend/.glb）；
    生成侧中间态（白模/贴图/焊死）不走本函数——那两套状态编号已分治（ADR-007：
    生成侧 G0–G4 记 files.stage_gen，绑定侧 S4–S6 记 files.stage）。"""
    n = stem.lower()
    if "tex" in n:
        return 5
    if "animated" in n:
        return 4
    if "rigged" in n:
        return 2
    return 0


def _vnum(stem: str) -> int:
    m = re.search(r"v(\d+)", stem, re.I)
    return int(m.group(1)) if m else 0


def _parse_pointer(text: str):
    """说明.md → (阶段 int|None, 出处)。从最明确的记号往下兜底，宁可报缺也不乱猜。
    出处标签用**实际匹配到的文本**（m.group(0)），不是硬编码模板——
    「当前S<NN>完」这种模板串曾被原样渲染进报告，读起来像坏占位符（2026-11-29）。"""
    m = re.search(r"当前\s*S\s*([0-6])\s*完", text)
    if m:
        return int(m.group(1)), m.group(0)
    m = re.search(r"当前阶段[：:]\s*S\s*([0-6])", text)
    if m:
        return int(m.group(1)), m.group(0)
    m = re.search(r"##\s*下一步\b(.*?)(?=\n##\s|\Z)", text, re.S)
    if m:
        s = re.search(r"S\s*([0-6])", m.group(1))
        if s:
            # 兜底记号取的是「下一步」节——那是**下一个要做的阶段**，不是已达阶段。
            # 渲染层按此区别显示（→S{n} vs S{n}），别把 S1 兜底读成「已过 S1」。
            return int(s.group(1)), "下一步节"
    return None, None


def _next_step_from_lines(lines) -> str:
    """说明.md「下一步」的落点原文（阶段指针的手写段）——纯函数，吃行列表。

    旧正则 `下一步[^\\n]*\\n` 命中**正文里任何一句**「…下一步入口…」再取它的下一行，
    于是莲打印出 `> （docs/116-tripo_mesh_redo_line…` 这种断句（1005 §七 信息差一族）：
    派生层抓到半截引用，读者以为那才是当前落点。改判据：**只认「下一步」出现在行首**
    （标题 / 粗体段首 / 列表项）的行，取该行「下一步」之后或紧随其后的首个正文行；
    剥掉引用符与列表符；抓不到就返回空串——宁缺不假。

    搬家（2026-12-04）：判据从 run.py 移到这里作单源，scan_asset 读权威日记时顺带算出
    `rec["next_step"]`，brief 直接取它——别再在 hub 根下用 `root / rec["dir"]` 重拼目录
    （资产住嵌套仓时那条路不存在，旧版因此静默丢「下一步」行）。
    """
    for i, ln in enumerate(lines):
        s = ln.strip().lstrip(">").strip()
        s = re.sub(r"^#+\s*", "", s)
        s = re.sub(r"^[-*]\s+", "", s)
        s = re.sub(r"^\*\*\s*", "", s)
        if not s.startswith("下一步"):
            continue
        seg = s.split("：", 1)[1] if "：" in s else ""
        seg = seg.strip().strip("*").strip()
        if len(seg) >= 4:
            return seg
        for nxt in lines[i + 1:i + 4]:          # 整行只是标题 → 取后面首个正文行
            t = nxt.strip().lstrip(">").strip()
            if t and not t.startswith(("#", "|", "```", "-")):
                return t
    return ""


_LISTING = {}   # {str(dir): (mtime_ns, [(name, is_dir)])}，_listing() 的进程内缓存，scan_tree 开头清一次

_ASSET_MARKERS = ("asset.json", "说明.md", slots.DELIVER_CANON, slots.GEN_SRC,  # 槽位名走 slots.py（单一事实源）
                  "obj原始模型", "glb原始模型", "模型输出", ".work")  # 后三个 = LEGACY 双轨兜底


def _listing(d: Path) -> list:
    """目录子项清单 `[(name, is_dir)]`，按目录 mtime_ns 缓存。

    scan_tree 的头号开销不是哈希也不是正则，而是 `Path.is_dir()`：实测 2,663 次 = 134ms，
    大头是「问某个目录在不在」这类判断各自重新 iterdir 一遍（`_is_asset_dir` 一个资产要问 9 个标记名）。
    缓存键带 mtime_ns → 增删改子项当场失效，不会拿着上一轮的旧清单
    （AGENTS「旧读数冒充新读数」那条对内存缓存同样成立）。
    """
    key = str(d)
    try:
        mt = d.stat().st_mtime_ns
    except OSError:
        return []
    hit = _LISTING.get(key)
    if hit is not None and hit[0] == mt:
        return hit[1]
    try:
        entries = [(p.name, p.is_dir()) for p in d.iterdir()]
    except OSError:
        return []
    _LISTING[key] = (mt, entries)
    return entries


_WALK = {}   # {str(资产目录): {后缀: [(组, Path)]}}，_walk_files() 的进程内缓存，scan_tree 开头清一次
_SKIP = object()   # _walk_files 内部哨兵：这条路径不属于输入侧


def _is_outfit_names(names) -> bool:
    """服装层判据（docs/138）：一级子目录名含 参考图/绑定成品/生成源 之一。

    只判名字，不递归。`生成源` 用裸 startswith（比 `_sub_dirs` 的「全角括号才算后缀」
    更宽，别并掉）。判据只有这一处，`_is_outfit_dir` 与 `_walk_files` 都调它。
    """
    return any(n == slots.REF or slots.is_deliver_dir(n) or slots.is_gen_src(n)
               for n in names)


def _walk_files(d: Path) -> dict:
    """资产目录**一次 `os.walk`**，边走边定组：`{后缀: [(服装名 or None, 相对路径)]}`。

    为什么有它：发现层是单源的（`_mesh_files` = `_mesh_files_by_outfit` 的 flatten），
    但同一资产目录会被两边各走一遍、再被 12 件资产 × 多服装层的多个 ext 重复进入——
    实测 36 次发现调用 = 36 次整树走盘。改成「每个资产目录走一次、按后缀分桶」。
    缓存与 `_LISTING` 同寿：`scan_tree` 开头清一次，跨进程不沿用（旧读数冒充新读数
    那条对内存缓存同样成立）。

    为什么分组在 walk 里做、而不是走完再按路径判：下探剪枝与归属判定是**同一套规则**，
    分开写必然漂。首版就是走完再判，服装层身份靠「同后缀文件出现在哪些子目录」反推——
    服装层里只有 `参考图`、`生成源` 是空的时反推落空，层根下的散件被当普通目录收进来
    （旧实现 [] / 首版 ['服装甲/散件.obj']）。现在进入视野即归属：depth 0 剔槽位、
    depth 1 按目录名定服装层并只留 `生成源*`，每个文件被收集时已经知道属于哪一层。
    `_split` 夹整棵不下探——R19 的教训：莲 `3-拆件/_split/{arms,face…}.obj` 被当变体
    数进 obj_count（7≠1）；分件按**夹子**排除而非文件名。
    """
    key = str(d)
    hit = _WALK.get(key)
    if hit is not None:
        return hit
    out: dict = {}
    outfit: set = set()              # 判过是服装层的一级目录（可能一件本后缀文件都没有）
    for dirpath, dirnames, filenames in os.walk(d):
        rel = Path(dirpath).relative_to(d)
        parts = rel.parts
        if not parts:
            # 资产根：先剔掉根本不看的槽位（隐藏 / _ / 绑定成品 / 参考图）
            dirnames[:] = [x for x in dirnames
                           if not (x.startswith((".", "_")) or slots.is_deliver(x)
                                   or x == slots.REF)]
            continue                 # 资产根下的散件不算（旧口径），也不定组
        if len(parts) == 1:
            # 一级目录按身份决定下探深度：服装层只进 生成源*，其他目录只看一层
            if _is_outfit_names(dirnames):
                outfit.add(parts[0])
                dirnames[:] = [x for x in dirnames if slots.is_gen_src(x)]
            elif not slots.is_gen_src(parts[0]):
                dirnames[:] = []
        dirnames[:] = [x for x in dirnames if x != "_split"]
        top = parts[0]
        if top in outfit:
            # 服装层：只收 生成源* 子树（docs/713）；参考图/绑定成品/散件不收
            group = top if len(parts) >= 2 and slots.is_gen_src(parts[1]) else _SKIP
        elif slots.is_gen_src(top):
            group = None             # 顶层生成源：整棵都算（层二选项/层三变体）
        else:
            group = None if len(parts) == 1 else _SKIP   # 其他目录只看一层
        if group is _SKIP:
            continue
        for fn in filenames:
            out.setdefault(Path(fn).suffix.lower(), []).append((group, rel / fn))
    _WALK[key] = out
    return out


def _mesh_files_by_outfit(d: Path, ext: str) -> dict:
    """资产目录下的 `ext` 输入件，**按服装层分组**：`{服装名 or None: [路径...]}`。

    None 键 = 不住在任何服装层里的输入件（顶层 `生成源（…）`/LEGACY 平铺目录）。

    R42-F5（2026-12-04 拍板：obj_count 口径 = **逐服装层各算**）的发现层实现。
    为什么必须与 `_mesh_files` 同源：两份发现逻辑必然漂——`test_variant_scan` 的
    五个策略副本就是这么废掉的（副本在服装层 case 上 0≠生产 2，真树段还照打 ✓）。
    故两者都只是 `_walk_files` 一次结果的不同视角（分组 / 摊平），走盘与归属判定
    全在本文件唯一一处。

    口径本身的口径说明（为什么「逐服装层」而不是「逐资产求和」）见 docs/739 §4.21。
    """
    groups: dict = {}
    for group, rel in _walk_files(d).get(ext.lower(), ()):
        groups.setdefault(group, []).append(d / rel)
    return groups


def _mesh_files(d: Path, ext: str, seen: set | None = None) -> list:
    """资产目录下全部 `ext` 输入件（不管目录叫什么名字、在第几层）。

    避开名录枚举：模型目录的命名法还在演进（`obj原始模型` → `obj原始模型（混元3d-3.0）`
    → `生成源（tripo3d-p2）/智能网格/v1`，docs/148 三层），按目录名或固定深度匹配
    永远追不上。改用文件系统事实：路径上有 .obj 就是 obj 输入侧。
    排除 `.work`（中间件）与 `绑定成品`（那里是交付件，不是输入），
    以及生成源整棵内名为 `_split` 的分件夹（R19-S4）。
    R18-F1：v3 层二/层三把件埋到两层以下，旧一层直扫实测漏掉 6 资产
    （丛雨 obj_count=0 / 百可花 _source_tri=None），改整树收集。
    服装层（docs/138：含 参考图/绑定成品/生成源 的一级子目录）本身不是模型，
    但其内部 `生成源（…）/…` 子树是**该服装的模型输入侧**（docs/713 B 方案）：
    进入服装层只收生成源子树，参考图/绑定成品/散落分件素材仍排除。

    实现 = `_walk_files` 一次结果摊平（R42-F5：单源，别再写第二套发现逻辑）；
    与 `_mesh_files_by_outfit` 是同一趟写盘的两个视角，不存在第二份遍历。
    """
    return [d / rel for _, rel in _walk_files(d).get(ext.lower(), ())]


def _is_outfit_dir(d: Path) -> bool:
    """服装层目录（docs/138）：一级子目录含 参考图/绑定成品/生成源 之一即服装。

    只判名字，不递归；判据本体在 `_is_outfit_names`（本函数只管取目录清单）。
    """
    return _is_outfit_names([n for n, isd in _listing(d) if isd])


def _has_mesh_dirs(d: Path, ext: str, files: list | None = None) -> list:
    """装了 `ext` 的目录（不管它叫什么名字）——旧接口保留，供只认「目录」的调用方。

    R18-F1：v3 多层结构下一个目录会同时装 v1..v4 变体（智能网格/），
    「目录清单」不再等于「件清单」；要件清单用 _mesh_files()。此处返回
    含 ext 的最外层目录（生成源按整棵命中算根），objs 字段保持兼容。
    147 B4：调用方若已收集过件清单（_mesh_files 结果），传 files 复用——
    免得同一资产树整树 walk 两遍（/api/status 每 60s 触发一次的 I/O 放大）。
    """
    out = []
    files = files if files is not None else _mesh_files(d, ext)
    if not files:
        return out
    # 归组键 = 路径中**最后一级** 生成源* 目录（docs/713 B 方案）。
    # 存量：生成源在资产根下一 → 与旧口径 parts[0] 完全等价；
    # 服装层内：私服/生成源（tripo3d-p2）/智能网格/v1/x.obj → 归到
    # 私服/生成源（tripo3d-p2），与 _dimensions_for 的 generations.dir 同键，
    # 前端 `v.dir === gen.dir` 才能正确过滤。
    top = {}
    for f in files:
        rel = f.relative_to(d)
        parts = rel.parts
        gen_idx = [i for i, seg in enumerate(parts[:-1])
                   if seg == "生成源" or seg.startswith("生成源")]
        key = "/".join(parts[:gen_idx[-1] + 1]) if gen_idx else (parts[0] if parts else "")
        top.setdefault(key, []).append(f)
    for name in sorted(top):
        p = d / name
        if p.is_dir():
            out.append(p)
    return out


SCRATCH_DIRS = {"work", "worktree"}      # 本地试验场，不是资产（见 _asset_dirs_in 注释）


def _is_asset_dir(d: Path) -> bool:
    """资产目录判据。旧版对 9 个标记名各问一遍 `(d/m).exists() or _has_sub_dir(d,m)`，
    而 `_has_sub_dir` 每次重新 iterdir 整个目录 → 一个资产 18 次目录遍历（实测 2,663 次
    `is_dir()` = 134ms 的主要来源）。改成一次 `_listing` 拿全子项，判据逐条等价：
    标记名命中「任意子项同名」或「目录同名 / 带全角括号来源后缀」（docs/124 命名规范，
    半角 `(` 不认——避免把 `obj原始模型(old)` 这类临时目录误认为规范目录）。"""
    entries = _listing(d)
    names = {n for n, _ in entries}
    dirs = {n for n, i in entries if i}
    for m in _ASSET_MARKERS:
        if m in names or any(n == m or n.startswith(m + "（") for n in dirs):
            return True
    if any(n.endswith("三视图") for n in dirs):
        return True
    return any(not i and Path(n).suffix.lower() in (".obj", ".blend", ".glb")
               for n, i in entries)


def _asset_dirs_in(r: Path) -> list:
    """`r` 下的资产目录（跳过 `_` / `.` 前缀与试验场）。

    `work/` 是本地试验场（放 .blend 试跑），被 `_is_asset_dir` 的「有 .blend」那条认成
    资产后会进 status 名字表，让所有 `.work` 字面量都被规则 25 判成写死资产名（2026-12-06）。
    """
    return [d for d in sorted(r.iterdir())
            if d.is_dir() and not d.name.startswith(("_", "."))
            and d.name.lower() not in SCRATCH_DIRS and _is_asset_dir(d)]


def asset_groups(root: Path) -> list:
    """资产目录分组表 `[(组根, [目录...])]`：枢纽仓并仓 + 同名先到先得（资源区在成品区前）。

    与 `scan_tree` 同源——它现在也调本函数，`brief` 的「现有资产」清单才不可能漂。
    旧版清单要先扫完 12 件资产才拿得到（8.5s），而它只在用法错误 / 拼错时用。
    """
    root = Path(root).resolve()
    groups = [(root, _asset_dirs_in(root))]
    # 枢纽仓（主仓根）：嵌套的资产仓/成品仓并入同一份账，否则主仓根扫到 0 资产
    for sub in ASSET_VOLUMES:
        nd = root / sub
        if nd.is_dir():
            groups.append((nd, _asset_dirs_in(nd)))
    seen, merged = set(), []          # [(组序号, 根, 目录)]
    for g_i, (gr, gd) in enumerate(groups):
        for d in gd:
            if d.name in seen:
                continue
            seen.add(d.name)
            merged.append((g_i, gr, d))
    groots = [gr for gr, _ in groups]  # 组根表在剔空组之前取：g_i 是 merged 的组序号
    return [(gr, [d for k, _, d in merged if k == g_i])
            for g_i, gr in enumerate(groots)]


def asset_dir_names(root: Path) -> list:
    """资产目录名（顺序同 `scan_tree` 的 assets），给用法/拼错提示用——不扫账、不读 GLB。"""
    return [d.name for _, gd in asset_groups(root) for d in gd]


# ── 分层：不变量层 vs 工作层（2026-12-03）────────────────────────────────────
# 资产拆成两个物理根之后（rigcheck-assets 只放 参考图/生成源，绑定件留在本地工作树），
# 「交付件不存在」在不变量层里不是缺陷、是分层定义本身。判定不猜、认仓根标记文件：
# 有 `.invar-only` = 本根是不变量层，指向交付目录的指针一律标 layer="out"，不报红。
# 反过来的风险必须堵住：生成源真丢了仍然是红（GEN_SRC_MISSING 不豁免），别让分层变成静音。
DELIVER_DIRS = slots.DELIVER          # 别名保留（旧引用名），真源在 slots.py


def is_invar_layer(root: Path) -> bool:
    return (Path(root) / INVAR_MARK).is_file()


def is_deliver_ptr(raw: str) -> bool:
    """指针是否指向交付目录——实现与别名表都在 slots.py（本模块只转一层，兼容旧引用）。"""
    return slots.is_deliver_ptr(raw)


# ledger_path / auto_bind_root 单源在 rigcheck_util（2026-12-03 收口：全仓 ~10 个工具都要
# 跨根认 dist 账本，放本模块会让不 import status_scan 的脚本各自再抄一份）。此处保留
# 模块级名字给既有调用方（run.py / viewer_serve.py / 测试）dot 取用。
from rigcheck_util import ledger_path, auto_bind_root  # noqa: E402,F401


# ── 素材标记（A7，docs/1006 §四）─────────────────────────────────────────────
# 资产根 `素材.json` = 「此目录的生成件按素材收、不走 S1 起的验收」的机读出口。
# NOT_DELIVERED 的行动行写了「或明确标为素材」但此前全仓没有这个出口——3 件实测
# 挂黄码后分不清素材件 vs 待验收件。形状沿 asset_*.json 候选台账先例：
# 资产根一个标记 JSON（不进 git，.gitignore 只放行 *.md 与 asset.json），
# layout 白名单放行（run.py），status/docgen 消费派生状态。
MATERIAL_FILE = "素材.json"


def load_material(d: Path) -> dict | None:
    """读资产根 素材.json；缺失/损坏返回 None（损坏时调用方报黄旗）。"""
    p = d / MATERIAL_FILE
    if not p.is_file():
        return None
    try:
        doc = read_json(p)
        return doc if isinstance(doc, dict) else None
    except Exception:
        return None


def _renders_for(root: Path, d: Path, data: dict | None, tool_root: Path | None = None) -> list:
    """各阶段渲染落点单一事实源（docs/158）。只登记磁盘真实存在的资源。

    每项 {stage, role, label, path, url, available, note}：
      - path = 仓库根相对路径（正斜杠），url = / 前缀供浏览器直取；两者都空表示无资源。
      - role=cover 是 3D 资产封面主图（S1 分色 front）；role=design_basis 是设计基准立绘（S0）。
      - S4/S5 只登记既有产物（UV JSON / anim_video 帧），没有就留空 + note，绝不新渲图。
    匹配一律用严格目录名（AGENTS「目录即归属」），不复用前端 token 模糊匹配，避免跨资产误关联。
    """
    adir = d.name
    tool_root = Path(tool_root or REPO_ROOT)
    reports = reports_root(tool_root)
    out = []

    def _report_logical(hit: Path) -> str:
        """磁盘报告可能不在 tool_root/reports 下（RIGCHECK_REPORTS_ROOT 外置根）→ 仍输出逻辑路径。"""
        try:
            return hit.relative_to(tool_root).as_posix()
        except ValueError:
            try:
                return reports_logical(*hit.relative_to(reports).parts)
            except ValueError:
                return hit.as_posix()

    def add(stage, role, label, rel=None, note=None, base=None, actual=None):
        # rel 有两种口径：仓库根相对（`_rigcheck/reports/...` → 工具根）、资产相对
        # （`<资产>/三视图/...` → 资产根）。六仓分治后两者不再是同一个根，按 base 选。
        # actual：外部 reports 根下文件的真实磁盘路径，避免拿逻辑路径去 tool_root 下误判不存在。
        p = Path(rel) if rel else None
        b = Path(base) if base else root
        exists = bool(actual.is_file()) if actual is not None else bool(p and (b / p).is_file())
        out.append({"stage": stage, "role": role, "label": label,
                    "path": (p.as_posix() if p else None),
                    "url": ("/" + p.as_posix() if exists else None),
                    "available": exists, "note": note})

    # ── S0 设计基准立绘：顶层 refs.character_art = 主服装指针，优先；
    #    outfits 可能只登记旁套（芳乃：校服在顶层、私服在 outfits），不许反客为主。
    #    顶层缺失才退 outfits 首套 character_art；再退三视图目录启发式（与 viewer _art_for 同口径）──
    refs = (data or {}).get("refs") or {}
    art_rel = refs.get("character_art")
    outfits = refs.get("outfits") or {}
    if not art_rel and isinstance(outfits, dict):
        art_rel = next((o.get("character_art") for o in outfits.values()
                        if isinstance(o, dict) and o.get("character_art")), None)
    if art_rel and (d / art_rel).is_file():
        add("S0", "design_basis", "基准立绘（设计意图）", f"{adir}/{art_rel}".replace("\\", "/"))
    else:
        hint = next((p for p in d.glob("*三视图*/*立绘*.*") if p.is_file()), None) or \
               next((p for p in d.glob("*三视图*/原图/*.*") if p.is_file()), None)
        if hint:
            add("S0", "design_basis", "基准立绘（未登记·启发式）",
                hint.relative_to(root).as_posix(), "散落图未登记：控制台素材页可一键登记到 refs")
        else:
            add("S0", "design_basis", "基准立绘（设计意图）", None, "无登记立绘，也无三视图目录候选")

    # ── S1 分色渲染：严格 <adir>_parts/<tag>_meta.json，取 front 作封面 ──
    pdir = reports / f"{adir}_parts"
    cover_rel = None
    views = []
    cover_actual = None
    if pdir.is_dir():
        for mp in sorted(pdir.glob("*_meta.json")):
            try:
                meta = read_json(mp)
            except Exception:
                continue
            pngs = meta.get("pngs") or []
            front = next((x for x in pngs if str(x).endswith("_front.png")), None)
            if front and cover_rel is None:
                cover_rel = reports_logical(f"{adir}_parts", front)
                cover_actual = pdir / front
            for x in pngs:
                if (pdir / x).is_file():
                    views.append({"tag": meta.get("tag"), "view": Path(x).stem.split("_")[-1],
                                  "path": reports_logical(f"{adir}_parts", x)})
    add("S1", "cover", "3D 分色正面（封面主图）", cover_rel,
        None if cover_rel else "无 part_color 分色图：变体页点「渲这版」生成（需 Blender）",
        base=tool_root, actual=cover_actual)
    out[-1]["views"] = views[:8]

    # ── S1–S2 / S2–S3 / S5：严格 reports/<stage>/<adir>/ ──
    for stage, role, label, pat, count_pat in (
        ("S1-S2", "part", "分件读数 JSON", "*_parts.json", "*_parts.json"),
        ("S2-S3", "defect", "形变读数 JSON", "defect_*.json", "defect_*.json"),
        ("S5", "uv", "UV 读数 JSON", "*_uv.json", "*_uv.json"),
    ):
        sub = reports / role / adir
        hit = next((p for p in sorted(sub.glob(pat))), None) if sub.is_dir() else None
        add(stage, role, label, _report_logical(hit) if hit else None,
            None if hit else f"无 {role} 读数：{role} 目录为空", base=tool_root, actual=hit)
        if hit:
            out[-1]["count"] = len(list(sub.glob(count_pat)))

    # ── S4 动作：无独立落点，只有 anim_video 序列帧；不把整段帧伪称「最坏形变专图」──
    worst_frame = None
    am = (data.get("checks") or {}).get("anim_probe") if data else None
    if isinstance(am, dict):
        by = am.get("by_action") or {}
        worst_frame = next((v.get("worst_frame") for v in by.values() if v.get("worst_frame")), None)
    add("S4", "anim", "动作最坏形变", None,
        "无落点：逐帧读数在 anim_summary，最坏帧仅供 3D 复核；序列帧见 reports/anim_video（非专图）")
    if worst_frame is not None:
        out[-1]["worst_frame"] = worst_frame

    # ── S6 出库：交付 GLB 在资产目录内，不走 reports ──
    glb = ((data or {}).get("files") or {}).get("glb")
    dglb = d / glb if glb and (d / glb).is_file() else None
    add("S6", "deliver", "交付 GLB", dglb.relative_to(root).as_posix() if dglb else None,
        None if dglb else "交付 GLB 不在资产目录（见 files.glb 指针）")

    return out


_GEN_SRC = re.compile(r"生成源（([^）]+)）")


def _dimensions_for(d: Path, data: dict | None, rec: dict) -> tuple:
    """资产两级归属维度（docs/159，不改 asset.json）：
    outfits 从 refs.outfits 的 key 派生（单服装存量归「默认」）；
    generations 从磁盘 `生成源（xxx）` 目录派生（旧名归「未标注」）。
    **不能只用 rec["model_dirs"]**：它只扫 .obj，纯 GLB 生成源（tripo3d-p2 带贴图 /
    h3.1 高精度）会被漏掉——小春/百可花/独角兽实测各有两套源却只报一套。
    每项只带身份 + 现成引用，不重算任何探针指标。"""
    refs = (data or {}).get("refs") or {}
    raw = refs.get("outfits") or {}
    outfits = []
    _primary = rec.get("primary_outfit")
    # 单一事实源：asset.json.files.primary_outfit 已声明时直接用它，不再靠 refs.character_art
    # 路径首段猜主服装。仅存量未声明资产才退回 implicit_main_outfit；source 把来源标出来供审计。
    main = _primary or implicit_main_outfit(refs, str(d))
    main_src = "asset.json" if _primary else ("derived:path" if main else "derived:default")

    def _delivered(name):
        if name == _primary or not name:
            _slot = (rec.get("files") or {}).get("glb") or {}
        else:
            _slot = ((rec.get("outfit_files") or {}).get(name) or {}).get("glb") or {}
        return bool(_slot.get("exists"))

    if isinstance(raw, dict) and raw:
        # 多服装：顶层主服装（如「校服」）常常不登记进 refs.outfits，但它是主指针且有自己的
        # 目录；不补进列表，页面服装选择器就没有它，参考图页会把它当无归属推测图漏进旁套
        # （docs/716 串素材）。主服装排第一，与 _art_for 的「顶层优先」同口径。
        if main and main not in raw:
            rel = refs.get("character_art")
            ok = bool(rel) and (d / rel).is_file()
            outfits.append({"name": main, "art": rel if ok else None,
                            "url": ("/" + f"{d.name}/{rel}".replace("\\", "/")) if ok else None,
                            "has_art": ok,
                            "delivered": _delivered(None if not _primary else main),
                            "source": main_src})
        for name, od in raw.items():
            od = od if isinstance(od, dict) else {}
            rel = od.get("character_art")
            ok = bool(rel) and (d / rel).is_file()
            outfits.append({"name": name, "art": rel if ok else None,
                            "url": ("/" + f"{d.name}/{rel}".replace("\\", "/")) if ok else None,
                            "has_art": ok, "delivered": _delivered(name),
                            "source": "asset.json" if name == _primary else "derived:refs"})
        # 主服装置顶：无论来自显式声明、隐式补位还是已登记进 refs.outfits，
        # 页头选择器默认第一项都应是主指针指向的那套（与 _art_for「顶层优先」同口径）。
        if main:
            outfits.sort(key=lambda o: 0 if o["name"] == main else 1)
    else:
        # 单服装存量：不再硬造「默认」把真实服装名（校服/和服）藏起来——
        # 用户抱怨「看资产不知道是哪个服饰」的一大半来自这里。
        rel = refs.get("character_art")
        ok = bool(rel) and (d / rel).is_file()
        outfits.append({"name": main or "默认", "art": rel if ok else None,
                        "url": ("/" + f"{d.name}/{rel}".replace("\\", "/")) if ok else None,
                        "has_art": ok, "delivered": _delivered(None), "source": main_src})

    # 生成源：直接扫磁盘目录名，obj / glb 都登记（model_dirs 只扫 obj，会漏纯 GLB 源）。
    # obj_count 用 model_dirs 的现成计数补全，避免重扫文件；文件名列表不进 status（避免膨胀）。
    # docs/713 B 方案：生成源可住在服装层内（私服/生成源（tripo3d-p2）/）。
    #   - 顶层源 name 保持原样（存量深链不破）；服装层内源 name = 「服装·源」，
    #     避免与顶层同名源在下拉里撞名；项带 outfit 归属供前端双维过滤。
    #   - obj 计数按**完整相对路径**匹配 model_dirs.dir（不再按末段），
    #     否则顶层与服装层内的同名生成源会串计数。
    obj_by_dir = {(md.get("dir") or "").replace("\\", "/"): (md.get("objs") or [])
                  for md in (rec.get("model_dirs") or [])}
    generations = []

    def _add_gen(p: Path, outfit: str | None):
        m = _GEN_SRC.search(p.name)
        if not m:
            return                        # 旧名生成目录不冒充「生成源」维度
        full = f"{d.name}/{p.name}" if not outfit else f"{d.name}/{outfit}/{p.name}"
        name = m.group(1) if not outfit else f"{outfit}·{m.group(1)}"
        generations.append({"name": name, "dir": full, "outfit": outfit,
                            "obj_count": len(obj_by_dir.get(full, []))})

    for p in sorted(d.iterdir(), key=lambda x: x.name):
        if not p.is_dir():
            continue
        _add_gen(p, None)
        # 服装层内的生成源（docs/713）：一层即可，与 _is_outfit_dir 判据同层。
        if _is_outfit_dir(p):
            for sp in sorted(p.iterdir(), key=lambda x: x.name):
                if sp.is_dir() and (sp.name == "生成源" or sp.name.startswith("生成源")):
                    _add_gen(sp, p.name)
    return outfits, generations


def _resolve_ptr(root: Path, d: Path, raw: str, bind_root: Path | None = None,
                 ledger_home: Path | None = None):
    """交付指针 → (path 字符串, 命中的 Path 或 None)。

    绝对 / 树根相对 / 资产目录相对三种写法按同一顺序找第一个存在的（scan_asset 与
    `_prehash_pointers` 共用，避免预哈希查表键和现场解析出两种字符串）。

    分层（2026-12-03）：绑定件住在**另一个根**时给 bind_root。指针两种写法都要能跨根解析：
    资产相对 `绑定工作区（tripo-p2.0）/x.blend` → bind_root/资产名/…；
    树根相对 `千恋万花-丛雨/绑定成品/x.blend` → bind_root/千恋万花-丛雨/…。
    查序：先原有两处（同根形状不变、判据不漂），再跨根两处。

    账本搬家（2026-12-04）：指针**丢失时的显示基准**跟账本的家走（ledger_home =
    权威 asset.json 所在树根）。dist 账本写的是 dist 根相对路径，若红字仍按扫描根
    （资源区）拼出来，等于指着一张「往资源区塞绑定成品」的假地图找丢失件——判词没错，
    路径在误导。命中时不受影响（hit 就是真位置）。
    """
    pp = Path(raw)
    # 成品区账本也有工作区相对的显式指针。前缀已经指定成品卷和资产；
    # 即使从资源区扫描或目标尚未生成，也不能再拼出第二层成品卷。
    if bind_root is not None and bind_root.name == VOLUME_DIST and pp.parts[:2] == (VOLUME_DIST, d.name):
        target = bind_root.parent / pp
        return repo_rel(target), target if target.exists() else None
    cands = [pp] if pp.is_absolute() else [root / raw, d / raw]
    if bind_root is not None:
        cands += [bind_root / raw, bind_root / d.name / raw]
    hit = next((c for c in cands if c.exists()), None)
    miss = ledger_home / raw if (hit is None and ledger_home is not None and not pp.is_absolute()) \
        else cands[0]
    # 存仓内相对（AGENTS「路径只写仓库相对路径」）；hit 仍是绝对 Path 供 exists/mtime 用
    return repo_rel(str(hit or miss)), hit


def final_texture_source(obj_path: str | Path) -> Path | None:
    """智能网格白模 → 同服装「贴图生成*」里同 stem 前缀的最终件（只读，不猜服装）。

    2026-12-06 用户现象：账本 files.gen_obj 还指智能网格 v4，AI 按惯性拿旧 Tripo
    动作件开绑；同目录的贴图生成（2Kpbr）里已有带 UV/PBR 的最终 obj。这里只做
    机械判定：路径含 `智能网格`，就在它所在的生成源目录下找 `贴图生成*`，要求
    候选 stem 以白模 stem 开头（`...-v4` → `...-v4_2K`），避免把旧「居家服」
    4Kpbr 当私服最终源。没有候选返回 None，不凭文件名猜。
    """
    p = Path(obj_path)
    parts = p.parts
    if "智能网格" not in parts:
        return None
    i = parts.index("智能网格")
    if i == 0:
        return None
    base = Path(*parts[:i])
    if not base.is_dir():
        return None
    stem = p.stem
    hits: list[Path] = []
    try:
        dirs = sorted(x for x in base.glob("贴图生成*") if x.is_dir())
    except OSError:
        return None
    for d in dirs:
        for ext in ("*.obj", "*.glb"):
            for f in d.rglob(ext):
                # 同版前缀：v4 / v4_2K / v4-uv；不匹配居家服-v4_4K 这类异服装件。
                if f.stem.startswith(stem) or stem in f.stem:
                    hits.append(f)
    if not hits:
        return None
    # OBJ 优先（gen_obj 消费方），同后缀取短名（少 hash/副本）
    return sorted(hits, key=lambda x: (x.suffix.lower() != ".obj", len(x.stem), str(x)))[0]


def _index_binding(bind_root: Path | None) -> dict:
    """绑定区索引 {文件名: [绝对 Path,...]}，只收**交付目录里**的文件（深度 ≤4）。

    为什么需要它：物理分层后 `asset.json` 里的指针还是老写法
    `资产/绑定成品/x.glb`，而文件已经在 `资产/服装/绑定工作区（线）/x.glb`。
    人不该去手改 12 份 asset.json（改完还是得再改一次），所以按**槽位规则**回找：
      绑定根/资产/服装/绑定工作区*/x.glb ｜ 绑定根/资产/绑定成品/x.glb
    只认 `slots.DELIVER` 的目录名、跳过 `_`/`.` 开头的（`_待分线` 这类收纳区不参与），
    命中多份时**不猜**——退回红并把候选报出来。

    实测 12 资产 28 指针：直查 0.09s，本索引 0.4s（1.4GB 树只走目录不读文件）。
    """
    idx: dict[str, list[Path]] = {}
    if bind_root is None or not Path(bind_root).is_dir():
        return idx
    root = Path(bind_root)
    for dp, dns, fns in os.walk(root):
        p = Path(dp)
        try:
            depth = len(p.relative_to(root).parts)
        except ValueError:
            continue
        if depth > 4:
            dns[:] = []
            continue
        dns[:] = [d for d in dns if not d.startswith(("_", "."))]
        # 交付目录名两种形态都认：`绑定成品`（平铺）与 `绑定工作区（tripo-p2.0）`（按线分，带括号后缀）
        if p is not root and any(p.name == d or p.name.startswith(d) for d in slots.DELIVER):
            for f in fns:
                idx.setdefault(f, []).append(p / f)
    return idx


def _pick_by_slot(bind_index, raw: str, rec: dict, flag, label: str):
    """槽位规则回找唯一命中；0 命中返回 None（交给原判据），多命中报黄不猜。"""
    if not bind_index or not slots.is_deliver_ptr(raw):
        return None
    cands = bind_index.get(Path(str(raw)).name) or []
    if len(cands) == 1:
        return cands[0]
    if len(cands) > 1:
        shown = ", ".join(repo_rel(str(c)) for c in cands[:3])
        flag("yellow", "DELIVER_AMBIGUOUS",
             f"{label}: 绑定区里同名件 {len(cands)} 份（{shown}）——按线分目录或改名后再认，脚本不替你挑")
    return None


def _prehash_pointers(root: Path, dirs, bind_root: Path | None = None) -> dict:
    """各资产 asset.json 指到的成品，先并发哈希一次 → {path 字符串: sha256}。

    形变新鲜度的 sha 复核是 scan_tree 的最大单项开销（2026-12-01 实测 16 文件 / 174 MB：
    串行 425ms → 4 线程 172ms，摘要逐位一致；哈希是 C 实现且读盘为主，GIL 在这一步不构成瓶颈）。
    这里按**超集**哈希（凡指针存在就算，不管 mtime 是否 120s 内），scan_asset 里的新鲜度判据
    一字不动、只是查表，故 status.json 的 flag 顺序与内容不变；表里没有仍回退现场哈希。
    """
    paths = set()
    for d in dirs:
        aj = ledger_path(d, bind_root)
        if not aj.exists():
            continue
        home = bind_root if (bind_root and aj.parent != d) else root
        try:
            files = (read_json(aj).get("files") or {})
        except (OSError, ValueError):
            continue   # 缺件/坏 JSON：这件没有读数，跳过（不是未知异常）
        blocks = [files]
        outfits = files.get("outfits")
        if isinstance(outfits, dict):
            blocks += [b for b in outfits.values() if isinstance(b, dict)]
        for block in blocks:
            for key in ("blend", "glb"):
                raw = block.get(key)
                if raw:
                    ptr, hit = _resolve_ptr(root, d, raw, bind_root, ledger_home=home)
                    if hit:
                        paths.add(ptr)   # 键必须与 scan_asset 查表用的 ent["path"] 同形（都是 repo_rel）
    if not paths:
        return {}
    from concurrent.futures import ThreadPoolExecutor
    from rigcheck_util import sha256_of

    ordered = sorted(paths)
    with ThreadPoolExecutor(max_workers=min(4, len(ordered))) as ex:
        return dict(zip(ordered, ex.map(sha256_of, ordered)))


def _local_naive(dt):
    """统一到「本机本地时间、无时区」：账本 generated 带 +08:00，文件 mtime 是 naive。

    naive 与 aware 直接相减会 TypeError，且 scan_tree 会整件资产 SCAN_ERROR
    （实测致 variant_scan parts=0、viewer「0 版登记」）。
    """
    if dt is None or dt.tzinfo is None:
        return dt
    return dt.astimezone().replace(tzinfo=None)


def _check_file_staleness(ent, block, label, key, pre_sha, sha_man, flag, generated,
                          asset_dir_name=""):
    """单交付槽的新鲜度判据（顶层 files 与 files.outfits.<服装> 共用）。

    判据文本与旧版逐字一致，只把 `files.{key}` 换成调用方给的 label；多服饰的
    冻结指纹在各服装块里，不能再去顶层找 `{key}_sha`。
    """
    if not ent["exists"]:
        return
    try:
        gen_dt = _local_naive(datetime.fromisoformat(generated)) if generated else None
    except ValueError:
        gen_dt = None
    frozen = block.get(f"{key}_sha")
    ent["freeze_sha"] = frozen
    ent["sha_src"] = (block.get("sha_src") or "freeze") if frozen else None
    if not gen_dt:
        return
    mt = _local_naive(datetime.fromisoformat(ent["mtime"]))
    touched = mt - gen_dt > timedelta(seconds=120)
    p = ent["path"]
    if not touched and not frozen:
        return
    actual = pre_sha.get(p) or sha256_of(resolve(p))
    if not actual:
        ent["stale"] = "unreadable" if touched else None
        return
    rel = str(ent["raw"]).replace("\\", "/")
    known = sha_man.get(rel)
    ent["stale_baseline"] = "freeze" if frozen else ("manifest" if known else "none")
    if frozen:
        if actual == frozen:
            if touched:
                ent["stale"] = "copy_only"
                if ent["sha_src"] == "stamped":
                    flag("yellow", "STAMPED_BASELINE",
                         f"{label}.{key} 内容 = 补写指纹（{frozen[:8]}，建于 {block.get('sha_stamped')}），"
                         f"但固化在 {generated}、文件 mtime {ent['mtime']}：冻结→mtime 之间"
                         "是否重导过，事后指纹查不出来。要真自证就重跑 deliver/manifest 一起冻结。")
            return
        ent["stale"] = "content_changed"
        flag("yellow", "STALE_FREEZE",
             f"{label}.{key} 内容与 asset.json 的冻结指纹不一致（{frozen[:8]}→{actual[:8]}，"
             f"指纹来源 {ent['sha_src']}，mtime {ent['mtime']} vs 固化 {generated}）："
             "探针读数测的不是现在这份交付件 → 重跑 glb_gate + manifest --note")
        return
    if known:
        if actual == known:
            ent["stale"] = "copy_only"
            if touched:
                flag("yellow", "STALE_NO_FROZEN_SHA",
                     f"{label}.{key} mtime 晚于固化时间 {generated}，内容只对上"
                     f"backup_manifest（{known[:8]}）——该清单 doctor 每次全树重算，"
                     f"证明不了「冻结以来」没变。补指纹："
                     f"python _rigcheck\\tools/asset/manifest.py --stamp-sha --out {asset_dir_name}\\asset.json")
            return
        ent["stale"] = "content_changed"
        flag("yellow", "STALE_FREEZE",
             f"{label}.{key} mtime {ent['mtime']} 晚于固化时间 {generated}，"
             f"且 sha256 与备份清单不一致（{known[:8]}→{actual[:8]}）："
             "真重导过没重固化？重跑 glb_gate + manifest --note")
        return
    ent["stale"] = "unverified"
    flag("yellow", "STALE_FREEZE",
         f"{label}.{key} mtime {ent['mtime']} 晚于固化时间 {generated}："
         "重导过没重固化？重跑 glb_gate + manifest --note（无冻结指纹、备份清单也无此文件，"
         "sha256 无法复核）")


def load_adrs(root: Path) -> list:
    """`docs/decisions/ADR-*.md` → [{adr,title,status_raw,pending,tokens}]。
    **ADR 文件的「状态」行是待拍板事项的唯一真源**；`decisions/README.md` 那张表是人抄副本
    （实测连「docs 有 74 篇」这种数都漂过，见 docs/ADR-006 背景）。所以 status 只从这里读。
    tokens = 文里出现的 ascii 件名级 token（≥5 字符），用于把 ADR 挂到具体资产上。"""
    out = []
    dec = Path(root) / "docs" / "decisions"
    if not dec.is_dir():
        return out
    for af in sorted(dec.glob("ADR-*.md")):
        try:
            atext = af.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue   # 读不了的 ADR 不阻断整轮扫描
        m = re.search(r"\|\s*状态\s*\|\s*(.+?)\s*\|", atext)
        status_raw = (m.group(1) if m else "").replace("*", "").strip()
        parts = af.stem.split("-")
        out.append({
            "adr": "-".join(parts[:2]) if len(parts) >= 2 else af.stem,
            "file": f"docs/decisions/{af.name}",
            "title": atext.splitlines()[0].lstrip("# ").strip(),
            "status": status_raw,
            "pending": "待拍板" in status_raw,
            "text": atext,
        })
    return out



_CTX_FIELDS = ("data", "files", "ptr_home", "geo", "rig", "kl", "checks",
               "bound", "upstream", "_g2_outfit", "aj", "_mat", "sm", "objs", "dp", "ev")


class _ScanCtx:
    """scan_asset 的扫描上下文（12-05 拆分）：段与段之间只经这里共享状态。

    为什么不是 9 个函数互相传 14 个参数：原 896 行单函数里这些值本来就是一个作用域的
    局部变量，机械搬进 ctx 才能保证「拆分不改语义」——验收判据是 status.json **逐字节相等**，
    不是「看起来更清楚」。
    """

    def __init__(self, rec, root, d, tool_root, pre_sha, adrs, invar, bind_root, bind_index):
        self.rec = rec
        self.root, self.d, self.tool_root = root, d, tool_root
        self.pre_sha, self.adrs, self.invar = pre_sha, adrs, invar
        self.bind_root, self.bind_index = bind_root, bind_index
        self.data = self.files = self.ptr_home = None
        self.geo = self.rig = self.kl = None
        self.checks = None
        self.bound = self.upstream = None
        self._g2_outfit = None
        self.aj = self._mat = self.sm = self.objs = self.dp = self.ev = None

    def flag(self, level, code, msg):
        self.rec["flags"].append({"level": level, "code": code, "msg": msg})

    def absorb(self, ns):
        """把本段赋值过的共享字段送回 ctx（值没变时是恒等赋值，不引入语义）。"""
        for f in _CTX_FIELDS:
            if f in ns:
                setattr(self, f, ns[f])


def _collect_ledger(ctx):
    rec, flag = ctx.rec, ctx.flag
    root, d, tool_root = ctx.root, ctx.d, ctx.tool_root
    pre_sha, adrs, invar = ctx.pre_sha, ctx.adrs, ctx.invar
    bind_root, bind_index = ctx.bind_root, ctx.bind_index
    data, files, ptr_home = ctx.data, ctx.files, ctx.ptr_home
    geo, rig, kl = ctx.geo, ctx.rig, ctx.kl
    checks = ctx.checks
    bound, upstream = ctx.bound, ctx.upstream
    _g2_outfit = ctx._g2_outfit
    aj, _mat, sm, objs, dp, ev = (ctx.aj, ctx._mat, ctx.sm, ctx.objs, ctx.dp, ctx.ev)
    # ── asset.json ──
    data = None
    aj = ledger_path(d, bind_root)
    # 账本搬家（2026-12-04）：指针丢失的显示基准 = 权威账本所在树根（dist 账本用 dist 路径）
    ptr_home = bind_root if (bind_root and aj.parent != d) else root
    if aj.exists():
        try:
            data = read_json(aj)
        except Exception as e:
            flag("yellow", "ASSET_JSON_BAD", f"asset.json 解析失败: {e}")
    rec["asset_id"] = (data or {}).get("asset") or "-"
    rec["status"] = (data or {}).get("status")
    rec["generated"] = (data or {}).get("generated")
    kl = (data or {}).get("known_limits")
    rec["known_limits_n"] = len(kl) if isinstance(kl, list) else None
    geo, rig = (data or {}).get("geometry") or {}, (data or {}).get("rig") or {}
    rec["tri"] = geo.get("triangles")
    rec["joints"] = rig.get("joints")
    rec["morph"] = rig.get("morph_targets")
    # refs 此前恒 null：status_scan 全文没读 asset.json 的 refs（142 调研③）。
    # 一行补齐 → status.json 带出基准立绘/服装登记，控制台 F1/F10 与 overlay 免枚举各 asset.json。
    rec["refs"] = (data or {}).get("refs")

    # ── 素材标记（A7，docs/1006 §四）：资产根 素材.json = 「此目录的生成件按素材收、不走验收」的机读出口 ──
    rec["material"] = _mat = load_material(d)
    if (d / MATERIAL_FILE).is_file() and _mat is None:
        flag("yellow", "MATERIAL_JSON_BAD", "素材.json 解析失败（应为 JSON 对象）——删掉或修好它")
    if _mat and data is not None:
        # 矛盾态（评审 A7-F2，2026-12-02）：先标素材、后又跑了 deliver——
        # NOT_DELIVERED 分支（data is None 才进）整个跳过，无任何提醒，docgen 状态列显示交付
        # status、status.json 里 material 仍 true → 下游谁读谁错。分诊决定以 asset.json 为准
        # （交付事实覆盖旧分诊），但旧标记必须说出口，不能躺在盘上装一致。
        flag("yellow", "MATERIAL_STALE",
             f"已交付 asset.json（status={rec['status'] or '—'}）但资产根仍有素材.json："
             "两份状态语义冲突——交付为准，摘掉旧标记："
             f"python _rigcheck\\run.py material --asset {d.name} --remove")

    # ── 交付指针：绝对 / 树根相对 / 资产目录相对 三种解析，逐个验存在性 ──
    files = (data or {}).get("files") or {}
    # 顶层指针的服装归属：显式 primary_outfit > 选版 gen_outfit > 顶层 refs 的服装层目录。
    # 后者是 docs/716 的合法存量形状（如丛雨 refs.character_art=常服/...，没有 gen_outfit）。
    rec["primary_outfit"] = (files.get("primary_outfit") or files.get("gen_outfit")
                             or implicit_main_outfit((data or {}).get("refs") or {}, str(d))
                             or None)
    rec["files"] = {}
    rec["outfit_files"] = {}

    def _scan_file_block(block, label):
        out = {}
        # vrm 指针（2026-12-02 加，R33-F3/docs/737）：莲样板起 files.vrm 是正式槽位，
        # status 之前不读它 → ENGINE_READY 派生与前端显示都拿不到。只报存在性，
        # 不做 DELIVERABLE_MISSING 红旗（vrm 是派生件，重跑 run.py vrm 即可再生）。
        for key in ("blend", "glb", "vrm"):
            raw = block.get(key)
            ent = {"raw": raw, "exists": None, "mb": None, "mtime": None, "path": None,
                   "stale": None}
            if raw:
                ent["path"], hit = _resolve_ptr(root, d, raw, bind_root, ledger_home=ptr_home)
                if hit:
                    ent["exists"] = True
                    ent["mb"] = round(hit.stat().st_size / 1048576, 1)
                    ent["mtime"] = _mt(hit).isoformat(timespec="seconds")
                else:
                    ent["exists"] = False
                    _hit = _pick_by_slot(bind_index, raw, rec, flag, label)
                    if _hit is not None:
                        ent["exists"] = True
                        ent["path"] = repo_rel(str(_hit))
                        ent["resolved_by"] = "槽位回找"
                        ent["mb"] = round(_hit.stat().st_size / 1048576, 1)
                        ent["mtime"] = _mt(_hit).isoformat(timespec="seconds")
                        out[key] = ent
                        continue
                    if invar and key != "vrm" and is_deliver_ptr(raw):
                        # 分层：交付件不属于不变量层，指针悬空是定义不是缺陷 → 只记数、不报红
                        ent["layer"] = "out"
                        rec["out_of_layer"] += 1
                    elif key == "vrm":
                        # vrm 是派生件（run.py vrm 一条命令再生），丢件不红旗、只标 exists=False
                        flag("yellow", "VRM_MISSING",
                             f"{label}.vrm → {ent['path']} 不存在：重跑 "
                             f"python _rigcheck\\run.py vrm <glb> --out {ent['path']}")
                    elif key == "glb" and (out.get("blend") or {}).get("exists") is True:
                        # 工程和导出件须来自同一台账块；主块或其它服装有 blend 不代表本件有源。
                        # docs/742：有本件工程源才可重建；轻导出保留既有 known_limits。
                        flag("yellow", "GLB_REBUILDABLE",
                             f"{label}.glb → {ent['path']} 不存在但 blend 工程源在库：glb 为派生件，"
                             f"重建 python _rigcheck\\run.py glb-export <blend> <该路径>；"
                             f"交付验收前需重建并复核指针 sha")
                    else:
                        flag("red", "DELIVERABLE_MISSING",
                             f"{label}.{key} → {ent['path']} 不存在"
                             f"（asset.json {rec['generated'] or '?'} 固化）")
            out[key] = ent
        return out

    rec["files"] = _scan_file_block(files, "files")
    rec["files"]["outfits"] = {}
    rec["outfit_limits_n"] = {}
    rec["outfit_stages"] = {}
    for _name, _block in (files.get("outfits") or {}).items():
        if isinstance(_block, dict):
            rec["outfit_files"][_name] = _scan_file_block(_block, f"files.outfits.{_name}")
            rec["files"]["outfits"][_name] = rec["outfit_files"][_name]
            rec["outfit_limits_n"][_name] = len(_block.get("known_limits") or [])
            # 阶段指针按服装层（docs/1005 §七之二 决策）：`tools/asset/manifest.py --stage --outfit <服装>` 写。
            # 不猜、不从 说明.md 反推——没固化就是 null，由下面的 STAGE_LEDGER_MISSING 说出口。
            rec["outfit_stages"][_name] = _block.get("stage")

    # ── 选版生成源指针（docs/714 §五）：FBX 权威源 + 工具链消费的派生 OBJ ──
    # 只在登记了键的资产上验：存量资产没这两个键，不该凭空红一片。
    for key in ("gen_fbx", "gen_obj"):
        raw = files.get(key)
        if not raw:
            continue
        ent = {"raw": raw, "exists": None, "mb": None, "mtime": None, "path": None}
        ent["path"], hit = _resolve_ptr(root, d, raw, bind_root, ledger_home=ptr_home)
        if hit:
            ent["exists"] = True
            ent["mb"] = round(hit.stat().st_size / 1048576, 1)
            ent["mtime"] = _mt(hit).isoformat(timespec="seconds")
            if key == "gen_obj":
                alt = final_texture_source(hit)
                if alt is not None:
                    flag("yellow", "GEN_PTR_STALE",
                         f"files.gen_obj 仍指智能网格白模 → {ent['path']}；"
                         f"同服装已有贴图生成最终源 → {repo_rel(str(alt))}。"
                         "先改 gen_obj 再开绑/重导，别按目录惯性拿旧件")
        else:
            ent["exists"] = False
            flag("red", "GEN_SRC_MISSING",
                 f"files.{key} → {ent['path']} 不存在（选版生成源指针；FBX 权威/OBJ 派生）")
        rec["files"][key] = ent
    ctx.absorb(locals())   # 本段赋值过的共享字段送回 ctx

    # 跨段状态回写（拆函数前它们是同一作用域的局部变量）


def _collect_freshness(ctx):
    rec, flag = ctx.rec, ctx.flag
    root, d, tool_root = ctx.root, ctx.d, ctx.tool_root
    pre_sha, adrs, invar = ctx.pre_sha, ctx.adrs, ctx.invar
    bind_root, bind_index = ctx.bind_root, ctx.bind_index
    data, files, ptr_home = ctx.data, ctx.files, ctx.ptr_home
    geo, rig, kl = ctx.geo, ctx.rig, ctx.kl
    checks = ctx.checks
    bound, upstream = ctx.bound, ctx.upstream
    _g2_outfit = ctx._g2_outfit
    aj, _mat, sm, objs, dp, ev = (ctx.aj, ctx._mat, ctx.sm, ctx.objs, ctx.dp, ctx.ev)
    # ── 新鲜度：成品比 asset.json 新 = 动过；但动过≠重导 ──
    #    拷贝/备份盘同步会改 mtime 而不改内容，2026-11-29 实测 10 条假警就是这类。
    #    基准分两级（2026-12-01 审计）：
    #      ① asset.json 的 files.*_sha —— 固化/补写那一刻的内容指纹，**随读数一起走**，
    #         不会被别的命令改写，是「探针所测的那份内容还在不在」的自证；
    #      ② backup_manifest.sha256 —— 全树重算的快照，doctor 每次覆盖，只能证明
    #         「距上次重算以来没变」：真重导只要跑过一次 doctor 就会被洗成 copy_only。
    #    有 ① 时只用 ①；只有 ② 时判据降级并另发 STALE_NO_FROZEN_SHA（黄）。
    sha_man = _load_sha_manifest(tool_root)
    for key in ("blend", "glb"):
        _check_file_staleness(rec["files"][key], files, "files", key,
                              pre_sha, sha_man, flag, rec["generated"], d.name)
    for _name, _block in (files.get("outfits") or {}).items():
        if not isinstance(_block, dict):
            continue
        _gen = _block.get("generated") or rec["generated"]
        for key in ("blend", "glb"):
            _ent = (rec["outfit_files"].get(_name) or {}).get(key)
            if _ent:
                _check_file_staleness(_ent, _block, f"files.outfits.{_name}", key,
                                      pre_sha, sha_man, flag, _gen, d.name)
    if rec["status"] == "PASS_WITH_LIMITS" and rec["known_limits_n"] == 0:
        # 多服饰：顶层 status 是各服装最坏值；若限制写在旁套块里，顶层列表为空是合法的，
        # 不能报「被洗掉」——只有所有 PWL 块都没登记限制才是真可疑（docs/715 §四②）。
        _outfit_has_limits = any(
            isinstance(b, dict) and b.get("status") == "PASS_WITH_LIMITS"
            and (b.get("known_limits") or [])
            for b in (files.get("outfits") or {}).values())
        if not _outfit_has_limits:
            flag("yellow", "LIMITS_WASHED",
                 "PASS_WITH_LIMITS 但 known_limits=[]：疑被 deliver 重跑洗掉（重跑要 --note 带回）")
    for _name, _block in (files.get("outfits") or {}).items():
        if not isinstance(_block, dict):
            continue
        if _block.get("status") == "PASS_WITH_LIMITS" and not (_block.get("known_limits") or []):
            flag("yellow", "LIMITS_WASHED",
                 f"files.outfits.{_name} 是 PASS_WITH_LIMITS 但 known_limits=[]："
                 f"疑被该服装的 deliver 重跑洗掉（重跑要 --note 带回）")

    # ── 产物目录分层（R39-F5 / docs/738 方案 F）──
    #    症状：8/8 资产的 `绑定成品/` 平铺压着「服装 × 生成线 × 版本」三维（107 个文件），
    #    靠文件名约定区分——AGENTS 那条「文件名 ≠ 指针」硬规矩就是它的症状。
    #    本轮只**立规约 + 报黄旗**：老件指针逐位不动（不因本方案改任何既有 asset.json），
    #    新交付件才走 `绑定成品/<服装>/<生成线>/`。
    #    判据：**指针文件直接坐在某个 `绑定成品/` 里**（没有下一级）= 平铺。
    _flat_ptrs = []
    for _label, _blk in [("files", files)] + [
            (f"files.outfits.{_n}", _b) for _n, _b in (files.get("outfits") or {}).items()
            if isinstance(_b, dict)]:
        for _k in ("blend", "glb"):
            _raw = str((_blk or {}).get(_k) or "").replace("\\", "/")
            if not _raw:
                continue
            _parts = _raw.split("/")
            # 槽位名单只认 slots（2026-12-03 一事实源；test_binding_root 钉住「不许再写字面量」）。
            # 这里保持**精确名**口径（别名目录不按平铺算），与 738 方案 F 的判据原文一致。
            if slots.DELIVER_CANON in _parts:
                _i = _parts.index(slots.DELIVER_CANON)
                if _i + 2 == len(_parts):        # 绑定成品/<件>.<ext> ⇒ 平铺
                    _flat_ptrs.append(f"{_label}.{_k}={_raw}")
    if _flat_ptrs:
        flag("yellow", "LAYOUT_FLAT",
             "交付指针落在**平铺**的 绑定成品/ 里（服装 × 生成线 × 版本三维压在一层，"
             f"只能靠文件名约定区分）：{'；'.join(_flat_ptrs)}。"
             "新规约 = 绑定成品/<服装>/<生成线>/（docs/738 方案 F）。"
             "**老件不迁**（指针逐位不动、不批量改既有 asset.json）；"
             "只有该资产要出第二套服装时才按需迁 + 同步改指针")
    ctx.absorb(locals())   # 本段赋值过的共享字段送回 ctx



def _collect_judgement(ctx):
    rec, flag = ctx.rec, ctx.flag
    root, d, tool_root = ctx.root, ctx.d, ctx.tool_root
    pre_sha, adrs, invar = ctx.pre_sha, ctx.adrs, ctx.invar
    bind_root, bind_index = ctx.bind_root, ctx.bind_index
    data, files, ptr_home = ctx.data, ctx.files, ctx.ptr_home
    geo, rig, kl = ctx.geo, ctx.rig, ctx.kl
    checks = ctx.checks
    bound, upstream = ctx.bound, ctx.upstream
    _g2_outfit = ctx._g2_outfit
    aj, _mat, sm, objs, dp, ev = (ctx.aj, ctx._mat, ctx.sm, ctx.objs, ctx.dp, ctx.ev)
    # ── 判据版本漂移（R39-F1 / docs/738 方案 A）──
    #    同一份字节在判据改了之后会拿到 PASS 与 FAIL 两个结论；而冻结读数里没有规则版本
    #    ⇒ 谁也查不出（实测：鞍马小春同一 sha，asset.json 记 PASS、今日 gate 记 FAIL，
    #    成因是 rig_families 的族表判词变了）。
    #    修法不是新造 hash 机制，是把探针**已经产出**的 tool_rev / rule_deps 随读数固化进
    #    checks（manifest 抄），这里比对当前工具的版本。
    #    **黄旗不是红闸**：判据一改，旧读数的**数值**仍然有效，过期的只是**判词**
    #    （红绿是交付口径，黄旗是信息位）——另开硬红闸会重犯「8/8 全红」的病。
    _checks = (data or {}).get("checks") or {}
    # 结构闸判词单独留一格：首屏判定要写「结构 PASS ｜ 形变 61% 超线」，不能把两者混成一个词。
    rec["gate_verdict"] = (_checks.get("glb_gate") or {}).get("verdict") or "—"
    # 所有带 verdict 的闸门块（glb_gate / bind_gate / split …）留给 GUI 做「哪道闸红了」摘要；
    # gate_verdict 仍只指结构闸，别把两者混成一个词。
    rec["gate_checks"] = {k: v.get("verdict") for k, v in _checks.items()
                          if isinstance(v, dict) and v.get("verdict")}
    # 每个冻结块 → 它可能来自哪个判据文件（同一份读数有多个生产者时都认）
    _rev_srcs = {
        "glb_gate": ("glb_gate",),
        "deform_probe": ("probe_deform",),
        "deform_pose": ("probe_deform",),
        "anim_probe": ("anim_probe", "glb_probe"),
        # S3 白模总判定（R41-F2）：S4 入口证据，与 glb_gate 同款比对。
        "g1gate": ("g1gate",),
        # `_PART` 角色映射校验器判据版本（part_map.py PART_MAP_REV）。
        "part_map": ("part_map",),
    }
    for _ck, _srcs in _rev_srcs.items():
        _blk = _checks.get(_ck)
        if not isinstance(_blk, dict):
            continue
        _cur = {k: rule_rev(k) for k in _srcs}
        _cur = {k: v for k, v in _cur.items() if v is not None}
        if not _cur:
            continue                      # 判据文件读不到版本号 → 降级不报（不当成「一致」）
        _have = _blk.get("tool_rev")
        if _have is None:
            flag("yellow", "RULE_REV_UNKNOWN",
                 f"checks.{_ck} 没记判据版本（tool_rev）——判据一改这份读数的判词就悄悄过期，"
                 f"而现在查不出；当前判据版本 {'/'.join(f'{k}={v}' for k, v in _cur.items())}。"
                 f"重跑一次该读数并固化即可（存量件普遍缺，属已知历史，不是坏件）")
            continue
        if not any(_have == v for v in _cur.values()):
            flag("yellow", "RULE_REV_OLD",
                 f"checks.{_ck} 记的判据版本 {_have} 与当前工具不一致"
                 f"（当前 {'/'.join(f'{k}={v}' for k, v in _cur.items())}）——"
                 f"这份读数的**数值**仍有效，但**判词**（红绿）可能已过期；重跑该读数即可")
        _deps = _blk.get("rule_deps") or {}
        for _dep_key, _dep_have in _deps.items():
            _dep_cur = rule_rev(_dep_key)
            if _dep_cur is None:
                continue
            if _dep_have != _dep_cur:
                flag("yellow", "RULE_REV_OLD",
                     f"checks.{_ck}.rule_deps.{_dep_key} 记 {_dep_have}，当前判据是 {_dep_cur}"
                     f"——判据侧改过（{_dep_key}），这份读数的判词可能已过期；重跑该读数即可")

    # ── `_PART` 角色映射新鲜度（2026-12-17）──
    #    manifest 固化前已硬校验（失败 rc=2 不落盘）；status 侧补最后一道信息位：
    #    GLB 重导 / 映射表被手改 / 指针悬空，不跑 deliver 也能在这里看见。
    _pm_raw = files.get("part_map")
    if isinstance(_pm_raw, str) and _pm_raw:
        _pm_path, _pm_hit = _resolve_ptr(root, d, _pm_raw, bind_root, ledger_home=ptr_home)
        _glb_raw = files.get("glb")
        _gp_path, _gp_hit = (_resolve_ptr(root, d, _glb_raw, bind_root, ledger_home=ptr_home)
                             if _glb_raw else (None, None))
        _bl_raw = files.get("blend")
        _bl_path, _bl_hit = (_resolve_ptr(root, d, _bl_raw, bind_root, ledger_home=ptr_home)
                             if _bl_raw else (None, None))
        if _pm_hit is None:
            flag("yellow", "PART_MAP_MISSING",
                 f"files.part_map → {_pm_path} 不存在：role 选择键已声明但盘上无映射表")
        elif _gp_hit is not None:
            try:
                from core import part_map as _pm  # noqa: E402  （2026-12-20 下沉 core）
                _pm_res = _pm.check(str(_gp_hit), str(_pm_hit))
            except Exception as _e:  # noqa: BLE001
                flag("yellow", "PART_MAP_STALE", f"part_map 校验异常: {_e}")
            else:
                if _pm_res.get("verdict") != "PASS":
                    _pm_codes = ", ".join(sorted({c.get("code", "?")
                                                  for c in (_pm_res.get("codes") or [])}))
                    flag("yellow", "PART_MAP_STALE",
                         f"files.part_map 与当前 GLB 不一致（{_pm_codes}）：{_pm_path}；"
                         "重导后先跑 part_map.py check 核对并升 map_rev，再重跑 deliver")
                else:
                    try:
                        _mdoc = read_json(_pm_hit)
                    except (OSError, ValueError) as _e:
                        flag("yellow", "PART_MAP_STALE", f"part_map 读盘异常: {_e}")
                        _mdoc = None
                    if _mdoc is not None:
                        # 台账 checks.part_map 是 deliver 固化读数；映射表升了 map_rev / 补了角色
                        # 却没重跑 deliver，读盘仍 PASS 但台账仍是旧覆盖率——这里报陈旧。
                        _led_pm = _checks.get("part_map") if isinstance(_checks, dict) else None
                        if isinstance(_led_pm, dict):
                            _pairs = [
                                ("map_rev", _mdoc.get("map_rev")),
                                ("total_parts", _pm_res.get("total_parts")),
                                ("mapped_parts", _pm_res.get("mapped_parts")),
                                ("total_vertices", _pm_res.get("total_vertices")),
                                ("mapped_vertices", _pm_res.get("mapped_vertices")),
                                ("coverage", _pm_res.get("coverage")),
                            ]
                            _diff = [f"{k}:{_led_pm.get(k)}→{v}" for k, v in _pairs
                                     if _led_pm.get(k) != v]
                            if _diff:
                                flag("yellow", "PART_MAP_LEDGER_STALE",
                                     "台账 checks.part_map 与当前映射表校验结果不一致（"
                                     + "，".join(_diff) + "）；重跑 deliver 固化读数")
                    # 映射表还绑 source_blend_sha256；Blender 顶点组出口已硬校验，status 同口径
                    if _mdoc is not None and _bl_hit is not None:
                        try:
                            _want_bsha = _mdoc.get("source_blend_sha256")
                            if isinstance(_want_bsha, str) and _want_bsha:
                                _cur_bsha = _pm.sha256_file(str(_bl_hit))
                                if _want_bsha.lower() != _cur_bsha:
                                    flag("yellow", "PART_BLEND_STALE",
                                         f"part_map.source_blend_sha256 与当前 blend 不一致"
                                         f"（{_want_bsha[:12]} vs {_cur_bsha[:12]}）：{_bl_path}；"
                                         "part_select_apply 会拒绝，先复核源 blend 并更新映射表")
                        except OSError as _e:
                            flag("yellow", "PART_MAP_STALE", f"part_map 源 blend 核对异常: {_e}")

    # ── S3 判定未固化（R41-F2）──
    #    S4 是绑定入口；资产已到 S4/S5 而 checks.g1gate 缺失 = 「S3 已过」只有人记得。
    #    存量件普遍缺（本机制 2026-12-04 才落地）——黄旗信息位，不是坏件。
    _stage_num = 0
    for _st in [files.get("stage")] + [b.get("stage") for b in
                                       (files.get("outfits") or {}).values()
                                       if isinstance(b, dict)]:
        _m = re.search(r"S(\d+)", str(_st or ""))
        if _m:
            _stage_num = max(_stage_num, int(_m.group(1)))
    if _stage_num >= 4 and not isinstance(_checks.get("g1gate"), dict):
        flag("yellow", "G1GATE_NOT_FROZEN",
             "已到 U2+ 但 checks.g1gate 缺失——「G1 白模出口体检已过」没有机器证据，"
             "U2 入口只能靠人记得先跑。补法：python _rigcheck\\run.py g1gate <基准件> "
             "--json reports\\g1gate\\<件名>.json，再 tools/asset/manifest.py --g1gate 该报告"
             "（存量件普遍缺，属已知历史，不是坏件）")

    # ── 贴图观感五项（fv_*）登记状态（R41-F1）──
    #    G2贴图观感.json（人工观感清单唯一落点）是人工观感清单的唯一落点
    #    （docs/204、docs/1007）；此前 deliver/status
    #    完全不读它，观感判据在 S3.5/S5/交付三处各活一次。这里只做信息位（黄旗）：
    #    有文件 → 点名未结清项；没文件且已到 U2+ → 登记缺位（零 UV 特例可忽略）。
    _g2p = None
    # 资产根枚举走单源（嵌套/平级六仓布局都认 docs/753）；d 是资产目录本身，排在最前保持原语义。
    from rigcheck_util import asset_dir_candidates as _adc, texture_verdict_path, TEXTURE_VERDICT_FILE
    for _base in (d, *(_r / d.name for _r in _adc(root))):
        _hit = texture_verdict_path(_base)
        if _hit is not None:
            _g2p = _hit
            break
    _g2_outfit = None   # 12-04：卡登记的服装，供前端默认落点对齐（1642 行 _dimensions_for 后校验）
    if _g2p is not None:
        try:
            _g2 = read_json(_g2p)
        except (OSError, ValueError):
            flag("yellow", "G2_CHECK_BAD", f"{TEXTURE_VERDICT_FILE} 解析失败——贴图观感登记表损坏")
        else:
            _g2_outfit = str(_g2.get("outfit") or "").strip() or None
            _rows = [c for c in (_g2.get("checks") or []) if isinstance(c, dict)]
            # 未结清 = status 未 pass 或 verdict 仍是「有嫌疑/不确定」。
            # 后者防手改表把 status 写成 pass、却留着 suspect 的三态（写回端点本身不会产生这种组合）。
            _open = [str(c.get("id") or "?") for c in _rows
                     if str(c.get("id") or "").startswith("fv_")
                     and (c.get("status") in ("missing", "partial")
                          or c.get("verdict") in ("suspect", "uncertain"))]
            _pass = sum(1 for c in _rows if c.get("status") == "pass")
            if _open:
                flag("yellow", "G2_FV_OPEN",
                     f"贴图观感五项未结清：{', '.join(_open)}"
                     f"（{TEXTURE_VERDICT_FILE} 共 {_pass}/{len(_rows)} 通过）——观感结论是人工出口，"
                     "交付前逐项问用户并写回对应 fv_* 项")
    elif _stage_num >= 4:
        flag("yellow", "G2_CHECK_ABSENT",
             f"已到 U2+ 但资产根无 {TEXTURE_VERDICT_FILE}——贴图观感五项（接缝/颜色/串色/糊/四视图）"
             "没有登记处（零 UV/生成端直出贴图特例可忽略；规范 docs/1007、g2-texture-first）")
    ctx.absorb(locals())   # 本段赋值过的共享字段送回 ctx

    # 跨段状态回写（拆函数前它们是同一作用域的局部变量）


def _collect_versions(ctx):
    rec, flag = ctx.rec, ctx.flag
    root, d, tool_root = ctx.root, ctx.d, ctx.tool_root
    pre_sha, adrs, invar = ctx.pre_sha, ctx.adrs, ctx.invar
    bind_root, bind_index = ctx.bind_root, ctx.bind_index
    data, files, ptr_home = ctx.data, ctx.files, ctx.ptr_home
    geo, rig, kl = ctx.geo, ctx.rig, ctx.kl
    checks = ctx.checks
    bound, upstream = ctx.bound, ctx.upstream
    _g2_outfit = ctx._g2_outfit
    aj, _mat, sm, objs, dp, ev = (ctx.aj, ctx._mat, ctx.sm, ctx.objs, ctx.dp, ctx.ev)
    # ── 绑定成品版本链（排除 .blend1 备份；标出 asset.json 指向的那个）──
    # 多服饰：顶层 绑定成品/ 归 primary_outfit；各服装层 绑定成品/ 单独归该服装，
    # referenced 按 (服装, stem) 判定，避免两套同名件串成一条链（docs/715 §四③）。
    ptr_by_outfit = {}

    def _add_ptr(block, outfit):
        for _k in ("blend", "glb"):
            _raw = (block or {}).get(_k)
            if _raw:
                ptr_by_outfit.setdefault(outfit, set()).add(Path(_raw).stem)

    # 默认交付指针（files.blend/glb/vrm）不管落在哪个服装层，都算「被引用」：
    # 它本来就是对外那一个件（S6），而 primary_outfit 常是「常服」这种层里不存在的别名
    # （丛雨：primary=常服，件实际在 和服/ 下 → 按服装名对不上，ref 会假阴）。
    default_stems = set()
    for _k in ("blend", "glb", "vrm"):
        _raw = files.get(_k)
        if isinstance(_raw, str) and _raw:
            default_stems.add(Path(_raw).stem)
    _add_ptr(files, rec.get("primary_outfit") or None)
    for _name, _block in (files.get("outfits") or {}).items():
        if isinstance(_block, dict):
            _add_ptr(_block, _name)

    rec["versions"] = []

    def _collect_versions(base: Path, outfit):
        if not base.is_dir():
            return
        stems = {}
        for p in sorted(base.iterdir()):
            if not p.is_file() or p.name.endswith(".blend1"):
                continue
            if p.suffix.lower() not in (".blend", ".glb"):
                continue
            stems.setdefault(p.stem, set()).add(p.suffix.lower())
        rel_dir = str(base.relative_to(root)).replace("\\", "/")
        for stem, exts in stems.items():
            rec["versions"].append({
                "name": stem, "stage": _stage_of(stem), "exts": sorted(exts),
                "referenced": (stem in ptr_by_outfit.get(outfit, set())
                               or stem in default_stems),
                "outfit": outfit, "dir": rel_dir,
            })

    for _dn, _dd in slots.deliver_subdirs(d):
        _collect_versions(_dd, rec.get("primary_outfit") or None)
    for _sub in sorted(d.iterdir(), key=lambda p: p.name):
        if not _sub.is_dir() or not _is_outfit_dir(_sub):
            continue
        for _dn, _bd in slots.deliver_subdirs(_sub):
            _collect_versions(_bd, _sub.name)
    rec["versions"].sort(key=lambda v: (v.get("outfit") or "", v["stage"],
                                        _vnum(v["name"]), v["name"]))
    bound = d / slots.DELIVER_CANON

    # ── 平行台账候选 + 待拍板 ADR（1005 §六 信息差，2026-12-02）──
    # 判据（一条，不开洞）：
    #   ① 资产目录（含服装层）里凡是「已固化成 JSON、带 files.glb 指针、却没被 asset.json 认作交付件」
    #      的资产级台账 = **候选指针件**；
    #   ② `docs/decisions/ADR-*.md` 里状态=待拍板、正文点名本资产任一件名/目录名者 = **本资产待决**。
    # 为什么要进机读层：`asset.json` 只有一个 `files` 槽位，装不下「两条路线都能交付、取舍等人拍板」。
    # 只读 asset.json 的消费者（status / brief / table / viewer / 按 AGENTS「认 status 的 files.glb」的 AI）
    # 于是把「已落地但没翻指针」读成「没做」——实测 `docs/1005` §二.4 就这么错了一次：
    # 莲的图集版（1 材质 / draw call 103→1，`asset_atlas_candidate.json` PASS_WITH_LIMITS，ADR-002 待拍板）
    # 与今天入库的水手服单图集 PBR 权威源在台账层零痕迹，报告却写成「单图集规矩失守」。
    # 全树扫描只认 asset.json（status_scan 全文 `d / "asset.json"` 三处），4 份待拍板 ADR 无任何工具读
    # （`grep -rn decisions _rigcheck/*.py` 只命中 docdup/docgen 的注释）。
    ref_stems = set()
    for _s in ptr_by_outfit.values():
        ref_stems |= _s
    rec["candidates"] = []
    _cand_bases = [d] + [s for s in sorted(d.iterdir()) if s.is_dir() and _is_outfit_dir(s)]
    for _base in _cand_bases:
        for cj in sorted(_base.glob("asset_*.json")):
            try:
                cdoc = read_json(cj)
            except Exception as e:
                flag("yellow", "ASSET_JSON_BAD", f"{cj.name} 解析失败: {e}")
                continue
            cfiles = cdoc.get("files") or {}
            cglb = str(cfiles.get("glb") or "").replace("\\", "/")
            if not cglb:
                continue
            stem = Path(cglb).stem
            if stem in ref_stems:
                continue  # 内容 == 主指针的另一份拷贝，不是候选
            cgeo = cdoc.get("geometry") or {}
            crig = cdoc.get("rig") or {}
            try:
                crel = str(cj.relative_to(root)).replace("\\", "/")
            except ValueError:
                crel = str(cj)
            rec["candidates"].append({
                "file": crel, "outfit": None if _base == d else _base.name,
                "status": cdoc.get("status"), "glb": cglb,
                "generated": cdoc.get("generated"),
                # 候选件自己的阶段（`manifest --stage` 之后会有；阶段是**件级**属性——
                # 莲实测：主指针件在 S4，而今天入库的 2Kpbr 权威源还在 S3.5 未开绑）
                "stage": (cdoc.get("files") or {}).get("stage"),
                "tri": cgeo.get("triangles"), "joints": crig.get("joints"),
                "materials": cgeo.get("materials"), "images": cgeo.get("images"),
            })
            flag("yellow", "POINTER_CANDIDATE",
                 f"{crel} 是已固化的候选指针件（{cdoc.get('status') or '无状态'}，{stem}.glb，"
                 f"tri={cgeo.get('triangles')} / 材质 {cgeo.get('materials')} / 图 {cgeo.get('images')}），"
                 f"但主指针仍是 {Path(str((files.get('glb') or '')).replace(chr(92), '/')).stem or '—'}："
                 "翻不翻是待拍板事项，别读成「没做」")

    rec["pending_decisions"] = []
    if adrs is None:
        adrs = load_adrs(root)
    _adr_tokens = ({v["name"] for v in rec["versions"]} | {rec["asset_id"] or ""} |
                   {d.name, d.name.split("-")[-1]} | {c["glb"].rsplit("/", 1)[-1].removesuffix(".glb")
                                                     for c in rec["candidates"]})
    _adr_tokens = {t for t in _adr_tokens if t and len(t) >= 5}
    for a in adrs:
        if not a["pending"] or not _adr_tokens:
            continue
        if not any(t in a["text"] for t in _adr_tokens):
            continue      # 全树级 ADR（如 ADR-001/006）不点名到件，不算本资产待决
        rec["pending_decisions"].append({"adr": a["adr"], "file": a["file"], "title": a["title"]})
        flag("yellow", "ADR_PENDING",
             f"{a['adr']} 状态待拍板且点名本资产（{a['title']}）：见 {a['file']}")


    # ── S5 贴图件 UV 读数覆盖（R21-F3，2026-11-30）──
    # reports/uv/ 此前只有 variant_scan 对「指针 GLB」跑的 glb_uv_peek 读数 → S5 贴图成品
    # （*_textured*/*_tex*.glb）全部没进过岛数/texel 闸门（实测 8 份读数 8 份都是 S4 指针件，
    # 台账 R21-F3）。契约：版本链里每个 S5 glb 件必须有 reports/uv/<资产>/<件名>_uv.json；
    # 缺失 → 黄标 + 补跑命令。陈旧判据只能用 mtime（uv JSON 无 sha 字段），故只进行动提示：
    # GLB 比读数新 = 重导后没重跑 glb_uv_peek。
    # 六仓分治：reports 只住工具仓，不能用资产根拼（根错位曾把 146 份读数全数成 0）。
    uv_root = reports_root(tool_root)
    uv_dir = uv_root / "uv" / d.name
    # 195：把「本资产有几份 UV 读数」记进 rec，供 viewer 的 UV 页门禁用——
    # 「指针 ≥S5」是阶段口径，但 UV 读数由 variant_scan 认 files.glb 指针跑，S4 指针件也常有读数
    # （实测 8 件有读数的资产里 5 件指针停在 S4，页面把有数据的资产全锁在门外）。
    rec["uv_reports"] = len(list(uv_dir.glob("*.json"))) if uv_dir.is_dir() else 0
    if rec["uv_reports"] == 0:
        # 静默 0 哨兵：权威根下没数，但资产根/主仓根下有 → 读数落错根或读侧挑错根。
        #  viewer 认 uv_reports===0 置灰 UV 页，此前这类错位全程无一处报错。
        stray = next((p for p in (get_roots(tool_root=tool_repo_root(root)).reports_root / "uv" / d.name,
                                  get_roots(tool_root=tool_repo_root(REPO_ROOT)).reports_root / "uv" / d.name)
                      if p != uv_dir and p.is_dir() and any(p.glob("*.json"))), None)
        if stray:
            flag("yellow", "UV_REPORTS_PATH_MISMATCH",
                 f"权威 reports/uv/{d.name}/ 无读数，但 {repo_rel(stray) or stray} 下有 "
                 f"{len(list(stray.glob('*.json')))} 份：读数落错根，viewer 的 UV 页会据此置灰")
    # 210：贴图结构读数计数（同 uv_reports 口径），供 viewer 贴图页门禁。
    # 读数由 glb_texture_peek.py --json 产出到 reports/texture/<资产>/。
    tex_dir = uv_root / "texture" / d.name
    rec["texture_reports"] = len(list(tex_dir.glob("*.json"))) if tex_dir.is_dir() else 0
    for v in rec["versions"]:
        if v["stage"] != 5 or ".glb" not in v["exts"]:
            continue
        _vdir = (root / v["dir"]) if v.get("dir") else bound
        uj = uv_dir / f"{v['name']}_uv.json"
        if not uj.is_file():
            try:
                uj_rel = str(uj.relative_to(tool_root)).replace("\\", "/")
            except ValueError:
                uj_rel = str(uj)
            _glb_rel = (v.get("dir") or f"{d.name}/绑定成品").replace("\\", "/")
            flag("yellow", "G2_UV_MISSING",
                 f"G2 贴图件 {v['name']}.glb 无 UV 读数（岛数/texel 闸门未量过该件）："
                 f"python _rigcheck\\glb_uv_peek.py \"{_glb_rel}/{v['name']}.glb\" --json \"{uj_rel}\"")
        elif (_vdir / f"{v['name']}.glb").is_file() and _mt(_vdir / f"{v['name']}.glb") > _mt(uj):
            rec["actions"].append(
                f"G2 贴图件 {v['name']}.glb 比 UV 读数新：重导后重跑 glb_uv_peek（读数可能描述旧件）")
    ctx.absorb(locals())   # 本段赋值过的共享字段送回 ctx



def _collect_inputs(ctx):
    rec, flag = ctx.rec, ctx.flag
    root, d, tool_root = ctx.root, ctx.d, ctx.tool_root
    pre_sha, adrs, invar = ctx.pre_sha, ctx.adrs, ctx.invar
    bind_root, bind_index = ctx.bind_root, ctx.bind_index
    data, files, ptr_home = ctx.data, ctx.files, ctx.ptr_home
    geo, rig, kl = ctx.geo, ctx.rig, ctx.kl
    checks = ctx.checks
    bound, upstream = ctx.bound, ctx.upstream
    _g2_outfit = ctx._g2_outfit
    aj, _mat, sm, objs, dp, ev = (ctx.aj, ctx._mat, ctx.sm, ctx.objs, ctx.dp, ctx.ev)
    # ── 输入侧：obj 输入 / 外来 glb ──
    # 不按目录名枚举（命名法还在演进），按「目录里有没有 .obj / .glb」判事实。
    # 142/E1b：白模目录**路径**也记进 rec["model_dirs"]（旧版只有 obj_count 数字，
    # 控制台 F2 变体页不知道该扫哪个目录；asset.json 侧 generation.variants 有 --gen-variant
    # 但从未用过）。路径=仓库根相对，正斜杠，与 files.*.raw 同口径。
    # 147 B4：先收件清单，目录归组复用之（旧版 _has_mesh_dirs 内部再扫一遍 = 每资产双 walk）
    # R42-F5：口径 = 逐服装层各算。一次分组遍历同时得出「合计」和「分组」，
    # 别为了分组再 `_mesh_files` 一遍（两遍遍历 = 两套读数迟早分家的起点）。
    _obj_groups = _mesh_files_by_outfit(d, ".obj")
    objs = [f for files in _obj_groups.values() for f in files]   # R18-F1：v3 多层件清单（目录≠件，丛雨智能网格/一目录四变体）
    _mdirs = _has_mesh_dirs(d, ".obj", files=objs)
    rec["obj_count"] = len(objs)
    # 逐服装层计数：`name=None` = 不住在任何服装层里的顶层输入件（诊断上要能分辨，
    # 否则「合计 19」看不出是 4 套各 4 件还是 1 套 19 件——R42-F5 的原始病灶）。
    rec["obj_by_outfit"] = [{"name": k, "obj_count": len(v)}
                            for k, v in _obj_groups.items() if v]
    # R27（docs/704）：GLB 输入件也要有清单。此前 model_dirs 只扫 .obj，纯 GLB 生成源
    # （Tripo 智能网格）只有一个 upstream_glb 计数、变体页无法登记。同目录同 stem 已有
    # OBJ 的 GLB 不重复登记（OBJ 是白模交换腿规范件，避免同一版算两次）。
    _obj_keys = {(str(p.parent.resolve()), p.stem.lower()) for p in objs}
    glbs = [p for p in _mesh_files(d, ".glb")
            if (str(p.parent.resolve()), p.stem.lower()) not in _obj_keys]
    _gdirs = _has_mesh_dirs(d, ".glb", files=glbs)
    _mdir_map = {str(md.relative_to(root)).replace("\\", "/"): md for md in _mdirs}
    for gd in _gdirs:
        _mdir_map.setdefault(str(gd.relative_to(root)).replace("\\", "/"), gd)
    rec["model_dirs"] = sorted(
        [{"dir": key,
          # R20-F2：objs 从已全树收集的 `objs` 里按 md 过滤——旧口径 `_mesh_files(md, ".obj")`
          # 把 md（生成源根）当资产根扫，LEGACY 分支只扫一层，漏掉 智能网格/ 子层
          # （实测 4 资产蕾娜/所长/莲/静羽 obj_count=1 但 model_dirs.objs=[]）。
          "objs": sorted(str(p.relative_to(md)).replace("\\", "/")
                         for p in objs if p.is_relative_to(md)),
          "glbs": sorted(str(p.relative_to(md)).replace("\\", "/")
                         for p in glbs if p.is_relative_to(md))}
         for key, md in _mdir_map.items()],
        key=lambda e: e["dir"])
    upstream = _mesh_files(d, ".glb")
    rec["upstream_glb"] = len(upstream)
    # 空生成源目录 = 生成件未进门/丢失（v3 双轨认名，148）。
    # 注意：新脚手架占位 `生成源（待定）/` 也是空的——但它同时无 asset.json 无绑定成品，
    # 会报红旗。这是**预期信号**（生成件确实还没进门），与旧名行为一致，非误报。
    # R19-F6：判据改用 is_model_dir_name（旧 `"模型" in name` 子串判太宽：
    # 半角括号临时目录、`obj再贴图模型失败案例（…）`、`腾讯混元模型（…）` 这类
    # run/layout 不认的目录，空判却认——test_layout_names.py 实测 4 处漂移全在这条）。
    empty_dirs = [p for p in d.iterdir()
                  if p.is_dir() and not p.name.startswith((".", "_"))
                  and p.name not in slots.DELIVER
                  and is_model_dir_name(p.name)
                  and not any(p.iterdir())]
    if empty_dirs and not objs and data is None and not bound.is_dir():
        flag("red", "INPUT_MISSING",
             f"{empty_dirs[0].name}/ 为空且无 asset.json、无绑定成品：生成件丢失，找回或重新生成")
    if data is None and upstream and not bound.is_dir():
        if not _mat:
            flag("yellow", "NOT_DELIVERED",
                 f"有外来 GLB（{upstream[0].parent.name}/ 等 {len(upstream)} 个）但无 asset.json：未过闸门")
        # A7（docs/1006 §四）：已标素材 → 不再黄旗。素材件不走 S1 起的验收，
        # 但状态要在 status 里可读（rec["material"] 透出，docgen 状态列显示「素材」）。
        # 素材行动行只由下面「行动清单」段生成一次——此前两处各 append 同一行，
        # 无绑定成品 + 标素材的件（所长）在 status 里重复出现（docs/725 R33-F1）。

    rec["has_work"] = (d / ".work").is_dir()
    rec["views"] = sorted(x.name for x in d.iterdir()
                          if x.is_dir() and x.name.endswith("三视图"))

    # ── 说明.md 阶段指针 ──
    # 日记搬家（2026-12-04，Option A）：说明.md 按阶段拆两本——资源区留 S0–S3.5（生成侧），
    # 成品区留 S4–S6（绑定侧），与权威账本同树。**阶段指针的权威人读入口 = 权威账本旁边那本**
    # （files.stage 也在同一本账里，两边必须同树比，否则生成侧日记的 S3.5 会跟成品侧台账 S5
    # 假冲突）。账本在资产根（老布局/未搬家）时行为一字不变。
    rec["pointer"] = rec["pointer_src"] = rec["next_step"] = None
    rec["dir_path"] = repo_rel(d) or str(d)
    sm = d / "说明.md"
    if aj.parent != d and bind_root is not None:
        sm = bind_root / d.name / "说明.md"
    rec["diary"] = repo_rel(sm) or str(sm)   # 权威人读入口落在哪本（brief/报告都按它显示）
    rec["ledger"] = repo_rel(aj) or str(aj)  # 权威账本落点（brief 读 known_limits 不再二次解析）
    if sm.exists():
        try:
            text = sm.read_text(encoding="utf-8")
        except Exception:
            text = ""
        stage, src = _parse_pointer(text)
        rec["next_step"] = _next_step_from_lines(text.splitlines()) or None
        if stage is None:
            flag("yellow", "POINTER_MISSING",
                 "说明.md 无 S0-S6 阶段指针（AGENTS 要求写当前 S 几 + 下一步入口）")
        else:
            rec["pointer"], rec["pointer_src"] = stage, src
    else:
        _where = "" if sm.parent == d else f"（权威账本在 {repo_rel(sm.parent) or sm.parent}，日记须与账本同树）"
        flag("yellow", "NO_SHUOMING", f"缺 说明.md{_where}（目录约定）")
    ctx.absorb(locals())   # 本段赋值过的共享字段送回 ctx

    # 跨段状态回写（拆函数前它们是同一作用域的局部变量）


def _collect_stages(ctx):
    rec, flag = ctx.rec, ctx.flag
    root, d, tool_root = ctx.root, ctx.d, ctx.tool_root
    pre_sha, adrs, invar = ctx.pre_sha, ctx.adrs, ctx.invar
    bind_root, bind_index = ctx.bind_root, ctx.bind_index
    data, files, ptr_home = ctx.data, ctx.files, ctx.ptr_home
    geo, rig, kl = ctx.geo, ctx.rig, ctx.kl
    checks = ctx.checks
    bound, upstream = ctx.bound, ctx.upstream
    _g2_outfit = ctx._g2_outfit
    aj, _mat, sm, objs, dp, ev = (ctx.aj, ctx._mat, ctx.sm, ctx.objs, ctx.dp, ctx.ev)
    # ── 生成侧 G-阶段（ADR-007）：机读真源 = 台账 files.stage_gen（G0–G4）；
    # 未写时从资源区日记（账本在资产目录的老布局=本目录说明.md）的 G 指针兜底读。
    # _stage_of 文件名启发式**不再参与**生成侧判定——白模/贴图/焊死的中间态不是绑定阶段能表达的。
    rec["stage_gen"] = files.get("stage_gen")
    if rec["stage_gen"] is None and (data is None or "files" in (data or {})):
        gen_diary = d / "说明.md"
        if gen_diary.exists():
            try:
                gtext = gen_diary.read_text(encoding="utf-8")
            except Exception:
                gtext = ""
            gm = (re.search(r"当前\s*G\s*([0-4])(?:\s*完)?", gtext)
                  or re.search(r"生成侧[阶段：:]?\s*G\s*([0-4])", gtext))
            if gm:
                rec["stage_gen"] = f"G{gm.group(1)}"

    # ── 阶段台账（files.stage / files.outfits.<服装>.stage）vs 说明.md 手写指针 ──
    # 判据（docs/1005 §七之二 拍板）：**阶段指针的机读真源在台账、按服装层**；说明.md 那段是人读入口。
    # 两种不一致都要说出口：① 台账已写而手写不同 → 冲突；② 台账整段没写 → 阶段仍只在散文里（缺槽位）。
    rec["stage_ledger"] = files.get("stage")
    if rec["stage_ledger"] and rec.get("pointer") is not None:
        hand = f"S{rec['pointer']}"
        led = str(rec["stage_ledger"])
        # `_parse_pointer` 的模板（`当前 S<N> 完`）只吃整数阶段，半阶段（S3.5）在 说明.md 里
        # 根本写不出来——那种情况下两边不等是**手写侧的表达力缺口**，不该判成台账过期。
        if "." in led.replace("S", "").replace("s", ""):
            rec["actions"].append(
                f"台账 files.stage={led} 带半步，说明.md 的「当前 S 几」模板只能写整数——"
                f"该资产的阶段粒度需要写进 017 术语表或改 说明.md 措辞")
        elif led.upper().replace("S", "") != hand.replace("S", ""):
            flag("yellow", "STAGE_LEDGER_CONFLICT",
                 f"说明.md（{repo_rel(sm) or sm.name}）阶段指针→{hand}，台账 files.stage={led}："
                 "两者必有一处过期——以实物为准改一边"
                 f"（改台账：python _rigcheck\\tools/asset/manifest.py --asset {d.name} --out {repo_rel(aj) or (d.name + '/asset.json')} --stage {rec['pointer']}）")
    elif data is not None and not rec["stage_ledger"]:
        flag("yellow", "STAGE_LEDGER_MISSING",
             "asset.json 没有 files.stage（阶段指针还只在 说明.md 散文里）："
             f"python _rigcheck\\tools/asset/manifest.py --asset {d.name} --out {repo_rel(aj) or (d.name + '/asset.json')} --stage S{rec.get('pointer') if rec.get('pointer') is not None else '<S 几>'}")
    _no_stage = [k for k, v in sorted((rec["outfit_stages"] or {}).items()) if not v]
    if _no_stage:
        flag("yellow", "STAGE_LEDGER_MISSING",
             f"服装层已建块却没写阶段：{', '.join(_no_stage)}——"
             "多套服装的阶段互不相干，顶层指针代表不了它们（莲实测顶部 S4、水手服段 S3.5）："
             f"python _rigcheck\\tools/asset/manifest.py --asset {d.name} --out {repo_rel(aj) or (d.name + '/asset.json')} --outfit <服装> --stage S<几>")

    # ── 证据阶段（asset.json 探针读数 + 版本链，独立于手写指针）──
    checks = (data or {}).get("checks") or {}
    ev = set()
    if checks.get("deform_probe"):
        ev.add(2)
        # R12-F4：gate 阈值随探针读数一起带出——控制台/读者拿 worst_mm 对 gate_mm 判量级，
        # 不用回 AGENTS.md 翻「身高×0.9%」。viewer 显示用，不算指标（真源仍是探针）。
        dp = checks["deform_probe"]
        rec["gate_mm"] = dp.get("gate_mm")
        rec["height_m"] = dp.get("height_m")
    if ((checks.get("anim_probe") or {}).get("frames_sampled") or 0) > 0:
        ev.add(4)
    if rig.get("animations"):  # 可能是 int 也可能是动作名列表，只问真值
        ev.add(4)
    if (geo.get("images") or 0) > 0:
        ev.add(5)
    vstage = max([v["stage"] for v in rec["versions"]] or [0])
    if vstage:
        ev.add(vstage)
    rec["evidence"] = sorted(ev)
    ctx.absorb(locals())   # 本段赋值过的共享字段送回 ctx

    # 跨段状态回写（拆函数前它们是同一作用域的局部变量）


def _collect_card(ctx):
    rec, flag = ctx.rec, ctx.flag
    root, d, tool_root = ctx.root, ctx.d, ctx.tool_root
    pre_sha, adrs, invar = ctx.pre_sha, ctx.adrs, ctx.invar
    bind_root, bind_index = ctx.bind_root, ctx.bind_index
    data, files, ptr_home = ctx.data, ctx.files, ctx.ptr_home
    geo, rig, kl = ctx.geo, ctx.rig, ctx.kl
    checks = ctx.checks
    bound, upstream = ctx.bound, ctx.upstream
    _g2_outfit = ctx._g2_outfit
    aj, _mat, sm, objs, dp, ev = (ctx.aj, ctx._mat, ctx.sm, ctx.objs, ctx.dp, ctx.ev)
    # ── 台账卡摘要（R13-F6 单一真源）──
    # 这些字段原先由 viewer_serve 读 asset.json 现场注入，等于 status_scan→viewer→app.js
    # 三层隐式契约（改一处页面静默出 undefined）。挪到这里后 status.json 即权威，
    # viewer 只管界面专属件（立绘启发式 art / shots 目录名）。数值仍只来自探针产物。
    rec["known_limits"] = kl if isinstance(kl, list) else []
    # 可选姿态证据摘要：只在 asset.json 显式登记 pose_evidence 时透传，旧件不新增字段。
    if isinstance(data, dict) and isinstance(data.get("pose_evidence"), dict):
        rec["pose_evidence"] = data["pose_evidence"]
    if isinstance(data, dict) and isinstance(data.get("pose_evidences"), dict):
        rec["pose_evidences"] = {str(k): v for k, v in data["pose_evidences"].items()
                                 if isinstance(v, dict)}
    dp = checks.get("deform_probe") or {}
    if dp:
        worst = dp.get("worst") or []
        # 180：`over` 原先是 worst[:5] 的 gt_edge 之和——manifest 把 worst 截到 5 条，
        # 于是「超线边」成了子集和（8 件实测低报 3.6~16 倍：独角兽 1,545 vs 真值 6,247，
        # 祭 6,625 vs 105,733）。真值走 manifest 新固化的 over_total（探针 all_poses 全量）。
        # 存量 asset.json 没这个字段时 over=None，由界面显式降级成「最坏 N 姿态合计」。
        rec["deform_summary"] = {
            "poses_run": dp.get("poses_run"),
            # 新口径优先（p99>gate 或 max>2×gate）；老件回落 failed_poses（任一边超线）。
            "failed_poses": probe_failed_poses(dp),
            # probe_deform 的 failed_poses = 「gt_edge>0 的姿态数」= 超线姿态数（不是跑失败），
            # 名字本身是坑；台账另带一个自说明的键名，界面按它显示「超线姿态 N/M」。
            "over_line_poses": dp.get("failed_poses"),
            "over": dp.get("over_total"),
            "over_worst5": sum((w.get("gt_edge") or 0) for w in worst),
            "over_src": "over_total" if dp.get("over_total") is not None else "worst5",
            # 峰值走 peak_*（all_poses 按 max_mm 取最大）；存量件没补时退回 worst[0]，
            # 并标 peak_src——worst 是按超线边数排序截断的，worst[0].max_mm 不是全量峰值
            # （2026-12-01 实测 8 件有 7 件低报，芳乃 64.87 显示 vs 139.31 真值）。
            "worst_bone": (worst[0].get("bone") if worst else None),
            "worst_mm": (worst[0].get("max_mm") if worst else None),
            "peak_mm": dp.get("peak_mm"),
            "peak_bone": dp.get("peak_bone"),
            "peak_axis": dp.get("peak_axis"),
            "peak_deg": dp.get("peak_deg"),
            "peak_src": "peak" if dp.get("peak_mm") is not None else "worst0",
            # R38-F6：这份数是「工程里量的」还是「交付件里量的」必须随摘要带出——界面/读表
            # 的人拿 over_total 对 gate_mm 判量级时，得知道两边可能差 2 倍（莲实测）。
            "measured_from": dp.get("measured_from"),
            "readout_caveat": dp.get("readout_caveat"),
            "non_exported_modifiers": sorted({x.get("type") for x in
                                              (dp.get("non_exported_modifiers") or [])
                                              if isinstance(x, dict)}),
        }
        if dp.get("verdict_failed_poses") is not None:
            rec["deform_summary"].update({
                "failed_poses_any": dp.get("failed_poses"),
                "verdict_caliber": probe_caliber(dp),
                "failed_poses_p99": dp.get("failed_poses_p99"),
                "failed_poses_spike": dp.get("failed_poses_spike"),
                "over_by_obj": dp.get("over_by_obj"),
            })
        # R38-F6：AGENTS 硬规矩是「交付数字只认 GLB」，但固化通道原先不记出处 →
        # .blend 侧读数可以一路绿灯进 asset.json。三条判读：
        #   ① 明确标了「偏乐观」（.blend + 有非导出修改器）→ 红：这份数不能用；
        #   ② 有非导出修改器但没标（老固化器写的）→ 红：同样的病，只是没留痕；
        #   ③ 看不出出处 → 黄：可能一直是 .blend 侧，重跑 deliver 即可补。
        _neb = sorted({x.get("type") for x in (dp.get("non_exported_modifiers") or [])
                       if isinstance(x, dict)})
        if dp.get("readout_caveat") == "blend_side_optimistic" or (
                _neb and dp.get("measured_from") != "glb"):
            flag("red", "DEFORM_BLEND_SIDE_OPTIMISTIC",
                 f"形变读数是 .blend 侧量的，且工程里有 {len(_neb)} 类修改器 glTF 不导出"
                 f"（{', '.join(_neb)}）→ 引擎里没有这些形变，over_total/peak_mm 偏乐观，"
                 f"不能当交付数。补法：重跑 deliver（形变步见非骨架修改器即自动切 GLB 侧）")
        elif not dp.get("measured_from"):
            flag("yellow", "DEFORM_SOURCE_UNRECORDED",
                 "形变段没记读数出处（measured_from）：分不清 over_total/peak_mm 量的是 .blend "
                 "工程还是交付 GLB——修改器栈不导出、每顶点>4 骨被裁剪归一，两边实测可差 2 倍"
                 "（AGENTS 硬规矩「交付数字只认 GLB」）。补法：重跑 deliver，固化后带 measured_from=glb")
        if dp.get("peak_mm") is None:
            flag("yellow", "PEAK_NO_TOTAL",
                 f"形变段没固化 peak_mm：台账「形变最坏」显示的是 worst[0]（按超线边排序的首条），"
                 f"不是全量峰值（8 件实测 7 件低报 1.1~2.2 倍，见 docs/181 同族）。补法："
                 f"python _rigcheck\\tools/asset/manifest.py --backfill-over --probe <同轮 probe_deform 报告> "
                 f"--out {d.name}\\asset.json")
        # 181：台账只能给「最坏 N 姿态子集和」的件要能被点名出来——否则 over 这个字段
        # 在 status.json 里是 None，界面降级，却没人知道该去补哪一件、用哪份报告补。
        if dp.get("over_total") is None:
            flag("yellow", "OVER_NO_TOTAL",
                 f"形变段没固化 over_total：台账「超线边」只能显示最坏 {len(worst)} 姿态之和"
                 f"（8 件实测低报 3.6~16 倍，见 docs/181）。补法："
                 f"python _rigcheck\\tools/asset/manifest.py --backfill-over --probe <同轮 probe_deform 报告> "
                 f"--out {d.name}\\asset.json（认报告要按 worst 指纹，别按文件名）")
    apb = (checks.get("anim_probe") or {}).get("by_action") or {}
    if apb:
        # 180：frames 是「采样到的帧数」（deliver --step 默认 4），不是动作总帧；
        # 新键 frames_sampled 同名带出，edges_over_gate 是 anim_probe 早就算好的逐边跨帧真值。
        rec["anim_summary"] = {k: {"max_mm": v.get("max_mm"),
                                   "frames": v.get("frames"),
                                   "frames_sampled": v.get("frames_sampled", v.get("frames")),
                                   "edges_over_gate": v.get("edges_over_gate"),
                                   "worst_frame": v.get("worst_frame")}
                               for k, v in apb.items()}
    rec["reasons"] = (data or {}).get("reasons") or \
        ((checks.get("anim_probe") or {}).get("reasons")) or []
    if not rec["versions"]:
        rec["versions"] = [{"name": v.get("name"), "stage": v.get("stage"),
                            "exts": v.get("exts") or [], "referenced": v.get("referenced")}
                           for v in (data or {}).get("versions") or []][:8]
    ctx.absorb(locals())   # 本段赋值过的共享字段送回 ctx



def _collect_reports(ctx):
    rec, flag = ctx.rec, ctx.flag
    root, d, tool_root = ctx.root, ctx.d, ctx.tool_root
    pre_sha, adrs, invar = ctx.pre_sha, ctx.adrs, ctx.invar
    bind_root, bind_index = ctx.bind_root, ctx.bind_index
    data, files, ptr_home = ctx.data, ctx.files, ctx.ptr_home
    geo, rig, kl = ctx.geo, ctx.rig, ctx.kl
    checks = ctx.checks
    bound, upstream = ctx.bound, ctx.upstream
    _g2_outfit = ctx._g2_outfit
    aj, _mat, sm, objs, dp, ev = (ctx.aj, ctx._mat, ctx.sm, ctx.objs, ctx.dp, ctx.ev)
    # ── 资产级报告项（R24，docs/703）：三条都不进闸门/不改 status，只把「已固化/已存在」的
    # 读数搬进 status.json 供控制台透出——形变页概览的「骨位体检」「接缝错位」「结构闸门明细」
    # 三块判读，数据源单一真源在这里（旧契约是 viewer_serve 读 asset.json 现场注入，三层隐式契约）。
    # ① 骨位体检（R24-F1）：manifest 已固化的 J2 手骨悬空（bone_axis_outside，8 件命中但页面 0 接线）。
    rec["bone_axis"] = dp.get("bone_axis_outside") or []
    # ② 结构闸门明细（R24-F3）：glb_gate findings 原来只进 asset.json、控制台只见三态字母；
    # 只摘 verdict+code+msg，不搬全量 findings 原文（status.json 保持摘要口径）。
    # 绑定产物被删走后，asset.json 里的旧 checks 仍会留一份「当日 PASS/WARN」；
    # GLB 不在就不透出闸门明细，免得控制台拿已不存在的件当现状（2026-12-14 重绑前清场）。
    gg = checks.get("glb_gate") or {}
    if not (((rec.get("files") or {}).get("glb") or {}).get("exists")):
        gg = {}
    rec["glb_gate_brief"] = ({"verdict": gg.get("verdict"),
                              "findings": [{"level": f.get("level"), "code": f.get("code"),
                                            "msg": (f.get("msg") or "")[:200]}
                                           for f in (gg.get("findings") or [])]}
                             if gg else None)
    # ③ 接缝错位（R24-F2）：seam_slip 的汇总口径（p95/in_mm/in_over）没进 defect_export schema，
    # 形变页对「边长增量看不见、错开 mm 的那种坏」零读数。归属**只认 source 字段的资产目录段**
    # （AGENTS：不猜文件名——reports 里 ch_<id> 与 <id> 两套命名并存），source 段与资产目录
    # 对不上时不认领；多份读数按 mtime 取最新，并留全清单供界面标「非指针件」。
    seam_files = []
    seam_bad = []   # 解析失败的接缝读数（文件名, 原因）——静默 continue 会让「有读数但读坏了」显示成「没读数」
    try:
        rep_dir = reports_root(tool_root)
        for f in sorted(rep_dir.glob("*_seam*.json")):
            try:
                sd = read_json(f)
            except Exception as e:  # noqa: BLE001
                seam_bad.append((f.name, f"{type(e).__name__}: {e}"))
                continue
            src = str(sd.get("source") or "")
            parts = src.replace("\\", "/").split("/")
            # 老读数的 source 是绝对路径（<盘符>/…/assets-3d-model/<资产目录>/…）→ 认 root.name 的下一段；
            # 新写法是仓内相对（rigcheck_util.repo_rel）→ 首段即资产目录。两种都认不出就跳过，
            # 绝不按文件名猜归属（AGENTS：路径只认事实，别靠命名法）。
            asset_seg = None
            for i, seg in enumerate(parts):
                if seg == root.name and i + 1 < len(parts):
                    asset_seg = parts[i + 1]
                    break
            if asset_seg is None and parts and (root / parts[0]).is_dir():
                # 新写法的 source 是仓库相对路径（rigcheck_util.repo_rel）：没有 root.name 段，
                # 首段就是资产目录。只认绝对写法会让切换后的读数全体失去归属。
                asset_seg = parts[0]
            if asset_seg != d.name:
                continue
            # source 指的不是当前交付指针 GLB（asset.json files.glb）→ 旧线读数，界面要显形。
            glb_ptr = (files.get("glb") or "").split("/")[-1]
            seam_files.append({
                "file": f.name,
                "source": src,
                "source_basename": parts[-1] if parts else None,
                "pointer_match": bool(glb_ptr and parts and parts[-1] == glb_ptr),
                "generated": sd.get("generated"),
                "mtime": _mt(f).isoformat(timespec="seconds") if f.is_file() else None,
                "deg": sd.get("deg"),
                "gate_mm": sd.get("gate_mm"),
                "tol_mm": sd.get("tol_mm"),
                "over_gate": sd.get("over_gate"),
                "poses": sd.get("poses"),
                "worst": sd.get("worst") or [],
            })
    except Exception as e:  # noqa: BLE001
        # 扫 reports 根都失败（权限/路径错）也要说出来：空列表 = 「本资产没有接缝读数」
        seam_bad.append(("<reports 根>", f"{type(e).__name__}: {e}"))
        seam_files = []
    if seam_bad:
        flag("yellow", "SEAM_JSON_BAD",
             f"接缝读数解析失败 {len(seam_bad)} 份（{seam_bad[0][0]}: {seam_bad[0][1]}）"
             "——按「没读数」处理会看不见 ③ 接缝错位，修好或删掉重导")
    # 选主读数：指针匹配优先（source == asset.json files.glb 的那份），同组内再按 mtime 取最新——
    # 旧线 seam_slip（ch_ 前缀，source 指 *.blend）mtime 可能比指针件新（后补跑），按 mtime 单排会
    # 让「旧线读数」冒充「当前指针读数」（实测莲：ch_lian 68.74mm 盖过 lian 指针 272.08mm）。
    # 稳定排序两步：先 mtime 降序，再按「非指针」分组（True 在前），组内顺序保持 mtime 最新在前。
    seam_files.sort(key=lambda e: e.get("mtime") or "", reverse=True)
    seam_files.sort(key=lambda e: not e["pointer_match"])
    rec["seam_slip"] = seam_files[0] if seam_files else None
    rec["seam_slip_all"] = [e["file"] for e in seam_files[1:]] or None

    # ── 指针/交付失配（2026-11-29）：说明.md 声称 S{p} 完，但交付指针停在 S{r} 件上。
    # 链里没有 ≥S{p} 的件、且证据集也没有 → 黄旗（说明指针超前于交付事实）；
    # 链里没有但证据集有 → 行动提示（R21-F1：_stage_of 命名启发式盲区，S5 成品叫 *_rigged_vN
    # 时链漏抓——茉子实测；谎报「没有 S5 件」会把读者引去重做已有件，对照测试
    # test_stage_strategies.py：ev 兜底 13/13 vs 纯名字链 10/13）；
    # 链里有比指针件更高的件 → 行动提示「翻指针」，不报黄（可能是有意的定调挂起）。
    if data and rec["pointer"] is not None and rec["versions"]:
        ref_stage = max((v["stage"] for v in rec["versions"] if v["referenced"]), default=0)
        above = [v for v in rec["versions"] if v["stage"] >= rec["pointer"]]
        if ref_stage and ref_stage < rec["pointer"] and not above:
            if rec["pointer"] in ev:
                rec["actions"].append(
                    f"证据集含 S{rec['pointer']}（贴图/探针读数）但版本链无 ≥S{rec['pointer']} 件："
                    f"S{rec['pointer']} 成品命名可能不含 tex（如 *_rigged_vN）——"
                    f"翻 asset.json 指针到该件，或改名后重跑 status")
            else:
                flag("yellow", "POINTER_MISMATCH",
                     f"说明.md 声称 S{rec['pointer']} 完，但交付指针在 S{ref_stage} 件上且"
                     f"版本链没有 ≥S{rec['pointer']} 的件：推进说明指针，或出 S{rec['pointer']} 件后翻 asset.json 指针")
        else:
            # R12-F3：两个「指针」同名异义——说明.md 指针 vs asset.json 交付指针。
            # 文案必须用全名区分，否则「S5 完」+「当前指针 S4」在读者眼里是自相矛盾。
            # R21-F10：above 按 ≥ pointer 会把指针件自己算进「高于交付指针」（莲/碧蓝独角兽
            # ptr=ref_stage=4 仍收翻指针行动 = 纯噪音）；行动清单只看严格更高的件，取最高。
            higher = [v for v in rec["versions"] if v["stage"] > ref_stage]
            if higher:
                top = higher[-1]   # versions 已按 (stage, vnum) 升序
                rec["actions"].append(
                    f"版本链有 S{top['stage']} 件 {top['name']} 高于交付指针"
                    f"（asset.json 交付指针在 S{ref_stage or '?'} 件；说明.md 声称 S{rec['pointer']}）："
                    f"若 S{top['stage']} 已完，翻 asset.json 指针到该件")
    ctx.absorb(locals())   # 本段赋值过的共享字段送回 ctx



def _collect_actions(ctx):
    rec, flag = ctx.rec, ctx.flag
    root, d, tool_root = ctx.root, ctx.d, ctx.tool_root
    pre_sha, adrs, invar = ctx.pre_sha, ctx.adrs, ctx.invar
    bind_root, bind_index = ctx.bind_root, ctx.bind_index
    data, files, ptr_home = ctx.data, ctx.files, ctx.ptr_home
    geo, rig, kl = ctx.geo, ctx.rig, ctx.kl
    checks = ctx.checks
    bound, upstream = ctx.bound, ctx.upstream
    _g2_outfit = ctx._g2_outfit
    aj, _mat, sm, objs, dp, ev = (ctx.aj, ctx._mat, ctx.sm, ctx.objs, ctx.dp, ctx.ev)
    # ── 行动清单（「想重新生成什么」就出自这里）──
    # 素材行动行唯一出口在本段；943 段只留 NOT_DELIVERED 黄旗（docs/725 R33-F1）。
    if data is None:
        if upstream:
            if _mat:
                rec["actions"].append(
                    "生成件已标素材（素材.json），不走验收——出库前需删掉该标记重新过闸")
            else:
                rec["actions"].append(
                    "外来件未过闸门：G0/G1 起验收（G1 白模出口体检：obj_peek / glb_gate），"
                    f"或标为素材：python _rigcheck\\run.py material --asset {d.name}")
        elif objs:
            rec["actions"].append("生成件已入库未绑定：G1 白模出口体检 → 绑定 U1（docs/017 §一）")
        elif rec["views"]:
            # 有「*模型*」目录（哪怕里面是空的、或只剩预览图）说明生成件曾经存在 → 输入丢失；
            # 连模型目录都没有才是「从没生成过」。
            # 旧版这里读 `obj_dir`——全文件未定义，该分支一触发就 NameError，被 scan_tree 的
            # `except Exception` 吞成一条 SCAN_ERROR 假黄旗，所以这条判断从未真正执行过
            # （2026-11-29 修）。这也是它一直没被测到的原因，回归用例见 test_regression.py。
            model_dirs_present = [p for p in d.iterdir()
                                  if p.is_dir() and not p.name.startswith((".", "_"))
                                  and p.name not in slots.DELIVER and "模型" in p.name]
            if model_dirs_present:
                rec["actions"].append("输入丢失：找回 obj原始模型 里的生成件，或重走 S0 "
                                      "（参考图合规 → Tripo 重生成带 UV/贴图的权威源，AGENTS 生成侧入口）")
            else:
                rec["actions"].append("S0 待生成：参考图合规 → Tripo 重生成带 UV/贴图的权威源（AGENTS 生成侧入口）")
    else:
        # 判定只在 _scan_file_block 做，行动清单消费判词，不跨服装重算。
        delivery_flags = {f["code"] for f in rec["flags"]}
        if "DELIVERABLE_MISSING" in delivery_flags:
            rec["actions"].append("交付成品丢失：找回原文件，或回 S2 重出（deliver --poses + --note）")
        if "GLB_REBUILDABLE" in delivery_flags:
            rec["actions"].append("有同块工程源的 glb 可重建："
                                  "重跑 deliver --poses（完整验收，固化指针 sha）；"
                                  "仅预览可 glb-export 快导")

    # ── 渲染落点单一事实源（docs/158）：前端只读此清单，不再各页硬编码路径 ──
    rec["renders"] = _renders_for(root, d, data, tool_root)
    # ── 资产两级归属维度（docs/159）：服装 refs.outfits / 生成源目录名，只读派生 ──
    rec["outfits"], rec["generations"] = _dimensions_for(d, data, rec)
    # 12-04：S3.5 卡登记的服装带出给前端做默认落点（卡是观感归属权威；默认落错服装会让卡永远空）。
    # 只在它是本资产合法服装时采信——手写 JSON 的死值不能污染前端选择器（同 primary_outfit 死值教训）。
    if _g2_outfit and any(o.get("name") == _g2_outfit for o in rec["outfits"]):
        rec["g2_outfit"] = _g2_outfit

    # ── R33-F3 五态细分（2026-12-02 拍板落地）：显示层派生，不改 asset.json 的 status ──
    # PASS_WITH_LIMITS 语义过载（中间件结构完整 ≠ 可投入游戏）：按 files 块派生 status_class。
    # 判据顺序固定：BLOCKED/NOT_EVALUATED 先行，再看 VRM/贴图档，最后落 VALIDATED_WITH_LIMITS。
    # 语义与判据全文见 docs/737 §三；台账 R33-F3 销项引用本段。
    rec["status_class"] = _status_class(rec, data)
    # ── 首屏判定（2026-12-05）：PASS 不单独出现，形变超线必须进标签 ──────────
    # 交付 status 只有 PASS / PASS_WITH_LIMITS，8/8 交付件都是后者而形变实测 32%~76%
    # 姿态超线——`PASS` 前缀把「缺陷已登记」读成「通过」（docs/1005 §一）。
    # 这里只派生显示用字段，不改 asset.json 的 status（冻结事实不动）。
    rec["deform"] = _deform_summary(data)
    rec["split"] = _split_summary(d, data)
    rec["verdict"] = _verdict(rec, data)
    ctx.absorb(locals())   # 本段赋值过的共享字段送回 ctx


def scan_asset(root: Path, d: Path, pre_sha: dict | None = None,
               adrs: list | None = None, invar: bool = False,
               bind_root: Path | None = None, bind_index: dict | None = None,
               tool_root: Path | None = None) -> dict:
    """`root` = 资产根（账本/指针/说明）；`tool_root` = 工具仓根（reports/docs）。

    六仓分治前两者恒等，故旧代码全程用 `root`；分治后资产目录住 rigcheck-assets/
    rigcheck-dist，而 reports 只住主仓的 `_rigcheck/`。混用会把 UV/贴图读数全数成 0。
    """
    rec = {"dir": d.name, "flags": [], "actions": [], "out_of_layer": 0}
    pre_sha = pre_sha or {}
    tool_root = effective_tool_root(root, tool_root)   # 显式 > 单仓探测 > REPO_ROOT（单源在 util）
    ctx = _ScanCtx(rec=rec, root=root, d=d, tool_root=tool_root,
                  pre_sha=pre_sha, adrs=adrs, invar=invar,
                  bind_root=bind_root, bind_index=bind_index)
    _collect_ledger(ctx)
    _collect_freshness(ctx)
    _collect_judgement(ctx)
    _collect_versions(ctx)
    _collect_inputs(ctx)
    _collect_stages(ctx)
    _collect_card(ctx)
    _collect_reports(ctx)
    _collect_actions(ctx)
    return rec


def _status_class(rec, data):
    """R33-F3 五态派生（只读，不写回 asset.json；docs/737 §三）。

    判据（区分信号 = files.vrm 在盘，即 VRM 引擎通道已走通）：
    - NOT_EVALUATED：没 asset.json 或没 status（未走验收）
    - QUALITY_BLOCKED：status=BLOCKED（闸门/绑定硬伤）
    - ENGINE_READY：PASS_WITH_LIMITS + files.vrm 在盘——VRM 引擎通道就绪（莲样板，
      docs/733 无头 E1-E7 + docs/737 浏览器实渲坐实）；GLB 侧另有已知限制，但状态标签
      取引擎通道这一区分维度
    - VALIDATED_WITH_LIMITS：PASS_WITH_LIMITS + 无 vrm + 交付指针 ≥S4——标准交付带已知限制
    - RIGGED_INTERMEDIATE：PASS_WITH_LIMITS + 无 vrm + 交付指针 <S4——绑定完未贴图的中间件
    - PASS：原样透出

    `rec["pointer"]` 是说明.md 的阶段指针（人读口径）；五态只用它判「交付完没完」，
    VRM 通道用 files.vrm 在盘判——两个只读信号，不引入新状态字段。
    """
    st = rec.get("status")
    if data is None or not st:
        return "NOT_EVALUATED"
    if st == "BLOCKED":
        return "QUALITY_BLOCKED"
    if st == "PASS_WITH_LIMITS":
        files = rec.get("files") or {}
        vrm = files.get("vrm") or {}
        vrm_ready = bool(vrm.get("raw")) and vrm.get("exists") is not False
        if vrm_ready:
            return "ENGINE_READY"
        pointer = rec.get("pointer") or 0
        if pointer >= 4:
            return "VALIDATED_WITH_LIMITS"
        return "RIGGED_INTERMEDIATE"
    return st  # PASS 原样透出


def _deform_summary(data):
    """形变闸门的可读摘要（只读 asset.json 的 checks.deform_probe，docs/1005 §一）。

    没有读数返回 None——「没测」和「测了全绿」是两回事，显示层必须分得开。
    """
    if not data:
        return None
    ch = ((data.get("checks") or {}).get("deform_probe")) or {}
    poses = ch.get("poses_run") or 0
    if not poses:
        return None
    failed = probe_failed_poses(ch)
    out = {
        "poses_run": poses,
        "failed_poses": failed,
        "fail_ratio": failed / poses,
        "gate_mm": ch.get("gate_mm"),
        "peak_mm": ch.get("peak_mm"),
        "over_total": ch.get("over_total"),
        "verdict": "DEFORM_FAIL_KNOWN" if failed else "DEFORM_CLEAN",
    }
    if ch.get("verdict_failed_poses") is not None:
        out.update({"failed_poses_any": ch.get("failed_poses") or 0,
                    "caliber": probe_caliber(ch)})
    return out


def _split_summary(d, data):
    """拆件闸门摘要（docs/789）：读 checks.split，缺则读 reports/split/<资产名>.json。

    「没测」返回 None——不许把未测当可分件。
    """
    if not data:
        return None
    ch = ((data.get("checks") or {}).get("split")) or None
    if ch:
        return ch
    try:
        import json as _json
        p = reports_root() / "split" / f"{d.name}.json"
        if p.exists():
            return read_json(p)
    except Exception:
        return None
    return None


def _verdict(rec, data):
    """首屏判定：**任何分支都不返回裸 PASS**（2026-12-05 锐评口径）。

    - NOT_DELIVERED        没 asset.json（G0 参考图，别用 G1 出口体检的 PASS 冒充）
    - BLOCKED              闸门/绑定硬伤
    - S3_PASS / S3_PASS_WITH_LIMITS  指针 <S4：只过了白模闸，还没绑
    - DEFORM_FAIL_KNOWN    已交付但单骨姿态超线（缺陷已登记 ≠ 可用）
    - PASS_TIER_NA         绑定/形变绿；拆件闸按用途档位（use_tier=fixed_outfit）判
                           SPLIT_NA_TIER——交付形态不承诺拆件，不是「拆件合格」（rev4）
    - PASS                 已交付且形变读数全绿
    - PASS_NO_DEFORM       已交付但形变没测（不许当成全绿）
    - STAGE_UNKNOWN        台账没记阶段指针，交付与否都不清楚（不许借 PASS_NO_DEFORM 冒充已交付）
    """
    if data is None or not rec.get("status"):
        return "NOT_DELIVERED"
    st = rec.get("status")
    if st == "BLOCKED":
        return "BLOCKED"
    ptr = rec.get("pointer")
    if ptr is not None and ptr < 4:
        return "S3_PASS_WITH_LIMITS" if st == "PASS_WITH_LIMITS" else "S3_PASS"
    d = _deform_summary(data)
    sp = rec.get("split") or {}
    # 拆件是更上游的结构闸：单对象交付时权重/形变都是下游，先报它（docs/789/793）
    # 判据只有 split_gate 一处：SPLIT_FAIL（含旧版 MONOLITH 读数）一律拦
    if sp.get("verdict") in ("SPLIT_FAIL", "SPLIT_FAIL_REGEN", "MONOLITH"):
        return "SPLIT_BLOCKED"
    if d is not None and d["failed_poses"]:
        return "DEFORM_FAIL_KNOWN"
    if ptr is None:
        return "STAGE_UNKNOWN"
    if d is None:
        return "SPLIT_PARTIAL" if sp.get("verdict") == "PARTIAL" else "PASS_NO_DEFORM"
    if sp.get("verdict") == "PARTIAL":
        return "SPLIT_PARTIAL"
    if not sp:
        return "SPLIT_UNKNOWN"
    # rev4 用途分档：SPLIT_NA_TIER = 档位（fixed_outfit）不要求拆件形态，绑定/形变绿即可放行，
    # 但判词与 PASS 分开写——不把「本档不适用」读成「拆件合格」。
    if sp.get("verdict") == "SPLIT_NA_TIER":
        return "PASS_TIER_NA"
    return "PASS"


# ── 文档悬空指针：扫 AGENTS.md / docs/*.md / 说明.md 里的交付路径引用 ──
# 只认正斜杠 + 固定交付目录名；`~`/`*`/`…`/`..` 范围与通配写法直接不匹配（防误报）。
# .work / _rigcheck/reports 等瞬态位置故意不在名单里。
# 解析基准：AGENTS.md 按树根，docs/*.md 里 `../资产/...` 与裸 `绑定成品/...` 按任意资产目录兜底
# （docs 里的这类引用历来是资产相对路径）。
# 目录名可带来源后缀（docs/002 §11.1.1、docs/148），全角括号为该后缀的唯一分隔符。
# v3 新命名 `生成源（…）` 为主；旧格式前缀（obj原始模型/obj智能拓扑模型/glb高精度模型…）LEGACY 双轨兜底。
# R19-F6：**单一事实源**——模型目录名判定只定义这一份（is_model_dir_name），
# run.py 的 _is_model_dir 委托它（此前两处独立定义实测漂移：`-变体` 尾缀 run 认 status 不认、
# LEGACY 前缀字符类不一致。对照矩阵见 test_layout_names.py）。
MODEL_DIR_SRC = (r"(?:生成源(?:（[^）]*）)?(?:-[^\s]*)?"
                 r"|(?:(?:obj|glb|fbx)[^\s`|/]*?模型|(?:三角面|四边面)原始模型))"
                 r"(?:（[^）]*）)?")
# 定名目录（不是 MODEL_DIR_SRC 正则能表达的）也进同一词表，三判据共用。
MODEL_DIRS_EXTRA = {"模型输出", "生成基础建模"}
_MODEL_DIR_RE = re.compile(r"^" + MODEL_DIR_SRC + r"$")

def is_model_dir_name(name: str) -> bool:
    """模型目录名判定的唯一入口（run.py layout / 空目录红旗 / docs 指针正则都走这里）。"""
    return name in MODEL_DIRS_EXTRA or bool(_MODEL_DIR_RE.match(name))

_DIR_NAMES = (r"(?:绑定成品|" + "|".join(sorted(MODEL_DIRS_EXTRA)) + r"|" + MODEL_DIR_SRC + r")")
_XSEG = r"[^\s`|()\[\]【】，。；;、'\"<>~*…×]+"      # 目录段（允许 ../ 前缀）
_FSEG = r"[^\s`|()/\[\]【】，。；;、'\"<>~*…×/]+"    # 文件名段（不含斜杠）
_EXTS = r"(?:blend|glb|obj|mtl|md|png|jpg)"
# v3 生成件常带中间子目录（生成源（…）/智能网格/v1/丛雨.obj），子目录 = 不含斜杠的任意段。
_SUBSEG = r"(?:[^\s`|()\[\]【】，。；;、'\"<>~*…×/]+/)*"
_RE_REF_ABS = re.compile(rf"({_XSEG}?)/({_DIR_NAMES})/({_SUBSEG})?({_FSEG}\.{_EXTS})")
_RE_REF_REL = re.compile(rf"(?<![\w\\/-])({_DIR_NAMES})/({_SUBSEG})?({_FSEG}\.{_EXTS})")


def _load_archived(subdirs, bind_root: Path | None = None) -> dict:
    """{资产相对旧路径: 资产相对新路径} —— 从各资产 `asset.json.files.archived` 汇总。

    为什么需要：历史文档里的路径是**当时的证据**，不该为了配合搬迁去改写 45 篇；
    但文件搬走后那些路径也不能就这么断着（读者按图索骥会扑空）。
    折中是搬迁时记一张账：旧路径仍在账上，闸门按账找新位置。
    只认精确的旧路径，不做模糊匹配——账本写错就照断，不能变成免检通道。
    """
    out = {}
    for sd in subdirs:
        aj = ledger_path(sd, bind_root)
        if not aj.is_file():
            continue
        try:
            data = read_json(aj)
        except Exception:
            continue
        files = data.get("files") if isinstance(data.get("files"), dict) else {}
        arch = files.get("archived") if isinstance(files.get("archived"), dict) else {}
        def _tree(p):
            """统一成树根相对（`资产/槽位/文件`）：账本两种写法都能写，这里补齐前缀。

            末尾带 `/` 的键 = **整目录搬迁**（`资产/生成源（tripo3d-p2）/`），
            生成源一搬几千个文件，逐文件记账不现实，用目录前缀一条覆盖。
            """
            p = p.replace("\\", "/").lstrip("./")
            d = "/" if p.endswith("/") else ""
            p = p.rstrip("/")
            return (p if p.startswith(sd.name + "/") else sd.name + "/" + p) + d

        for old, new in arch.items():
            if not (isinstance(old, str) and isinstance(new, str) and old and new):
                continue
            old_t, new_t = _tree(old), _tree(new)
            out.setdefault(old_t, new_t)
            # 同时收一条去掉资产名的裸写法：老文档里 `绑定成品/x.glb` 这种资产相对引用也存在
            bare = old_t[len(sd.name) + 1:]
            if bare:
                out.setdefault(bare, new_t)
    return out


def scan_md_pointers(root: Path, invar: bool = False,
                     bind_root: Path | None = None) -> list:
    mds = []
    if (root / "AGENTS.md").exists():
        mds.append(root / "AGENTS.md")
    if (root / "docs").is_dir():
        mds += sorted((root / "docs").glob("*.md"))
    mds += sorted(root.glob("*/说明.md"))
    subdirs = [d for d in root.iterdir() if d.is_dir()]
    arch = _load_archived(subdirs, bind_root)   # 搬迁账本：旧路径 → 新路径
    # 同一条交付路径会在 142 份文档里被反复问到（实测 1,348 次 stat / 698 个唯一路径）。
    # 记忆化只活在本函数这一趟里 → 不存在「上一轮清单冒充这一轮」的问题。
    memo = {}

    def _cached(kind, p):
        key = (kind, str(p))
        v = memo.get(key)
        if v is None:
            v = memo[key] = (p.is_dir() if kind == "d" else p.exists())
        return v

    def classify(dn, fn, bases):
        """命中任一候选算存在；否则按「有没有任何资产目录含该交付目录」分两类。"""
        if invar and any(x in DELIVER_DIRS for x in dn.split("/")):
            return None  # 分层：交付目录不在不变量层，说明.md 指向它不算悬空
        if any(_cached("e", b / dn / fn) for b in bases):
            return None
        if any(_cached("e", sd / dn / fn) for sd in subdirs):
            return None  # docs 里的裸引用历来是资产相对路径，任一资产目录命中即过
        # 账本查表：文档里的旧路径有「树根相对」与「资产相对」两种写法，键两形都存过，
        # 这里两形都试（先整串，再剥掉首段资产名）；整串不通再按目录前缀回找。
        key = f"{dn.rstrip('/')}/{fn}"   # classify 传进来的 dn 尾部可能带 /
        new = arch.get(key) or arch.get(key.split("/", 1)[-1])
        news = [new] if new else []
        # 精确键不通就按目录前缀回找；一条命中不代表定论（多个资产搬过同名目录），
        # 所以把每种解释都算出来，再逐个看新位置是否真在盘。
        segs = key.split("/")
        _aset = {x.name for x in subdirs}
        _names = [b.name for b in bases if b.name in _aset]
        if segs[0] in slots.DELIVER or segs[0] == slots.REF or segs[0].startswith(slots.GEN_SRC):
            # 文档里的裸槽位路径（绑定成品/x.jpg）不带资产名，把资产名当候选补回去
            _names += [n for n in sorted(_aset) if n not in _names]
        for _i in range(len(segs) - 1, 0, -1):
            _prefs = []
            for _n in _names:
                _prefs.append(f"{_n}/" + "/".join(segs[1 if segs[0] == _n else 0:_i]) + "/")
            _prefs.append("/".join(segs[:_i]) + "/")
            if _i > 1:                       # 去掉首段（资产名）的另一种写法
                _prefs.append("/".join(segs[1:_i]) + "/")
            for _pref in _prefs:
                _hit = arch.get(_pref)
                if _hit:
                    _base = _hit if _hit.endswith("/") else _hit.rsplit("/", 1)[0] + "/"
                    news.append(_base + "/".join(segs[_i:]))
        for _new in news:
            # 新位置也要两形比：调用方的 bases 有时是 `root/x`，有时是 `资产目录/x`；
            # 账本搬家进成品区后，新位置还可能在 bind_root 下（2026-12-03 分层）
            cands = [_new] + [_new.split("/", 1)[-1]]
            if any(_cached("e", b / c) for b in bases for c in cands) \
                    or any(_cached("e", sd / c) for sd in subdirs for c in cands) \
                    or (bind_root is not None
                        and any(_cached("e", Path(bind_root) / c) for c in cands)):
                return None        # 账本里有这条搬家记录，且新位置真在盘 → 不算悬空
        if any(_cached("d", b / dn) for b in bases) \
                or any(_cached("d", sd / dn) for sd in subdirs):
            return "file_missing"
        return "dir_missing"

    out = []
    for md in mds:
        try:
            text = md.read_text(encoding="utf-8")
        except Exception:
            continue
        misses = []

        # 两类合法引用不算悬空（2026-12-02 加，此前一律判红逼人改死证据）：
        # ① schema 示例/通配：`生成源（…）/…`、`_split/{face,hair}.obj`、占位名 `v1/x.obj`。
        #    顶部注释早写了「`…`/`*`/`~` 不匹配」，但那三个字符只从段名正则里排除，
        #    `（…）` 走的是 MODEL_DIR_SRC 的括号分支、`{}` 压根没进字符类——所以漏网。
        # ② 行内显式声明 `dangling-ok`：文档**故意**引用已丢失的件作证据（如 docs/100 的
        #    `莲-50k-最终绑定.blend`，正文已写「当前已不在盘」）。这类改了反而毁证据。
        def _example(ref: str) -> bool:
            return ("…" in ref or "{" in ref or "*" in ref
                    or bool(re.search(r"(?:^|/)(?:x|N|X|<[^>]+>)\.(?:blend|glb|obj|mtl|png|jpg|md)$", ref)))

        def _optout(pos: int) -> bool:
            # 允许标在本行，或标在**上文 3 行内**（代码围栏里的命令不能塞注释，只能标在 ``` 之前）。
            # range 的 stop 是开区间，取 ln-4 才是「本行 + 上 3 行」——写 ln-3 实测少一行，豁免失效。
            ln = text.count("\n", 0, pos)
            return any(k >= 0 and k < len(lines) and "dangling-ok" in lines[k]
                       for k in range(ln, ln - 4, -1))

        lines = text.splitlines()
        for m in _RE_REF_ABS.finditer(text):
            x, dn, sub, fn = m.group(1), m.group(2), m.group(3) or "", m.group(4)
            if ".." in fn or ".." in x.replace("../", "") or ".." in sub:
                continue
            ref = f"{x}/{dn}/{sub}{fn}"
            if _example(ref) or _optout(m.start()):
                continue
            if not _cached("e", root / x) and not _cached("e", md.parent / x):
                # x 也可能是**服装相对**前缀（docs/717 的规范写法：`私服/生成源（…）/对照记录.md`），
                # 这类在任意资产目录下能解析出来就不算悬空——此前只把 x 当仓库根段，误报过。
                if not any(_cached("e", sd / x) for sd in subdirs):
                    kind = "dir_missing"  # 资产目录整个不在，比单文件缺失更该报
                else:
                    kind = classify(dn + "/" + sub, fn, [sd / x for sd in subdirs])
            else:
                kind = classify(dn + "/" + sub, fn, [root / x, md.parent / x])
            if kind:
                misses.append({"ref": ref, "kind": kind})
        for m in _RE_REF_REL.finditer(text):
            dn, sub, fn = m.group(1), m.group(2) or "", m.group(3)
            if ".." in fn or ".." in sub:
                continue
            ref = f"{dn}/{sub}{fn}"
            if _example(ref) or _optout(m.start()):
                continue
            kind = classify(dn + "/" + sub, fn, [md.parent, root])
            if kind:
                misses.append({"ref": ref, "kind": kind})
        if misses:
            out.append({"md": md.relative_to(root).as_posix(),
                        "misses": misses[:12], "n": len(misses)})
    return out


# 同进程扫描复用（2026-12-07）：`doctor` 里 status 与 table 各自全树扫一遍（各 7s），
# 同一进程、同一份盘、同一组参数 ⇒ 第二次纯重复。只由 `run.py doctor` 显式开启。
# 键含**解析后**的 root/invar/bind_root/tool_root/only，**不含 mtime**——进程内不失效；
# 所以「写完盘还要重扫」的调用方（genintake 等）不许开，doctor 只在只读体检里开。
_SCAN_MEMO_ON = False
_SCAN_MEMO: dict[tuple, dict] = {}


def set_scan_memo(on: bool) -> None:
    global _SCAN_MEMO_ON
    _SCAN_MEMO_ON = bool(on)
    if not on:
        _SCAN_MEMO.clear()


def scan_tree(root: Path, invar: bool | None = None,
              bind_root: Path | None = None,
              tool_root: Path | None = None,
              only: str | None = None) -> dict:
    """全树状态。`bind_root` = 绑定件所在的另一个根（分层后资产与交付件物理分居）。

    `only` = 单资产模式（2026-12-06，`brief` 用）：按目录名子串只扫匹配件。
    12 件资产全扫 10.5s，只为一件出简报时 11/12 是白做。契约：
      · `assets` 与全树模式里的同一条**逐字相同**（同一 `scan_asset`、同一参数）；
      · 全树级普查（`md_dangling` / ADR 归属 / red+yellow 合计）不参与，返回 `partial: True`
        且 `md_dangling` 为空、红黄只数这一件——**别拿 partial 的合计当全树结论**。
    子串语义与 `brief` 的匹配一致（`q in 目录名.lower()`）；匹配 0 件时 `assets` 为空。

    `tool_root` = 工具仓根（reports/docs 所在），默认 `REPO_ROOT`；与 `root`（被扫的资产根）
    分开传，六仓分治后两者不再是同一个目录。

    没显式给时按布局推断（`auto_bind_root`）：账本与交付件住 rigcheck-dist 之后，
    `status rigcheck-assets` 不带参数也要跨根认账，否则删了资产仓的 asset.json 全线假红。

    跨根补扫（2026-12-04）：六仓分治后资产目录住在嵌套仓里，主仓根下没有直属资产——
    旧版只扫 `root.iterdir()`，主仓根 `status .` 看到 **0 资产**，`table --write` 就把
    每条 fact 写成 «未知资产»（实发：10 份 说明.md 被洗，已还原）。现在扫描根是枢纽仓
    （有 rigcheck-assets / rigcheck-dist 子目录）时把两仓的资产目录并入同一份账：
    同名目录**资源区优先**（说明.md/生成源证据/不变量都住那边；账本搬家后 assets 侧的
    asset.json 由 `ledger_path` 跨根回落到 dist 权威账，读数不打折），判定用**枢纽根自己的**
    invar 口径（主仓根非不变量层 → 交付件丢失出真红，不被资源层的层外豁免洗掉）；
    叶子仓（单独跑 `status rigcheck-assets`）行为一字不变。
    """
    root = Path(root).resolve()
    if invar is None:
        invar = is_invar_layer(root)
    bind_root = Path(bind_root).resolve() if bind_root else auto_bind_root(root)
    memo_key = None
    if _SCAN_MEMO_ON:
        memo_key = (root, invar, bind_root, tool_root, only)
        hit = _SCAN_MEMO.get(memo_key)
        if hit is not None:
            return hit
    # 一趟扫描一套缓存：目录清单 + sha 清单都从盘上重读（R38-F40：后者原来永不变，
    # 同进程第二轮 status 会拿上一轮的旧清单判 stale_baseline=manifest）
    global _SHA_MANIFEST
    _LISTING.clear()
    _WALK.clear()
    _SHA_MANIFEST = None

    others = [d.name for d in sorted(root.iterdir())
              if d.is_dir() and not d.name.startswith(("_", ".")) and not _is_asset_dir(d)]
    for sub in ASSET_VOLUMES:
        if (root / sub).is_dir():
            others = [o for o in others if o != sub]
    groups = asset_groups(root)          # 同一份分组表：索引/去重口径不可能与 brief 漂
    if only:
        # 单资产模式：按目录名子串过滤（与 brief 的匹配同一语义）
        q = only.lower()
        groups = [(gr, [d for d in gd if q in d.name.lower()]) for gr, gd in groups]
    groups = [(gr, gd) for gr, gd in groups if gd]
    pre_sha, assets = {}, []
    adrs = load_adrs(root)
    bind_index = _index_binding(bind_root)
    for gr, gd in groups:
        pre_sha.update(_prehash_pointers(gr, gd, bind_root))
        for d in gd:
            try:
                assets.append(scan_asset(gr, d, pre_sha, adrs, invar=invar,
                                         bind_root=bind_root, bind_index=bind_index,
                                         tool_root=tool_root))
            except Exception as e:
                assets.append({"dir": d.name, "flags": [{"level": "yellow",
                              "code": "SCAN_ERROR", "msg": f"扫描失败: {e!r}"}],
                              "actions": []})
    dangling = [] if only else scan_md_pointers(root, invar=invar, bind_root=bind_root)
    red = sum(1 for a in assets for f in a["flags"] if f["level"] == "red")
    yellow = sum(1 for a in assets for f in a["flags"] if f["level"] == "yellow") \
        + sum(d["n"] for d in dangling)
    # 没挂到任何资产的待拍板 ADR = 全树/治理级待决（ADR-001 终产物、ADR-005 分仓、ADR-006 文档收敛）。
    # 它们不会变成某个资产的黄条，所以必须在这层单独说出口，否则「谁还欠着一个决定」无人知晓。
    pending_adrs = [a for a in adrs if a["pending"]]
    for a in pending_adrs:
        a["assets"] = sorted({d["dir"] for d in assets
                              if any(x["adr"] == a["adr"] for x in (d.get("pending_decisions") or []))})
        a.pop("text", None)
    out = {"generated": datetime.now().astimezone().isoformat(timespec="seconds"),
           "root": repo_rel(root) or ".", "invar": invar,
           "binding_root": (repo_rel(str(bind_root)) if bind_root else None),
           "assets": assets, "other_dirs": others,  # 仓内一律相对（docs/217）
           "md_dangling": dangling, "red": red, "yellow": yellow,
           "partial": bool(only),   # True = 只扫了匹配件，合计项不是全树结论
           "pending_adrs": pending_adrs, "global_adrs": [a for a in pending_adrs if not a["assets"]]}
    if memo_key is not None:
        _SCAN_MEMO[memo_key] = out
    return out


def render(doc: dict) -> str:
    L = []
    p = L.append
    p(f"全树状态 status（root={doc['root']}）")
    if doc.get("invar"):
        n_out = sum(a.get("out_of_layer") or 0 for a in doc["assets"])
        p(f"  分层：不变量层（{INVAR_MARK}）｜交付件不在本层，{n_out} 个交付指针按定义跳过、不报红")
    if doc.get("binding_root"):
        p(f"  绑定根：{doc['binding_root']}（交付指针第三、四个候选）")
    try:
        from core import guard as _guard
        p(f"  {_guard.status_line()}")
    except ImportError:
        pass   # guard 可选：没装就少一行抬头，不算错
    except Exception as e:   # noqa: BLE001 —— 其余异常打 WARN，不静默
        p(f"  [WARN] guard.status_line() 失败：{type(e).__name__}: {e}")
    p("")
    p(_pad("资产", 30) + _pad("指针", 5) + _pad("证据", 12) + _pad("判定", 22)
      + _pad("形变超线", 14) + _pad("交付", 8) + "红/黄")
    for a in doc["assets"]:
        ptr = f"S{a['pointer']}" if a.get("pointer") is not None else "—"
        ev = "·".join(f"S{x}" for x in a.get("evidence") or []) or "—"
        st = a.get("status") or "—"
        vd = a.get("verdict") or st
        _df = a.get("deform") or {}
        dfm = (f"{_df['failed_poses']}/{_df['poses_run']} {_df['fail_ratio']:.0%}"
               if _df else ("未测" if a.get("status") else "—"))
        fexp = a.get("files") or {}
        ofexp = a.get("outfit_files") or {}
        _slots = [fexp.get(k) or {} for k in ("blend", "glb")]
        _slots += [slot for block in ofexp.values() for slot in block.values()]
        # 交付列复用扫描判词；任一真实缺件都优先于另一套服装可重建。
        delivery_flags = {f["code"] for f in a["flags"]}
        if not any(_slot.get("raw") for _slot in _slots):
            deliv = "—"
        elif "DELIVERABLE_MISSING" in delivery_flags:
            deliv = "缺"
        elif "GLB_REBUILDABLE" in delivery_flags:
            deliv = "可重建"
        elif any(_slot.get("exists") is False and _slot.get("layer") != "out"
                 for _slot in _slots):
            deliv = "缺"
        elif any(_slot.get("exists") is False for _slot in _slots):
            deliv = "层外" if doc.get("invar") else "缺"
        else:
            deliv = "在"
        nr = sum(1 for f in a["flags"] if f["level"] == "red")
        ny = sum(1 for f in a["flags"] if f["level"] == "yellow")
        p(_pad(a["dir"], 30) + _pad(ptr, 5) + _pad(ev, 12) + _pad(vd, 22) + _pad(dfm, 14)
          + _pad(deliv, 8) + f"{nr}/{ny}")
    p("")
    p("判定口径：DEFORM_FAIL_KNOWN=结构过闸但单骨姿态超线（缺陷已登记 ≠ 可用）｜"
      "S3_*=只过白模闸｜PASS=形变全绿｜PASS_NO_DEFORM=没测")
    if doc["other_dirs"]:
        p("\n非资产目录: " + "  ".join(doc["other_dirs"]))

    acts = [(a["dir"], t) for a in doc["assets"] for t in a["actions"]]
    ddirs = [(dd["md"], m["ref"]) for dd in doc["md_dangling"]
             for m in dd["misses"] if m["kind"] == "dir_missing"]
    if acts or ddirs:
        p("\n== 要动手的资产（可能需要重新生成）==")
        for d_, t in acts:
            p(f"  · {d_}: {t}")
        for md, ref in ddirs[:6]:
            p(f"  · 文档悬空引用: {ref}（{md}）→ 核对是否已迁移/删除")

    reds = [(a["dir"], f) for a in doc["assets"] for f in a["flags"] if f["level"] == "red"]
    yels = [(a["dir"], f) for a in doc["assets"] for f in a["flags"] if f["level"] == "yellow"]
    if reds:
        p("\n== 红（阻塞口径，退出码 1）==")
        for d_, f in reds:
            p(f"  [RED] {d_} {f['code']}: {f['msg']}")
    if yels:
        p("\n== 黄（记录/指针可疑）==")
        for d_, f in yels[:20]:
            p(f"  [黄] {d_} {f['code']}: {f['msg']}")
        if len(yels) > 20:
            p(f"  … 还有 {len(yels) - 20} 条（status.json 看全量）")
    if doc["md_dangling"]:
        p("\n== 文档悬空指针 ==")
        for dd in doc["md_dangling"]:
            for m in dd["misses"]:
                tag = "目录不存在" if m["kind"] == "dir_missing" else "文件不存在"
                p(f"  {dd['md']}: {m['ref']}（{tag}）")

    g = doc.get("global_adrs") or []
    if g:
        p("\n== 待拍板决策：全树/治理级（docs/decisions 的「状态」行是唯一真源）==")
        for a in g:
            p(f"  · {a['adr']}（{a['status'] or '待拍板'}）{a['title']}｜不点名到件 → "
              f"不会变成资产黄条，只有这里看得见：{a['file']}")
    pa = doc.get("pending_adrs") or []
    if pa:
        p(f"\n待拍板 ADR 共 {len(pa)} 份：点名到件 {len(pa) - len(g)} 份（见各资产 ADR_PENDING），"
          f"全树级 {len(g)} 份")

    p("\n== 资产明细 ==")
    for a in doc["assets"]:
        head = f"{a['status']} @ {a['generated'][:16].replace('T', ' ')}" \
            if a.get("generated") else "无 asset.json"
        p(f"\n  == {a['dir']} ==  {head}")
        chain = " → ".join(
            v["name"] + (f"(S{v['stage']})" if v["stage"] else "")
            + ("←指针" if v["referenced"] else "")
            for v in a.get("versions") or [])
        if chain:
            p(f"    版本链: {chain}")
        ev = "·".join(f"S{x}" for x in a.get("evidence") or [])
        nums = f"tri {a['tri']:,} / joints {a['joints']} / morph {a.get('morph')}" \
            if a.get("tri") else "tri/joints —（无 asset.json）"
        p(f"    证据: {ev or '—'} | {nums}")
        if a.get("pointer") is not None:
            _d = str(a.get("diary") or "说明.md").replace("\\", "/")
            _tag = "（成品区）" if _d.startswith(f"{VOLUME_DIST}/") else ""
            ptr = f"说明.md{_tag}→S{a['pointer']}（{a['pointer_src']}）"
        elif any(f["code"] == "NO_SHUOMING" for f in a.get("flags") or []):
            ptr = "缺 说明.md"
        else:
            ptr = "说明.md 无阶段指针"
        extra = f" + 外来glb×{a['upstream_glb']}" if a.get("upstream_glb") else ""
        # R42-F5：口径 = 逐服装层各算。合计对多服装资产没有信息量（丛雨 19 看不出是
        # 4 套各几件还是 1 套 19 件），故多组时把分组展开；单组时合计已说明一切，不啰嗦。
        _by = a.get("obj_by_outfit") or []
        _splits = ""
        if len(_by) > 1:
            _splits = "（" + "/".join(f"{e['name'] or '顶层'}{e['obj_count']}" for e in _by) + "）"
        p(f"    指针: {ptr} | obj×{a.get('obj_count', '?')}{_splits}{extra}"
          f" | .work {'有' if a.get('has_work') else '无'}")
        for f in a["flags"]:
            p(f"    [{'红' if f['level'] == 'red' else '黄'}] {f['code']}: {f['msg']}")
        for t in a["actions"]:
            p(f"    → 行动: {t}")
    p("\n已交付（PASS*）资产的下一步 = S6 终产物：等定调再动手（docs/002 §十）；"
      "预算分档看 run.py budget。")
    return "\n".join(L)


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    rt = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    _doc = scan_tree(rt)
    print(render(_doc))
    print(f"\nred={_doc['red']} yellow={_doc['yellow']}（独立调试模式，不写 json）")
    raise SystemExit(1 if _doc["red"] else 0)
