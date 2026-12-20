# -*- coding: utf-8 -*-
"""并查集站点台账的契约测试（dupfunc_scan.py --uf-ledger）。

守的四件事：
1. 判据不漂：现算 = 42 站点 / 36 文件（数一变就是要人看一眼，而不是自动通过）。
2. 台账不缺账：盘上每处都有 notes 归属；migrated 的不许回潮；pending 的不许悄悄消失。
3. 文档不漂：文档块 == `uf_render()` 现算，手改文档即红。
4. 行号不阻断：挪行只产生「漂移」提醒，不产生错误。
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.lint import dupfunc_scan as D

DOC = HERE.parent / "docs" / "1204-重复收敛台账_2026-12-11.md"


_CACHE = {}


def _sites():
    """整份测试共用一次扫描：每次 5s 的 AST 会让 16 例撞 90s 超时。"""
    if "w" not in _CACHE:
        _CACHE["w"] = D.uf_scan()
    return _CACHE["w"]


def test_scan_shape():
    sites, failed = _sites()
    assert failed == [], failed
    # 不写死 42：站点数随迁移下降是正常的。锚是「扫描结果 == 台账 sites」，
    # 判据本身对不对由下面的夹具用例独立验（两条都在，才不会既漂判据又漂台账）。
    ledger = D.uf_load()
    assert len(sites) == len(ledger["sites"]), (len(sites), len(ledger["sites"]))
    assert {D.uf_key(s["site"], s["func"]) for s in sites} \
        == {D.uf_key(s["site"], s["func"]) for s in ledger["sites"]}
    assert len({s["site"] for s in sites}) == len({s["site"] for s in ledger["sites"]})
    for s in sites:
        assert set(s) == {"site", "func", "line"}
        assert s["site"].endswith(".py") and "/" not in s["func"]


def test_ledger_clean():
    sites, _ = _sites()
    doc = D.uf_load()
    err, info = D.uf_check(sites, doc)
    assert err == [], err
    if info:                          # 行号漂移不阻断（这正是把行号收进 JSON 的目的）
        print(f"行号漂移 {len(info)} 条：跑 --uf-ledger write 即可，不影响判词")


def test_doc_block_in_sync():
    sites, _ = _sites()
    doc = D.uf_load()
    src = DOC.read_text(encoding="utf-8")
    block = src.split(D.UF_BEGIN, 1)[1].split(D.UF_END, 1)[0].strip()
    assert block == D.uf_render(sites, doc).strip(), "文档块与现算不一致，跑 render --apply"


def test_unregistered_is_error():
    sites, _ = _sites()
    doc = {k: v for k, v in D.uf_load().items() if k == "notes"}
    fake = sites + [{"site": "made_up.py", "func": "x.find", "line": 9}]
    err, _ = D.uf_check(fake, doc)
    assert any("未登记" in e for e in err), err


def test_migrated_regression_is_error():
    sites, _ = _sites()
    doc = D.uf_load()
    k = D.uf_key(sites[0]["site"], sites[0]["func"])
    doc["notes"][k]["status"] = "migrated"
    err, _ = D.uf_check(sites, doc)
    assert any("已迁回潮" in e for e in err), err


def test_vanished_not_booked_is_error():
    sites, _ = _sites()
    doc = {k: v for k, v in D.uf_load().items() if k == "notes"}
    doc["notes"]["ghost.py::gone.find"] = {"status": "pending"}
    err, _ = D.uf_check(sites, doc)
    assert any("消失未记账" in e for e in err), err


def test_line_drift_is_info_only():
    sites, _ = _sites()
    doc = D.uf_load()
    doc["sites"] = [dict(s, line=s["line"] + 4) for s in doc["sites"]]
    err, info = D.uf_check(sites, doc)
    assert err == [] and info, (err, info)


def test_doc_stale_is_error():
    sites, _ = _sites()
    doc = D.uf_load()
    text = D.uf_render(sites, doc)
    tmp = Path(tempfile.mkdtemp()) / "d.md"
    tmp.write_text(f"x\n{D.UF_BEGIN}\n手改过的块\n{D.UF_END}\n", encoding="utf-8")
    assert "过期" in D.uf_doc_problem(tmp, text)
    tmp.write_text(f"x\n{D.UF_BEGIN}\n{text}\n{D.UF_END}\n", encoding="utf-8")
    assert D.uf_doc_problem(tmp, text) == ""


def test_doc_problem_no_marker():
    tmp = Path(tempfile.mkdtemp()) / "d.md"
    tmp.write_text("没有标记\n", encoding="utf-8")
    assert D.uf_doc_problem(tmp, "任意") == ""


def test_required_doc_rejects_unavailable_or_ambiguous_blocks():
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "doc.md"
        good = f"{D.UF_BEGIN}\ncurrent\n{D.UF_END}\n"
        assert D.uf_doc_problem(path, "current", required=True)
        for invalid in ("", "no markers", D.UF_BEGIN, D.UF_END,
                        f"{D.UF_END}\n{D.UF_BEGIN}", D.UF_END + good, good + good):
            path.write_text(invalid, encoding="utf-8")
            assert D.uf_doc_problem(path, "current", required=True), invalid
            assert not D.uf_apply(path, "replacement")
            assert path.read_text(encoding="utf-8") == invalid
        path.write_text(good, encoding="utf-8")
        assert not D.uf_doc_problem(path, "current", required=True)
        assert "过期" in D.uf_doc_problem(path, "stale", required=True)


def test_required_doc_checks_index_not_dirty_worktree():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        path = root / "doc.md"
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        good = f"{D.UF_BEGIN}\ncurrent\n{D.UF_END}\n"
        path.write_text("bad staged body", encoding="utf-8")
        assert D.uf_doc_problem(path, "current", index=True, required=True)
        subprocess.run(["git", "add", path.name], cwd=root, check=True)
        path.write_text(good, encoding="utf-8")
        assert D.uf_doc_problem(path, "current", index=True, required=True)
        subprocess.run(["git", "add", path.name], cwd=root, check=True)
        path.write_text("dirty worktree copy", encoding="utf-8")
        assert not D.uf_doc_problem(path, "current", index=True, required=True)


def test_cli_required_doc_refuses_empty_option():
    for args in ([], ["--doc", ""]):
        r = _ufcheck(HERE, "--require-doc", *args)
        assert r.returncode != 0 and "文档" in r.stdout + r.stderr, (r.stdout, r.stderr)


def test_site_only_check_does_not_render_docs():
    from unittest.mock import patch
    with (patch.object(D, "uf_scan", return_value=([], [])),
          patch.object(D, "uf_load", return_value={}),
          patch.object(D, "uf_render", side_effect=AssertionError("不比文档，无需渲染"))):
        assert D.uf_ledger("check") == 0


def test_cli_check_rc():
    # 真树已由 _sites 和 CI g20 扫描；此处只验 CLI 的成功退出与摘要。
    with tempfile.TemporaryDirectory() as td:
        fixture = _mini_repo(Path(td))
        r = _ufcheck(fixture, "--index")
        assert r.returncode == 0, r.stdout + r.stderr
        assert "错误 0" in r.stdout


def test_carrier_roundtrip():
    """write 只动 sites，notes 与手写字段一字不动。"""
    sites, _ = _sites()
    doc = D.uf_load()
    before = json.dumps(doc["notes"], ensure_ascii=False, sort_keys=True)
    tmp = Path(tempfile.mkdtemp()) / "sites.json"
    old_path = D.UF_LEDGER
    try:
        D.UF_LEDGER = tmp
        D.uf_write(sites, doc)
        after = json.dumps(json.loads(tmp.read_text(encoding="utf-8"))["notes"],
                           ensure_ascii=False, sort_keys=True)
        assert before == after
        assert len(json.loads(tmp.read_text(encoding="utf-8"))["sites"]) == len(sites)
    finally:
        D.UF_LEDGER = old_path


def test_parse_failure_is_error():
    """扫描失败不能伪装成 0 站点。"""
    sites, _ = _sites()
    err, _ = D.uf_check(sites, D.uf_load(), ["bad_syntax.py"])
    assert any("解析失败" in e for e in err), err


def test_criterion_fixture():
    """判据夹具：三个正例（顶层/嵌套/懒式），两个反例（无关比较、非同名索引）。"""
    text = """
