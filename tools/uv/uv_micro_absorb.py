# -*- coding: utf-8 -*-
"""uv_micro_absorb.py — 收益驱动的微岛吸收驱动（复用 uv_merge_engine.evaluate_pair）。

规则：
  - 只处理 faces <= max_faces 的微 chart；默认保护表情卡/眼高光/透明片/特殊材质；
  - 只在共享一条 3D 拓扑边（统一焊接视图）且材质一致的邻 chart 中找候选，优先大邻岛；
  - 每次合并都走 uv_merge_engine 的局部重展 + 畸变/单射/跨岛重叠门，失败自动保留原状。
"""
from __future__ import annotations
import argparse
import collections
import json
import os as _os
import re
import sys as _sys
import numpy as np

_R = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _R); _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402
from tools.uv import uv_merge_engine as ME  # noqa: E402
from core import uv_weld_view as WV  # noqa: E402
from core import uv_injectivity as inj  # noqa: E402

PROTECT_RE = re.compile(r"(expression|emotion|eye|highlight|brow|lash|mouth|tooth|tear|blush|"
                        r"alpha|transparent|glass|veil|card|toon|sph|memo)", re.I)


def _chart_protected(faces, material_of_face):
    if material_of_face is None:
        return False
    for fi in faces:
        if 0 <= int(fi) < len(material_of_face):
            m = material_of_face[int(fi)]
            if m and PROTECT_RE.search(str(m)):
                return True
    return False


def _chart_materials(faces, material_of_face):
    if material_of_face is None:
        return None
    return {str(material_of_face[int(fi)]) for fi in faces if 0 <= int(fi) < len(material_of_face)}


def _adjacent_chart_ids(F, remap, groups):
    """共享焊接后三维边的 chart 邻接表。"""
    owner = {}
    adj = collections.defaultdict(set)
    for ci, faces in enumerate(groups):
        for fi in faces:
            fv = [int(remap[int(v)]) for v in F[int(fi)]]
            for k in range(len(fv)):
                a, b = fv[k], fv[(k + 1) % len(fv)]
                key = (a, b) if a < b else (b, a)
                other = owner.get(key)
                if other is None:
                    owner[key] = ci
                elif other != ci:
                    adj[ci].add(other); adj[other].add(ci)
    return adj


_AbsorbOpts = collections.namedtuple(
    '_AbsorbOpts', 'material_of_face max_faces max_merges thresholds')
_AbsorbInit = collections.namedtuple('_AbsorbInit', 'Vw Fw F VT FT groups cfg')


def _absorb_options(opts):
    defaults = dict(material_of_face=None, max_faces=2, max_merges=None, thresholds=None)
    unknown = sorted(set(opts) - set(defaults))
    if unknown:
        raise TypeError('absorb_micro_charts() got unexpected keyword(s): %s' % ', '.join(unknown))
    defaults.update(opts)
    return _AbsorbOpts(**defaults)


def _initial_funnel(groups, adj0, cfg):
    """初始拓扑上的漏斗第 1~3 级分类（固定分母 = 初始微岛 chart 数）。"""
    micro_initial = [ci for ci, g in enumerate(groups) if len(g) <= int(cfg.max_faces)]
    funnel = dict(population="initial_micro_charts", micro_charts_total=len(micro_initial),
                  with_geometric_adjacency=0, with_larger_neighbor=0, semantic_allowed=0,
                  semantic_blocked=0, evaluated_pairs=0, stitch_candidates=0,
                  stitch_failed=0, gate_failed=0, absorbed=0)
    for ci in micro_initial:
        nbr0 = [nj for nj in adj0.get(ci, ()) if nj != ci]
        if nbr0:
            funnel['with_geometric_adjacency'] += 1
        larger0 = [nj for nj in nbr0 if len(groups[nj]) > len(groups[ci])]
        if larger0:
            funnel['with_larger_neighbor'] += 1
        else:
            funnel['semantic_blocked'] += 1
            continue
        g0 = groups[ci]
        if _chart_protected(g0, cfg.material_of_face):
            funnel['semantic_blocked'] += 1
            continue
        mset0 = _chart_materials(g0, cfg.material_of_face)
        ok_sem = False
        for nj in larger0:
            nk0 = groups[nj]
            if mset0 is not None:
                m2 = _chart_materials(nk0, cfg.material_of_face)
                if m2 is not None and m2 != mset0:
                    continue
            if _chart_protected(nk0, cfg.material_of_face):
                continue
            ok_sem = True
            break
        if ok_sem:
            funnel['semantic_allowed'] += 1
        else:
            funnel['semantic_blocked'] += 1
    return micro_initial, funnel


