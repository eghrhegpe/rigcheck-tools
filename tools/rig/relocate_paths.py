# AI生成
"""tools/rig/relocate_paths.py — 把存量读数里的「仓内绝对路径」原地改成仓库相对路径（只读→`--write` 才落盘）。

**为什么需要**：AGENTS「路径只写仓库相对路径」此前只在 writer 侧成立（`rigcheck_util.repo_rel`，
2026-12-02 起四个探针 + status 指针都走它）。存量读数（2026-12-02 实测 `reports/**/*.json` 495 份里
266 份含绝对路径、其中 **519 处指向本仓库内**、206 处指向仓外）不会自己变，换机即废。

**只动这一种值**：整串以本仓库根开头（形如 `<仓根>/…`，反斜杠写法同样认）。
仓外路径（PMX 商用样本合集、`C:/Users/…`）**保留绝对**——`repo_rel` 的语义就是「仓库外才留绝对」，
强行相对化会得到一个无法解析的悬空串。

**基准跟着 `--root` 走**（R38-F25）：`--root` 不只改扫描目录，**也改相对化基准**——
判「在仓内」与写回都用该根；否则拿别的仓跑本脚本时既判不中（干跑 0 处）、
判中也按错误的根写回（静默改错）。

**格式守恒**：逐文件先做「解析 → 原样再序列化」往返测试，只有字节一致才改写
（本仓读数有两种形态：`write_json` 的紧凑 `ensure_ascii=False` 与历史缩进件）。
往返对不上的文件列进 `SKIP`，不做「差不多」的近似重写。

用法：

    python _rigcheck/relocate_paths.py                 # 干跑：报数与样本，不写盘
    python _rigcheck/relocate_paths.py --write         # 落盘（原子替换，同 write_json 惯例）
    python _rigcheck/relocate_paths.py --write --glob 'reports/part/**/*.json'

口径：`repo_rel()` 与消费侧 `resolve()` 是同一对函数，本脚本只是把老数据搬到 writer 的新口径上。

**与 `normalize_asset_paths.py`（2026-11-28）的分工**：那件是**窄口径一次性修复**——只认
`*/asset.json` 的 `files.blend/glb`（含 `files.outfits.<服装>` 同名槽），不碰别的字段、不看格式；
本件是**全量口径**——`_rigcheck/reports/**/*.json` + `*/asset.json` 里任何「整串以仓根开头」的值，
并做格式/行尾/mtime 三项守恒。2026-12-02 实测 `*/asset.json` 已被那件治过（本件干跑对 asset.json
报 0 处待改），两者不冲突；留着那件是因为 deliver 链的历史注释与 `143` 的账都指向它。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/rig)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import REPO_ROOT, ensure_utf8_stdio  # noqa: E402
from proc_io import atomic_write_text  # noqa: E402

# 读数的两种已知序列化形态；往返测试命中哪种就用哪种回写
FORMS = (
    {"ensure_ascii": False, "separators": (",", ":")},
    {"ensure_ascii": False, "indent": 1},
    {"ensure_ascii": False, "indent": 2},
    {"ensure_ascii": False, "indent": 4},
)
DEFAULT_GLOBS = ("_rigcheck/reports/**/*.json", "*/asset.json")   # 相对仓库根（本工具在 _rigcheck/ 下，别把两段拼反）


def _root_variants(root: Path) -> list:
    """仓根的字符串形态：原样 + resolve() 后（Windows 短名/长名各一份）。

    用**字符串**前缀判，不走 `Path.relative_to`：后者在 Windows 上对
    短名/长名、大小写都敏感 ⇒ 同一处目录会判成「不在仓内」，
    相对化静默不生效（R38-F25 修完仍会漏的另一半）。
    """
    root = Path(root)
    out = []
    for p in (root.as_posix(), Path(root).resolve().as_posix()):
        p = p.rstrip("/")
        if p and p not in out:
            out.append(p)
    return out


def _rel(v: str, root: Path) -> str:
    """按给定仓根做相对化（`rigcheck_util.repo_rel` 的 root 参数化版本）。

    R38-F25：`repo_rel` 的基准写死在 `rigcheck_util.REPO_ROOT`（= 本脚本所在仓），
    而 `--root` 只改扫描目录 ⇒ 拿另一个仓跑本脚本时，**判「在仓内」用的是 A 仓的根、
    相对化也按 A 仓的根**，于是对 B 仓的路径既判不中（干跑 0 处）、
    即使判中也按错误的根写回（静默改错）。这里让基准跟着 `--root` 走。

    仓外路径**原样保留**（含其原有大小写与分隔符）——仓外只能存绝对
    （`repo_rel` 的语义），强行相对化会得到无法解析的悬空串。
    """
    n = str(v).replace("\\", "/")
    for r in _root_variants(root):
        if n.lower().startswith(r.lower() + "/"):
            return n[len(r) + 1:]
    return v


def _in_repo(val: str, root: Path = None) -> bool:
    root = Path(root) if root else REPO_ROOT
    n = str(val).replace("\\", "/")
    return any(n.lower().startswith(r.lower() + "/") and len(n) > len(r) + 1
               for r in _root_variants(root))


def walk_transform(node, stats, root: Path = None):
    """就地改写 dict/list 里的仓内绝对路径字符串，返回命中数。"""
    root = Path(root) if root else REPO_ROOT
    if isinstance(node, dict):
        for k, v in node.items():
            if isinstance(v, str):
                if _in_repo(v, root):
                    node[k] = _rel(v, root)
                    stats["hits"] += 1
                    stats["keys"][k] = stats["keys"].get(k, 0) + 1
            else:
                walk_transform(v, stats, root)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            if isinstance(v, str):
                if _in_repo(v, root):
                    node[i] = _rel(v, root)
                    stats["hits"] += 1
                    stats["keys"]["[]"] = stats["keys"].get("[]", 0) + 1
            else:
                walk_transform(v, stats, root)
    return stats


def main(argv=None):
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="落盘（默认只干跑报数）")
    ap.add_argument("--glob", action="append", default=None,
                    help="相对仓库根的匹配式，可多次；默认 _rigcheck/reports/**/*.json 与 */asset.json")
    ap.add_argument("--root", default=None, help="仓库根（默认取 rigcheck_util.REPO_ROOT）")
    a = ap.parse_args(argv)
    # **别 resolve()**：Windows 短名（`C:/Users/ZHUJIE~1/…`）与长名
    # （`C:/Users/zhujieling11/…`）指向同一处，但 resolve() 只给长名，
    # 而读数里两种写法都可能出现 ⇒ 只留长名会漏掉短名形态的仓内路径。
    # 相对化基准的两种形态由 `_root_variants` 一并给出。
    root = Path(a.root) if a.root else REPO_ROOT
    if not root.is_absolute():
        root = Path.cwd() / root
    pats = a.glob or DEFAULT_GLOBS

    files = []
    seen = set()
    for pat in pats:
        for p in sorted(root.glob(pat)):
            if p.is_file() and p not in seen:
                seen.add(p)
                files.append(p)

    stats = {"hits": 0, "keys": {}}
    n_hit_files = n_skip_fmt = n_clean = 0
    skipped = []
    for p in files:
        try:
            raw = p.read_bytes()
        except OSError:
            continue
        # 行尾自己判（别用 read_text：universal newlines 会把 CRLF 读成 LF，回写时再被
        # 文本模式翻成 CRLF —— 实测首版就这么把 134 份缩进式读数的行尾改了）
        eol = "\r\n" if b"\r\n" in raw else "\n"
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            continue
        # 先验格式守恒：未改动也能逐字节还原（含行尾），才敢回写
        form = next((f for f in FORMS
                     if json.dumps(data, **f).replace("\n", eol) == text), None)
        if form is None:
            if _has_in_repo(data, root):
                n_skip_fmt += 1
                skipped.append(p.relative_to(root).as_posix())
            continue
        local = {"hits": 0, "keys": {}}
        walk_transform(data, local, root)
        if not local["hits"]:
            n_clean += 1
            continue
        n_hit_files += 1
        stats["hits"] += local["hits"]
        for k, v in local["keys"].items():
            stats["keys"][k] = stats["keys"].get(k, 0) + v
        if a.write:
            out = json.dumps(data, **form).replace("\n", eol)
            # 只改路径写法 ≠ 重新生成读数：mtime 必须原样保留，否则下游按 mtime 判新鲜度的
            # 闸门（toollint/three-cache-fresh、overlay 指纹）会把 259 份存量集体误判成过期。
            st = os.stat(p)
            atomic_write_text(p, out, newline="")
            os.utime(p, (st.st_atime, st.st_mtime))

    verb = "已改写" if a.write else "待改写（干跑）"
    print(f"扫描 {len(files)} 份 JSON：{verb} {n_hit_files} 份 / {stats['hits']} 处"
          f"；已是相对口径 {n_clean} 份；格式往返不符跳过 {n_skip_fmt} 份")
    if stats["keys"]:
        print("按字段：" + "、".join(f"{k}={v}" for k, v in
              sorted(stats["keys"].items(), key=lambda kv: -kv[1])))
    if skipped:
        print("SKIP（不近似重写，需人工看形态）：" + "、".join(skipped[:10])
              + ("…" if len(skipped) > 10 else ""))
    return 0


def _has_in_repo(node, root: Path = None) -> bool:
    root = Path(root) if root else REPO_ROOT
    if isinstance(node, dict):
        return any(_has_in_repo(v, root) for v in node.values())
    if isinstance(node, list):
        return any(_has_in_repo(v, root) for v in node)
    return isinstance(node, str) and _in_repo(node, root)


if __name__ == "__main__":
    sys.exit(main())
