# -*- coding: utf-8 -*-
"""dupfunc_scan.py — 函数体级重复实现扫描（只读）。

口径：同名函数 + 归一化函数体（去注释、去空行、去缩进差异）哈希相同 → 同一副本组。
与 script_unify 的旧报告不同，这里每次现算，不吃过期快照。

判读辅助：若 core/ 或 riglib.py 里已有同名函数，则该组标 HOISTED（已有归宿）。

用法：
  python3 dupfunc_scan.py                # 只报 n>=2 的组
  python3 dupfunc_scan.py --json out.json
  python3 dupfunc_scan.py --min 3        # 只看 3 份以上
  python3 dupfunc_scan.py --nested       # 连定义在别的函数体里的也算（默认只看模块顶层）
  python3 dupfunc_scan.py --uf-ledger check     # 并查集站点台账：未登记/回潮 硬红，行号漂移只报数
  python3 dupfunc_scan.py --uf-ledger write     # 现算行号写入 topo_uf_sites.json（唯一载体）
  python3 dupfunc_scan.py --uf-ledger render --apply docs/1204-*.md   # 文档块写回

为什么要有 --nested：顶层 `t.body` 看得见的是「各脚本各抄一份」，看不见的是
**嵌在别的函数里**的那类。core/topo.components() 内联的 find/union 就是这么漏的 ——
dupfunc 当时报 3 份并查集，实际 45 处。
嵌套模式的站点记成 `文件::外层.内层`，便于判断它属于谁的作用域。
（此能力原在独立脚本 nested_dup_scan.py，2026-12-11 并入本工具：两个扫描器
本身就是一份重复，且独立件未登记 TOOLS 会被归档。）
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import argparse
import ast
import json
import os
import sys
import warnings
from collections import defaultdict
from pathlib import Path

HERE = TOOL_REPO_ROOT
from proc_io import write_json, run_capture, git_argv  # noqa: E402
from paths_hash import text_digest  # noqa: E402  摘要唯一实现
SKIP = {"__pycache__", ".git", "reports", "archive", "papers", "docs"}


def norm_body(fn: ast.FunctionDef) -> str:
    """归一化函数体：去 docstring、去空行、去首尾缩进。"""
    body = fn.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    txt = "\n".join(ast.unparse(n) for n in body if ast.unparse(n).strip())
    return txt


def walk_with_path(node, prefix=""):
    """递归收 FunctionDef，同时记住外层路径（`外层.内层`）。"""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.FunctionDef):
            path = f"{prefix}.{child.name}" if prefix else child.name
            yield child, path
            yield from walk_with_path(child, path)
        else:
            yield from walk_with_path(child, prefix)


# --------------------------------------------------------------- 并查集站点台账
# 为什么另开一本账：`--nested` 只回答「有几份同形副本」，不回答「每处是谁、该不该迁、
# 迁到哪」。2026-12-14 实测教训是**行号被手抄进文档**：`core/topo` 一个 +4 行就逼着
# 同时改 JSON 与文档表格（两处、两文件），而这两个数字本可以现算。
# 口径：行号只存 `sites`（唯一载体，`--uf-ledger write` 现算）；文档只写 `文件::函数`
# （稳定身份，挪行不动文档）；`notes` 是人工语义归属，按 `文件::外层.内层` 键，
# 扫描**永不覆盖**——语义判不了，只能人写一次。
#
# `--index`（2026-12-14 加）：读 **git index** 而不是工作区。提交期要判的是「这次要
# 提交的快照」，不是磁盘现状：工作区没暂存的新实现不该红着拦人，暂存了但工作区删掉的
# 也不该判绿。默认工作区；pre-commit 一律加 `--index`。
UF_LEDGER = HERE / "topo_uf_sites.json"
UF_SKIP = {"tests", "archive", "reports", "__pycache__", ".git"}
UF_STATUS = ["pending", "pending-batchcopy", "pending-uv", "pending-key", "pending-face",
             "exception", "canonical", "migrated"]
UF_HEAD = {"pending": "顶点空间待迁", "pending-batchcopy": "冻结批次副本",
           "pending-uv": "UV 角键", "pending-key": "量化坐标键",
           "pending-face": "面空间邻接（节点=面）",
           "exception": "登记例外", "canonical": "权威本尊", "migrated": "已迁"}


def _uf_while(test) -> bool:
    """只认 `while par[v] != v`（路径折半找根）。

    比「任意 Compare 里带 Subscript」窄一档：2026-12-14 在盘上两种判据都给 42/36，
    取窄的是为了不把 `while a[i] != b[j]` 这种无关比较吃进来（宽判据下它会误红）。
    """
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return False
    if not isinstance(test.ops[0], ast.NotEq):
        return False
    for sub, other in ((test.left, test.comparators[0]),
                       (test.comparators[0], test.left)):
        if (isinstance(sub, ast.Subscript) and isinstance(sub.slice, ast.Name)
                and isinstance(other, ast.Name) and sub.slice.id == other.id
                and not (isinstance(sub.value, ast.Name) and sub.value.id == other.id)):
            return True
    return False


def _uf_while_wide(test) -> bool:
    """W2 宽判据：`while` 的 Compare(NotEq) 一侧是 Name、另一侧是 Subscript，且下标名不同。

    W1 只认「同索引自比」（`while x != par[x]`）；W2 补上「根变量与下标变量不同名」的
    变体（`while cur != par[prev]`、`while p != parent[q]`）。刻意**不收**「两侧都是
    Subscript」的形态（`while x[0] != y[0]`）：那是二维索引比较，不是找根，收了就是纯误报。
    2026-12-14 实测：W1=30、W1∪W2=30，盘上零增量。
    """
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return False
    if not isinstance(test.ops[0], ast.NotEq):
        return False
    for sub, other in ((test.left, test.comparators[0]),
                       (test.comparators[0], test.left)):
        if (isinstance(sub, ast.Subscript) and isinstance(other, ast.Name)
                and not (isinstance(sub.slice, ast.Name) and sub.slice.id == other.id)):
            return True
    return False


def _uf_pred(test) -> bool:
    """UF-02 判据：W1 ∪ W2。"""
    return _uf_while(test) or _uf_while_wide(test)


def _uf_has(node, pred=_uf_pred) -> bool:
    return any(isinstance(x, ast.While) and pred(x.test) for x in ast.walk(node))


def _uf_collect(node, stack, out, pred=_uf_pred) -> None:
    """收「最内层 def」：外层 def 里若嵌着含并查集循环的 def，归更深那层。"""
    for ch in ast.iter_child_nodes(node):
        if isinstance(ch, ast.FunctionDef):
            if _uf_has(ch, pred) and not any(
                    _uf_has(g, pred) for g in ast.walk(ch)
                    if isinstance(g, ast.FunctionDef) and g is not ch):
                out.append({"func": ".".join(stack + [ch.name]), "line": ch.lineno})
            _uf_collect(ch, stack + [ch.name], out, pred)
        else:
            _uf_collect(ch, stack, out, pred)


def _git_env():
    """钩子环境里 git 会导出 GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE（指向**调用方仓库**）。
    台账工具跑在工具仓里，带着这些变量再去 `git -C 工具仓` 会读到主仓的索引
    ——2026-12-14 主仓提交实测：42 站点直接变 0，满屏「消失未记账」。GIT_DIR/WORK_TREE 一律剥掉。

    GIT_INDEX_FILE 例外：`git commit --only <paths>` 会给钩子一个**本仓**临时索引，
    那才是这次提交真正的内容；全剥掉会让判词对着完整 index，把别人 staged 的东西算进来。
    只保留解析后落在本仓 .git 内的路径，外部（父仓）的一律丢。"""
    base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    idx = os.environ.get("GIT_INDEX_FILE")
    if idx:
        try:
            gitdir = (HERE / ".git").resolve()
            p = Path(idx).resolve()
            if gitdir == p or gitdir in p.parents:
                base["GIT_INDEX_FILE"] = idx
        except OSError:
            pass
    return base


def _uf_git(args, binary=False):
    r = run_capture(git_argv(str(HERE), *args), env=_git_env(), text=False)
    if r.returncode != 0:
        return None
    return r.stdout if binary else r.stdout.decode("utf-8", "replace")


def uf_index_sources():
    """→ [(rel, text)]：git index 里的 .py（口径过滤同工作区扫描）。读不到返回 None。"""
    ls = _uf_git(["ls-files", "-s", "-z"], binary=True)
    if not ls:
        return None
    recs = []
    for rec in ls.split(b"\0"):
        if not rec:
            continue
        meta, _, path = rec.partition(b"\t")
        if not path:
            continue
        try:
            _mode, sha, stage = meta.split(b" ")
        except ValueError:
            continue
        if stage != b"0":
            continue                         # 冲突条目没有「提交内容」可判
        rel = path.decode()
        if not rel.endswith(".py"):
            continue
        if any(seg in UF_SKIP for seg in rel.split("/")):
            continue
        recs.append((rel, sha.decode()))
    shas = sorted({sha for _, sha in recs})
    # 一次 cat-file --batch 取全部 blob：逐文件 `git show` 在 600 文件时约慢 20 倍。
    # **按字节切**：size 是字节数，先 decode 再按字符切会在中文注释处错位（实测丢成 0 站点）。
    r = run_capture(git_argv(str(HERE), "cat-file", "--batch"),
                    input=("\n".join(shas) + "\n").encode(), env=_git_env(), text=False)
    data, i, blobs = r.stdout, 0, {}
    while i < len(data):
        nl = data.find(b"\n", i)
        if nl < 0:
            break
        head = data[i:nl].split()
        if len(head) < 3 or not head[2].isdigit():
            break
        size = int(head[2])
        blobs[head[0].decode()] = data[nl + 1:nl + 1 + size].decode("utf-8", "replace")
        i = nl + 1 + size + 1
    return [(rel, blobs[sha]) for rel, sha in recs if sha in blobs]


_UF_INDEX_CACHE = None


def uf_sites_in_text(text):
    """单段源码 → 站点 [{func, line}]；解析失败抛 SyntaxError（调用方决定怎么记账）。"""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(text)
    frag = []
    _uf_collect(tree, [], frag)
    return frag


def uf_index_records():
    """→ [(rel, blob_sha)]：git index 里的 .py 名单与 blob 哈希（**不读内容**）。

    与 `uf_index_sources` 的区别只是「不顺手把 blob 取回来」：名单+sha 一次 `ls-files -s`
    就够（毫秒级），而取内容要 `cat-file --batch` 把全部 blob 灌进来（6s 量级）。
    有了 sha 就能按内容寻址缓存——sha 没变 = 内容没变，连读都不用读。
    """
    ls = _uf_git(["ls-files", "-s", "-z"], binary=True)
    if not ls:
        return None
    recs = []
    for rec in ls.split(b"\0"):
        if not rec:
            continue
        meta, _, path = rec.partition(b"\t")
        if not path:
            continue
        try:
            _mode, sha, stage = meta.split(b" ")
        except ValueError:
            continue
        if stage != b"0":
            continue
        rel = path.decode()
        if not rel.endswith(".py") or any(seg in UF_SKIP for seg in rel.split("/")):
            continue
        recs.append((rel, sha.decode()))
    return recs


def uf_fetch_texts(shas):
    """按 sha 批量取 blob 文本（一次 cat-file --batch；按字节切，不用字符切）。"""
    if not shas:
        return {}
    r = run_capture(git_argv(str(HERE), "cat-file", "--batch"),
                    input=("\n".join(shas) + "\n").encode(), env=_git_env(), text=False)
    data, i, out = r.stdout, 0, {}
    while i < len(data):
        nl = data.find(b"\n", i)
        if nl < 0:
            break
        head = data[i:nl].split()
        if len(head) < 3 or not head[2].isdigit():
            break
        size = int(head[2])
        out[head[0].decode()] = data[nl + 1:nl + 1 + size].decode("utf-8", "replace")
        i = nl + 1 + size + 1
    return out


def _uf_one(rel, text):
    """单文件 → {"sites": [...], "bad": bool}（解析失败算 bad，不当「没有实现」）。"""
    if "while" not in text:          # 预筛：无 while 不可能有找根循环，省掉 90% 的 AST
        return {"sites": [], "bad": False}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, UnicodeDecodeError, ValueError):
        return {"sites": [], "bad": True}
    frag = []
    _uf_collect(tree, [], frag)
    return {"sites": [{"func": f["func"], "line": f["line"]} for f in frag], "bad": False}


def uf_scan(index=False) -> tuple:
    """→ (sites, failed)。`failed` 是解析失败的文件清单：
    扫描失败不能伪装成「这里没有实现」，那会让总数悄悄变少还判绿。"""
    global _UF_INDEX_CACHE
    if index and _UF_INDEX_CACHE and _UF_INDEX_CACHE[0] == str(HERE):
        return _UF_INDEX_CACHE[1]
    out, failed = [], []
    if index:
        # 2026-12-15：原来每次提交都 `cat-file --batch` 把全仓 blob 灌一遍再逐个 AST，6s。
        # 改成「只问名单+sha，内容按 sha 命中缓存」：sha 没变就是没改，连读都不读。
        from infrastructure.ci import gate_cache
        recs = uf_index_records()
        if recs is None:
            return [], ["<git index 不可用>"]
        miss = []
        for rel, sha in recs:
            hit = gate_cache.facts_get("uf_sites", rel, (sha,))
            if hit is None:
                miss.append((rel, sha))
                continue
            out += [dict(site=rel, **site) for site in hit["sites"]]
            if hit["bad"]:
                failed.append(rel)
        texts = uf_fetch_texts(sorted({sha for _, sha in miss}))
        for rel, sha in miss:
            text = texts.get(sha)
            if text is None:
                failed.append(rel)          # 取不到内容 ≠ 这里没有实现
                continue
            one = _uf_one(rel, text)
            gate_cache.facts_put("uf_sites", rel, (sha,), one)
            out += [dict(site=rel, **site) for site in one["sites"]]
            if one["bad"]:
                failed.append(rel)
        gate_cache.facts_flush()
        out.sort(key=lambda r: (r["site"], r["func"]))
        if _UF_INDEX_CACHE is None or _UF_INDEX_CACHE[0] != str(HERE):
            _UF_INDEX_CACHE = (str(HERE), (out, failed))
        return out, failed
    else:
        from rigcheck_util import iter_files
        pair = []
        for p, _ in iter_files(HERE):
            rel = p.relative_to(HERE).as_posix()
            if any(seg in UF_SKIP for seg in rel.split("/")):
                continue
            pair.append((rel, p.read_text(encoding="utf-8", errors="replace")))
    for rel, text in pair:
        if "while" not in text:          # 预筛：无 while 不可能有找根循环，省掉 90% 的 AST
            continue
        try:
            with warnings.catch_warnings():      # 库里 `'\p'` 这类坏转义会喷 SyntaxWarning
                warnings.simplefilter("ignore")
                tree = ast.parse(text)
        except (SyntaxError, UnicodeDecodeError, ValueError):
            failed.append(rel)
            continue
        frag = []
        _uf_collect(tree, [], frag)
        out += [dict(site=rel, func=f["func"], line=f["line"]) for f in frag]
    out.sort(key=lambda r: (r["site"], r["func"]))
    if index:
        _UF_INDEX_CACHE = (str(HERE), (out, failed))   # 键带 HERE：测试会换仓库根，别串味
    return out, failed


def uf_load(index=False) -> dict:
    """`index=True` 读暂存区那份台账（提交判词必须对着要提交的快照）。"""
    raw = None
    if index:
        raw = _uf_git(["show", ":" + UF_LEDGER.name])
    if raw is None:
        if not UF_LEDGER.is_file():
            return {"sites": [], "notes": {}}
        raw = UF_LEDGER.read_text(encoding="utf-8")
    return json.loads(raw)


def uf_key(site: str, func: str) -> str:
    return f"{site}::{func}"


def uf_check(sites, doc, failed=()) -> tuple:
    """→ (errors, infos)。错误 = 硬红：
    未登记 / 已迁回潮 / 消失未记账 / 重复登记 / 解析失败。
    提醒 = 行号漂移（不阻断，`write` 一次同步）。"""
    notes, err, info = doc.get("notes", {}), [], []
    seen = {uf_key(s["site"], s["func"]) for s in sites}
    old, dup = {}, []
    for s in doc.get("sites", []):
        k = uf_key(s["site"], s["func"])
        if k in old:
            dup.append(k)
        old[k] = s["line"]
    for f in failed:
        err.append(f"解析失败：{f}（扫描失败不能当 0 站点，先修语法）")
    # 跨语言例外（浏览器侧实现）：Python 扫描看不见，它们的「还在不在」也必须有人管，
    # 否则文件被删了、账上仍写着 exception，等于又一次死账。
    for ent in doc.get("non_python", []):
        f = ent.get("file", "")
        if not f or not (HERE / f).is_file():
            err.append(f"例外文件不存在：{f}（non_python 登记不能悬空）")
        for req in ("language", "key_space", "status", "why", "reference"):
            if not ent.get(req):
                err.append(f"例外登记缺字段：{f} 缺 {req}")
    for k in sorted(set(dup)):
        err.append(f"重复登记：{k}（sites 里有两条同身份，write 重算一次）")
    for s in sites:
        k = uf_key(s["site"], s["func"])
        if k not in notes:
            err.append(f"未登记：{k}:{s['line']}（新实现，先在 notes 写归属）")
        elif k in old and old[k] != s["line"]:
            info.append(f"行号漂移：{k} {old[k]} → {s['line']}（--uf-ledger write 刷新）")
    for k, v in notes.items():
        if v.get("status") == "migrated":
            if k in seen:
                err.append(f"已迁回潮：{k}（notes 标 migrated，实现还在）")
        elif k not in seen:
            err.append(f"消失未记账：{k}（盘上已无实现，状态仍 {v.get('status')}）")
    # 改名提示：同一文件里「旧键没了 + 新键出现」最常见的原因是函数改名/搬家，
    # 这时不该新登记一条、留一条死账，而应把 notes 键迁过去。
    lost = {k.split("::", 1)[0] for k in notes if k not in seen
            and notes[k].get("status") != "migrated"}
    new = {s["site"] for s in sites if uf_key(s["site"], s["func"]) not in notes}
    for site in sorted(lost & new):
        info.append(f"疑似改名/搬家：{site}（旧键消失且新键未登记，改 notes 键而不是新开一条）")
    return err, info


def uf_stats(sites, doc) -> str:
    """迁移完成度读数：`pending`（有计划保留）与 `unregistered`（未经授权）分开计。"""
    notes = doc.get("notes", {})
    by = {st: [k for k, v in notes.items() if v.get("status", "pending") == st]
          for st in UF_STATUS}
    active = {uf_key(s["site"], s["func"]) for s in sites}
    unreg = sorted(active - set(notes))
    err, info = uf_check(sites, doc)
    rows = [("active（盘上实现）", len(sites)), ("pending（待迁，有计划）", len(by["pending"])
            + len(by["pending-batchcopy"]) + len(by["pending-uv"]) + len(by["pending-key"]))]
    rows += [(f"  · {UF_HEAD[st]}", len(by[st])) for st in UF_STATUS
             if st.startswith("pending")]
    rows += [("migrated（已迁留档）", len(by["migrated"]),
              ), ("exception（登记例外）", len(by["exception"]))]
    rows += [("exception（跨语言登记）", len(doc.get("non_python", []))),
             ("unregistered（未授权）", len(unreg)), ("stale（死账）", len(err))]
    out = ["| 指标 | 数 |", "|---|---|"] + [f"| {n} | {c} |" for n, c in rows]
    if unreg:
        out += ["", "未登记："] + [f"  - {k}" for k in unreg]
    return "\n".join(out)


def uf_write(sites, doc) -> int:
    doc["sites"] = sites                    # 行号唯一载体
    doc.setdefault("notes", {})
    doc["_doc"] = ("并查集站点台账真源：`sites` 由 `python3 dupfunc_scan.py --uf-ledger write` "
                   "现算（全仓行号只存这里，别抄进文档）；`notes` 是人工语义归属，"
                   "按 `文件::外层.内层` 键，扫描不覆盖。")
    write_json(UF_LEDGER, doc, indent=1, newline=True)
    return 0


def uf_render(sites, doc) -> str:
    """渲染文档块：只写 `文件::函数`，不写行号（行号在 JSON，挪行不动文档）。"""
    notes = doc.get("notes", {})
    have = {uf_key(s["site"], s["func"]) for s in sites}
    lines = [f"共 **{len(sites)}** 站点 / **{len({s['site'] for s in sites})}** 文件"
             f"（AST 现算；行号在 `_rigcheck/topo_uf_sites.json`）。"]
    for st in UF_STATUS:
        rows = []
        for k, v in sorted(notes.items()):
            if v.get("status", "pending") != st:
                continue
            if st != "migrated" and k not in have:
                continue
            rows.append("| `{}` | {} | {} | {} | {} | {} |".format(
                k, v.get("key_space", "—"), v.get("semantic", "—"),
                v.get("target_api", "—"), v.get("root_policy", "—"),
                v.get("output_policy", "—")))
        if not rows:
            continue
        lines += ["", f"### {UF_HEAD[st]}（{len(rows)}）", "",
                  "| 站点 | 键空间 | 连通语义 | 迁移目标 | 根策略 | 输出契约 |",
                  "|---|---|---|---|---|---|"] + rows
    return "\n".join(lines)


UF_BEGIN, UF_END = "<!-- uf-ledger -->", "<!-- /uf-ledger -->"


def uf_doc_text(path, index=False, *, required=False) -> str:
    """读文档正文：`index=True` 读该文件所属仓库的暂存区版本。

    台账工具在工具仓里跑，文档在主仓里——两个 git 仓，不能拿本仓 `git show` 去取。
    工作区与暂存区不一致时（改了没暂存），按暂存区判会误红，所以这种情况返回空串
    由调用方跳过比对，并在输出里说明。
    """
    p = Path(path)
    if not index:
        return p.read_text(encoding="utf-8") if p.is_file() else ""
    r = run_capture(git_argv(str(p.parent.resolve()), "rev-parse", "--show-toplevel"), env=_git_env())
    if r.returncode != 0:
        return p.read_text(encoding="utf-8") if not required and p.is_file() else ""
    root = Path(r.stdout.strip())
    indexed_path = p.parent.resolve() / p.name if required else p.resolve()
    rel = indexed_path.relative_to(root).as_posix()
    idx = run_capture(git_argv(str(root), "show", ":" + rel), env=_git_env())
    if idx.returncode != 0:
        return ""                            # 文档还没进 index：无从比对
    if required:
        return idx.stdout                   # CI 明确选 index，不混读工作区
    work = p.read_text(encoding="utf-8") if p.is_file() else ""
    if work and work != idx.stdout:
        return ""                            # 有未暂存修改：跳过，别拿两种版本互判
    return idx.stdout


def _uf_single_doc_block(src: str) -> bool:
    return src.count(UF_BEGIN) == src.count(UF_END) == 1 and src.index(UF_BEGIN) < src.index(UF_END)


def uf_doc_problem(path, text, index=False, *, required=False) -> str:
    """本地可选比对保留旧行为；CI 要求文档存在且只有一对有效标记。"""
    try:
        src = uf_doc_text(path, index, required=required)
    except (OSError, ValueError) as e:
        return f"读不到 {path}（{e}）"
    if required and not src:
        return f"文档不可用：{path}（需有可读正文{'; 从暂存区读取' if index else ''}）"
    if required and not _uf_single_doc_block(src):
        return f"文档块标记无效：{path}（应有唯一、有序的首尾标记）"
    if not src or UF_BEGIN not in src or UF_END not in src:
        return ""
    block = src.split(UF_BEGIN, 1)[1].split(UF_END, 1)[0].strip()
    if block != text.strip():
        return f"文档块过期：{path}（跑 --uf-ledger render --apply 刷新）"
    return ""


def uf_apply(path, text) -> bool:
    p = Path(path)
    src = p.read_text(encoding="utf-8")
    if not _uf_single_doc_block(src):
        print(f"× {path} 需要唯一、有序的 {UF_BEGIN} / {UF_END} 标记")
        return False
    head, rest = src.split(UF_BEGIN, 1)
    _, tail = rest.split(UF_END, 1)
    new = f"{head}{UF_BEGIN}\n{text}\n{UF_END}{tail}"
    if new == src:
        return True
    p.write_text(new, encoding="utf-8")
    return True


def uf_ledger(mode: str, apply_to=None, doc_path=None, index=False, *, require_doc=False) -> int:
    if require_doc and not doc_path:
        print("× 必须指定文档（--doc）")
        return 1
    sites, failed = uf_scan(index)
    doc = uf_load(index)
    if mode == "write":
        uf_write(sites, doc)
        print(f"topo_uf_sites.json：{len(sites)} 站点 / {len({s['site'] for s in sites})} 文件"
              + (f"；解析失败 {len(failed)}" if failed else ""))
        return 0
    if mode == "stats":
        print(uf_stats(sites, doc))
        return 0
    err, info = uf_check(sites, doc, failed)
    text = uf_render(sites, doc) if doc_path or mode == "render" else ""
    if doc_path:
        bad = uf_doc_problem(doc_path, text, index, required=require_doc)
        if bad:
            err.append(bad)
    for e in err:
        print("× " + e)
    src = "index" if index else "工作区"
    print(f"uf-ledger（{src}）：{len(sites)} 站点 / {len({s['site'] for s in sites})} 文件；"
          f"错误 {len(err)} / 漂移 {len(info)}")
    for i in info[:5]:
        print("  ~ " + i)
    if mode == "render":
        if apply_to:
            return 0 if uf_apply(apply_to, text) else 1
        print(text)
        return 0
    return 1 if err else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--min", type=int, default=2)
    ap.add_argument("--nested", action="store_true",
                    help="连嵌套函数一起收（站点记 文件::外层.内层）")
    ap.add_argument("--uf-ledger", choices=["write", "check", "render", "stats"],
                    help="并查集站点台账：write 现算行号入 JSON / check 判未登记与回潮 / "
                         "render 出文档块（配 --apply 写回）")
    ap.add_argument("--apply", help="render 的目标文档（需含 <!-- uf-ledger --> 标记）")
    ap.add_argument("--doc", help="check 时顺带比对的目标文档（块 != 现算即红）")
    ap.add_argument("--require-doc", action="store_true", help="文档和唯一、有序的生成块都不得缺失")
    ap.add_argument("--index", action="store_true",
                    help="读 git index 而不是工作区（提交判词对着要提交的快照）")
    a = ap.parse_args()

    if a.require_doc and a.uf_ledger != "check":
        ap.error("--require-doc 只用于 --uf-ledger check")
    if a.uf_ledger:
        return uf_ledger(a.uf_ledger, a.apply, a.doc, a.index, require_doc=a.require_doc)

    groups = defaultdict(list)
    bad = 0
    from rigcheck_util import iter_files
    for p, _ in iter_files(HERE):
        rel = p.relative_to(HERE)
        if any(part in SKIP for part in rel.parts):
            continue
        try:
            t = ast.parse(p.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            bad += 1
            continue
        if a.nested:
            for fn, path in walk_with_path(t):
                b = norm_body(fn)
                if len(b.splitlines()) < 2:
                    continue
                h = text_digest(b, "sha1", short=12)
                groups[(path, h)].append(f"{rel}::{path}")
        else:
            for n in t.body:
                if isinstance(n, ast.FunctionDef):
                    b = norm_body(n)
                    if len(b.splitlines()) < 2:      # 一行工具不收
                        continue
                    h = text_digest(b, "sha1", short=12)
                    groups[(n.name, h)].append(str(rel))

    hoisted = set()
    _unparsed = []          # 解析失败不许静默：算 hoisted 集时漏文件会让 HOISTED/OPEN 判反
    for src in ("core", "riglib.py"):
        q = HERE / src
        if q.is_file():
            try:
                t = ast.parse(q.read_text(encoding="utf-8"))
                hoisted |= {n.name for n in ast.walk(t) if isinstance(n, ast.FunctionDef)}
            except (SyntaxError, UnicodeDecodeError, ValueError) as e:
                _unparsed.append(f"{src}: {type(e).__name__}")
        elif q.is_dir():
            for f in q.glob("*.py"):
                try:
                    t = ast.parse(f.read_text(encoding="utf-8"))
                    hoisted |= {n.name for n in ast.walk(t) if isinstance(n, ast.FunctionDef)}
                except (SyntaxError, UnicodeDecodeError, ValueError) as e:
                    _unparsed.append(f"{f.name}: {type(e).__name__}")
    if _unparsed:
        print(f"! hoisted 集少算了 {len(_unparsed)} 个文件（解析失败）：{', '.join(_unparsed[:5])}",
              file=sys.stderr)

    rows = []
    for (name, h), files in groups.items():
        if len(files) < a.min:
            continue
        short = name.rsplit(".", 1)[-1] if a.nested else name
        rows.append(dict(func=name, n=len(files), hash=h, files=files,
                         status="HOISTED" if short in hoisted else "OPEN"))
    rows.sort(key=lambda r: (-r["n"], r["func"]))

    open_n = sum(1 for r in rows if r["status"] == "OPEN")
    print(f"DUPFUNC groups={len(rows)} open={open_n} hoisted={len(rows)-open_n} parse_fail={bad}")
    for r in rows[:25]:
        tag = r["status"]
        print(f"  {tag:<8s} {r['func']:<34s} n={r['n']}  {', '.join(r['files'][:4])}")

    if a.json:
        write_json(a.json, rows, indent=1)
        print("written", a.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
