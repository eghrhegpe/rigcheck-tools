"""bone_tags 正反用例：标签表校验是「单数据源」的地基，先钉四类失配。"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bone_tags  # noqa: E402


def _w(d):
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(d, f, ensure_ascii=False)
    f.close()
    return f.name


class T(unittest.TestCase):
  def test_built_without_joints_is_empty_match(self):
    p = _w({"tags": [{"tag": "x", "status": "built", "joints": []}]})
    with self.assertRaises(SystemExit) as e:
        bone_tags.load(p)
    self.assertIn("EMPTY-MATCH", str(e.exception))


  def test_bad_status_rejected(self):
    p = _w({"tags": [{"tag": "x", "status": "done", "joints": ["a"]}]})
    with self.assertRaises(SystemExit) as e:
        bone_tags.load(p)
    self.assertIn("TAG-STATUS", str(e.exception))


  def test_shared_joint_rejected(self):
    p = _w({"tags": [{"tag": "a", "status": "built", "joints": ["j1", "j2"]},
                     {"tag": "b", "status": "pending", "joints": ["j2", "j3"]}]})
    with self.assertRaises(SystemExit) as e:
        bone_tags.load(p)
    self.assertIn("TAG-DUP", str(e.exception))


  def test_pending_not_built(self):
    p = _w({"tags": [{"tag": "a", "status": "built", "joints": ["j1"]},
                     {"tag": "b", "status": "pending", "joints": []}]})
    d = bone_tags.load(p)
    self.assertEqual([t["tag"] for t in bone_tags.built_tags(d)], ["a"])
    os.unlink(p)


if __name__ == "__main__":
    unittest.main()