def a(par, v):
    while par[v] != v:
        par[v] = par[par[v]]; v = par[v]
    return v

def outer(par, v):
    def find(x):
        while par[x] != x:
            x = par[x]
    return find(v)

def lazy():
    def find(a):
        while P[a] != a:
            a = P[a]
    return find

def neg1(x, y):
    while x[0] != y[0]:          # 两边索引不同 → 不是找根
        break

def neg2(a):
    while a[0] != 0:             # 右侧不是同名索引
        break
"""
    got = D.uf_sites_in_text(text)
    assert {g["func"] for g in got} == {"a", "outer.find", "lazy.find"}, got


def test_index_mode_reads_git_index():
    """P0：判词读的是 git index，不是磁盘。

    以前靠「脏树时跳过」验这条，等于常年不跑。改成临时仓：a.py 已提交、b.py 未跟踪，
    index 只该看见 a.py；工作区两个都看得见。
    """
    import subprocess, tempfile
    repo = Path(tempfile.mkdtemp())
    env = {k: v for k, v in __import__("os").environ.items() if not k.startswith("GIT_")}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
    (repo / "a.py").write_text("def find(p, x):\n    while p[x] != x:\n        x = p[x]\n"
                              "    return x\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "add", "a.py"], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "x"], check=True, env=env)
    (repo / "b.py").write_text("def find2(p, x):\n    while p[x] != x:\n        x = p[x]\n"
                               "    return x\n", encoding="utf-8")
    old_here = D.HERE
    try:
        D.HERE = repo
        idx, ifail = D.uf_scan(index=True)
        work, wfail = D.uf_scan()
        assert {s["site"] for s in idx} == {"a.py"}, (idx, ifail)
        assert {s["site"] for s in work} == {"a.py", "b.py"}, work
        assert not ifail and not wfail
    finally:
        D.HERE = old_here


def test_stats_splits_pending_and_unregistered():
    text = D.uf_stats(*[x for x in (_sites()[0], D.uf_load())])
    assert "unregistered" in text and "pending" in text
    assert "| unregistered（未授权） | 0 |" in text


def test_duplicate_sites_is_error():
    sites, _ = _sites()
    doc = {k: v for k, v in D.uf_load().items() if k == "notes"}
    doc["sites"] = list(D.uf_load()["sites"]) + [dict(D.uf_load()["sites"][0])]
    err, _ = D.uf_check(sites, doc)
    assert any("重复登记" in e for e in err), err


def test_rename_hint():
    """同文件旧键消失 + 新键未登记 → 提示改 notes 键，而不是新开一条。"""
    sites, _ = _sites()
    doc = D.uf_load()
    victim = sites[0]
    doc["notes"][D.uf_key(victim["site"], victim["func"])]["status"] = "pending"
    doc = {"notes": dict(doc["notes"])}
    moved = {"site": victim["site"], "func": victim["func"] + "_renamed", "line": victim["line"]}
    rest = [s for s in sites if not (s["site"] == victim["site"] and s["func"] == victim["func"])]
    err, info = D.uf_check(rest + [moved], doc)
    assert any("疑似改名" in i for i in info), (err, info)


def test_git_env_pollution_does_not_break_index_scan():
    """钩子会导出 GIT_DIR/GIT_WORK_TREE 指向**调用方仓库**；工具不能跟着跑偏。

    2026-12-14 主仓提交实测：带着主仓 GIT_DIR 去 `git -C 工具仓`，读到主仓索引，
    42 站点直接变 0，满屏「消失未记账」，主仓文档提交被自己误拦。
    """
    import os
    keys = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
    old = {k: os.environ.get(k) for k in keys}
    try:
        os.environ["GIT_DIR"] = str(HERE / ".." / ".git")
        os.environ["GIT_WORK_TREE"] = str(HERE / "..")
        sites, failed = D.uf_scan(index=True)
        want = _sites()[0]
        assert len(sites) == len(want) and not failed, (len(sites), len(want), failed)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# ---------------- UF-02：新实现登记闸门（W1 ∪ W2）
def test_uf02_criterion_variants():
    """dict 型、不同名索引、单趟压缩都要认；二维索引比较/常量比较不许误报。"""
    text = """
