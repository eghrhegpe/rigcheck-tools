// finding_highlight 单测：索引安全、拒涂条件、追溯文案口径。node 直跑，无 three / 无 DOM。
import { buildHighlightPoints, buildHighlightFaces, facesFromEvidence, facesFromWhere, hasFaceLoc,
  g1EvidenceFinding, g1StageFaceOrder, resolveG1Stage, traceHtml, hlStyle } from './finding_highlight.js';

let pass = 0, fail = 0;
const ok = (cond, label, extra = '') => {
  if (cond) { pass++; console.log(`  ok ${label}`); }
  else { fail++; console.error(`  FAIL ${label}${extra ? `\n    ${extra}` : ''}`); }
};

// 4 个顶点的方片；取 2 个做高亮
const pos = new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0]);

{
  const r = buildHighlightPoints(pos, 4, [1, 3], undefined);
  ok(r.ok && r.count === 2, '合法索引 → 2 个点');
  ok(r.points.length === 6, '点云 6 个 float');
  ok(r.points[0] === 1 && r.points[1] === 0 && r.points[2] === 0, '第 1 个点坐标 = 顶点 1');
  ok(r.points[3] === 1 && r.points[5] === 0, '第 2 个点坐标 = 顶点 3');
}

{
  const r = buildHighlightPoints(new Float32Array(0), 0, [0], undefined);
  ok(!r.ok && r.reason.includes('几何未加载'), '空几何拒绝');
}

{
  const r = buildHighlightPoints(pos, 4, [0], false);
  ok(!r.ok && r.reason.includes('REJECT'), '映射判 REJECT → 禁用高亮');
}

{
  const r = buildHighlightPoints(pos, 4, [4], undefined);
  ok(!r.ok && r.reason.includes('越界'), '越界索引拒绝');
  const r2 = buildHighlightPoints(pos, 4, [1.5], undefined);
  ok(!r2.ok && r2.reason.includes('越界'), '非整数索引拒绝');
  const r3 = buildHighlightPoints(pos, 5, [0], undefined);
  ok(!r3.ok && r3.reason.includes('不一致'), 'n_verts 与几何不一致拒绝');
}

{
  const r = buildHighlightPoints(pos, 4, [], undefined);
  ok(!r.ok && r.reason.includes('没有 where.verts'), '空 where 拒绝');
}

{
  ok(hlStyle('WEIGHT_SUM').hex === 0xffa63f, '已知码取配色');
  ok(hlStyle('SOME_NEW').hex === 0x59c3ff, '未知码回落默认色');
}

{
  const h = traceHtml({ code: 'WEIGHT_SUM', msg: '32 行权重和偏离 1.0', where: { rows: [1, 2], count: 32 } },
                      { mappingSafe: undefined });
  ok(h.includes('抽样前 2 个'), '截断文案：抽样前 2 个');
  ok(h.includes('mono-num">32') && !h.includes('实际异常数量</dt>'), 'KPI 取 where.count，且不重复出第二行');
  ok(h.includes('未固化'), '缺省映射判据明写未固化');
  ok(h.includes('hud-close') && h.includes('取消高亮 (Esc)'), '可取消提示：关闭按钮 + Esc');
  ok(h.includes('vw-hl-fold') && h.includes('折叠 / 展开追溯卡'), '追溯卡可折叠：折叠按钮 + 提示');
  const h2 = traceHtml({ code: 'UNWEIGHTED_VERTS', where: { verts: [1], count: 1 } },
                       { mappingSafe: true });
  ok(h2.includes('映射已固化 · SAFE') && h2.includes('全部 1 个'), '全样本 + SAFE 胶囊');
}
{
  const h = traceHtml({ code: 'X', msg: 'm', where: { verts: [] } }, { mappingSafe: false });
  ok(h.includes('映射错位 · 已拦截') && h.includes('data-gate="reject"'), 'REJECT 胶囊可见');
}

