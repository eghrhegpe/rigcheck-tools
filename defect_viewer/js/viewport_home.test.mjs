import test from 'node:test';
import assert from 'node:assert/strict';
import { createViewportController } from './viewport.js';

function element(id) {
  const classes = new Set();
  return {
    id,
    hidden: false,
    style: {},
    children: [],
    parentElement: null,
    classList: {
      add: name => classes.add(name),
      remove: name => classes.delete(name),
      contains: name => classes.has(name),
    },
    appendChild(child) {
      if (child.parentElement) {
        child.parentElement.children = child.parentElement.children.filter(x => x !== child);
      }
      child.parentElement = this;
      this.children.push(child);
    },
    prepend(child) {
      if (child.parentElement) {
        child.parentElement.children = child.parentElement.children.filter(x => x !== child);
      }
      child.parentElement = this;
      this.children.unshift(child);
    },
    querySelector() {
      return null;
    },
  };
}

test('returning the borrowed viewport restores it above the review strip', () => {
  const viewport = element('viewport');
  const stageCol = element('dStageCol');
  const reviewStrip = element('dReviewStrip');
  const variantHost = element('v3dHost');
  variantHost.hidden = true;
  const stage = element('dViewStage');
  const pane = element('pane-variant');
  stageCol.appendChild(viewport);
  stageCol.appendChild(reviewStrip);
  stage.appendChild(stageCol);

  const nodes = new Map([
    ['viewport', viewport],
    ['dStageCol', stageCol],
    ['dReviewStrip', reviewStrip],
    ['v3dHost', variantHost],
    ['dViewStage', stage],
    ['pane-variant', pane],
  ]);
  const controller = createViewportController({
    $: id => nodes.get(id),
    getTab: () => 'defect',
    getVtab: () => 'overview',
  });

  assert.equal(controller.borrow3DToVariant(), true);
  assert.deepEqual(variantHost.children, [viewport]);
  controller.releaseViewport();
  assert.deepEqual(stageCol.children, [viewport, reviewStrip]);
  assert.equal(variantHost.hidden, true);
});