def dict_parent(n, edges):
    par = {}
    def find(x):
        while par[x] != x:
            x = par[x]
        return x
    return find

def different_name(parent, cur, prev):
    while cur != parent[prev]:
        cur = parent[cur]
    return cur

def single_pass(parent2, a, b):
    while parent2[a] != a:
        parent2[a] = parent2[parent2[a]]
        a = parent2[a]
    return a

def neg_two_sub(x, y):
    while x[0] != y[0]:
        break

def neg_const(a):
    while a[0] != 0:
        break
"""
    got = {g["func"] for g in D.uf_sites_in_text(text)}
    assert got == {"dict_parent.find", "different_name", "single_pass"}, got


def test_uf02_new_site_message_has_location():
    """未登记必须给出 文件::函数:行，否则没法定位。"""
    doc = {"sites": [], "notes": {}}
    sites = [{"site": "newfile.py", "func": "f.find", "line": 12}]
    err, _ = D.uf_check(sites, doc)
    assert any("未登记" in e and "newfile.py::f.find:12" in e for e in err), err


def test_uf02_synthetic_file_end_to_end():
    """合成源码 → 扫描 → check 红；删掉站点 → 恢复绿。"""
    src = ("def find(parent, x):\n    while x != parent[x]:\n"
           "        x = parent[x]\n    return x\n")
    sites = [dict(s, site="brand_new.py") for s in D.uf_sites_in_text(src)]
    assert sites and sites[0]["func"] == "find"
    doc = {"sites": [], "notes": {}}
    err, _ = D.uf_check(sites, doc)
    assert any("brand_new.py::find" in e for e in err), err
    err2, _ = D.uf_check([], doc)
    assert err2 == [], err2


def test_non_python_exception_is_registered():
    """前端 JS 并查集：allowed because ADR-011，但必须在账上，且文件真的在。"""
    doc = D.uf_load()
    ents = doc.get("non_python", [])
    assert ents and ents[0]["file"] == "defect_viewer/js/uv_islands.js"
    assert ents[0]["status"] == "exception" and ents[0]["language"] == "javascript"
    assert "ADR-011" in ents[0]["reference"]
    sites, _ = _sites()
    err, _ = D.uf_check(sites, doc)
    assert not any("例外" in e for e in err), err


def test_non_python_exception_validation():
    bad = {"file": "nope/missing.js", "language": "javascript", "key_space": "uv-corner",
           "status": "exception", "why": "x", "reference": "ADR-011"}
    err, _ = D.uf_check([], {"sites": [], "notes": {}, "non_python": [bad]})
    assert any("例外文件不存在" in e for e in err), err
    ok = dict(bad, file="defect_viewer/js/uv_islands.js", why="")
    err2, _ = D.uf_check([], {"sites": [], "notes": {}, "non_python": [ok]})
    assert any("缺字段" in e and "why" in e for e in err2), err2


def test_git_index_file_only_kept_for_this_repo():
    """`commit --only` 给钩子的是本仓临时索引，要认；父仓/外部索引要剥。"""
    import os
    saved = {k: os.environ.get(k) for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE")}
    try:
        inside = str(D.HERE / ".git" / "next-index-test")
        os.environ["GIT_INDEX_FILE"] = inside
        assert D._git_env().get("GIT_INDEX_FILE") == inside
        os.environ["GIT_INDEX_FILE"] = "/tmp/other_repo/.git/index"
        assert "GIT_INDEX_FILE" not in D._git_env()
        os.environ["GIT_DIR"] = "/tmp/other_repo/.git"
        os.environ["GIT_WORK_TREE"] = "/tmp/other_repo"
        env = D._git_env()
        assert "GIT_DIR" not in env and "GIT_WORK_TREE" not in env
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# ---- 反向治理：任何进了 index 的新实现都要被审，工作区未暂存的不拦 ----
# 2026-12-14 取证（18eda3a 漏检）之后补：漏检真因是 SKIP_PRECOMMIT=1，不是索引范围。
# 这几例把「判词对着 index」这件事钉住，免得将来有人为了「别拦我」把 --index 摘了。

_UF_SRC = (
    "def f(n):\n"
    "    p = list(range(n))\n"
    "\n"
    "    def find(x):\n"
    "        while p[x] != x:\n"
    "            p[x] = p[p[x]]\n"
    "            x = p[x]\n"
    "        return x\n"
    "\n"
    "    return find\n"
)


def _mini_repo(tmp_path):
    """最小可审仓：只有扫描器 + 空台账，避免依赖真仓 1900 个文件。"""
    import shutil

    (tmp_path / "infrastructure" / "lint").mkdir(parents=True, exist_ok=True)
    shutil.copy(HERE / "infrastructure" / "lint" / "dupfunc_scan.py", tmp_path / "infrastructure" / "lint" / "dupfunc_scan.py")
    # 夹具最小仓需带上 dupfunc_scan 的根级依赖（proc_io/paths_hash），否则子进程 import 失败
    for _dep in ("proc_io.py", "paths_hash.py"):
        shutil.copy(HERE / _dep, tmp_path / _dep)
    (tmp_path / "topo_uf_sites.json").write_text(
        '{"schema": 1, "sites": [], "notes": {}}', encoding="utf-8")
    subprocess.run(["git", "init", "-q", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "topo_uf_sites.json"], cwd=tmp_path, check=True)
    return tmp_path


def _ufcheck(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(PYTHONPATH=str(HERE), GATE_CACHE_DIR=str(root / ".gate_cache"), PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, "infrastructure/lint/dupfunc_scan.py", "--uf-ledger", "check", *args],
                          cwd=str(root), capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)


def test_index_scope_audits_staged_and_ignores_worktree():
    with tempfile.TemporaryDirectory() as td:
        _check_index_scope_audits_staged_and_ignores_worktree(Path(td))


def _check_index_scope_audits_staged_and_ignores_worktree(tmp_path):
    d = _mini_repo(tmp_path)
    (d / "bad.py").write_text(_UF_SRC, encoding="utf-8")

    # 没暂存：工作区红、index 绿。这正是 `commit --only` 不会误伤别人的根据。
    r_tree = _ufcheck(d)
    r_idx = _ufcheck(d, "--index")
    assert r_tree.returncode != 0 and "bad.py::f.find" in r_tree.stdout, r_tree.stdout
    assert r_idx.returncode == 0, r_idx.stdout

    # 暂存即红：进 index 的实现一律审（`--only` 的临时索引也是 index）。
    subprocess.run(["git", "add", "bad.py"], cwd=d, check=True)
    r_idx2 = _ufcheck(d, "--index")
    assert r_idx2.returncode != 0 and "未登记" in r_idx2.stdout, r_idx2.stdout


def test_index_scope_registration_closes_the_red():
    with tempfile.TemporaryDirectory() as td:
        _check_index_scope_registration_closes_the_red(Path(td))


def _check_index_scope_registration_closes_the_red(tmp_path):
    """登记 notes 是唯一放行方式；写完 must 立刻回绿（否则闸门会逼人用 SKIP）。"""
    d = _mini_repo(tmp_path)
    (d / "bad.py").write_text(_UF_SRC, encoding="utf-8")
    subprocess.run(["git", "add", "bad.py", "topo_uf_sites.json"], cwd=d, check=True)
    blocked = _ufcheck(d, "--index")
    assert blocked.returncode == 1 and "bad.py::f.find" in blocked.stdout, blocked.stdout + blocked.stderr

    led = json.loads((d / "topo_uf_sites.json").read_text(encoding="utf-8"))
    led["notes"]["bad.py::f.find"] = {
        "key_space": "vertex", "semantic": "夹具", "target_api": "components",
        "root_policy": "ra→rb", "output_policy": "分组 only",
        "compatibility": "分组 only", "status": "pending",
    }
    (d / "topo_uf_sites.json").write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    unstaged = _ufcheck(d, "--index")
    assert unstaged.returncode == 1 and "bad.py::f.find" in unstaged.stdout
    subprocess.run(["git", "add", "topo_uf_sites.json"], cwd=d, check=True)
    r = _ufcheck(d, "--index")
    assert r.returncode == 0, r.stdout + r.stderr


# ---- 端到端：本地显式跳过 ≠ 远端放行 ----
# 串起四个行为：跳过能成功提交、留痕、对**提交树**的独立扫描仍红、登记后回绿。
# 关键在第三步——扫描对象是从 `git archive HEAD` 解出来的树，不读开发者的 index 或工作区，
# 所以「本地跳过了」这件事对 CI 不可见，也不该被当成豁免凭据。

_HOOK_SHIM = """#!/bin/sh
root=$(git rev-parse --show-toplevel)
log="$root/skips.log"
python3 "$root/hooks_bl.py" pre --root "$root" --log "$log" >/dev/null 2>&1
if [ "${SKIP_PRECOMMIT:-0}" != "1" ]; then
  python3 "$root/infrastructure/lint/dupfunc_scan.py" --uf-ledger check --index >/dev/null 2>&1 || {
    python3 "$root/hooks_bl.py" post --root "$root" --log "$log" >/dev/null 2>&1
    exit 4
  }