{
  // V2 faces：面片构造 + 证据提取 + HUD 口径
  // 4 顶点方片，2 个三角形：positions 坐标表 + trisFlat 索引表（与 defect JSON 同构）
  const pos4 = new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0]);
  const tris2 = [0, 1, 2, 2, 3, 0];
  const rf = buildHighlightFaces(pos4, tris2, [0, 1], undefined);
  ok(rf.ok && rf.count === 2, 'faces：合法面号 → 2 片');
  ok(rf.positions.length === 18, 'faces：2 片 × 3 顶点 × 3');
  ok(rf.positions[3] === 1 && rf.positions[4] === 0, 'faces：第 1 片第 2 顶点 = 顶点 1');
  ok(rf.positions[9] === 0 && rf.positions[10] === 1, 'faces：第 2 片第 1 顶点 = 顶点 2');
  const rrej = buildHighlightFaces(pos4, tris2, [0], false);
  ok(!rrej.ok && rrej.reason.includes('REJECT'), 'faces：REJECT 禁涂');
  const robe = buildHighlightFaces(pos4, tris2, [5], undefined);
  ok(!robe.ok && robe.reason.includes('越界面号'), 'faces：越界面号拒绝');
  const rbv = buildHighlightFaces(pos4, [0, 1, 9], [0], undefined);
  ok(!rbv.ok && rbv.reason.includes('越界顶点'), 'faces：索引表越界顶点拒绝');
  const rn = buildHighlightFaces(null, tris2, [0], undefined);
  ok(!rn.ok, 'faces：无几何拒绝');
  const fe = facesFromEvidence([{ face_a: 7, face_b: 3, position: [0, 0, 0] },
                               { face_a: 7, face_b: null, type: 'DEGENERATE' },
                               { face_a: 9, face_b: 3 }]);
  ok(fe.length === 3 && fe.join(',') === '3,7,9', 'evidence：去重升序、face_b=None 跳过');
  ok(facesFromWhere({ face_a: 7, face_b: 7 }).join(',') === '7', 'where：face_a/b 同号去重');
  ok(facesFromWhere({ face_a: 9, face_b: null }).join(',') === '9', 'where：退化面只算 face_a');
  ok(facesFromWhere({ faces: [3, 1, 3] }).join(',') === '3,1', 'where.faces 列表去重保序');
  ok(hasFaceLoc({ face_a: 1, face_b: 2 }) && !hasFaceLoc({ joint: 1 }), 'hasFaceLoc 区分 faces/joint');
  const hf = traceHtml({ code: 'SELF_INTERSECT', msg: '穿模', where: { faces: [724, 12851] } },
                        { faceMappingSafe: true });
  ok(hf.includes('处涉及面') && hf.includes('面映射已固化 · SAFE'), 'faces：KPI + SAFE 胶囊');
  ok(hf.includes('where.faces') && hf.includes('舞台三角化序'), 'faces：口径标签');
  const hf2 = traceHtml({ code: 'SELF_INTERSECT', msg: '穿模', where: { face_a: 1, face_b: 2 } });
  ok(hf2.includes('未固化') && hf2.includes('mono-num">2'), 'face_a/b 成对：缺省未固化、KPI=2');
  const hf3 = traceHtml({ code: 'SELF_INTERSECT', msg: '退化', where: { face_a: 4, face_b: null } });
  ok(hf3.includes('mono-num">1'), 'face_a/b 单面：KPI 只算有效面号');
}

{
  // V2 family：EMPTY_CHAIN 的 where 带 family+bones（rig_families verdict 第 4 元）
  const hfam = traceHtml({ code: 'EMPTY_CHAIN', msg: '族 0 权重', where: { family: 'spine', bones: ['Spine', 'Chest'] } });
  ok(hfam.includes('失能骨族') && hfam.includes('spine'), 'family：KPI 显示族名');
  ok(hfam.includes('where.family') && hfam.includes('2 根骨'), 'family：口径 + 骨数');
  ok(hfam.includes('data-gate="n/a"'), 'family：n/a 胶囊');
}

