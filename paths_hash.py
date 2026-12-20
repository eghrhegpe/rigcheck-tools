# AI生成
"""paths_hash.py — 仓库路径语义与文件哈希（只依赖 stdlib）。

为什么从 rigcheck_util 拆出来（2026-12-12）：util 被 411 个模块 import，其中「仓库相对路径
怎么写、reports/ 住哪个仓、账本落点在哪、文件 sha」是纯粹的位置问题，与判据/编排无关。
下沉后 rigcheck_util re-export 全部名字，老调用点零改动。

不变量：`REPO_ROOT` 只在这里定义一次，其余模块一律 `from paths_hash import REPO_ROOT`
（或继续走 rigcheck_util 的 re-export），禁止各自 `Path(__file__).parent.parent` 再算一遍——
2026-12-04 六仓分治的 146 份 UV 读数归零就是「同一个根被算了两次」。
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

# 工具仓自身的真实根：标准布局下就是 `<主仓>/_rigcheck`，独立 worktree 下是检出目录本身。
TOOL_REPO_ROOT = Path(__file__).resolve().parent
# 仓内所有工具仓文件的逻辑前缀：不随检出目录名（_rigcheck / rigcheck / _wt_xxx）变化。
LOGICAL_TOOL_PREFIX = "_rigcheck"


def main_repo_root(tool_root=None) -> Path:
    """从工具仓根解析主仓根：标准布局取父目录，`<wt>/rigcheck` 取同级 `<wt>/main`。"""
    t = Path(tool_root) if tool_root is not None else TOOL_REPO_ROOT
    parent = t.parent
    if t.name == "_rigcheck":
        return parent
    sibling = parent / "main"
    if sibling.is_dir() and ((sibling / "docs").is_dir()
                             or (sibling / "AGENTS.md").is_file()
                             or (sibling / ".git").exists()):
        return sibling
    return parent


# 主仓根（本文件在 _rigcheck/ 下；AGENTS：_rigcheck 是 clone 到本目录的独立仓库）
REPO_ROOT = main_repo_root(TOOL_REPO_ROOT)


def is_tool_repo_root(path) -> bool:
    """给定路径是否工具仓根：兼容旧名 `_rigcheck`，也认任意 worktree 名。

    独立 worktree 常把仓库检出成 `rigcheck/` 或其它目录名；只按 basename 判会把配置、
    `.gate_cache` 多拼一层 `_rigcheck/`。marker 文件只存在于工具仓，资产库根没有。
    """
    p = Path(path)
    return p.name == "_rigcheck" or (
        (p / "paths_hash.py").is_file() and (p / "architecture.json").is_file())


def _marked_tool_repo(path: Path) -> bool:
    return path.is_dir() and (path / "paths_hash.py").is_file() and (path / "architecture.json").is_file()


def _existing_tool_repo(path: Path) -> bool:
    return path.is_dir() and is_tool_repo_root(path)


def tool_repo_root(root=None) -> Path:
    """从主仓根 / 资产根 / worktree 根解析真正的工具仓根（单一入口）。

    兼容四种真实布局：
      · 标准嵌套：`<hub>/_rigcheck`
      · 同级 worktree：`<wt>/main` + `<wt>/rigcheck`
      · 直接检出改名工具仓：root 本身即带 marker 的工具仓
      · 旧测试夹具：只建了 `<tmp>/_rigcheck/reports`（按目录名兼容）

    显式 root 解析不到时保留旧返回 `<root>/_rigcheck`，调用方仍能用它报缺件路径；
    若当前模块所在工具仓正好在 root 下（例如 root 是独立 worktree 的父目录），优先返真实仓根。
    带 marker 的真实仓优先于仅同名 `_rigcheck` 的空壳/测试夹具，避免被误创建的同名目录劫持。
    """
    if root is None:
        hub = Path(REPO_ROOT)
        for cand in (hub / "_rigcheck", hub / "rigcheck"):
            if _marked_tool_repo(cand):
                return cand
        if _marked_tool_repo(TOOL_REPO_ROOT) and hub == TOOL_REPO_ROOT.parent:
            return TOOL_REPO_ROOT
        for cand in (hub / "_rigcheck", hub / "rigcheck"):
            if _existing_tool_repo(cand):
                return cand
        if _marked_tool_repo(TOOL_REPO_ROOT):
            return TOOL_REPO_ROOT
        return hub / "_rigcheck"
    p = Path(root)
    if _marked_tool_repo(p):
        return p
    cands = []
    for anc in (p, p.parent, p.parent.parent):
        cands.extend((anc / "_rigcheck", anc / "rigcheck"))
    for cand in cands:
        if _marked_tool_repo(cand):
            return cand
    try:
        in_tree = TOOL_REPO_ROOT.is_relative_to(p)
    except (AttributeError, OSError):
        in_tree = False
    if in_tree and _marked_tool_repo(TOOL_REPO_ROOT):
        return TOOL_REPO_ROOT
    if _existing_tool_repo(p):
        return p
    for cand in cands:
        if _existing_tool_repo(cand):
            return cand
    return p / "_rigcheck"


def _lexical_tool_roots():
    """返回当前布局下工具仓真实根的词法路径候选（标准嵌套 / 同级 worktree / 改名检出）。"""
    out = []
    for cand in (TOOL_REPO_ROOT, tool_repo_root(REPO_ROOT)):
        try:
            lex = Path(os.path.abspath(str(cand)))
        except OSError:
            continue
        if lex not in out:
            out.append(lex)
    return out


def _logical_tool_rel(path: Path):
    """path 在工具仓内时返回逻辑 `_rigcheck/<rel>`；否则 None。

    冻结名单、文档与历史读数都按 `_rigcheck/` 记录；若按真实检出目录名返回
    `rigcheck/...` 或 `_wt_xxx/...`，独立 worktree 里存量基线会整批失配（误判新增 / 幽灵豁免）。
    """
    for tool_lex in _lexical_tool_roots():
        if path.is_relative_to(tool_lex):
            rel = path.relative_to(tool_lex).as_posix()
            return LOGICAL_TOOL_PREFIX if rel in ("", ".") else f"{LOGICAL_TOOL_PREFIX}/{rel}"
    return None


def repo_rel(p) -> str:
    """读数里的件路径：仓库内一律存 POSIX 相对路径，仓库外才保留绝对路径。

    AGENTS「路径只写仓库相对路径」（绝对路径换机即废；2026-12-02 实测 reports/ 读数里
    路径型引用 48.4% 含盘符）。**消费侧必须兼容老读数的绝对形式**——
    见 status_scan 的 seam source 归属解析；只改写侧会让旧读数当场失去归属。

    工具仓内文件统一写成逻辑 `_rigcheck/...`（含同级 worktree / 改名检出），不随目录名漂。
    """
    if not p:
        return ""
    q = Path(str(p))
    # 相对输入按 CWD 解析（与旧写法 os.path.abspath 同语义）：探针多由 run.py 在
    # _rigcheck/ 或仓库根起 blender，按根拼会把 reports/ 这类相对路径接错地方。
    # 先按**词法路径**相对仓库根：reports 在部署里常是指向仓外 rigcheck-reports 的软链，
    # 若先 resolve() 会把仓内读数写成机器相关的绝对路径（换机即失效，违反「只写仓库相对路径」）。
    lex = Path(os.path.abspath(str(q if q.is_absolute() else Path.cwd() / q)))
    mapped = _logical_tool_rel(lex)
    if mapped:
        return mapped
    root_lex = Path(os.path.abspath(str(REPO_ROOT)))
    if lex.is_relative_to(root_lex):
        return lex.relative_to(root_lex).as_posix()
    q = lex.resolve()
    mapped = _logical_tool_rel(q)
    if mapped:
        return mapped
    root_real = Path(REPO_ROOT).resolve()
    if q.is_relative_to(root_real):
        return q.relative_to(root_real).as_posix()
    return q.as_posix()


def resolve(p):
    """读数里的件路径 → 绝对 Path（`repo_rel` 的读侧对偶）。

    相对写法先按 CWD、再按仓库根找第一个存在的（探针既可能由 run.py 在仓库根起，
    也可能在 `_rigcheck/` 下起）；`_rigcheck/` 逻辑前缀会优先映射到真实工具仓根
    （同级 worktree / 改名检出也能读）。历史读数的绝对写法原样返回。
    都不存在时返回仓库根拼的那条，让调用方自己判 `exists()` 并报「件丢失」，
    而不是在这里静默返回一个指向 CWD 的假路径。
    """
    if not p:
        return None
    q = Path(str(p))
    if q.is_absolute():
        return q
    logical_tail = None
    if q.parts and q.parts[0] == LOGICAL_TOOL_PREFIX:
        logical_tail = Path(*q.parts[1:]) if len(q.parts) > 1 else Path()
        actual = tool_repo_root() / logical_tail
        if actual.exists():
            return actual
    for base in (Path.cwd(), REPO_ROOT, tool_repo_root()):
        c = base / q
        if c.exists():
            return c
    if logical_tail is not None:
        return tool_repo_root() / logical_tail
    return REPO_ROOT / q


def reports_root(tool_root=None):
    """探针读数与渲染的权威落点根 = **工具仓**的 `_rigcheck/reports/`。

    六仓分治踩坑（2026-12-04）：`scan_asset` 曾把调用方传进来的**资产根**当工具根，
    拼出 `rigcheck-assets/_rigcheck/reports/uv/<资产>`，磁盘上 146 份 UV 读数全数成 0，
    viewer 的 UV / 贴图页据此静默置灰。资产根由 `scan_tree` 的资产组决定，可能是主仓根、
    rigcheck-assets 或 rigcheck-dist；而 reports 只住工具仓，跟资产根在哪个仓无关。

    `tool_root` 仅供测试注入临时工具仓/主仓枢纽根；生产一律不传，按真实工具仓解析。
    所有 reports 路径都从本函数出发，别再写 `<任意根> / "_rigcheck" / "reports"`——
    这正是"单一事实源定义了却没被这条路径消费"的坑。
    """
    return tool_repo_root(tool_root) / "reports"


def effective_tool_root(asset_root, tool_root=None):
    """本轮的工具仓根：显式给 > 单仓布局探测 > REPO_ROOT。

    六仓分治后资产根可能是 rigcheck-assets/ 或 rigcheck-dist/，而工具仓（reports/docs 所在）
    另在一处；但老调用与临时树仍是「资产根自己就是工具根」的单仓布局。若只在 scan_asset
    里写 if/else 判断，这张「哪个根管哪类文件」的地图又散了一份——放这里跟
    `reports_root` / `ledger_path` / `auto_bind_root` 并列，调用方不自己挑。
    """
    if tool_root is not None:
        return Path(tool_root)
    a = Path(asset_root)
    tr = tool_repo_root(a)
    return tr if (tr / "reports").is_dir() else REPO_ROOT


def auto_bind_root(root):
    """没显式给成品区根时按布局推断：环境变量 RIGCHECK_BINDING > 兄弟目录 rigcheck-dist。

    2026-12-03 成品区定稿后，`status rigcheck-assets` 不带参数也要能跨根认账本与交付件；
    只在推断目标真存在时返回，推断不出就 None（旧行为不变）。
    """
    env = os.environ.get("RIGCHECK_BINDING", "")
    if env and Path(env).is_dir():
        return Path(env).resolve()
    # 两种布局都认：root=rigcheck-assets 时 dist 是**兄弟**；root=主仓根时 dist 是**子目录**。
    for sib in (Path(root).parent / "rigcheck-dist", Path(root) / "rigcheck-dist"):
        if sib.is_dir():
            return sib
    return None


def asset_dir_candidates(root):
    """从任意一个仓根出发，列出「可能住着资产目录」的根（2026-12-03 账本搬家）。

    账本权威在 dist、说明/不变量在 assets，主仓根下 `*/asset.json` 式扫描两头都够不着。
    返回 [root 本身] + 兄弟 rigcheck-assets + 兄弟 rigcheck-dist（真存在才算，按 resolve 去重），
    调用方拿它当「资产目录在哪些根下冒出来」的枚举域，逐个再走 ledger_path。
    """
    root = Path(root)
    out, seen = [], set()
    # 主仓根下两仓是**子目录**（rigcheck-assets/、rigcheck-dist/）；以仓根为 root 时
    # dist 是**兄弟**——auto_bind_root 管那种情形。三种形态都收，按 resolve 去重。
    for cand in [root, root / "rigcheck-assets", root / "rigcheck-dist", auto_bind_root(root)]:
        if cand is None or not Path(cand).is_dir():
            continue
        k = str(Path(cand).resolve())
        if k in seen:
            continue
        seen.add(k)
        out.append(Path(cand))
    return out


def ledger_path(d, bind_root=None):
    """账本 asset.json 的真实落点（2026-12-03 分层定稿：单一权威账本在成品区）。

    不变量仓（rigcheck-assets）按用户裁定不收状态文件——asset.json 是状态台账，
    权威版住成品区（rigcheck-dist）。扫资产树时资产根读不到账本就回落到
    bind_root/<资产名>/asset.json，与交付指针跨根解析（status_scan._resolve_ptr）同一套思路。

    回落只在 bind_root 给了且那边真有文件时发生；否则仍返回资产根那个（不存在=无账本
    分支，行为与旧版逐位一致，别让「没传 bind_root」的老调用突然读到别处的账）。
    放这里（不是 status_scan）：全仓 ~10 个纯 Python 工具都 import 本文件，别各自再挑一次。
    """
    d = Path(d)
    own = d / "asset.json"
    if own.exists() or bind_root is None:
        return own
    alt = Path(bind_root) / d.name / "asset.json"
    return alt if alt.exists() else own


def dist_path(rel, root=None) -> Path:
    """成品区（rigcheck-dist）内的件：仓库布局推断，`RIGCHECK_BINDING` / `RIGCHECK_DIST` 可换根。"""
    root = Path(root or REPO_ROOT)
    env_bind = os.environ.get("RIGCHECK_BINDING", "").strip()
    if env_bind and Path(env_bind).is_dir():
        base = Path(env_bind).resolve()
    else:
        env_dist = os.environ.get("RIGCHECK_DIST", "").strip()
        if env_dist:
            base = Path(env_dist).resolve()
        else:
            base = auto_bind_root(root)
    return (base or root / "rigcheck-dist") / Path(rel)


def asset_path(rel, root=None) -> Path:
    """资源区（rigcheck-assets）内的件：按布局候选根找现存件，`RIGCHECK_ASSETS` 可换根。

    找不到时返回约定路径（不静默返回空），让调用方按 `is_file()` 判断并报缺件。
    """
    root = Path(root or REPO_ROOT)
    rel = Path(rel)
    env = os.environ.get("RIGCHECK_ASSETS", "").strip()
    if env:
        return Path(env).resolve() / rel
    for base in asset_dir_candidates(root):
        cand = Path(base) / rel
        if cand.is_file():
            return cand
    return root / "rigcheck-assets" / rel


def file_digest(path, algo: str = "sha256", short: int | None = None, chunk_size: int = 1 << 20) -> str:
    """文件摘要唯一写法：分块读 + with 关句柄；缺失/不可读按 open 原样抛 OSError。"""
    with open(path, "rb") as f:
        d = chunks_digest(iter(lambda: f.read(chunk_size), b""), algo)
    return d[:short] if short else d


def chunks_digest(chunks, algo: str = "sha256") -> str:
    """Digest a byte stream without materializing the concatenation."""
    h = hashlib.new(algo)
    for chunk in chunks:
        h.update(chunk)
    return h.hexdigest()


def bytes_digest(data, algo: str = "sha256", short: int | None = None) -> str:
    """内存字节摘要唯一写法（内存里的结构先序列化成 bytes 再进来；文本用 text_digest）。

    收敛此前散落各处的 `hashlib.sha256(b).hexdigest()[:n]`：算法名 / 截断口径只留这一份。
    文件走 file_digest（分块读）。
    """
    d = chunks_digest((data,), algo)
    return d if short is None else d[:short]


def text_digest(text: str, algo: str = "sha256", short: int | None = None,
                encoding: str = "utf-8", errors: str = "strict") -> str:
    """字符串摘要唯一写法：按 encoding/errors 编成字节后交给 bytes_digest。"""
    data = text.encode(encoding, errors)
    return bytes_digest(data, algo, short)


def sha256_of(path, full: bool = False, short: int | None = None, chunk_size: int = 1 << 20) -> str | None:
    """文件 sha256（分块读，防大文件爆内存）。失败返回 None（调用方自行降级）。

    收敛此前三份：run._sha16（截 16 位）、status_scan._sha256（全 hex）、
    backup_manifest（读全文件版——大 .glb/.blend 会整块进内存，统一改分块）。
    兼容旧 full 参数（数值一致，内存曲线已统一为分块）；short=N 截断 hexdigest。
    """
    try:
        return file_digest(path, "sha256", short=short, chunk_size=chunk_size)
    except OSError:
        return None


def sha256_file(path, chunk_size: int = 1 << 20) -> str:
    """文件 sha256（1MB 分块，缺失/不可读按 open 原样抛 OSError；旧严格函数口径）。"""
    return file_digest(path, "sha256", chunk_size=chunk_size)


def sha1_of(path, short: int | None = None, chunk_size: int = 1 << 20) -> str | None:
    """文件 sha1（缺件返回 None，口径同 sha256_of）。"""
    try:
        return file_digest(path, "sha1", short=short, chunk_size=chunk_size)
    except OSError:
        return None


def md5_of(path, short: int | None = None, chunk_size: int = 1 << 20) -> str | None:
    """文件 md5（缺件返回 None，口径同 sha256_of）。"""
    try:
        return file_digest(path, "md5", short=short, chunk_size=chunk_size)
    except OSError:
        return None


def sha16_file(path):
    """文件 sha256 前 16 位；缺失/不可读时抛 FileNotFoundError（旧 _sha16 严格口径）。"""
    h = sha256_of(path, short=16)
    if h is None:
        raise FileNotFoundError(str(path))
    return h

