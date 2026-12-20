# -*- coding: utf-8 -*-
"""variant_select.py — 从已落盘的 part_peek 逐件读数聚合「基准版」线索（docs/717）。

    python _rigcheck\\variant_select.py --asset 千恋万花-朝武芳乃        # 只打印
    python _rigcheck\\variant_select.py --asset ... --write              # 落盘

口径（红线：viewer 不算指标，141 §三.1 / 155 §一.2）：
- 只读 reports/part/<资产>/*_parts.json（variant_scan.py 已落的 part_peek 读数），
  **不重算几何、不新增质量分**。排序键是既有读数的固定次序：
  可疑件 → 非流形边 → 绕向冲突边 → 焊后块 → 边界边 → 文件名（docs/717 §四的四项 + 末位兜底）。
- 每个生成源（model_dir）组内排序，跨源不混排（多服饰防串）。
- 排序按 docs/119 §五.2 的焊接健康次序（非流形→绕向→碎裂率→焊后块）；docs/717 §四
  在四项全低时同结论。2026-12-01 suspect 判据收紧（开壳薄片不再算可疑）后，
  1 件之差会翻盘，故以非流形为主序——这是展示排序，不是新判据。
- 同时读出 asset.json.files.gen_version/gen_fbx 的**已登记基准版**，与读数候选分叉时显式标注，
  不静默改指针（docs/717：基准版可替换，替换要同步改指针）。
- 输出的是「候选基准版」+ 名次，**不是最优/最终**（docs/148/717）；
  同批互比、碎≠碎的注记随 JSON 一起落盘，前端照抄不改写。
- **每条名次带 `freshness`**（fresh/stale/missing/unpinned/rev_skew/rev_retyped，docs/720、1091）：靠 part_peek 的
  `src_sha`+`tool_rev` 判「读的是不是盘上这一份」。存量无指纹 = `unpinned`，**不判新鲜也不判陈旧**；
  冠军非 fresh 时写 `warn`，只标注、不改排名、不改指针。
- **同读数簇 `dup_n`/`dup_of`**（docs/720 §三）：同批里 `-uv / -2K / _副本 / 带动作` 这类派生件与本版
  排序键全等，会占掉多个名次；#1 有簇时写进 `warn`，说明「并列由文件名字典序决出」。不删条目。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

from paths_hash import REPO_ROOT  # noqa: E402
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = REPO_ROOT
from proc_io import write_json, read_json  # noqa: E402
from paths import reports_url  # noqa: E402

from rigcheck_util import (duplicate_variant_scope, reports_root, resolve, sha256_of,  # noqa: E402
                           variant_readout_stem, ledger_path, auto_bind_root)

# (键, 展示名)。全部来自 part_peek 已落盘字段，lower_better 恒真（同批互比）。
METRICS = [
    ("n_suspect", "可疑件"),
    ("nonmanifold", "非流形边"),
    ("flip", "绕向冲突边"),
    ("components", "焊后块"),
    ("boundary", "边界边"),
]
ORDER = ("nonmanifold", "flip", "n_suspect", "components")
TIE_BREAK = ("boundary", "name")
CAVEAT = ("同批互比，不对其他资产外推；碎≠碎，可疑件多为发丝/裙褶薄壳（docs/712）。"
          "基准版 = 当前批次加工起点，非最终版、非最优版，可替换（docs/717）。"
          "名次带 freshness 标注：非 fresh 的读数不参与「可信冠军」口径（docs/720、1091）。")

FRESH_STATES = ("fresh", "stale", "missing", "unpinned", "rev_skew", "rev_retyped")

# ── 归口 sidecar 读数（2026-12-15 起）────────────────────────────────────────────
# 选版早先只吃 part_peek 五项（焊接/碎件类），看不到「深穿」「布线」「结构层」——
# 而 ADR-016 把顺序定成 P0 结构 → P1 几何 → P2 拓扑 → P3 迁移。这里补三条 sidecar 通道，
# 目录约定与 part/uv 同级：reports/gate|topo|si/<资产>/<stem>_<suffix>.json。
SIDECARS = {"gate": ("gate", "_g1gate.json"), "topo": ("topo", "_topoflow.json"),
            "si": ("si", "_si_split.json")}

LAYERS = None      # 延迟绑定（fn 定义在下方），见 _layers()

INF = float("inf")


def readout_freshness(rep: dict, cur_rev: int) -> tuple:
    """part_peek 读数 vs 盘上源件的关系——只描述，不改排名、不改指针（docs/720）。

    没有 `src_sha` 时代（TOOL_REV 之前）的存量读数只能判 `unpinned`：源件在盘且 v/f 数对得上
    也不等于同一份字节，别把它读成 fresh。
    """
    f = str(rep.get("file") or "")
    p = resolve(f) if f else None
    if not (p and p.is_file()):
        return "missing", "源件不在盘，这条排名不可追溯"
    if not rep.get("src_sha"):
        return "unpinned", "存量读数无源件指纹（part_peek 打指纹之前跑的），判不了新鲜"
    if sha256_of(p, short=16) != rep.get("src_sha"):
        return "stale", "盘上源件已换（sha 不符），读数是旧件的"
    old = int(rep.get("tool_rev") or 0)
    if old != cur_rev:
        from core import part_peek    # 换义表与 TOOL_REV 同源，别在别处手抄
        gap = part_peek.semantic_gap(old) if old < cur_rev else []
        if gap:
            return "rev_retyped", (f"读数 r{old} 的口径已换：{'；'.join(gap)}——"
                                   f"这些列不能与 r{cur_rev} 并排比")
        return "rev_skew", (f"判据版本 r{old} ≠ 现 r{cur_rev}，"
                            "同批混排不可比（docs/712 suspect 收紧即此类）")
    return "fresh", ""


def aggregate(rep: dict) -> dict:
    """从一份 part_peek 报告聚合五项读数——只求和，不判、不归一。"""
    parts = rep.get("parts") or []
    return {
        "parts": len(parts),
        "n_suspect": sum(1 for p in parts if p.get("suspect")),
        "nonmanifold": sum(int(p.get("nonmanifold_edges") or 0) for p in parts),
        "flip": sum(int(p.get("flip_edges") or 0) for p in parts),
        "boundary": sum(int(p.get("boundary_edges") or 0) for p in parts),
        "components": int(rep.get("raw_components") or 0),
        "verts": int(rep.get("verts") or 0),
        "faces": int(rep.get("faces") or 0),
    }


def sidecar_load(base: Path, stem: str, suffix: str, src_path=None):
    """读一条 sidecar 读数并判新鲜度——返回 (dict|None, freshness, note)。

    新鲜度只认「源件字节对得上」：sidecar 里的 `src_sha`/`src_sha16`/`glb_sha256` 与盘上
    源件比对；不符 → `stale`（不进排序），无指纹 → `unpinned`（进排序但标 partial：判不了
    新鲜，docs/720）。缺文件 → `missing`，不编造。
    """
    jp = base / (stem + suffix)
    if not jp.is_file():
        return None, "missing", ""
    try:
        d = read_json(jp)
    except (OSError, ValueError):
        return None, "missing", "读数解析失败（当缺件处理，不猜）"
    if not isinstance(d, dict):
        return None, "missing", "读数不是对象"
    sha = d.get("src_sha") or d.get("src_sha16") or d.get("glb_sha256")
    if not sha:
        return d, "unpinned", "存量读数无源件指纹"
    if not (src_path and Path(src_path).is_file()):
        return d, "missing", "源件不在盘"
    if sha256_of(Path(src_path), short=16) != str(sha)[:16]:
        return d, "stale", "源件已换（sha 不符），读数是旧件的"
    return d, "fresh", ""


def gate_facts(d: dict) -> dict:
    """从 g1gate JSON 取：verdict / 阻断代码 / 结构层三行的 exec / 结构签收数。"""
    from core.gate_codes import STRUCT_CODES          # 单源：别在选版里手抄代码表
    checks = d.get("checks") or []
    struct = {c.get("code"): c.get("exec") for c in checks if c.get("code") in STRUCT_CODES}
    return {
        "gate_verdict": d.get("verdict"),
        "gate_blocked": [c.get("code") for c in checks if c.get("level") == "BLOCKED"],
        "struct": struct,
        "struct_signed": sum(1 for e in struct.values() if e == "OK"),
    }


def si_facts(d: dict) -> dict:
    """从 si_split JSON 取自交拆账：同件自卷 / 跨件层叠 / 超深度线计数。"""
    return {"si_same": d.get("same"), "si_cross": d.get("cross"),
            "si_deep_same": d.get("deep_same"), "si_deep_cross": d.get("deep_cross"),
            # rev>=2 的 si_split 的 deep_* 是 signed pen 口径；rev1 存量是 max(pen,out)，标注来源
            "si_deep_basis": "pen_depth" if int(d.get("rev") or 1) >= 2 else "max_pen_out"}


def topo_facts(d: dict) -> dict:
    """从 topo_flow JSON 取布线四项 + 面积比/边长变异（键名以 topo_flow 嵌套结构为准）。"""
    q = d.get("quad") or {}
    sg = d.get("singular") or {}
    dn = d.get("density") or {}
    qr = d.get("quad_ratio")
    return {"quad_pct": round(100 * qr, 2) if isinstance(qr, (int, float)) else None,
            "bowtie": q.get("bowtie"), "flip_quad": q.get("flipped"),
            "singular": sg.get("count"), "area_p95": dn.get("area_ratio_p95"),
            "edge_cv": d.get("edge_length_cv")}


STRUCT_KEYS = ("H1_body_whole", "H2_foot_loose", "H3_hand_on_body")


def structure_facts(src_path):
    """P0 结构连通性（矩阵 L1-08）：H1 身体完整 / H2 脚鞋独立 / H3 手在躯干上。

    **现算，不吃 sidecar**：`g1_pick.structure_of` 是这件事的单一实现（`part_peek` 的
    `vertex_comp` + 四条高度带），盘上这点字节就是证据，谈不上「读数过期」。
    算不出来（源件不在盘 / 探针抛异常）返回 `{"err": ...}`——记「未算」，不记「通过」。
    """
    if not (src_path and Path(src_path).is_file()):
        return {"err": "源件不在盘"}
    try:
        from core.structure_probe import structure_of
        return structure_of(str(src_path))
    except (OSError, ImportError, KeyError, IndexError, ValueError, TypeError,
            RuntimeError, AttributeError) as exc:
        return {"err": f"{type(exc).__name__}: {exc}"}


def _k_p0(v):
    """P0：结构硬裁（H1 身体完整 → H2 脚鞋独立 → H3 手在躯干）→ 非自交阻断 → 结构签收数。

    顺序理由：H1 断了要焊（腰线撕开不可逆），H2/H3 要人工切件补权重，都在改拓扑之前发生；
    `g1gate` 的硬阻断（自交以外）同级但更晚（那是网格自身错，修）——所以结构先、阻断后。
    结构算不出来取 INF 沉底（缺读数 ≠ 通过），并在 trace/结论里点名。
    """
    st = v.get("struct_h") or {}
    hard = INF if v.get("gate_verdict") is None else len(
        [c for c in (v.get("gate_blocked") or []) if c != "SELF_INTERSECT"])
    signed = -int(v.get("struct_signed") or 0)
    if "err" in st:
        return (INF, INF, INF, hard, signed, 1)
    return (int(not st.get("H1_body_whole")), int(not st.get("H2_foot_loose")),
            int(not st.get("H3_hand_on_body")), hard, signed, 0)


def _k_p1(v):
    """P1 几何可用性：深穿 → 非流形边 → 绕向冲突边（矩阵 L2-04/L0-05）。

    深度线以上的穿模是真缺陷，非流形与绕向是「面本身站不住」（翻面/负体积/开缝），
    三者都回答「这版能不能用」，故同层；碎件数量属于可迁移性，放 P3。
    缺 sidecar 深穿读数时退化为「只看非流形/绕向」，并在 trace 里点名。
    si_split rev>=2 起 `deep_same/deep_cross` 为有符号 pen_depth（真扎入），外凸不计入。
    """
    m = v["metrics"]
    deep = INF if v.get("si_deep_same") is None else (
        int(v["si_deep_same"]) + int(v.get("si_deep_cross") or 0))
    return (deep, int(m["nonmanifold"]), int(m["flip"]))


def _k_p2(v):
    """P2：奇异点 → 蝶形 → 四边翻转 → 面积比 p95 → 四边占比（越高越好，取负）。"""
    if v.get("singular") is None:
        return (INF,) * 5
    return (int(v["singular"]), int(v.get("bowtie") or 0), int(v.get("flip_quad") or 0),
            float(v["area_p95"]) if v.get("area_p95") is not None else INF,
            -float(v.get("quad_pct") or 0))


def _k_p3(v):
    """P3 可迁移性：可疑件 → 焊后块 → 边界边（拆得开不开、碎到什么程度，docs/119 §五.2）。"""
    m = v["metrics"]
    return (int(m["n_suspect"]), int(m["components"]), int(m["boundary"]))


def _layers():
    return (("P0", "结构层/硬阻断", _k_p0),
            ("P1", "几何可用性（深穿/非流形/绕向）", _k_p1),
            ("P2", "布线拓扑", _k_p2),
            ("P3", "可迁移性（碎件/块/边界）", _k_p3))


def layered_order(pool):
    """按 ADR-016 的 P0→P3 硬次序做**字典序**排序，不产生任何加权分。

    层内是既有读数比大小，层间是矩阵规定的优先级；缺读数的版本在该层取 `INF` 沉底并在
    trace 里点名（「没有读数」不等于「读数好」，见 docs/720）。
    """
    def key(v):
        out = []
        for _tag, _label, fn in _layers():
            out.extend(fn(v))
        return tuple(out) + (v["name"],)

    ordered = sorted(pool, key=key)
    trace = []
    for tag, label, fn in _layers():
        got = [(v, fn(v)) for v in ordered if fn(v)[0] != INF]
        if not got:
            trace.append(f"{tag} {label}：全组无读数，本层未参与")
            continue
        best = min(k for _, k in got)
        wins = [os.path.splitext(os.path.basename(v["name"]))[0] for v, k in got if k == best]
        miss = len(ordered) - len(got)
        trace.append(f"{tag} {label}：最优 {'、'.join(wins)}" + (f"（{miss} 版缺读数，沉底）" if miss else ""))
    return ordered, trace


def dimension_winners(pool):
    """逐维度冠军——用来显式暴露「不同维度指向不同版本」，不合成总分（docs/717）。"""
    dims = []

    def add(label, fn, fmt):
        # 只有 ≥2 版有读数时「冠军」才有意义（单版算不出分歧）；写成 if 块而不是早退，
        # 免得与外层 `return [...]` 混成 toollint mixed-return。
        got = [(v, fn(v)) for v in pool if fn(v)[0] != INF]
        if len(got) >= 2:
            best = min(k for _, k in got)
            wins = [os.path.splitext(os.path.basename(v["name"]))[0] for v, k in got if k == best]
            dims.append({"dimension": label, "winner": "、".join(wins), "value": fmt(best)})

    add("结构与硬阻断", _k_p0,
        lambda k: ("结构未算" if k[0] == INF else
                   "结构 %s / 非自交阻断 %s 项 / 签收 %d 条"
                   % ("".join("×" if k[i] else "OK" for i in range(3)),
                      "—" if k[3] == INF else int(k[3]), -k[4])))
    add("几何可用性", _k_p1,
        lambda k: ("超深度线 %s 处 / 非流形 %d / 绕向 %d"
                   % ("—" if k[0] == INF else int(k[0]), k[1], k[2])))
    add("布线拓扑", _k_p2, lambda k: "奇异 %d / 蝶形 %d / 翻转 %d" % (k[0], k[1], k[2]))
    add("可迁移性", _k_p3, lambda k: "可疑 %d / 块 %d / 边界 %d" % (k[0], k[1], k[2]))
    # 并列（全组最优）不是冲突：四版一样好时没有分歧可言
    return [d for d in dims if len(pool) > len(d["winner"].split("、"))]


def uv_islands_of(udir: Path, read_stem: str, src_path=None):
    """从归口 UV 读数（reports/uv/<资产>/<stem>_uv.json）取岛数；缺读数/零 UV 返回 None。

    返回 (岛数, 新鲜度, 口径) 三元组，口径 = "welded"（OBJ rev3 起）| "raw"（GLB/旧读数）。
    新鲜度沿用 docs/720 五态：uv_peek 带 `tool_rev`+`src_sha`
    （2026-12-02 评审 B4-#1 补）时同 part_peek 口径判 fresh/rev_skew；旧 OBJ 存量（无
    tool_rev，判读已随焊接感知翻转）判 unpinned，不参与「可信岛数」口径。GLB 读数（
    glb_uv_peek 落盘键同样是 `uv_islands`，`islands` 只在其 grade() 内存 dict 里——
    评审 B4-#4 实测 25 份 0 份有顶层 islands 键，旧注释的「GLB=islands」是错的）自带
    `rev`+`glb_sha256` 但没有 OBJ 源件指纹对应物，保守按「读数在盘即 unpinned」判。
    **岛数判别力只在同源内成立**（评审 B4-#3：混元 ≈31 面/岛逐面布线 vs Tripo ≈70 面/岛
    一致布线，跨源比岛数是不同量纲——混元批岛数高不是焊接碎片也不是质量差，是 UV 策略）。

    2026-12-02（uv_peek rev3）同口径收口：OBJ 读数同时带 `uv_islands`（原始导出口径）与
    `uv_islands_welded`（0.1mm 虚拟焊接口径）。**多版比较一律取焊后口径**——原始岛数会被
    同坐标重复顶点切碎虚高（茉子私服 v2/v3/v4 原始 2,257/2,207/2,039 → 焊后 562/630/629，
    「v4 岛最少」的旧结论在焊后口径下不成立）。GLB 读数没有 weld 概念，仍取 `uv_islands`。
    """
    jp = udir / (read_stem + "_uv.json")
    if not jp.is_file():
        return None, "missing", ""
    try:
        d = read_json(jp)
    except Exception:
        return None, "missing", ""
    # OBJ rev3 起优先焊后口径；GLB/旧读数回落到原始键。口径随返回值一起透出，
    # 免得前端把「焊后 562」与「原始 2,257」并排比（这正是旧版选版错误的形态）。
    if isinstance(d.get("uv_islands_welded"), (int, float)):
        v, basis = d["uv_islands_welded"], "welded"
    else:
        v, basis = d.get("uv_islands"), "raw"
    if not isinstance(v, (int, float)):
        return None, "unpinned", basis   # 零 UV 件只有 {file,vt,verdict}，无岛数键
    from core import uv_peek
    try:
        rev = int(d.get("tool_rev") or 0)   # 旧存量可能是日期串（'2026-12-01b'），判不了新鲜
    except ValueError:
        return int(v), "unpinned", basis
    if not d.get("tool_rev"):
        return int(v), "unpinned", basis   # 旧口径存量（2026-12-02 前）：判不了新鲜，别当现行判据
    if rev != uv_peek.UV_TOOL_REV:
        gap = uv_peek.uv_semantic_gap(rev)
        return int(v), ("rev_retyped" if gap else "rev_skew"), basis
    # R38-F20：原版只比 tool_rev 就判 fresh，漏了 src_sha——源件被替换/重导（同路径新内容）后
    # 岛数仍标 fresh 上屏，违反 docs/720「新鲜度靠 src_sha+tool_rev 判」。对齐 readout_freshness：
    # 有指纹且不符 → stale；无指纹 → unpinned（别把存量读成现行判据）。
    if d.get("src_sha"):
        p = Path(src_path) if src_path else None
        if not (p and p.is_file()):
            return int(v), "missing", basis
        if sha256_of(p, short=16) != d.get("src_sha"):
            return int(v), "stale", basis
    else:
        return int(v), "unpinned", basis
    return int(v), "fresh", basis


def registered_baseline(root: Path, adir: str) -> str:
    """asset.json 已登记的基准版 stem（files.gen_obj 优先，旧账回落 gen_fbx）；无指针返回 ''。"""
    ad = root / adir
    p = ledger_path(ad, auto_bind_root(root))   # 账本可能在 dist（2026-12-03）
    if not p.is_file():
        return ""
    try:
        f = (read_json(p).get("files") or {})
    except Exception:
        return ""
    # 2026-12-06：gen_obj 是最终几何源；gen_fbx 可能还指智能网格旧动作件，不能优先。
    gen = f.get("gen_obj") or f.get("gen_fbx") or ""
    # 存量 asset.json 的 gen_* 是路径字符串，新写法可能包一层 {path:...}（两种都认）
    path = gen.get("path") if isinstance(gen, dict) else gen
    return os.path.splitext(os.path.basename(str(path or "")))[0]


def build(root: Path, rec: dict, dups: set | None = None, inner: dict | None = None,
          adir: str | None = None, tool_root: Path | None = None) -> dict | None:
    """按资产登记的生成源分组，聚合并排序；没有任何逐件读数时返回 None。

    `tool_root` 钉住读数所在的工具仓（reports 不随资产根漂）；省略时按单仓布局
    兼容老调用——生产 main 与 variant_scan 透传显式根。
    """
    adir = adir or rec.get("dir")
    if not adir:
        return None
    if dups is None or inner is None:
        _dups, _inner = duplicate_variant_scope(rec)
        dups = _dups if dups is None else dups
        inner = _inner if inner is None else inner
    rep = reports_root(tool_root or root)
    pdir = rep / "part" / adir
    udir = rep / "uv" / adir
    sdir = {k: rep / v[0] / adir for k, v in SIDECARS.items()}   # gate / topo / si
    from core import part_peek    # TOOL_REV 单源：判据版本从探针本体读，别在这里手抄（docs/720）
    cur_rev = part_peek.TOOL_REV

    def _fresh(rep: dict) -> tuple:
        return readout_freshness(rep, cur_rev)

    variants = []
    for md in rec.get("model_dirs") or []:
        md_rel = str(md.get("dir") or "").replace("\\", "/")
        prefix = md_rel[len(adir) + 1:] if adir and md_rel.startswith(adir + "/") else md_rel
        inner_stems = inner.get(md["dir"], set())
        # R38-F61：与 variant_scan._iter_source_variants 对称——同 stem 双格式（v1.obj+v1.glb）
        # 的读数名带格式标记，读侧也要按同规则拼，否则找不到文件。
        stem_exts: dict[str, set[str]] = {}
        for _n in (md.get("objs") or []) + (md.get("glbs") or []):
            _s = os.path.splitext(os.path.basename(str(_n).replace("\\", "/")))[0]
            stem_exts.setdefault(_s, set()).add(os.path.splitext(str(_n).replace("\\", "/"))[1].lower())
        for n in (md.get("objs") or []) + (md.get("glbs") or []):
            base_stem = os.path.splitext(os.path.basename(n))[0]
            inner_dup = base_stem in inner_stems
            read_stem = variant_readout_stem(md["dir"], n, base_stem in dups, inner_dup)
            if len(stem_exts.get(base_stem, set())) > 1:
                ext = os.path.splitext(str(n).replace("\\", "/"))[1].lower()
                read_stem = f"{read_stem}{ext}"
            jp = pdir / (read_stem + "_parts.json")
            if not jp.is_file():
                continue
            try:
                rep = read_json(jp)
            except Exception:
                continue
            if rep.get("error") or not isinstance(rep.get("parts"), list):
                continue
            variants.append({
                "name": f"{prefix}/{n}" if (base_stem in dups or inner_dup) else n,
                "group": md_rel,
                "source": reports_url("part", adir, jp.name),
                "metrics": aggregate(rep),
            })
            # 生成源 UV 岛数（720 §三② 归口）：只随读数透出，不进 ORDER 排序——
            # 混元批与 Tripo 批有无 UV 的组合差太大，硬排序会把零 UV 件全排到尾部假赢。
            # 带新鲜度（uv_uv freshness）：旧口径/缺指纹的岛数标注 unpinned/rev_skew/rev_retyped，
            # **跨源比岛数是不同量纲**（评审 B4-#3），同源内比较才有效。
            # 源件盘上路径：**以 part_peek 自己写进读数的 `file` 为准**（它知道六仓落点），
            # 不再用 root/md["dir"]/n 硬拼——资产在 rigcheck-assets 里时那条路径根本不存在，
            # gate/si 的 sha 判据会一律判 missing（2026-12-15 实测：topo 无 sha 反而"加载成功"，
            # 于是 P2 有读数、P0/P1 全缺，看起来像"没跑过"）。
            # resolve() 只做「仓库落点映射」，不保证文件存在（无扩展名的历史写法则必然落空），
            # 所以还要再判一次 is_file；落空就退回按 model_dir 拼。
            src_full = resolve(str(rep.get("file") or ""))
            if not (src_full and Path(src_full).is_file()):
                src_full = root / md["dir"] / n
            isl, isl_fresh, isl_basis = uv_islands_of(udir, read_stem, src_full)
            if isl is not None:
                variants[-1]["uv_islands"] = isl
                variants[-1]["uv_freshness"] = isl_fresh
                variants[-1]["uv_islands_basis"] = isl_basis
            src_path = src_full
            # P0 结构硬裁（L1-08）现算：与 g1_pick 共用一份实现，避免选版与指标卡两套结论
            variants[-1]["struct_h"] = structure_facts(src_path)
            sidecar_missing = []
            for kind, (sub, suffix) in SIDECARS.items():
                d, fr, note = sidecar_load(sdir[kind], read_stem, suffix, src_path)
                setattr_key = {"gate": "gate_freshness", "topo": "topo_freshness",
                               "si": "si_freshness"}[kind]
                variants[-1][setattr_key] = fr
                if d is None or fr in ("stale", "missing"):
                    sidecar_missing.append(kind)
                    if note:
                        variants[-1].setdefault("sidecar_notes", []).append(f"{kind}: {note}")
                    continue
                if kind == "gate":
                    variants[-1].update(gate_facts(d))
                elif kind == "topo":
                    variants[-1].update(topo_facts(d))
                else:
                    variants[-1].update(si_facts(d))
            variants[-1]["sidecar_missing"] = sidecar_missing
            variants[-1]["freshness"], variants[-1]["freshness_note"] = _fresh(rep)
    if not variants:
        return None
    groups = {}
    for v in variants:
        groups.setdefault(v["group"], []).append(v)
    pointer = registered_baseline(root, adir)
    warn = []
    recommendations = {}
    for group in groups:
        # 旧口径名次留档（焊接/碎件五项的字典序），不删——它是 P3 那一层的输入，
        # 也是老前端/老结论的对照基线；新名次按 ADR-016 的 P0→P3 分层。
        legacy = sorted(groups[group], key=lambda v: tuple(
            [v["metrics"][k] for k in ORDER] + [v["metrics"]["boundary"], v["name"]]))
        legacy_rank = {id(v): i for i, v in enumerate(legacy, 1)}
        ordered, layer_trace = layered_order(groups[group])
        cand = os.path.splitext(os.path.basename(ordered[0]["name"]))[0]
        # 可信子集 = 读数额与盘上源件指纹对得上（fresh）。存量全是 unpinned，
        # 重跑 part_peek 才会转 fresh——这是「名次能不能信」的唯一判别路径（docs/720）。
        trusted = {id(v): i for i, v in enumerate(
            [x for x in ordered if x["freshness"] == "fresh"], 1)}
        if ordered[0]["freshness"] != "fresh":
            nxt = next((v for v in ordered if id(v) in trusted), None)
            warn.append(f"{group}: #1（{cand}）读数非新鲜（{ordered[0]['freshness']}）"
                        + (f"，可信榜首是 {os.path.splitext(os.path.basename(nxt['name']))[0]}" if nxt
                           else "，本组无可信读数——重跑 variant_scan 后再选版"))
        # 同读数簇（docs/720 §三）：-uv / -2K / _副本 / 带动作 这类派生件与本版排序键全等，
        # 会被当成「另一版」占掉名次，且并列时由文件名字典序决出冠军。只标注，不删条目、不改指针。
        sig_of = {id(v): tuple(v["metrics"][k] for k in ORDER) + (v["metrics"]["boundary"],)
                  for v in ordered}
        for v in ordered:
            twins = [x for x in ordered if sig_of[id(x)] == sig_of[id(v)]]
            v["dup_n"] = len(twins)
            v["dup_of"] = os.path.splitext(os.path.basename(min((x["name"] for x in twins),
                                                                key=lambda s: (len(s), s))))[0]
        if ordered[0]["dup_n"] > 1:
            sib = [os.path.splitext(os.path.basename(x["name"]))[0] for x in ordered
                   if sig_of[id(x)] == sig_of[id(ordered[0])] and x is not ordered[0]]
            warn.append(f"{group}: #1（{cand}）与 {'、'.join(sib[:6])}"
                        + (f" 等 {len(sib)} 件" if len(sib) > 6 else "")
                        + " 排序键全等（同版派生件/重导出）——本组并列，"
                          "名次实由文件名字典序决出，不是这些版互比出来的")
        # 指针只属于某生成源：gen_fbx 路径里没有该源目录就不标它（多服饰防串）
        hit = any(pointer and os.path.splitext(pointer)[0] ==
                  os.path.splitext(os.path.basename(v["name"]))[0] for v in ordered)
        # 结构硬裁未过的版本要逐个点名：它可能在后三层样样更优，却按 L1-08 根本不能当基准版
        for v in ordered:
            sth = v.get("struct_h") or {}
            vs_stem = os.path.splitext(os.path.basename(v["name"]))[0]
            if "err" in sth:
                warn.append(f"{group}: {vs_stem} 结构硬裁未算（{sth['err']}）——该版按结构层沉底，判不了不等于合格")
            else:
                bad = [n for n in STRUCT_KEYS if not sth.get(n)]
                if bad:
                    warn.append(f"{group}: {vs_stem} 结构硬裁未过 {'、'.join(bad)}"
                                "——按 L1-08 不能当基准版（焊腰/切脚这类操作不可逆，须先做）")
        dims = dimension_winners(groups[group])
        for i, v in enumerate(ordered, 1):
            v["rank"] = i
            v["legacy_rank"] = legacy_rank.get(id(v), 0)
            v["is_baseline"] = (i == 1)
            v["rank_trusted"] = trusted.get(id(v), 0)
            v["trusted"] = id(v) in trusted
            v["registered_baseline"] = pointer if hit else ""
            v["pointer_matches"] = bool(hit and v["is_baseline"] and cand == pointer)
            v["basis"] = ("按 ADR-016 分层：P0 结构/硬阻断 → P1 自交深穿 → P2 布线拓扑 → "
                          "P3 焊接/碎件（同批互比，无加权分）；缺读数的层取 INF 沉底并标注")
        # 结论对象：只有 P0 齐、读数不残时才是「推荐」，否则一律「候选基准版」并写清为什么
        top = ordered[0]
        why = []
        p0_block = [c for c in (top.get("gate_blocked") or []) if c != "SELF_INTERSECT"]
        if p0_block:
            why.append("P0 有非自交硬阻断：" + "、".join(p0_block))
        if top.get("gate_verdict") is None:
            why.append("缺 g1gate 读数（reports/gate/ 无此版），P0 只能按旧口径判")
        elif not top.get("struct"):
            why.append("g1gate 读数里没有结构层三行（旧 rev 产物）——P0 实际未覆盖，重跑 g1gate 再选")
        elif not top.get("struct_signed"):
            why.append("结构层三行未签收（P0 未完成，ADR-016）：" +
                       "、".join(f"{k}={v}" for k, v in sorted(top["struct"].items())))
        sth = top.get("struct_h") or {}
        if "err" in sth:
            why.append(f"P0 结构硬裁未算（{sth['err']}）——这一层没有证据，不能算通过")
        else:
            dead = [n for n in STRUCT_KEYS if not sth.get(n)]
            if dead:
                why.append("P0 结构硬裁未过（L1-08，g1_pick 口径）：" + "、".join(dead)
                           + "——按矩阵此版不能当基准版，须先焊/切件再比")
        lack = [k for k in ("si_deep_same", "singular") if top.get(k) is None]
        if lack:
            why.append("缺 " + "、".join(lack) + " 读数，该层未参与比较")
        # 冲突 = 某维度的冠军集合里没有当选版（并列冠军不算：四版同好没有分歧）
        conflicts = [d for d in dims if cand not in d["winner"].split("、")]
        rec = {
            "stem": cand,
            "wording": (f"推荐 {cand} 作为基准版" if not why
                        else f"候选基准版 {cand}（不构成推荐）"),
            "reasons": why,
            "layers": layer_trace,
            "dimensions": dims,
            "conflicts": [f"{d['dimension']} 指向 {d['winner']}（{d['value']}）" for d in conflicts],
            "needs_human": bool(why or conflicts),
        }
        recommendations.update({group: rec})
        warn.extend(f"{group}: {c}" for c in rec["conflicts"])
    return {
        "schema": 3,
        "asset": adir,
        "level": "topology",
        "layers": [{"id": t, "label": lb} for t, lb, _ in _layers()],
        "recommendations": recommendations,
        "freshness_tally": {s: sum(1 for v in variants if v["freshness"] == s)
                            for s in FRESH_STATES},
        "warn": warn,
        "metrics": [{"key": k, "label": lab, "lower_better": True} for k, lab in METRICS],
        "order": list(ORDER),
        "tie_break": list(TIE_BREAK),
        "caveat": CAVEAT,
        "variants": variants,
    }


def write_selection(root: Path, rec: dict, dups: set | None = None,
                    inner: dict | None = None, tool_root: Path | None = None) -> Path | None:
    sel = build(root, rec, dups, inner, tool_root=tool_root)
    if not sel:
        return None
    pdir = reports_root(tool_root or root) / "part" / sel["asset"]
    os.makedirs(pdir, exist_ok=True)
    dst = pdir / "_selection.json"
    write_json(dst, sel, indent=1)
    return dst


def main(argv=None) -> int:
    from core import status_scan as _ss
    scan_tree = _ss.scan_tree
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--asset", required=True)
    ap.add_argument("--write", action="store_true", help="落 reports/part/<资产>/_selection.json")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    rec = next((r for r in scan_tree(root)["assets"] if r["dir"] == a.asset), None)
    if rec is None:
        print(f"[variant_select] status.json 无此资产：{a.asset}")
        return 1
    sel = build(root, rec, tool_root=ROOT)
    if not sel:
        print("[variant_select] 无逐件读数（先跑 variant_scan.py）")
        return 1
    for md in rec.get("model_dirs") or []:
        vs = sorted([v for v in sel["variants"] if v["group"] == md["dir"]],
                    key=lambda v: v["rank"])
        if not vs:
            continue
        note = ""
        if vs[0]["registered_baseline"]:
            note = (" ✓与指针一致" if vs[0]["pointer_matches"]
                    else f" ⚠已登记指针={vs[0]['registered_baseline']}（读数候选分叉，未改指针）")
        grec = (sel.get("recommendations") or {}).get(md["dir"]) or {}
        print(f"[variant_select] {md['dir']}：{grec.get('wording') or ('候选基准版 ' + vs[0]['name'])}{note}")
        for line in grec.get("layers") or []:
            print("    · " + line)
        for c in grec.get("conflicts") or []:
            print("    ! 维度冲突：" + c)
        for r in grec.get("reasons") or []:
            print("    ? 不构成推荐：" + r)
        for v in vs:
            m = v["metrics"]
            si = ("深穿%d（同件%d/跨件%d）" % (v["si_deep_same"] + v["si_deep_cross"],
                                                v["si_deep_same"], v["si_deep_cross"])
                  if v.get("si_deep_same") is not None else "深穿—")
            tp = ("四边%.1f%%/奇%d/蝶%d" % (v["quad_pct"], v["singular"], v["bowtie"])
                  if v.get("singular") is not None else "布线—")
            sth = v.get("struct_h") or {}
            st = ("结构未算" if "err" in sth else
                  "结构 " + "".join("×" if not sth.get(n) else "OK" for n in STRUCT_KEYS))
            print(f"  #{v['rank']}（旧 #{v['legacy_rank']}）{v['name']}: {st} | 可疑{m['n_suspect']} "
                  f"非流形{m['nonmanifold']} 绕向{m['flip']} 焊后块{m['components']} "
                  f"边界{m['boundary']} | {si} | {tp}")
    if a.write:
        dst = write_selection(root, rec, tool_root=ROOT)
        print(f"[variant_select] 已落盘 {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
