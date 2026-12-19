"""Area resampling for an optional diagnostic; never produces a gate verdict."""
import math

import numpy as np

STAGE1_POINTS = 2400
STAGE2_POINTS = 4800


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


def wilson(h, n, share):
    """Nominal per-stage binomial interval, scaled by the eligible area share."""
    if n==0:
        if share!=0: raise ValueError('no samples for nonempty eligible area')
        return 0.,0.
    # Nominal interval for IID area draws on the chosen geometric input only.
    z=1.959963984540054; p=h/n; t=z*z/n; center=(p+t/2)/(1+t)
    radius=z*math.sqrt(p*(1-p)/n+t/(4*n))/(1+t)
    return share*max(0,center-radius),share*min(1,center+radius)

def estimate(src,tri,occupancy,n=2400,seed=66137,*,prefilter=True):
    verts=tri.reshape(-1,3)
    p,share=draw(src,np.stack((verts.min(0),verts.max(0))),n,seed,prefilter=prefilter)
    h=int(occupancy(p,tri).sum()) if len(p) else 0
    lo,hi=wilson(h,len(p),share)
    return dict(frac=h/max(1,len(p))*share,low=lo,high=hi,share=share,h=h,n=len(p))


def interval_side(low, high, line):
    return 'above' if low>=line else 'below' if high<line else 'uncertain'

def recheck(src,target,occupancy,line):
    """A selected pair gets an unfiltered draw, then a bbox-focused draw if unresolved.

    The individual stage intervals are not a joint coverage guarantee.
    """
    try:
        first = estimate(src, target, occupancy, n=STAGE1_POINTS, prefilter=False)
    except BudgetExceeded:
        return dict(status="budget_skipped", budget_stage=1)
    side=interval_side(first['low'],first['high'],line)
    if side!='uncertain':
        return dict(status=side,first=first)
    try:
        second = estimate(src, target, occupancy, n=STAGE2_POINTS, prefilter=True)
    except BudgetExceeded:
        return dict(status="budget_skipped", budget_stage=2, first=first)
    return dict(status=interval_side(second['low'],second['high'],line),first=first,second=second)
