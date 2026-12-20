# -*- coding: utf-8 -*-
"""registry.py — 「盘上有什么脚本 / 台账登记了谁」的唯一派生视图。

**为什么单独一个模块**：`rigcheck_tools` 立的约是「纯数据、不 import 任何东西」，
它只管 *登记了什么*；「盘上有什么」需要走文件系统，放进去就把那条约破了。
于是派生视图都在这儿，消费方（toollint 的孤儿规则、archive 的退役候选、refgraph、code_index）
一律读这里，别再各写一遍 `glob("*.py")`。

**这不是"表"**：本模块不存任何名单，每次现算。手写台账（TOOLS）仍是唯一的人工输入。

口径（三条都要记牢，以前四份实现各差一点）：
  1. 根目录 `*.py`，排除 `__init__.py`；子目录（core/probe/gate/pipeline/legacy/tests）**不算**
     「根级脚本」——它们在子目录里有自己的清单（tests 由 testrun 收）。
  2. `tmp_` / `.tmp` 前缀是临时件，调用方自己滤（这里不替它决定，免得把「临时件」误当「不存在」）。
  3. 台账的 `file` 字段可能带子目录（如 `spring_node/penetrate.mjs`），所以 `registered_files()`
     返回的是**相对路径集合**，比对时按 basename 与 stem 各出一份。
"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.abspath(__file__)))  # noqa: E402
from proc_io import run_capture, git_argv  # noqa: E402
from paths_hash import TOOL_REPO_ROOT, text_digest  # noqa: E402  摘要唯一实现


import json
import subprocess
from pathlib import Path

HERE = TOOL_REPO_ROOT


_TRACKED_CACHE: dict = {}
_ARCH_CACHE: dict = {}
_LAYERED_STEMS: dict = {}
_CACHE_ERRORS: list = []      # tracked_texts 缓存写失败的痕迹（仅供排查，不参与判定）


def architecture_manifest(here):
    """读根 `architecture.json`（缺省/坏文件都回空表，不阻断无配置的临时仓库测试）。"""
    key = str(Path(here).resolve())
    if key in _ARCH_CACHE:
        return _ARCH_CACHE[key]
    p = Path(here) / "architecture.json"
    data = {}
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = raw
        except (OSError, ValueError):
            data = {}
    _ARCH_CACHE[key] = data
    return data


def layered_roots(here):
    """manifest 中声明为「可脚本化层」的顶层目录（如 infrastructure）。"""
    return _script_layers(architecture_manifest(here))


def _script_layers(manifest):
    layers = manifest.get("layers", {})
    if not isinstance(layers, dict):
        return ()
    out = []
    for name, spec in layers.items():
        if not isinstance(name, str) or not name or "/" in name or name.startswith("."):
            continue
        if isinstance(spec, dict) and spec.get("scripts", True):
            out.append(name)
    return tuple(sorted(out))


def layered_script_paths(here):
    """盘上各层里的脚本（递归、排除 __init__.py）；未声明层时为空。"""
    out = []
    for layer in layered_roots(here):
        d = Path(here) / layer
        if not d.is_dir():
            continue
        out += [p for p in d.rglob("*.py") if p.name != "__init__.py"]
    return sorted(out)


def layered_stems(here):
    key = str(Path(here).resolve())
    hit = _LAYERED_STEMS.get(key)
    if hit is None:
        hit = {}
        for p in layered_script_paths(here):
            hit.setdefault(p.stem, p)
        _LAYERED_STEMS[key] = hit
    return hit


def _catalog_scope(names, layered=()):
    """根级与族目录，按 Git 快照识别，不受盘上临时件影响。

    manifest 声明的层（默认没有，现由 `architecture.json` 显式打开）按整棵子树收，
    不受「目录内文件要以目录名开头」的一层族规则限制；`__init__.py` 仍排除。
    """
    layered = set(layered)
    groups = {}
    result = set()
    for name in names:
        parts = name.split("/")
        if not name.endswith(".py") or parts[-1] == "__init__.py":
            continue
        if len(parts) >= 2 and parts[0] in layered:
            result.add(name)
        elif len(parts) == 1:
            result.add(name)
        elif len(parts) == 2:
            groups.setdefault(parts[0], []).append(name)
    for group, rows in groups.items():
        if sum(Path(row).name.startswith(group + "_") for row in rows) * 2 >= len(rows):
            result.update(rows)
    return sorted(result)


def tracked_rels(here, *, staged=False):
    """读取工具仓快照的脚本相对路径。staged=True 专供提交检查。"""
    key = str(Path(here).resolve())
    if staged:
        try:
            return _catalog_git_view(key, staged=True, read_catalog=False)[0]
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
    if key in _TRACKED_CACHE:
        return _TRACKED_CACHE[key]
    try:
        top = run_capture(git_argv(key, "rev-parse", "--show-toplevel"),
                          timeout=10, stderr=subprocess.DEVNULL, check=True).stdout.strip()
        if Path(top).resolve() != Path(key):
            return None
        view = ["ls-tree", "-r", "-z", "--name-only", "HEAD"]
        raw = run_capture(git_argv(key, *view),
                          timeout=10, stderr=subprocess.DEVNULL, check=True).stdout
        out = _catalog_scope(raw.split("\0"), layered_roots(key))
    except (OSError, subprocess.SubprocessError):
        out = None
    _TRACKED_CACHE[key] = out
    return out


def tracked_stems(here):
    """git 里提交过的脚本词干（根级与族目录同干只算一个）；拿不到 git 时返回 None。"""
    rels = tracked_rels(here)
    if rels is None:
        return None
    return sorted({r.rsplit("/", 1)[-1][:-3] for r in rels})


_FAMILY_STEMS: dict = {}


def invalidate():
    """清空族目录与 git 清单缓存（长驻进程里改了目录结构 / 提交后要重读时用）。"""
    _FAMILY_CACHE.clear()
    _FAMILY_STEMS.clear()
    _TRACKED_CACHE.clear()
    _ARCH_CACHE.clear()
    _LAYERED_STEMS.clear()


def family_stems(here) -> dict:
    """族目录名 → 该目录内的 py 词干集合（进程内缓存；script_file 靠它免掉逐条 exists）。"""
    key = str(Path(here).resolve())
    hit = _FAMILY_STEMS.get(key)
    if hit is None:
        hit = {d.name: {q.stem for q in d.glob("*.py")}
               for d in family_dirs(here, include_partial=True)}
        _FAMILY_STEMS[key] = hit
    return hit


def script_file(root, name):
    """脚本的真实路径：根级 → 显式相对路径 → 族目录 → tests/（2026-12-12 分层后的唯一入口）。

    `name` 可带 `.py` 也可不带。找不到时返回根级候选（调用方读文件会拿到 FileNotFoundError，
    报错信息里带的是「本该在哪」，比静默 None 好判）。
    """
    root = Path(root)
    stem = name[:-3] if name.endswith(".py") else name
    p = root / f"{stem}.py"
    if p.exists():
        return p
    rel = root / name
    if "/" in name and rel.exists():
        return rel
    for dname, stems in family_stems(root).items():
        if stem in stems:
            return root / dname / f"{stem}.py"
    hit = layered_stems(root).get(stem)
    if hit is not None:
        return hit
    t = root / "tests" / f"{stem}.py"
    return t if t.exists() else p


def tracked_test_stems(here):
    """git 里提交过的 `tests/test_*.py` 词干（去 `test_` 前缀保留原名）。

    2026-12-11：测试件从根目录搬进 `tests/` 后，`tracked_stems` 的 `"/" not in n` 把
    330 多个测试全数漏掉，`toollint/index` 于是打印「测试 0」——不是 0 个测试，是 0 个被看见。
    """
    try:
        cp = run_capture(git_argv(str(here), "ls-tree", "-r", "HEAD", "--name-only", "--", "tests"), timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if cp is None or cp.returncode != 0:
        return None
    return sorted(n.split("/")[-1][:-3] for n in cp.stdout.splitlines()
                  if n.startswith("tests/") and n.endswith(".py")
                  and n.split("/")[-1].startswith("test_"))


def tracked_files(here, *pathspecs):
    """git HEAD 里匹配这些 pathspec 的文件名（相对仓库根）；拿不到 git → None。"""
    try:
        # `-z` + `core.quotepath=false`：非 ASCII 文件名（如 `docs/1047-Δ表对照…`）默认会被
        # 转义成 `"docs/1047-\316\224…"`，拿去比对/查头部全失效（12-11 实测：INDEX 少 45 行，
        # 丢的正好是带中文/希腊字母的文档）。
        cp = run_capture(git_argv(str(here), "ls-tree", "-r", "-z", "HEAD", "--name-only", "--", *pathspecs, quote_path=True), timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if cp is None or cp.returncode != 0:
        return None
    return [n for n in cp.stdout.split("\0") if n]


def index_files(here, *pathspecs):
    """git index（暂存区）里匹配 pathspec 的文件名（相对仓库根）；拿不到 git → None。

    提交期专用：索引与新增文档同提交时，HEAD 还看不到这次改动，不能拿 `ls-tree HEAD`
    去算 INDEX（否则「新文档要 INDEX / INDEX 又读 HEAD」死锁）。这里读暂存快照。
    """
    try:
        cp = run_capture(git_argv(str(here), "ls-files", "-z", "--cached", "--", *pathspecs, quote_path=True), timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if cp is None or cp.returncode != 0:
        return None
    return [n for n in cp.stdout.split("\0") if n]


def index_texts(here, names):
    """`{文件名: 文本}`，取自 **git index** 的 blob（不是 HEAD，也不读工作树）；拿不到 → None。

    与 `tracked_texts` 区别只在对象名：`:path` 解析暂存区 blob，`HEAD:path` 解析提交。
    提交期用它把 docs 名单/正文对齐到即将入库的那一刻。
    """
    names = [n for n in names if n]
    if not names:
        return {}
    try:
        cp = run_capture(git_argv(str(here), "cat-file", "--batch"),
                         input="".join(f":{n}\n" for n in names).encode(),
                         timeout=120, text=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if cp is None or cp.returncode != 0:
        return None
    out, buf, i = {}, cp.stdout, 0
    for n in names:
        nl = buf.find(b"\n", i)
        if nl < 0:
            break
        head = buf[i:nl].decode("utf-8", "replace")
        i = nl + 1
        parts = head.split()
        if len(parts) < 3:          # `:path missing` → 该路径不在 index 里
            continue
        size = int(parts[2])
        out[n] = buf[i:i + size].decode("utf-8", "ignore")
        i += size + 1
    return out


def find_script(here, name: str) -> Path:
    """按名字找脚本：根 → legacy/ → 各族目录 → architecture 声明层（唯一解析口径）。

    分层搬迁（part/ anim/ uv/ core/ hair/ … 以及 infrastructure / diagnostics / tools）
    之后，凡是自己拼 `os.path.join(HERE, "x.py")` 的调用点都会断——实测 4 处，其中
    run.py 的发件权重场一步直接崩子命令。manifest 声明层按 stem 递归查找，与
    `script_file` 保持同一口径。找不到时**原样返回根路径**，让调用方按原有方式报错，不静默。
    """
    here = Path(here)
    for cand in (here / name, here / "legacy" / name):
        if cand.exists():
            return cand
    for d in family_dirs(here, include_partial=True):
        f = d / name
        if f.exists():
            return f
    stem = name[:-3] if name.endswith(".py") else name
    hit = layered_stems(here).get(stem)
    if hit is not None:
        return hit
    return here / name


_FAMILY_CACHE: dict = {}   # (根, 一级子目录名+mtime) -> 族目录列表


def family_dirs(here, *, include_partial: bool = False) -> list[Path]:
    """「族目录」：一级子目录里**文件全以 `<目录名>_` 开头**的那些（2026-12-12 分层前提）。

    为什么用命名自证而不是白名单：白名单要维护，新族要改门禁；命名自证让
    「移进 pmx/ 的件必须都叫 pmx_*.py」变成可机械检查的不变量。
    `probes/`（内含 `probe_*.py`）因此**不算**族目录——多一个 s，规则不匹配，保持原状。

    include_partial=True 是 2026-12-13 加的「覆盖档」，与命名不变量分开：
    严格档要求全员合前缀，于是混进 1-2 个杂件就让整族消失。实测 skirt/ 有
    78/80 合前缀，两个杂件（dump_coords.py / render_zoom.py，已改名 skirt_*）让它掉出严格档，
    `script_paths` 因此只报 0/80 —— **整族从工具索引里静默消失**，比报红严重得多。
    覆盖必须宽松（过半即纳入），命名是否干净交给 family-health 判（它报 stray）。
    实测全仓分布：21 个严格族 100%、skirt 97.5%、其余目录（core/tests/probes/
    parts/papers/scripts/hooks/legacy/fixtures/b1probe/probe）全 0%，
    所以「过半」这一档不会误纳任何非族目录。
    """
    here = Path(here)
    # 为什么缓存（2026-12-13 实测）：toollint 的 648 条台账每条都问一次族目录，
    # 每次都 iterdir+逐目录 glob，单次 `toollint.run` 因此 90s+，
    # test_regression 撞 selftest 的 600s 上限被判"卡住"。
    # key 只用根路径：一个进程内（run.py 一次 / 一个测试进程）族目录集合不会变；
    # 曾用「子目录 mtime」做 key，结果 648×20 次 stat 成了新的热点。需要时调 invalidate()。
    key = (str(Path(here).resolve()), bool(include_partial))
    hit = _FAMILY_CACHE.get(key)
    if hit is not None:
        return hit
    subs = sorted(p for p in here.iterdir() if p.is_dir() and not p.name.startswith("."))
    out = []
    for d in subs:
        pys = [q for q in d.glob("*.py") if q.name != "__init__.py"]
        if not pys:
            continue
        ok = [q for q in pys if q.stem.startswith(d.name + "_")]
        if len(ok) == len(pys) or (include_partial and len(ok) * 2 >= len(pys)):
            out.append(d)
    _FAMILY_CACHE[key] = out
    return out

def script_paths(root=None):
    """根级脚本（Path 列表，已排序，排除 __init__.py）。**盘上有的都算**，含未提交新件。"""
    here = Path(root) if root else HERE
    out = [p for p in here.glob("*.py") if p.name != "__init__.py"]
    for d in family_dirs(here, include_partial=True):
        out += [q for q in d.glob("*.py") if q.name != "__init__.py"]
    out += layered_script_paths(here)
    return sorted(out)


def _head_sha(here):
    """当前 HEAD（拿不到 → None）。只用于缓存键：HEAD 不变 → blob 内容不变。"""
    try:
        cp = run_capture(git_argv(str(here), "rev-parse", "HEAD"), timeout=10, text=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if cp.returncode != 0:
        return None
    return cp.stdout.decode("utf-8", "replace").strip() or None


def tracked_texts(here, names):
    """`{文件名: 源码}`，**取自 git HEAD 的 blob**，不是工作区文件；拿不到 git → None。

    为什么必须走 blob：生成块的正文（docstring 首句、形态判定）以前读盘，
    于是「本机有未提交件 → 文档按 1151 件写；CI clone 出 1149 件 → 立刻判过期」，
    一轮里连续三次红都是这一个原因（12-11 实测 1152/1153/1149 三种数全「对」）。
    盘是**谁的盘都不同**，HEAD 是所有人同一棵。
    """
    names = [n for n in names if n]
    if not names:
        return {}
    # 磁盘缓存，键 = (HEAD, 名单摘要)。2026-12-15：`table --check` 一次 96s，其中
    # `tracked_texts` 占 57.7s —— 它按 `HEAD:path` 逐条查 blob，1150 条 = 1150 次树遍历。
    # 而 HEAD 不变时同一份名单的正文必然不变（docstring 首句、形态判定都来自 blob），
    # 所以缓存键只挂 HEAD，不挂工作树：一次提交里 pre-commit 会跑两遍（paths 闸 + 生成块闸），
    # 第二遍直接命中。**注意**：这不是"读盘"，仍是 HEAD 正文，只是把同一 HEAD 的结果留用。
    sha = _head_sha(here)
    cache_path = None
    if sha:
        import os as _os
        base = _os.path.join(str(here), ".gate_cache")
        key = text_digest("\n".join(sorted(names)), "sha1", short=16)
        cache_path = _os.path.join(base, "tracked_texts_%s_%s.json" % (sha[:12], key))
        try:
            from proc_io import read_json
            cache = read_json(cache_path)
            if isinstance(cache, dict) and set(cache) == set(names):
                return cache
        except (OSError, ValueError):
            cache_path = cache_path        # 缺失/坏掉都重算，不静默当命中
    try:
        cp = run_capture(git_argv(str(here), "cat-file", "--batch"),
                         input="".join(f"HEAD:{n}\n" for n in names).encode(),
                         timeout=120, text=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if cp is None or cp.returncode != 0:
        return None
    out, buf, i = {}, cp.stdout, 0
    for n in names:
        nl = buf.find(b"\n", i)
        if nl < 0:
            break
        head = buf[i:nl].decode("utf-8", "replace")
        i = nl + 1
        parts = head.split()
        if len(parts) < 3:          # `HEAD:path missing` → 这个文件不在 HEAD 里
            continue
        size = int(parts[2])
        out[n] = buf[i:i + size].decode("utf-8", "ignore")
        i += size + 1               # blob 后跟一个换行
    if cache_path:
        try:
            from proc_io import write_json
            write_json(cache_path, out)
            # 只留当前 HEAD 的快照：旧 HEAD 的 tracked_texts 每个 8-11MB，换一次提交就多一份，
            # 实测两个仓累积到 ~600MB（2026-12-17 清理）。按 sha 前缀保留同 HEAD 的其他名单键。
            import os as _os
            keep_prefix = "tracked_texts_%s_" % sha[:12]
            for fn in _os.listdir(base):
                if fn.startswith("tracked_texts_") and fn.endswith(".json") and not fn.startswith(keep_prefix):
                    try:
                        _os.remove(_os.path.join(base, fn))
                    except OSError as e:
                        _CACHE_ERRORS.append("%s: %s" % (type(e).__name__, e))
        except (OSError, ValueError) as e:
            # 缓存写不进不影响正确性，但也不吞掉：留一行痕迹，免得「没缓存」与「缓存坏了」看起来一样
            _CACHE_ERRORS.append("%s: %s" % (type(e).__name__, e))
    return out


def root_py(names):
    """一串文件名 → 根级 `.py`（去掉子目录与 __init__）。docgen 的 HEAD 名单与盘上名单共用。"""
    return [n for n in names if n.endswith(".py") and "/" not in n and n != "__init__.py"]


def script_stems(root=None, tracked_only=False):
    """根级脚名词干。

    `tracked_only=True` 只认 git 提交过的（含未提交新件会把「还没登记」判成「必须登记」，
    孤儿清单当场变噪音）；拿不到 git 时退回 glob —— 与 toollint 的老口径逐字一致。
    """
    here = Path(root) if root else HERE
    if tracked_only:
        got = tracked_stems(here)
        if got is not None:
            return got
    return [p.stem for p in script_paths(here)]


def tools():
    """台账本体（导入失败时返回空 dict，方便单独 checkout 工具仓时跑体检）。"""
    from rigcheck_tools import TOOLS
    try:
        return TOOLS
    except Exception:                                    # noqa: BLE001
        return {}


def registered_files():
    """台账登记的相对路径（`file` 字段原样）。"""
    return {m["file"] for m in tools().values() if m.get("file")}


def registered_stems():
    """登记过的脚本词干（`file` 去掉后缀）。"""
    return {p.rsplit(".", 1)[0].rsplit("/", 1)[-1] for p in registered_files()}


def unregistered(root=None):
    """盘上有、台账没有（按词干比）。这是"台账覆盖率"的分母减分子。"""
    return [s for s in script_stems(root) if s not in registered_stems()]


CATALOG_NAME = "TOOL_CATALOG.txt"
CATALOG_HEADER = "# Generated: python infrastructure/inventory/script_inventory.py --write-catalog\n"


def catalog_applies(here):
    return any((Path(here) / name).is_file() for name in ("rigcheck_tools.py", CATALOG_NAME))


def _catalog_expected(paths):
    if paths is None:
        raise ValueError("无法读取工具仓 Git 快照")
    return [p for p in paths if not Path(p).name.startswith(("tmp_", ".tmp"))]


def _catalog_text(paths):
    return CATALOG_HEADER + "".join(p + "\n" for p in paths)


def _catalog_git_view(here, *, staged, read_catalog=True):
    """Catalog paths, manifest and catalog blob from one index or HEAD view."""
    root = Path(here).resolve()
    def git(*args):
        return run_capture(git_argv(str(root), *args), timeout=10,
                           stderr=subprocess.DEVNULL, check=True, errors="strict").stdout

    if Path(git("rev-parse", "--show-toplevel").strip()).resolve() != root:
        raise ValueError("目录生成必须从工具仓根读取 Git 快照")
    cmd = ("ls-files", "--stage", "-z") if staged else ("ls-tree", "-r", "-z", "HEAD")
    entries, unresolved = {}, set()
    for entry in git(*cmd).split("\0"):
        if not entry:
            continue
        meta, sep, path = entry.partition("\t")
        if not sep:
            raise ValueError("工具目录 Git 快照格式无效")
        flags = meta.split()
        if staged and flags[2] != "0":
            if path == "architecture.json" or path.endswith(".py"):
                unresolved.add(path)
            continue
        entries[path] = flags[1] if staged else flags[2]
    if unresolved:
        raise ValueError("请先解决并暂存源码路径和分层配置冲突：" + ", ".join(sorted(unresolved)))
    manifest = {}
    if "architecture.json" in entries:
        try:
            manifest = json.loads(git("cat-file", "blob", entries["architecture.json"]))
        except ValueError as e:
            raise ValueError("Git 快照中的 architecture.json 无效") from e
        if not isinstance(manifest, dict) or not isinstance(manifest.get("layers", {}), dict):
            raise ValueError("Git 快照中的 architecture.json 分层配置无效")
    paths = _catalog_scope(entries, _script_layers(manifest))
    actual = git("cat-file", "blob", entries[CATALOG_NAME]) if read_catalog and CATALOG_NAME in entries else None
    return paths, actual


def write_catalog(here):
    """从 Git 暂存区生成，仅写工作区文件，不自动暂存。"""
    from proc_io import atomic_write_text

    paths, _ = _catalog_git_view(here, staged=True, read_catalog=False)
    expected = _catalog_expected(paths)
    atomic_write_text(Path(here) / CATALOG_NAME, _catalog_text(expected), newline="\n")
    return len(expected)


def check_catalog(here, *, staged=False, committed=False):
    """Return the catalog report without changing its machine-facing fields."""
    _, report = catalog_snapshot(here, staged=staged, committed=committed)
    return report


def catalog_snapshot(here, *, staged=False, committed=False):
    """Return tracked paths and the validation report from one catalog read."""
    paths = None
    out = dict(error="", missing=[], extra=[], noncanonical=False, n_scripts=0)
    try:
        if staged or committed:
            paths, actual = _catalog_git_view(here, staged=staged)
            if actual is None:
                raise ValueError("快照中没有已解决的目录文件")
        else:
            paths = tracked_rels(here)
            actual = (Path(here) / CATALOG_NAME).read_text(encoding="utf-8")
        expected = _catalog_expected(paths)
        out["n_scripts"] = len(expected)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        out["error"] = f"{CATALOG_NAME} 无法读取：{e}"
        return paths or [], out
    found = set(actual.splitlines()[1:])
    out["missing"] = sorted(set(expected) - found)
    out["extra"] = sorted(found - set(expected))
    out["noncanonical"] = actual != _catalog_text(expected)
    return paths or [], out
