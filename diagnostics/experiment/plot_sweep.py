import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from rigcheck_util import read_json  # noqa: E402
import json, numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import sys, pathlib


def main():
    W = sys.argv[1] if len(sys.argv) > 1 else "."
    d=read_json(f"{W}/sweep_full.json")
    bones=d["bones"]; parts=sorted(d["static"])
    fig, axes = plt.subplots(2,1, figsize=(13.5,7.4), dpi=170)
    for ax,(ang,key,title,vmin,vmax) in zip(axes, [(45,"p999","p99.9 stretch @ spine/limb 45°",1.0,4.0),(45,"spikes_gt10mm",">10mm spikes @45°",0,120)]):
        M=np.full((len(parts), len(bones)), np.nan)
        for c in d["cells"]:
            if c["angle"]==ang: M[parts.index(c["part"]), bones.index(c["bone"])]=c[key]
        im=ax.imshow(M, cmap="RdYlGn_r" if key=="p999" else "Oranges", vmin=vmin, vmax=vmax, aspect="auto")
        ax.set_xticks(range(len(bones))); ax.set_xticklabels([b.replace("DEF-","") for b in bones], rotation=60, ha="right", fontsize=5.5)
        ax.set_yticks(range(len(parts))); ax.set_yticklabels(parts, fontsize=8)
        ax.set_title(title, fontsize=9)
        if key=="p999":
            for i in range(len(parts)):
                for j in range(len(bones)):
                    v=M[i,j]
                    if not np.isnan(v) and v>=1.4: ax.text(j,i,f"{v:.1f}", ha="center", va="center", fontsize=5)
        else:
            for i in range(len(parts)):
                for j in range(len(bones)):
                    v=M[i,j]
                    if not np.isnan(v) and v>0: ax.text(j,i,f"{int(v)}", ha="center", va="center", fontsize=5)
    plt.tight_layout(); plt.savefig(f"{W}/sweep_full_heat.png"); print("PLOT")


if __name__ == "__main__":
    main()
