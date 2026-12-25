import test from 'node:test';
import assert from 'node:assert/strict';
import { Cohort } from '../src/cohort.js';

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
