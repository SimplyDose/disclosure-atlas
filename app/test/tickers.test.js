import test from 'node:test';
import assert from 'node:assert/strict';
import { down, settle, win } from './page.js';

test('the page starts without tickers and exports say they were not loaded', async () => {
  down.add('tickers');
  await import('../src/main.js');
  await settle();
  const { headers, getRows } = win.__atlas.cohort;
  const { rows } = await getRows();
  assert.deepEqual(rows.map((r) => r[headers.indexOf('ticker')]), Array(3).fill('ticker not loaded'));
});
