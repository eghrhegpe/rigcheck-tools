"""Area resampling for an optional diagnostic; never produces a gate verdict."""
import math
from statistics import NormalDist

import numpy as np

STAGE1_POINTS = 2400
STAGE2_POINTS = 4800
SEED = 66137
# Stage two must be an independent stream: reusing SEED would correlate the
# second estimate with the first and inflate wrong decisive calls after the
# stage-one interval happened to land near the line.
STAGE2_SEED = SEED + 104729
# Familywise 95% over the at-most-two decision stages: each stage is tested at
# STAGE_ALPHA = ALPHA/2 (two-sided 97.5% Wilson). By the union bound, even
# though stage two only runs after an uncertain stage one, the probability of
# any wrong decisive call is <= ALPHA. No independence is needed.
ALPHA = 0.05
STAGE_ALPHA = ALPHA / 2
INTERVAL_POLICY = (
    "per-stage two-sided Wilson at alpha/2; familywise 95% over two stages "
    "by union bound (stage-2 interval conditional coverage is not claimed)"
)


class BudgetExceeded(Exception):
    """The winding stage would exceed the remaining point×triangle budget."""


def draw(triangles, box, n, seed, *, prefilter=True):
    """Uniform point in true triangle area, optionally conditioning on safe bbox overlap."""
    if prefilter:
        lo,hi=box
        # Covers S3's scale-relative occupancy tie-break in each axis.
        pad=float(np.linalg.norm(hi-lo))*1e-6
        possible=((triangles.min(1)<=hi+pad)&(triangles.max(1)>=lo-pad)).all(1)
    else:
        possible=np.ones(len(triangles),dtype=bool)
    # Canonicalize before summing so source order and face winding do not change replay.
    vert=np.lexsort((triangles[:,:,2],triangles[:,:,1],triangles[:,:,0]),axis=1)
    tri=np.take_along_axis(triangles,vert[:,:,None],axis=1)
    order=np.lexsort(tri.reshape(-1,9).T[::-1])
    tri=tri[order]; possible=possible[order]
    area=.5*np.linalg.norm(np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=1)
    positive=possible&(area>0)
    if not positive.any():
        return np.empty((0,3)),0.
    good=area[positive]; subtotal=float(good.sum())
    share=subtotal/float(area.sum())
    rng=np.random.default_rng(seed)
    chosen=tri[positive][rng.choice(len(good),size=n,p=good/subtotal)]
    u=np.sqrt(rng.random(n)); b=rng.random(n)
    p=(1-u)[:,None]*chosen[:,0]+(u*(1-b))[:,None]*chosen[:,1]+(u*b)[:,None]*chosen[:,2]
    return p,share


def wilson(h, n, share, alpha=ALPHA):
    """Two-sided Wilson interval, scaled by the eligible area share."""
    if not 0. < alpha < 1.:
        raise ValueError('alpha must be in (0, 1)')
    if n==0:
        if share!=0: raise ValueError('no samples for nonempty eligible area')
        return 0.,0.
    # Nominal interval for IID area draws on the chosen geometric input only.
    z=NormalDist().inv_cdf(1. - alpha/2.); p=h/n; t=z*z/n; center=(p+t/2)/(1+t)
    radius=z*math.sqrt(p*(1-p)/n+t/(4*n))/(1+t)
    return share*max(0,center-radius),share*min(1,center+radius)

def estimate(src,tri,occupancy,n=2400,seed=SEED,*,prefilter=True,alpha=ALPHA):
    verts=tri.reshape(-1,3)
    p,share=draw(src,np.stack((verts.min(0),verts.max(0))),n,seed,prefilter=prefilter)
    h=int(occupancy(p,tri).sum()) if len(p) else 0
    lo,hi=wilson(h,len(p),share,alpha=alpha)
    return dict(frac=h/max(1,len(p))*share,low=lo,high=hi,share=share,h=h,n=len(p),alpha=alpha)


def interval_side(low, high, line):
    return 'above' if low>=line else 'below' if high<line else 'uncertain'

def recheck(src,target,occupancy,line):
    """A selected pair gets an unfiltered draw, then a bbox-focused draw if unresolved.

    Each stage uses STAGE_ALPHA so wrong decisive calls are bounded at ALPHA
    across both stages (union bound). The second stage's interval is only
    valid marginally; it is not advertised as a conditional-coverage interval.
    """
    interval = dict(alpha=ALPHA, stage_alpha=STAGE_ALPHA, policy=INTERVAL_POLICY)
    try:
        first = estimate(src, target, occupancy, n=STAGE1_POINTS, seed=SEED, prefilter=False,
                         alpha=STAGE_ALPHA)
    except BudgetExceeded:
        return dict(status="budget_skipped", budget_stage=1, interval=interval)
    side=interval_side(first['low'],first['high'],line)
    if side!='uncertain':
        return dict(status=side,first=first,interval=interval)
    try:
        second = estimate(src, target, occupancy, n=STAGE2_POINTS, seed=STAGE2_SEED,
                          prefilter=True, alpha=STAGE_ALPHA)
    except BudgetExceeded:
        return dict(status="budget_skipped", budget_stage=2, first=first, interval=interval)
    return dict(status=interval_side(second['low'],second['high'],line),
                first=first,second=second,interval=interval)
