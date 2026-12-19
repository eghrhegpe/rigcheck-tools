"""bone_tags 正反用例：标签表校验是「单数据源」的地基，先钉四类失配。"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bone import bone_tags    # noqa: E402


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
    """两条 **built** spring 链共用 joint → TAG-DUP（分支链执行顺序未定义）。"""
    p = _w({"tags": [{"tag": "a", "status": "built", "joints": ["j1", "j2"]},
                     {"tag": "b", "status": "built", "joints": ["j2", "j3"]}]})
    try:
      with self.assertRaises(SystemExit) as e:
        bone_tags.load(p)
      self.assertIn("TAG-DUP", str(e.exception))
    finally:
      os.unlink(p)


  def test_pending_sharing_built_joint_allowed(self):
    """pending 只登记、不参与生成与验收（文档语义）：与 built 共用 joint 不判 DUP。"""
    p = _w({"tags": [{"tag": "a", "status": "built", "joints": ["j1", "j2"]},
                     {"tag": "b", "status": "pending", "joints": ["j2", "j3"]}]})
    try:
      d = bone_tags.load(p)             # 不抛
      self.assertEqual([t["tag"] for t in bone_tags.built_tags(d, spring=True)], ["a"])
    finally:
      os.unlink(p)


  def test_same_tag_duplicate_joint_rejected(self):
    """同一条 spring 链里 joint 重复 → TAG-DUP（2026-12-19 补：原来只查跨链，同标签漏检）。"""
    p = _w({"tags": [{"tag": "x", "status": "built", "joints": ["j1", "j2", "j1"]}]})
    try:
      with self.assertRaises(SystemExit) as e:
        bone_tags.load(p)
      self.assertIn("TAG-DUP", str(e.exception))
    finally:
      os.unlink(p)


  def test_pending_not_built(self):
    p = _w({"tags": [{"tag": "a", "status": "built", "joints": ["j1"]},
                     {"tag": "b", "status": "pending", "joints": []}]})
    d = bone_tags.load(p)
    self.assertEqual([t["tag"] for t in bone_tags.built_tags(d)], ["a"])
    os.unlink(p)


  def test_pending_to_built_transition(self):
    """状态翻转本身要测：pending 时生成/验收都不碰，转 built 后才进；spring 维度独立。"""
    p = _w({"tags": [{"tag": "chain", "status": "pending", "joints": ["j1", "j2"], "spring": True}]})
    d = bone_tags.load(p)
    self.assertEqual(bone_tags.built_tags(d), [])
    self.assertEqual(bone_tags.built_tags(d, spring=True), [])
    d2 = json.loads(open(p, encoding="utf-8").read())
    d2["tags"][0]["status"] = "built"
    open(p, "w", encoding="utf-8").write(json.dumps(d2))
    d2 = bone_tags.load(p)
    self.assertEqual([t["tag"] for t in bone_tags.built_tags(d2, spring=True)], ["chain"])
    d2["tags"][0]["spring"] = False
    open(p, "w", encoding="utf-8").write(json.dumps(d2))
    d3 = bone_tags.load(p)
    self.assertEqual(bone_tags.built_tags(d3, spring=True), [])
    self.assertEqual([t["tag"] for t in bone_tags.built_tags(d3, spring=False)], ["chain"])
    os.unlink(p)


  def test_accessory_flip_to_spring_must_tag_dup(self):
    """表里写着 would_violate_if_spring：一旦真翻成 spring，必须**立刻** TAG-DUP，不能靠人记着。"""
    real = json.loads(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                        "tags", "rinze_tags.json"), encoding="utf-8").read())
    acc = [t for t in real["tags"] if t.get("would_violate_if_spring")]
    self.assertEqual(len(acc), 2, "期望两条 accessory 链带结构注记")
    for t in acc:
        t["spring"] = True
    p = _w(real)
    with self.assertRaises(SystemExit) as e:
        bone_tags.load(p)
    self.assertIn("TAG-DUP", str(e.exception))
    os.unlink(p)


if __name__ == "__main__":
    unittest.main()
