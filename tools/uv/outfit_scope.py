"""读数服装归属判定（单一事实源，2026-12-04）。

问题：UV/贴图/形变/总拼图的读数都是平铺目录，文件里没有 outfit 字段；
旧前端按 mtime 取前 3 份当「版本 1/2/3」，在私服视图第一份往往是居家服预算——
挂错图比没图更糟。这里给后端各读数端点统一加水印，前端只按 outfit 过滤，
不再各处散落猜文件名。

判据顺序（越靠前越硬）：
  1. 读数显式 outfit（必须是该资产 status.json 登记过的服装）；
  2. 文件名/路径 token 命中已知服装名或拼音/英文别名（私服/sifu 等）；
  3. 同 stem 在 status.json files.*.raw 里登记过 → 取那条指针的服装；
  4. 都没有 → 归 primary_outfit，并标 outfit_inferred=True（推定，不是证据）。

第 4 条是有意选择：存量老件（fangnai_sym_animated / 朝武芳乃-v4）确实没写服装，
但主线就是 primary；硬标「未归属」会让主服装视图空掉，硬猜具体旁套又可能挂错。
推定件在 UI 上必须带「推定」字样，不能当已登记证据。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (layered migration)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

from proc_io import read_json  # noqa: E402

import os
import re

# 常见别名。中文服装名本身由 token 精确匹配，不必在这里穷举；
# 只补文件名里常见的拼音/英文写法，避免 sifu_v4 这类读数被推到主服装。
ALIASES = {
    "私服": ("sifu", "private", "casual"),
    "校服": ("xiaofu", "school", "uniform", "seifuku"),
    "居家服": ("jujiafu", "home", "loungewear"),
    "常服": ("changfu", "daily"),
    "和服": ("hefu", "kimono"),
    "神刀服": ("shendaofu",),
    "便服": ("bianfu",),
}

_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+|[A-Za-z0-9]+")
_SUFFIX_RE = re.compile(r"(_uv|_tex|_area|_budget|\.json|\.png|\.glb|\.obj)+$", re.I)


def _tokens(*texts):
    out = []
    for t in texts:
        if not t:
            continue
        out.extend(_TOKEN_RE.findall(str(t).replace("\\", "/")))
    return out


def _names_of(asset):
    names = []
    for o in (asset or {}).get("outfits", []) or []:
        n = o.get("name") if isinstance(o, dict) else o
        if n and n not in names:
            names.append(str(n))
    return names


def _raw_paths(node):
    """递归收 status.json files 下所有 raw 路径（含 files.outfits.<服装>）。"""
    if isinstance(node, dict):
        raw = node.get("raw")
        if isinstance(raw, str) and raw:
            yield raw
        for v in node.values():
            yield from _raw_paths(v)
    elif isinstance(node, list):
        for v in node:
            yield from _raw_paths(v)


def _stem(path):
    return _SUFFIX_RE.sub("", os.path.basename(str(path or "").replace("\\", "/"))).lower()


def build_index(asset):
    """asset = status.json 里的一条资产记录（或缺字段时的空 dict）。"""
    names = _names_of(asset)
    files = (asset or {}).get("files", {}) or {}
    primary = files.get("primary_outfit") or (asset or {}).get("primary_outfit") \
        or (names[0] if names else "")
    stems = {}
    # 先收 files.*.raw（越靠前越权威：顶层指针优先于旁套）；同 stem 不覆盖。
    for raw in _raw_paths(files):
        hit = classify({"names": names, "primary": "", "stems": {}}, raw,
                       primary_fallback=False)[0]
        stem = _stem(raw)
        if hit and stem and stem not in stems:
            stems[stem] = hit
    # generation 的 dir 也带服装段（千恋万花-朝武芳乃/私服/生成源（…）），
    # 它的文件名未必与 files 指针同名，但路径 token 已经够判。
    gen_dirs = [g.get("dir") for g in (asset or {}).get("generations", []) or []
                if isinstance(g, dict) and g.get("dir")]
    return {"names": names, "primary": primary, "stems": stems, "gen_dirs": gen_dirs}


def classify(index, *texts, explicit=None, primary_fallback=True):
    """返回 (outfit, inferred)。inferred=True 表示 primary 兜底，不是读数自证。"""
    index = index or {}
    names = index.get("names") or []
    primary = index.get("primary") or ""

    if explicit:
        e = str(explicit)
        if e in names:
            return e, False
        # 显式值可能是「私服·tripo3d-p2」这类带生成源后缀的写法
        for n in names:
            if e.startswith(n):
                return n, False

    toks = _tokens(*texts)
    # 长名优先：服装名有包含关系时（居家服 vs 服）不能被短名抢走。
    for n in sorted(names, key=len, reverse=True):
        if n in toks:
            return n, False
    low = [t.lower() for t in toks]
    for n in names:
        for alias in ALIASES.get(n, ()):
            if alias in low:
                return n, False

    for t in texts:
        if not t:
            continue
        stem = _stem(t)
        stems = index.get("stems") or {}
        if stem and stems.get(stem):
            return stems[stem], False
        # 生成源目录：tokens 已覆盖中文服装名，这里兜别名路径
        for gd in index.get("gen_dirs") or []:
            if stem and stem in _stem(gd):
                g = classify({"names": names, "primary": "", "stems": {}}, gd,
                             primary_fallback=False)[0]
                if g:
                    return g, False

    if primary_fallback and primary:
        return primary, True
    return None, False


def with_outfit(index, record, *fields, explicit_field="outfit"):
    """给一条读数附加归属水印（不改入参）。字段缺失时用 record 自身兜底。

    2026-12-04：读数自带 outfit 时 classify 会走显式分支返回 inferred=False；
    但存量迁移写进去的 outfit 可能是「无线索→primary」的推定件，不能因为改走显式分支
    就洗白成自证。读数明确写了 outfit_inferred=True 的必须原样保留。
    """
    vals = [record.get(f) for f in fields] if fields else [record]
    out, inferred = classify(index, *vals, explicit=record.get(explicit_field))
    if (record.get(explicit_field) == out and record.get("outfit_inferred") is True):
        inferred = True
    return {**record, "outfit": out, "outfit_inferred": inferred}


# —— 产出端入口（2026-12-04 第二轮）——
# 上面函数是读取端水印；下面两个给 Blender 工具在落盘时用同一把尺，
# 让新读数自带 outfit，不再把服装层抹掉后留给 viewer 推定。
def asset_from_outpath(out_path):
    """从 --out 路径反推资产名：reports/<kind>/<资产>/xxx.json。认不出返回 None。"""
    parts = [p for p in str(out_path or "").replace("\\", "/").split("/") if p]
    for i, p in enumerate(parts[:-1]):
        if p in ("defect", "uv", "texture"):
            return parts[i + 1]
    return None


def status_index(asset_dir, reports_dir=None):
    """读 status.json 里指定资产记录 → build_index。缺文件/缺资产返回空 index（判据退化为路径 token）。"""
    rd = reports_dir or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "reports")
    fp = os.path.join(rd, "status.json")
    if not os.path.exists(fp):
        return build_index({})
    try:
        data = read_json(fp)
    except Exception:
        return build_index({})
    for a in data.get("assets", []) or []:
        if a.get("dir") == asset_dir:
            return build_index(a)
    return build_index({})


def stamp_source(index, source, explicit=None):
    """产出端唯一入口：给定源路径（+可选显式 --outfit），返回 (outfit, inferred)。

    工具落盘时把这两个值写进读数；读取端 _stamp_outfit 见 outfit 字段即走显式分支，
    不再退回文件名 token / primary 推定。
    """
    return classify(index, source or "", explicit=explicit)
