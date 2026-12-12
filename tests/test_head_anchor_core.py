# -*- coding: utf-8 -*-
"""test_head_anchor_core.py — 头/脸锚点一份实现，两份调用方（§三十一.6）。

改前录：120 张确定性合成掩膜（种子 20261212）下两份 anchors 的返回值。
两条不变量：
  1) `head_align_apply` 的读数**一个字段都不许变**（它是已经在对齐里用的那份）；
  2) `head_align_viz` 在 apply 拒判的图上**也不许给数**——它原来会给（27/120 例），
     拿那组数字画对齐框，等于把错的东西画得很像对的。
"""
import ast
import json
import sys
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
GOLD = json.loads((HERE / "fixtures" / "head_anchor_golden.json").read_text(encoding="utf-8"))
sys.path.insert(0, str(TOOL))
import registry  # noqa: E402
sys.path.insert(0, str(registry.find_script(TOOL, "head_anchor_core.py").parent))  # 族目录化后 core 在 head/
import registry  # noqa: E402


def _load(path, name, extra=None):
    s = registry.find_script(TOOL, path).read_text(encoding="utf-8")
    t = ast.parse(s)
    for f in ast.walk(t):
        if isinstance(f, ast.FunctionDef) and f.name == name:
            src = "\n".join(s.splitlines()[f.lineno - 1:f.end_lineno])
            ns = {"np": np, "FAIL": [], "print": lambda *a, **k: None}
            ns["fail"] = lambda c, w: ns["FAIL"].append(c)
            ns["_core_anchors"] = __import__("head_anchor_core").anchors
            ns.update(extra or {})
            exec(compile(src, f"<{path}>", "exec"), ns)
            return ns[name], ns
    raise SystemExit(f"{path} 没有 {name}")


