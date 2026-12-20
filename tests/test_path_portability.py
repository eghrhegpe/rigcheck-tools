# -*- coding: utf-8 -*-
"""test_path_portability.py — 治理层两条「可移植性闸门」不许再绑死一台机器（R38-F10 / R38-F25）

**这两条的共同形状**：一条**为可移植性而设**的闸门，自己却把仓根写死成字面量；
或者扫描范围跟着 `--root` 走、**相对化基准不跟**。结果是换机/换盘后
「仓内绝对路径」全体漏检（或静默改错）——闸门在最需要它的时候不工作。

回归覆盖（都用**临时目录造一台假机器**，不碰真树）：

1. `toollint._repo_prefixes(root)` 从传入的 root 运行时算前缀，不是写死字面量；
2. `toollint.check_readout_abs_paths(root)` 在假仓根下抓得住「该仓的绝对路径」，
   且**不抓**另一个仓的绝对路径（仓外路径本就该保留绝对）；
3. `relocate_paths._in_repo(val, root)` / `_rel(val, root)` 按 root 判、按 root 相对化；
4. `relocate_paths.walk_transform(node, stats, root)` 在假仓根下把该仓路径改成相对路径。

跑法：`python _rigcheck/test_path_portability.py`（`run.py selftest` 会一起收）。
"""
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.rig import relocate_paths  # noqa: E402
import toollint  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

FAILS = []


def ck(cond, msg):
    if cond:
        print(f"  ✓ {msg}")
    else:
        print(f"  ✗ {msg}")
        FAILS.append(msg)


def _mk_fake_repo(base: Path, name: str) -> Path:
    """造一台假机器：<base>/<name>/{_rigcheck/reports, 某资产/asset.json}。"""
    root = base / name
    (root / "_rigcheck" / "reports").mkdir(parents=True, exist_ok=True)
    (root / "某资产").mkdir(parents=True, exist_ok=True)
    return root


def test_repo_prefixes_runtime():
    print("· toollint._repo_prefixes 从 root 运行时算（不写死字面量）")
    with tempfile.TemporaryDirectory() as td:
        root = _mk_fake_repo(Path(td), "somewhere-else")
        slash, roots = toollint._repo_prefixes(root)
        ck(any("somewhere-else" in s for s in slash), f"前缀含仓名：{slash}")
        ck(all(s.endswith("/") for s in slash), "前缀带尾斜杠")
        ck(set(roots) <= set(s.rstrip("/") for s in slash), "整值 = 前缀去尾斜杠")
        # 换一台机器（不同目录名）必须给出不同前缀 —— 写死字面量时这条会红
        root2 = _mk_fake_repo(Path(td), "another-clone")
        slash2, _ = toollint._repo_prefixes(root2)
        ck(slash2 != slash, "换仓路径 ⇒ 前缀跟着变（原来写死 ⇒ 恒等）")


def test_abs_path_gate():
    print("· toollint.check_readout_abs_paths 按传入仓根判")
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        rootA = _mk_fake_repo(base, "repo-a")
        rootB = _mk_fake_repo(base, "repo-b")
        # A 仓的读数里写着一条 A 仓的绝对路径 + 一条别的仓的绝对路径
        absA = (rootA / "某资产" / "model.glb").as_posix()
        absB = (rootB / "某资产" / "model.glb").as_posix()
        (rootA / "_rigcheck" / "reports" / "r.json").write_text(
            json.dumps({"glb": absA, "other": absB}, ensure_ascii=False),
            encoding="utf-8")
        bad = toollint.check_readout_abs_paths(rootA)
        ck(any(absA.lower() in seg.lower() or "model.glb" in seg for _, _, seg in bad),
           f"抓到本仓绝对路径：{bad}")
        ck(not any("other" == "" for _ in bad) and len(bad) >= 1, "报出条数 ≥1")
        # 换到 B 仓视角：A 仓的路径就是仓外路径 ⇒ 不该报
        (rootB / "_rigcheck" / "reports" / "r.json").write_text(
            json.dumps({"glb": absA}, ensure_ascii=False), encoding="utf-8")
        badB = toollint.check_readout_abs_paths(rootB)
        ck(not badB, f"别仓路径在本仓视角下不算违规：{badB}")
        empty = _mk_fake_repo(base, "no-reports-no-ledger")
        ck(toollint.check_readout_abs_paths(empty) is None,
           "无 reports/ 且无资产台账时返回 None（按 SKIP 处理，不再误报名单缺项）")


