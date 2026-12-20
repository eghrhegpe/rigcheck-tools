# AI生成
"""paths_hash.py — 仓库路径语义与文件哈希（只依赖 stdlib）。

为什么从 rigcheck_util 拆出来（2026-12-12）：util 被 411 个模块 import，其中「仓库相对路径
怎么写、reports/ 住哪个仓、账本落点在哪、文件 sha」是纯粹的位置问题，与判据/编排无关。
下沉后 rigcheck_util re-export 全部名字，老调用点零改动。

不变量：`REPO_ROOT` 只在这里定义一次，其余模块一律 `from paths_hash import REPO_ROOT`
（或继续走 rigcheck_util 的 re-export），禁止各自 `Path(__file__).parent.parent` 再算一遍——
2026-12-04 六仓分治的 146 份 UV 读数归零就是「同一个根被算了两次」。

根解析模型：
  · `Roots` 是**不可变快照**：tool/main/reports/dist/assets 五个根在构造时一次定死，
    之后方法（`rel`/`resolve`）只读对象字段，不再回头查环境变量或进程 CWD。
  · `get_roots()` 负责把「显式参数 > 环境变量 > marker/布局探测」解析进 `Roots`。
    直接构造 `Roots(tool, main, reports)` 时 dist/assets 只走纯布局探测，便于测试注入。
  · 兼容函数 `reports_root` / `repo_rel` / `resolve` / `dist_path` / `asset_path` 等
    保留旧签名，内部统一委托给 `get_roots()`。
  · 仓根角色（主仓/工具仓/不变量层/成品区）统一走 `is_tree_root()`，reports 候选路径
    统一走 `Roots.report_candidates()`，业务模块不再自己拼 `_rigcheck` 布局假设。
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

# 工具仓自身的真实根：标准布局下就是 `<主仓>/_rigcheck`，独立 worktree 下是检出目录本身。
TOOL_REPO_ROOT = Path(__file__).resolve().parent
# 仓内所有工具仓文件的逻辑前缀：不随检出目录名（_rigcheck / rigcheck / _wt_xxx）变化。
LOGICAL_TOOL_PREFIX = "_rigcheck"
# 三仓物理目录名唯一来源：工具/闸门/巡检模块需要拼或判布局时引用常量，不再各自抄字符串。
ASSETS_DIRNAME = "rigcheck-assets"
DIST_DIRNAME = "rigcheck-dist"
BINDING_DIRNAME = "rigcheck-binding"
# 显式根覆盖（优先级：显式参数 > 环境变量 > 布局探测）。工具/主仓必须真实存在，报错不静默回落。
ENV_TOOL_ROOT = "RIGCHECK_TOOL_ROOT"
ENV_MAIN_ROOT = "RIGCHECK_MAIN_ROOT"
ENV_REPORTS_ROOT = "RIGCHECK_REPORTS_ROOT"
ENV_DIST = "RIGCHECK_DIST"
ENV_BINDING = "RIGCHECK_BINDING"
ENV_ASSETS = "RIGCHECK_ASSETS"
ENV_ASSET_ROOT_LEGACY = "RIGCHECK_ASSET_ROOT"
# 仓库角色标记：不变量层（assets）/成品区（dist）的仓根哨兵，layout_scan 与 status_scan 共用。
INVAR_MARK = ".invar-only"
DIST_MARK = "pack_stage.py"

# 规范卷名 / 逻辑目录字面量（路径架构单一来源；业务模块 import 常量，不再各写裸串）。
REPORTS_DIRNAME = "reports"
VOLUME_ASSETS = ASSETS_DIRNAME
VOLUME_DIST = DIST_DIRNAME
VOLUME_BINDING = BINDING_DIRNAME
VOLUME_OPEN = "rigcheck-open"
MAIN_REPO_NAME = "assets-3d-model"
LEGACY_TOOL_DIRNAME = "rigcheck"
LOGICAL_TOOL_PREFIX_SLASH = LOGICAL_TOOL_PREFIX + "/"
LOGICAL_REPORTS_PREFIX = LOGICAL_TOOL_PREFIX + "/" + REPORTS_DIRNAME
LOGICAL_REPORTS_PREFIX_SLASH = LOGICAL_REPORTS_PREFIX + "/"
LOGICAL_CRITIQUE_LOG_REL = f"{LOGICAL_TOOL_PREFIX}/infrastructure/{REPORTS_DIRNAME}/critique_log.py"
LEGACY_VISUAL_PROOF_REL = REPORTS_DIRNAME + "/visual_proof/"
REPORTS_SHOTS_REL = REPORTS_DIRNAME + "/shots/"
SHOTS_SPEC_REL = REPORTS_DIRNAME + "/shots_spec"
REPORT_BACKUP_MANIFEST_REL = f"infrastructure/{REPORTS_DIRNAME}/backup_manifest.py"
REPORT_CRITERIA_AUDIT_REL = f"infrastructure/{REPORTS_DIRNAME}/criteria_audit.py"


def _abs_path(raw: str) -> Path:
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = Path.cwd() / p
    return Path(os.path.abspath(str(p)))


def _env_root(name: str, *, must_exist: bool = True):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    p = _abs_path(raw)
    if must_exist and not p.is_dir():
        raise FileNotFoundError(f"{name}={raw!r} 不是目录：{p}")
    return p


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


def _detect_tool_root(root=None) -> Path:
    """纯布局探测工具仓根（不读环境变量）。

    默认解析优先返回**当前正在执行的检出根**（`TOOL_REPO_ROOT`，带 marker 时）：
    独立 worktree 里 `REPO_ROOT` 指向主仓，主仓下可能另有一份旧 `_rigcheck` 克隆，
    默认再猜过去会让 reports/缓存落到错检出的树上。
    """
    if root is None:
        if _marked_tool_repo(TOOL_REPO_ROOT):
            return TOOL_REPO_ROOT
        hub = Path(REPO_ROOT)
        for cand in (hub / "_rigcheck", hub / "rigcheck"):
            if _marked_tool_repo(cand):
                return cand
        for cand in (hub / "_rigcheck", hub / "rigcheck"):
            if _existing_tool_repo(cand):
                return cand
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
        env_tool = _env_root(ENV_TOOL_ROOT)
        if env_tool is not None:
            return env_tool
        return _detect_tool_root(None)
    return _detect_tool_root(root)


def _looks_like_main_checkout(path: Path) -> bool:
    """主仓检出特征：有 docs/AGENTS.md 且带工具仓入口（不靠目录名猜）。"""
    return (path.is_dir() and (path / "docs").is_dir()
            and (path / "AGENTS.md").is_file()
            and (path / LOGICAL_TOOL_PREFIX).is_dir())


def _detect_main_root(tool_root: Path) -> Path:
    """纯布局探测主仓根：标准布局取父目录，`<wt>/rigcheck` 取同级 `<wt>/main`。

    独立 worktree 直接命名（如 `_wt_xxx`）且位于多仓枢纽目录时，若父目录下恰好只有一个
    带主仓标记的兄弟检出，则认定它是主仓；多个候选不猜，保持旧行为返回父目录。
    """
    parent = tool_root.parent
    if tool_root.name == "_rigcheck":
        return parent
    sibling = parent / "main"
    if sibling.is_dir() and ((sibling / "docs").is_dir()
                             or (sibling / "AGENTS.md").is_file()
                             or (sibling / ".git").exists()):
        return sibling
    if _marked_tool_repo(tool_root):
        try:
            candidates = [d for d in parent.iterdir()
                          if d.is_dir() and d != tool_root and _looks_like_main_checkout(d)]
        except OSError:
            candidates = []
        if len(candidates) == 1:
            return candidates[0]
    return parent


def main_repo_root(tool_root=None) -> Path:
    """从工具仓根解析主仓根；无参调用时优先遵循 `RIGCHECK_MAIN_ROOT` / `RIGCHECK_TOOL_ROOT`。"""
    if tool_root is None:
        env_main = _env_root(ENV_MAIN_ROOT)
        if env_main is not None:
            return env_main
        env_tool = _env_root(ENV_TOOL_ROOT)
        t = env_tool if env_tool is not None else TOOL_REPO_ROOT
    else:
        t = Path(tool_root)
    return _detect_main_root(t)


# 主仓根（本文件在 _rigcheck/ 下；AGENTS：_rigcheck 是 clone 到本目录的独立仓库）
REPO_ROOT = main_repo_root()


def is_tree_root(path) -> bool:
    """路径是否为仓库树根（主仓/工具仓/不变量层/成品区），而不是单个资产目录。

    统一 layout_scan / 调用方对 `_rigcheck`、`.invar-only`、`pack_stage.py` 与 worktree
    `main + rigcheck` 形状的判定，避免各模块各写一份并漂移。
    """
    p = Path(path)
    if is_tool_repo_root(p) or (p / INVAR_MARK).is_file() or (p / DIST_MARK).is_file():
        return True
    if (p / LOGICAL_TOOL_PREFIX).exists():
        return True
    tool = _detect_tool_root(p)
    if _marked_tool_repo(tool):
        try:
            return _detect_main_root(tool).resolve() == p.resolve()
        except OSError:
            return False
    return False


def _layout_dist_root(root) -> Path | None:
    """纯布局推断成品区：兄弟目录优先（root 可能是 assets 仓），其次子目录；不存在返回 None。"""
    r = Path(root)
    for sib in (r.parent / DIST_DIRNAME, r / DIST_DIRNAME):
        if sib.is_dir():
            return sib
    return None


def _layout_assets_root(main_root) -> Path:
    """纯布局推断资源区：嵌套 `<main>/rigcheck-assets` 优先，其次同级；都没有返回嵌套位。"""
    base = Path(main_root)
    for cand in (base / ASSETS_DIRNAME, base.parent / ASSETS_DIRNAME):
        if cand.is_dir():
            return cand
    return base / ASSETS_DIRNAME


def _asset_env_path() -> Path | None:
    """资源区环境变量：`RIGCHECK_ASSETS` 优先于历史别名 `RIGCHECK_ASSET_ROOT`。"""
    raw = os.environ.get(ENV_ASSETS, "").strip()
    if not raw:
        raw = os.environ.get(ENV_ASSET_ROOT_LEGACY, "").strip()
    return _abs_path(raw) if raw else None


def binding_env_root() -> Path | None:
    """绑定卷环境根（RIGCHECK_BINDING）：解析层唯一读取口，业务侧不直读环境变量。"""
    raw = os.environ.get(ENV_BINDING, "").strip()
    return Path(raw).expanduser() if raw else None


def _env_dist_root(main_root: Path) -> Path:
    env_bind = binding_env_root()
    if env_bind is not None and env_bind.is_dir():
        return env_bind.resolve()
    env_dist = os.environ.get(ENV_DIST, "").strip()
    if env_dist:
        return Path(env_dist).expanduser().resolve()
    return _layout_dist_root(main_root) or (Path(main_root) / DIST_DIRNAME)


def _env_assets_root(main_root: Path) -> Path:
    env_assets = _asset_env_path()
    if env_assets is not None:
        return env_assets
    return _layout_assets_root(main_root)


@dataclass(frozen=True)
class Roots:
    """一次解析出的根集合快照：业务代码按字段消费，不再各自猜目录布局或读环境变量。

    `rel` / `resolve` 以对象自身根为准（不读模块全局/环境变量/CWD），新代码可直接持有
    或注入实例；顶层 `repo_rel` / `resolve` 是兼容包装（保留 CWD 解析旧语义）。
    """

    tool_root: Path
    main_root: Path
    reports_root: Path
    dist_root: Path | None = None
    assets_root: Path | None = None

    def __post_init__(self):
        for name in ("tool_root", "main_root", "reports_root"):
            object.__setattr__(self, name, Path(getattr(self, name)))
        if self.dist_root is None:
            dist = _layout_dist_root(self.main_root) or (self.main_root / DIST_DIRNAME)
            object.__setattr__(self, "dist_root", Path(dist))
        else:
            object.__setattr__(self, "dist_root", Path(self.dist_root))
        if self.assets_root is None:
            object.__setattr__(self, "assets_root", Path(_layout_assets_root(self.main_root)))
        else:
            object.__setattr__(self, "assets_root", Path(self.assets_root))

    def _mounts(self):
        """逻辑挂载表：(物理根, 逻辑前缀)；顺序即 `rel` 的归属优先级。"""
        return (
            (self.reports_root, f"{LOGICAL_TOOL_PREFIX}/reports"),
            (self.tool_root, LOGICAL_TOOL_PREFIX),
            (self.main_root, ""),
        )

    @staticmethod
    def _join_mount(prefix: str, rel: str) -> str:
        if rel in ("", "."):
            return prefix or "."
        return f"{prefix}/{rel}" if prefix else rel

    def rel(self, p, *, base=None) -> str:
        """路径 → 逻辑相对路径：reports_root 优先映射 `_rigcheck/reports/...`，工具仓映射
        `_rigcheck/...`，主仓内取相对 main_root，仓外保留绝对路径。"""
        if not p:
            return ""
        q = Path(str(p))
        anchor = Path(base) if base is not None else Path.cwd()
        lex = Path(os.path.abspath(str(q if q.is_absolute() else anchor / q)))
        for root, prefix in self._mounts():
            root_lex = Path(os.path.abspath(str(root)))
            if lex.is_relative_to(root_lex):
                return self._join_mount(prefix, lex.relative_to(root_lex).as_posix())
        real = lex.resolve()
        for root, prefix in self._mounts():
            root_real = root.resolve()
            if real.is_relative_to(root_real):
                return self._join_mount(prefix, real.relative_to(root_real).as_posix())
        return real.as_posix()

    def _logical_default(self, q: Path):
        """逻辑路径的默认物理落点：`_rigcheck/reports` 走 reports_root，其余走 tool_root。"""
        if not q.parts or q.parts[0] != LOGICAL_TOOL_PREFIX:
            return None
        rest = q.parts[1:]
        if rest and rest[0] == "reports":
            return self.reports_root.joinpath(*rest[1:])
        return self.tool_root.joinpath(*rest)

    def resolve(self, p, *, cwd=None):
        """逻辑相对路径 → 绝对 Path。`cwd` 仅在显式给出时参与（默认不依赖进程 CWD）。"""
        if not p:
            return None
        q = Path(str(p))
        if q.is_absolute():
            return q
        logical_default = self._logical_default(q)
        if logical_default is not None and logical_default.exists():
            return logical_default
        bases = ([Path(cwd)] if cwd is not None else []) + [self.main_root, self.tool_root]
        for base in bases:
            cand = base / q
            if cand.exists():
                return cand
        if logical_default is not None:
            return logical_default
        return self.main_root / q

    def report_candidates(self, rel="", *, fallback_root=None) -> list[Path]:
        """reports 下某文件的候选落点：权威 reports_root 优先，可带旧单仓 fallback_root。

        fallback 兼容 `<root>/reports/...` 与 `<root>/_rigcheck/reports/...`；结果按绝对路径
        去重并保持顺序，调用方按 `is_file()` 取第一个存在项。
        """
        parts = (str(rel),) if str(rel) else ()
        bases = [self.reports_root]
        if fallback_root is not None:
            r = Path(fallback_root)
            bases.extend((r / "reports", r / LOGICAL_TOOL_PREFIX / "reports"))
        out, seen = [], set()
        for base in bases:
            cand = base.joinpath(*parts)
            key = os.path.abspath(str(cand))
            if key in seen:
                continue
            seen.add(key)
            out.append(cand)
        return out

def get_roots(root=None, *, tool_root=None, main_root=None, reports_root=None,
              dist_root=None, assets_root=None) -> Roots:
    """解析根集合快照。优先级：显式参数 > 环境变量 > 布局探测/全局默认。

    `root`/`tool_root`/`main_root` 一旦显式给出，工具/主仓环境变量不再劫持这次解析；
    `reports_root`/`dist_root`/`assets_root` 各自按「显式字段 > 对应环境变量 > 布局」解析，
    因此 `get_roots(tool_root=t)` 仍会遵守 `RIGCHECK_REPORTS_ROOT`。
    """
    explicit_tm = any(v is not None for v in (root, tool_root, main_root))
    if tool_root is not None:
        t = Path(tool_root)
    elif root is not None:
        t = _detect_tool_root(root)
    else:
        env_tool = None if explicit_tm else _env_root(ENV_TOOL_ROOT)
        t = env_tool if env_tool is not None else _detect_tool_root(None)

    if main_root is not None:
        m = Path(main_root)
    elif root is not None or tool_root is not None:
        m = _detect_main_root(t)
    else:
        env_main = None if explicit_tm else _env_root(ENV_MAIN_ROOT)
        m = env_main if env_main is not None else Path(REPO_ROOT)

    if reports_root is not None:
        r = Path(reports_root)
    else:
        env_reports = _env_root(ENV_REPORTS_ROOT, must_exist=False)
        r = env_reports if env_reports is not None else t / "reports"

    d = Path(dist_root) if dist_root is not None else _env_dist_root(m)
    a = Path(assets_root) if assets_root is not None else _env_assets_root(m)
    return Roots(tool_root=Path(t), main_root=Path(m), reports_root=Path(r),
                 dist_root=Path(d), assets_root=Path(a))


def repo_rel(p) -> str:
    """读数里的件路径（兼容包装）：逻辑 `_rigcheck/...` + 主仓相对路径，仓外保留绝对。"""
    return get_roots().rel(p)


def resolve(p):
    """读数里的件路径 → 绝对 Path（`repo_rel` 的读侧对偶；保留历史 CWD 顺位）。"""
    return get_roots().resolve(p, cwd=Path.cwd())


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
    if tool_root is not None:
        return get_roots(root=tool_root).reports_root
    return get_roots().reports_root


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
    tr = _detect_tool_root(a)
    return tr if (tr / "reports").is_dir() else get_roots().tool_root


def auto_bind_root(root):
    """没显式给成品区根时按布局推断：环境变量 RIGCHECK_BINDING > 兄弟/子目录 rigcheck-dist。

    2026-12-03 成品区定稿后，`status rigcheck-assets` 不带参数也要能跨根认账本与交付件；
    只在推断目标真存在时返回，推断不出就 None（旧行为不变）。
    """
    env = binding_env_root()
    if env is not None and env.is_dir():
        return env.resolve()
    return _layout_dist_root(root)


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
    for cand in [root, root / ASSETS_DIRNAME, root / DIST_DIRNAME, auto_bind_root(root)]:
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
    """成品区（rigcheck-dist）内的件：统一经由 `Roots.dist_root`（含 env/布局优先级）。"""
    roots = get_roots(main_root=root) if root is not None else get_roots()
    return roots.dist_root / Path(rel)


def asset_path(rel, root=None) -> Path:
    """资源区（rigcheck-assets）内的件：按布局候选根找现存件，`RIGCHECK_ASSETS`/
    历史别名 `RIGCHECK_ASSET_ROOT` 可换根。找不到时返回约定路径，让调用方按 `is_file()` 判断。"""
    roots = get_roots(main_root=root) if root is not None else get_roots()
    rel = Path(rel)
    env_assets = _asset_env_path()
    if env_assets is not None:
        return env_assets / rel
    for base in asset_dir_candidates(roots.main_root):
        cand = Path(base) / rel
        if cand.is_file():
            return cand
    return roots.assets_root / rel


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

