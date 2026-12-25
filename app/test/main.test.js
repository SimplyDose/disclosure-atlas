// Boots the real main.js against a stub page and a three-node bundle.
import test from 'node:test';
import assert from 'node:assert/strict';
import { ensureChanges } from '../src/changes.js';
import { $, down, location, settle, win } from './page.js';

down.add('excerpts').add('scores');
await import('../src/main.js');
await settle();
const { engine } = win.__atlas;

test('a shared cohort link replaces the filters already set on the page', () => {
  $('cxSel').value = 'above'; $('cxSel').dispatchEvent(new Event('change'));
  $('enfToggle').click();
  location.hash = '#cohort=' + Buffer.from(JSON.stringify({ t: '1' })).toString('base64url');
  win.dispatchEvent(new Event('hashchange'));
  assert.equal(engine.filter.type, '1');
  assert.equal(engine.filter.cmp, null);
  assert.equal(engine.filter.enforcedOnly, false);
  $('resetBtn').click();
});

// Runs while excerpts.json and scores.json fail, then again once they are back.
test('a failed download is reported, not shown as missing data, and is retried', async () => {
  const { profile, cohort } = win.__atlas;
  const body = $('panelBody');
  engine.selectIndex(0); await settle();
  assert.match(body.innerHTML, /excerpt could not be loaded/i);
  assert.match(body.innerHTML, /Financial screens could not be loaded/);
  assert.doesNotMatch(body.innerHTML, /No financial screens for this company/);
  await assert.rejects(cohort.getRows());
  profile.open('0000000001'); await settle();
  assert.match($('profileBody').innerHTML, /could not be loaded/);
  await profile.openCompare(0, 1, 0.9);
  assert.match($('cmpStatus').textContent, /could not be loaded/);
  assert.equal($('cmpResult').hidden, true);
  down.clear();
  engine.selectIndex(0); await settle();
  assert.match(body.innerHTML, /First excerpt/);
  assert.match(body.innerHTML, /No financial screens for this company/);
});

test('the intersect view still reports a failed download after it is reopened', async () => {
  const { intersect } = win.__atlas;
  down.add('embeddings');
  intersect.crit.change = true;
  for (const _ of [1, 2]) {
    intersect.open(); await settle();
    assert.match(intersect.body.querySelector('#ixList').innerHTML, /could not be loaded/);
    assert.deepEqual(intersect._view, []);
    intersect.close();
  }
  down.clear(); intersect.crit.change = false;
});

test('an intersect export never carries a measure that is still loading or was turned off', async () => {
  const { intersect } = win.__atlas;
  intersect.crit.dist = true; intersect.crit.distTier = 0; await intersect._update();
  const before = intersect._view.length;
  assert.ok(before > 0);
  down.add('embeddings'); intersect.crit.change = true;
  const loading = intersect._update();
  assert.deepEqual(intersect._csv().rows, []);
  intersect.crit.change = false; await intersect._update(); await loading;   // the failure lands after the untick
  assert.equal(intersect._view.length, before);
  assert.equal(intersect._csv().rows.length, before);
  down.clear(); intersect.crit.dist = false;
});

test('a failed embeddings download is rejected and retried', async () => {
  const { changes } = win.__atlas;
  down.add('embeddings');
  await assert.rejects(changes.paste.ensureEmbeddings(), /503/);
  await assert.rejects(ensureChanges(changes.nodes, changes.paste));
  down.clear();
  assert.deepEqual(await ensureChanges(changes.nodes, changes.paste), []);
});

test('footnote-level exports carry the ticker the bundle has for a company', async () => {
  const { headers, getRows } = win.__atlas.cohort;
  const { rows } = await getRows();
  const col = headers.indexOf('ticker');
  assert.deepEqual(rows.map((r) => r[col]), ['', 'ONE', '']);
});

test('Enter in the search box does not also press the close button that gets focus', () => {
  let stopped = false;
  $('search').value = '0000000001';
  $('search').dispatchEvent({ type: 'keydown', key: 'Enter', preventDefault() { stopped = true; } });
  assert.equal(stopped, true);
});

test('Escape closes the view on top, not the one underneath', () => {
  const under = $('cohortModal'), top = $('importModal');   // document order
  for (const m of [under, top]) m.classList.add('is-open');
  const { querySelector, querySelectorAll } = document;
  document.querySelector = (s) => (s === '.modal.is-open' ? under : null);
  document.querySelectorAll = (s) => (s === '.modal.is-open' ? [under, top] : []);
  win.dispatchEvent({ type: 'keydown', key: 'Escape', target: {} });
  Object.assign(document, { querySelector, querySelectorAll });
  assert.equal(top.classList.contains('is-open'), false);
  assert.equal(under.classList.contains('is-open'), true);
});
