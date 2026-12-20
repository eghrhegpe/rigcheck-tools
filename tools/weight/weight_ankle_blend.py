# -*- coding: utf-8 -*-
"""weight_ankle_blend.py — 踝区 foot|shin 硬切改渐变（只动权重，扩 N 环，其余一律不碰）

定位依据（ik_edge_field --band）：抬脚 40mm 时 d 最大的边全在脚背前侧
mid≈(x 71–100, y −117…−133, z 31–39mm)，两端各 1.0，一端 DEF-foot、一端 DEF-shin.001。
本脚本把这些边的端点扩 N 环，按 z 在 [z0,z1] 间把「踝系总权重」重新分配给 foot / shin.001，
不新增骨、不改几何、不动带外顶点。

用法：blender -b --factory-startup -P tools/weight/weight_ankle_blend.py -- <in.blend> <out.blend>
      [--z0 0.020] [--z1 0.055] [--rings 2] [--side L] [--dry]
输出：ANKLEBLEND {json}
"""
import bpy
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
import json
import numpy as np
from core.weight import group_name_map  # noqa: E402
from core.scene_boot import open_rig_pair  # noqa: E402
from core.eval import rest_world_array  # noqa: E402
from core.mesh_scan import mesh_adjacency  # noqa: E402

argv = _argv()
SRC, OUT = argv[0], argv[1]
Z0, Z1, RINGS, SIDE = 0.020, 0.055, 2, "L"
DRY = "--dry" in argv
for i, a in enumerate(argv):
    if a == "--z0" and i + 1 < len(argv):
        Z0 = float(argv[i + 1])
    if a == "--z1" and i + 1 < len(argv):
        Z1 = float(argv[i + 1])
    if a == "--rings" and i + 1 < len(argv):
        RINGS = int(argv[i + 1])
    if a == "--side" and i + 1 < len(argv):
        SIDE = argv[i + 1]

arm, ob = open_rig_pair(SRC)
names = group_name_map(ob)
gi = {v: k for k, v in names.items()}
co = rest_world_array(ob)
z = co[:, 2]

FOOT = [n for n in (f"DEF-foot.{SIDE}", f"DEF-foot.{SIDE}.001") if n in gi]
SHIN = [n for n in (f"DEF-shin.{SIDE}.001", f"DEF-shin.{SIDE}", f"DEF-shin.{SIDE}.002") if n in gi]
print("ANKLE groups foot", FOOT, "shin", SHIN)
FS = {gi[n] for n in FOOT}
SS = {gi[n] for n in SHIN}
if not FOOT or not SHIN:
    print("ANKLEBLEND ERROR 缺少目标骨组 foot=%r shin=%r" % (FOOT, SHIN), file=sys.stderr)
    raise SystemExit(2)

# 种子：z 带内且同时沾 foot/shin 的顶点（硬切两侧都在这里）
seed = [v.index for v in ob.data.vertices if Z0 <= z[v.index] <= Z1 and
        any(g.group in FS for g in v.groups) and any(g.group in SS for g in v.groups)]
# 另加：z 带内只沾其中一边的（补齐硬切另一侧）
alone = [v.index for v in ob.data.vertices if Z0 <= z[v.index] <= Z1 and
         (any(g.group in FS for g in v.groups) or any(g.group in SS for g in v.groups))]
sel = set(seed) | set(alone)

# 扩环
adj = mesh_adjacency(ob.data)
front = set(sel)
for _ in range(RINGS):
    nxt = set()
    for vi in front:
        for nb in adj.get(vi, []):
            if nb not in sel:
                nxt.add(nb)
    sel |= nxt
    front = nxt