def test_abs_path_json_values_and_evidence():
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"GATE_CACHE_DIR": td}):
        root = _mk_fake_repo(Path(td), "仓库")
        rep = root / "_rigcheck" / "reports"
        rooted = root.as_posix()
        path = rooted + "/sub/asset.glb"
        examples = {
            "decoded.json": json.dumps({"rows": [None, {"path": path}]}, indent=2, ensure_ascii=True),
            "root.json": json.dumps(rooted, ensure_ascii=True),
            "url.json": json.dumps({"src": "https://example.invalid" + path}, ensure_ascii=False),
            "key.json": json.dumps({path: "label"}, ensure_ascii=False),
            "similar.json": json.dumps({"path": rooted + "-other/sub/asset.glb"}, ensure_ascii=False),
            "evidence.json": json.dumps({"error": f'Cannot read file "{path}"'}, ensure_ascii=False),
            "slash.json": json.dumps({"path": rooted + "/sub//asset.glb"}, ensure_ascii=False),
            "duplicate.json": '{"path": ' + json.dumps(path) + ', "path": "relative.obj"}',
            "broken.json": '{"path": ' + json.dumps(path, ensure_ascii=False),
        }
        for name, src in examples.items():
            (rep / name).write_text(src, encoding="utf-8")
        found = {Path(file).name: (line, seg)
                 for file, line, seg in toollint.check_readout_abs_paths(root)}
        ck(set(found) == {"decoded.json", "root.json", "evidence.json", "duplicate.json", "broken.json", "slash.json"},
           f"解码真实值，保留日志证据和损坏文件旧检查，不误报 URL/键/兄弟目录：{found}")
        ck(found.get("decoded.json") == (5, "sub/asset.glb"), "转义路径保留真实行号和短片段")
        ck(found.get("root.json") == ("?", "<仓根整值>"), "保持整仓根显示契约")
        for root_text, win_path in [("d:/repo", r"D:\repo\sub\asset.glb"),
                                    ("//server/share", r"\\server\share\sub\asset.glb")]:
            decoded = toollint._readout_value_hit(json.dumps({"path": win_path}),
                                                 (root_text + "/",), (root_text,))
            ck(decoded == (1, "sub/asset.glb"), f"Windows 形态兼容（合成夹具）：{root_text}")


def test_abs_readout_does_not_cache_replaced_bytes():
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"GATE_CACHE_DIR": td}):
        root = _mk_fake_repo(Path(td), "repo")
        report = root / "_rigcheck" / "reports" / "race.json"
        replacement = Path(td) / "replacement"
        report.write_text('{"path": "relative.obj"}', encoding="utf-8")
        replacement.write_text(json.dumps({"path": root.as_posix() + "/new.obj"}), encoding="utf-8")
        # 两次版本均为旧 mtime，不靠原有的两秒保护遮住竞态。
        os.utime(report, (1000, 1000))
        os.utime(replacement, (1000, 1000))
        read_text = Path.read_text

        def replace_after_read(p, *args, **kwargs):
            result = read_text(p, *args, **kwargs)
            if p == report and replacement.exists():
                replacement.replace(report)
            return result

        with patch.object(Path, "read_text", replace_after_read):
            toollint.check_readout_abs_paths(root)
        bad = toollint.check_readout_abs_paths(root)
        ck(bool(bad and bad[0][2] == "new.obj"), "换件期间不把旧内容挂到新版缓存")


