"""肩长测定探针（§二十.170）。

要回答：肩关节该放在哪，才能既不在腋下悬空、又不让前臂/手超出网格？

不看单一比例，取五个**可独立测得**的量互相校验：
  1. 手件：若手是独立部件 → 腕 = 手件 dmin，指尖 = 手件 dmax（最硬的锚）
  2. 肘缝：中袖件 dmax 与袖管件 dmin 的重叠中点（布料接缝就是肘）
  3. 腋下外缘：躯干件在手臂高度带上的最大 d（肩关节必在其内侧）
  4. 头宽：头部件 lat 跨度（解剖比例校验用）
  5. 总长：全身 lat 跨度 = 臂展（≈身高，校验用）

输出：每侧一行，含各候选肩点 d，以及 tip−shoulder 与 span/2−shoulder 的差。

用法:
  blender -b --factory-startup -P tools/rig/rig_shoulder_probe.py -- <in.glb|in.blend> [--joints j.json]
"""
import bpy, sys, os, json
import numpy as np
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
from rigcheck_util import read_json  # noqa: E402
from core.eval import rest_world_array  # noqa: E402

A = _argv()
src = A[0]
JNT = read_json(A[A.index("--joints") + 1]) if "--joints" in A else None

if src.lower().endswith(".blend"):
    bpy.ops.wm.open_mainfile(filepath=src)
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=src)

obs = [x for x in bpy.data.objects if x.type == "MESH" and len(x.data.vertices)]
mesh = max(obs, key=lambda o: len(o.data.vertices))
me = mesh.data
P = rest_world_array(mesh)
n = len(P)
spans = P.max(0) - P.min(0)
up = int(np.argmax(spans))
rest = [i for i in range(3) if i != up]
lat = rest[int(np.argmax([spans[i] for i in rest]))]
H = float(spans[up])
lo = float(P[:, up].min())
clat = (float(P[:, lat].max()) + float(P[:, lat].min())) / 2
d = np.abs(P[:, lat] - clat) / H
v = (P[:, up] - lo) / H
side_of = np.where(P[:, lat] - clat > 1e-9, 1, -1)
span_half = float(d.max())

att = me.attributes.get("part")
pid = None
if att is not None:
    pid = np.zeros(n, dtype=np.int64)
    att.data.foreach_get("value", pid)

parts = {}
if pid is not None:
    for c in np.unique(pid):
        m = pid == c
        if m.sum() < 20:
            continue
        parts[int(c)] = dict(n=int(m.sum()), dmin=float(d[m].min()), dmax=float(d[m].max()),
                             vmin=float(v[m].min()), vmax=float(v[m].max()),
                             latw=float(P[m, lat].max() - P[m, lat].min()) / H,
                             side="L" if (P[m, lat] - clat).mean() > 0 else "R", m=m)

rep = dict(source=os.path.basename(src), H=round(H, 4), verts=n,
           span_half=round(span_half, 4), sides={})

# 头：最大 v 的部件（vmax > 0.93）
head = None
for c, st in parts.items():
    if st["vmax"] > 0.93 and st["n"] > 500 and st["dmax"] < 0.20:
        if head is None or st["n"] > parts[head]["n"]:
            head = c
headband = (v > 0.88) & (v < 0.98)
w_head = float(P[headband, lat].max() - P[headband, lat].min()) / H if headband.sum() > 100 else float("nan")
h_head = float(v[headband].max() - v[headband].min()) if headband.sum() > 100 else float("nan")
rep["head"] = dict(part=head, lat_width=round(w_head, 4), height=round(h_head, 4),
                   frac_of_H=round(w_head, 3))

