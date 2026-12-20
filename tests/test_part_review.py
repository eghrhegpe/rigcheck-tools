# AI生成
"""test_part_review.py — P0 面号保真门（GSD Review Workbench 的第一道验收）

验证的不是「画得好看」，而是：**原始 OBJ 文本的面，与加载器、proxy、region 查找四处逐面相等。**
覆盖的错法：
1. `f v/vt/vn` 与 `v//vn` 两种写法（读错就会把面号认错）。
2. 负索引（-1 = 最后一个顶点，解析口径错了整份高亮都会偏）。
3. CRLF 换行（Windows 导出常见）。
4. 四边形（不能为了渲染偷偷三角化后忘掉映射）。
5. proxy 面序被改、属性少一条、面号写错、region 挂错、源文件变了 —— 五种都要 FAIL。
"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))
import part_manifest as PM  # noqa: E402
import part_region as PR  # noqa: E402
import part_review as RV  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402


def _obj(path, crlf=True, quads=True, negative=True):
    """造一份「故意难读」的 OBJ：正/负索引、v/vt/vn、v//vn、四边形、o 段名、空行。"""
    nl = "\r\n" if crlf else "\n"
    lines = ["# 测试件", "mtllib x.mtl", "o tripo_part_0", ""]
    pts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1)]
    for p in pts:
        lines.append("v %d %d %d" % p)
    lines += ["vt 0 0", "vt 1 0", "vt 1 1", "vt 0 1"]
    lines += ["vn 0 0 1"]
    # 面 1：v/vt/vn 全写；面 2：v//vn；面 3：负索引
    lines.append("f 1/1/1 2/2/1 3/3/1")
    lines.append("f 1//1 3//1 5//1")
    if negative:
        lines.append("f -1 -3 -2")          # 6,4,5
    if quads:
        lines.append("f 1 2 3 4")           # 四边形不准三角化
    lines += ["o tripo_part_1", "f 2 3 6"]
    p = Path(path)
    p.write_text(nl.join(lines) + nl, encoding="utf-8")
    return p


def main() -> int:
    bad = []

    def check(cond, msg):
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    tmp = Path(tempfile.mkdtemp(prefix="partreview_"))
    obj = _obj(tmp / "hard.obj")
    man = PM.build_manifest(obj)
    sha = man["asset"]["source_sha256"]

    # 全 unknown 的 reconciled（只验面号，不验语义）
    ov = dict(schema_version=1, asset_sha256=sha, manifest_sha256=sha, annotations=[])
    rec = PR.reconcile(man, ov)

    rf = RV.raw_faces(obj)
    lf = __import__("rigcheck_util").load_obj_faces(obj)[2]
    check(rf == lf, "文本解析 == 加载器：四种 f 写法 + 负索引 + 四边形全部一致")
    check(rf[2] == [6, 4, 5], "负索引 -1/-3/-2 在 6 顶点文件里解析成 6/4/5")

    rep = RV.audit(obj, rec, sample=100, seed=0)
    check(rep["verdict"] == "PASS", "P0 硬样例：抽样（不足 100 取全部）全对，全文件面序一致")
    check(rep["sample_size"] == len(rf), "样本量 = min(100, 面数)")
    check(rep["full_face_match"], "全文件面序一致（不是只看抽样）")

    proxy = RV.build_proxy(obj, rec)
    check(len(proxy["faces"]) == len(rf) and proxy["faces"] == rf, "P1 proxy 不重排/不三角化：逐面等于原始文本")
    check(all(a["source_face_id"] == i for i, a in enumerate(proxy["face_attrs"])), "attrs 的 source_face_id == 面号")
    check(len(proxy["vertices"]) == 6, "proxy 顶点数 = 原始顶点数（没焊接）")

    # 篡改反例
    def tam(fn):
        p = copy.deepcopy(proxy)
        fn(p)
        return RV.check_proxy(p, obj, rec)

    def _order(p):
        a, b = p["faces"][0][0], p["faces"][0][1]
        p["faces"][0][0], p["faces"][0][1] = b, a

    def _drop(p):
        p["face_attrs"].pop()

    def _idx(p):
        p["face_attrs"][1]["source_face_id"] = 0

    def _region(p):
        p["face_attrs"][0]["region_id"] = "region_9999"

    def _count(p):
        p["faces"].pop()

    check(any(c == "ORDER" for c, _ in tam(_order)), "面顶点被换序 → ORDER FAIL")
    check(any(c == "ATTR_COUNT" for c, _ in tam(_drop)), "属性少一条 → ATTR_COUNT FAIL")
    check(any(c == "ATTR_INDEX" for c, _ in tam(_idx)), "source_face_id 写错 → ATTR_INDEX FAIL")
    check(any(c == "REGION" for c, _ in tam(_region)), "region 挂到不存在的 id → REGION FAIL")
    check(any(c == "COUNT" for c, _ in tam(_count)), "少一个面 → COUNT FAIL")

    # 源文件改变 → STALE
    obj.write_text(obj.read_text(encoding="utf-8") + "v 9 9 9\n", encoding="utf-8")
    check(any(c == "STALE" for c, _ in RV.check_proxy(proxy, obj, rec)), "源文件变了 → STALE FAIL")

    # 有真实 region 时，面→region 查找必须与 reconciled 一致
    obj2 = _obj(tmp / "split.obj", crlf=False)
    man2 = PM.build_manifest(obj2)
    sha2 = man2["asset"]["source_sha256"]
    n = man2["asset"]["source_face_count"]
    ov2 = dict(schema_version=1, asset_sha256=sha2, manifest_sha256=sha2,
               annotations=[dict(region_id="region_0001", source_faces=PM.encode_runs(range(n // 2)),
                                 semantic="torso", parent=None, confidence=1.0, binding_role="unknown",
                                 evidence=dict(method="manual", review_status="confirmed", reviewer_note="t"))])
    rec2 = PR.reconcile(man2, ov2)
    rep2 = RV.audit(obj2, rec2, sample=100, seed=7)
    check(rep2["verdict"] == "PASS" and rep2["sample_bad"] == 0, "有 region 分区时，抽样面 region 归属全对")
    check(all(s["region_id"] == s["expected_region"] for s in rep2["samples"]), "每条样本的 region 与 reconciled 一致")

    # CLI：落 proxy 再 --check
    out = tmp / "proxy.json"
    (tmp / "r2.json").write_text(json.dumps(rec2, ensure_ascii=False), encoding="utf-8")
    rc = RV.main([str(obj2), "--reconciled", str(tmp / "r2.json"), "--proxy", str(out)])
    check(rc == 0 and out.exists(), "CLI --proxy 生成成功（P1）")
    rc2 = RV.main([str(out), "--reconciled", str(tmp / "r2.json"), "--check"])
    check(rc2 == 0, "CLI --check 回读 proxy 仍 PASS")

    print(("\nPART REVIEW：全部通过" if not bad else f"\nPART REVIEW：{len(bad)} 项失败"))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
