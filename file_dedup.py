"""file_dedup.py — 全仓重复文件检测：同一份内容存了 N 处

    python _rigcheck\\file_dedup.py .              （独立跑）
    python _rigcheck\\run.py dedup-files .         （统一入口，接入后）

为什么存在：docs 有 docdup 管「同一结论养两处」，接手有 brief/status 管「这活干过没」，
唯独**文件本身**没有查重——实测全仓 45 组内容完全相同、白占 81MB，其中大量是
「报告目录里躺一份副本、资产目录里躺一份原件」。光把重复列出来没用，人还得自己猜
留哪个；本工具按来源分级给出**去留建议**，这才是「高效」。

分级（按业务价值，不是按字节数）：
  A 高价值·可清理   资产原件 ↔ 报告副本      ——且副本**没有被任何活引用**
  B 需人工判断      动画库镜像 ↔ 资产原件 / 副本被活引用（删了断链裂图）
  C 需人工判断      跨资产 / 待认领 ↔ 资产   ——可能是复制粘贴错误或待归档
  D 低价值·派生     报告内部互重 / incoming   ——派生数据可清理其一

引用检查（2026-12-01 补，修 A 级误判）：只看路径前缀"报告=派生可删"是错的——
reports/defect/ 里的贴图常是 defect 读数 `textures[].img` 指向的**同目录兄弟文件**，
viewer 按 JSON 自身 URL 拼文件名加载（app.js drawUV），删了台账 UV 页直接裂图；
docs 里也会被声明为交付件（如 docs/121 的 unicorn_tripo_basecolor.jpg）。
故对每份副本扫活引用：defect json / docs / asset.json 指针 / 代码硬编码命中即
**降到 B「被引用·勿删」**，宁可漏删不误删。自指清单（dedup_files.json /
backup_file_list.txt）排除，否则它们罗列所有文件名会让每份副本都"被引用"。

只读纪律：本工具**只报不删**。要删必须人逐条确认、走回收站，不在工具里做。
排除：第三方 clone/引擎/缓存/快照/工具源码——不排除 $dst 与 upstream 则整份报告是废数
（实测 `$dst` = MikuMikuDance 安装包，自带 MMD 内嵌的 Python `Lib/` 标准库树，
几十个「重复文件」全是 CPython 自带，与本项目资产无关。2026-12-02 整夹移出仓库 →
`D:/GameDev/sandbox/MikuMikuDance`；名单保留，同名目录再出现仍跳）。

GBK 防护：main() 里 sys.stdout.reconfigure(utf-8)，Windows 控制台中文路径会炸。
"""
from __future__ import annotations

import collections
import hashlib
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import SNAPSHOT_BACKUP_DIR  # 单一来源（docs/148）

# 整夹跳过：第三方 / 缓存 / 快照 / 引擎自带。$dst 是 MMD 安装包（自带 Python 树），
# upstream 是 6 个第三方 clone（509 个 md），混进来结果全是它们的重复。
SKIP_DIRS = {
    ".git", "upstream", "$dst", "node_modules", "__pycache__", ".workbuddy",
    "vendor", "sandbox", "legacy", "papers", "reference", SNAPSHOT_BACKUP_DIR,
}
# .work 全仓通用试验夹；但 _rigcheck/reports 要扫（副本常躺在那），故 _rigcheck 本身不跳。
WORK_DIRS = {".work"}
# 工具仓源码（.py/.cmd/.sh）自身重复无业务意义，跳过；reports/ 保留。
TOOL_SRC_EXT = {".py", ".cmd", ".sh", ".pyc"}
# 引用扫描读的文本类型
REF_TEXT_EXT = {".json", ".md", ".py", ".js", ".html", ".css"}
# 自指/全量清单：它们罗列所有文件名，不是"依赖"，收进来会让每份副本都假引用
REF_SELF_FILES = {"dedup_files.json", "backup_file_list.txt"}


def _skip(rel: str) -> bool:
    """按相对路径判定是否跳过。rel 用 posix 分隔符。"""
    parts = rel.split("/")
    if any(p in SKIP_DIRS for p in parts):
        return True
    if any(p in WORK_DIRS for p in parts):
        return True
    if parts[0] == "_rigcheck" and len(parts) > 1:
        if parts[1] == "reports":
            return False            # 报告副本要扫
        # 工具仓其他文件：源码跳过，其余（如 README）也跳过——与资产查重无关
        return True
    return False