def test_abs_readout_invalidates_old_cache_and_reuses_current():
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"GATE_CACHE_DIR": td}):
        root = _mk_fake_repo(Path(td), "仓")
        report = root / "_rigcheck" / "reports" / "cache.json"
        report.write_text(json.dumps({"p": root.as_posix() + "/cached.obj"}), encoding="utf-8")
        os.utime(report, (1000, 1000))
        slug, roots = toollint._repo_prefixes(root)
        old_sig = toollint.text_digest(json.dumps(["v3", slug, roots], ensure_ascii=False), "sha1", short=12)
        st = report.stat()
        (Path(td) / "readout_abs.json").write_text(json.dumps({
            "sig": old_sig, "files": {report.as_posix(): [st.st_size, st.st_mtime_ns, None]},
        }), encoding="utf-8")
        hits = toollint.check_readout_abs_paths(root)
        ck(bool(hits and hits[0][2] == "cached.obj"), "旧版本的 clean 缓存不覆盖新判据")
        read_text = Path.read_text

        def count_report_reads(p, *args, **kwargs):
            if p == report:
                reads.append(p)
            return read_text(p, *args, **kwargs)

        reads = []
        with patch.object(Path, "read_text", count_report_reads):
            again = toollint.check_readout_abs_paths(root)
        ck(again == hits and not reads, "稳定读数沿用新版缓存且不再读文件")


def test_abs_path_gate_uses_active_tool_and_csv():
    """规则13 在 worktree 下应扫当前工具仓的 reports（不是主 checkout），并覆盖 CSV 读数。"""
    print("· check_readout_abs_paths：显式工具仓 + CSV 读数")
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        main = _mk_fake_repo(base, "main-repo")
        wt = base / "wt_tool"
        (wt / "reports").mkdir(parents=True, exist_ok=True)   # 独立工具 checkout：reports/ 直接在工具仓根下
        abs_main = (main / "某资产" / "model.glb").as_posix()
        # 主 checkout 的旧读数有违规；当前 worktree 干净 → 按当前工具仓判必须达标
        (main / "_rigcheck" / "reports" / "old.json").write_text(
            json.dumps({"glb": abs_main}, ensure_ascii=False), encoding="utf-8")
        (wt / "reports" / "clean.json").write_text(
            json.dumps({"glb": "某资产/model.glb"}, ensure_ascii=False), encoding="utf-8")
        bad = toollint.check_readout_abs_paths(main, wt)
        ck(bad == [], f"worktree 工具仓只扫自己的 reports：{bad}")
        # worktree 的 CSV 读数含仓内绝对路径 → 必须抓到（原先只扫 *.json）
        (wt / "reports" / "pairs.csv").write_text("uid,u_obj\nU1," + abs_main + "\n", encoding="utf-8")
        toollint._WALK.clear()   # _walk 有目录清单缓存（同进程新增文件后需失效，同真实进程每轮新起）
        bad = toollint.check_readout_abs_paths(main, wt)
        ck(bool(bad) and any("pairs.csv" in str(x[0]) for x in bad),
           f"CSV 读数里的仓内绝对路径会被抓：{bad}")


def test_relocate_root_aware():
    print("· relocate_paths 的相对化基准跟着 --root 走")
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        rootA = _mk_fake_repo(base, "repo-a")
        rootB = _mk_fake_repo(base, "repo-b")
        absA = (rootA / "某资产" / "model.glb").as_posix()
        absB = (rootB / "某资产" / "model.glb").as_posix()

        ck(relocate_paths._in_repo(absA, rootA), "本仓路径判为仓内（root=repo-a）")
        ck(not relocate_paths._in_repo(absA, rootB), "别仓路径在 root=repo-b 视角下判为仓外")
        ck(relocate_paths._rel(absA, rootA) == "某资产/model.glb",
           f"按 root 相对化：{relocate_paths._rel(absA, rootA)}")
        ck(relocate_paths._rel(absB, rootA) == absB,
           "仓外路径保留绝对（不能相对化成悬空串）")

        node = {"a": absA, "b": absB, "c": [absA]}
        stats = {"hits": 0, "keys": {}}
        relocate_paths.walk_transform(node, stats, rootA)
        ck(stats["hits"] == 2, f"命中 2 处（只改本仓那两条）：{stats}")
        ck(node["a"] == "某资产/model.glb" and node["c"][0] == "某资产/model.glb",
           "改写结果正确")
        ck(node["b"] == absB, "仓外那条原样保留")

        # --root 端到端：拿 rootB 跑，rootB 仓内的绝对路径必须被改写（原先基准写死 ⇒ 0 处）
        # 用读数真实的紧凑形态写（relocate_paths 只改「往返一致」的文件，别的进 SKIP）
        tgt = rootB / "_rigcheck" / "reports" / "x.json"
        tgt.write_text(json.dumps({"glb": absB}, ensure_ascii=False, separators=(",", ":")),
                       encoding="utf-8")
        rc = relocate_paths.main(["--root", str(rootB), "--write",
                                  "--glob", "_rigcheck/reports/*.json"])
        ck(rc == 0, "relocate_paths 干跑返回 0")
        after = json.loads(tgt.read_text(encoding="utf-8"))
        ck(after["glb"] == "某资产/model.glb",
           f"--root 指向的仓内绝对路径被相对化：{after['glb']}")


