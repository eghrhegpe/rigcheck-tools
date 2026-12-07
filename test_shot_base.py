# -*- coding: utf-8 -*-
"""test_shot_base.py — 截图基线（accept/check）的判据钉住（系统 python + PIL，不需要 Blender）

分两段：
  ① 现状快照：先钉住 shot_track 的既有语义（本次实现基线时不许把它改歪）；
  ② 基线本体：accept 落盘 / check 通过 / 漂移拒收 / 基线被手改 / 缺基线 / 新帧未入基线。
"""
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import numpy as np
from PIL import Image
import shot_track as T

FAIL, N = [], [0]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


def save(path, block=True, dx=0):
    a = np.zeros((20, 20, 4), np.uint8)
    a[..., 3] = 255
    if block:
        a[6:12, 6 + dx:12 + dx, :3] = 255
    Image.fromarray(a, "RGBA").save(path)
    return str(path)


def manifest(dir_path, stem):
    doc = {"entries": [{"file": f"{stem}_{v}.png", "view": v, "pose": "rest",
                        "cam": {"ortho_scale": 1.0, "loc": [0, 3, 0.5], "rot": [0, 0, 0]},
                        "blend": {"sha": "aaa"}} for v in ("front", "back")]}
    (Path(dir_path) / "manifest.json").write_text(json.dumps(doc), encoding="utf-8")


