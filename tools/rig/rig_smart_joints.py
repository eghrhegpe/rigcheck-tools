"""rig_smart_joints.py — ARP AI 关节反解（smart_metarig 流程第 2 步，系统 python，无 Blender）

读 tools/viewer/smart_render.py 产出的 bbox.json + 三张 JPG，调 ARP 的三个推理 exe，
按 ARP `_set_markers_from_keypoints`（auto_rig_smart.py:3087-3329）的公式
把 256×256 像素关键点反解成世界坐标，输出 joints.json（ARP 帧：+Z 上、面朝 -Y）。

视图分工（ARP 原样复刻）：
  front → X/Z（多样本取均值；v1 只拍 1 张正对样本）
  side  → Y；Z 仅对 head_tip/knee/ankle 与 front 取 50/50 均值
  top   → 仅当张臂角度 >20° 时启用：wrist/hand_tip/elbow 的 X 与 front 取均值，
          所有关键点 Y 与 side 取 50/50 均值
side 模型不辨左右，按 ARP 规则复制成 left_/right_ 两份。

跑法：
  python _rigcheck\\smart_joints.py --views <bbox.json 所在目录> \
      --ai <AI根目录，默认 %USERPROFILE%\\Documents\\AutoRigPro\\AI> \
      --out joints.json [--arm-angle 20]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from rigcheck_util import read_json  # noqa: E402
from proc_io import write_json, run_capture  # noqa: E402

SIDE_SYMMETRIZE = ["shoulder", "wrist", "ankle", "thigh", "knee", "hand_tip", "elbow"]


def fetch_kp(path):
    with open(path, encoding="utf-8") as f:
        return json.loads(f.readline())


def px2world_front(kp, b):
    rx = (b["larger_dim"] * b["margin"]) / b["res"]
    rz = (b["larger_dim"] * b["margin"]) / b["res"]
    x1s = b["midx"] + (-b["larger_dim"] / 2) * b["margin"]
    z2s = b["midz"] + (b["larger_dim"] / 2) * b["margin"]
    return (x1s + kp[0] * rx, None, z2s - kp[1] * rz)


def px2world_side(kp, b):
    ry = (b["larger_dimy"] * b["margin"]) / b["res"]
    rz = (b["larger_dimy"] * b["margin"]) / b["res"]   # ARP 原样：Z 跨度也用 larger_dimy
    y1s = b["midy"] + (-b["larger_dimy"] / 2) * b["margin"]
    z2s = b["midz"] + (b["larger_dimy"] / 2) * b["margin"]
    return (None, y1s + kp[0] * ry, z2s - kp[1] * rz)


def px2world_top(kp, b):
    rx = (b["larger_dimtop"] * b["margin"]) / b["res"]
    ry = (b["larger_dimtop"] * b["margin"]) / b["res"]
    x1s = b["midx"] + (-b["larger_dimtop"] / 2) * b["margin"]
    y2s = b["midy"] + (b["larger_dimtop"] / 2) * b["margin"]
    return (x1s + kp[0] * rx, y2s - kp[1] * ry, None)


def run_view(ai_dir, viewpoint, threshold=None):
    exe = os.path.join(ai_dir, "inference", f"inference_{viewpoint}.exe")
    if not os.path.isfile(exe):
        print(f"[smart_joints] 缺推理程序: {exe}", file=sys.stderr)
        sys.exit(2)
    out = run_capture([exe, f"{viewpoint}1.jpg"] + ([threshold] if threshold else []), cwd=ai_dir)
    kp_file = os.path.join(ai_dir, "inference", f"{viewpoint}1_kp.py")
    if not os.path.isfile(kp_file):
        print(out.stdout[-500:] if out.stdout else "", out.stderr[-500:] if out.stderr else "")
        print(f"[smart_joints] {viewpoint} 推理无输出（kp 文件缺失）", file=sys.stderr)
        sys.exit(2)
    return fetch_kp(kp_file)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--views", required=True, help="smart_render 输出目录（含 bbox.json + 3 jpg）")
    ap.add_argument("--ai", default=os.path.expanduser(r"~\Documents\AutoRigPro\AI"))
    ap.add_argument("--out", default=None, help="joints.json 输出路径（默认 views 目录下）")
    ap.add_argument("--arm-angle", type=float, default=20.0, help="启用 top 视图的张臂角度阈值")
    args = ap.parse_args()
    out_path = args.out or os.path.join(args.views, "joints.json")

    b = read_json(os.path.join(args.views, "bbox.json"))

    # info.dat 版本检查（ARP AI_files_check_version 要求 >=1.20）
    info = os.path.join(args.ai, "info.dat")
    if not os.path.isfile(info):
        print(f"[smart_joints] 缺 {info}", file=sys.stderr)
        sys.exit(2)
    with open(info, encoding="utf-8") as _wf_in:
        ver = float(_wf_in.readline().strip().split("=")[1])
    if ver < 1.20:
        print(f"[smart_joints] AI 包版本 {ver} < 1.20", file=sys.stderr)
        sys.exit(2)

    # 拷 JPG 进推理目录（exe 按 cwd 相对路径找图）
    inf_dir = os.path.join(args.ai, "inference")
    for v in ("front", "side", "top"):
        shutil.copy(os.path.join(args.views, f"{v}.jpg"), os.path.join(inf_dir, f"{v}1.jpg"))

    front = run_view(args.ai, "front")
    side = run_view(args.ai, "side")

    # side 对称化（ARP auto_rig_smart.py:2143-2152）
    side_sym = {}
    for n, v in side.items():
        if n in SIDE_SYMMETRIZE:
            for s in ("left_", "right_"):
                side_sym[s + n] = v
        else:
            side_sym[n] = v

    # front 反解（多样本均值结构保留，v1 单样本）
    world = {}
    for n, v in front.items():
        if v is None or (isinstance(v[0], float) and v[0] < 0):
            continue
        world[n] = list(px2world_front(v, b))
    for n, v in side_sym.items():
        if v is None or (isinstance(v[0], float) and v[0] < 0):
            continue
        loc = px2world_side(v, b)
        tgt = world.setdefault(n, [None, None, None])
        tgt[1] = loc[1]                                   # Y 一律来自 side
        if n in ("head_tip", "knee", "ankle") or ("knee" in n) or ("ankle" in n) or (n == "head_tip"):
            tgt[2] = (tgt[2] + loc[2]) * 0.5 if tgt[2] is not None else loc[2]  # Z 50/50
    # top：张臂才启用
    def arm_angle_deg():
        sh = world.get("left_shoulder"); el = world.get("left_elbow")
        if not (sh and el and sh[2] is not None and el[2] is not None):
            return 0.0
        import math
        dx, dz = el[0] - sh[0], el[2] - sh[2]
        ang = math.degrees(math.atan2(abs(dx), abs(dz) + 1e-9))
        return ang
    ang = arm_angle_deg()
    top_src = "skipped"
    if ang > args.arm_angle:
        top = run_view(args.ai, "top", threshold="0.5")
        top_src = f"used (arm_angle={ang:.1f}deg)"
        for n, v in top.items():
            if n not in world or v is None or (isinstance(v[0], float) and v[0] < 0):
                continue
            loc = px2world_top(v, b)
            if n in ("wrist", "hand_tip", "elbow"):
                world[n][0] = (world[n][0] + loc[0]) * 0.5    # X 50/50
            world[n][1] = (world[n][1] + loc[1]) * 0.5        # Y 50/50
    # thigh Z 对齐 pelvis（ARP auto_rig_smart.py:3177-3184）
    pel = world.get("pelvis")
    if pel and pel[2] is not None:
        for n in list(world):
            if "thigh" in n and world[n][2] is not None:
                world[n][2] = pel[2]
    # 校验完整性
    need = ["pelvis", "neck", "head_tip", "left_shoulder", "right_shoulder",
            "left_elbow", "right_elbow", "left_wrist", "right_wrist",
            "left_hand_tip", "right_hand_tip", "left_thigh", "right_thigh",
            "left_knee", "right_knee", "left_ankle", "right_ankle"]
    missing = [n for n in need if n not in world or any(c is None for c in world[n])]
    if missing:
        print(f"[smart_joints] 关键点缺失/不全: {missing}", file=sys.stderr)
        sys.exit(2)

    joints = {
        "frame": "ARP(+Z up, facing -Y)",
        "top_view": top_src,
        "bbox": b,
        "joints": {k: [round(c, 5) for c in v] for k, v in sorted(world.items())},
    }
    write_json(out_path, joints, indent=2)
    print(f"[smart_joints] {len(world)} 关节 -> {out_path}")
    for n in need:
        j = world[n]
        print(f"  {n:16s} ({j[0]:+.3f},{j[1]:+.3f},{j[2]:+.3f})")


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    main()
