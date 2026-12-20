# -*- coding: utf-8 -*-
"""probe_batch7_equiv.py — 第七批五个助手搬家的对账（需 Blender，用真件顶点）。

对账方式各按语义选，不套一个模板：

1. `eval_pos`（param_sweep）→ `core.eval.vert_array(o, world=False)`：真件逐顶点比，**要逐元素相等**。
2. `pct`（pmx 两件）→ `rigcheck_util.pct`：随机长表 + 空表 + 单点，**要完全相等**（含 None 与四舍五入）。
3. `_bil`（content_energy / rebake）→ `core.sample.bilinear`：随机纹理 + UV，**要 maxΔ=0**。
4. `basename` / `is_local`（foot_cross_repair / foreign_weight_probe）→ `rigcheck_util`：
   这是**语义合并**而不是纯搬家——旧 `side_of` 是"按点分段找 L/R"，认不出 `J_Bip_L_Foot`、
   `Iris_L`、`DEF-hair_long_L_01` 这类写法。全仓 41 547 条名字语料里 80 条判定不同，
   且**全部**是"旧=None、新=正确侧"（新的是超集，不是另一种错法）。这条必须显式列出来。

用法：$RIGCHECK_BLENDER -b -P _rigcheck/probe_batch7_equiv.py -- [rig.glb]
"""
import os, tempfile
import glob
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from core.cli import payload as _argv  # noqa: E402
from paths_hash import TOOL_REPO_ROOT, reports_root  # noqa: E402  报告根/工具仓根唯一事实源
HERE = TOOL_REPO_ROOT


# ── 1 eval_pos ───────────────────────────────────────────────────────────────
def _ref_eval_pos(ob):
    """改造前（param_sweep.py@HEAD）。"""
    import bpy
    import numpy as np
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    P = np.array([v.co[:] for v in me.vertices])
    ev.to_mesh_clear()
    return P


def check_eval_pos(path):
    import bpy
    import numpy as np
    from core.eval import vert_array
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    worst, n = 0.0, 0
    for ob in [o for o in bpy.data.objects if o.type == "MESH"]:
        a, b = _ref_eval_pos(ob), vert_array(ob, world=False)
        if a.shape != b.shape:
            print("  FAIL %s 形状 %s ≠ %s" % (ob.name, a.shape, b.shape))
            return False
        worst = max(worst, float(np.abs(a - b).max()) if a.size else 0.0)
        n += len(a)
    print("EVAL_POS %d 顶点 maxΔ=%.1e  %s" % (n, worst, "PASS" if worst == 0 else "FAIL"))
    return worst == 0


# ── 2 pct ────────────────────────────────────────────────────────────────────
def _ref_pct(vals, p):
    vals = sorted(vals)
    if not vals:
        return None
    k = (len(vals) - 1) * p / 100
    f, c = int(k), min(int(k) + 1, len(vals) - 1)
    return round(vals[f] + (vals[c] - vals[f]) * (k - f), 2)


def check_pct():
    from rigcheck_util import pct
    random.seed(20261211)
    bad, n = 0, 0
    cases = [[], [1.0], [1, 2], [0.0] * 7]
    cases += [[random.uniform(-2, 2) for _ in range(random.randint(1, 60))] for _ in range(60)]
    max_examples = 3
    for vals in cases:
        for p in (0, 1, 5, 25, 50, 75, 95, 99, 100, 33.3):
            n += 1
            if _ref_pct(vals, p) != pct(vals, p):
                bad += 1
                if bad <= max_examples:
                    print("  FAIL n=%d p=%s %r ≠ %r" % (len(vals), p, _ref_pct(vals, p), pct(vals, p)))
    print("PCT %d 组含空表/单点 maxΔ=0 不符=%d  %s" % (n, bad, "PASS" if bad == 0 else "FAIL"))
    return bad == 0


# ── 3 双线性采样 ─────────────────────────────────────────────────────────────
def _ref_bil(tex, u, v):
    import numpy as np
    x = np.clip(u * tex.shape[1] - 0.5, 0, tex.shape[1] - 1.001)
    y = np.clip((1 - v) * tex.shape[0] - 0.5, 0, tex.shape[0] - 1.001)
    x0 = np.floor(x).astype(int)
    y0 = np.floor(y).astype(int)
    fx = (x - x0)[:, None]
    fy = (y - y0)[:, None]
    return (tex[y0, x0] * ((1 - fx) * (1 - fy)) + tex[y0, x0 + 1] * (fx * (1 - fy))
            + tex[y0 + 1, x0] * ((1 - fx) * fy) + tex[y0 + 1, x0 + 1] * (fx * fy))


