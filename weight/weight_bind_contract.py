"""Weight layer boundaries independent of Blender and of dynamic gate verdicts."""
from collections import Counter
from math import fsum, isfinite

from tools.rig.rig_profile import WEIGHT_MAX_INFLUENCES


def audit(plan, deform, *, allowed=None, limit=WEIGHT_MAX_INFLUENCES, atol=1e-3):
    """Measure the emitted weights; do not repair or invent a missing influence."""
    zero = off_sum = over_limit = peak = invalid = 0
    illegal, outside = Counter(), Counter()
    for row in plan:
        valid = {}
        for name, value in row:
            if not isfinite(value) or value < 0:
                invalid += 1
            elif value > 0:
                if name not in deform:
                    illegal[name] += 1
                else:
                    valid[name] = valid.get(name, 0.0) + value
                    if allowed is not None and name not in allowed:
                        outside[name] += 1
        n = len(valid)
        if not n:
            zero += 1
        else:
            off_sum += abs(fsum(valid.values()) - 1.0) > atol
            over_limit += n > limit
            peak = max(peak, n)
    return {"zero": zero, "off_sum": off_sum, "over_limit": over_limit,
            "max_influences": peak, "illegal": dict(illegal),
            "outside_candidates": dict(outside), "invalid_values": invalid}


def constrain(plan, allowed, limit=WEIGHT_MAX_INFLUENCES, *, mass_cap=None):
    """A deterministic top-k + normalize for controlled backends; empty stays empty."""
    if limit < 1:
        raise ValueError("influence limit must be positive")
    if mass_cap is not None and not 0.0 <= mass_cap[1] <= 1.0:
        raise ValueError("mass cap must be between 0 and 1")
    out = []
    for row in plan:
        weights = {}
        for name, value in row:
            if name in allowed and value > 0 and isfinite(value):
                weights[name] = weights.get(name, 0.0) + value
        pick = sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
        total = fsum(v for _, v in pick)
        row = [(name, v / total) for name, v in pick]
        if row and mass_cap is not None:
            group, cap = mass_cap
            a = fsum(v for name, v in row if name in group)
            b = fsum(v for name, v in row if name not in group)
            if a > cap + 1e-12:
                if b == 0:
                    # No in-scope receiving bone. Surface an unweighted row, never invent a recipient.
                    row = []
                else:
                    row = [(name, v * (cap / a if name in group else (1 - cap) / b))
                           for name, v in row if name not in group or cap > 0]
        out.append(row)
    return out


def mesh_plan(obj):
    """Blender adapter: snapshot groups in vertex order (including non-deform groups)."""
    names = {g.index: g.name for g in obj.vertex_groups}
    return [[(names[g.group], g.weight) for g in v.groups] for v in obj.data.vertices]


def trace_part(*, vertices, requested, before_filter, after_filter, final_candidates,
               method, initial_zero, written_zero):
    """Record the actual sets; the cause is the first failing boundary, not a score."""
    if not written_zero:
        cause = "NONE"
    elif not before_filter:
        cause = "NO_INITIAL_CANDIDATES"
    elif not final_candidates and not after_filter:
        cause = "FILTER_EMPTIED"
    elif initial_zero:
        cause = "SOLVER_UNWEIGHTED"
    else:
        cause = "POSTPROCESS_LOSS"
    return {"vertices": vertices, "requested": None if requested is None else sorted(requested),
            "before_filter": sorted(before_filter), "after_filter": sorted(after_filter),
            "final_candidates": sorted(final_candidates), "method": method,
            "initial_zero": initial_zero, "written_zero": written_zero, "cause": cause}