for side, sfx in (("L", ".L"), ("R", ".R")):
    sg = 1 if side == "L" else -1
    s_m = side_of == sg
    # 部件分类
    tube = [c for c, st in parts.items() if st["side"] == side and st["dmax"] > 0.30
            and st["vmax"] - st["vmin"] < 0.09]
    mid = [c for c, st in parts.items() if st["side"] == side and st["dmax"] >= 0.16
           and 0.03 <= st["dmin"] < 0.10 and st["n"] > 400]
    hand = [c for c, st in parts.items() if st["side"] == side and st["dmin"] > 0.28
            and st["dmax"] > 0.36 and st["vmax"] - st["vmin"] < 0.08]
    in_arm_v = np.abs(v - 0.75) < 0.06

    d_tube_min = min((parts[c]["dmin"] for c in tube), default=float("nan"))
    d_tube_max = max((parts[c]["dmax"] for c in tube), default=float("nan"))
    d_mid_min = min((parts[c]["dmin"] for c in mid), default=float("nan"))
    d_mid_max = max((parts[c]["dmax"] for c in mid), default=float("nan"))

    # 肘缝：中袖外端与袖管内端的重叠中点（两件都测得到才算）
    elbow_seam = (d_mid_max + d_tube_min) / 2.0 if (d_mid_max == d_mid_max and d_tube_min == d_tube_min) else float("nan")

    # 腕/指尖：优先手件，没有则退回袖管末端
    if hand:
        wrist = min(parts[c]["dmin"] for c in hand)
        tip = max(parts[c]["dmax"] for c in hand) - 0.005
        hand_src = "hand_part"
    else:
        wrist = d_tube_max
        tip = d_tube_max - 0.005
        hand_src = "sleeve_end"

    # 腋下外缘：必须限定在躯干部件上（不限定会量到指尖）
    torso = [c for c, st in parts.items() if st["side"] == side and st["dmin"] < 0.03
             and st["n"] > 800]
    if torso:
        cam = np.zeros(n, dtype=bool)
        for c in torso:
            cam |= parts[c]["m"]
        armpit = float(np.percentile(d[s_m & in_arm_v & cam], 99.5))
        torso_dmax = max(parts[c]["dmax"] for c in torso)
    else:
        armpit = float(np.percentile(d[s_m & in_arm_v & (d < 0.30)], 99.5))
        torso_dmax = armpit

    # 候选肩点
    cand = {}
    if JNT and side in JNT and "shoulder_d" in JNT[side]:
        cand["joints"] = float(JNT[side]["shoulder_d"])
    cand["armpit_minus_35mm"] = armpit - 0.035
    cand["head_half"] = 0.5 * w_head          # 解剖：肩峰约在头宽一半处（粗校验）
    cand["span_ratio"] = span_half * 0.20      # 肩点约占臂展一半的 20%（粗校验）

    arm_len = tip - cand["armpit_minus_35mm"]
    rep["sides"][side] = dict(
        tube_d=[round(d_tube_min, 4), round(d_tube_max, 4)],
        mid_d=[round(d_mid_min, 4), round(d_mid_max, 4)],
        elbow_seam=round(elbow_seam, 4) if elbow_seam == elbow_seam else None,
        wrist=round(wrist, 4), tip=round(tip, 4), hand_src=hand_src,
        armpit_outer=round(armpit, 4), torso_dmax=round(float(torso_dmax), 4),
        torso_parts=[int(c) for c in torso],
        candidates={k: round(float(x), 4) for k, x in cand.items()},
        arm_len_from_armpit=round(arm_len, 4),
        upper_ratio_vs_medical=round((elbow_seam - cand["armpit_minus_35mm"]) / max(1e-6, tip - cand["armpit_minus_35mm"]), 3)
        if elbow_seam == elbow_seam else None,
    )
    print("SH %s tube=[%.3f,%.3f] mid=[%.3f,%.3f] elbow_seam=%.3f wrist=%.3f tip=%.3f armpit=%.3f cand=%s"
          % (side, d_tube_min, d_tube_max, d_mid_min, d_mid_max, elbow_seam, wrist, tip, armpit,
             {k: round(vv, 3) for k, vv in cand.items()}))

print("SH " + json.dumps(rep, ensure_ascii=False))