def _classify(rel: str) -> tuple[str, str]:
    """返回 (来源域, 角色标签)。角色标签用于去留建议。"""
    p = rel.replace("\\", "/")
    if p.startswith("_rigcheck/reports/") or p.startswith("reports/"):
        return "report", "派生副本"
    if p.startswith("_animlib/"):
        return "animlib", "动画库镜像"
    if p.startswith("_rigcheck/incoming"):
        return "incoming", "待认领"
    # 资产目录：角色名/服装/绑定成品|生成源|参考图/...（排除下划线开头的工具/隐藏夹）
    if "/" in p and not p.startswith("_"):
        return "asset", "资产原件"
    return "other", "其他"


def collect_refs(root: Path, targets: set[str]) -> dict[str, list[tuple[str, str]]]:
    """扫描文本文件，找 targets 里的文件名被谁引用 → {文件名: [(引用者rel, 命中字段)]}。

    命中判据：文件名作为完整 token 出现在文本里（前后不是字母数字/下划线/点/斜杠），
    避免 `uni_bake_n.png` 误命中 `uni_bake_n@2x.png`。实现为**一条按长度降序的组合正则**
    单遍 finditer + 每文件每目标只记首现（`docs/1004` 同族 A/B：与逐目标 search 逐条等价，
    261MB 语料 195.7s→10.1s，19.3×——逐目标 50 遍全文扫是 `run.py dedup` 190s 的全部来历）。
    字段名用于报告里说明"被谁引用"——尤其 textures[].img 是 viewer 同目录读图的硬引用。
    """
    root = Path(root).resolve()
    hits: dict[str, list[tuple[str, str]]] = {t: [] for t in targets}
    if not targets:
        return hits
    import re
    alts = sorted(targets, key=len, reverse=True)
    # R38-F27：前向断言原把 `/` `\` 也列入「文件名前不能出现的字符」——路径限定引用
    # `refs/x.png`（x 前是 `/`）因此判不命中，副本被误判「无引用/可删」（误删风险）。
    # 路径分隔符**是**合法引用前缀，从前向字符类移除；后向断言保留 `/` `\`（`x.png/` 说明
    # 它是目录名、`x.png.bak` 说明它是别的文件前缀，都不算文件引用）。数字前缀如
    # `uni_bake_n@2x.png` 命中目标 `x.png` 时 x 前是 `2`，仍被 `[A-Za-z0-9]` 拦，不受影响。
    comb = re.compile(r"(?<![A-Za-z0-9_.-])(?:"
                      + "|".join(re.escape(t) for t in alts) + r")(?![A-Za-z0-9_./\\-])")
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and d not in WORK_DIRS]
        for fn in filenames:
            if fn in REF_SELF_FILES:
                continue
            if Path(fn).suffix.lower() not in REF_TEXT_EXT:
                continue
            p = Path(dirpath) / fn
            rel = p.relative_to(root).as_posix()
            if _skip(rel):
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            has_img = '"img"' in text  # 老法每命中重扫一遍全文，这里文件级判一次
            seen: set[str] = set()
            for m in comb.finditer(text):
                t = m.group(0)
                if t in seen:
                    continue
                seen.add(t)
                kind = "textures[].img硬引用" if has_img else "引用"
                hits[t].append((rel, kind))
    return hits


# 去留优先级：资产原件最该留；报告是派生可删；动画库/incoming 需人工。
_KEEP_RANK = {"asset": 0, "animlib": 1, "incoming": 1, "other": 2, "report": 3}


def _asset_keep_subrank(rel: str) -> int:
    """同为 asset 域时谁更该留：绑定成品（交付件）> 生成源（原始件）> 参考图。
    修第 3 组误判：docs/121 把 绑定成品/unicorn_tripo_basecolor.jpg 声明为交付件，
    不能让路径字符序把生成源件排在它前面当"原件"。"""
    p = rel.replace("\\", "/")
    if "/绑定成品/" in p:
        return 0
    if "生成源" in p:
        return 1
    if "/参考图/" in p:
        return 2
    return 3
_SEVERITY = {
    ("asset", "report"): ("A", "资产原件 ↔ 报告副本（删副本不丢数据）"),
    ("animlib", "asset"): ("B", "动画库镜像 ↔ 资产原件（可能有意的独立库，人工定）"),
    ("incoming", "asset"): ("C", "待认领 ↔ 资产原件（确认归属后再动）"),
    ("asset", "asset"): ("C", "跨资产同内容（可能是复制粘贴，人工定）"),
}