# 确有理由保留的路径形态（非机器绑定）：
#   - body_meter_page.py：产出 HTML 里的复跑示例命令（被 name_lint 冻结）
#   - probe_catalog.py / salvage_triage.py：扫描器自身的绝对路径前缀/正则
#   - cleanroom_audit.py / repo_hygiene.py：给人看的豁免理由与 CLI 帮助示例
#   - name_lint_baseline.py：历史字面量冻结清单（只减不增，单独治理）
#   - 以下 tests 文件：规则样本 / 守卫负控断言（故意写本机路径证明扫描器抓得住）
_ALLOW_PATH_LITERAL_FILES = {
    "tools/body/body_meter_page.py",
    "diagnostics/probes/probe_catalog.py",
    "infrastructure/ci/cleanroom_audit.py",
    "infrastructure/ci/repo_hygiene.py",
    "infrastructure/lint/name_lint_baseline.py",
    "tools/uv/salvage_triage.py",
    "tests/test_blender_path_rule.py",
    "tests/test_bone_p0_blender_live_map.py",
    "tests/test_family_ownership.py",
    "tests/test_path_portability.py",
}
_SCAN_SKIP_DIRS = {"archive", "reports", ".work", "__pycache__", ".git"}
_SCAN_KEEP_UNDER_REPORTS = {"scripts"}   # 实验脚本（reports/*/scripts）不再豁免：2026-12-20 c_uv 5 脚本 11 处漏检


def _machine_bound_literal(s: str) -> bool:
    """代码字符串/命令行是否绑定到某台机器的绝对路径。"""
    s = s.replace("\\", "/")
    if "/home/" in s:
        return True
    low = s.lower()
    if re.search(r"[a-z]:/", low):
        marks = {"_rigcheck", "ai-3d-model-library", "assets-3d-model", "gamedev"}
        if "users/" in low or any(m in low for m in marks):
            return True
    return False


def test_no_machine_bound_literals():
    """全量扫 `_rigcheck/**/*.py`：不许有「写死某台机器的绝对路径」的**代码字面量**。

    只看**代码里的字符串常量**（AST 排除模块/类/函数 docstring，注释与文档示例不算），
    抓 `/home/<user>/…`、`C:\\Users\\…` 与指向本仓/旧工作根（`_rigcheck`、`AI-3d-model-library`、
    `assets-3d-model`、`GameDev`）的 Windows 绝对路径；仓外系统事实（`C:/Windows/Fonts/…`）
    与测试夹具目录不在扫描范围；测试文件同样纳入，仅规则样本/守卫断言文件白名单。

    这条是 R38-F10 的复发防线：`bend_probe.py` 曾写死 `D:\\GameDev\\assets-3d-model\\_rigcheck`
    ⇒ 换机后脚本直接崩（比「闸门漏检」更硬的一种断链）。
    """
    print("· 全量扫工具脚本：不许写死本机绝对路径字面量")
    import ast

    ck(_machine_bound_literal("/home/user/dev/x"), "守卫正控：/home/user 字面量会被抓")
    ck(_machine_bound_literal(r"D:\GameDev\assets-3d-model\_rigcheck\x"),
       "守卫正控：旧仓盘符字面量会被抓")
    ck(not _machine_bound_literal("C:/Windows/Fonts/msyh.ttc"),
       "守卫负控：系统字体路径不算本机绑定")

    bad = []
    scanned = 0
    for p in sorted(HERE.rglob("*")):
        if p.suffix not in (".py", ".sh", ".mjs") or not p.is_file():
            continue
        rel = p.relative_to(HERE)
        if any(part in _SCAN_SKIP_DIRS for part in rel.parts):
            if not ("reports" in rel.parts and _SCAN_KEEP_UNDER_REPORTS & set(rel.parts[:-1])):
                continue
        if rel.as_posix() in _ALLOW_PATH_LITERAL_FILES:
            continue
        src = p.read_text(encoding="utf-8", errors="ignore")
        if p.suffix in (".sh", ".mjs"):
            scanned += 1
            for no, line in enumerate(src.splitlines(), 1):
                stripped = line.lstrip()
                if stripped.startswith("#") or stripped.startswith("//"):
                    continue
                if _machine_bound_literal(line):
                    bad.append(f"{rel.as_posix()}:{no} {line.strip()[:60]}")
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        scanned += 1
        doc_nodes = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                body = getattr(node, "body", None)
                if (body and isinstance(body[0], ast.Expr)
                        and isinstance(body[0].value, ast.Constant)
                        and isinstance(body[0].value.value, str)):
                    doc_nodes.add(id(body[0].value))
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Constant) and isinstance(n.value, str)):
                continue
            if id(n) in doc_nodes:
                continue
            if _machine_bound_literal(n.value):
                bad.append(f"{rel.as_posix()}:{n.lineno} {n.value[:60]}")
    ck(scanned > 100, f"扫描覆盖工具脚本（{scanned} 个文件）")
    ck(not bad, f"无写死本机绝对路径的代码字面量（发现 {len(bad)}）"
                + ("：" + "；".join(bad[:5]) if bad else ""))


