"""细碎片识别测试：钉住「粘在主体上的细刺能被数出来」这一新能力。"""
import numpy as np
from tools.part import pixlib as P


def _rect(h=60, w=60):
    m = np.zeros((100, 100), bool)
    m[20:20 + h, 20:20 + w] = True
    return m


def test_clean_rect_has_no_fragments():
    r = P.attached_fragments(_rect(), r=3, min_px=16)
    assert r["n"] == 0 and r["px_total"] == 0


def test_thin_spike_attached_to_body_is_detected():
    m = _rect()
    m[40:42, 79:96] = True          # 2px 细、17px 长，粘在主体右侧
    assert P.components(m)["n"] == 1                 # 连通块计数只有 1 块（旧识别盲区）
    r = P.attached_fragments(m, r=3, min_px=16)
    assert r["n"] >= 1
    assert r["px_total"] >= 16


def test_thick_arm_is_not_flagged():
    m = _rect()
    m[35:50, 79:99] = True          # 15px 粗，开运算保得住 → 不算碎片
    r = P.attached_fragments(m, r=3, min_px=16)
    assert r["n"] == 0


def test_frag_share_bounds():
    m = _rect() + 0.0
    m = np.asarray(m, bool)
    m[40:42, 79:96] = True
    v = P.frag_share(m, r=3, min_px=16)
    assert v is not None and 0.0 < v < 0.1
    assert P.frag_share(np.zeros((10, 10), bool)) is None


if __name__ == "__main__":
    fns = [(k, v) for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for k, v in fns:
        v()
        print("ok  " + k)
    print(f"{len(fns)} 项全过")