def _grade(domains: set[str]) -> tuple[str, str]:
    """按组内来源域组合定严重度与建议。"""
    d = set(domains)
    if d == {"asset", "report"}:
        return _SEVERITY[("asset", "report")]
    if "animlib" in d and "asset" in d:
        return _SEVERITY[("animlib", "asset")]
    if "incoming" in d and "asset" in d:
        return _SEVERITY[("incoming", "asset")]
    if d == {"asset"}:
        return _SEVERITY[("asset", "asset")]
    if d == {"report"} or (d == {"report", "incoming"}):
        return ("D", "报告/待认领内部互重（派生数据，可清理其一）")
    return ("D", "跨来源重复（人工判读）")


_DECLARED_COPY_HINTS = ("副本", "同原目录", "逐字写明", "独立存放", "不改动原目录")


def _volume_asset_key(rel: str) -> str | None:
    """`rigcheck-assets/<资产>/…` / `rigcheck-dist/<资产>/…` → `卷/资产`；其余 → None。

    石山卷（rigcheck-binding）不给键：那里的同名目录是过程现场，不是资产。
    """
    p = rel.split("/")
    if len(p) >= 3 and p[0] in ("rigcheck-assets", "rigcheck-dist"):
        return f"{p[0]}/{p[1]}"
    return None


def _declared_self_copy(root: Path, rels: list[str]) -> str | None:
    """同资产内的「自包含副本」：同一资产键 + 某一份所在目录的 说明.md 自己声明了。

    为什么必须认这一条：`贴图修复（沟槽padding）/` 故意复制一份 obj，让该目录
    「obj+mtl+四图 同 stem」整套可直接当 S4 贴图源（说明.md 逐字写「同原目录，
    UV/拓扑未变」）。按内容哈希看它就是重复，但删掉会打断这份自包含——
    「同一件事」被读成「复制粘贴」，就会误删一份正在服役的证据。

    判据刻意收紧：必须同资产键 + 同目录有 说明.md + 说明里明确写了副本关系。
    Tripo 导出的 `.fbm/` 内/外双写没有说明.md，照旧报 C，不在此列。
    """
    keys = {_volume_asset_key(r) for r in rels}
    if len(keys) != 1 or None in keys:
        return None
    for r in rels:
        note = root / Path(r).parent / "说明.md"
        if not note.is_file():
            continue
        try:
            txt = note.read_text(encoding="utf-8", errors="ignore")[:4000]
        except OSError:
            continue
        if any(h in txt for h in _DECLARED_COPY_HINTS):
            return note.relative_to(root).as_posix()
    return None