def test_tracked_data_and_config_portability():
    """受控基线/夹具里的路径字段与 bench/工具配置不再绑定本机临时目录或系统前缀。"""
    print("· 基线数据、夹具与 bench 配置：路径不写死本机前缀")
    import json
    from paths_hash import REPO_ROOT, TOOL_REPO_ROOT
    from tools.gate import anim_regression as AR
    from view import view_baseline_store as VBS

    man = json.loads((HERE / "baselines/anim/v24/manifest.json").read_text(encoding="utf-8"))
    bad_anim = []
    for cid, entry in man.get("cases", {}).items():
        env = entry.get("environment") or {}
        for k in ("asset", "source_asset"):
            val = env.get(k) or ""
            if Path(val).is_absolute() or _machine_bound_literal(val):
                bad_anim.append(f"{cid}.{k}={val[:50]}")
    ck(not bad_anim, f"anim v24 环境路径为仓库相对：{bad_anim[:2]}")

    c2 = json.loads((HERE / "baselines/c2/baseline_edges.json").read_text(encoding="utf-8"))
    shots = [e.get("shots_dir") for a, vs in (c2.get("assets") or {}).items()
             for v, es in vs.items() for h, e in es.items() if e.get("shots_dir")]
    ck(bool(shots) and all(not Path(x).is_absolute() and not _machine_bound_literal(x) for x in shots),
       f"C2 基线 shots_dir 为仓库相对（{len(shots)} 条）")

    side = json.loads((HERE / "baselines/skirt_side_fix_card2_v2.json").read_text(encoding="utf-8"))
    saved = side.get("saved") or ""
    ck(bool(saved) and not Path(saved).is_absolute() and not _machine_bound_literal(saved),
       f"裙装侧映射基线 saved 为仓库相对：{saved}")
    import hashlib
    fr = json.loads((HERE / "baselines/skirt_freeze_v3.json").read_text(encoding="utf-8"))
    cur = hashlib.sha256((HERE / "baselines/skirt_side_fix_card2_v2.json").read_bytes()).hexdigest()
    ck(fr["items"].get("baselines/skirt_side_fix_card2_v2.json") == cur,
       "冻结清单 v3 的基线哈希与文件一致（改路径已合法重冻结）")

    fixture = json.loads((HERE / "fixtures/uv/weld_reference/manifest.json").read_text(encoding="utf-8"))
    src_path = (fixture.get("source") or {}).get("path", "")
    ck(bool(src_path) and not Path(src_path).is_absolute() and not _machine_bound_literal(src_path),
       f"UV 夹具来源不写本机绝对路径：{src_path}")

    rel = AR._rel_or_abs(REPO_ROOT / "rigcheck-dist" / "x.blend", TOOL_REPO_ROOT)
    ck(not Path(rel).is_absolute(), f"anim_regression 环境路径相对化：{rel}")
    stored = VBS._portable_dir(TOOL_REPO_ROOT / "reports" / "shots" / "__probe__")
    ck(not Path(stored).is_absolute(), f"view_baseline_store shots_dir 写入相对：{stored}")

    import ast
    bad_cfg = []
    for f in ("bench_round2_b/common.py", "bench_round2_b/gradient_decimate.py",
              "bench_round2_b/gradient_prep.py", "spring/spring_probe.py",
              "preview/preview_parts.py"):
        tree = ast.parse((HERE / f).read_text(encoding="utf-8"))
        docs = set()
        for n in ast.walk(tree):
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                b = getattr(n, "body", None)
                if (b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant)
                        and isinstance(b[0].value.value, str)):
                    docs.add(id(b[0].value))
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
                if ("/tmp/" in n.value or "/opt/nodejs" in n.value
                        or "/usr/bin/python3" in n.value or _machine_bound_literal(n.value)):
                    bad_cfg.append(f"{f}:{n.lineno} {n.value[:50]}")
    ck(not bad_cfg, f"bench/工具配置无 /tmp、/opt、/usr/bin/python3 字面量：{bad_cfg[:2]}")