fi
python3 "$root/hooks_bl.py" post --root "$root" --log "$log" >/dev/null 2>&1
"""


def _gate_repo(tmp_path):
    import shutil

    d = _mini_repo(tmp_path)
    shutil.copy(HERE / "hooks" / "bypass_log.py", d / "hooks_bl.py")
    (d / "bad.py").write_text(_UF_SRC, encoding="utf-8")
    for ph in ("pre-commit", "post-commit"):
        p = d / ".git" / "hooks" / ph
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_HOOK_SHIM if ph == "pre-commit" else
                     '#!/bin/sh\nroot=$(git rev-parse --show-toplevel)\n'
                     'python3 "$root/hooks_bl.py" post --root "$root" --log "$root/skips.log"'
                     ' >/dev/null 2>&1\n', encoding="utf-8")
        p.chmod(0o755)
    for k, v in (("user.email", "t@t"), ("user.name", "t")):
        subprocess.run(["git", "config", k, v], cwd=d, check=True)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    # 首提交用 SKIP：把坏文件与基础设施一起落盘，且不触发闸
    subprocess.run(["git", "commit", "-q", "-m", "init"],
                   cwd=d, check=True, env={**__import__("os").environ, "SKIP_PRECOMMIT": "1"})
    return d


def _tree_of_head(d, dest):
    """把 HEAD 的树解到 dest —— 等价 CI 的 checkout，不读本地 index/工作区。"""
    import io
    import tarfile

    tar = subprocess.run(["git", "archive", "--format=tar", "HEAD"],
                         cwd=d, capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        tf.extractall(dest)
    return dest


def test_local_skip_does_not_excuse_ci_tree_scan():
    with tempfile.TemporaryDirectory() as td:
        _check_local_skip_does_not_excuse_ci_tree_scan(Path(td))


def _check_local_skip_does_not_excuse_ci_tree_scan(tmp_path):
    import os

    d = _gate_repo(tmp_path)
    log = d / "skips.log"
    assert "SKIP_PRECOMMIT=1" in log.read_text(encoding="utf-8")

    # 再提交一次（新增一个未登记实现），模拟"本地跳过闸把违规提交推上去"
    (d / "bad2.py").write_text(_UF_SRC.replace("def f(", "def g("), encoding="utf-8")
    subprocess.run(["git", "add", "bad2.py"], cwd=d, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "带违规的提交"], cwd=d, check=True,
                   env={**os.environ, "SKIP_PRECOMMIT": "1"})
    assert "带违规的提交" in log.read_text(encoding="utf-8")

    # CI 等价：对提交树独立扫一遍 → 必须红
    tree = _tree_of_head(d, tmp_path / "ci_tree")
    r = _ufcheck(tree)
    assert r.returncode != 0, r.stdout
    assert "bad2.py::g.find" in r.stdout, r.stdout

    # 登记后同一棵树上重扫 → 绿（放行路径真实存在，且不需要改提交）
    led = json.loads((tree / "topo_uf_sites.json").read_text(encoding="utf-8"))
    led["notes"]["bad.py::f.find"] = {
        "key_space": "vertex", "semantic": "夹具", "target_api": "components",
        "root_policy": "ra→rb", "output_policy": "分组 only",
        "compatibility": "分组 only", "status": "pending",
    }
    led["notes"]["bad2.py::g.find"] = dict(led["notes"]["bad.py::f.find"])
    (tree / "topo_uf_sites.json").write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    r2 = _ufcheck(tree)
    assert r2.returncode == 0, r2.stdout
