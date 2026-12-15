#!/usr/bin/env python3
"""clearance_apply.py — 按件做 clearance 位移（只动顶点坐标，不动拓扑）

## 为什么单独一件

`si_split` 告诉我们有多少对跨件层叠、多深；`si_cluster` 告诉我们它们落在几个壳上。
但「把壳推开」这一步此前只有 Blender 侧的实现（`gap_offset.py` 要 .blend + 具名对象、
`skirt/skirt_pushout.py` 要 glb + 权重），白模 OBJ 上无路可走。

本工具只做一件事：**取一个连通壳，按指定方式整体位移它的顶点**，其余字节原样写回。
拓扑（面表、顶点数、UV 状态）不变——这是 S3d 卡的硬边界，改动面越窄越容易复核。

## 两种位移方式

· `radial`    —— 以该壳自身质心为原点做径向膨胀（衣层/袜/袖这类**包住身体**的壳用这个；
                 整体平移会把壳的一侧推进身体另一侧）
· `away`      —— 沿「参考件质心 → 本件质心」的整体方向平移（贴在一侧的挂件用这个，
                 它不会像径向膨胀那样把壳的内侧推进去）
· `translate` —— 全体沿一个固定方向平移

## 用法

    python _rigcheck/clearance_apply.py <in.obj> <out.obj> --part 18 --mode radial --mm 2.0
    python _rigcheck/clearance_apply.py <in.obj> <out.obj> --part 18 --mode away --from-part 0 --mm 3.0
    python _rigcheck/clearance_apply.py <in.obj> <out.obj> --part 23 --mode translate --axis 0,1,0 --mm 3.0

可选：`--no-y` 径向时先把竖直分量清零（只做水平外扩，避免把裙/袜上下拉长）；
`--dry-run` 只报统计不写文件；`--json out.json` 落一份机器可读账。

## 纪律

· 不焊点、不删面、不改件数——写回后 `part_peek` 的件数与面数必须与输入一致（工具自己会验）；
· 位移量由人给，工具不猜；`--mm` 是**位移距离**，不是目标间隙；
· 输出路径已存在时拒绝覆盖（要覆盖加 `--force`），避免把上一批的结果当基线。
"""
import json
import math
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "part"))


def parse_args(argv):
    pos, kv = [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k = a[2:]
            if "=" in k:
                k, v = k.split("=", 1)
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                v = argv[i + 1]
                i += 1
            else:
                v = "1"
            kv[k.replace("-", "_")] = v
        else:
            pos.append(a)
        i += 1
    return pos, kv


def _unit(v):
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return [c / n for c in v]


def _bbox(coords, ids):
    xs = [coords[i][0] for i in ids]
    ys = [coords[i][1] for i in ids]
    zs = [coords[i][2] for i in ids]
    return [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)]


