import test from 'node:test';
import assert from 'node:assert/strict';
import { Cohort } from '../src/cohort.js';
import { Constellation } from '../src/constellation.js';

test('cohort analysis renders when every M-Score is the same', () => {
  for (const ms of [-2.5, 9, -9]) {   // 9 and -9 also sit outside the clipped -6..6 axis
    const nodes = [2019, 2020].map((pfy, i) => ({ i, cik: '1', t: 0, fd: String(pfy), pfy, fog: 12, dst: 0.1, cmp: 0, dvi: 0, ms, fs: 1, mflag: 0 }));
    const body = { innerHTML: '', addEventListener() {}, querySelector: () => null };
    const cohort = new Cohort({ body, nodes });
    cohort.idxs = [0, 1];
    cohort._render();
    const bars = body.innerHTML.split('BENEISH M-SCORE')[1].split('DECHOW F-SCORE')[0].match(/ch-bar-row/g);
    assert.equal(bars.length, 1);
  }
});

test('starting a drift trace keeps its camera move when the finding closes', () => {
  const nodes = [2019, 2020].map((fd, i) => ({ i, cik: '1', t: 0, fd: String(fd), name: 'A', ind: 'X', x: 500 + i * 100, y: 500 }));
  const e = Object.create(Constellation.prototype);
  Object.assign(e, { nodes, heroCam: { x: 0, y: 0, zoom: 1 }, base: { x: 0, y: 0, zoom: 1 }, cssW: 800, cssH: 600, sel: {} });
  e.traceDrift('1', 0);
  e.closeFinding();
  assert.equal(e.sel, null);
  assert.equal(e.camAnim.to.x, 550);
  e.closeDrift();
  e.closeFinding();
  assert.equal(e.camAnim.to.x, 0);
});
