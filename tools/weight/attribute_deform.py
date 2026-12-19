"""attribute_deform.py — 形变归因（绑定 vs 动作）：输出临界角 θ_crit / 峰值角 / 比值

用法：
  python -I _rigcheck/attribute_deform.py <glb_probe.json> [anim_probe.json] \\
      [--rot <anim_rot_probe.json>] [--top N] [--json]

输入：
  glb_probe.json      — rest 单骨 ±45° 形变基线（绑定固有容忍度）
  anim_probe.json     — 可选，逐边跨帧最坏增量（有真值时它才是主判据，见 docs/123）
  anim_rot_probe.json — 动作里每骨实际峰值旋转角 {bone:{action:deg}}

核心输出（按 prior-art 检索 docs/123 定型，**不再给折算 mm 当准数**）：
  θ_crit  = 45° × gate / rest_err   —— 该骨还能撑多大旋转才撞 gate（隐含小角度线性）
  峰值角  = 动作里该骨实际摆幅
  比值    = 峰值角 / θ_crit          —— 直接指向修改方法：
            比值 <1  → 该骨在动作里撑不破 gate，rest 崩是商用常态，**不用管** [SAFE]
            比值 ≥1  → 动作把骨摆过临界，撞 gate。rest 崩得重(>2×gate)→[BIND]绑定硬伤，
                       rest 只是瑕疵→[MIX]叠加。出路：补中继骨链(docs/200，Weber bone-links)
                       / 换动作 / 写 known_limits。
            [CLEAN]  rest 干净且比值 <1；[NODATA] 无旋转数据。

**重要局限（别让数字被当实测）**：θ_crit 由 45° 单点线性外推，≤90° 量级可信，
峰值角 >120°（afraid/angry 常见）时比值误差大。有真值通道（anim_probe 逐边跨帧最坏）
时**以真值为主判据**，本工具是「只有 rest、想知道骨能撑多大角度」时的外推定位。
"""
import json
import sys
import argparse
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from rigcheck_util import read_json  # noqa: E402
from proc_io import write_json  # noqa: E402

REST_DEG = 45.0


def load(path):
    try:
        return read_json(path)
    except Exception as e:
        print(f"ERROR: 无法读取 {path}: {e}")
        sys.exit(1)


