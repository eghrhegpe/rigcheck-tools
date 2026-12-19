"""判据判别力体检：纯函数层（不读真树）。

四条红例对应本件要防的四种假信号：
  1) `_selection.json` 式的「判据声明」不能数成「判过且全绿」；
  2) 恒 False 的判据必须判「零区分·恒通过」，不能算“健康”；
  3) 恒 True 的判据（G3/G4 型）必须判「零区分·恒红」；
  4) `direction == 0` 的 worse 字段必须单独报「结构死」。
"""
import unittest

from tools.gate.discrim_power import audit, corpus_mix, scan


def _ab(n, fired_keys, neutral=(), pair_id=0):
    """造一份 A/B 读数：keys 全集 = 12 项，fired 命中，neutral 是 direction=0。"""
    keys = ["tri_equiv", "components", "weld_components", "dup_verts", "boundary_edges",
            "weld_boundary_edges", "nonmanifold_edges", "flip_edges", "sheet_comps", "uv",
            "verts", "faces"]
    return {
        "src_sha_a": f"a{pair_id}", "src_sha_b": f"b{pair_id}",
        "metrics": [
            {"key": k, "a": 1, "b": 2, "delta": 1, "direction": 0 if k in neutral else -1,
             "worse": (k in fired_keys) and k not in neutral}
            for k in keys
        ],
    }


class Audit(unittest.TestCase):
    def _samples(self, payloads):
        return [{"fam": "A/B 对照(obj_diff)", "id": p["src_sha_a"], "file": "x",
                 "fired": {m["key"] for m in p["metrics"] if m.get("worse")},
                 "neutral": {m["key"] for m in p["metrics"] if m.get("direction") == 0},
                 "keys": {m["key"] for m in p["metrics"]}} for p in payloads]

    def test_constant_false_is_zero_discrim(self):
        res = audit(self._samples([_ab(i, set()) for i in range(5)]), min_n=4)
        rows = {r["key"]: r for r in res["rows"]}
        self.assertEqual(rows["uv"]["verdict"], "零区分·恒通过")
        self.assertEqual(rows["uv"]["fire"], 0)

    def test_constant_true_is_zero_discrim(self):
        res = audit(self._samples([_ab(i, {"components"}) for i in range(5)]), min_n=4)
        rows = {r["key"]: r for r in res["rows"]}
        self.assertEqual(rows["components"]["verdict"], "零区分·恒红")

    def test_neutral_is_structural_dead(self):
        res = audit(self._samples([_ab(i, set(), neutral={"verts"}) for i in range(5)]), min_n=4)
        self.assertIn({"fam": "A/B 对照(obj_diff)", "key": "verts", "n": 5}, res["neutral"])

    def test_healthy_criterion_not_flagged(self):
        # 1/6 = 17%（低于饱和线 1/3）：这才叫“会说话但不吵”
        payloads = [_ab(i, {"uv"} if i == 0 else set()) for i in range(6)]
        res = audit(self._samples(payloads), min_n=4)
        rows = {r["key"]: r for r in res["rows"]}
        self.assertEqual(rows["uv"]["verdict"], "有区分")
        self.assertAlmostEqual(rows["uv"]["rate"], round(1 / 6, 3))

    def test_half_fire_is_saturated(self):
        # 3/6 = 50%：命中率高同样是没判别力——永远有话说，不能当门禁
        payloads = [_ab(i, {"uv"} if i % 2 else set()) for i in range(6)]
        rows = {r["key"]: r for r in audit(self._samples(payloads), min_n=4)["rows"]}
        self.assertEqual(rows["uv"]["verdict"], "饱和")

    def test_small_sample_not_called_constant(self):
        res = audit(self._samples([_ab(i, set()) for i in range(2)]), min_n=4)
        rows = {r["key"]: r for r in res["rows"]}
        self.assertEqual(rows["uv"]["verdict"], "样本不足")


