# -*- coding: utf-8 -*-
"""weight_probe.py — 三轴权重度量的 L2：动态差分探针（转一根骨，看谁真的动）

    blender -b asset.blend --python weight_probe.py -- \
        [--chain hand,leg] [--side L,R] [--deg 20] [--thr 2] [--out r.json] [--quiet] [--strict]

为什么要有（docs/774）：仓里原有的权重判据 `misbind_audit` 是「顶点到**主导骨**线段的
**欧氏**距离 > tol」。这个判据在 T-pose 上**结构性失效**——手伸出去以后，双马尾末端、
袖口、裙片欧氏上就落在手 5–10cm 内，它判「合法」。实测丛雨：手骨转 20° 带动 **2404**
个顶点，其中真正手权重 >0.5 的只有 **168** 个（7%），一半以上主导骨是 `thigh.L`。

所以「权重脏不脏」要换成一个**看得见**的量：把某根控制骨转一个小角度，逐顶点比形变后的
顶点差。动了的集合就是「美术眼里跟着手走的东西」——它不依赖权重表，也不依赖判据假设。

读数（每个 chain × side）：
  `moved`    差分位移 > thr 的顶点数（这根骨真正在拖的量）
  `pure`     其中「该链权重和 > 0.2」的数量（该动的）
  `purity`   pure / moved —— **主判据**：这根骨动的东西里，有多少真是它的
  `seize`    moved - pure（被带着飞的布/发/腿）
  `dist_p90` moved 顶点到该链最近骨段的距离 p90（几何外溢的粗看，不进判定）

判定（只看纯度，**不看距离**——距离判据正是被 T-pose 打败的那个）：
      `NO_DRIVER` 找不到能驱出位移的控制骨（候选都缺失）
      `NO_GEOM`   骨动了但几何几乎不动 = 该链没刷到权重
      `LEAK`      purity < 该链下限（手/臂 50%、腿 30%）
      `PARTIAL`   purity < 该链合格线（手/臂 80%、腿 55%）
      `CLEAN`

腿的门限比手松一档是**有理由的**：这批资产 0 根 skirt 骨，裙片只能靠大腿带，
「腿一动带起裙摆」是必然，不是缺陷；手/臂则应该几乎只动自己。

驱动骨优先级：`{chain}_fk.{side}` → `{chain}_{side}` → `DEF-{chain}.{side}`。
**DEF 骨被 Copy Transforms 约束覆盖**，直接转它 0 位移——那不是「没权重」而是「没驱动」，
所以必须按候选逐个试到有位移为止，并如实记下最后用的是哪根（`driver` 字段）。
"""
import json
import sys
from pathlib import Path

try:                      # 纯函数要给 selftest 用
    import bpy            # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import parse_kv_argv  # noqa: E402

PROBE_REV = 1                 # 判据版本（随 --out 读数固化）
MIN_W = 1e-4                  # 计入权重的下限
PURE_W = 0.2                  # 「该链真拥有」的权重和门槛
NO_GEOM_MOVED = 20            # 位移顶点少于此数 ⇒ 该链基本没刷上

# chain → 组成该链的 DEF 骨名前缀。手链不含 forearm：小臂是上游，混进来会把「前臂带布」算成手。
CHAINS = {
    "hand": ("hand", "palm", "f_index", "f_middle", "f_ring", "f_pinky", "thumb"),
    "arm": ("upper_arm", "forearm", "hand", "palm", "f_index", "f_middle", "f_ring",
            "f_pinky", "thumb"),
    "leg": ("thigh", "shin", "foot", "toe"),
}
# 驱动骨根名不能由 chain 名直接拼：Rigify 的腿控制骨叫 `thigh_fk.L` 而不是 `leg_fk.L`。
DRIVER_ROOT = {"hand": "hand", "arm": "upper_arm", "leg": "thigh"}
REF_BONE = {"hand": "DEF-hand", "arm": "DEF-upper_arm", "leg": "DEF-thigh"}
# (CLEAN, LEAK) 纯度门限，百分比口径（与 purity 同量纲，别再传 0.8）。
EXPECT = {"hand": (80.0, 50.0), "arm": (80.0, 50.0), "leg": (55.0, 30.0)}
DEFAULT_EXPECT = (80.0, 50.0)


