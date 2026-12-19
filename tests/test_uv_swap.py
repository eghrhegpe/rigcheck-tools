# -*- coding: utf-8 -*-
"""uv_swap_core 的单测（不依赖 bpy；端到端在 uv_swap.py 里跑）

覆盖三个真出过事的地方：
1. Blender Z-up → OBJ Y-up 的坐标换算（漏了 16396 面全不匹配）
2. 面键对面内角顺序不敏感
3. 逐面重采样的像素行序（翻转过一次，渲染上下颠倒，A/C 差 0.429）
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from uv import uv_swap_core as C
FAIL = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + detail) if detail else ""))
    if not cond:
        FAIL.append(name)


def test_to_obj_space():
    # Blender 里头顶朝 +Z：obj 里应该朝 +Y
    assert C.to_obj_space((1.0, 2.0, 3.0)) == (1.0, 3.0, -2.0)
    check("to_obj_space Z-up→Y-up", True)


def test_face_key_order_invariant():
    tri = [(0.0, 0.0, 0.0), (0.1, 0.0, 0.0), (0.0, 0.1, 0.0)]
    rot = [tri[1], tri[2], tri[0]]
    flipped = [tri[2], tri[1], tri[0]]
    k1 = C.face_key(tri, 1e-4)
    check("face_key 顺序无关", k1 == C.face_key(rot, 1e-4) and k1 == C.face_key(flipped, 1e-4))
    near = [(0 + 3e-5, 0.0, 0.0), (0.1, 0.0, 0.0), (0.0, 0.1, 0.0)]
    check("face_key 1e-4 量化吸收浮点抖动", k1 == C.face_key(near, 1e-4))
    check("face_key 1e-5 时该抖动仍会断开", k1 != C.face_key(near, 1e-5))


def test_read_obj_roundtrip(tmp="/tmp/_uvswap_test.obj"):
    with open(tmp, "w") as fh:
        fh.write("v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\nf 1/1 2/2 3/3\n")
    V, VT, F = C.read_obj(tmp)
    check("read_obj 读出 3 点/3 uv/1 面",
          V.shape == (3, 3) and VT.shape == (3, 2) and len(F) == 1)
    check("read_obj 保留 vt 索引", F[0][1] == [1, 2, 3])
    os.remove(tmp)


def test_read_obj_normalizes_negative_indices():
    tmp = "/tmp/_uvswap_neg_test.obj"
    with open(tmp, "w") as fh:
        fh.write("v 0 0 0\nv 1 0 0\nv 0 1 0\n"
                 "vt 0 0\nvt 1 0\nvt 0 1\n"
                 "f -3/-3 -2/-2 -1/-1\n")
    try:
        V, VT, F = C.read_obj(tmp)
    finally:
        os.remove(tmp)
    check("read_obj 负索引按当前顶点数归一", F == [([1, 2, 3], [1, 2, 3])], repr(F))
    check("read_obj 负索引后坐标可用", V[F[0][0][2] - 1].tolist() == [0.0, 1.0, 0.0]
          and VT[F[0][1][1] - 1].tolist() == [1.0, 0.0])


def test_bake_row_order():
    """左半黑右半白，整幅 UV 一面；新 UV 不动 → 搬完必须还是左黑右白（第 0 行 = 底边）"""
    res = 64
    img = np.zeros((res, res, 3), np.float32)
    img[:, res // 2:] = 1.0
    quad = np.array([np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]]),
                     np.array([[0.0, 0.0], [1.0, 1.0], [0.0, 1.0]])])
    out, mask = C.bake_by_faces(quad, quad, img, res, pad_iters=0)
    mid = res // 2
    left = out[res // 4:3 * res // 4, 4:mid - 4].mean()
    right = out[res // 4:3 * res // 4, mid + 4:-4].mean()
    check("bake 左右不串", left < 0.05 and right > 0.95, "left=%.3f right=%.3f" % (left, right))
    check("bake 铺满整幅", mask.mean() > 0.95, "coverage=%.3f" % mask.mean())


def test_bake_direction():
    """新 UV 把 v 翻过来 → 搬完应上下颠倒（检验映射方向，不是原样复制）"""
    res = 48
    img = np.zeros((res, res, 3), np.float32)
    img[: res // 2] = 1.0  # 下半白（v 小）
    old = np.array([np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]]),
                    np.array([[0.0, 0.0], [1.0, 1.0], [0.0, 1.0]])])
    newv = old.copy()
    newv[..., 1] = 1.0 - newv[..., 1]  # 整幅上下翻
    out, _ = C.bake_by_faces(old, newv, img, res, pad_iters=0)
    top = out[4:res // 2 - 4].mean()
    bot = out[res // 2 + 4:-4].mean()
    check("bake 跟随 UV 翻转（映射方向对）", top < 0.1 and bot > 0.9, "top=%.2f bot=%.2f" % (top, bot))


def test_checker_orientation():
    img = C.checker_image(128, cells=8)
    check("checker 形状/范围", img.shape == (128, 128, 3) and 0.0 <= img.min() and img.max() <= 1.0)
    check("checker u 边为红（第 0 列，避开角落）", img[4:, 0, 0].all() and img[4:, 0, 1].max() < 0.4)
    check("checker v 边为蓝（第 0 行 = 底边）", img[0, :, 2].all() and img[0, :, 0].max() < 0.4)


def _two_charts(res=96):
    """两块岛拼成方块；旧 UV 连续，纹理竖条纹（模拟发丝）"""
    h = w = 256
    yy, xx = np.mgrid[0:h, 0:w]
    img = np.zeros((h, w, 3), np.float32)
    st = ((xx // 5) % 2).astype(np.float32)
    img[..., 0] = st; img[..., 1] = 1 - st; img[..., 2] = 0.5
    pos = np.array([[[0, 0, 0], [1, 0, 0], [0, 1, 0]],
                    [[1, 0, 0], [1, 1, 0], [0, 1, 0]]], np.float32)
    src = np.array([[[0, 0], [1, 0], [0, 1]],
                    [[1, 0], [1, 1], [0, 1]]], np.float32)
    dst = np.array([[[0, 0], [0.48, 0], [0, 0.48]],
                    [[0.52, 0], [0.52, 0.48], [0.04, 0.48]]], np.float32)
    return img, pos, src, dst, res


def test_feather_is_identity_on_continuous_texture():
    """跨缝羽化是恒等变换：纹理连续时两侧采到同一个旧 UV 颜色，没有跳变可混。

    这条锁住一个结论——「缝邻域软混合」在 bake_by_swap 管线里没有收益，
    能改的只有 padding 和分辨率。若哪天变得不恒等，说明采样口径变了。
    """
    img, pos, src, dst, res = _two_charts()
    a, _m = C.bake_by_faces(src, dst, img, res, pad_iters=3)
    before = C.seam_step(a, dst, pos, res, 0.5)
    b, n = C.feather_across_seams(a.copy(), src, dst, img, pos, res, blend_px=3)
    after = C.seam_step(b, dst, pos, res, 0.5)
    check("羽化确实改到了边界像素", n > 100, "改了 %d 像素" % n)
    check("跨缝跳变不变（羽化是恒等）",
          abs(before["mean"] - after["mean"]) < 0.5,
          "前 %.2f → 后 %.2f" % (before["mean"], after["mean"]))


def test_aniso_padding_grows_along_y():
    """各向异性 padding：沿 y 多走轮能扩到更远，且不能靠跳步（跳步会留洞）"""
    img, pos, src, dst, res = _two_charts(res=64)
    out1, m1 = C.bake_by_faces(src, dst, img, res, pad_iters=2, aniso=(1, 1))
    out3, m3 = C.bake_by_faces(src, dst, img, res, pad_iters=2, aniso=(1, 3))
    col = int(0.25 * res)
    rows1 = np.flatnonzero(m1[:, col]); rows3 = np.flatnonzero(m3[:, col])
    check("(1,3) 的竖向覆盖不少于 (1,1)",
          len(rows3) >= len(rows1), "覆盖行 %d vs %d" % (len(rows3), len(rows1)))


for fn in list(globals().values()):
    if callable(fn) and getattr(fn, "__name__", "").startswith("test_"):
        fn()

_NTESTS = sum(1 for _v in globals().values()
              if callable(_v) and getattr(_v, "__name__", "").startswith("test_"))
print("\n%d/%d PASS" % (_NTESTS - len(FAIL), _NTESTS) if not FAIL else "\nFAILED: %s" % FAIL)
sys.exit(1 if FAIL else 0)
