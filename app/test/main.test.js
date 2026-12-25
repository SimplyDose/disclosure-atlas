// Boots the real main.js against a stub page and a three-node bundle.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { ensureChanges } from '../src/changes.js';

class El {
  constructor() {
    Object.assign(this, { value: '', textContent: '', innerHTML: '', hidden: false, options: [], selectedIndex: 0, offsetHeight: 0, scrollTop: 0, _on: {}, _cls: new Set(), _els: {} });
    this.style = { setProperty() {} };
    this.classList = { add: (c) => this._cls.add(c), remove: (c) => this._cls.delete(c), contains: (c) => this._cls.has(c),
      toggle: (c, on) => (on ? this._cls.add(c) : this._cls.delete(c)) };
  }
  addEventListener(type, fn) { (this._on[type] ||= []).push(fn); }
  dispatchEvent(e) { for (const fn of this._on[e.type] || []) fn(e); }
  click() { this.dispatchEvent({ type: 'click', target: this }); }
  querySelector(s) { return (this._els[s] ||= new El()); }
  querySelectorAll() { return []; }
  getBoundingClientRect() { return { left: 0, top: 0, width: 0, height: 0 }; }   // zero size: nothing is drawn
  getContext() { return {}; }
  get parentElement() { return (this._parent ||= new El()); }
  contains() { return false; }
  appendChild() {} setAttribute() {} getAttribute() { return null; } removeAttribute() {} focus() {} blur() {} select() {}
}
const ids = {};
const $ = (id) => (ids[id] ||= new El());
$('typeSel').value = 'all'; $('simSlider').value = '0';
const win = new El();
const location = { hash: '', pathname: '/', search: '', origin: 'https://example.test' };
Object.assign(globalThis, {
  document: { getElementById: $, querySelector: () => null, querySelectorAll: () => [], createElement: () => new El(), documentElement: new El(), body: new El() },
  window: Object.assign(win, { innerWidth: 1200, innerHeight: 800 }), location, history: { replaceState() {} },
  localStorage: { getItem: () => null, setItem() {} }, matchMedia: () => ({ matches: true }), ResizeObserver: class { observe() {} },
  requestAnimationFrame: () => 0, cancelAnimationFrame() {}, Option: El,
});

const node = (i) => ({ i, name: `Company ${i}`, cik: String(i).padStart(10, '0'), t: 0, x: i, y: i, fd: '2020', pfy: 2020, tk: '', cmp: 0, dvi: 0, fog: 12, asl: 1, wc: 1, cwp: 1, fim: 12, dst: 0.1, dmd: 0.1, url: '' });
const files = {
  nodes: [0, 1, 2].map(node), neighbors: [[[1, 0.9]], [[0, 0.9]], []], findings: [], aaer: {}, scores: {}, tickers: { '0000000001': 'ONE' },
  excerpts: { 0: 'First excerpt', 1: 'Second excerpt' },
  manifest: JSON.parse(readFileSync(new URL('../public/data/manifest.json', import.meta.url))),
};
const down = new Set(['excerpts', 'scores']);
globalThis.fetch = async (url) => {
  const name = url.match(/([a-z]+)\.\w+$/)[1];
  return { ok: !down.has(name), status: down.has(name) ? 503 : 200, json: async () => files[name], arrayBuffer: async () => new ArrayBuffer(3 * 384) };
};
const settle = () => new Promise((resolve) => setTimeout(resolve, 20));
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
