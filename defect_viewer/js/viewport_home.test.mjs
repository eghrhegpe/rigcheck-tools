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
    insertBefore(child, before) {
      if (child.parentElement) {
        child.parentElement.children = child.parentElement.children.filter(x => x !== child);
      }
      child.parentElement = this;
      const at = this.children.indexOf(before);
      if (at < 0) this.children.push(child);
      else this.children.splice(at, 0, child);
      return child;
    },
    querySelector(selector) {
      const names = selector.split(',').map(s => s.trim().replace(/^\./, ''));
      return this.children.find(child => names.some(name => child.classList.contains(name))) || null;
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

function revealFixture({top = 540, height = 414, paneHeight = 600, overflowY = 'auto', tab = 'variant'} = {}) {
  const pane = element('pane-variant'), host = element('v3dHost'), vp = element('viewport');
  pane.appendChild(host);
  pane.ownerDocument = {defaultView: {getComputedStyle: () => ({overflowY})}};
  pane.clientTop = 1;
  pane.clientHeight = paneHeight;
  pane.scrollHeight = 1500;
  pane.scrollTop = 0;
  pane.scrollLeft = 23;
  pane.getBoundingClientRect = () => ({top: 100});
  vp.getBoundingClientRect = () => ({top: top - pane.scrollTop, bottom: top + height - pane.scrollTop, height});
  const nodes = new Map([[pane.id, pane], [host.id, host], [vp.id, vp]]);
  const ctrl = createViewportController({$: id => nodes.get(id), getTab: () => tab, getVtab: () => '3d'});
  ctrl.borrow3DToVariant();
  return {ctrl, pane};
}

test('reveal scrolls only the white-model pane by the amount needed', () => {
  const {ctrl, pane} = revealFixture();
  assert.equal(ctrl.revealVariantViewport(), true);
  assert.equal(pane.scrollTop, 253);
  assert.equal(pane.scrollLeft, 23);
  assert.equal(ctrl.revealVariantViewport(), false);
});

test('desktop, an already-visible model, and other tabs do not scroll', () => {
  for (const opts of [{overflowY: 'hidden'}, {top: 130}, {tab: 'uv'}]) {
    const {ctrl, pane} = revealFixture(opts);
    assert.equal(ctrl.revealVariantViewport(), false);
    assert.equal(pane.scrollTop, 0);
  }
});

test('a viewport taller than its pane fills the visible region without overscrolling', () => {
  const {ctrl, pane} = revealFixture({paneHeight: 220});
  assert.equal(ctrl.revealVariantViewport(), true);
  assert.equal(pane.scrollTop, 439);
  assert.equal(ctrl.revealVariantViewport(), false);
});

test('borrowing the viewport inserts it before a workbench rail', () => {
  const viewport = element('viewport');
  const variantHost = element('v3dHost');
  const rail = element('vDock');
  rail.classList.add('workbench-rail');
  variantHost.hidden = true;
  variantHost.appendChild(rail);
  const pane = element('pane-variant');

  const nodes = new Map([
    ['viewport', viewport],
    ['v3dHost', variantHost],
    ['vDock', rail],
    ['pane-variant', pane],
  ]);
  const controller = createViewportController({
    $: id => nodes.get(id),
    getTab: () => 'variant',
    getVtab: () => '3d',
  });

  assert.equal(controller.borrow3DToVariant(), true);
  assert.deepEqual(variantHost.children, [viewport, rail]);
});

test('borrowing the viewport into a stack inserts it above the review bar', () => {
  const viewport = element('viewport');
  const uvHost = element('uv3dHost');
  const bar = element('uvbar');
  bar.classList.add('workbench-review');
  uvHost.hidden = true;
  uvHost.appendChild(bar);

  const nodes = new Map([
    ['viewport', viewport],
    ['uv3dHost', uvHost],
  ]);
  const controller = createViewportController({
    $: id => nodes.get(id),
    getTab: () => 'uv',
    getVtab: () => 'read',
  });

  assert.equal(controller.borrowViewport(uvHost, 'uv'), true);
  assert.deepEqual(uvHost.children, [viewport, bar]);
});