def chain_owns(name, chain, side):
    """顶点组/骨名是否属于该 chain 该侧（DEF-hand.L / DEF-palm.04.L / hand.L 都算）。"""
    fams = CHAINS.get(chain)
    if not fams:
        return False
    if side and not name.endswith("." + side):
        return False
    base = name[4:] if name.startswith("DEF-") else name
    return base.split(".")[0] in fams


def driver_candidates(chain, side):
    """驱动骨候选，按「控制骨优先、DEF 最后」排序。"""
    root = DRIVER_ROOT.get(chain, chain)
    ref = REF_BONE.get(chain, "DEF-" + chain)
    suf = f".{side}" if side else ""
    return [f"{root}_fk{suf}", f"{root}{suf}", f"{ref}{suf}"]


def resolve_driver(names, chain, side):
    """从现有骨名里挑第一个存在的候选；都不存在返回 None。"""
    have = set(names)
    for c in driver_candidates(chain, side):
        if c in have:
            return c
    return None


def chain_verdict(moved, pure, driver=None, chain="hand"):
    """五档判定，只看纯度。moved/pure 是计数，比例在这里算，避免调用侧两套写法。"""
    if driver is None:
        return "NO_DRIVER"
    if moved < NO_GEOM_MOVED:
        return "NO_GEOM"
    clean_p, leak_p = EXPECT.get(chain, DEFAULT_EXPECT)
    purity = 100.0 * pure / moved
    if purity < leak_p:
        return "LEAK"
    if purity < clean_p:
        return "PARTIAL"
    return "CLEAN"


def _fmt_row(r):
    return (f"CHAIN {r['chain']}.{r['side'] or '-'} driver={r['driver'] or '-'} "
            f"moved={r['moved']} pure={r['pure']} ({r['purity']}%) "
            f"seize={r['seize']} far={r.get('far', 0)} d90={r['dist_p90_mm']}mm "
            f"disp90={r['dyn_p90_mm']}mm L={r['bone_len_mm']}mm → {r['verdict']}")


