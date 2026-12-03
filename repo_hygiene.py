# -*- coding: utf-8 -*-
"""repo_hygiene.py — 仓边界体检：每个 git 仓到底跟踪了什么后缀（2026-12-03，只读）。

**为什么**：`layout_audit` 只管资产树内部的目录语义，`docs_lint` 只管文档内容，
**没有一个判据在看「这个仓收了什么文件类型」**。实测后果：同一个资产树被四套规则管——

- `AI-3d-model-library`：正向白名单（`*` + `!*.md !asset.json`），二进制一律不进；
- `rigcheck-assets`：黑名单，只排 `**/绑定成品/`，于是 226 张 png、97 个 obj、36 个 fbx、
  28 个 glb 真进了 git，且没有 LFS → `.git` 1.1 GB；
- `rigcheck-dist`：只排 `in/`，往 `assets/` 放个 glb 就静默入库；
- `rigcheck-binding`：根本没有 git，等于没有规则（2026-12-03 已并回资产区归档）。

本工具只报「跟踪了什么」，不改任何仓：文本后缀算合规，二进制后缀算违例，
其余归「未分类」供人判断。另附两件盘面事实：`.git` 体积、是否配了 LFS；
以及**顶层目录里有模型文件却没有 .git** 的漂移容器（`rigcheck-binding` 就是这种形状）。

用法：
    python repo_hygiene.py D:\\GameDev                 # 人读
    python repo_hygiene.py D:\\GameDev --json out.json # 机读
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path, PurePosixPath

# 文本/代码后缀：进 git 是本职
TEXT = {".md", ".json", ".py", ".txt", ".yml", ".yaml", ".toml", ".cfg", ".ini",
        ".sh", ".bash", ".ps1", ".cmd", ".bat", ".html", ".css", ".js", ".ts",
        ".gd", ".c", ".h", ".cpp", ".hpp", ".rs", ".go", ".java", ".csv",
        ".gitignore", ".gitattributes", ".invar-only", ".editorconfig"}
# 3D/媒体二进制：不该进任何 git 仓（要么走备份盘，要么 LFS）
BIN = {".blend", ".blend1", ".glb", ".gltf", ".fbx", ".obj", ".mtl", ".vrm",
       ".pmx", ".pmd", ".vmd", ".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff",
       ".psd", ".exr", ".hdr", ".wav", ".mp3", ".ogg", ".mp4", ".zip", ".7z",
       ".rar", ".bundle", ".sha256"}
SKIP_DIR = {".git", "node_modules", "__pycache__", ".work"}


def _git(repo: Path, *args) -> str:
    """跑 git。`-z` 是关键：不带它时 `ls-files` 会把非 ASCII 名字引号化成
    "\\344\\270\\255.json"，后缀就变成 `.json"`，500 多条会被记成「未分类」（实测 490 条假象）。
    `-z` 输出本身不转义，`core.quotepath=false` 只是双保险（对 -z 无效，但换个调用方式时仍安全）。"""
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=false", "-C", str(repo), *args],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=120)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def remote_of(repo: Path) -> str:
    out = _git(repo, "remote", "-v").splitlines()
    return out[0].split()[1] if out else ""


def find_repos(root: Path, depth: int = 3) -> list[Path]:
    """root 下（含自身）所有带 .git 的目录；不跟进 .git 内部。"""
    out = []
    root = root.resolve()
    for p in [root, *[q for q in root.rglob(".git")]]:
        d = p if p.name != ".git" else p.parent
        try:
            if len(d.relative_to(root).parts) > depth:
                continue
        except ValueError:
            continue
        if any(s in SKIP_DIR for s in d.relative_to(root).parts):
            continue
        if d not in out:
            out.append(d)
    return sorted(out)


def stray_in_invar(files: list[str]) -> list[str]:
    """不变量仓里「跑错片场」的二进制。

    `rigcheck-assets/README.md` 的口径是**只收「原生生成物 + 参考图」**——立绘、三视图、
    obj/fbx/glb、生成端贴图都是要冻结的静态件，二进制是本职，不是违例。
    违例只可能是漏进来的产物：`绑定成品/`、截图、`.work/`。判据是目录，不是扩展名。
    """
    out = []
    for f in files:
        p = PurePosixPath(f)
        if p.suffix.lower() not in BIN:
            continue
        if any(seg == "参考图" or seg.startswith("生成源") for seg in p.parts):
            continue
        out.append(f)
    return out


def classify(files: list[str]) -> tuple[Counter, Counter, Counter]:
    text, binary, other = Counter(), Counter(), Counter()
    for f in files:
        suf = Path(f).suffix.lower()
        if suf in BIN:
            binary[suf] += 1
        elif suf in TEXT or not suf:
            text[suf or "(无后缀)"] += 1
        else:
            other[suf] += 1
    return text, binary, other


def dir_size_mb(p: Path) -> float:
    if not p.is_dir():
        return 0.0
    total = 0
    for q in p.rglob("*"):
        try:
            if q.is_file():
                total += q.stat().st_size
        except OSError:
            pass
    return round(total / 1048576, 1)


CHAIN = {"assets-3d-model", "rigcheck-tools", "rigcheck-assets", "rigcheck-dist",
         "rigcheck-open", "rigcheck-binding", "AI-3d-model-library"}


def kind_of(repo: Path, remote: str = "") -> str:
    """仓的性质决定「二进制算不算违例」——同一条规则不能套到游戏工程上。

    - `worktree`：`.git` 是文件（git worktree），与主仓重复计数，不单独判；
    - `invar`：带 `.invar-only`（不变量层），只该放生成源原件；
    - `3d-chain`：3D 资产链上的仓（主仓/工具/不变量/分发/开源），默认只收文本；
      按目录名**或 remote** 认（工作副本名常是 `rt_head` 这种，不能只看目录名）；
    - `game`：含 `project.godot` 的游戏工程，png/wav 是源资产，不算违例；
    - `other`：其余，只报数不判。
    """
    if (repo / ".git").is_file():
        return "worktree"
    if (repo / ".invar-only").is_file():
        return "invar"
    if repo.name in CHAIN or "rigcheck" in (remote or "") or "AI-3d-model-library" in (remote or ""):
        return "3d-chain"
    if (repo / "project.godot").is_file() or list(repo.glob("*.godot")):
        return "game"
    return "other"


def has_lfs(repo: Path) -> bool:
    ga = repo / ".gitattributes"
    if not ga.is_file():
        return False
    try:
        return "filter=lfs" in ga.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False


def check_repo(repo: Path, root: Path) -> dict | None:
    files = [f for f in _git(repo, "ls-files", "-z").split("\0") if f.strip()]
    if not files and not (repo / ".git").exists():
        return None
    text, binary, other = classify(files)
    nb = sum(binary.values())
    git_mb = dir_size_mb(repo / ".git")
    lfs = has_lfs(repo)
    kind = kind_of(repo, remote_of(repo))
    verdict, why = "ok", []
    if nb:
        if kind == "invar":
            # 参考图/生成源 下的二进制是本仓该收的东西（README 口径），只追产物类
            stray = stray_in_invar(files)
            if stray:
                verdict = "violation"
                why.append(f"{len(stray)} 个产物类二进制进了不变量仓"
                           f"（如 {stray[0]}）——判据是目录：绑定成品/.work 不进")
            else:
                why.append(f"{nb} 个二进制都在 参考图/生成源 下，按 README 口径合规")
        elif kind == "3d-chain":
            verdict = "violation"
            why.append(f"{nb} 个二进制进库")
            if not lfs:
                why.append("且无 LFS（clone 体积随历史线性涨）")
        elif kind == "worktree":
            verdict = "skip"
            why.append(f"{nb} 个二进制（worktree，与主仓重复计数）")
        else:
            verdict = "info"
            why.append(f"{nb} 个二进制属 {kind} 类仓的源资产，只报数不判")
    return {"repo": str(repo.relative_to(root)) if repo != root else ".",
            "remote": remote_of(repo), "kind": kind,
            "tracked": len(files), "text": sum(text.values()), "binary": nb,
            "other": sum(other.values()),
            "bin_top": dict(binary.most_common(6)),
            "other_top": dict(other.most_common(6)),
            "git_mb": git_mb, "lfs": lfs, "verdict": verdict, "why": why}


def find_drift(root: Path, repos: list[Path], depth: int = 2) -> list[dict]:
    """顶层附近有模型文件、但整棵子树没有 .git 的容器（规则外漂着的目录）。"""
    out = []
    model = BIN - {".sha256", ".bundle"}
    repo_set = set(repos)
    for d in sorted(p for p in root.iterdir() if p.is_dir() and p.name not in SKIP_DIR):
        if any(r == d or d in r.parents for r in repo_set):
            continue
        hits, mb = Counter(), 0.0
        for q in d.rglob("*"):
            if any(s in SKIP_DIR or s == ".git" for s in q.parts):
                continue
            try:
                if not q.is_file() or q.is_symlink():
                    continue
                if len(q.relative_to(d).parts) > depth + 2:
                    continue
            except OSError:
                continue
            suf = q.suffix.lower()
            if suf in model:
                hits[suf] += 1
                mb += q.stat().st_size / 1048576
        if hits:
            out.append({"dir": d.name, "files": dict(hits.most_common(4)),
                        "mb": round(mb, 1)})
    return out


def run(root: Path, include_all: bool = False) -> dict:
    """默认只看「自己管的仓」：remote 指向本组织、或压根没有 remote 的本地仓。

    第三方 clone（`_external_repos/`、`upstream/`、游戏复刻）本来就该带二进制，
    把它们算进违例只会把报告淹掉——要看就给 `--all`。
    """
    repos = find_repos(root)
    rows, skipped = [], 0
    for rp in repos:
        row = check_repo(rp, root)
        if not row:
            continue
        rmt = row.get("remote") or ""
        mine = (not rmt) or ("eghrhegpe" in rmt) or ("github-tools" in rmt)
        if not mine and not include_all:
            skipped += 1
            continue
        rows.append(row)
    return {"root": str(root), "repos": rows, "drift": find_drift(root, repos),
            "skipped_third_party": skipped}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="仓边界体检：谁把二进制收进了 git")
    ap.add_argument("root", help="工作根（如 D:\\GameDev）")
    ap.add_argument("--all", dest="include_all", action="store_true",
                    help="连第三方 clone 一起看（默认只看本组织/本地仓）")
    ap.add_argument("--json", dest="json_out", help="把结果写成 JSON")
    a = ap.parse_args(argv)
    root = Path(a.root)
    if not root.is_dir():
        print(f"× 不是目录：{root}")
        return 2
    rep = run(root, a.include_all)

    print(f"仓边界体检 repo_hygiene（root={root}）｜{len(rep['repos'])} 个仓"
          + (f"（跳过第三方 clone {rep['skipped_third_party']} 个）"
             if rep["skipped_third_party"] else ""))
    for r in rep["repos"]:
        flag = {"ok": "✓", "violation": "✗", "info": "·", "skip": "·"}.get(r["verdict"], "·")
        bins = "、".join(f"{k}{v}" for k, v in r["bin_top"].items()) or "—"
        print(f"{flag} {r['repo']:<26} [{r['kind']:<8}] 跟踪 {r['tracked']:>5}"
              f"｜文本 {r['text']:>4}｜二进制 {r['binary']:>4}（{bins}）"
              f"｜.git {r['git_mb']:>8.1f}MB｜LFS {'有' if r['lfs'] else '无'}")
        if r["verdict"] in ("violation", "info", "skip") and r["why"]:
            print(f"    {'违例' if r['verdict'] == 'violation' else '说明'}："
                  f"{'；'.join(r['why'])}")
    if rep["drift"]:
        print("\n== 漂在仓库外的模型容器（有二进制、无 .git）")
        for d in rep["drift"]:
            bins = "、".join(f"{k}{v}" for k, v in d["files"].items())
            print(f"  · {d['dir']:<26} {d['mb']:>8.1f}MB（{bins}）")
    bad = [r for r in rep["repos"] if r["verdict"] == "violation"]
    print(f"\n违例 {len(bad)} 个仓 / 漂移容器 {len(rep['drift'])} 个")
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n",
                                    encoding="utf-8")
        print(f"json → {a.json_out}")
    return 0 if not bad else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main())