{
  // V2：joint/bones 定位不再借顶点模板显示「0 处异常顶点」
  const hj = traceHtml({ code: 'JOINT_INDEX_OOR', msg: '索引越界', where: { joint: 256 } });
  ok(hj.includes('mono-num">256') && hj.includes('越界骨骼索引'), 'joint 定位：KPI 显示索引号');
  ok(hj.includes('data-gate="n/a"') && hj.includes('无需顶点映射'), 'joint 定位：映射胶囊标 n/a');
  ok(hj.includes('where.joint') && hj.includes('skin.joints 索引'), 'joint 定位：口径标签正确');
  const hb = traceHtml({ code: 'TOO_DOMINANT', msg: '单骨集中', where: { bones: ['Head', 'Spine'] } });
  ok(hb.includes('根涉及骨骼') && hb.includes('Head, Spine'), 'bones 定位：KPI 列骨骼名');
  ok(hb.includes('where.bones') && hb.includes('data-gate="n/a"'), 'bones 定位：口径 + n/a 胶囊');
  // 反例：顶点定位的老口径不受影响
  const hv = traceHtml({ code: 'UNWEIGHTED_VERTS', where: { verts: [0], count: 1 } }, { mappingSafe: true });
  ok(hv.includes('处异常顶点') && hv.includes('映射已固化 · SAFE'), '顶点定位：老口径不变');
}

