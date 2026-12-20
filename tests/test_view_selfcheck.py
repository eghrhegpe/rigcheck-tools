# -*- coding: utf-8 -*-
"""test_view_selfcheck.py — N 视图自洽闸的判据钉住（纯 PIL/numpy，不需要 Blender）

反例是判据存在的理由（真图 PASS 只证明不误报，反例证明真能报）：
  ① 复制正面当背面        → C5（轮廓 1.0 + 像素均差 0）
  ② side 缩 0.9            → C1（正交组顶差）
  ③ 某视图多一块碎片       → C4（连通块数）
  ④ 左右错位 12px          → C3（左右镜像）
  ⑤ 只给 front             → C0 untested、rc=2（未测不当 pass）
  ⑥ 纯背景图               → 前景为空、rc=2
  ⑦ 色域偏色               → C6；warn 不改 rc，--strict 才判红
"""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import numpy as np
from PIL import Image, ImageFilter
from view import view_selfcheck as V

FAIL, N = [], [0]
BG = (86, 87, 95)
SKIN = (214, 188, 170)
HAIR = (110, 86, 70)


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


def body(h=512, w=512, scale=1.0, dx=0, narrow=False, head=SKIN, tint=SKIN, blob=False):
    """白模风视图：圆头 + 梯形躯干 + 双腿；narrow=True 出侧视（半宽、头小）。"""
    a = np.zeros((h, w, 3), np.uint8)
    a[:, :] = BG
    cy = int(h * 0.06)
    r = int((24 if narrow else 40) * scale)
    torso_top, torso_bot = cy + 2 * r, int(h * 0.86)
    half = int((30 if narrow else 60) * scale)
    yy, xx = np.mgrid[0:h, 0:w]
    a[((yy - (cy + r)) ** 2 + (xx - (w // 2 + dx)) ** 2) <= r * r] = head
    for y in range(torso_top, torso_bot):
        t = (y - torso_top) / max(1, torso_bot - torso_top)
        hw = int(half * (1.0 - 0.25 * t))
        a[y, w // 2 + dx - hw: w // 2 + dx + hw] = tint
    leg_w = max(3, int((8 if narrow else 14) * scale))
    for y in range(torso_bot, int(h * 0.96)):
        a[y, w // 2 + dx - half + 6: w // 2 + dx - half + 6 + leg_w] = tint
        a[y, w // 2 + dx + half - 6 - leg_w: w // 2 + dx + half - 6] = tint
    if blob:
        a[int(h * 0.45):int(h * 0.45) + 10, int(w * 0.90):int(w * 0.90) + 10] = (250, 250, 250)
    return a


def shrink(img, f=0.9):
    """整张图等比缩到 f 再贴回原画布（模拟取景缩放，顶底一起动）。"""
    h, w, _ = img.shape
    im = Image.fromarray(img).resize((int(w * f), int(h * f)), Image.BILINEAR)
    canvas = np.zeros((h, w, 3), np.uint8); canvas[:, :] = BG
    small = np.asarray(im)
    oy, ox = (h - small.shape[0]) // 2, (w - small.shape[1]) // 2
    canvas[oy:oy + small.shape[0], ox:ox + small.shape[1]] = small
    return canvas


def _tmp_png(path, arr):
    Image.fromarray(arr).save(path)
    return path


def save(path, arr):
    Image.fromarray(arr, "RGB").save(path)


def run(shots):
    return V.main(["--shots", str(shots)])


def main():
    d = Path(tempfile.mkdtemp(prefix="vsc_"))

    # ① 一致集：正/背同轮廓不同发色；左右为同一侧视及其镜像
    d1 = d / "ok"; d1.mkdir()
    save(d1 / "a_front.png", body(head=SKIN))
    save(d1 / "a_back.png", body(head=HAIR))
    save(d1 / "a_left.png", body(narrow=True))
    save(d1 / "a_right.png", body(narrow=True)[:, ::-1])
    rc = run(d1)
    ok("一致集 rc=0", rc == 0, f"rc={rc}")

    # ⑦-1 同轮廓不同发色必须 PASS（不能被「轮廓 IoU 1.0」误伤）
    m = {k: V.load_mask(d1 / f"a_{k}.png") for k in ("front", "back")}
    rep = V.check(m, {k: np.asarray(Image.open(d1 / f"a_{k}.png").convert("RGB")) for k in m})
    c5 = [c for c in rep["checks"] if c["id"] == "C5"][0]
    ok("同轮廓异发色 C5 pass", c5["level"] == "pass", c5["msg"])

    # ② 反例：背面直接复制正面
    d2 = d / "dup"; d2.mkdir()
    img = body()
    save(d2 / "b_front.png", img); save(d2 / "b_back.png", img)
    save(d2 / "b_right.png", body(narrow=True)[:, ::-1])
    ok("复制背面 rc=1", run(d2) == 1)

    # ③ 反例：side 缩 0.9（取景不一致）
    d3 = d / "scale"; d3.mkdir()
    save(d3 / "c_front.png", body()); save(d3 / "c_back.png", body(head=HAIR))
    save(d3 / "c_right.png", shrink(body(narrow=True)[:, ::-1], 0.9))
    ok("换取景 rc=1", run(d3) == 1)

    # ④ 反例：某视图多一块碎片
    d4 = d / "blob"; d4.mkdir()
    save(d4 / "d_front.png", body()); save(d4 / "d_back.png", body(head=HAIR))
    save(d4 / "d_right.png", body(narrow=True, blob=True)[:, ::-1])
    ok("碎片 rc=1", run(d4) == 1)

    # ④b 顶部小远端块 = 发饰，降 warn 且 strict 不升红
    M = body(); M[8:20, 8:20] = HAIR
    _m4 = V.load_mask(_tmp_png(d / "h_hair.png", M))
    _c4 = [c for c in V.check({"front": _m4, "back": _m4})["checks"] if c["id"] == "C4"][0]
    ok("C4 发饰远端块 pass（记录，不判缺陷）", _c4["level"] == "pass", str(_c4))
    ok("C4 发饰放行不被 strict 升红", _c4["escalate_under_strict"] is False, str(_c4))

    # ④c 基线配件白名单：同一远端块 pass；新增远端块仍 fail
    _sig = V.far_component_signatures(_m4)
    from tools.viewer import edge_diff as _ED
    _l4, _r4 = _ED.row_edges(_m4)
    _base4 = {"left_edges": [None if np.isnan(x) else int(x) for x in _l4],
              "right_edges": [None if np.isnan(x) else int(x) for x in _r4],
              "far_components": _sig}
    _ent4 = {"front": _base4, "back": _base4}
    _c4w = [c for c in V.check({"front": _m4, "back": _m4}, baseline_edges=_ent4)["checks"] if c["id"] == "C4"][0]
    ok("C4 基线已审批配件 pass", _c4w["level"] == "pass", str(_c4w))
    M2 = body(); M2[8:20, 8:20] = HAIR; M2[300:312, 8:20] = HAIR
    _m5 = V.load_mask(_tmp_png(d / "h_new.png", M2))
    _c4n = [c for c in V.check({"front": _m5, "back": _m5}, baseline_edges=_ent4)["checks"] if c["id"] == "C4"][0]
    ok("C4 新增远端块仍 fail", _c4n["level"] == "fail", str(_c4n))

    # ⑤ 反例：左右不互为镜像（左错位 12px）
    d5 = d / "mirror"; d5.mkdir()
    save(d5 / "e_front.png", body()); save(d5 / "e_back.png", body(head=HAIR))
    save(d5 / "e_left.png", body(narrow=True, dx=12))
    save(d5 / "e_right.png", body(narrow=True)[:, ::-1])
    rc = run(d5)
    ok("左右错位 rc=1", rc == 1, f"rc={rc}")

    # ⑤b 头发天然不对称：全身 IoU 掉下 0.9，但身体仍镜像 → C3 应 pass
    L = body(narrow=True); L[0:80, 150:190] = HAIR
    R = body(narrow=True)
    _c3 = [c for c in V.check({"left": V.load_mask(_tmp_png(d / "g_left.png", L)),
                              "right": V.load_mask(_tmp_png(d / "g_right.png", R))})["checks"] if c["id"] == "C3"][0]
    ok("C3 去头顶后不误伤单侧头发", _c3["level"] == "pass" and _c3["values"]["iou_full"] < 0.9,
       str(_c3["values"]))

    # ⑥ 未测 ≠ pass：只给 front
    d6 = d / "one"; d6.mkdir()
    save(d6 / "f_front.png", body())
    rep = V.check({"front": V.load_mask(d6 / "f_front.png")})
    ok("缺视图 C0 untested", any(c["id"] == "C0" and c["level"] == "untested" for c in rep["checks"]))
    ok("缺视图 rc=2", run(d6) == 2)

    # ⑦ 纯背景 → 前景空，rc=2（不静默 pass）
    d7 = d / "blank"; d7.mkdir()
    a = np.zeros((512, 512, 3), np.uint8); a[:, :] = BG
    save(d7 / "g_front.png", a); save(d7 / "g_back.png", a)
    ok("空前景 rc=2", run(d7) == 2)

    # ⑧ 色域：偏黄 → C6 报；warn 不改 rc，strict 才判红
    d8 = d / "palette"; d8.mkdir()
    save(d8 / "h_front.png", body()); save(d8 / "h_back.png", body(head=HAIR))
    save(d8 / "h_right.png", body(narrow=True, head=(240, 210, 90), tint=(240, 210, 90))[:, ::-1])
    rep = V.check({k: V.load_mask(d8 / f"h_{k}.png") for k in ("front", "back", "right")},
                  {k: np.asarray(Image.open(d8 / f"h_{k}.png").convert("RGB")) for k in ("front", "back", "right")})
    c6 = [c for c in rep["checks"] if c["id"] == "C6"][0]
    # C4 读数要能直接二分误报类型：frac = 散件占主体比例（不是像素数）
    c4s = [c for c in V.check({k: V.load_mask(d1 / f"a_{k}.png") for k in ("front", "back")}).get("checks", [])
           if c["id"] == "C4"][0]
    ok("C4 读数带 counts", "counts" in c4s["values"], str(c4s["values"]))
    ok("偏色 C6 报红", c6["level"] == "fail", c6["msg"])
    warn_rep = V.check({k: V.load_mask(d1 / f"a_{k}.png") for k in ("front", "back")},
                       {k: np.asarray(Image.open(d1 / f"a_{k}.png").convert("RGB")) for k in ("front", "back")},
                       c6_de_warn=-1.0)
    c6w = [c for c in warn_rep["checks"] if c["id"] == "C6"][0]
    ok("强制 warn 级（ΔE 阈值覆盖）", c6w["level"] == "warn", c6w["msg"])
    ok("warn 不改 rc", V.main(["--shots", str(d1), "--c6-de-warn", "-1"]) == 0)
    ok("strict 不翻描述性 C6 warn", V.main(["--shots", str(d1), "--c6-de-warn", "-1", "--strict"]) == 0)
    ok("strict 只翻结构性 warn 标记", c6w.get("escalate_under_strict") is False)


    # ⑨ 贴身断开件不算碎屑：侧视左侧多一块离主体 8px 的「袜口」（< NEAR_PX=20 → 不判）
    d9 = d / "nearpart"; d9.mkdir()
    side = body(narrow=True)[:, ::-1]
    b = V.view_stats(V.load_mask(_tmp_png(d9 / "probe.png", side)))["bbox"]
    x0 = max(0, b[0] - 8 - 30)
    side[b[1] + 120:b[1] + 160, x0:b[0] - 8] = SKIN
    save(d9 / "i_front.png", body()); save(d9 / "i_back.png", body(head=HAIR))
    save(d9 / "i_right.png", side)
    rep9 = V.check({k: V.load_mask(d9 / f"i_{k}.png") for k in ("front", "back", "right")},
                   {k: np.asarray(Image.open(d9 / f"i_{k}.png").convert("RGB")) for k in ("front", "back", "right")})
    c4n = [c for c in rep9["checks"] if c["id"] == "C4"][0]
    ok("贴身断开件 C4 不判红", c4n["level"] == "pass", c4n["msg"])
    rc9 = run(d9)
    ok("贴身断开件 rc=0", rc9 == 0, f"rc={rc9}")

    # ⑩ 视图歧义：`*_diff_front` 与 `*_pose_front` 都会冒充 front → 不猜，rc=2 并提示 --map
    d10 = d / "amb"; d10.mkdir()
    save(d10 / "skirt_diff_front.png", body()); save(d10 / "skirt_pose_front.png", body(head=HAIR))
    save(d10 / "skirt_back.png", body(head=HAIR)); save(d10 / "skirt_right.png", body(narrow=True)[:, ::-1])
    ok("歧义 front 被拒", set(V.ambiguous_views(d10)) == {"front"},
       str({k: len(v) for k, v in V.ambiguous_views(d10).items()}))
    ok("歧义时不认 front", "front" not in V.auto_views(d10), str(sorted(V.auto_views(d10))))
    import contextlib, io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = V.main(["--shots", str(d10)])
    out = buf.getvalue()
    ok("歧义 rc=2", rc == 2, f"rc={rc}")
    ok("歧义提示 --map", "--map" in out, out.strip().splitlines()[0][:80])


    # ⑪ 碎块在主体 bbox 之内的空白处（两腿之间）——bbox 近似看不见，像素膨胀才看得见
    d11 = d / "inner"; d11.mkdir()
    inner = body(); inner[470:485, 250:270] = (250, 250, 250)  # 裙摆下 30px、两腿间 40px 的空白
    save(d11 / "l_front.png", inner); save(d11 / "l_back.png", body(head=HAIR))
    save(d11 / "l_right.png", body(narrow=True)[:, ::-1])
    rep11 = V.check({k: V.load_mask(d11 / f"l_{k}.png") for k in ("front", "back", "right")},
                    {k: np.asarray(Image.open(d11 / f"l_{k}.png").convert("RGB")) for k in ("front", "back", "right")})
    c4i = [c for c in rep11["checks"] if c["id"] == "C4"][0]
    ok("bbox 内碎块 C4 判红", c4i["level"] == "fail", c4i["msg"])
    ok("bbox 内碎块 rc=1", run(d11) == 1)

    # ⑫ 断体（横切一刀）：主体块 <60% 前景 → 硬红
    d12 = d / "split"; d12.mkdir()
    cut = body(); cut[250:300, :] = BG
    save(d12 / "n_front.png", cut); save(d12 / "n_back.png", body(head=HAIR))
    save(d12 / "n_right.png", body(narrow=True)[:, ::-1])
    rep12 = V.check({k: V.load_mask(d12 / f"n_{k}.png") for k in ("front", "back", "right")},
                    {k: np.asarray(Image.open(d12 / f"n_{k}.png").convert("RGB")) for k in ("front", "back", "right")})
    c4s = [c for c in rep12["checks"] if c["id"] == "C4"][0]
    ok("断体 C4 判红", c4s["level"] == "fail", c4s["msg"])
    ok("断体 rc=1", run(d12) == 1)

    # ⑬ _side 与 _right 同目录：同一视角两个名字，取 right 并记说明（不判歧义）
    d13 = d / "sideright"; d13.mkdir()
    save(d13 / "o_front.png", body()); save(d13 / "o_back.png", body(head=HAIR))
    save(d13 / "o_side.png", body(narrow=True)[:, ::-1])
    save(d13 / "o_right.png", body(narrow=True)[:, ::-1])
    paths13, amb13, notes13 = V.resolve_views(d13)
    ok("side+right 取 right", paths13.get("right", Path("/x")).name == "o_right.png", str(notes13))
    ok("side+right 不判歧义", "right" not in amb13, str(amb13))
    rc13 = run(d13)
    ok("side+right rc=0", rc13 == 0, f"rc={rc13}")

    # ⑭ --map 裸文件名 + --map-dir（照文档抄也得能跑）
    buf2 = io.StringIO()
    with contextlib.redirect_stdout(buf2):
        rc14 = V.main(["--map", "front=o_front.png,back=o_back.png,right=o_right.png",
                       "--map-dir", str(d13)])
    ok("--map 裸名靠 --map-dir 解析", rc14 == 0, f"rc={rc14}")


    # ⑮ 目录直判入口（run.py shots 与 CLI 共用）：rc / schema / images 指纹
    rc15, rep15 = V.run_dir(d1)
    ok("run_dir 四视图 rc=0", rc15 == 0, f"rc={rc15}")
    ok("run_dir 自带 schema", rep15.get("schema") == V.SELFCHECK_SCHEMA)
    ok("run_dir 记 images.sha16", set(rep15["images"]) == {"front", "back", "left", "right"}, str(rep15["images"]))
    ok("sha16 是 16 位十六进制", all(len(v) == 16 for v in rep15["images"].values() if v))

    # ⑯ 目录直判：歧义 → rc=2 且不冒充通过；空前景 → error 标记
    rc16, rep16 = V.run_dir(d10)
    ok("run_dir 歧义 rc=2", rc16 == 2, f"rc={rc16}")
    ok("run_dir 歧义 verdict=UNTESTED", rep16["verdict"] == "UNTESTED")
    rc17, rep17 = V.run_dir(d7)
    ok("run_dir 空前景 rc=2", rc17 == 2)
    ok("run_dir 空前景带 error", rep17.get("error") == "empty_foreground", str(rep17.get("error")))


    # ⑰ 幂等与三态：digest 只跟 checks 走；incomplete 可区分；C4 结构 warn 受 strict
    # 与上面目录入口的真实运行比，再跑一次才验证重复性。
    _, repeat = V.run_dir(d1)
    ok("两次跑 digest 相同", rep15["digest"] == repeat["digest"], rep15["digest"])
    ok("status=complete（无 untested）", rep15["status"] == "complete", rep15["status"])
    ok("C6 escalate=False", [c for c in rep15["checks"] if c["id"] == "C6"][0]["escalate_under_strict"] is False)
    rc20, rep20 = V.run_dir(d2)          # 两视图（front/back 之外缺 back? 见 d2：front/back/right）
    ok("status 字段存在", "status" in rep20 and rep20["status"] in ("complete", "incomplete"))


    # ⑱ ΔE2000 双写：同色=0、明显色差>20；偏黄视图的 C6 要带 deltae_max
    ok("ΔE 同色=0", float(V.deltae2000(V.rgb_to_lab([[200, 120, 90]]),
                                        V.rgb_to_lab([[200, 120, 90]]))[0]) < 0.01)
    ok("ΔE 红/暗红>20", float(V.deltae2000(V.rgb_to_lab([[255, 0, 0]]),
                                            V.rgb_to_lab([[128, 0, 0]]))[0]) > 20)
    c6d = [c for c in rep["checks"] if c["id"] == "C6"][0]
    ok("C6 带 deltae_max", "deltae_max" in c6d["values"], str(c6d["values"]))
    ok("偏黄视图 ΔE 明显", (c6d["values"].get("deltae_max") or 0) > 8, str(c6d["values"].get("deltae_max")))

    # ⑲ C6 均值色门控（docs/1126 §13.6）：J 未崩时均值色不判级；J 崩了才允许抬级
    ok("门控关：材质构成差 mean4.36 不假红", V.c6_level(0.23, 4.36, 0.656) == ("pass", None),
       str(V.c6_level(0.23, 4.36, 0.656)))
    ok("门控开：整体+10 mean3.16 → warn(mean)", V.c6_level(0.26, 3.16, 0.28) == ("warn", "mean_gated"),
       str(V.c6_level(0.26, 3.16, 0.28)))
    ok("门控开但 mean 低（整体+6）→ pass", V.c6_level(0.26, 1.91, 0.24) == ("pass", None),
       str(V.c6_level(0.26, 1.91, 0.24)))
    ok("palette 自身越线优先，side=palette", V.c6_level(3.14, 1.2, 0.41) == ("warn", "palette"),
       str(V.c6_level(3.14, 1.2, 0.41)))
    ok("门控开：mean 越 fail 线也只 warn(mean)", V.c6_level(0.2, 6.4, 0.2) == ("warn", "mean_gated"),
       str(V.c6_level(0.2, 6.4, 0.2)))

    # 同一配色、不同面积构成 → palette 0 / J 1，均值色高但门控关，C6 pass
    H, W = 160, 160
    m = np.zeros((H, W), bool); m[20:140, 40:120] = True

    def _two(cut):
        a = np.zeros((H, W, 3), np.uint8); a[:, :] = (120, 80, 60); a[:, cut:] = (200, 160, 130)
        return a
    # 前景横跨 40..120；cut=80 → 前后各 40px；cut=112 → 主体多数为 (200,160,130)
    r_comp = V.check({"front": m, "back": m}, {"front": _two(80), "back": _two(112)})
    c6c = [c for c in r_comp["checks"] if c["id"] == "C6"][0]
    ok("构成差仅调色板 0 / J 1", c6c["values"]["deltae_max"] == 0 and c6c["values"]["jaccard"] == 1,
       str(c6c["values"]))
    ok("构成差均值色高但 C6 pass", c6c["level"] == "pass" and (c6c["values"]["mean_color_deltae_max"] or 0) > 3,
       str(c6c["values"]))
    ok("构成差 side=None（均值色未触发）", c6c["values"]["deltae_side"] is None, str(c6c["values"]))

    # ⑳ C2 旧 profile/corr 已退役，只留在 legacy_metrics（不判级、不进 core_digest）
    c2r = [c for c in rep["checks"] if c["id"] == "C2"][0]
    for k in ("profile_dev_max_px", "profile_dev_max_row", "profile_dev_frac", "profile_dev_p95_px"):
        ok(f"C2 legacy 带 {k}", k in c2r["values"].get("legacy_metrics", {}), str(c2r["values"]))
    ok("C2 顶层不再有 corr", "corr" not in c2r["values"], str(c2r["values"]))

    ok("C2 恒 pass（record-only）", c2r["level"] == "pass", c2r["level"])

    # C2 同帧边缘记录：基线一致 → 0/PASS；整体横移 5px → edge FAIL 但 C2 仍 pass
    from tools.viewer import edge_diff as _E
    _l, _r = _E.row_edges(m)
    _ent = {"left_edges": [None if np.isnan(x) else int(x) for x in _l],
            "right_edges": [None if np.isnan(x) else int(x) for x in _r], "floor": 2}
    _same = V.check({"front": m, "back": m}, baseline_edges={"front": _ent})
    _c2s = [c for c in _same["checks"] if c["id"] == "C2"][0]
    ok("C2 边缘基线一致 → 0px", _c2s["values"]["edge_max_px"] == 0, str(_c2s["values"]))
    ok("C2 边缘基线一致 → PASS 记录", _c2s["values"]["edge_verdict"] == "PASS", str(_c2s["values"]))
    ok("C2 evidence 带 row", any("row" in e for e in _c2s.get("evidence", [])), str(_c2s))
    ok("所有 evidence ≤3 条", all(len(c.get("evidence", [])) <= 3 for c in _same["checks"]),
       str([(c["id"], len(c.get("evidence", []))) for c in _same["checks"]]))
    ok("每条 evidence 带 metric", all("metric" in e for c in _same["checks"]
                                    for e in c.get("evidence", [])), str(_same["checks"]))
    _ms = np.zeros_like(m); _ms[:, 5:] = m[:, :-5]
    _sh = V.check({"front": _ms, "back": m}, baseline_edges={"front": _ent})
    _c2h = [c for c in _sh["checks"] if c["id"] == "C2"][0]
    ok("C2 边缘横移 5px → WARN 记录（缺 back，单视图不直接红）", _c2h["values"]["edge_max_px"] == 5 and _c2h["values"]["edge_verdict"] == "WARN",
       str(_c2h["values"]))
    ok("C2 边缘横移 → warn（WARN 档，不阻断）", _c2h["level"] == "warn", _c2h["level"])
    _sh2 = V.check({"front": _ms, "back": _ms}, baseline_edges={"front": _ent, "back": _ent})
    _c2b = [c for c in _sh2["checks"] if c["id"] == "C2"][0]
    ok("C2 back 也 FAIL → 聚合 FAIL", _c2b["values"]["edge_verdict"] == "FAIL", str(_c2b["values"]))
    ok("C2 聚合 FAIL 在 --strict 下可升红", _c2b["escalate_under_strict"] is True, str(_c2b))

    # C3 专用容差：工作台明暗边缘被 bg_tol=12 吃掉一圈时，对称件会假 fail。
    # 构造左右边缘灰度差 5/15 的对称件：C3 用 2 应 pass，用 12 应 fail。
    with tempfile.TemporaryDirectory() as td:
        shape = np.zeros((256, 256), bool); shape[24:232, 24:232] = True
        def _edge(v):
            arr = np.full((256, 256, 3), 200, np.uint8); arr[shape] = 80
            er = np.asarray(Image.fromarray((shape * 255).astype(np.uint8))
                            .filter(ImageFilter.MinFilter(21))) > 0
            arr[shape & ~er] = v
            return arr
        d = Path(td)
        for n, a in (("front", _edge(200)), ("back", _edge(200)),
                     ("left", _edge(195)), ("right", np.fliplr(_edge(185))) ):
            save(d / f"{n}.png", a)
        paths = {n: d / f"{n}.png" for n in ("front", "back", "left", "right")}
        r2 = V.judge(paths, c3_bg_tol=2)[1]
        r12 = V.judge(paths, c3_bg_tol=12)[1]
        c3_2 = [c for c in r2["checks"] if c["id"] == "C3"][0]
        c3_12 = [c for c in r12["checks"] if c["id"] == "C3"][0]
        ok("C3 专用容差 2 → 对称件 pass", c3_2["level"] == "pass", f"{c3_2['level']} {c3_2['values']}")
        ok("C3 专用容差 12 → 同一件假 fail（证明旧口径）", c3_12["level"] == "fail",
           f"{c3_12['level']} {c3_12['values']}")

    # C1 专用容差：left 轮廓顶边被吃掉 3px 时，默认 mask 会假 fail；c1_views 应把它拉回 2px。
    _b = np.zeros((256, 256), bool); _b[10:240, 30:220] = True
    _l = np.zeros((256, 256), bool); _l[13:240, 30:220] = True
    _rgb = np.full((256, 256, 3), 86, np.uint8)
    _imgs = {k: _rgb for k in ("front", "back", "left", "right")}
    from unittest.mock import patch
    with patch.object(V, "view_stats", wraps=V.view_stats) as stat_calls:
        _bad = V.check({"front": _b, "back": _b, "left": _l, "right": _b}, _imgs)
        ok("C1 默认轮廓只取已计算几何", stat_calls.call_count == 4, str(stat_calls.call_count))
    with patch.object(V, "view_stats", wraps=V.view_stats) as stat_calls:
        _good = V.check({"front": _b, "back": _b, "left": _l, "right": _b}, _imgs,
                        c1_views={"front": _b, "back": _b, "left": _b, "right": _b})
        ok("C1 专用轮廓不重复统计连通块", stat_calls.call_count == 4, str(stat_calls.call_count))
    _c1bad = [c for c in _bad["checks"] if c["id"] == "C1"][0]
    _c1good = [c for c in _good["checks"] if c["id"] == "C1"][0]
    ok("C1 默认 mask 顶差 3px → fail", _c1bad["level"] == "fail", f"{_c1bad['level']} {_c1bad['values']}")
    ok("C1 专用 mask 顶差 2px → pass", _c1good["level"] == "pass", f"{_c1good['level']} {_c1good['values']}")

    print(f"{N[0] - len(FAIL)}/{N[0]} 通过")
    for f in FAIL:
        print("  × " + f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