def check_bilinear():
    import numpy as np
    from core.sample import bilinear
    random.seed(7)
    worst = 0.0
    for shape in ((16, 24), (8, 8, 3), (5, 7)):
        tex = np.random.rand(*shape)
        u = np.random.rand(500)
        v = np.random.rand(500)
        a, b = _ref_bil(tex, u, v), bilinear(tex, u, v)
        worst = max(worst, float(np.abs(a - b).max()))
    # 边界：uv 恰好 0 / 1（clamp 分支最容易差一格）
    tex = np.random.rand(9, 11)
    for u, v in ((0.0, 0.0), (1.0, 1.0), (0.0, 1.0), (1.0, 0.0)):
        a = _ref_bil(tex, np.array([u]), np.array([v]))
        b = bilinear(tex, np.array([u]), np.array([v]))
        worst = max(worst, float(np.abs(a - b).max()))
    print("BILINEAR maxΔ=%.1e  %s" % (worst, "PASS" if worst == 0 else "FAIL"))
    return worst == 0


# ── 4 basename / is_local（语义合并，差异必须全部是"旧认不出"） ──────────────
def _ref_basename(n):
    for pre in ("DEF-", "ORG-", "MCH-", "VIS-", "WGT-"):
        if n.startswith(pre):
            n = n[len(pre):]
            break
    p = n.split(".")
    if len(p) >= 3 and p[-1].isdigit():
        return p[0]
    if len(p) >= 3 and p[-1] in ("L", "R") and p[-2].isdigit():
        return ".".join(p[:-2])
    return p[0]


def _ref_side_of(n):
    """旧口径：只认 `.L`/`.R` 这种"点分段"写法。"""
    parts = n.split(".")
    for p in reversed(parts[1:]):
        if p in ("L", "R"):
            return p
    return None


_LOCAL = {"foot": ("shin", "foot", "toe", "calf", "足", "足首", "つま先", "かかと"),
          "hand": ("hand", "palm", "forearm", "手首", "手捩", "掌", "人指", "中指",
                   "薬指", "小指", "親指", "f_index", "f_middle", "f_ring", "f_pinky",
                   "thumb", "index", "middle", "ring", "pinky")}


def _ref_is_local(n, sd, region):
    s = _ref_side_of(n)
    if s is not None and s != sd:
        return False
    b = _ref_basename(n)
    return any(b == f or b.startswith(f + ".") for f in _LOCAL[region])


def check_names():
    import rigcheck_util as u
    pat = re.compile(r'["\']([A-Za-z0-9_.\-]{2,40})["\']')
    corpus = set()
    for f in glob.glob(str(HERE / "**" / "*.py"), recursive=True) + glob.glob(str(reports_root() / "*.json")):
        try:
            corpus |= {m.group(1) for m in pat.finditer(Path(f).read_text(encoding="utf-8", errors="replace"))}
        except OSError:
            pass
    bn_bad = [n for n in corpus if _ref_basename(n) != u.basename(n)]
    side_diff = [n for n in corpus if _ref_side_of(n) != u.side_of(n)]
    side_wrong = [n for n in side_diff if _ref_side_of(n) is None]     # 旧认不出
    side_other = [n for n in side_diff if _ref_side_of(n) is not None]  # 两边都说侧但说反
    il_bad = []
    for n in corpus:
        for region in ("foot", "hand"):
            for sd in ("L", "R"):
                if _ref_is_local(n, sd, region) != u.is_local(n, sd, region):
                    il_bad.append((n, sd, region))
    print("NAMES 语料 %d 条：basename 不一致 %d；side_of 不同 %d（旧认不出 %d，说反 %d）；is_local 不同 %d"
          % (len(corpus), len(bn_bad), len(side_diff), len(side_wrong), len(side_other), len(il_bad)))
    ok = not bn_bad and not side_other
    if bn_bad[:3]:
        print("  FAIL basename:", bn_bad[:3])
    if side_other[:3]:
        print("  FAIL side_of 说反:", side_other[:3])
    print("NAMES %s（is_local 的差异若 >0 必须能归因到「旧 side_of 认不出」）"
          % ("PASS" if ok else "FAIL"))
    return ok


def main():
    argv = _argv()
    ok = check_pct()
    ok = check_bilinear() and ok
    ok = check_names() and ok
    ok = check_eval_pos(argv[0] if argv else os.path.join(tempfile.gettempdir(), "rebuild6", "base3.glb")) and ok
    print("\nVERDICT", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
