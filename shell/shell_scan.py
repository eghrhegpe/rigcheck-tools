import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, bmesh, json, numpy as np
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
me = ob.data
N = len(me.vertices)
bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
comp = [-1] * N
for i in range(N):
    if comp[i] >= 0: continue
    st = [i]; comp[i] = i
    while st:
        v = st.pop()
        for e in bm.verts[v].link_edges:
            w = e.other_vert(bm.verts[v]).index
            if comp[w] < 0: comp[w] = i; st.append(w)
bm.free()
sizes = np.array([(comp == c).sum() for c in np.unique(comp)])
legs = np.array([v.co[2] for v in me.vertices]) * 1000
print("SHELLJSON " + json.dumps({
    "file": bpy.data.filepath.split("/")[-1], "verts": N,
    "shells": int(len(sizes)),
    "max_share": round(float(sizes.max() / N) * 100, 1),
    "median": int(np.median(sizes)),
    "under300": round(float(sizes[sizes < 300].sum() / N) * 100, 1),
}))
