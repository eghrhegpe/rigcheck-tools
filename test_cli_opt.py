"""core.cli.opt：两段式 / 等号式 / 裸旗标 / 类型转换 四条边界。"""
import unittest

from core.cli import opt


class OptTest(unittest.TestCase):
    def test_two_part(self):
        a = ["--th", "200", "--out", "/tmp/x"]
        self.assertEqual(opt(a, "--th", 100), 200)
        self.assertEqual(opt(a, "--out", ""), "/tmp/x")

    def test_missing_returns_default(self):
        self.assertEqual(opt(["--a", "1"], "--th", 100), 100)

    def test_bare_flag_at_end(self):
        """裸旗标（末尾无值）报默认，不许 IndexError —— ik_shot 的历史事故。"""
        self.assertEqual(opt(["--tight"], "--tight", False), False)
        self.assertEqual(opt(["--tight"], "--tight", 5), 5)

    def test_eq_form(self):
        a = ["th=200", "out=/tmp/y"]
        self.assertEqual(opt(a, "th", 100, eq=True), 200)
        self.assertEqual(opt(a, "out", "", eq=True), "/tmp/y")
        self.assertEqual(opt(a, "nope", 7, eq=True), 7)

    def test_eq_does_not_match_prefix(self):
        """`th=` 不该命中 `thx=1`。"""
        self.assertEqual(opt(["thx=1"], "th", 100, eq=True), 100)

    def test_cast(self):
        self.assertEqual(opt(["--f", "0.5"], "--f", 0.0), 0.5)
        self.assertEqual(opt(["--f", "0.5"], "--f", None, cast=float), 0.5)
        self.assertEqual(opt(["--s", "abc"], "--s", None), "abc")

    def test_int_string_default_type(self):
        """default 是 int → 值转 int；default 是 str → 不转。"""
        self.assertEqual(opt(["--n", "12"], "--n", 0), 12)
        self.assertEqual(opt(["--n", "12"], "--n", ""), "12")

    def test_first_occurrence_wins(self):
        self.assertEqual(opt(["--th", "1", "--th", "2"], "--th", 0), 1)


if __name__ == "__main__":
    unittest.main()
