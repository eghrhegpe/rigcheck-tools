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

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import numpy as np
from PIL import Image
import view_selfcheck as V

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

    # ⑤ 反例：左右不互为镜像（左错位 12px）
    d5 = d / "mirror"; d5.mkdir()
    save(d5 / "e_front.png", body()); save(d5 / "e_back.png", body(head=HAIR))
    save(d5 / "e_left.png", body(narrow=True, dx=12))
    save(d5 / "e_right.png", body(narrow=True)[:, ::-1])
    rc = run(d5)
    ok("左右错位 rc=1", rc == 1, f"rc={rc}")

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
    ok("偏色 C6 报红", c6["level"] == "fail", c6["msg"])
    warn_rep = V.check({k: V.load_mask(d1 / f"a_{k}.png") for k in ("front", "back")},
                       {k: np.asarray(Image.open(d1 / f"a_{k}.png").convert("RGB")) for k in ("front", "back")},
                       palette_min=0.6)
    c6w = [c for c in warn_rep["checks"] if c["id"] == "C6"][0]
    ok("高阈值时 C6 warn", c6w["level"] == "warn", c6w["msg"])
    ok("warn 不改 rc", V.main(["--shots", str(d1), "--palette-min", "0.6"]) == 0)
    ok("strict 下 warn 判红", V.main(["--shots", str(d1), "--palette-min", "0.6", "--strict"]) == 1)

    print(f"{N[0] - len(FAIL)}/{N[0]} 通过")
    for f in FAIL:
        print("  × " + f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