class Scan(unittest.TestCase):
    def test_declaration_is_not_a_sample(self):
        """_selection.json 的 metrics 只有 key/label，没有 delta —— 不能算样本。"""
        import json, tempfile, pathlib
        d = pathlib.Path(tempfile.mkdtemp())
        (d / "_selection.json").write_text(json.dumps({
            "metrics": [{"key": "n_suspect", "label": "可疑件", "lower_better": True}],
            "variants": []}, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(scan(d), [])

    def test_real_pair_is_a_sample(self):
        import json, tempfile, pathlib
        d = pathlib.Path(tempfile.mkdtemp())
        (d / "_diff_a__b.json").write_text(json.dumps(_ab(0, {"uv"})), encoding="utf-8")
        got = scan(d)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["fired"], {"uv"})


class Selection(unittest.TestCase):
    """选版层：判据不是「命中率」，是「批内离散度」——1 种取值 = 对选哪件没贡献。"""

    def _dir(self, variants, keys=("a", "b")):
        import json, tempfile, pathlib
        d = pathlib.Path(tempfile.mkdtemp())
        (d / "_selection.json").write_text(json.dumps({
            "asset": "X",
            "metrics": [{"key": k, "lower_better": True} for k in keys],
            "variants": [{"metrics": m} for m in variants]}, ensure_ascii=False), encoding="utf-8")
        return d

    def test_constant_criterion_is_flagged(self):
        d = self._dir([{"a": 1, "b": 5}, {"a": 1, "b": 6}, {"a": 1, "b": 7}])
        sel = audit(scan(d))["selection"]
        got = {r["key"]: r for r in sel}
        self.assertEqual(got["a"]["distinct"], 1)      # 三个变体都是 1，对选版零贡献
        self.assertEqual(got["b"]["distinct"], 3)
        self.assertFalse(got["a"]["blank"])

    def test_all_none_is_blank_not_constant(self):
        d = self._dir([{"a": None, "b": None}, {"a": None, "b": 2}])
        got = {r["key"]: r for r in audit(scan(d))["selection"]}
        self.assertTrue(got["a"]["blank"])             # 没数据 ≠ 判据恒定
        self.assertFalse(got["b"]["blank"])

    def test_single_variant_is_not_a_batch(self):
        d = self._dir([{"a": 1, "b": 2}])
        self.assertEqual(scan(d), [])

    # ── 对照类型：变体间 / 同源自比 / 同源跨版本回归 ──────────────────────
    def _pairs(self, docs):
        import json, tempfile, pathlib
        d = pathlib.Path(tempfile.mkdtemp())
        for i, extra in enumerate(docs):
            doc = {"a": f"a{i}.obj", "b": f"b{i}.obj",
                   "metrics": [{"key": "verts", "delta": 1, "direction": 0, "worse": False}]}
            doc.update(extra)
            (d / f"_diff_{i}.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        return corpus_mix(scan(d))

    def test_variant_pairs_are_not_regressions(self):
        m = self._pairs([{"src_sha_a": "11", "src_sha_b": "22", "tool_rev": 1},
                         {"src_sha_a": "33", "src_sha_b": "44", "tool_rev": 1}])
        self.assertEqual((m["variant"], m["self"], m["cross_rev"]), (2, 0, 0))

    def test_same_sha_across_revs_is_a_regression_pair(self):
        m = self._pairs([{"src_sha_a": "11", "src_sha_b": "11", "tool_rev": 1},
                         {"src_sha_a": "11", "src_sha_b": "11", "tool_rev": 2}])
        self.assertEqual((m["variant"], m["self"], m["cross_rev"]), (0, 0, 2))

    def test_same_sha_same_rev_is_self_not_regression(self):
        m = self._pairs([{"src_sha_a": "11", "src_sha_b": "11", "tool_rev": 1}])
        self.assertEqual((m["variant"], m["self"], m["cross_rev"]), (0, 1, 0))


if __name__ == "__main__":
    unittest.main()