def collect(arm, meshes, pairs, deg, thr, shots=None):
    """对每个 (chain, side) 转一次控制骨，返回读数行。

    R44-F2（2026-12-06）：从「只量最大的那个网格」改成**全部挂该骨架的网格拼起来量**。
    拆分件资产（小春 58 件）里手/脚各自是独立网格，旧版只量 body，转手骨 moved=0 被判 NO_DRIVER——
    实际是「手上根本没有被量的顶点」。
    """
    from math import radians

    mesh_list = list(meshes)

    def verts():
        dg = bpy.context.evaluated_depsgraph_get()
        out = []
        for ob in mesh_list:
            ev = ob.evaluated_get(dg)
            me = ev.to_mesh()
            a = np.empty(len(me.vertices) * 3)
            me.vertices.foreach_get("co", a)
            M = np.array(ob.matrix_world)
            a = a.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]
            out.append(a)
            ev.to_mesh_clear()
        return np.concatenate(out) if out else np.zeros((0, 3))

    # 逐网格：顶点主导骨名 + 各链权重和 + 该网格在总数组里的切片
    dom_parts, own = [], {}
    slices = []
    off = 0
    for ob in mesh_list:
        names = [g.name for g in ob.vertex_groups]
        n = len(ob.data.vertices)
        dom = np.array(["NONE"] * n, dtype=object)
        for v in ob.data.vertices:
            best, bw = -1, 0.0
            for g in v.groups:
                if g.weight > bw:
                    best, bw = g.group, g.weight
            if best >= 0:
                dom[v.index] = names[best]
        dom_parts.append(dom)
        for ch, sd in pairs:
            w = np.zeros(n)
            for v in ob.data.vertices:
                for g in v.groups:
                    if 0 <= g.group < len(names) and chain_owns(names[g.group], ch, sd):
                        w[v.index] += g.weight
            own.setdefault((ch, sd), []).append(w)
        slices.append((ob.name, off, off + n))
        off += n
    dom = np.concatenate(dom_parts) if dom_parts else np.array([], dtype=object)
    own = {k: np.concatenate(v) for k, v in own.items()}

    def settled():
        """取「已经稳定」的坐标：IK_FK 这类性质驱动要重求值才生效。

        2026-12-06 丛雨件实测：main 一次性把 IK_FK 全置 1 后不更新，base 抓到的是
        IK 姿态；随后转一次手控制骨，depsgraph 才真正切到 FK——整条腿翻了 220mm，
        全被算进「手」的位移（top_dom 排第一的是 DEF-thigh.L，判词 LEAK）。
        这和 docs/1022 §六「控制层要两次求值」是同一类坑。
        """
        cur = verts()
        for _ in range(4):
            bpy.context.view_layer.update()
            nxt = verts()
            if np.abs(nxt - cur).max() < 0.01:      # 0.01mm 以内就当稳了
                return nxt
            cur = nxt
        return cur

    base = settled()
    rows = []
    for ch, sd in pairs:
        driver = resolve_driver([b.name for b in arm.data.bones], ch, sd)
        used, disp = None, np.zeros(len(base))
        if driver:
            for cand in [driver] + [c for c in driver_candidates(ch, sd) if c != driver]:
                pb = arm.pose.bones.get(cand)
                if pb is None:
                    continue
                # 先切欧拉再赋角：Rigify 控制骨默认 QUATERNION，直接写 rotation_euler 不生效，
                # 复位同样不生效——下一条链就会把上一条链的姿态算进位移（丛雨件实测：
                # 转过腿再量手，moved 里混进 1747 个 DEF-thigh.L 顶点，判成 LEAK）。
                pb.rotation_mode = "XYZ"
                pb.rotation_euler = (radians(deg), 0.0, 0.0)
                bpy.context.view_layer.update()
                cur = settled()
                pb.rotation_euler = (0.0, 0.0, 0.0)
                bpy.context.view_layer.update()
                d = np.linalg.norm(cur - base, axis=1) * 1000.0
                if (d > thr).sum() >= 1:
                    used, disp = cand, d
                    break
        if used is None:
            rows.append(dict(chain=ch, side=sd, driver=None, moved=0, pure=0, purity=0.0,
                             seize=0, dist_p50_mm=0.0, dist_p90_mm=0.0, bone_len_mm=0.0,
                             dyn_p50_mm=0.0, dyn_p90_mm=0.0, top_dom=[],
                             verdict="NO_GEOM" if driver else "NO_DRIVER",
                             tried=driver_candidates(ch, sd)))
            continue
        mask = disp > thr
        # 先算骨长：下面判断「远距串动」要用它当尺度
        ref = f"{REF_BONE.get(ch, 'DEF-' + ch)}.{sd}" if sd else REF_BONE.get(ch, "DEF-" + ch)
        blen = 0.0
        rb = arm.data.bones.get(ref)
        if rb is not None:
            blen = float((np.array(rb.tail_local) - np.array(rb.head_local)).__abs__().sum()) * 0 + \
                float(np.linalg.norm(np.array(rb.tail_local) - np.array(rb.head_local))) * 1000.0
        # 距离一律在**静息网格**上量：base 是求值后的（可能带存量姿态的）坐标，
        # 拿它跟骨头的 rest 位置比，会把整具身体判成「离腿很远」——丛雨件实测：脚面顶点
        # 静息距 DEF-foot.L 19.5mm，带姿态后 71mm，于是 2446 个点被误染成「远距串动」。
        # 骨坐标是骨架局部，也一并转到世界。
        M = np.array(arm.matrix_world)
        rest = np.concatenate([
            np.array([v.co[:] for v in ob.data.vertices]) @ np.array(ob.matrix_world)[:3, :3].T
            + np.array(ob.matrix_world)[:3, 3] for ob in mesh_list])
        segs = [np.array(b.head_local) @ M[:3, :3].T + M[:3, 3]
                for b in arm.data.bones if chain_owns(b.name, ch, sd)]
        tails = [np.array(b.tail_local) @ M[:3, :3].T + M[:3, 3]
                 for b in arm.data.bones if chain_owns(b.name, ch, sd)]
        dist = np.full(len(base), 9.9)
        for h, t in zip(segs, tails):
            dd = t - h
            L2 = float(dd @ dd) or 1e-9
            u = np.clip(((rest - h) @ dd) / L2, 0.0, 1.0)
            dist = np.minimum(dist, np.linalg.norm(rest - h - u[:, None] * dd, axis=1))
        dist *= 1000.0
        # 「远距串动」：动了的顶点离本链所有骨都远（>0.9 骨长，且至少 80mm）。
        # 丛雨件实测：转 hand_fk.L 25°，224mm 外 335 个 DEF-thigh.L 顶点跟着动 >20mm——
        # 旧版把这堆算进 hand 的 moved，纯度被稀释成 22.5% 判 LEAK，还看不出「是髋在动」。
        near = dist <= max(80.0, 0.9 * blen)
        far = mask & ~near
        moved = int((mask & near).sum())
        far_n = int(far.sum())
        pure = int((mask & near & (own[(ch, sd)] > PURE_W)).sum())
        comp = {}
        for n in dom[mask & near]:
            comp[n] = comp.get(n, 0) + 1
        if shots is not None:
            shots.append({"chain": ch, "side": sd, "driver": used, "disp": disp,
                          "mask": mask & near, "own": own[(ch, sd)], "slices": slices, "far": far})
        rows.append(dict(
            chain=ch, side=sd, driver=used, moved=moved, pure=pure,
            purity=round(100.0 * pure / max(1, moved), 1), seize=moved - pure, far=far_n,
            dist_p50_mm=round(float(np.median(dist[mask & near])) if moved else 0.0, 1),
            dist_p90_mm=round(float(np.percentile(dist[mask & near], 90)) if moved else 0.0, 1),
            bone_len_mm=round(blen, 1),
            dyn_p50_mm=round(float(np.median(disp[mask & near])) if moved else 0.0, 1),
            dyn_p90_mm=round(float(np.percentile(disp[mask & near], 90)) if moved else 0.0, 1),
            top_dom=sorted(comp.items(), key=lambda kv: -kv[1])[:5],
            verdict=chain_verdict(moved, pure, used, ch),
            tried=driver_candidates(ch, sd)))
    return rows