with tempfile.TemporaryDirectory() as td:
    td = Path(td)

    # ① 现状快照（shot_track 既有语义，基线功能不许绕开它另造口径）
    prev, new = td / "p1", td / "n1"
    prev.mkdir(), new.mkdir()
    save(prev / "m_front.png", dx=0)
    save(new / "m_front.png", dx=0)
    r = T.compare_dirs(str(new), str(prev))
    ok("快照:同图->1对可比", r["counts"]["pairs"] == 1 and r["counts"]["ok"] == 1, str(r["counts"]))
    ok("快照:同图不报漂", r["counts"]["drift"] == 0)
    save(new / "m_front.png", dx=1)
    r = T.compare_dirs(str(new), str(prev))
    ok("快照:移1px->疑漂", r["counts"]["drift"] == 1, str(r["counts"]))
    ok("快照:移1px仍算ok不拦", r["counts"]["ok"] == 1)

    # ② 基线本体
    import shot_base as B

    shots = td / "shots"
    shots.mkdir()
    store = td / "store"
    save(shots / "m_front.png", dx=0)
    save(shots / "m_back.png", dx=0)
    manifest(shots, "m")

    rc = B.main(["accept", "--shots", str(shots), "--name", "m", "--store", str(store),
                 "--note", "首版验收：人眼过三视图", "--no-selfcheck"])
    ok("accept rc=0", rc == 0, str(rc))
    meta = json.loads((store / "m" / "baseline.json").read_text(encoding="utf-8"))
    ok("accept 记 schema", meta.get("schema") == "shot_baseline/1")
    ok("accept 记两帧", len(meta.get("frames") or []) == 2, str(len(meta.get("frames") or [])))
    ok("accept 抄了 PNG", (store / "m" / "m_front.png").is_file())
    ok("accept 抄了清单", (store / "m" / "manifest.json").is_file())
    ok("accept 记 blend sha", (meta.get("blend") or {}).get("sha") == "aaa", str(meta.get("blend")))
    ok("accept 记签字备注", meta.get("note") == "首版验收：人眼过三视图", str(meta.get("note")))

    rc = B.main(["check", "--shots", str(shots), "--name", "m", "--store", str(store), "--no-selfcheck"])
    ok("check 同图 rc=0", rc == 0, str(rc))

    save(shots / "m_front.png", dx=1)          # 1px 漂移
    rc = B.main(["check", "--shots", str(shots), "--name", "m", "--store", str(store), "--no-selfcheck"])
    ok("check 疑漂 rc=1", rc == 1, str(rc))

    save(shots / "m_front.png", block=False)   # 主体整个消失 → NO_SUBJECT
    rc = B.main(["check", "--shots", str(shots), "--name", "m", "--store", str(store), "--no-selfcheck"])
    ok("check 无主体 rc=1", rc == 1, str(rc))

    save(shots / "m_front.png", dx=0)
    # 1px 宽、够长的竖线 = 细缝候选（整体没漂但有一条断线）→ 基线闸必须拒
    a = np.zeros((80, 80, 4), np.uint8); a[..., 3] = 255
    a[10:70, 20:50, :3] = 255
    Image.fromarray(a, "RGBA").save(shots / "m_back.png")
    a[10:70, 30, :3] = 0
    Image.fromarray(a, "RGBA").save(shots / "m_back.png")
    b = np.zeros((80, 80, 4), np.uint8); b[..., 3] = 255
    b[10:70, 20:50, :3] = 255
    Image.fromarray(b, "RGBA").save(store / "m" / "m_back.png")
    meta2 = json.loads((store / "m" / "baseline.json").read_text(encoding="utf-8"))
    for fr in meta2["frames"]:
        if fr["file"] == "m_back.png":
            p2 = store / "m" / "m_back.png"
            import hashlib
            fr["sha256"] = hashlib.sha256(p2.read_bytes()).hexdigest()
    (store / "m" / "baseline.json").write_text(json.dumps(meta2), encoding="utf-8")
    rc = B.main(["check", "--shots", str(shots), "--name", "m", "--store", str(store), "--no-selfcheck"])
    ok("check 细缝候选 rc=1", rc == 1, str(rc))

    save(shots / "m_back.png", dx=0)
    (store / "m" / "m_front.png").write_bytes(b"tampered")   # 基线被手改
    rc = B.main(["check", "--shots", str(shots), "--name", "m", "--store", str(store), "--no-selfcheck"])
    ok("check 基线被改 rc=2", rc == 2, str(rc))

    rc = B.main(["check", "--shots", str(shots), "--name", "nope", "--store", str(store), "--no-selfcheck"])
    ok("check 无基线 rc=2", rc == 2, str(rc))

    # 新帧：本次多一张，基线里没有（重冻结要先 --force，防止手滑覆盖）
    rc = B.main(["accept", "--shots", str(shots), "--name", "m", "--store", str(store), "--force", "--no-selfcheck"])
    save(shots / "m_side.png", dx=0)
    rc = B.main(["check", "--shots", str(shots), "--name", "m", "--store", str(store), "--no-selfcheck"])
    ok("check 新帧未入基线 rc=1", rc == 1, str(rc))

    # 换了 blend 但像素全等：血缘不同必须拒收（不然“改了输入还绿”）
    doc = json.loads((shots / "manifest.json").read_text(encoding="utf-8"))
    for e in doc["entries"]:
        e["blend"]["sha"] = "bbb"
    (shots / "manifest.json").write_text(json.dumps(doc), encoding="utf-8")
    rc = B.main(["check", "--shots", str(shots), "--name", "m", "--store", str(store), "--no-selfcheck"])
    ok("check 换 blend rc=1", rc == 1, str(rc))


    # ===== N 视图自洽默认开（opt-out）：不主动加参数也必须过闸 =====
    import test_view_selfcheck as TV
    import shot_base as B2
    BG = TV.BG

    def body(png, narrow=False, head=TV.SKIN):
        Image.fromarray(TV.body(h=512, w=512, narrow=narrow, head=head)).save(png)

    d_amb = td / "amb"; d_amb.mkdir()
    body(d_amb / "q_front.png")
    body(d_amb / "q_back.png", head=TV.HAIR)
    store2 = td / "store2"; store2.mkdir()
    ok("默认开：缺 back 的 2 视图 accept 被拒",
       B2.main(["accept", "--shots", str(d_amb), "--name", "q", "--store", str(store2)]) == 2)
    ok("--no-selfcheck：同一目录 accept 放行",
       B2.main(["accept", "--shots", str(d_amb), "--name", "q", "--store", str(store2),
                "--no-selfcheck"]) == 0)

    d_dup = td / "dup3"; d_dup.mkdir()
    body(d_dup / "r_front.png")
    Image.open(d_dup / "r_front.png").save(d_dup / "r_back.png")   # 背面=正面拷贝
    body(d_dup / "r_right.png", narrow=True)
    store3 = td / "store3"; store3.mkdir()
    ok("默认开：back=front 拷贝 accept 被拒（C5）",
       B2.main(["accept", "--shots", str(d_dup), "--name", "r", "--store", str(store3)]) == 2)
    assert B2.main(["accept", "--shots", str(d_dup), "--name", "r", "--store", str(store3),
                    "--no-selfcheck"]) == 0   # 先冻结同帧基线，再让 check 默认跑自洽
    ok("默认开：check 把跨视角 fail 折算 rc=1",
       B2.main(["check", "--shots", str(d_dup), "--name", "r", "--store", str(store3)]) == 1)

    store4 = td / "store4"; store4.mkdir()
    ok("--no-selfcheck：accept 放行",
       B2.main(["accept", "--shots", str(d_dup), "--name", "r", "--store", str(store4),
                "--no-selfcheck"]) == 0)
    ok("--no-selfcheck：同帧全等 rc=0",
       B2.main(["check", "--shots", str(d_dup), "--name", "r", "--store", str(store4),
                "--no-selfcheck"]) == 0)

print("%d/%d" % (N[0] - len(FAIL), N[0]))
for f in FAIL:
    print("FAIL", f)
sys.exit(1 if FAIL else 0)