class _AbsorbState:
    """一次微岛吸收运行的可变状态；单轮合并成功即重启拓扑轮次。"""

    def __init__(self, init):
        self.Vw = init.Vw; self.Fw = init.Fw; self.F = init.F
        self.VT = init.VT; self.FT = init.FT; self.groups = init.groups
        self.cfg = init.cfg
        self.before = len(self.groups)
        self.accepted = []
        self.skipped_protected = 0; self.skipped_material = 0
        self.rejects = collections.Counter()
        self.stitch_causes = collections.Counter()
        self.gate_causes = collections.Counter()
        self.attempts_seen = collections.Counter()
        adj0 = _adjacent_chart_ids(self.Fw, np.arange(len(self.Vw)), self.groups)
        _micro_initial, self.funnel = _initial_funnel(self.groups, adj0, self.cfg)
        self.tried_keys = set(); self.tried_pairs = set()
        self.th = dict(ME.DEFAULT_THRESHOLDS)
        if self.cfg.thresholds:
            self.th.update(self.cfg.thresholds)

    def _find_by_key(self, key):
        for ki, gg in enumerate(self.groups):
            if tuple(sorted(int(x) for x in gg)) == key:
                return ki
        return None

    def _larger_keys(self, ci, groups, keys, adj):
        nbr_keys = []
        for nj in adj.get(ci, ()):
            if nj >= len(groups) or nj == ci or len(groups[nj]) <= len(groups[ci]):
                continue
            nbr_keys.append(keys[nj])
        return nbr_keys

    def _candidate_keys(self, key, g, nbr_keys):
        material = self.cfg.material_of_face
        mset = _chart_materials(g, material)
        cands = []
        for nk in nbr_keys:
            if nk == key or len(nk) <= len(g):
                continue
            if mset is not None:
                m2 = _chart_materials(nk, material)
                if m2 is not None and m2 != mset:
                    self.skipped_material += 1
                    continue
            if _chart_protected(nk, material):
                self.skipped_protected += 1
                continue
            cands.append(nk)
        return sorted(set(cands), key=lambda nk: (-len(nk), nk))[:4]

    def _register_reject(self, res):
        if res.get("reason") == "stitch_failed":
            self.funnel['stitch_failed'] += 1
            causes = (res.get("stitch_failure") or {}).get("causes") or res.get("candidate_reasons") or {}
            for k, n in causes.items():
                self.stitch_causes[k] += n
            self.rejects['stitch_failed'] += 1
        else:
            self.funnel['gate_failed'] += 1
            reasons = res.get("candidate_reasons") or res.get("reasons") or {}
            for k, n in reasons.items():
                self.gate_causes[k] += n; self.rejects[k] += n
            if not reasons:
                self.rejects[res.get("reason", "unknown")] += 1
        for att in res.get("attempts") or []:
            if att.get("reason"):
                self.attempts_seen[att["reason"]] += 1

    def _accept_pair(self, key, nk, g, res):
        cand = res["cand"]; union = res["union"]
        self.VT = np.asarray(cand["VT"], float)
        self.FT = np.array([list(r) for r in cand["FT"]], dtype=object)
        ga = self._find_by_key(key); gb = self._find_by_key(nk)
        keep = [gg for i, gg in enumerate(self.groups) if i not in (ga, gb)]
        self.groups = keep + [union]
        self.accepted.append(dict(
            target_faces=len(g), neighbor_faces=len(nk),
            union_faces=len(union), ratio=round(float(cand["sim"]["scale"]), 5),
            dist_p95_before=res["before"].get("dist_p95"),
            dist_p95_after=res["after"].get("dist_p95"),
            same_direction_edges=cand.get("same_direction_edges", 0)))
        self.funnel['absorbed'] += 1
        self.tried_keys.add(key); self.tried_keys.add(nk)

    def _try_candidates(self, key, g, cands):
        for nk in cands:
            pk = (key, nk)
            if pk in self.tried_pairs:
                continue
            self.tried_pairs.add(pk)
            ga = self._find_by_key(key); gb = self._find_by_key(nk)
            if ga is None or gb is None or ga == gb:
                continue
            self.funnel['evaluated_pairs'] += 1
            res = ME.evaluate_pair(
                self.Vw, self.VT, self.Fw, self.FT, self.groups[ga], self.groups[gb],
                groups=self.groups, pair_indices=(ga, gb), thresholds=self.th,
                check_cross_overlap=True)
            if not res.get("ok"):
                self._register_reject(res)
                continue
            self.funnel['stitch_candidates'] += 1
            self._accept_pair(key, nk, g, res)
            return True
        return False

    def run(self):
        while True:
            if self.cfg.max_merges is not None and len(self.accepted) >= int(self.cfg.max_merges):
                break
            adj = _adjacent_chart_ids(self.Fw, np.arange(len(self.Vw)), self.groups)
            keys = [tuple(sorted(int(x) for x in g)) for g in self.groups]
            micro = [ci for ci, g in enumerate(self.groups) if len(g) <= int(self.cfg.max_faces)]
            micro.sort(key=lambda ci: (len(self.groups[ci]), -sum(len(self.F[fi]) for fi in self.groups[ci]), ci))
            progressed = False
            for ci in micro:
                key = keys[ci]
                if key in self.tried_keys:
                    continue
                g = self.groups[ci]
                nbr_keys = self._larger_keys(ci, self.groups, keys, adj)
                if not nbr_keys:
                    self.tried_keys.add(key)
                    continue
                if _chart_protected(g, self.cfg.material_of_face):
                    self.skipped_protected += 1
                    self.tried_keys.add(key)
                    continue
                cands = self._candidate_keys(key, g, nbr_keys)
                if not cands:
                    self.tried_keys.add(key)
                    continue
                if self._try_candidates(key, g, cands):
                    progressed = True
                    break
                self.tried_keys.add(key)
            if not progressed:
                break
        self.funnel['stitch_candidates'] = len(self.accepted) + self.funnel['gate_failed']
        return self._build_log()

    def _build_log(self):
        return dict(before_charts=self.before, after_charts=len(self.groups),
                    absorbed=len(self.accepted), skipped_protected=self.skipped_protected,
                    skipped_material=self.skipped_material, rejects=dict(self.rejects),
                    accepted=self.accepted[:50], funnel=self.funnel,
                    stitch_causes=dict(self.stitch_causes), gate_causes=dict(self.gate_causes),
                    attempt_reasons=dict(self.attempts_seen),
                    note="微岛按面数收益吸收；保护表情/高光/透明/特殊材质；每次合并过精确合法性+跨岛重叠门；"
                         "失败阶段与 stitch_pair 退出路径见 funnel/stitch_causes/gate_causes。")


