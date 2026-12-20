"""Geometry-only part labels for triangulated Y-up T-pose UV workflows.

Face labels are annotations only. They do not split UV islands, read UV
indices, or depend on the planner, solver, measurement CLI or Blender.
"""
from collections import defaultdict

import numpy as np

from core.topo import components


def regions(vertices, faces, adjacent):
    labels, sizes = components(len(faces), [pair for pair in adjacent if len(pair) == 2])
    labels = np.asarray(labels)
    lower = vertices.min(0)
    extent = np.ptp(vertices, axis=0)
    unit = (vertices - lower) / np.maximum(extent, 1e-12)
    centers = unit[faces].mean(1)
    parts = np.full(len(faces), 'other', dtype='<U8')
    hidden = np.zeros(len(faces), bool)
    for shell, count in enumerate(sizes):
        if count < 32:
            continue
        subset = np.flatnonzero(labels == shell)
        points = unit[faces[subset]].reshape(-1, 3)
        low, high = points.min(0), points.max(0)
        width = high[2] - low[2]
        if width > .55 and low[1] > .42 and high[1] < .93:
            arms = subset[np.abs(centers[subset, 2] - .5) > .16]
            parts[subset] = 'torso'
            parts[arms] = 'sleeve'
            if len(arms):
                hidden[arms] = centers[arms, 1] < np.percentile(centers[arms, 1], 18)
        elif width > .23 and .25 < low[1] < .6 and high[1] < .72 and high[1] - low[1] < .32:
            parts[subset] = 'skirt'
            lateral = np.abs(centers[subset, 2] - (high[2] + low[2]) / 2)
            hidden[subset] = lateral > .39 * width
    return parts, hidden


def hair_regions(vertices, faces, neighbors):
    """Identify Y-up hair shells from geometric adjacency, not from UVs."""
    labels, sizes = components(len(faces), [pair for pair in neighbors if len(pair) == 2])
    labels = np.asarray(labels)
    height = np.ptp(vertices[:, 1])
    if not height:
        raise ValueError('expected Y-up character')
    lower = vertices[:, 1].min()
    ranked = {}
    for label, size in enumerate(sizes):
        if size < 32:
            continue
        ids = np.flatnonzero(labels == label)
        points = vertices[np.unique(faces[ids])]
        span = np.ptp(points, axis=0) / height
        top = (points[:, 1].max() - lower) / height
        if top < .88:
            continue
        if top > .9 and .32 < span[1] < .8 and span[2] < .5:
            role, score = 'tail', span[1]
        elif top > .95 and .10 < span[1] < .28 and .1 < span[2] < .32 and span[0] > .08:
            role, score = 'cap', size
        else:
            continue
        if role not in ranked or score > ranked[role][0]:
            ranked[role] = (score, ids)
    if 'cap' in ranked:
        cap = vertices[np.unique(faces[ranked['cap'][1]])]
        front = np.quantile(cap[:, 0], .7)
        for label, size in enumerate(sizes):
            if size < 32:
                continue
            ids = np.flatnonzero(labels == label)
            points = vertices[np.unique(faces[ids])]
            span = np.ptp(points, axis=0) / height
            if (points[:, 0].mean() > front and points[:, 1].min() > cap[:, 1].min()
                    and .045 < span[1] < .15 and span[1] > 1.6 * max(span[0], span[2])):
                score = span[1] * np.sqrt(size)
                if 'fringe' not in ranked or score > ranked['fringe'][0]:
                    ranked['fringe'] = (score, ids)
    return {role: item[1] for role, item in ranked.items()}


def detail_regions(v, f, adjacent, parts, locked):
    """Conservative normalized bounds for Y-up T-pose accessory shells."""
    shells, sizes = components(len(f), [p for p in adjacent if len(p) == 2])
    shells = np.asarray(shells)
    unit = (v - v.min(0)) / np.maximum(np.ptp(v, axis=0), 1e-12)
    groups = defaultdict(list)
    for shell, size in enumerate(sizes):
        ids = np.flatnonzero(shells == shell)
        if locked[ids].any() or np.any(parts[ids] != 'other'):
            continue
        pts = unit[f[ids]].reshape(-1, 3)
        lo, hi = pts.min(0), pts.max(0)
        if hi[1] < .14:
            name = 'footwear'
        elif lo[1] < .15 and .4 < hi[1] < .69:
            name = 'lower_body'
        elif .73 < lo[1] and hi[1] < .82 and (hi[2] < .16 or lo[2] > .84):
            name = 'hands'
        elif .69 < lo[1] and hi[1] < .80 and lo[2] > .37 and hi[2] < .63:
            name = 'chest_detail'
        elif .38 < lo[1] and hi[1] < .65:
            name = 'skirt_detail'
        else:
            continue
        groups[name].extend(ids)
    return {key: np.asarray(ids) for key, ids in groups.items()}


def classify_parts(vertices, faces, adjacent):
    """Overlay panel, hair and accessory labels without touching geometry."""
    parts, _ = regions(vertices, faces, adjacent)
    parts = parts.astype(object)
    for name, ids in hair_regions(vertices, faces, adjacent).items():
        parts[ids] = name
    for name, ids in detail_regions(vertices, faces, adjacent, parts, parts != 'other').items():
        parts[ids] = name
    return parts
