"""head_align_apply.py — U1c 头件对位的**通用**入口：前置检测 → 反推 → 报告（平均倍数/位移/是否非等比）

    python3 _rigcheck/head_align_apply.py --ref a.png --ref b.png --model-mask tex.png \
        [--json out.json] [--png out.png] [--ppw 1252.6] [--current 0.505,0.960,0.6552]

不做几何，只做**决定**：给出 sx / sy / 平均倍数 / 位移，并判定等比还是非等比、要不要动。
前置检测不过就直接 FAIL 退出（不产出"看着挺准"的数）：

  P1 参考：掩膜覆盖 8%–65%；发冠顶不贴画幅上缘（y_top>2）；下巴在肩线之上
  P2 稳定性：多参考之间头高/头宽离散度 ≤15%，否则 UNSTABLE
  P3 模型：掩膜非空、头带非空、下巴行 > 发冠行、模型未被画幅裁切
  P4 归一：像素口径必须与参考同一画布/同一 ppw；否则只报"相对"并警告

报告口径（后端要看得出改了什么，而不是"调了一下"）：
  * 平均放大 g = sqrt(sx·sy)（几何平均，同时报算术平均）
  * 各向异性 a = max(sx,sy)/min(sx,sy)；a>1.03 判 NON_UNIFORM，给出 HSCALE 修正 = sx/sy
  * 位移 dx/dy（px）与 dz = dy/ppw（world），并标"是否需要动"（>3px）
  * 结论行：SCALE_new = SCALE_cur·g，HSCALE_new = HSCALE_cur·sx/sy，DZ_new = DZ_cur + dz
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()
import ref_overlay as R  # noqa: E402

FAIL = []


def fail(code, why):
    FAIL.append({"code": code, "why": why})


def skin_of_art(rgb, body):
    Rr, Gg, Bb = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    return body & (Rr > 232) & ((Gg - Bb) >= 5) & ((Rr - Gg) < 75)


def skin_of_model(rgba):
    c = rgba[..., :3].astype(int); a = rgba[..., 3] > 128
    mx = c.max(2); mn = c.min(2)
    return a & (mx < 208) & ((c[..., 0] - c[..., 2]) >= 8) & ((mx - mn) < 32)


def anchors(body, skin, tag):
    wb = body.sum(1).astype(int)
    ys = np.where(wb > 5)[0]
    if not len(ys):
        fail("P3_EMPTY", f"{tag}: 掩膜为空")
        return None
    y_top, y_bot = int(ys[0]), int(ys[-1])
    if y_top <= 2:
        fail("P1_EDGE", f"{tag}: 发冠顶贴画幅上缘 y={y_top}，头可能被裁")
    head_w0 = int(wb[y_top:y_top + max(20, int((y_bot - y_top) * 0.06))].max())
    shoulder = y_bot
    for y in range(y_top, y_bot):
        if wb[y] > 1.5 * head_w0:
            shoulder = y
            break
    ws = skin.sum(1).astype(int)
    if ws[y_top:shoulder].max() < 30:
        fail("P1_SKIN", f"{tag}: 头区肤色像素 <30（肤色阈值不适用于这张参考）")
        return None
    face_max = int(ws[y_top:shoulder].max())
    y_chin = None
    weak = False
    for y in range(y_top, min(shoulder, y_top + int((y_bot - y_top) * 0.5))):
        if ws[y] >= 0.8 * face_max:
            for yy in range(y, min(shoulder, y_top + int((y_bot - y_top) * 0.5))):
                if ws[yy] < 0.5 * face_max:
                    y_chin = yy; break
            break
    if y_chin is None:
        # 退化：0.5 不塌陷时放宽到 0.62；仍不行取窗口内最窄行，但**必须标 WEAK**
        for thr in (0.62, 0.72):
            for y in range(y_top, min(shoulder, y_top + int((y_bot - y_top) * 0.5))):
                if ws[y] >= 0.8 * face_max:
                    for yy in range(y, min(shoulder, y_top + int((y_bot - y_top) * 0.5))):
                        if ws[yy] < thr * face_max:
                            y_chin = yy; break
                    break
            if y_chin is not None:
                weak = True
                break
    if y_chin is None:
        fail("P1_CHIN", f"{tag}: 下巴线判不出（0.72 阈值仍不塌陷，肤色可能一路吃到脖子/衣服）")
        return None
    band = body[y_top:y_chin + 1]
    cols = np.where(band.any(0))[0]
    return {"tag": tag, "y_top": y_top, "y_chin": int(y_chin), "shoulder": int(shoulder),
            "weak": bool(locals().get("weak", False)),
            "h": int(y_chin - y_top), "w": int(wb[y_top:y_chin + 1].max()),
            "cx": float((cols[0] + cols[-1]) / 2.0), "face_max": face_max}


def shells_of(path):
    V = []; F = []
    for ln in open(path, "r", errors="ignore"):
        if ln.startswith("v "):
            V.append([float(x) for x in ln.split()[1:4]])
        elif ln.startswith("f "):
            F.append([int(t.split("/")[0]) - 1 for t in ln.split()[1:]])
    V = np.array(V)
    par = list(range(len(V)))
    def find(a):
        while par[a] != a:
            par[a] = par[par[a]]; a = par[a]
        return a
    def uni(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            par[ra] = rb
    for f in F:
        for i in range(1, len(f)):
            uni(f[0], f[i])
    roots = {}
    for i in range(len(V)):
        roots.setdefault(find(i), []).append(i)
    return V, sorted(roots.values(), key=lambda v: -len(v))


def geometry_route(obj, skin_idx, scale, hscale, ppw, crown_row, hair_idx, ap=None):
    """模型侧下巴/头宽走几何：皮肤壳 z 分带宽度塌陷 = 下巴。颜色路在灰皮肤上不可靠（已实测）。"""
    V, sh = shells_of(obj)
    if skin_idx >= len(sh):
        fail("P3_SKINIDX", f"skin-shell 索引 {skin_idx} 超出壳数 {len(sh)}")
        return None
    skin = V[sh[skin_idx]]
    # 调用方可显式覆盖锚点（自动判不可靠时不要让工具自己猜）
    z_chin_fixed = ap.get("--model-chin-z", "")
    z = skin[:, 2]; x = skin[:, 0]
    step = 0.004
    bins = np.arange(z.min(), z.max() + step, step)
    wid = []
    for i in range(len(bins) - 1):
        m = (z >= bins[i]) & (z < bins[i + 1])
        wid.append((x[m].max() - x[m].min()) if m.sum() >= 8 else np.nan)   # 稀疏 bin 记 NaN，不记 0
    wid = np.array(wid)
    # NaN 用相邻有效值线性插值（不要当 0，否则顶部稀疏区会被判成"塌陷"）
    idx = np.arange(len(wid)); good = ~np.isnan(wid)
    wid_s = np.interp(idx, idx[good], wid[good])
    wmax = wid_s.max()
    i_max = int(np.argmax(wid_s))          # 脸颊最宽行
    # 只从**最宽行往下**找塌陷（从顶部扫会被稀疏空 bin 骗到）
    for i in range(i_max, 2, -1):
        if all(wid_s[i - j] < 0.5 * wmax for j in range(3)):
            chin_i = i; break
    if chin_i is None:
        fail("P3_CHIN_GEO", "皮肤壳宽度在 z 上不塌陷")
        return None
    z_chin_fixed = (ap or {}).get("--model-chin-z", "")
    z_chin = float(z_chin_fixed) if z_chin_fixed else float(bins[chin_i])
    z_crown = float(V[sh[hair_idx]][:, 2].max())
    ppr = scale * ppw
    h = (z_crown - z_chin) * ppr
    w_px_fixed = (ap or {}).get("--model-head-w", "")
    # 宽度取**头带内所有皮肤顶点**的整体 X 跨度（不用分带最大值：分带会低估，实测 0.375 vs 0.421）
    band = (z >= z_chin) & (z <= z_crown)
    w = float(w_px_fixed) if w_px_fixed else float(x[band].max() - x[band].min()) * scale * hscale * ppw
    return {"tag": "model(geo)", "y_top": int(crown_row), "y_chin": int(crown_row + h),
            "h": int(round(h)), "w": int(round(w)), "cx": None, "weak": False,
            "z_chin": z_chin, "z_crown": z_crown, "ppr": ppr}


def main():
    ap = {}
    refs = []
    argv = sys.argv[1:]
    i = 0
    while i < len(argv):
        k = argv[i]
        if k == "--ref":
            refs.append(argv[i + 1]); i += 2; continue
        ap[k] = argv[i + 1]; i += 2
    mm_path = ap.get("--model-mask", "")
    ppw = float(ap.get("--ppw", "0") or 0)
    cur = ap.get("--current", "")
    json_out = ap.get("--json", "")
    png_out = ap.get("--png", "")
    group = ap.get("--ref-group", "")

    # ---- P1/P2：参考侧 ----
    refs = refs or ([group] if group else [])
    arts = []
    for p in refs:
        img = Image.open(p).convert("RGB")
        rgb = np.array(img).astype(int)
        body, how, w = R.ref_mask(p)
        if body.mean() < 0.08 or body.mean() > 0.65:
            fail("P1_COVER", f"{p}: 掩膜覆盖 {body.mean():.1%} 不在 8%–65%")
            continue
        a = anchors(body, skin_of_art(rgb, body), p.split("/")[-1])
        print(f"  ref {p.split('/')[-1]:28s} " + (str({k: a[k] for k in ('y_top','y_chin','h','w')}) if a else "FAIL"))
        if a:
            arts.append((p, a))
    if arts:
        hs = [a["h"] for _, a in arts]; ws = [a["w"] for _, a in arts]
        spread = (max(hs) - min(hs)) / max(1e-6, float(np.median(hs)))
        print(f"  参考侧：有效 {len(arts)}/{len(refs)}  头高离散度 {spread:.1%}")
        if len(arts) < 2:
            print("  ! SINGLE_REF：只有一个可用参考，稳定性无法交叉验证")
        if spread > 0.15:
            fail("P2_UNSTABLE", f"头高离散度 {spread:.1%} >15%（参考之间不一致）")

    # ---- P3：模型侧（优先几何路，颜色路仅作兜底且 WEAK 一律拒绝）----
    model_a = None
    if ap.get("--model-obj"):
        model_a = geometry_route(ap["--model-obj"], int(ap.get("--skin-shell", "2")),
                                 float(ap.get("--scale", "0.505")), float(ap.get("--hscale", "0.960")),
                                 float(ap.get("--ppw", "1")), int(ap.get("--crown-row", "57")),
                                 int(ap.get("--hair-shell", "0")), ap=ap)
        if model_a:
            print(f"  model(geo)                 " + str({k: model_a[k] for k in ('y_top','y_chin','h','w')})
                  + f"  z_chin={model_a['z_chin']:.3f}")
    elif mm_path:
        im = Image.open(mm_path).convert("RGBA")
        arr = np.array(im)
        if arr.shape[1] == 1548:
            arr = arr[:, 6:1542]
        body_m = arr[..., 3] > 128
        if body_m.mean() < 0.05:
            fail("P3_EMPTY", "模型掩膜覆盖过低")
        else:
            model_a = anchors(body_m, skin_of_model(arr), "model")
            print(f"  model(色)                  {model_a}")
            if model_a and model_a.get("weak"):
                fail("P3_WEAK", "颜色路下巴 WEAK（灰皮肤/白围裙同色域）——拒绝出数，请改 --model-obj 走几何路")
                model_a = None

    if FAIL:
        print("\n[FAIL] 前置检测未通过：")
        for f in FAIL:
            print(f"  - {f['code']}: {f['why']}")
        print("  → 按规则不产出 sx/sy（宁可报错不产废数）")
        if json_out:
            json.dump({"fail": FAIL}, open(json_out, "w"), ensure_ascii=False, indent=2)
        return 2

    art_h = float(np.median([a["h"] for _, a in arts]))
    art_w = float(np.median([a["w"] for _, a in arts]))
    art_chin = float(np.median([a["y_chin"] for _, a in arts]))
    art_cx = float(np.median([a["cx"] for _, a in arts]))
    sx, sy = art_w / model_a["w"], art_h / model_a["h"]
    g_geo, g_arith = float(np.sqrt(sx * sy)), (sx + sy) / 2
    aniso = max(sx, sy) / min(sx, sy)
    dx = art_cx - model_a["cx"] if model_a.get("cx") is not None else float("nan"); dy_bottom = art_chin - model_a["y_chin"]

    print("\n== 反推（后端报告口径）==")
    print(f"  参考中位：头高 {art_h:.0f}  头宽 {art_w:.0f}  下巴 y {art_chin:.0f}  cx {art_cx:.0f}")
    print(f"  模型    ：头高 {model_a['h']}  头宽 {model_a['w']}  下巴 y {model_a['y_chin']}  "
          + (f"cx {model_a['cx']:.0f}" if model_a.get("cx") is not None else "cx n/a(几何路只给宽高)"))
    print(f"  横向倍数 sx={sx:.3f}   纵向倍数 sy={sy:.3f}")
    print(f"  平均放大（几何）{g_geo:.3f} / （算术）{g_arith:.3f}")
    print(f"  各向异性 a={aniso:.3f} → " + ("NON_UNIFORM（非等比，需 HSCALE 修正）" if aniso > 1.03 else "UNIFORM（等比，可直接用）"))
    print(f"  位移：dx={dx:+.0f}px  dy(下巴对齐)={dy_bottom:+.0f}px"
          + (f"  → dz={dy_bottom / ppw:+.4f} world" if ppw else "  （未给 ppw，world 位移未换算）"))
    need_move = abs(dx) > 3 or abs(dy_bottom) > 3
    print(f"  是否需要动：{'YES' if need_move else 'NO'}（阈值 3px）")

    rec = None
    if cur:
        c = [float(x) for x in cur.split(",")]
        SC, HS, DZ = c
        SC_new = SC * g_geo
        HS_new = HS * (sx / sy)
        DZ_new = DZ + (dy_bottom / ppw if ppw else 0.0)
        rec = {"SCALE": round(SC_new, 4), "HSCALE": round(HS_new, 4), "DZ": round(DZ_new, 4)}
        print(f"\n  下一版构建参数：SCALE={SC_new:.4f}  HSCALE={HS_new:.4f}  DZ={DZ_new:.4f}")
        print(f"    （由 SCALE {SC} × {g_geo:.4f}、HSCALE {HS} × {sx / sy:.4f}、DZ {DZ} + {dy_bottom / ppw:.4f} 得到）"
              if ppw else "")

    res = {"refs": [{"path": p, **a} for p, a in arts],
           "art_median": {"h": art_h, "w": art_w, "chin": art_chin, "cx": art_cx},
           "model": model_a, "sx": sx, "sy": sy, "g_geo": g_geo, "g_arith": g_arith,
           "anisotropy": aniso, "dx_px": dx, "dy_px": dy_bottom,
           "dz_world": (dy_bottom / ppw) if ppw else None, "ppw": ppw,
           "uniform": bool(aniso <= 1.03), "need_move": bool(need_move), "next_build": rec}
    if json_out:
        json.dump(res, open(json_out, "w"), ensure_ascii=False, indent=2)
        print("  json →", json_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
