"""四条裙判据的跨资产批量评估：同一次 blender 进程里循环跑，逐件输出 JSON 行。

用法: blender -b -P _rigcheck/skirt_rule_eval.py -- <list.txt>
list.txt 每行一个 obj 路径 + 空格 + 标签。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, math, json, bmesh
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from core.reframe import fit
from core import parts
from core.parts import hair as hair_mod, leg as leg_mod, arm as arm_mod, headneck as hn_mod, torso as tq_mod

_MAIN = __name__ == "__main__"
a = sys.argv[sys.argv.index("--") + 1:] if _MAIN else []


def _read_lines(argv):
    """只有 blender 主入口才读 list.txt：import 本模块（_MAIN=False）不触发任何文件 I/O。"""
    if not argv:
        return []
    with open(argv[0], encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip()]


lines = _read_lines(a)


def load(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=path)
    o = max([x for x in bpy.data.objects if x.type == "MESH"], key=lambda x: len(x.data.vertices))
    me = o.data; MW = o.matrix_world
    bm = bmesh.new(); bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5); bm.to_mesh(me); bm.free(); me.update()
    co = [MW @ v.co for v in me.vertices]; n = len(co)
    cx = sum(c.x for c in co) / n; cy = sum(c.y for c in co) / n
    H = max(c.z for c in co) - min(c.z for c in co)
    adj = {}
    for e in me.edges:
        x, y = e.vertices
        adj.setdefault(x, []).append(y); adj.setdefault(y, []).append(x)
    isl, seen = [], set()
    for s0 in range(n):
        if s0 in seen: continue
        st = [s0]; seen.add(s0); vs = []
        while st:
            v = st.pop(); vs.append(v)
            for w in adj.get(v, ()):
                if w not in seen: seen.add(w); st.append(w)
        isl.append(vs)
    INFO = []
    for vs in isl:
        zz = [co[i].z for i in vs]; yy = [co[i].y for i in vs]
        INFO.append(dict(vs=vs, n=len(vs), z0=min(zz), z1=max(zz),
                         rm=max(math.hypot(co[i].x - cx, co[i].y - cy) for i in vs),
                         ay=sum(abs(y) for y in yy) / len(yy)))
    ramp = lambda v, lo, hi: max(0.0, min(1.0, (v - lo) / (hi - lo))) if hi != lo else 1.0
    ctx = dict(co=co, n=n, cx=cx, cy=cy, H=H, isl=INFO, ramp=ramp, adj=adj)
    ctx["ref"] = fit(co, n)
    ctx["isl_of"] = {v: k for k, it in enumerate(INFO) for v in it["vs"]}
    return ctx


def base_claims(ctx):
    """除裙外的部位先认领（顺序与原链一致：发→腿→臂→头颈→躯干）。"""
    taken, owner = set(), {}
    for P in (hair_mod.Hair, leg_mod.Leg, arm_mod.Arm, hn_mod.HeadNeck):   # torso 是兜底，必须最后
        p_ = P()
        for i in p_.claim(ctx, taken).items():
            if i in taken: continue
            taken.add(i[0]); owner[i[0]] = p_.name
    return taken, owner


def rule_A(ctx, taken):
    """绝对 z + 整岛（第一版）"""
    out = {}
    for it in ctx["isl"]:
        if it["n"] >= 300 and it["z0"] > 0.42 and it["z1"] < 0.68 and it["rm"] >= 0.12:
            for i in it["vs"]:
                if i not in taken: out[i] = "skirt"
    return out


def rule_B(ctx, taken):
    """场判据：2.2×r_shin 外径 + 腿管外（第二版）"""
    r = ctx["ref"]; lo = r.z_hem - 0.01 * r.H; hi = r.z_hip + 0.16 * r.H
    rout = 2.2 * r.r_shin
    out = {}
    for i in range(ctx["n"]):
        if i in taken: continue
        p = ctx["co"][i]
        if not (lo <= p.z <= hi): continue
        if math.hypot(p.x - r.cx, p.y - r.cy) < rout: continue
        if min(r.dleg(p)) < 1.25 * r.r_leg(p.z): continue
        out[i] = "skirt"
    return out


def rule_C(ctx, taken):
    """从裙摆种子沿边向上生长（第三版）"""
    r = ctx["ref"]; lo = r.z_hem - 0.02 * r.H; hi = r.z_hip + 0.12 * r.H
    rin = 1.5 * r.r_shin; rseed = 2.0 * r.r_shin
    rad = lambda i: math.hypot(ctx["co"][i].x - r.cx, ctx["co"][i].y - r.cy)
    out = {}; stack = []
    for i in range(ctx["n"]):
        if i in taken: continue
        p = ctx["co"][i]
        if lo <= p.z <= lo + 0.05 * r.H and rad(i) >= rseed:
            out[i] = "skirt"; stack.append(i)
    while stack:
        i = stack.pop()
        for j in ctx["adj"].get(i, ()):
            if j in out or j in taken: continue
            p = ctx["co"][j]
            if not (lo <= p.z <= hi): continue
            if rad(j) < rin: continue
            out[j] = "skirt"; stack.append(j)
    return out


def rule_D(ctx, taken):
    """外壳岛规则（第四版）"""
    r = ctx["ref"]; hi = r.z_hip + 0.12 * r.H; rin = 1.5 * r.r_shin
    out = {}
    for it in ctx["isl"]:
        if it["n"] < 80: continue
        if it["z0"] > r.z_hip + 0.10 * r.H or it["z1"] > r.z_hip + 0.20 * r.H: continue
        if it["z1"] < r.z_hem: continue
        if it["z0"] < r.z_hem - 0.06 * r.H: continue
        ring = [i for i in it["vs"] if ctx["co"][i].z < it["z0"] + 0.03 * r.H and i not in taken]
        if not ring: continue
        rr = sorted(math.hypot(ctx["co"][i].x - r.cx, ctx["co"][i].y - r.cy) for i in ring)
        if rr[len(rr) // 2] < rin: continue
        for i in it["vs"]:
            if i in taken or i in out: continue
            if ctx["co"][i].z <= hi: out[i] = "skirt"
    return out


RULES = {"A_abs_island": rule_A, "B_field": rule_B, "C_grow": rule_C, "D_shell_island": rule_D}

for ln in lines:
    path, tag = ln.rsplit(" ", 1) if " " in ln else (ln, os.path.basename(ln))
    try:
        ctx = load(path)
    except Exception as e:
        print("E " + json.dumps({"tag": tag, "err": str(e)})); continue
    taken, owner = base_claims(ctx)
    r = ctx["ref"]; n = ctx["n"]
    rec = dict(tag=tag, n=n, hem=round(r.z_hem, 3), hip=round(r.z_hip, 3),
               rshin=round(r.r_shin, 4), arm=round(r.y_arm_max, 3),
               yL=round(r.yL, 3), yR=round(r.yR, 3))
    for name, fn in RULES.items():
        out = fn(ctx, taken)
        cnt = len(out)
        if cnt:
            zz = [ctx["co"][i].z for i in out]
            legc = sum(1 for i in out if min(r.dleg(ctx["co"][i])) < 0.9 * r.r_leg(ctx["co"][i].z))
            above = sum(1 for i in out if ctx["co"][i].z > r.z_hip + 0.16 * r.H)
            rec[name] = dict(n=cnt, share=round(cnt / n, 4),
                             z0=round(min(zz), 3), z1=round(max(zz), 3),
                             dz0=round(min(zz) - r.z_hem, 3),
                             leg=round(legc / cnt, 3), above=round(above / cnt, 3))
        else:
            rec[name] = dict(n=0, share=0.0)
    print("J " + json.dumps(rec, ensure_ascii=False))
