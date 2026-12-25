import test from 'node:test';
import assert from 'node:assert/strict';
import { $, files, settle, win } from './page.js';

test('the page starts when the score build added no financial coverage to the manifest', async () => {
  delete files.manifest.financials;
  await import('../src/main.js');
  await settle();
  assert.match($('aboutBody').innerHTML, /FINANCIAL SCREENS/);
  assert.doesNotMatch($('aboutBody').innerHTML, /undefined|The snapshot includes/);
  assert.equal(typeof win.__atlas.openMethods, 'function');   // set after the about text
});
