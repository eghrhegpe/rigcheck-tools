"""The historical cloth entrypoints delegate mesh preparation to one implementation."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ClothWeldBoundary(unittest.TestCase):
    def test_weld_variants_use_shared_preparation_with_explicit_mode(self):
        variants = {
            "cloth_bake.py": ("weld_with_map", True),
            "cloth_bake_ssd.py": ("weld", True),
            "cloth_bake_cluster.py": ("weld", True),
            "cloth_bake_layers.py": ("weld", True),
        }
        for filename, (wrapper, average) in variants.items():
            with self.subTest(filename=filename):
                tree = ast.parse((ROOT / "cloth" / filename).read_text(encoding="utf-8"))
                function = next(node for node in tree.body
                                if isinstance(node, ast.FunctionDef) and node.name == wrapper)
                calls = [node for node in ast.walk(function) if isinstance(node, ast.Call)]
                shared = [call for call in calls if isinstance(call.func, ast.Name)
                          and call.func.id == "weld_for_cloth"]
                self.assertEqual(len(shared), 1)
                mode = next(kw.value for kw in shared[0].keywords if kw.arg == "average")
                self.assertIs(ast.literal_eval(mode), average)
                self.assertFalse({"from_pydata", "unique"} & {
                    call.func.attr for call in calls if isinstance(call.func, ast.Attribute)
                })


if __name__ == "__main__":
    unittest.main()