def analyze(glb_path, anim_path=None, rot_path=None, top_n=10, output_json=False):
    glb = load(glb_path)
    gate = glb.get("gate_mm", 0)
    height = glb.get("height_m", 0)
    arm = glb.get("armature", "?")
    print(f"=== 形变归因分析: {arm} ===")
    print(f"  height={height:.3f}m  gate={gate:.1f}mm  总姿态={glb.get('poses_run',0)}")

    all_poses = glb.get("all_poses", [])
    if not all_poses:
        print("  ERROR: glb_probe 无 all_poses 数据")
        return
    bone_rest_max = {}
    for p in all_poses:
        b = p.get("bone", "?")
        mm = p.get("max_mm", 0)
        if b not in bone_rest_max or mm > bone_rest_max[b]:
            bone_rest_max[b] = mm

    rot = load(rot_path) if rot_path else {}
    if rot_path and not rot:
        print(f"  WARN: {rot_path} 空或读失败，退化按 rest 判")

    # 排序：有 rot 按比值（峰值角/θ_crit）降序，动作真用到的骨优先
    def theta_crit(b):
        rest = bone_rest_max.get(b, 0)
        return REST_DEG * gate / rest if rest > 0 else float("inf")

    if rot:
        def risk(b):
            peak = max(rot.get(b, {}).values(), default=0)
            tc = theta_crit(b)
            return peak / tc if tc > 0 else 0
        candidates = sorted(rot.keys(), key=risk, reverse=True)
        for b in sorted(bone_rest_max, key=lambda b: -bone_rest_max[b]):
            if b not in candidates:
                candidates.append(b)
        top_bones = candidates[:top_n]
    else:
        top_bones = sorted(bone_rest_max, key=lambda b: -bone_rest_max[b])[:top_n]

    # 有真值通道时提示（anim_probe 逐边跨帧最坏）
    edge_gt = {}
    if anim_path:
        anim = load(anim_path)
        for es in anim.get("edge_summary", []):
            edge_gt[es.get("action", "?")] = es
        if edge_gt:
            print("  真值通道(anim_probe 逐边跨帧最坏)：")
            for act, es in edge_gt.items():
                print("    %-18s worst_edge=%6.2fmm  >gate边=%d/%d"
                      % (act, es.get("worst_edge_mm", 0),
                         es.get("edges_over_gate", 0), es.get("edges_total", 0)))
            print("    ↑ 有真值时以它为主判据，下面 θ_crit 是外推定位")

    results = []
    print(f"\n{'骨名':<22} {'rest@45°':>9} {'θ_crit':>8} {'峰值角':>7} {'比值':>6} {'判定':<8} 说明")
    print("-" * 105)
    for bone in top_bones:
        rest_max = bone_rest_max.get(bone, 0)
        acts_rot = rot.get(bone, {})
        peak_deg = max(acts_rot.values(), default=0)
        peak_act = max(acts_rot, key=acts_rot.get) if acts_rot else None
        tc = theta_crit(bone)
        # 比值 = 峰值角 / 临界角。>1 = 动作把骨摆过临界撞 gate
        ratio = (peak_deg / tc) if (acts_rot and tc > 0) else 0.0

        if not acts_rot:
            verdict = "[NODATA]"
            note = "无动作旋转数据（骨未驱动或没跑 anim_rot_probe）"
        elif ratio < 1.0:
            verdict = "[SAFE]" if rest_max > gate else "[CLEAN]"
            note = f"{peak_act}摆{peak_deg:.0f}° < θ_crit{tc:.0f}°(比值{ratio:.2f})，撑不破gate"
        elif rest_max > gate * 2:
            verdict = "[BIND]"
            note = f"{peak_act}摆{peak_deg:.0f}°≥θ_crit{tc:.0f}°(比值{ratio:.2f})，rest崩{rest_max:.1f}→绑定硬伤"
        else:
            verdict = "[MIX]"
            note = f"{peak_act}摆{peak_deg:.0f}°≥θ_crit{tc:.0f}°(比值{ratio:.2f})，rest瑕疵{rest_max:.1f}叠加"

        if edge_gt:
            note += "｜见上方真值"
        results.append(dict(bone=bone, rest_max_mm=round(rest_max, 2),
                            theta_crit_deg=round(tc, 1), peak_deg=peak_deg,
                            peak_action=peak_act, ratio=round(ratio, 3),
                            gate_mm=gate, verdict=verdict, note=note))
        print(f"{bone:<22} {rest_max:>7.1f}mm {tc:>6.0f}° {peak_deg:>6.1f}° "
              f"{ratio:>5.2f} {verdict:<8} {note}")

    counts = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    print("\n汇总: " + " ".join(f"{k}{counts[k]}" for k in sorted(counts)))
    print("  比值=峰值角/θ_crit。<1撑不破gate；≥1撞gate→补中继骨链/换动作/写known_limits")
    print("  [SAFE]rest崩但比值<1  [CLEAN]全干净  [BIND]绑定硬伤  [MIX]叠加  [NODATA]无旋转数据")
    print("  局限：θ_crit由45°单点线性外推，>120°误差大；有真值(anim_probe逐边)以真值为主")

    if output_json:
        out_path = glb_path.replace(".json", "_attrib.json")
        write_json(out_path, {"gate_mm": gate, "rest_deg": REST_DEG, "results": results}, indent=2)
        print(f"JSON → {out_path}")


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    ap = argparse.ArgumentParser(description="形变归因（绑定 vs 动作）：θ_crit/峰值角/比值")
    ap.add_argument("glb_probe", help="glb_probe.py 输出的 JSON")
    ap.add_argument("anim_probe", nargs="?", help="anim_probe.py 输出的 JSON（可选，真值通道）")
    ap.add_argument("--rot", help="anim_rot_probe.py 输出的 JSON（逐骨旋转幅度）")
    ap.add_argument("--top", type=int, default=10, help="分析最严重的 N 骨（默认 10）")
    ap.add_argument("--json", action="store_true", help="输出归因结果 JSON")
    args = ap.parse_args()
    analyze(args.glb_probe, args.anim_probe, args.rot, args.top, args.json)