def absorb_micro_charts(V, VT, F, FT, groups=None, **opts):
    """返回 (VT_new, FT_new, groups_new, log)。失败按阶段结构化记账，见 log.funnel。"""
    cfg = _absorb_options(opts)
    V = np.asarray(V, float); VT = np.asarray(VT, float).copy()
    FT = np.array([list(r) for r in FT], dtype=object)
    if groups is None:
        groups = inj.chart_groups_from_corners(F, [list(r) for r in FT], list(range(len(F))))
    groups = [sorted(int(fi) for fi in g) for g in groups]
    view = WV.weld_topology_view(V, VT, F, FT, vertex_digits=4, uv_digits=4)
    remap = view["remap_vertex"]
    # 合并引擎在焊接后的顶点索引空间里找共享 3D 边（只影响邻接判断，不改输出坐标/UV）
    Vw = view["Vw"]
    Fw = np.array([[int(remap[int(v)]) for v in F[fi]] for fi in range(len(F))], dtype=object)
    state = _AbsorbState(_AbsorbInit(Vw, Fw, F, VT, FT, groups, cfg))
    log = state.run()
    return state.VT, state.FT, state.groups, log


def main(argv=None):
    ap = argparse.ArgumentParser(description="收益驱动微岛吸收（复用 merge_engine）")
    ap.add_argument("obj"); ap.add_argument("--out", default=""); ap.add_argument("--json", default="")
    ap.add_argument("--max-faces", type=int, default=2); ap.add_argument("--max-merges", type=int, default=None)
    a = ap.parse_args(argv)
    from core.cli import require_input_file
    if not require_input_file(a.obj, "输入 OBJ"):
        return 2
    from core import uv_semantic_core as core, uv_legalize as LG
    V, VT, F, FT = core.load_obj(a.obj)
    VT2, FT2, groups, log = absorb_micro_charts(V, VT, F, FT, max_faces=a.max_faces, max_merges=a.max_merges)
    if a.out:
        LG.write_uv_obj_preserving(a.obj, a.out, V, VT2, F, FT2, V, F)
    if a.json:
        write_json(a.json, log)
    print("MICROABS %s charts %d->%d absorbed=%d skip_protected=%d rejects=%s" % (
        _os.path.basename(a.obj), log["before_charts"], log["after_charts"], log["absorbed"],
        log["skipped_protected"], log["rejects"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