def render_tint(arm, meshes, shot, outdir, tag, res=760):
    """把「真该动 / 被别处带走 / 没动」直接染在网格上（顶点色），正交出前+侧两张。

    红 = 动且本链权重 > PURE_W（该动的）；蓝 = 动但本链几乎没权重（漏出去的）；灰 = 没动。
    这是 weight_probe 数字的图版：数字说「动了 2404 个点，只有 168 个是纯净的」，图直接指出是哪些。
    """
    import os

    from mathutils import Vector

    from mesh_tint import tint_by_vertex, use_vertex_color
    from riglib import depsgraph_bbox, mesh_children, setup_ortho_camera
    import facing as facing_mod

    mask, own = shot["mask"], shot["own"]
    far = shot.get("far")
    colors = {}
    for name, a, b in shot.get("slices", []):
        cols = np.tile(np.array([0.62, 0.62, 0.65], np.float32), (b - a, 1))
        m, o = mask[a:b], own[a:b]
        cols[m & (o > PURE_W)] = (0.95, 0.15, 0.12)
        cols[m & (o <= PURE_W)] = (0.10, 0.45, 1.00)
        # 橙曾经用来标「远距串动」，但对裙子这类本来就该跟腿走的部件是误判（丛雨件整条裙摆
        # 都在 125mm 外），所以只留读数 far=，不再染色也不参与判词。
        colors[name] = cols
    tint_by_vertex(list(meshes), colors)

    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    dg = bpy.context.evaluated_depsgraph_get()
    lo, hi = depsgraph_bbox(mesh_children(arm), dg)
    center = (lo + hi) / 2
    scale = max(float(hi[2] - lo[2]), float(hi[0] - lo[0]), float(hi[1] - lo[1])) * 1.08
    cam = setup_ortho_camera(scene, center, scale, res=res)
    use_vertex_color(scene)

    front = np.array([0.0, -1.0, 0.0])
    try:
        info = facing_mod.detect_facing(arm)
        if info.get("ok"):
            f = info["facing_vec"]
            front = np.array([float(f[0]), float(f[1]), 0.0])
            front /= np.linalg.norm(front)
    except Exception as e:              # facing 只是取景朝向，失败就用 -Y，但别静默
        print(f"· facing 探测不可用，退回 -Y 正面：{type(e).__name__}: {e}")
    side = np.array([-front[1], front[0], 0.0])
    os.makedirs(outdir, exist_ok=True)
    outs = []
    for name, d in (("front", front), ("side", side)):
        cam.location = Vector(center) + Vector(d) * (scale * 4.0)
        cam.rotation_euler = (Vector(center) - cam.location).to_track_quat("-Z", "Y").to_euler()
        bpy.context.view_layer.update()
        path = os.path.join(outdir, f"{tag}_{name}.png")
        scene.render.filepath = path
        bpy.ops.render.render(write_still=True)
        outs.append(path)
    print(f"TINT {tag}: 红={int((mask & (own > PURE_W)).sum())} 蓝={int((mask & (own <= PURE_W)).sum())}"
          f" far={0 if far is None else int(far.sum())}（未染色）→ {outs[0]}")
    return outs


