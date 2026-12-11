# AI生成
"""coverage_lian.py — 交付声明 → 判据 → 状态 的覆盖表（把「未覆盖」显式列出来）

为什么存在（2026-12-11）：
  闸 PASS 之后，人看到的是「全绿」。但闸实际只覆盖：方向不变量、裙/发静止垂落、3 个姿势的 golden。
  手袖污染、发梢 33mm 刚性段、颈后发片穿领、`SKIRT-ROOT` 挂点、顶环内穿 —— 一条断言都没有。
  「全绿」是错觉，代价是人以为不用看了。本表的唯一目的是让缺口自己显形。

三种证据分层，不许混：
  - 实测（本次）：刚从文件量出来的，带数值；
  - 记录（构建时）：来自 asset.json 的 physics_static，带时间戳，可能是旧的；
  - 无：没有判据。这类一律标 GAP，**不许因为「看起来没问题」判 PASS**。

用法：
  python3 _rigcheck/coverage_lian.py [blend] [--no-pose] [--strict] [--json]
退出码：0 无 FAIL 无 GAP；1 有 FAIL；3 只有 GAP（--strict 才算失败，默认 0）；2 输入错。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
BLENDER = os.environ.get("BLENDER") or "/home/user/dev/_tools/blender-5.2.5-linux-x64/blender"
DEFAULT_BLEND = ("/home/user/Doubao/chats/38459387452649218/lian_tpose/ship_faithful/"
                 "LIN_rigged_spring.blend")
DEFAULT_ASSET = ("/home/user/Doubao/chats/38459387452649218/lian_tpose/ship_faithful/asset.json")
CANON = os.path.join(HERE, "pose_canonical.py")

SKIRT_SAG_WARN, SKIRT_SAG_FAIL = 8.0, 10.0
HAIR_SAG_WARN, HAIR_SAG_FAIL = 40.0, 60.0
SKIRT_LAT_MAX = 0.20          # 裙最宽 0.195（实测），超过即视为外溢到手袖区
SKIRT_Z_MAX = 0.56            # 裙带 0.464–0.534

PASS, FAIL, GAP, KNOWN = "PASS", "FAIL", "GAP", "KNOWN"


# ---------------------------------------------------------------- Blender 侧：一次采集全部事实
def collect(blend):
    import bpy

    bpy.ops.wm.open_mainfile(filepath=blend)
    import facing as _facing
    import axis_guard as ag

    arms = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    facts = {"file": os.path.basename(blend), "armatures": len(arms)}
    if not arms:
        facts["ok"] = False
        return facts
    arms.sort(key=lambda o: len(o.data.bones), reverse=True)
    arm = arms[0]
    front, side, back, src, info = _facing.front_frame(arm)
    axes = ag.axes_from_front((front[0], front[1]))
    pts = ag.collect_points()
    guard = ag.tpose_guard(pts, axes)
    facts.update({
        "ok": True, "facing": info.get("facing"), "front": [round(front[0], 3), round(front[1], 3)],
        "facing_source": src, "guard": guard,
        "meshes": len([o for o in bpy.data.objects if o.type == "MESH"]),
        "verts": sum(len(o.data.vertices) for o in bpy.data.objects if o.type == "MESH"),
    })

    # 裙骨权重的实际作用范围：是否只落在裙带高度/宽度内
    scope = []
    lat = axes["lateral"]
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        ids = {g.index for g in o.vertex_groups if g.name.startswith("SKIRT")}
        if not ids:
            continue
        mw = o.matrix_world
        hit = []
        for v in o.data.vertices:
            w = sum(g.weight for g in v.groups if g.group in ids)
            if w > 0.01:
                hit.append(mw @ v.co)
        if not hit:
            continue
        lats = [abs(p[0] * lat[0] + p[1] * lat[1]) for p in hit]
        zs = [p[2] for p in hit]
        scope.append({"mesh": o.name, "n": len(hit), "lat_max": round(max(lats), 3),
                      "z": [round(min(zs), 3), round(max(zs), 3)],
                      "arm_hits": sum(1 for x in lats if x > 0.22)})
    facts["skirt_scope"] = scope

    root = arm.data.bones.get("SKIRT-ROOT")
    facts["skirt_root"] = ({"parent": root.parent.name if root and root.parent else None,
                            "head_z": round(root.head_local.z, 3)} if root else None)
    facts["bone_count"] = len(arm.data.bones)
    return facts


# ---------------------------------------------------------------- 方向不变量（子进程）
def pose_invariants(blend):
    cmd = [BLENDER, "-b", blend, "-P", CANON, "--"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    for ln in (r.stdout or "").splitlines():
        if ln.startswith("POSE_CANONICAL SUMMARY"):
            return {"raw": ln.strip(), "fail": int(ln.split("fail=")[1].split()[0]),
                    "poses": int(ln.split("poses=")[1].split()[0])}
    return {"raw": "", "fail": None, "error": (r.stdout + r.stderr)[-300:]}


# ---------------------------------------------------------------- 表
def build_rows(facts, pose, asset):
    rows = []

    def add(cid, claim, status, evidence):
        rows.append({"id": cid, "claim": claim, "status": status, "evidence": evidence})

    g = facts.get("guard") or {}
    e = g.get("extents") or {}
    add("C1", "朝向可判且件内一致", PASS if facts.get("ok") else FAIL,
        "facing=%s（%s）" % (facts.get("facing"), facts.get("facing_source")))
    add("C2", "手臂/手袖几何存在（错轴必红）", PASS if g.get("ok") else FAIL,
        "左右 %.3f / 前后 %.3f = %.2f 倍，手臂区 %d 顶点 z%s"
        % (e.get("lateral", 0), e.get("front", 0), g.get("ratio") or 0,
           g.get("arm_region_verts", 0), g.get("arm_z")))

    scope = facts.get("skirt_scope") or []
    dirty = [s for s in scope if s["arm_hits"] or s["lat_max"] > SKIRT_LAT_MAX or s["z"][1] > SKIRT_Z_MAX]
    add("C3", "裙骨权重不外溢（不上手袖/上身）", FAIL if dirty else (PASS if scope else GAP),
        "受裙骨影响 %d 个件 / %d 顶点，最宽 |lat| %.3f，最高 z %.3f，手袖区命中 %d"
        % (len(scope), sum(s["n"] for s in scope),
           max([s["lat_max"] for s in scope], default=0),
           max([s["z"][1] for s in scope], default=0),
           sum(s["arm_hits"] for s in scope)))

    if pose.get("fail") is None:
        add("C4", "方向不变量（9 姿势）", GAP, "pose_canonical 无输出：%s" % (pose.get("error", "")[-80:]))
    else:
        add("C4", "方向不变量（9 姿势）", PASS if pose["fail"] == 0 else FAIL,
            "poses=%d fail=%d" % (pose["poses"], pose["fail"]))

    ps = ((asset or {}).get("measured") or {}).get("physics_static") or {}
    built = (asset or {}).get("built_at") or "?"
    for cid, key, warn, fail, label in (
            ("C5", "裙", SKIRT_SAG_WARN, SKIRT_SAG_FAIL, "裙静止垂落 ≤%.0fmm" % SKIRT_SAG_FAIL),
            ("C6", "发", HAIR_SAG_WARN, HAIR_SAG_FAIL, "发静止垂落 ≤%.0fmm" % HAIR_SAG_FAIL)):
        v = (ps.get(key) or {}).get("max_mm")
        if v is None:
            add(cid, label, GAP, "asset.json 无记录")
        else:
            add(cid, label, PASS if v <= warn else (FAIL if v > fail else GAP),
                "%s mm（构建记录 %s，非本次实测）" % (v, built))

    add("C7", "发梢覆盖（链到 z0.670 / 发底 0.637）", GAP, "33mm 刚性段，无判据")
    add("C8", "颈后发片不穿衣领", GAP, "已知 176 顶点 / 2.0%，无判据")
    sr = facts.get("skirt_root") or {}
    add("C9", "SKIRT-ROOT 挂点与 humanoid 对齐", GAP,
        "parent=%s z=%.3f，引擎 humanoid 侧未验" % (sr.get("parent"), sr.get("head_z") or 0))

    ba = ((asset or {}).get("measured") or {}).get("by_angle") or {}
    p45 = (ba.get("45") or {}).get("n")
    add("C10", "顶环 50/50 残余内穿（z≈0.525）", GAP, "无阈值口径")
    add("C11", "前抬 45–60° 交叠", KNOWN,
        "面-面 180 对（45°），%s 记录旧口径 n=%s，未定阈值" % ("asset 45°" if p45 is not None else "—", p45))
    add("C12", "90° 抬腿可用", KNOWN, "两套预设都不可用（拐点 35°）")
    return rows


def main(argv):
    if "--" in sys.argv:                      # blender -P 传参：只取 "--" 之后
        argv = sys.argv[sys.argv.index("--") + 1:]
    if "--facts" in argv:                     # blender 内部入口，必须在 argparse 之前拦
        blend = [x for x in argv if not x.startswith("--")][0]
        print(json.dumps(collect(blend), ensure_ascii=False))
        return 0
    ap = argparse.ArgumentParser()
    ap.add_argument("blend", nargs="?", default=DEFAULT_BLEND)
    ap.add_argument("--asset", default=DEFAULT_ASSET)
    ap.add_argument("--no-pose", action="store_true", help="跳过 9 姿势方向不变量（省 ~10s）")
    ap.add_argument("--strict", action="store_true", help="GAP 也算失败（rc=3），用于补缺口阶段")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if not os.path.exists(a.blend):
        print("COVERAGE 输入错误：找不到 %s" % a.blend)
        return 2

    p = subprocess.run([BLENDER, "-b", "--factory-startup", "-P", os.path.abspath(__file__),
                        "--", a.blend, "--facts"], capture_output=True, text=True)
    line = ""
    for ln in (p.stdout or "").splitlines():
        if ln.strip().startswith("{"):
            line = ln.strip()
    if not line:
        print("COVERAGE 输入错误：blender 没产出事实\n" + "\n".join((p.stdout or "").splitlines()[-8:]))
        return 2
    facts = json.loads(line)
    pose = {"fail": None} if a.no_pose else pose_invariants(a.blend)
    asset = json.load(open(a.asset, encoding="utf-8")) if os.path.exists(a.asset) else None
    rows = build_rows(facts, pose, asset)

    n = {k: sum(1 for r in rows if r["status"] == k) for k in (PASS, FAIL, GAP, KNOWN)}
    if a.json:
        print(json.dumps({"rows": rows, "summary": n, "facts": facts}, ensure_ascii=False, indent=1))
    else:
        print("覆盖表  %s  (%d 网格 / %d 顶点 / %d 骨)"
              % (facts.get("file"), facts.get("meshes", 0), facts.get("verts", 0), facts.get("bone_count", 0)))
        print("-" * 96)
        for r in rows:
            print("%-4s %-6s %-30s %s" % (r["id"], r["status"], r["claim"], r["evidence"]))
        print("-" * 96)
        print("COVERAGE PASS=%d FAIL=%d GAP=%d KNOWN=%d" % (n[PASS], n[FAIL], n[GAP], n[KNOWN]))
    if n[FAIL]:
        return 1
    if n[GAP] and a.strict:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