_ALLOW_TMP_LITERAL_FILES = {
    # 检测器/归一化器自身的匹配串：不是默认路径，换成 tempfile 反而抓不到任意日志里的 /tmp。
    "diagnostics/probes/probe_testkit_equiv.py",
    "tools/gate/gate_snap.py",
    "tools/gate/shared_check.py",
}


def test_no_tmp_path_literals():
    """非测试脚本的代码字面量不再写死 /tmp/（统一走 tempfile.gettempdir() / 环境变量）。

    注释、docstring、tests/ 夹具与 archive/ 历史件不算；扫描器自身的匹配正则与日志归一化
    模式集中列在上方白名单。`f"/tmp/x_{k}"` 会产生含 `/tmp/` 的 Constant 片段，也会被抓。
    """
    print("· 非测试脚本：代码字面量不写死 /tmp 前缀")
    import ast
    skip = {"tests", "archive", "reports", ".work", "__pycache__", ".git"}
    bad, scanned = [], 0
    for p in sorted(HERE.rglob("*.py")):
        rel = p.relative_to(HERE)
        if any(part in skip for part in rel.parts):
            continue
        if rel.as_posix() in _ALLOW_TMP_LITERAL_FILES:
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            continue
        scanned += 1
        docs = set()
        for n in ast.walk(tree):
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                b = getattr(n, "body", None)
                if (b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant)
                        and isinstance(b[0].value.value, str)):
                    docs.add(id(b[0].value))
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Constant) and isinstance(n.value, str)) or id(n) in docs:
                continue
            v = n.value
            if "/tmp/" in v or v.startswith("/tmp"):
                bad.append(f"{rel.as_posix()}:{n.lineno} {v[:60]}")
    ck(scanned > 100, f"扫描覆盖非测试脚本（{scanned} 个文件）")
    ck(not bad, f"无写死 /tmp 前缀的代码字面量（发现 {len(bad)}）"
                + ("：" + "；".join(bad[:5]) if bad else ""))


def main() -> int:
    ensure_utf8_stdio()   # 打印 ✓/✗ 撞 GBK 控制台会崩（docs/143 修复 #6）
    print("test_path_portability：治理层可移植性闸门回归")
    for fn in (test_repo_prefixes_runtime, test_abs_path_gate, test_abs_path_json_values_and_evidence,
               test_abs_readout_does_not_cache_replaced_bytes, test_abs_readout_invalidates_old_cache_and_reuses_current,
               test_relocate_root_aware,
               test_abs_path_gate_uses_active_tool_and_csv,
               test_tracked_data_and_config_portability,
               test_no_machine_bound_literals,
               test_no_tmp_path_literals):
        fn()
    if FAILS:
        print(f"FAIL（{len(FAILS)} 项）")
        return 1
    print("PASS（治理层可移植性：仓根不写死 + --root 驱动相对化）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
