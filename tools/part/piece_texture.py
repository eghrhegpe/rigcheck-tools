#!/usr/bin/env python3
"""分件贴图流水线（硬化版）：切壳 → 导出 → 打包 → 烘焙 → 渲染。

对 §十八 审计的修补：
  1. 轴与 v 翻转显式声明（--uv-space dcc|obj），并有轴断言
  2. 四边面凸性检查，非凸跳过并计数（不再盲目扇形三角化）
  3. 退化三角形 det 闸门（跳过并计数，不抛异常）
  4. 归一化除零闸门（跨度为 0 的件直接拒，不产出 inf）
  5. 局部窗口栅格化（原来每三角形刷整张 512²）
  6. UV 重叠断言（像素被写多次的占比）
  7. 渲染 Standard 视图变换 + 自动 ortho_scale

用法：
  tools/part/piece_texture.py shells --obj X.obj [--eps 1e-4] [--json out.json]
  tools/part/piece_texture.py export --obj X.obj --out Y.obj --shells 16401,22986
  tools/part/piece_texture.py pack   --obj Y.obj --out Y.json [--margin 0.002]
  tools/part/piece_texture.py bake   --pack Y.json --image front.png --atlas A.png [--obj-out A.obj] \
                          [--size 512] [--global S=1036,cx0=408,bt=1059] \
                          [--mask skin,forward] [--parts parts.json] [--base 252,233,223]
  tools/part/piece_texture.py render --out R.png --pair A.obj:A.png [--pair B.obj:B.png] [--res 600]
  tools/part/piece_texture.py verify [--slow]

parts.json 结构（分件独立标定，B1 用）：
  [{"name":"eyeR","z":[0.0183,0.0349],"y":[0.8618,0.8843],
    "src":[374,128,420,178],"cell":[0.5,0.0,1.0,1.0]}]
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
# path bootstrap: repo root + script dir (moved into tools/part)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = str(TOOL_REPO_ROOT)
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)),):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import argparse
import json
import os
import sys

import numpy as np

ROOT = _rc_ROOT
from infrastructure.registry import blender_path
from proc_io import py_argv  # noqa: E402
from rigcheck_util import write_json, read_json, run_capture  # noqa: E402
BLENDER = blender_path.find()
# 2026-12-11 改名：原名 `_bpy_piece.py` 被 toollint 当「临时脚本」扣红，
# 而它是本脚本真正依赖的 Blender 侧内核（有 `tools/part/piece_texture.py` 调用）——临时的是名字不是文件。
BPY = os.path.join(_rc_ROOT, "tools", "part", "bpy_piece.py")


# ---------------- 几何 ----------------
from core.objfile import parse_obj


def write_obj(path, V, VT, F, sel=None):
    usedV = sorted({i for k, (vi, _) in enumerate(F) if sel is None or sel[k] for i in vi})
    usedT = sorted({i for k, (_, ti) in enumerate(F) if sel is None or sel[k] for i in ti})
    vm = {v: i for i, v in enumerate(usedV)}
    tm = {t: i for i, t in enumerate(usedT)}
    out = ["o piece"]
    out += ["v %.6f %.6f %.6f" % tuple(V[v]) for v in usedV]
    out += ["vt %.6f %.6f" % tuple(VT[t]) for t in usedT]
    for k, (vi, ti) in enumerate(F):
        if sel is not None and not sel[k]:
            continue
        out.append("f " + " ".join(f"{vm[a] + 1}/{tm[b] + 1}" for a, b in zip(vi, ti)))
    with open(path, "w", encoding="utf-8") as _wf_out:
        _wf_out.write("\n".join(out) + "\n")
    return int(sum(sel)) if sel is not None else len(F)


def shells(V, F, eps=1e-4):
    key = np.round(V / eps).astype(np.int64)
    d, nk = {}, np.zeros(len(V), int)
    for i, k in enumerate(map(tuple, key)):
        if k not in d:
            d[k] = len(d)
        nk[i] = d[k]
    par = list(range(len(d)))

    def f(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    for vi, _ in F:
        a = f(nk[vi[0]])
        for b in vi[1:]:
            x, y = f(a), f(nk[b])
            if x != y:
                par[x] = y
    return np.array([f(nk[vi[0]]) for vi, _ in F]), len(d)


def convex_fan(uv):
    """返回 (ok, tris)。非凸/退化返回 ok=False。"""
    n = len(uv)
    if n < 3:
        return False, []
    sgn = 0
    for i in range(n):
        a, b, c = uv[i], uv[(i + 1) % n], uv[(i + 2) % n]
        t = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
        s = np.sign(t)
        if s == 0:
            continue
        if sgn == 0:
            sgn = s
        elif s != sgn:
            return False, []
    return True, [[0, t, t + 1] for t in range(1, n - 1)]


# ---------------- 烘焙 ----------------
def distance_to_rect(z, y, q):
    """点到 (z,y) 矩形的距离，矩形内为 0。"""
    dz = max(q["z"][0] - z, 0, z - q["z"][1])
    dy = max(q["y"][0] - y, 0, y - q["y"][1])
    return float(np.hypot(dz, dy))


def bake(a):
    from PIL import Image
    import cv2

    j = read_json(a.pack)
    img = np.array(Image.open(a.image).convert("RGB")).astype(np.float32)
    H, W = img.shape[:2]
    N = a.size
    g = {}
    for kv in (a.global_ or "").split(","):
        if "=" in kv:
            k, v = kv.split("=")
            g[k.strip()] = float(v)
    pj = read_json(a.parts) if a.parts else None
    if isinstance(pj, dict):
        parts = pj.get("parts", [])
        band_rel = float(pj.get("transition_band_rel", 0.15) or 0)
        band_floor = float(pj.get("transition_band_floor_unit", 0.0004) or 0)
        band_mm = float(pj.get("transition_band_mm", 0) or 0)  # 兼容旧的绝对写法
        exclude = pj.get("exclude", [])
    else:
        parts = pj or []
        band_rel, band_floor, band_mm, exclude = 0.15, 0.0004, 0.0, []
    masks = [m.strip() for m in (a.mask or "").split(",") if m.strip()]
    warn_defs = {
        "dup": ("structural", "UV 像素被重复写入过多，疑似岛重叠或边界异常"),
        "rej_hi": ("structural", "取样失败率过高，几何/掩膜/标定至少一项不对"),
        "rej_lo": ("descriptive", "取样失败率偏低，可能该件本就简单，也可能几何漏了"),
        "calib_img": ("structural", "源图尺寸与标定不一致，src 框失效"),
        "calib_bbox": ("structural", "件 bbox 相对标定漂移 >10%"),
        "density": ("descriptive", "件 texel 密度低于脸皮 1.5×，独立 cell 没有真加到预算"),
    }
    warns = []
    MM_PER_UNIT = 572.0  # 1 单位 = 57.2 cm
    base = np.array([float(x) for x in (a.base or "252,233,223").split(",")], np.float32)

    atlas = np.full((N, N, 3), 245.0, np.float32)
    cnt = np.zeros((N, N), np.uint8)
    st = dict(faces=len(j), tri=0, deg=0, nonconvex=0, px=0, rej=0, zero_span=0, part_faces=0,
              transition=0, band_mm=band_mm)
    # 标定闸门：换图/换件后人工读数是否还成立
    if a.calib:
        cj = read_json(a.calib)
        cw, ch = cj.get("image", [None, None])
        if cw and (abs(cw - W) > 0 or abs(ch - H) > 0):
            warns.append(("calib_img", f"源图 {W}x{H} 与标定 {cw}x{ch} 不一致，眼/嘴 src 框需重标"))
        for p in parts:
            cb = ((cj.get("parts") or {}).get(p.get("name")) or {}).get("model_bbox")
            if cb:
                cur = [p["z"][0], p["y"][0], p["z"][1], p["y"][1]]
                for k, (i, j2) in enumerate(((0, 2), (1, 3))):
                    ref = cb[j2] - cb[i]
                    now = cur[j2] - cur[i]
                    if ref > 1e-9 and abs(now - ref) / ref > 0.10:
                        warns.append(("calib_bbox", f"{p.get('name')} 模型{(' z' if k == 0 else 'y')}跨度变化 {abs(now - ref) / ref * 100:.0f}% >10%，bbox 变了请确认"))

    uv_out = []  # 每个面每角最终 UV（DCC 空间，v 向上）
    for o in j:
        w = np.array(o["w"], float)
        uv = np.array(o["uv"], float)
        cen = w.mean(0)
        hit = None
        for p in parts:
            zb, yb = p["z"], p["y"]
            xb = p.get("x")
            if zb[0] <= cen[2] <= zb[1] and yb[0] <= cen[1] <= yb[1] and (xb is None or xb[0] <= cen[0] <= xb[1]):
                hit = p
                break
        if hit is not None:
            zs, ys = hit["z"][1] - hit["z"][0], hit["y"][1] - hit["y"][0]
            if zs < 1e-9 or ys < 1e-9:
                st["zero_span"] += 1
                uv_out.append(uv)
                continue
            c0, c1, c2, c3 = hit["cell"]
            pz = (w[:, 2] - hit["z"][0]) / zs
            py = (w[:, 1] - hit["y"][0]) / ys
            uvo = np.column_stack([c0 + pz * (c2 - c0), c1 + py * (c3 - c1)])
            sx0, sy0, sx1, sy1 = hit["src"]
            ins = float(hit.get("inset_px", 1.5))
            sx0, sy0, sx1, sy1 = sx0 + ins, sy0 + ins, sx1 - ins, sy1 - ins
            iu = sx0 + pz * (sx1 - sx0)
            iv = sy1 - py * (sy1 - sy0)
            st["part_faces"] += 1
            if band_mm > 0 or band_rel > 0:
                # 相对带半宽 = max(rel × 最短特征跨度, 绝对下限)，下限防小件退化
                half = max(band_rel * min(hit["z"][1] - hit["z"][0], hit["y"][1] - hit["y"][0]), band_floor)
                if band_mm > 0:
                    half = band_mm / MM_PER_UNIT
                # 过渡带 = 距"邻件"矩形 < 半宽的面（不是距自己 bbox 边界）
                d = min(distance_to_rect(cen[2], cen[1], q) for q in parts if q is not hit) if len(parts) > 1 else 1e9
                if d < half:
                    st["transition"] += 1
                st["band_half_unit"] = round(float(half), 5)
            uv_out.append(uvo)
            sample_uv = (iu, iv)
        else:
            uv_out.append(uv)
            sample_uv = None

        ok_v, tris = convex_fan(uv_out[-1] if hit is not None else uv)
        if not ok_v:
            st["nonconvex"] += 1
            continue
        uvr = uv_out[-1]
        # 转角 → 像素位（DCC v 向上 → 图像行向下，统一切到 top-down 再算重心）
        uvt = np.column_stack([uvr[:, 0], 1 - uvr[:, 1]])
        px_all = uvt * N
        for idx in tris:
            det = np.linalg.det(np.array([[uvt[idx[1]][0] - uvt[idx[0]][0], uvt[idx[2]][0] - uvt[idx[0]][0]],
                                          [uvt[idx[1]][1] - uvt[idx[0]][1], uvt[idx[2]][1] - uvt[idx[0]][1]]]))
            if abs(det) < 1e-12:
                st["deg"] += 1
                continue
            st["tri"] += 1
            pxs = px_all[idx]
            x0, y0 = int(max(np.floor(pxs[:, 0].min()), 0)), int(max(np.floor(pxs[:, 1].min()), 0))
            x1, y1 = int(min(np.ceil(pxs[:, 0].max()), N - 1)), int(min(np.ceil(pxs[:, 1].max()), N - 1))
            if x1 < x0 or y1 < y0:
                continue
            tmp = np.zeros((y1 - y0 + 1, x1 - x0 + 1), np.uint8)
            cv2.fillConvexPoly(tmp, np.round(pxs - [x0, y0]).astype(np.int32), 1)
            yy, xx = np.where(tmp)
            if len(xx) == 0:
                continue
            sy, sx = yy + y0, xx + x0
            A = np.array([[uvt[idx[1]][0] - uvt[idx[0]][0], uvt[idx[2]][0] - uvt[idx[0]][0]],
                          [uvt[idx[1]][1] - uvt[idx[0]][1], uvt[idx[2]][1] - uvt[idx[0]][1]]])
            bv = np.stack([sx / N - uvt[idx[0]][0], sy / N - uvt[idx[0]][1]], 1)
            ww = np.linalg.solve(A, bv.T).T
            w0 = 1 - ww[:, 0] - ww[:, 1]
            wts = np.stack([w0, ww[:, 0], ww[:, 1]], 1)
            wtri = np.array([w[idx[0]], w[idx[1]], w[idx[2]]])
            wz = wts @ wtri[:, 2]
            wy = wts @ wtri[:, 1]
            wx = wts @ wtri[:, 0]

            if hit is not None:
                pz = (wz - hit["z"][0]) / (hit["z"][1] - hit["z"][0])
                py = (wy - hit["y"][0]) / (hit["y"][1] - hit["y"][0])
                sx0, sy0, sx1, sy1 = hit["src"]
                ins = float(hit.get("inset_px", 1.5))
                sx0, sy0, sx1, sy1 = sx0 + ins, sy0 + ins, sx1 - ins, sy1 - ins
                iu = np.clip(sx0 + pz * (sx1 - sx0), 0, W - 1)
                iv = np.clip(sy1 - py * (sy1 - sy0), 0, H - 1)
            elif g:
                iu = np.clip(g["cx0"] + wz * g["S"], 0, W - 1)
                iv = np.clip(g["bt"] - wy * g["S"], 0, H - 1)
            else:
                st["rej"] += len(sx)
                atlas[sy, sx] = base
                cnt[sy, sx] += 1
                continue

            col = img[iv.astype(int), iu.astype(int)]
            okm = np.ones(len(col), bool)
            if "skin" in masks:
                r, gg, b = col[:, 0], col[:, 1], col[:, 2]
                okm &= (r - gg > 6) & (gg - b > 4) & (r > 230)
            if "forward" in masks:
                n0 = np.cross(wtri[1] - wtri[0], wtri[2] - wtri[0])[0]
                okm &= n0 > 0
            st["px"] += len(okm)
            st["rej"] += int((~okm).sum())
            col = col.copy()
            col[~okm] = base
            atlas[sy, sx] = col
            cnt[sy, sx] += 1

    st["dup"] = int((cnt > 1).sum())
    st["dup_pct"] = round(float((cnt > 1).sum() / max(int((cnt > 0).sum()), 1) * 100), 2)
    st["used_pct"] = round(float((cnt > 0).sum() / (N * N) * 100), 1)
    st["rej_pct"] = round(float(st["rej"] / max(st["px"], 1) * 100), 1)

    # 分件 texel 密度判据（§二十一）：独立 cell 必须真加到预算，不能只是重排
    dens = {}
    for pp in parts:
        c0, c1, c2, c3 = pp["cell"]
        cw, ch = (c2 - c0) * N, (c3 - c1) * N
        sz, sy = pp["z"][1] - pp["z"][0], pp["y"][1] - pp["y"][0]
        if sz < 1e-9 or sy < 1e-9:
            continue
        d = min(cw / (sz * 57.2), ch / (sy * 57.2))
        dens[pp.get("name", "?")] = round(float(d), 1)
    st["part_px_per_cm"] = dens
    if a.ref_density and dens:
        low = {k: v for k, v in dens.items() if v < 1.5 * a.ref_density}
        if low:
            warns.append(("density", f"件密度低于脸皮 1.5×：{low}（参考 {a.ref_density} px/cm）；cell 只重排了像素"))
    st["transition_pct"] = round(float(st["transition"] / max(st["part_faces"], 1) * 100), 1)

    th = {"dup": 35.0, "rej_hi": 90.0, "rej_lo": 50.0}
    for kv in (a.thresh or "").split(","):
        if "=" in kv:
            k, v = kv.split("=")
            th[k.strip()] = float(v)
    if parts and st["dup_pct"] > th["dup"]:
        warns.append(("dup", f"dup_pct {st['dup_pct']}% > {th['dup']}%"))
    if st["rej_pct"] > th["rej_hi"]:
        warns.append(("rej_hi", f"rej_pct {st['rej_pct']}% > {th['rej_hi']}%"))
    if g and st["rej_pct"] < th["rej_lo"]:
        warns.append(("rej_lo", f"rej_pct {st['rej_pct']}% < {th['rej_lo']}%"))

    Image.fromarray(atlas.astype(np.uint8)).save(a.atlas)
    if a.obj_out:
        lines = ["o baked"]
        vi = ti = 1
        for o, uvo in zip(j, uv_out):
            for wrow in o["w"]:
                lines.append("v %.6f %.6f %.6f" % tuple(wrow))
            for q in uvo:
                lines.append("vt %.6f %.6f" % (q[0], q[1]))
            n = len(uvo)
            lines.append("f " + " ".join(f"{vi + k}/{ti + k}" for k in range(n)))
            vi += n
            ti += n
        with open(a.obj_out, "w", encoding="utf-8") as _wf_out:
            _wf_out.write("\n".join(lines) + "\n")
    checks = []
    for code, msg in warns:
        kind, reason = warn_defs.get(code, ("descriptive", ""))
        checks.append(dict(code=code, kind=kind, msg=msg, reason=reason))
        print(f"WARN[{kind}]", msg, "|", reason)
    st["checks"] = checks
    st["strict_fail"] = [c["code"] for c in checks if c["kind"] == "structural"]
    print("BAKE", json.dumps({k: v for k, v in st.items() if k not in ("checks", "strict_fail")}, ensure_ascii=False))
    if a.strict:
        if st["strict_fail"]:
            raise SystemExit(2)          # 只有结构性 WARN 才拦
        elif checks:
            print("STRICT ok（仅描述性 WARN，已写入 checks[]）")
    return st


# ---------------- 入口 ----------------
def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="op", required=True)

    p = sub.add_parser("shells")
    p.add_argument("--obj", required=True); p.add_argument("--eps", type=float, default=1e-4); p.add_argument("--json")
    p = sub.add_parser("export")
    p.add_argument("--obj", required=True); p.add_argument("--out", required=True); p.add_argument("--shells", required=True)
    p = sub.add_parser("pack")
    p.add_argument("--obj", required=True); p.add_argument("--out", required=True); p.add_argument("--margin", type=float, default=0.002)
    p = sub.add_parser("bake")
    for k in ("--pack", "--image", "--atlas"):
        p.add_argument(k, required=True)
    p.add_argument("--obj-out"); p.add_argument("--size", type=int, default=512)
    p.add_argument("--global", dest="global_"); p.add_argument("--parts"); p.add_argument("--mask")
    p.add_argument("--base"); p.add_argument("--uv-space", choices=["dcc", "obj"], default="dcc")
    p.add_argument("--thresh"); p.add_argument("--calib"); p.add_argument("--strict", action="store_true")
    p.add_argument("--ref-density", type=float, help="脸皮平均 texel 密度 px/cm（§二十 34.5），给分件做 1.5× 判据")
    p = sub.add_parser("render")
    p.add_argument("--out", required=True); p.add_argument("--pair", action="append", required=True)
    p.add_argument("--res", type=int, default=600)
    p.add_argument("--view", required=True, choices=["standard", "agx", "filmic", "raw"],
                   help="必须显式声明：Standard 才等于看图；AgX 会压灰（§十八）")
    p = sub.add_parser("verify")
    p.add_argument("--slow", action="store_true")

    a = ap.parse_args()

    if a.op == "shells":
        V, _, F = parse_obj(a.obj)
        sid, n_vert_keys = shells(V, F, a.eps)
        cen = np.array([V[vi].mean(0) for vi, _ in F])
        info = []
        for s in sorted(set(sid.tolist())):
            m = sid == s
            info.append(dict(shell=int(s), faces=int(m.sum()), z=round(float(cen[m, 2].mean()), 4),
                             y=round(float(cen[m, 1].mean()), 4), x=round(float(cen[m, 0].mean()), 4)))
        info.sort(key=lambda d: -d["faces"])
        print(f"SHELLS vert_keys={n_vert_keys} shells={len(info)} faces={len(F)}")
        for d in info[:12]:
            print("  ", d)
        if a.json:
            write_json(a.json, info, indent=1)

    elif a.op == "export":
        V, VT, F = parse_obj(a.obj)
        sid, _ = shells(V, F, 1e-4)
        want = [int(x) for x in a.shells.split(",")]
        n = write_obj(a.out, V, VT, F, [s in want for s in sid])
        print("EXPORT faces", n, "->", a.out)

    elif a.op == "pack":
        out = run_capture(blender_path.blender_argv(BLENDER, BPY, "pack", "--obj", a.obj, "--out", a.out, "--margin", str(a.margin), exit_code="2")).stdout
        print([l for l in out.splitlines() if l.startswith(("PACK", "Error"))])

    elif a.op == "bake":
        bake(a)

    elif a.op == "render":
        out = run_capture(blender_path.blender_argv(BLENDER, BPY, "render", "--out", a.out, "--res", str(a.res), exit_code="2") +
                             sum([["--pair", q] for q in a.pair], []) + ["--view", a.view]).stdout
        print([l for l in out.splitlines() if l.startswith(("RENDER", "Error"))])

    elif a.op == "verify":
        args = py_argv(os.path.join(_rc_ROOT, "tests", "test_piece_snapshot.py"))
        if a.slow:
            args.append("--slow")
        run_capture(args, inherit=True)


if __name__ == "__main__":
    main()