{
  const fullSha = 'ab'.repeat(32);
  const ordered = await g1StageFaceOrder([0,1,2,3,4,5]);
  const reordered = await g1StageFaceOrder([3,4,5,0,1,2]);
  const rep = {
    checked: 'OK',
    face_order: {encoding:'u32le-v1', source_sha256:fullSha, indices_sha256:ordered},
    ok: true, verdict: 'SAFE', face_mapping_safe: true, face_count: 2,
    src_sha: 'abcdef0123456789',
    msg: '深穿 1 处', level: 'BLOCKED',
    evidence: [
      { face_a: 1, face_b: 0, type: 'TRANSVERSE', position: [0.1, 0.2, 0.3],
        depth_mm: 26.53, pen_mm: 26.53, out_mm: 12.18 },
      { face_a: 1, face_b: 1, type: 'EDGE_PIERCE' },
      { face_a: 0, face_b: null, type: 'DEGENERATE_GEOMETRY' },
    ],
  };
  const g = g1EvidenceFinding(rep, 2, fullSha, ordered);
  ok(g.ok, 'G1：完整源指纹与面序一致 → 允许定位');
  ok(!g1EvidenceFinding(rep, 2, fullSha, reordered).ok, 'G1 负控：等面数换序拒绝');
  ok(!g1EvidenceFinding(rep, 2, fullSha).ok, 'G1 负控：无面序证明拒绝');
  ok(!g1EvidenceFinding({ ...rep, checked:'SKIPPED' }, 2, fullSha, ordered).ok, 'G1 负控：跳过拒绝');
  const stage = {triangles:[0,1,2,3,4,5], stage_source_sha256:fullSha};
  ok((await resolveG1Stage(rep, stage, () => true))?.ok, 'G1：实际舞台和证明匹配');
  let current = true;
  const pending = resolveG1Stage(rep, stage, () => current);
  current = false;
  ok(await pending === null, 'G1 负控：切版后旧摘要回执不得定位');
  ok(await g1StageFaceOrder([0, 1, -1]) === null, '面序证明拒绝负索引');
  ok(!g1EvidenceFinding(rep, 2).ok, 'G1 负控：缺舞台源件假绿');
  ok(g.finding?.where?.faces?.join(',') === '0,1', 'G1：face_a/face_b 去重后成为 where.faces');
  ok(g.finding?.origin === 'g1gate' && g.finding?.source === 'asset.json.checks.g1gate',
     'G1：finding 保留真实来源');
  ok(!g1EvidenceFinding({ ...rep, face_mapping_safe: false }, 2).ok,
     'G1 负控：face_mapping_safe=false 拒绝');
  ok(!g1EvidenceFinding(rep, 3, fullSha, ordered).ok, 'G1 负控：舞台面数不一致拒绝');
  ok(!g1EvidenceFinding(rep, 2, '00'.repeat(32), ordered).ok, 'G1 负控：变体源 SHA 不一致拒绝');
  ok(!g1EvidenceFinding({ ...rep, evidence: [{ face_a: 2, face_b: 0 }] }, 2, fullSha, ordered).ok,
     'G1 负控：越界面号拒绝');
  ok(!g1EvidenceFinding({ ...rep, evidence: [] }, 2, fullSha, ordered).ok, 'G1 负控：无 evidence 不猜');
  {
    // 2×2 来源矩阵：只有同代舞台配同代报告才可定位；旧/新交叉必须拒绝。
    const oldSha = '11'.repeat(32), newSha = '22'.repeat(32);
    const tri = [0, 1, 2, 3, 4, 5];
    const order = await g1StageFaceOrder(tri);
    const mkRep = sha => ({ ...rep, face_order: { encoding: 'u32le-v1', source_sha256: sha, indices_sha256: order } });
    const mkStage = sha => ({ triangles: tri, stage_source_sha256: sha });
    const go = (r, s) => resolveG1Stage(r, s, () => true);
    const oldStage = mkStage(oldSha), newStage = mkStage(newSha);
    const oldRep = mkRep(oldSha), newRep = mkRep(newSha);
    ok((await go(oldRep, oldStage))?.ok, 'G1 矩阵：旧舞台+旧报告 → 自洽可定位（仅非最新）');
    ok(!(await go(newRep, oldStage))?.ok, 'G1 矩阵：旧舞台+新报告 → 拒绝定位');
    ok(!(await go(oldRep, newStage))?.ok, 'G1 矩阵：新舞台+旧报告 → 拒绝定位');
    ok((await go(newRep, newStage))?.ok, 'G1 矩阵：新舞台+新报告 → 正常定位');
    ok((await go(newRep, oldStage))?.reason === '当前舞台与 G1 的完整源件指纹缺失或不同',
       'G1 矩阵：旧舞台+新报告 的拒绝原因指向源件指纹');
    ok((await go(oldRep, newStage))?.reason === '当前舞台与 G1 的完整源件指纹缺失或不同',
       'G1 矩阵：新舞台+旧报告 的拒绝原因指向源件指纹');
  }
  const hg = traceHtml(g.finding, {
    faceMappingSafe: true, source: g.finding.source, sourceLabel: 'g1gate evidence',
    evidence: g.finding.evidence,
  });
  ok(hg.includes('asset.json.checks.g1gate') && hg.includes('g1gate evidence'),
     'G1 HUD：数据来源不再误标 glb_gate_brief');
  ok(hg.includes('pen 26.53 mm') && hg.includes('out 12.18 mm') && hg.includes('pos [0.1, 0.2, 0.3]'),
     'G1 HUD：显示深度、内外分量与交点坐标');
  ok(hg.includes('面映射已固化 · SAFE'), 'G1 HUD：显示面映射 SAFE');
  const compact = traceHtml(g.finding,{faceMappingSafe:true,compactEvidence:true,label:'深穿',srcTag:'abc'});
  ok(compact.includes('面序已核验') && !compact.includes('SAFE') &&
     compact.includes('<details class="hud-technical"><summary>技术细节</summary>') &&
     compact.includes('源件指纹'), '严格 G1：独立核验标签与默认收起的技术细节');

}

console.log(`\nfinding_highlight：${pass} 过 / ${fail} 红`);
process.exit(fail ? 1 : 0);
