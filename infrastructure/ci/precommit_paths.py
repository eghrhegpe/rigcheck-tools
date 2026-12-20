#!/usr/bin/env python3
"""提交期旁路提醒：staged 路径是否都在本会话登记清单里（docs/1126 §十一）。

用法（放进 .git/hooks/pre-commit）：
    python3 _rigcheck/precommit_paths.py || exit 1

清单：仓库根 `.session_paths`（共享）与 `.session_paths.<会话>`（各写各的），
一行一个路径前缀（`*` 结尾表示目录前缀），**取并集**判定。
越界时打印具体路径；确认无误用 `SKIP_PRECOMMIT=1 git commit ...` 放行。
没有清单时不拦，但会打一行「未启用」——否则「闸没装」「闸没触发」「闸被跳过」
在终端上是同一个结局，事后读不出来（2026-12-08 两个仓都没有清单，闸整天形同虚设）。
不做运行期 git 锁，也不改索引——只提示，决定权在人。

2026-12-11 改成多文件：单文件是**覆盖写**——两路会话同时开，后写的把先写的整张清单
换掉，闸看着在工作、实际只记得一个人（当天实测被 `git add -A` 连吞两批：`47bf40b`
收了 13 个文件、`d436b9d` 收了 2 个，message 里一个字没提）。一人一份后，
并集内放行、并集外拦下，正好是「别人的文件被扫进我的提交」这个形状。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__)))))
from proc_io import read_jsonl, run_capture, git_argv, py_argv  # noqa: E402
from paths_hash import text_digest  # noqa: E402  摘要唯一实现
import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

LIST_NAME = ".session_paths"
LIST_GLOB = ".session_paths*"


def _staged_by_tree_compare(repo: str) -> list:
    """不读 blob 的暂存集：index 的 (mode, oid, path) 与 HEAD 树逐项比。

    `git diff --cached` 要对同名路径做内容级判断（rename 检测），一旦某个 blob 读不出来
    就整条失败；这里只比树项，够回答「哪些路径进了这次提交」。
    """
    idx = run_capture(git_argv(repo, "ls-files", "-s", "-z"))
    head = run_capture(git_argv(repo, "ls-tree", "-r", "-z", "HEAD"))
    if idx.returncode != 0:
        raise RuntimeError(f"git ls-files 失败（rc={idx.returncode}）：{(idx.stderr or '').strip()}")
    if head.returncode != 0:
        # 只有「还没有第一个提交」（unborn HEAD）才允许把整份 index 当新增；
        # 其它原因取不到 HEAD 就必须报错——否则一次临时故障会把整仓文件报成越界，
        # 人只会学会 SKIP（2026-12-18 实测踩到，误报了两百多行）。
        probe = run_capture(git_argv(repo, "rev-parse", "--verify", "HEAD"))
        if probe.returncode == 0:
            raise RuntimeError(f"git ls-tree HEAD 失败（rc={head.returncode}）："
                               f"{(head.stderr or '').strip()}")
        return [row.split("\t", 1)[1] for row in idx.stdout.split("\0") if "\t" in row]
    cur = {}
    for row in idx.stdout.split("\0"):
        if not row:
            continue
        meta, _, path = row.partition("\t")
        bits = meta.split()
        if len(bits) >= 2:
            cur[path] = (bits[0], bits[1])
    base = {}
    for row in head.stdout.split("\0"):
        if not row:
            continue
        meta, _, path = row.partition("\t")
        bits = meta.split()
        if len(bits) >= 3:
            base[path] = (bits[0], bits[2])
    out = [p for p, v in cur.items() if base.get(p) != v]
    out += [p for p in base if p not in cur]
    return sorted(set(out))


def staged_paths(repo: str) -> list:
    """暂存区路径名列表（NUL 分隔）。**只要名字，不需要内容**。

    2026-12-18 实测：hook 里 `git commit --only` 的临时索引会报
    `unable to read <blob>`（同一命令在 hook 外、以及用真实索引副本都正常），
    连带 `git status` 也失败。这里退到「index 树项 vs HEAD 树项」逐项比：
    判据是同一件事（哪些路径进了这次提交），但完全不碰 blob。
    """
    r = run_capture(git_argv(repo, "diff", "--cached", "--name-only", "-z"))
    if r.returncode == 0:
        return [p for p in r.stdout.split("\0") if p]
    why = (r.stderr or "").strip()
    print(f"[precommit] 注意：`git diff --cached` 读不了（rc={r.returncode}：{why}），"
          f"已退回 index/HEAD 树项比对（同一判据，不读 blob）")
    return _staged_by_tree_compare(repo)


def allowed_prefixes(path: str) -> list:
    """一文件一行；`#` 开头是注释。

    BOM 与 CRLF 都要吃干净：Windows 上存的清单若带 BOM，第一条前缀会变成
    `\\ufeffmine.py`，永远匹配不上——闸不会报错，只会**默默把这条当没写**，
    于是「明明写了却被拦」。`utf-8-sig` 去 BOM，`strip()` 去 `\\r`。
    """
    try:
        with open(path, encoding="utf-8-sig") as f:
            return [ln.strip().lstrip("\ufeff") for ln in f
                    if ln.strip() and not ln.strip().startswith("#")]
    except FileNotFoundError:
        return []


def session_path_lists(repo: str) -> dict:
    """仓库根的清单 → {会话名: [前缀…]}。

    `.session_paths` ⇒ "shared"；`.session_paths.<x>` ⇒ x。
    空文件/全注释的清单不算一份（否则建个空文件就把所有人的提交堵死）。
    目录名长得像清单的（`.session_paths.d/`）不算一份——那是放模板/日志的地方。
    """
    out = {}
    for name in sorted(os.listdir(repo)):
        if not name.startswith(LIST_NAME):
            continue
        p = os.path.join(repo, name)
        if not os.path.isfile(p):
            continue
        owner = "shared" if name == LIST_NAME else name[len(LIST_NAME):].lstrip(".")
        pre = allowed_prefixes(p)
        if pre:
            out[owner or "shared"] = pre
    return out


def _match(path: str, prefixes: list) -> bool:
    """清单里 `*` 结尾按前缀比，其余按整条相等。

    只有**结尾**的 `*` 是通配：`docs/*` 匹配 `docs/a/b.md`。
    中间的 `*`（`docs/*.md`）按字面比——不认 glob 是故意的：路径闸只回答
    「这条是不是我的」，认全 glob 只会让「为什么没拦住」变成一门玄学。
    """
    for a in prefixes:
        if a.endswith("*"):
            if path.startswith(a[:-1]):
                return True
        elif path == a:
            return True
    return False


def violations(cached: list, allow: list) -> list:
    """不在清单内的 staged 路径。"""
    return [p for p in cached if not _match(p, allow)]


def claimed_by_others(cached: list, lists: dict, me: str) -> list:
    """被**别人**认领了的 staged 路径 → [(路径, 认领人…)]。

    用于「身份名没登记」那一档：比严格档松、比并集档紧。没登记的人自己新加的文件
    没人认领 → 放行；别的会话登记过的路径 → 一律拦。正好是「被扫进提交」的形状，
    又不会因为一个拼错的身份名把人家所有提交堵死（堵死的结果是所有人学会 SKIP）。
    """
    out = []
    for p in cached:
        owners = [o for o, pre in lists.items() if o != me and _match(p, pre)]
        if owners:
            out.append((p, ",".join(sorted(owners))))
    return out


def _as_text(x) -> str:
    """条目 → 文本。路径 + 归属的二元组常见（互扫越界），这里统一收口。"""
    if isinstance(x, (tuple, list)):
        return " ".join(str(i) for i in x)
    return str(x)


def _log_skip(repo: str, reason: str, paths: list) -> None:
    """把 SKIP_PRECOMMIT=1 放行的事件写进 .git/precommit_skips.log（本地审计用）。

    为什么：闸被跳过时，提交树里看不到痕迹，事后无法区分「闸没触发」和「闸被跳过」。
    日志不进库、不带路径以外信息；测试用 `PRECOMMIT_SKIP_LOG=/tmp/x.log` 重定向，避免污染真账。
    """
    try:
        gd = run_capture(git_argv(repo, "rev-parse", "--git-dir")).stdout.strip()
        if not gd:
            return
        log = os.environ.get("PRECOMMIT_SKIP_LOG") or os.path.join(repo, gd, "precommit_skips.log")
        with open(log, "a", encoding="utf-8") as f:
            # 条目可能是 (路径, 归属) 二元组（互扫越界那种），一律按字符串落，别让日志函数
            # 自己抛 TypeError 把整条闸打成 ERROR（2026-12-15 实测：提交期 tests 报
            # `TypeError: sequence item 0: expected str instance, tuple found`，卡在 import 期）。
            f.write("%s | %s | %s\n" % (datetime.datetime.now().isoformat(timespec="seconds"),
                                        reason, ",".join(_as_text(x) for x in paths[:12])))
    except OSError as e:
        # 日志写不进不影响判定，但要留痕，别把「没记」与「记失败」混成一种
        sys.stderr.write("[precommit] 跳过日志写不进（%s）\n" % e)


SKILL_ENTRY_PATHS = (".agents/skills/", "AGENTS.md")


def _entry_neg_re():
    """禁令句正则的唯一口径：直接用 entry_check.NEG_RE（别在钩子里另抄一份）。"""
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from infrastructure.docs import entry_check
    return entry_check.NEG_RE


def _staged_renames(repo: str) -> dict:
    """staged 重命名的 `{新路径: 旧路径}`（`git mv` 的 R 状态通常不带改名行）”。"""
    r = run_capture(git_argv(repo, "diff", "--cached", "-M", "-z", "--name-status",
                             "--diff-filter=R"))
    toks = [t for t in (r.stdout or "").split("\0") if t != ""]
    out = {}
    i = 0
    while i < len(toks):
        st = toks[i]; i += 1
        if st[:1] != "R" or i + 1 >= len(toks):
            break
        old, new = toks[i], toks[i + 1]; i += 2
        out[new] = old
    return out


def _added_lines(repo: str, path: str, old: str | None = None) -> list:
    """单个 staged 文件的 `+` 行（带新文件行号）。-U0 只给变化行，够判「本次引入」。

    重命名同时传旧路径让 git 配对，避免只给新路径时整份旧文件被当成新增行。
    """
    paths = [path] + ([old] if old else [])
    r = run_capture(git_argv(repo, "diff", "--cached", "-M", "-U0", "--no-color", "--", *paths))
    out, lineno = [], None
    for ln in (r.stdout or "").splitlines():
        if ln.startswith("@@"):
            try:
                lineno = int(ln.split("+", 1)[1].split(",")[0].split(" ")[0])
            except (IndexError, ValueError):
                lineno = None
            continue
        if ln.startswith("+++") or not ln.startswith("+"):
            continue
        out.append((lineno, ln[1:]))
        if lineno is not None:
            lineno += 1
    return out


def skills_entry_gate(repo: str, cached: list) -> tuple[bool, str]:
    """staged 的 skill / AGENTS 新增行是否引入禁令句（E10/E12 的「只判本次」版，D7-7a）。

    为什么不跑全量 `entry_check`（8.4s）：E12 是**全仓累计数**，今天存量 63 句，
    接成全量闸等于「任何人改任何 skill 都被拦，直到别人把存量清零」——那不是闸，
    是逼所有人 SKIP_PRECOMMIT。判据改成「本次 staged 新增行里的禁令句」：
    存量不拦（那是既有债，由 19:30 报文记账）、新增必拦（这是本次能改的）。
    正则只认 `entry_check.NEG_RE` 一处口径，别在钩子里另抄。
    """
    if os.environ.get("PRECOMMIT_GATE", "fast") == "off":
        return False, ""
    hits = []
    neg = None
    olds = _staged_renames(repo)
    for p in cached:
        if not (p.startswith(SKILL_ENTRY_PATHS[0]) or p == SKILL_ENTRY_PATHS[1]):
            continue
        if not p.endswith((".md", ".markdown")):
            continue
        if neg is None:
            neg = _entry_neg_re()
        for lineno, text in _added_lines(repo, p, olds.get(p)):
            if neg.search(text):
                hits.append(f"{p}:{lineno if lineno else '?'}  {text.strip()[:110]}")
    if not hits:
        return False, ""
    return True, ("本次 staged 在 skill/AGENTS 里新增了 %d 句禁令（E10/E12 判据，存量不在本闸拦）：\n"
                  % len(hits)) + "\n".join("  + " + h for h in hits[:8])


DOC_LINT_PATHS = ("docs/", "AGENTS.md")
DOC_LINT_ROOT_FILES = ("AGENTS.md", "ACTIVE.md", "README.md", "REPO_MAP.md", "llms.txt")


def _is_doc_lint_target(p: str) -> bool:
    """docs_lint --staged 能判的现役文本（与 docs_lint._staged_md 口径对齐）。"""
    if p in DOC_LINT_ROOT_FILES:
        return True
    return p.endswith((".md", ".markdown")) and (
        p.startswith("docs/") or p.startswith(".agents/skills/"))


def docs_lint_gate(repo: str, cached: list) -> tuple[bool, str]:
    """本次 staged 的 docs/AGENTS md 是否带坏引用（D7-7b，约 0.7s）。

    只跑文件局部判据（docs_lint.py --staged）：头部四行、引用存在性、裸编号歧义、
    死证据指针、新增文档未进 INDEX。全局项（编号唯一/INDEX 双向收录/README 表格/
    auto 生成块）不进本闸——它们大多由并行会话与 `table --write` 共同决定，
    拿它们拦单人提交就是误伤（7a 的 E12 全量闸同一个坑）。
    """
    if os.environ.get("PRECOMMIT_GATE", "fast") == "off":
        return False, ""
    hit = [p for p in cached if _is_doc_lint_target(p)]
    if not hit:
        return False, ""
    lint = os.path.join(repo, "_rigcheck", "infrastructure", "docs", "docs_lint.py")
    if not os.path.exists(lint):
        return False, ""
    r = run_capture(py_argv(lint, repo, "--staged"), cwd=repo)
    if r.returncode == 0:
        return False, ""
    return True, (r.stdout or "") + (r.stderr or "")


def term_lint_gate(repo: str, cached: list) -> tuple[bool, str]:
    """术语歧义闸：本次 staged 的 md「+」行里有裸「岛」/裸 canonical/旧别名「指针件」就拦（017/1069）。

    只判新增行（term_lint.py --staged），存量基线不连坐；引用旧词用「」/反引号/围栏代码块即可。
    关：TERM_GATE=off。
    """
    if os.environ.get("TERM_GATE", "staged") == "off":
        return False, ""
    if not any(p.endswith((".md", ".markdown")) for p in cached):
        return False, ""
    tool = os.path.join(repo, "_rigcheck", "infrastructure", "lint", "term_lint.py")
    if not os.path.exists(tool):
        return False, ""
    r = run_capture(py_argv(tool, repo, "--staged"), cwd=repo)
    if r.returncode == 0:
        return False, ""
    return True, (r.stdout or "") + (r.stderr or "")


def _script_in_scope(repo: str, rel: str) -> bool:
    """规范脚本：根级 / 族目录 / architecture.json 声明层 / tests/test_*.py（__init__.py 不算）。

    2026-12-20：旧实现只认根级与声明层（infrastructure/diagnostics/tools/workflows），
    族目录（anim/ bind/ uv/ skirt/…）下的脚本改动不会触发 toollint --fast——分类后
    提交期增量闸对大部分脚本再次失明。族目录判定与 registry.script_paths 同源。
    """
    if not rel.endswith(".py") or rel.endswith("/__init__.py") or rel == "__init__.py":
        return False
    if "/" not in rel:
        return True
    if rel.startswith("tests/") and Path(rel).name.startswith("test_"):
        return True
    parts = rel.split("/")
    if len(parts) >= 2 and Path(rel).name.startswith(parts[0] + "_"):
        return True
    root = Path(repo)
    fams = set()
    try:
        import registry
        fams = {d.name for d in registry.family_dirs(root, include_partial=True)}
    except Exception:  # noqa: BLE001 - 工具仓旧快照可能没有 registry，退回声明层判定
        fams = set()
    if parts[0] in fams:
        return True
    mf = root / "architecture.json"
    try:
        data = json.loads(mf.read_text(encoding="utf-8")) if mf.is_file() else {}
        layers = data.get("layers", {})
        if not isinstance(layers, dict):
            return False
        roots = {n for n, spec in layers.items()
                 if isinstance(n, str) and isinstance(spec, dict) and spec.get("scripts", True)}
        return parts[0] in roots
    except (OSError, ValueError):
        return False


def toollint_gate(repo: str, cached: list) -> tuple[bool, str]:
    """本次 staged 有**根级或声明层**脚本改动时跑 `toollint --fast`（D7-7c，实测约 2.9s）。

    只在工具仓形态生效（`<repo>/toollint.py` 存在）：主仓里 `_rigcheck` 被 ignore，
    工具改动不会进主仓 index；主仓钩子走的是 `$root/_rigcheck/precommit_paths.py`，
    此时 `<repo>/toollint.py` 不存在 → 本闸自动跳过（别把它当「装了没跑」）。
    `--fast` 自己只判本次 staged：(新件未收编 / stdio 兜底 / 退出码 / test 退出码 /
    死兜底 / 多边形扇 / 原子临时名 / 静默吞异常 / 写死资产名 / 横幅可见)，且行级判据
    只认本次新增行——改老文件一行不会被那文件的历史违规连坐。
    """
    if os.environ.get("PRECOMMIT_GATE", "fast") == "off":
        return False, ""
    tool = os.path.join(repo, "toollint.py")
    if not os.path.exists(tool):
        return False, ""
    if not any(_script_in_scope(repo, p) for p in cached):
        return False, ""
    r = run_capture(py_argv(tool, "--fast"), cwd=repo)
    if r.returncode == 0:
        return False, ""
    return True, (r.stdout or "") + (r.stderr or "")


def docs_block_stale(repo: str, cached: list) -> tuple[bool, str]:
    """生成块（016 工具索引 / INDEX 全量表）提交前是否过期。

    只在 staged 触及工具脚本或索引路径时跑（`table --check` 约 15s，不拖每次提交）。
    2026-12-08 加：并行会话新增脚本不刷 016，红项会一直挂着（docs/016 就这样过期）。
    """
    if not os.path.exists(os.path.join(repo, "docs", "_archive", "INDEX.md")):
        return False, ""
    touch = any((p.startswith("_rigcheck/") and p.endswith(".py"))
                or p.startswith("docs/016-") or p in ("docs/_archive/INDEX.md", "docs/README.md")
                for p in cached)
    if not touch:
        return False, ""
    # 只动了脚本（根级 *.py / _rigcheck/*.py）时，生成块里只可能变这三块：
    # tool-index（脚本清单）与两处 tool-count（计数）。收窄后 59.6s → 11.8s（2026-12-15 实测），
    # 且不会漏判——全量扫描留给「staged 里有 docs」的提交。
    only_scripts = all(p.endswith(".py") and ("/" not in p or p.startswith("_rigcheck/"))
                       for p in cached)
    args = py_argv(os.path.join(repo, "_rigcheck", "run.py"), "table", "--staged")
    if only_scripts:
        args += ["--only", "tool-index,tool-count,tool-count-short"]
    r = run_capture(args, cwd=repo)
    if r.returncode == 0:
        return False, ""
    return True, (r.stdout or "") + (r.stderr or "")



def _claims_archived_refs(repo: str, new_archived: list) -> list:
    """本次新搬进 docs/_archive/ 的 md，是否被某条 ACTIVE 结论按旧路径 docs/<名> 当证据引用。

    返回 [(claim_id, 旧路径, 新路径)]；只读，不跑子进程、不要求 claim_ledger.py 在盘。
    """
    import json
    cf = os.environ.get("CLAIMS_FILE") or os.path.join(repo, "docs/claims/claims.jsonl")
    if not new_archived or not os.path.exists(cf):
        return []
    names = {os.path.basename(p) for p in new_archived}
    out = []
    try:
        for r in read_jsonl(cf, skip_comments=True, skip_bad=True):
            if not isinstance(r, dict) or r.get("status") != "ACTIVE":
                continue
            for e in r.get("evidence") or []:
                if not isinstance(e, str) or not e.startswith("docs/"):
                    continue
                base = os.path.basename(e)
                if base in names and not os.path.exists(os.path.join(repo, e)):
                    out.append((r.get("id", "?"), e, "docs/_archive/" + base))
    except OSError:
        return []
    return out


def claim_gate(repo: str, cached: list) -> tuple[bool, str]:
    """结论台账闸：只有本次 staged 动了 `docs/claims/claims.jsonl` 才跑，跑错就拦。

    为什么单独一道：台账错的方式不是"文件坏了"，是**口径漂移 / 依赖已撤仍在 ACTIVE /
    极值没给空间分布**——这些在正文里看不出来，只有 check 能看出来（docs/1126 §二十.152）。
    只在台账被改动时触发，所以并行会话提交别的文件不会因为它被拦（已入账的错误台账
    仍是错的，但那属于上一次提交的责任，不该让无关提交一起卡住——要全库强拦就设
    CLAIMS_GATE=always）。

    关：CLAIMS_GATE=off；只查这一次：CLAIMS_GATE=staged（默认）。
    """
    mode = os.environ.get("CLAIMS_GATE", "staged")
    if mode == "off":
        return False, ""
    rel = "docs/claims/claims.jsonl"
    if mode != "always" and rel not in cached:
        # 2026-12-17 补：归档搬家也要触发——12-17 把 904–912 搬进 docs/_archive/ 后，
        # claims.jsonl 没被改，staged 模式整段不跑，12 条证据路径悄悄失效（29 处缺证里 12 处）。
        # 只认「本次 staged 新进 docs/_archive/ 的文档被某条 ACTIVE 结论按旧路径 docs/<名> 引用」。
        new_arch = [p for p in cached if p.startswith("docs/_archive/") and p.endswith(".md")]
        refs = _claims_archived_refs(repo, new_arch)
        if refs:
            lines = "\n".join(f"  - {cid}: {old} → {new}" for cid, old, new in refs)
            return True, (
                f"归档搬家后 {len(refs)} 条 ACTIVE 结论的证据仍指向旧路径：\n{lines}\n"
                f"修：改 `docs/claims/claims.jsonl` 的 evidence 为 `docs/_archive/...` 后一起提交"
                f"（急用 SKIP_PRECOMMIT=1；整体关：CLAIMS_GATE=off）")
        return False, ""
    f = os.environ.get("CLAIMS_FILE") or os.path.join(repo, rel)
    if not os.path.exists(f):
        if mode == "always":
            return False, ""
        return True, f"台账不见了：{f}（staged 里删了 claims.jsonl？撤回请改 status，不要删行）"
    tool = os.path.join(repo, "_rigcheck", "infrastructure", "docs", "claim_ledger.py")
    if not os.path.exists(tool):
        return False, ""
    r = run_capture(py_argv(tool, "check", "--file", f), cwd=repo)
    if r.returncode == 0:
        return False, ""
    return True, (r.stdout or "") + (r.stderr or "")


def _note_once(repo: str, text: str) -> None:
    """同一条提示：该仓库首次出现时打印，之后只落日志（把「安静」与「失明」分开）。"""
    import time
    # 缓存根认两种布局：`main(repo=".")` 在工具仓里跑时 repo 已经是 `_rigcheck`，
    # 再拼一层会落到 `_rigcheck/_rigcheck/.gate_cache`（实测留下过这个空壳目录）。
    _base_root = repo if os.path.basename(os.path.abspath(repo)) == "_rigcheck" else os.path.join(repo, "_rigcheck")
    base = os.path.join(_base_root, ".gate_cache")
    os.makedirs(base, exist_ok=True)
    key = text_digest(os.path.abspath(repo), short=10)
    seen = os.path.join(base, f"path_gate_notice_{key}.seen")
    try:
        with open(os.path.join(base, "precommit_path_gate.log"), "a", encoding="utf-8") as f:
            f.write("%s repo=%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), os.path.abspath(repo), text))
    except OSError:
        pass
    if os.path.exists(seen):
        return
    print(f"[precommit] {text}（此提示每个仓库只打印一次，后续只记 .gate_cache/precommit_path_gate.log）")
    try:
        with open(seen, "w", encoding="utf-8"):
            pass
    except OSError:
        pass


def branch_note(repo: str) -> str:
    """HEAD 自上次提交后被 checkout 过 → 返回一行提示；否则空串。

    2026-12-11：两路会话在同一个工作区切分支（实测主仓跑到 sandbox/torpedo-chains），
    我的 ADR 提交落在了谁也没计划的分支上。这里只做「可见性」——切分支本身合法，拦不准，
    硬拦只会多一个逼人 SKIP 的红项。判据用 .git/logs/HEAD 的条目顺序，不依赖时钟。
    """
    try:
        with open(os.path.join(repo, ".git", "logs", "HEAD"), encoding="utf-8", errors="replace") as f:
            rows = [ln.rstrip("\n").split("\t", 1) for ln in f if "\t" in ln]
    except OSError:
        return ""
    last_commit = -1
    for i, (_, msg) in enumerate(rows):
        if msg.startswith("commit"):
            last_commit = i
    switched = ""
    for _, msg in rows[last_commit + 1:]:
        if msg.startswith("checkout: moving from "):
            switched = msg[len("checkout: moving from "):]
    if not switched:
        return ""
    return "[precommit] 注意：上次提交之后 HEAD 被切过分支（" + switched + "），本次提到的是当前分支。"


def main(repo: str = ".") -> int:
    note = branch_note(repo)
    if note:
        print(note)
    cached = staged_paths(repo)
    blocked, msg = skills_entry_gate(repo, cached)
    if blocked:
        print("[precommit] skill / AGENTS 本次新增了禁令句（E10/E12，存量不拦）：")
        print(msg.strip()[-900:])
        print("修：改成「应/须」正述；急用 SKIP_PRECOMMIT=1（会记 precommit_skips.log）。整体关：PRECOMMIT_GATE=off。")
        if os.environ.get("SKIP_PRECOMMIT") != "1":
            return 1
        _log_skip(repo, "entry_drift", cached)
    refbad, msg = docs_lint_gate(repo, cached)
    if refbad:
        print("[precommit] 本次 staged 的 docs/AGENTS 有坏引用（局部判据，存量不拦）：")
        print(msg.strip()[-700:])
        print("修：按上面每条改正文/改指针（新文档还要跑 table --write 收录）；"
              "急用 SKIP_PRECOMMIT=1（会记 precommit_skips.log）。整体关：PRECOMMIT_GATE=off。")
        if os.environ.get("SKIP_PRECOMMIT") != "1":
            return 1
        _log_skip(repo, "doc_refs", cached)
    termbad, msg = term_lint_gate(repo, cached)
    if termbad:
        print("[precommit] 本次新增正文有歧义术语（裸岛/裸canonical/指针件；存量不拦）：")
        print(msg.strip()[-700:])
        print("修：按上面每条改写成规范词；只是引用旧词就用「」或反引号包起来。"
              "急用 SKIP_PRECOMMIT=1（会记 precommit_skips.log）。整体关：TERM_GATE=off。")
        if os.environ.get("SKIP_PRECOMMIT") != "1":
            return 1
        _log_skip(repo, "term_ambiguous", cached)
    llbad, msg = toollint_gate(repo, cached)
    if llbad:
        print("[precommit] 本次 staged 的根级脚本有新件卫生问题（toollint --fast，存量不连坐）：")
        print(msg.strip()[-800:])
        print("修：按上面每条改；未收编的进 rigcheck_tools.TOOLS 或挂 run.py/被引用。"
              "急用 SKIP_PRECOMMIT=1（会记 precommit_skips.log）。整体关：PRECOMMIT_GATE=off。")
        if os.environ.get("SKIP_PRECOMMIT") != "1":
            return 1
        _log_skip(repo, "toollint_fast", cached)
    stale, msg = docs_block_stale(repo, cached)
    if stale:
        print("[precommit] 生成块过期（工具/索引变了但没刷表）：")
        print(msg.strip()[-600:])
        print("修：python _rigcheck/run.py table --write 后重新 git add；急用 SKIP_PRECOMMIT=1。")
        if os.environ.get("SKIP_PRECOMMIT") != "1":
            return 1
        _log_skip(repo, "stale_blocks", staged_paths(repo))
    claimbad, msg = claim_gate(repo, cached)
    if claimbad:
        print("[precommit] 结论台账 check 不过（口径漂移 / 依赖已撤 / 极值缺空间分布 / 证据缺失）：")
        print(msg.strip()[-900:])
        print("修：按上面每条改 docs/claims/claims.jsonl（撤回就标 status=WITHDRAWN 并填 superseded_by+note）；"
              "急用 SKIP_PRECOMMIT=1（会记 precommit_skips.log）。整体关：CLAIMS_GATE=off。")
        if os.environ.get("SKIP_PRECOMMIT") != "1":
            return 1
        _log_skip(repo, "claim_ledger", cached)
    lists = session_path_lists(repo)
    union = [p for pre in lists.values() for p in pre]
    if not union:
        # 没登记清单 = 路径范围闸不启用（避免空仓库/新克隆被拦）。
        # 但**不能静默**：2026-12-08 实测主仓与工具仓都没有 .session_paths，
        # 于是这道闸整天一次也没触发，而提交里不断扫进并行会话的文件——
        # 「闸没触发」「闸被跳过」「闸根本没装」是三种状态，事后要能分开读。
        # 「闸没触发 / 被跳过 / 根本没装」要能分开读，但**不许刷屏**（2026-12-08 用户反馈：
        # 每次提交都提示一遍等于噪音，人会开始无视它）。改为：控制台只提示一次，
        # 之后每次照旧落一行到 precommit_path_gate.log——状态仍可审计，只是不吵。
        _note_once(repo, f"未启用路径范围闸：仓库根没有 {LIST_NAME} / {LIST_NAME}.<会话>"
                         f"（本次只查生成块新鲜度；要启用就各写一份、一行一路径前缀）")
        return 0

    # 判据用**我这一份**，不是并集。并集只能回答「有没有人认领这条路」，
    # 回答不了「这条路是不是我的」——两路会话都登记时，并集会把 A 扫进 B 的文件照单放行
    # （2026-12-11 实测正控：A 提交里带 B 的 `theirs.py`，并集口径 rc=0，等于没闸）。
    #
    # 三档（从紧到松），每档都写明它到底拦得住什么：
    #   ① 身份已登记 → 只认自己那份（严格档）；
    #   ② 身份没登记（拼错/新会话）→ 只拦「别人认领的」（中档）；不能因为名字打错就把
    #      人家所有提交堵死——堵死的结果是所有人学会 SKIP，等于没闸；
    #   ③ 没报身份 → 并集（弱档），并显式说明拦不住互扫。
    me = os.environ.get("PRECOMMIT_SESSION", "").strip()
    cached_paths = staged_paths(repo)
    if me and me in lists:
        bad = violations(cached_paths, lists[me])
        basis = f"{LIST_NAME}.{me}"
        tier = 1
    elif me:
        bad = claimed_by_others(cached_paths, lists, me)
        basis = f"未登记的名字 {me!r}（只拦别人认领的路径）"
        tier = 2
    else:
        bad = violations(cached_paths, union)
        basis = "并集（未设 PRECOMMIT_SESSION，拦不住互扫）"
        tier = 3
    if not bad:
        return 0
    if os.environ.get("SKIP_PRECOMMIT") == "1":
        print(f"[precommit] 已按 SKIP_PRECOMMIT=1 放行，越界 {len(bad)} 条：")
        for p in bad:
            # 互扫档的条目是 (路径, 归属)：显示要带上归属，不然「谁认领了」这条线索丢了
            print(f"  - {_as_text(p)}" + (f"（认领：{p[1]}）" if isinstance(p, (tuple, list)) else ""))
        _log_skip(repo, "path_scope", bad)
        return 0
    if tier == 1:
        print(f"[precommit] staged 里有 {len(bad)} 条不在 {basis} 内（可能是并行会话的改动）：")
    else:
        print(f"[precommit] staged 里有 {len(bad)} 条按【{basis}】判越界：")
        print(f"  并集来自：{', '.join(sorted(lists))}")
    for p in bad:
        print(f"  - {_as_text(p)}" + (f"（认领：{p[1]}）" if isinstance(p, (tuple, list)) else ""))
    if tier == 2:
        print(f"  要收紧：把 {me!r} 写进清单名（{LIST_NAME}.{me}）。")
    elif tier == 1:
        print(f"  是你的就写进 {basis}；不是你的就 git restore --staged <路径>。")
    else:
        print(f"  要真拦互扫：export PRECOMMIT_SESSION=<你的名字>，并写一份 {LIST_NAME}.<你的名字>。")
    print("确认要一起提交：SKIP_PRECOMMIT=1 git commit ...（会记 precommit_skips.log）。")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
