# 摘自 rigcheck-binding/千恋万花-鞍马小春/绑定过程石山/measure_arm.py（绑定区清空，2026-12-10 抽入工具仓）
"""小春手臂剖面测量: 在手臂带 z∈[0.80,0.87] 沿 +X 看 y 厚度剖面, 定位 肩/肘/腕 x.
袖筒鼓(y厚大)→前臂细(y厚小)→手套手又鼓. 复用 koharu_welded.blend.
"""
import bpy, json, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
from riglib import rest_coords  # noqa: E402

ROOT = _argv()[0]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.open_mainfile(filepath=os.path.join(ROOT, "koharu_welded.blend"))
mesh = [o for o in bpy.context.scene.objects if o.type == "MESH"][0]
co = rest_coords(mesh)

arm_x_max = float(np.abs(co[:,0]).max())
band = co[(co[:,2] > 0.80) & (co[:,2] < 0.87) & (co[:,0] > 0)]  # +X 半侧
prof = []
for x0 in np.arange(0.0, arm_x_max, 0.01):
    sel = band[np.abs(band[:,0]-x0) < 0.006]
    if len(sel) >= 4:
        prof.append([round(float(x0),3), round(float(np.ptp(sel[:,1])),4), int(len(sel))])
    else:
        prof.append([round(float(x0),3), None, int(len(sel))])

# 找厚度局部极小(前臂最细)与末端(手套起点)
thick = [p[1] for p in prof if p[1] is not None]
xs = [p[0] for p in prof if p[1] is not None]
if thick:
    tmax = max(thick)
    # 前臂细段: 袖筒之后第一个持续低于 0.45*tmax 的区间
    forearm_start = None
    for i in range(3, len(thick)-2):
        if thick[i] < 0.45*tmax and thick[i+1] < 0.45*tmax and xs[i] > 0.12:
            forearm_start = xs[i]; break
    # 手套: 细段之后厚度回升
    wrist_x = None
    if forearm_start:
        for i,x in enumerate(xs):
            if x > forearm_start+0.03 and thick[i] > 0.55*tmax:
                wrist_x = x; break
    out = {"arm_x_max": round(arm_x_max,4), "tmax": round(tmax,4),
           "forearm_start_x": forearm_start, "wrist_x": wrist_x,
           "profile": prof}
    print("ARM_PROF", json.dumps(out, ensure_ascii=False))
    write_json(os.path.join(ROOT,"arm_profile.json"), out, indent=1)