def _corpus(seed=20261212, n=120):
    """与录制 golden 时同一套生成器（改这里必须重录 golden）。"""
    H = 256
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:H, 0:H]
    out = []
    for i in range(n):
        body = np.zeros((H, H), np.uint8)
        skin = np.zeros((H, H), np.uint8)
        y_top = int(rng.integers(5, 40))
        head_h = int(rng.integers(60, 140))
        y_chin = y_top + head_h
        shoulder = min(H - 2, y_chin + int(rng.integers(15, 80)))
        head_w = int(rng.integers(40, 110))
        cx = int(rng.integers(head_w // 2 + 2, H - head_w // 2 - 2))
        ellipse = ((yy - y_top) / (head_h / 2)) ** 2 + ((xx - cx) / (head_w / 2)) ** 2 <= 1
        body[ellipse] = 1
        body[y_chin:shoulder, max(0, cx - int(head_w * 0.9)):min(H, cx + int(head_w * 0.9))] = 1
        end = int(np.clip(y_chin + int(rng.integers(-3, 3)), y_top + 5, H - 1))
        skin[ellipse & (yy < end)] = 1
        if rng.random() < 0.25:
            skin[y_top:y_top + int(head_h * rng.uniform(0.1, 0.3)), :] = 0
        r = rng.random()
        if r < 0.08:
            body[:] = 0
            skin[:] = 0
        elif r < 0.16:
            body[:3, :] = 1
            skin[:3, :] = 1
        elif r < 0.22:
            skin[:] = 0
        # 第 4 位是真值 = **肤色末行**。注意本语料的椭圆半径写的是 head_h/2（以 y_top 为中心），
        # 所以实际头底是 y_top+head_h/2；变量 y_chin=y_top+head_h 是直径末端，**不是下巴**。
        # 早先拿 y_chin 当真值会得出"全错 41px"的假结论——尺子自己先错了一次。
        rows = np.where(skin.sum(1) > 0)[0]
        out.append((body, skin, f"m{i}", int(rows[-1]) if len(rows) else None))
    return out


class HeadAnchorCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = _corpus()
        # 注意：函数挂到类上会变成方法（self 被隐式传入）；用 staticmethod 包一层
        cls.fa, cls.nsa = _load("head_align_apply.py", "anchors")
        cls.fa = staticmethod(cls.fa)
        cls.fv, _ = _load("head_align_viz.py", "anchors")
        cls.fv = staticmethod(cls.fv)

    def test_apply_readings_unchanged(self):
        bad = []
        for (body, skin, tag, _truth), gold in zip(self.cases, GOLD):
            self.assertEqual(tag, gold["tag"])
            self.nsa["FAIL"].clear()
            got = self.fa(body, skin, tag)
            if got != gold["apply"]:
                bad.append((tag, gold["apply"], got))
            if list(self.nsa["FAIL"]) != list(gold["apply_fail"]):
                bad.append((tag, "fail 码不同", gold["apply_fail"], list(self.nsa["FAIL"])))
        self.assertEqual(bad, [])

    def test_viz_no_numbers_where_apply_refuses(self):
        leaks = []
        for (body, skin, tag, _truth), gold in zip(self.cases, GOLD):
            if gold["apply"] is None:            # 老 apply 拒判的图
                got = self.fv(body, skin, tag)
                if isinstance(got, dict) and "h" in got:
                    leaks.append((tag, got))
        self.assertEqual(leaks, [], "viz 又在 apply 拒判的图上给数了")

    def test_viz_readings_unchanged_where_both_judged(self):
        bad = []
        for (body, skin, tag, _truth), gold in zip(self.cases, GOLD):
            if gold["apply"] is None or not isinstance(gold["viz"], dict) or "error" in gold["viz"]:
                continue
            got = self.fv(body, skin, tag)
            exp = {k: v for k, v in gold["viz"].items()}
            if got != exp:
                bad.append((tag, exp, got))
        self.assertEqual(bad, [])

    def test_ground_truth_error(self):
        """golden 语料自带真值（可见肤色底端）。这条把契约从"两份一致"升级为"算得对"。"""
        bad = []
        for (body, skin, tag, truth), gold in zip(self.cases, GOLD):
            if not gold["apply"]:
                continue
            d = abs(gold["apply"]["y_chin"] - truth)
            if d > 3:
                bad.append((tag, truth, gold["apply"]["y_chin"], d))
        self.assertEqual(bad, [], f"{len(bad)} 张与真值偏差 >3px")

    def test_cx_uses_skin_not_body(self):
        """`cx` 取皮肤列范围中点，不取 body——单侧大发饰会把 body 中点拽偏 32px。

        真值是合成时脸椭圆的圆心。反证段确认这条判据不是恒真：
        同一张图的 body 口径确实偏 32px（旧实现）。
        """
        import head_cx_probe as P
        from head_anchor_core import anchors

        cases = P._cases()
        bad = []
        for name, body, skin, truth in cases:
            r = anchors(body, skin, name)
            if not r["ok"]:
                continue
            tol = 0.05 * r["face_max"]
            if abs(r["cx"] - truth) > tol:
                bad.append((name, round(r["cx"] - truth, 1), round(tol, 1)))
        self.assertEqual(bad, [], f"cx 偏差超 5% 脸宽：{bad}")

        # 反证：hair_left_big 的 body 口径应该偏 >20px，否则这条判据抓不到旧实现
        name, body, skin, truth = cases[1]
        self.assertEqual(name, "hair_left_big")
        r = anchors(body, skin, name)
        self.assertGreater(abs(P._cx_body(r, body) - truth), 20.0,
                           "body 口径没偏 → 用例本身失效，测不出回归")

    def test_only_one_implementation(self):
        """两份脚本里不许再长出算法本体（只许薄壳）。"""
        for path in ("head_align_apply.py", "head_align_viz.py"):
            src = registry.find_script(TOOL, path).read_text(encoding="utf-8")
            self.assertIn("_core_anchors(", src)
            self.assertNotIn("CHIN_RATIO", src, f"{path} 里又出现阈值字面量了")


if __name__ == "__main__":
    unittest.main()