touched, dsum = 0, 0.0
_expected = {}
for vi in sorted(sel):
    v = ob.data.vertices[vi]
    tw = {}
    for g in v.groups:
        if g.group in FS or g.group in SS:
            tw[g.group] = g.weight
    W = sum(tw.values())
    if W <= 1e-6:
        continue
    t = float(np.clip((z[vi] - Z0) / max(Z1 - Z0, 1e-6), 0.0, 1.0))   # 1=靠踝(给 shin)，0=靠脚背(给 foot)
    # 原值
    old = {k: w for k, w in tw.items()}
    # 目标：foot 系共 W*(1-t)，shin 系共 W*t，按各系原比例分
    fo = sum(w for k, w in old.items() if k in FS) or 1.0
    sh = sum(w for k, w in old.items() if k in SS) or 1.0
    # 目标权重必须**显式写入**：band 里有只挂单边的顶点（零权重补绑留下的），
    # 只改已有 g.weight 会让总权重掉成 0.43，网格半跟不跟——静默坏。
    tgt = {}
    for k, w in old.items():
        if k in FS:
            tgt[k] = tgt.get(k, 0.0) + w / fo * W * (1 - t)
        elif k in SS:
            tgt[k] = tgt.get(k, 0.0) + w / sh * W * t
    if not any(k in SS for k in tgt):
        # 旧实现把已有 foot 份额再加一遍，归一后变 66.7/33.3；缺哪边只补哪边
        tgt[gi[SHIN[0]]] = W * t
    if not any(k in FS for k in tgt):
        tgt[gi[FOOT[0]]] = W * (1 - t)
    tot = sum(tgt.values())
    for k in list(tgt):
        tgt[k] = tgt[k] / tot * W
    # FS/SS 存的是顶点组 index（不是名字）；旧代码 `k in gi` 拿 index 去比 {
    # name:index} 的 key，恒为 False，旧权重从未清除 —— 再 REPLACE/add 后被归一凑成假 1.0
    for k in FS | SS:
        ob.vertex_groups[k].remove([vi])
    written = {k: w for k, w in tgt.items() if w > 1e-4}
    for k, w in written.items():
        ob.vertex_groups[k].add([vi], w, "REPLACE")
    # 兜底归一：band 里混着别的骨（极少）时，确保该点总权重仍是 1，别出现 1.3 这种
    tot_now = sum(g.weight for g in v.groups)
    if abs(tot_now - 1.0) > 1e-3 and tot_now > 1e-6:
        snap = [(g.group, g.weight) for g in v.groups]
        for kk, ww in snap:
            ob.vertex_groups[kk].add([vi], ww / tot_now, "REPLACE")
        written = {k: w / tot_now for k, w in written.items()}
    _expected[vi] = written
    touched += 1
    dsum += float(abs(t - (old.get(list(FS)[0], 0.0) / max(W, 1e-6))))

# 回读校验：被改顶点在 FS|SS 上的总权重必须等于原 W；超差禁止保存
touched_err = 0
_bad_details = []
for vi, exp in _expected.items():
    v = ob.data.vertices[vi]
    got = {g.group: g.weight for g in v.groups if g.group in FS or g.group in SS}
    keys = set(exp) | {k for k, w in got.items() if w > 1e-6}
    if any(abs(got.get(k, 0.0) - exp.get(k, 0.0)) > 1e-4 for k in keys):
        touched_err += 1
        _bad_details.append((vi, {ob.vertex_groups[k].name: round(got.get(k, 0.0), 4) for k in sorted(keys)},
                             {ob.vertex_groups[k].name: round(w, 4) for k, w in exp.items()}))
res = dict(input=SRC.split("/")[-1], side=SIDE, z0=Z0, z1=Z1, rings=RINGS,
           seed_n=len(seed), band_n=len(alone), touched=touched, H_note="weight-only",
           weight_err=touched_err)
print("ANKLEBLEND " + json.dumps(res, ensure_ascii=False))
if touched_err:
    raise RuntimeError("ankle_blend: 写回后 FS|SS 组权重总量不守恒，%d 个顶点超差：%s"
                       % (touched_err, _bad_details[:5]))
if not DRY:
    bpy.ops.wm.save_as_mainfile(filepath=OUT)
    print("ANKLEBLEND saved", OUT)