def main(argv=None):
    pos, kv = parse_args(argv if argv is not None else sys.argv[1:])
    if len(pos) < 2:
        print(__doc__.strip().splitlines()[0])
        print("用法：python _rigcheck/clearance_apply.py <in.obj> <out.obj> --part N "
              "--mode radial|translate --mm X [--axis 0,0,1] [--no-y] [--dry-run] [--json out.json]")
        return 2
    src, dst = Path(pos[0]), Path(pos[1])
    if not src.is_file():
        print("clearance_apply：找不到 %s" % src)
        return 2
    if dst.exists() and not kv.get("force"):
        print("clearance_apply：%s 已存在（要覆盖加 --force）" % dst)
        return 2
    part = int(kv["part"]) if "part" in kv else None
    if part is None:
        print("clearance_apply：必须给 --part N")
        return 2
    mode = kv.get("mode", "radial")
    if mode not in ("radial", "translate", "away"):
        print("clearance_apply：--mode 只认 radial / away / translate")
        return 2
    mm = float(kv.get("mm", ""))
    drop_y = "no_y" in kv
    # 模型单位是米（同 si_split：diag*1000 才是 mm），`--mm` 是毫米，这里换成模型单位。
    scale = float(kv.get("unit_scale", "0.001"))
    step = mm * scale
    if abs(mm) > float(kv.get("max_mm", "15")) and "force" not in kv:
        print("clearance_apply：单次位移 %.1f mm 超过 --max-mm（默认 15，属批 D 禁区）；"
              "确要试加 --force" % abs(mm))
        return 2

    import part_peek

    pk = part_peek.analyze(str(src), vertex_maps=True, with_bowtie=False)
    vc, coords, parts = pk["vertex_comp"], pk["coords"], pk["parts"]
    if part < 0 or part >= len(parts):
        print("clearance_apply：件号 %d 越界（该模共 %d 件）" % (part, len(parts)))
        return 2
    ids = [v for v, c in enumerate(vc) if c == part]
    if not ids:
        print("clearance_apply：件 %d 没有顶点" % part)
        return 2

    if mode == "away":
        ref = int(kv.get("from_part", "0"))
        ref_ids = [v for v, c in enumerate(vc) if c == ref]
        if not ref_ids:
            print("clearance_apply：--from-part %d 没有顶点" % ref)
            return 2
        rx = sum(coords[i][0] for i in ref_ids) / len(ref_ids)
        ry = sum(coords[i][1] for i in ref_ids) / len(ref_ids)
        rz = sum(coords[i][2] for i in ref_ids) / len(ref_ids)
        px = sum(coords[i][0] for i in ids) / len(ids)
        py = sum(coords[i][1] for i in ids) / len(ids)
        pz = sum(coords[i][2] for i in ids) / len(ids)
        center = [px, py, pz]
        u = _unit([px - rx, 0.0 if drop_y else py - ry, pz - rz])
        dirs = {i: u for i in ids}
    elif mode == "radial":
        cx = sum(coords[i][0] for i in ids) / len(ids)
        cy = sum(coords[i][1] for i in ids) / len(ids)
        cz = sum(coords[i][2] for i in ids) / len(ids)
        center = [cx, cy, cz]
        dirs = {}
        for i in ids:
            d = [coords[i][0] - cx, (0.0 if drop_y else coords[i][1] - cy), coords[i][2] - cz]
            if sum(c * c for c in d) < 1e-18:
                dirs[i] = [0.0, 0.0, 0.0]
            else:
                dirs[i] = _unit(d)
    else:
        ax = [float(x) for x in (kv.get("axis") or "0,0,1").split(",")]
        u = _unit(ax)
        center = None
        dirs = {i: u for i in ids}

    new = {}
    disp = []
    for i in ids:
        d = dirs[i]
        p = [coords[i][k] + d[k] * step for k in range(3)]
        new[i] = p
        disp.append(abs(step) if mode == "translate" else math.dist(p, coords[i]))

    bb0 = _bbox(coords, ids)
    bb1 = _bbox([new.get(i, coords[i]) for i in range(len(coords))], ids)

    out_lines = []
    non_v_before = 0
    with open(src, "r", encoding="utf-8", errors="replace") as f:
        vi = -1
        for ln in f:
            if ln.startswith("v "):
                vi += 1
                if vi in new:
                    p = new[vi]
                    rest = ln.split()[4:]
                    out_lines.append("v %.6f %.6f %.6f%s\n" %
                                     (p[0], p[1], p[2], (" " + " ".join(rest)) if rest else ""))
                    continue
            out_lines.append(ln)
            if not ln.startswith("v "):
                non_v_before += 1
    if vi + 1 != len(coords):
        print("clearance_apply：顶点数对不上（OBJ %d vs part_peek %d）——先修口径"
              % (vi + 1, len(coords)))
        return 2

    summary = {
        "src": str(src),
        "dst": str(dst),
        "part": part,
        "mode": mode,
        "mm": mm,
        "unit_scale": scale,
        "model_units_moved": round(abs(step), 6),
        "part_faces": parts[part].get("faces") if isinstance(parts[part], dict) else None,
        "verts_moved": len(ids),
        "total_verts": len(coords),
        "displacement_min_mm": round(min(disp) * 1000, 3),
        "displacement_max_mm": round(max(disp) * 1000, 3),
        "bbox_before": [round(x, 4) for x in bb0],
        "bbox_after": [round(x, 4) for x in bb1],
        "bbox_growth_mm": [round((bb1[k] - bb0[k]) * 1000, 3) for k in range(3)]
                          + [round((bb1[k + 3] - bb0[k + 3]) * 1000, 3) for k in range(3)],
        "radial_center": None if center is None else [round(c, 4) for c in center],
        "dry_run": "dry_run" in kv,
    }

    if "dry_run" not in kv:
        tmp = dst.with_suffix(dst.suffix + ".%d.tmp" % os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            f.writelines(out_lines)
        os.replace(tmp, dst)
        pk2 = part_peek.analyze(str(dst), vertex_maps=True, with_bowtie=False)
        summary["verify"] = {
            "verts_equal": len(pk2["coords"]) == len(coords),
            "parts_equal": len(pk2["parts"]) == len(parts),
            "faces_equal": (pk2["parts"][part].get("faces") ==
                            parts[part].get("faces")),
        }

    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if kv.get("json"):
        with open(kv["json"], "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())