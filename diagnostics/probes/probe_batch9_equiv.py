# -*- coding: utf-8 -*-
"""第九批等价性探针：core.weight.weight_vec / weight_matrix、core.cli.kv_opts。

基线不是手抄的——全部从 `git show <BASE>:<file>` 取改造前源码，exec 成对照函数，
同一份（假/真）输入喂两版比输出。

用法：
  python3 probe_batch9_equiv.py            # 假对象 + argv 向量（纯 python，无需 bpy）
  $RIGCHECK_BLENDER -b -P probe_batch9_equiv.py -- <rig.glb>   # 追加真资产读数
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402

import os
import random
import subprocess
import sys
import textwrap

import numpy as np

BASE = os.environ.get("BASE", "e1a8794~1")   # 第九批前（HEAD 已含新实现，基线必须钉住）
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from core.weight import group_index_map  # noqa: E402
from core import cli, weight  # noqa: E402
from core.verdict import emit  # noqa: E402  （唯一出口：core/verdict.py）

fails = []
# 命令行在模块导入时抓一次：probe_kv 会临时改写 sys.argv 做对照，之后还会用到真参数
ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def ck(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("  " + detail if detail else ""))
    if not ok:
        fails.append(name)


def old_src(path, startswith, n=None):
    """取改造前的函数/代码块原文（从 git 里，不手抄）。"""
    txt = run_capture(["git", "show", f"{BASE}:{path}"], cwd=ROOT, check=True).stdout.splitlines()
    i = next(k for k, ln in enumerate(txt) if ln.startswith(startswith))
    if n is None:                                    # 整个 def 块（到缩进回退为止）
        ind = len(txt[i]) - len(txt[i].lstrip())
        j = i + 1
        while j < len(txt):
            ln = txt[j]
            if ln.strip() and (len(ln) - len(ln.lstrip())) <= ind:
                break
            j += 1
        block = txt[i:j]
    else:
        block = txt[i:i + n]
    return textwrap.dedent("\n".join(block))


# ---------- 假对象 ----------
class _G:
    __slots__ = ("group", "weight")

    def __init__(self, g, w):
        self.group, self.weight = g, w


class _V:
    __slots__ = ("index", "groups")

    def __init__(self, i, gs):
        self.index, self.groups = i, gs


class _ME:
    def __init__(self, gs):
        self.vertices = [_V(i, g) for i, g in enumerate(gs)]


def build(rng, nv, ngroups, dup=True):
    """随机网格：每顶点 1~4 个组，允许重复组号（后写覆盖前写，历史行为）。"""
    gs = []
    for _ in range(nv):
        k = rng.randint(0, 4)
        gs.append([_G(rng.randrange(ngroups), round(rng.random(), 6)) for _ in range(k)])
    return _ME(gs), gs


# ---------- 1) weight_vec 对 wgeo.wget ----------
def probe_weight_vec():
    rng = random.Random(20261211)
    src = old_src("tools/weight/wgeo.py", "    def wget(name):")
    ns = {"np": np}
    exec(src, ns)                                     # 定义 wget，读 globals 里的 vg/me
    worst = 0.0
    cases = 0
    for trial in range(40):
        me, _ = build(rng, rng.randint(0, 60), rng.randint(1, 7))
        vg = {f"g{i}": i for i in range(rng.randint(0, 8))}
        ns["me"], ns["vg"] = me, vg
        for name in list(vg) + ["missing", "DEF-foot.L"]:
            a = ns["wget"](name)                      # 旧
            b = weight.weight_vec(me, vg.get(name, -1))  # 新
            cases += 1
            if getattr(a, "shape", None) != b.shape:
                ck("weight_vec 形状", False, f"{a.shape} vs {b.shape}")
                return
            worst = max(worst, float(np.max(np.abs(a - b))) if len(b) else 0.0)
    ck("weight_vec = wgeo.wget", worst == 0.0, f"{cases} 组 maxΔ={worst:.1e}")
    # gi<0 / gi=None / 空网格
    me, _ = build(rng, 12, 3)
    ck("weight_vec gi=-1 → 全零", float(np.abs(weight.weight_vec(me, -1)).sum()) == 0.0)
    ck("weight_vec gi=None → 全零", float(np.abs(weight.weight_vec(me, None)).sum()) == 0.0)
    ck("weight_vec 空顶点表", weight.weight_vec(_ME([]), 0).shape == (0,))


# ---------- 2) weight_matrix 对 wharmonic / wgrad / wshort 的建 W 块 ----------
def probe_weight_matrix():
    rng = random.Random(20261211)
    block = old_src("tools/weight/weight_harmonic.py", "order = [b for b in BONES if mesh.vertex_groups.get(b)]", 8)
    worst = 0.0
    orders_ok = True
    for trial in range(30):
        names = [f"DEF-b{i}.L" for i in range(rng.randint(0, 6))]
        nv = rng.randint(0, 50)
        me, _ = build(rng, nv, max(len(names), 1))
        idx = {n: i for i, n in enumerate(names)}      # 故意不按 0..n 连续

        class _VG:                                    # 仿 Blender：.get / [] 返回"组对象"，index 是属性
            def __init__(self, d):
                self._o = {n: type("G", (), {"index": i, "name": n})() for n, i in d.items()}

            def get(self, n, default=None):
                return self._o.get(n, default)

            def __getitem__(self, n):
                return self._o[n]

        class _MESH:
            vertex_groups = _VG(idx)

        ns = {"np": np, "me": me, "BONES": names, "mesh": _MESH}
        exec(block, ns)                               # order / W
        a_o, a_W = ns["order"], ns["W"]
        b_o, b_W = weight.weight_matrix(me, {n: idx[n] for n in names})
        orders_ok &= (a_o == b_o)
        if a_W.shape != b_W.shape:
            ck("weight_matrix 形状", False, f"{a_W.shape} vs {b_W.shape}")
            return
        if a_W.size:
            worst = max(worst, float(np.max(np.abs(a_W - b_W))))
    ck("weight_matrix 列序", orders_ok, "order 与 BONES 过滤序一致")
    ck("weight_matrix = 旧建 W 块", worst == 0.0, f"maxΔ={worst:.1e}")
    me, _ = build(rng, 7, 3)
    o, W = weight.weight_matrix(me, {})
    ck("weight_matrix 空 gi_map", (o == [] and W.shape == (7, 0)))


# ---------- 3) kv_opts 对 anim_probe_nonla.opts / legacy._argv ----------
def probe_kv():
    old_probe = old_src("anim_probe_nonla.py", "def opts():")
    old_legacy = old_src("legacy/tripo_expr_fix.py", "def _argv():")
    ns1, ns2 = {"sys": sys}, {"sys": sys}
    exec(old_probe, ns1)
    exec(old_legacy, ns2)
    vectors = [
        [],
        ["blender", "-b", "-P", "x.py"],
        ["x.py", "--"],
        ["x.py", "--", "--out", "a.json"],
        ["x.py", "--", "--out", "a.json", "--step", "4"],
        ["x.py", "--", "--out", "a.json", "odd"],
        ["x.py", "--", "-k", "-v"],
        ["x.py", "--", "out", "a", "out", "b"],
        ["x.py", "--", "--", "x"],
        ["x.py", "--", "--out"],
        ["x.py", "--", "", "1"],
        ["x.py", "--", "--k", "v", "standalone"],
    ]
    bad = []
    keep = sys.argv
    for v in vectors:
        sys.argv = list(v)
        a, b = ns1["opts"](), ns2["_argv"]()
        c = cli.kv_opts(v)
        if not (a == b == c):
            bad.append((v, a, b, c))
    sys.argv = keep
    ck("kv_opts = opts = _argv", not bad, f"{len(vectors)} 组 argv")
    for v, a, b, c in bad:
        print("   ", v, a, b, c)
    # payload
    sys.argv = ["x", "--", "a", "b"]
    ck("payload 默认读 sys.argv", cli.payload() == ["a", "b"])
    sys.argv = keep
    ck("payload 无 -- 为空", cli.payload(["x", "-b"]) == [])


# ---------- 4) 真资产读数（Blender 下） ----------
def probe_real():
    argv = ARGV
    if not argv:
        print("SKIP 真资产（未给 rig.glb）")
        return
    try:
        import bpy
    except ImportError:
        print("SKIP 真资产（非 Blender 解释器）")
        return
    path = argv[0]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    src = old_src("tools/weight/wgeo.py", "    def wget(name):")
    block = old_src("tools/weight/weight_harmonic.py", "order = [b for b in BONES if mesh.vertex_groups.get(b)]", 8)
    best = max([o for o in bpy.data.objects if o.type == "MESH"],
               key=lambda o: len(o.data.vertices))
    me = best.data
    vg = group_index_map(best)
    ns = {"np": np, "me": me, "vg": vg}
    exec(src, ns)
    worst_v, worst_m = 0.0, 0.0
    for nm in vg:
        worst_v = max(worst_v, float(np.max(np.abs(ns["wget"](nm) - weight.weight_vec(me, vg[nm])))))
    names = [n for n in vg]
    ns2 = {"np": np, "me": me, "BONES": names, "mesh": best}
    exec(block, ns2)
    o2, W2 = weight.weight_matrix(me, {n: vg[n] for n in names})
    worst_m = float(np.max(np.abs(ns2["W"] - W2))) if W2.size else 0.0
    ck("真资产 weight_vec", worst_v == 0.0, f"{len(vg)} 组 × {len(me.vertices)} 顶点 maxΔ={worst_v:.1e}")
    ck("真资产 weight_matrix", (ns2["order"] == o2) and worst_m == 0.0,
       f"{len(names)} 列 maxΔ={worst_m:.1e}")


if __name__ == "__main__":
    probe_weight_vec()
    probe_weight_matrix()
    probe_kv()
    probe_real()
    print("VERDICT", "PASS" if not fails else "FAIL", fails)          # 人读（老文本不动）
    raise SystemExit(emit("pass" if not fails else "fail", failed=fails))   # 机器读：末行 RESULT
