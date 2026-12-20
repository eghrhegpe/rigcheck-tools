#!/usr/bin/env node
// Reproducible seam-join strategy matrix for any OBJ with UVs.
// Usage: node playground/joinBench.mjs [--obj ref.obj] [--out join_matrix.json] [--max-rotate 15]
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {inspectObjText} from './inspectObj.mjs';
import {uvBoundaries, boundarySelection, seamChains, seamAlignment, joinRisk,
  joinBenefit, runJoinPlan, runJoinLoop, JOIN_STRATEGIES} from './inspectMesh.mjs';

const args = process.argv.slice(2);
const opt = (name, fallback) => {
  const i = args.indexOf('--' + name);
  return i >= 0 && i + 1 < args.length ? args[i + 1] : fallback;
};
const objPath = opt('obj', fileURLToPath(new URL('../fixtures/uv/weld_reference/ref.obj', import.meta.url)));
const outPath = opt('out', null);
const limits = {maxRotateDeg: Number(opt('max-rotate', 15))};

const model = inspectObjText(fs.readFileSync(objPath, 'utf8'));
const xyz = model.parts[0].position;
const scales = model.uvScales;
const charts = [...scales.islandStats.keys()];
const idOf = chart => scales.islandStats.get(chart).id;
const index = uvBoundaries(scales, xyz, true);

const candidates = [];
for (const a of charts) {
  const ia = idOf(a);
  for (const [b, sides] of boundarySelection(index, [a]).neighbors) {
    const ib = idOf(b);
    if (ib <= ia) continue;
    for (const chain of seamChains(sides, scales.stretch).chains) {
      const fit = seamAlignment(chain.edges);
      if (!fit) continue;
      const risk = joinRisk(a, b, chain, fit, xyz, true);
      candidates.push({a, b, aId: ia, bId: ib, chain, fit, risk,
        benefit: joinBenefit(chain, a, b)});
    }
  }
}

const rows = {};
for (const strategy of JOIN_STRATEGIES) {
  const plan = runJoinPlan(charts, candidates, xyz, {
    strategy, obj: true, idOf, trial: {limits},
  });
  rows[strategy] = {
    summary: plan.summary,
    order: plan.decisions.map(d => ({
      pair: `#${d.aId}-#${d.bId}`,
      status: d.status,
      seam: Number(d.length.toFixed(4)),
      reasons: d.reasons ?? [],
      metrics: d.trial?.metrics ? {
        ratio: d.trial.metrics.ratio,
        selfRatio: d.trial.metrics.selfRatio,
        thirdRatio: d.trial.metrics.thirdRatio,
        distortion: d.trial.metrics.distortion,
        maxFaceRatio: d.trial.metrics.maxFaceRatio,
        rotationDeg: d.trial.metrics.rotationDeg,
        directionA: d.trial.metrics.directionA.mean,
        directionB: d.trial.metrics.directionB.mean,
        gain: d.trial.metrics.gain,
      } : null,
    })),
  };
}

const loops = {}, autoLoops = {};
for (const strategy of JOIN_STRATEGIES) {
  const plan = runJoinLoop(charts, index, scales.stretch, xyz, {
    strategy, obj: true, idOf, trial: {limits},
  });
  loops[strategy] = {
    summary: plan.summary,
    merges: plan.accepted.map(row => `#${row.aId}+#${row.bId}`),
  };
  const auto = runJoinLoop(charts, index, scales.stretch, xyz, {
    strategy, obj: true, idOf, trial: {limits, mode: 'auto'},
  });
  autoLoops[strategy] = {
    summary: auto.summary,
    merges: auto.accepted.map(row => ({
      pair: `#${row.aId}+#${row.bId}`,
      solver: row.trial.chosen ? `${row.trial.chosen.mode}` +
        (row.trial.chosen.mode === 'relax' ? `(${row.trial.chosen.passes}×${row.trial.chosen.strength})` : '') : 'none',
    })),
  };
}

const result = {
  schema: 'playground/joinBench/v1',
  obj: objPath.replaceAll('\\', '/').split('/').slice(-4).join('/'),
  faces: model.tri,
  islands: charts.length,
  candidates: candidates.length,
  limits,
  strategies: rows,
  loop: loops,
  autoLoop: autoLoops,
};
if (outPath) fs.writeFileSync(outPath, JSON.stringify(result, null, 1) + '\n');
console.log(`${result.faces} faces · ${result.islands} islands · ${result.candidates} seam candidates`);
for (const strategy of JOIN_STRATEGIES) {
  const s = rows[strategy].summary;
  console.log(`${strategy.padEnd(8)} accepted ${s.accepted} / rejected ${s.rejected} / skipped ${s.skipped}` +
    ` · islands ${s.islandsBefore}→${s.islandsAfter} · seam ${s.seamRemoved.toFixed(4)}` +
    ` · max rot ${s.maxRotationDeg.toFixed(1)}° · max ratio ${s.maxRatio.toPrecision(3)}` +
    ` · max distortion ${s.maxDistortion.toPrecision(3)}`);
}
for (const strategy of JOIN_STRATEGIES) {
  const s = loops[strategy].summary;
  const reverted = s.reverted ? ` · reverted ${s.reverted}` : '';
  console.log(`loop ${strategy.padEnd(8)} accepted ${s.accepted} / rejected ${s.rejected}${reverted}` +
    ` · islands ${s.islandsBefore}→${s.islandsAfter} · seam ${s.seamRemoved.toFixed(4)}` +
    ` · neighbor ${s.neighborArea.toPrecision(3)} · unresolved ${s.unresolvedOverlap.toPrecision(3)}`);
}
for (const strategy of JOIN_STRATEGIES) {
  const s = autoLoops[strategy].summary;
  console.log(`auto ${strategy.padEnd(8)} accepted ${s.accepted} / rejected ${s.rejected}` +
    ` · islands ${s.islandsBefore}→${s.islandsAfter} · seam ${s.seamRemoved.toFixed(4)}` +
    ` · unresolved ${s.unresolvedOverlap.toPrecision(3)}`);
}
if (outPath) console.log('wrote', outPath);