def scan(root: Path, min_size_kb: int = 1) -> dict:
    """全仓扫描，返回结构化读数。按 size 预分组，只对同 size 算 sha256（省 IO）。"""
    root = Path(root).resolve()
    by_size: dict[int, list[str]] = collections.defaultdict(list)
    empty = 0
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and d not in WORK_DIRS]
        for fn in filenames:
            p = Path(dirpath) / fn
            rel = p.relative_to(root).as_posix()
            if _skip(rel):
                continue
            if p.suffix.lower() in TOOL_SRC_EXT and rel.startswith("_rigcheck/"):
                continue
            try:
                sz = p.stat().st_size
            except OSError:
                continue
            if sz == 0:
                empty += 1
                continue
            if sz < min_size_kb * 1024:
                continue
            by_size[sz].append(rel)
            scanned += 1

    by_hash: dict[tuple[int, str], list[str]] = collections.defaultdict(list)
    for sz, rels in by_size.items():
        if len(rels) < 2:
            continue
        for rel in rels:
            h = hashlib.sha256()
            try:
                with open(root / rel, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
            except OSError:
                continue
            by_hash[(sz, h.hexdigest())].append(rel)

    # 引用检查：收集所有待判文件名，一次扫描建立"谁引用了它"索引
    dup_rels = [r for rels in by_hash.values() if len(rels) >= 2 for r in rels]
    targets = {Path(r).name for r in dup_rels}
    refs = collect_refs(root, targets)

    groups = []
    for (sz, digest), rels in by_hash.items():
        if len(rels) < 2:
            continue
        domains = {_classify(r)[0] for r in rels}
        grade, advice = _grade(domains)
        # 同资产「自包含副本」降级为 S（已在说明.md 里声明，不是误存）：
        # 内容相同但删了会打断该目录自包含——最典型是贴图修复目录连网格一起复制，
        # 好让「obj+mtl+四图 同 stem」整套可独立当 S4 贴图源。判据见 _declared_self_copy。
        if grade == "C":
            _note = _declared_self_copy(root, rels)
            if _note:
                grade, advice = "S", f"同资产自包含副本（{_note} 已声明），不删"
        # 去留建议：按 rank 排序，rank 最小的标「留」，其余按严重度定标签——
        # 只有 A 级（资产原件↔报告副本）才敢写「可清理」；B/C/D 一律「待人工定」，
        # 免得人照着建议把有意保留的动画库镜像 / 同内容资产给删了。
        ranked = sorted(rels, key=lambda r: (_KEEP_RANK[_classify(r)[0]],
                                            _asset_keep_subrank(r) if _classify(r)[0] == "asset" else 0,
                                            r))
        files = []
        for i, r in enumerate(ranked):
            rrefs = refs.get(Path(r).name, [])
            files.append({"rel": r, "domain": _classify(r)[0],
                          "role": _classify(r)[1],
                          "refs": [{"by": by, "kind": kind} for by, kind in rrefs],
                          "verdict": "留（原件）" if i == 0 else "待人工定"})
        # 关键修正：A 级里若有任一"待删副本"被文本引用 → 整组降到 B，禁止标可删。
        # 只看 i>=1 的副本——原件被 asset.json 指针引用是应该的，不算阻断。
        if grade == "A":
            cited_drops = [f for f in files[1:] if f["refs"]]
            if cited_drops:
                grade = "B"
                advice = ("副本被活引用（报告同目录读图 / docs 声明 / 指针），删了断链裂图——"
                          "须先改引用方或确认可断，人工定")
                for f in files[1:]:
                    if f["refs"]:
                        f["verdict"] = "被引用·勿删"
            else:
                for f in files[1:]:
                    f["verdict"] = "副本（可清理）"
        if grade == "S":
            # 已在说明.md 里声明过的自包含副本：不是「待人工定」，是不该动。
            for f in files:
                f["verdict"] = "已声明副本·勿删"
        groups.append({
            "sha256": digest,
            "size": sz,
            "copies": len(rels),
            "grade": grade,
            "advice": advice,
            "files": files,
        })
    groups.sort(key=lambda g: (g["grade"], -g["size"] * (g["copies"] - 1)))

    waste = sum(g["size"] * (g["copies"] - 1) for g in groups)
    return {
        "scanned": scanned,
        "unique": len(by_hash),
        "groups": groups,
        "waste_bytes": waste,
        "empty_skipped": empty,
        "min_size_kb": min_size_kb,
        "skipped_dirs": sorted(SKIP_DIRS | WORK_DIRS),
    }


def format_report(data: dict, top: int = 30) -> str:
    """人读报告：按严重度分组，每组直接给出去留判断。"""
    out = []
    out.append(f"扫描 {data['scanned']} 个文件（≥{data['min_size_kb']}KB）/ "
               f"重复组 {len(data['groups'])} / 白占 {data['waste_bytes']/1024/1024:.1f} MB")
    if data["empty_skipped"]:
        out.append(f"· 跳过 {data['empty_skipped']} 个空文件（0 字节，hash 相同无意义）")
    label = {"A": "高价值·可清理", "B": "需人工", "C": "需人工", "D": "低价值·派生",
             "S": "已声明副本·不删"}
    for grade in ("A", "B", "C", "S", "D"):
        gs = [g for g in data["groups"] if g["grade"] == grade]
        if not gs:
            continue
        out.append(f"\n【{grade} {label[grade]}】{len(gs)} 组")
        for g in gs[:top]:
            out.append(f"  [{g['copies']}份 × {g['size']/1024:.0f}KB] {g['sha256'][:12]}  {g['advice']}")
            for f in g["files"]:
                out.append(f"      {f['verdict']:<12} {f['rel']}")
                for rf in f.get("refs", [])[:3]:
                    out.append(f"          ↳ {rf['kind']}: {rf['by']}")
    return "\n".join(out)


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="全仓重复文件检测（只读，只报不删）")
    ap.add_argument("path", nargs="?", default=".", help="仓库根")
    ap.add_argument("--min-size-kb", type=int, default=1,
                    help="忽略小于此值的文件（默认 1KB，避开空/极小文件噪音）")
    ap.add_argument("--json", dest="json_path", default=None,
                    help="把结构化读数写到指定 json（如 _rigcheck/reports/dedup_files.json）")
    ap.add_argument("--quiet", action="store_true", help="只写 json 不打印人读报告")
    a = ap.parse_args(argv)

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    data = scan(Path(a.path), min_size_kb=a.min_size_kb)
    if not a.quiet:
        print(format_report(data))
    if a.json_path:
        p = Path(a.json_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(__import__("json").dumps(data, ensure_ascii=False, indent=2),
                     encoding="utf-8")
        print(f"\n读数已写：{p}")
    # 只读工具：即使发现重复也不返回非 0（不阻断任何流程），仅提示
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
