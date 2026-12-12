"""静置姿态审计：上臂俯仰 / 肘弯 / 腕弯 → T / A / NONCANON。

为什么要有这一件（2026-12-06）：
    Tripo 自动绑定会把生成端的 T 姿重新摆成"上臂下垂 + 肘弯 + 腕弯"的折线手。
    这个姿态既不是 T（手臂水平）也不是 A（直臂下垂 45°），任何按 T/A 假设写死
    的下游（重定向、VRM 引擎校验、动作烘焙）都会偏。实测 14 个交付件里
    0 个落在 T 或 A 上，说明这不是个案而是流程缺口。

判据（阈值故意宽，只拦"明显不是"的）：
    T             |pitch| <= 10°  且 elbow <= 12°
    A             35° <= |pitch| <= 60° 且 elbow <= 15°
    腕弯只报告不判（手骨轴向自带弯曲，用它否决会误杀真 T 姿）。
    NONCANON      其余

用法：
    blender -b --python pose_audit.py -- a.glb b.glb [--json out.json]
    退出码：有 NONCANON → 1，全达标 → 0，读不到骨架 → 2
"""
import json
import math
import os
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys


T_PITCH = 10.0
A_PITCH = (35.0, 60.0)
ELBOW_TOL = {"T": 12.0, "A": 15.0}
WRIST_TOL = 12.0


def classify(pitch_deg, elbow_deg, wrist_deg=None):
    """纯函数：给三个角度出判词。pitch 带符号（负=向下）。"""
    # 腕不参与判词：手骨轴向天然带弯（指骨走向），拿它否决会把真 T 姿误判成非标
    # （莲 pitch=-0.6 elbow=1.7 就是这么被误杀的）。腕只作报告字段。
    p, e = abs(pitch_deg), abs(elbow_deg)
    if p <= T_PITCH and e <= ELBOW_TOL["T"]:
        return "T"
    if A_PITCH[0] <= p <= A_PITCH[1] and e <= ELBOW_TOL["A"]:
        return "A"
    return "NONCANON"


def _pick(bones, *keys):
    """按名字找骨：优先 .l 结尾（左臂），跳过 twist 骨。"""
    for k in keys:
        for n, b in bones.items():
            if k in n and "twist" not in n and n.endswith((".l", "_l")):
                return b
    for k in keys:
        for n, b in bones.items():
            if k in n and "twist" not in n:
                return b
    return None


def measure_armature(arm):
    """返回 {pitch, elbow, wrist, verdict, bones} 或 None（找不到臂链）。"""
    bones = {b.name.lower(): b for b in arm.data.bones}
    up = _pick(bones, "upper_arm", "upperarm")
    fa = _pick(bones, "forearm", "lower_arm", "lowerarm")
    hd = _pick(bones, "hand")
    if not (up and fa and hd):
        return None
    d1 = fa.head_local - up.head_local
    d2 = hd.head_local - fa.head_local
    if d1.length < 1e-5 or d2.length < 1e-5:
        return None
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, d1.normalized().z))))
    elbow = math.degrees(d1.angle(d2))
    # 腕：手骨轴向 vs 前臂轴向（手骨很短，只作参考，不单独否决）
    d3 = hd.tail_local - hd.head_local
    wrist = math.degrees(d2.angle(d3)) if d3.length > 1e-5 else None
    return {"pitch": pitch, "elbow": elbow, "wrist": wrist,
            "verdict": classify(pitch, elbow, wrist),
            "bones": (up.name, fa.name, hd.name)}


def audit_file(path):
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        return {"file": os.path.basename(path), "verdict": "NO_ARM"}
    arm = max(arms, key=lambda a: len(a.data.bones))
    m = measure_armature(arm)
    out = {"file": os.path.basename(path), "path": path, "armature": arm.name,
           "bones": len(arm.data.bones)}
    if not m:
        out["verdict"] = "BONES?"
        return out
    out.update({k: (round(v, 1) if isinstance(v, float) else v) for k, v in m.items()})
    return out


def main(argv):
    paths = [a for a in argv if not a.startswith("--")]
    out_json = argv[argv.index("--json") + 1] if "--json" in argv else None
    rows = [audit_file(p) for p in paths]
    for r in rows:
        if r["verdict"] in ("T", "A", "NONCANON"):
            print(f"AUDIT {r['verdict']:9s} {r['file']:52s} "
                  f"pitch={r['pitch']:+.1f} elbow={r['elbow']:.1f} "
                  f"wrist={(r['wrist'] if r['wrist'] is not None else float('nan')):.1f} "
                  f"bones={r['bones']}")
        else:
            print(f"AUDIT {r['verdict']:9s} {r['file']:52s}")
    if out_json:
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
    bad = [r for r in rows if r["verdict"] in ("NONCANON", "NO_ARM", "BONES?")]
    print(f"AUDIT_SUMMARY total={len(rows)} noncanon={len(bad)}")
    return 1 if bad else 0


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    sys.exit(main(args))