def main(argv=None):
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    deg = float(o.get("deg", 20.0))
    thr = float(o.get("thr", 2.0))
    chains = [c for c in str(o.get("chain", "hand,leg")).split(",") if c]
    sides = [s for s in str(o.get("side", "L,R")).split(",") if s]
    quiet = "quiet" in o

    from riglib import mesh_children, pick_armature

    arm = pick_armature()
    ad = arm.animation_data
    if ad:                                  # 动作会盖住探针姿态，先摘干净
        for t in ad.nla_tracks:
            t.mute = True
        ad.action = None
    for pb in arm.pose.bones:
        pb.rotation_mode = "XYZ"
        if "IK_FK" in pb:
            pb["IK_FK"] = 1.0
    # 存量姿态要清掉：丛雨件里 29 根 DEF 骨存着动画的姿态（手抬到脸前、腿抬起来），
    # 不清就从「那个姿势」出发量 25° 位移——图和数字都不是静息态（实测 tint 出图整尊歪着）。
    from mathutils import Matrix
    for pb in arm.pose.bones:          # 连欧拉/位置一起抹平：切了 XYZ 之后 clear_pose 清四元数不管用
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    bpy.context.view_layer.update()        # 驱动器要第二遍：见 collect.settled() 注释
    meshes = mesh_children(arm)

    pairs = list(dict.fromkeys((ch, s) for ch in chains for s in sides))
    tintdir = o.get("tintdir")
    shots = [] if tintdir else None
    rows = collect(arm, meshes, pairs, deg, thr, shots=shots)
    doc = {"tool_rev": PROBE_REV, "meshes": [m.name for m in meshes], "pure_w": PURE_W,
           "deg": deg, "thr_mm": thr, "expect": {k: list(v) for k, v in EXPECT.items()},
           "chains": rows}
    if not quiet:
        for r in rows:
            print(_fmt_row(r))
            if r["top_dom"]:
                print("  moved_dom: " + ", ".join(f"{n}:{c}" for n, c in r["top_dom"]))
    bad = [r for r in rows if r["verdict"] in ("LEAK", "NO_GEOM", "NO_DRIVER")]
    print(f"PROBE {'FAIL' if bad else 'OK'} {len(bad)}/{len(rows)}")
    if tintdir:
        from math import radians
        for sh in shots:
            if not sh["driver"]:
                continue
            pb = arm.pose.bones.get(sh["driver"])
            if pb is None:
                continue
            pb.rotation_mode = "XYZ"
            pb.rotation_euler = (radians(deg), 0.0, 0.0)
            bpy.context.view_layer.update()
            render_tint(arm, meshes, sh, tintdir, f"{sh['chain']}{sh['side']}")
            pb.rotation_euler = (0.0, 0.0, 0.0)
            bpy.context.view_layer.update()
    if o.get("out"):
        p = Path(o["out"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"json → {p}")
    if "strict" in o and bad:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
