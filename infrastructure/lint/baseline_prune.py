# -*- coding: utf-8 -*-
"""baseline_prune.py — 基线「剪枝」实现：把已消失/已缩小的存量额度从基线源码删掉。

从 toollint.py 抽出：这是**纯源码变换 + 基线对账**，不应和门禁调度/渲染混在一个 4k 行入口里。
只剪不增：不新增任何额度；写盘前 compile 校验，计划了却没剪到必须报 rc=2。
"""
from __future__ import annotations

import os as _path_os, sys as _path_sys
_path_sys.path.insert(0, _path_os.path.dirname(_path_os.path.dirname(_path_os.path.dirname(_path_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import importlib
import json
import os
import re
from collections import Counter
from pathlib import Path


def prune_text(src: str, block, key: str, value):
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
    import toollint as _tl
    got = _tl.check_reports_root_growth(root)
    if got is None:          # 单独 checkout 工具仓时没有 reports/，无件可诊
        print("triage：无 reports/（跳过）")
        return 0
    added, _gone = got
    rep = _tl.reports_root(_tl.effective_tool_root(root))   # 单源（tests/test_reports_root 钉：不许裸拼）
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
        tracked = _tl.run_capture(_tl.git_argv(str(rep), "ls-files", "--error-unmatch", name)).returncode == 0
        tgt = dest / name
        if tracked:
            _tl.git_run(str(rep), "mv", name, str(tgt.relative_to(rep)), check=True)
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
    base = TOOL_REPO_ROOT / "infrastructure" / "ci" / "reports_root_baseline.py"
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
        import registry as _registry
        scripts = set(_registry.script_stems(here, tracked_only=True))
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
        new, ok = prune_text(src, block, key, value)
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


