"""测量前置守卫：把"量到 0"和"量不到"分开。

裙子逐帧穿深（skirt_depth_frames.py）依赖两个前提：
  1) 场景里有独立裙骨链，且 arm 抓的就是带这条链的那个 rig；
  2) 每个裙对象里能筛出候选顶点（有主导裙骨、z 在带内、权重够）。
任一前提不成立时，脚本仍会老老实实跑 60 帧、每帧打印 "DEP f 0.000 0"——
看起来是"零穿深、全帧通过"，实际是一个点都没量。本模块只做判定，不做修复。
"""


def measure_guard(chain_names, cand_counts):
    """返回 (ok, reason)。chain_names 为裙骨链骨名列表，cand_counts 为各裙对象候选顶点数。"""
    if not chain_names:
        return False, "no_skirt_chain"
    if sum(int(c) for c in cand_counts) <= 0:
        return False, "no_candidate_verts"
    return True, ""
