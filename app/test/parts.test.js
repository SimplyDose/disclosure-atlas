// The parts the page downloads must give exactly what the whole shipped files give.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { derived, offsets } from '../scripts/derive.js';
import { allChanges, companyChanges, ensureChanges } from '../src/changes.js';
import { unpackNodes } from '../src/columns.js';
import { PasteSearch, meanPairwise, rowRuns } from '../src/paste.js';
import { entries, readIndex } from '../src/parts.js';

const read = (f) => readFileSync(new URL('../public/data/' + f, import.meta.url));
const nodes = JSON.parse(read('nodes.json'));
const files = { 'embeddings.grouped.bin': derived['embeddings.grouped.bin'](), 'parts.json': Buffer.from(derived['parts.json']()) };
let ranges = true, whole = [], status = 0, total = 0, cut = 0;
globalThis.fetch = async (url, { headers } = {}) => {
  const name = url.split('/').pop(), buf = files[name] ||= read(name), m = ranges && headers?.Range?.match(/^bytes=(\d+)-(\d+)$/);
  if (status) return { ok: false, status };
  if (!m) whole.push(name);
  const body = m ? buf.subarray(+m[1], +m[2] + 1 - cut) : buf;
  return { ok: true, status: m ? 206 : 200, headers: new Headers(m ? { 'content-range': `bytes ${m[1]}-${m[2]}/${buf.length + total}` } : {}),
    json: async () => JSON.parse(body), arrayBuffer: async () => new Uint8Array(body).buffer };
};

test('node columns rebuild nodes.json exactly', () => {
  assert.equal(JSON.stringify(unpackNodes(JSON.parse(derived['nodes.columns.json']()))), JSON.stringify(nodes));
});

test('every excerpt and neighbor list read in parts equals the shipped file', async () => {
  whole = [];
  for (const name of ['excerpts', 'neighbors']) {
    const all = JSON.parse(read(name + '.json')), idxs = [...nodes.keys()];
    const got = {};
    for (let i = 0; i < idxs.length; i += 6400) Object.assign(got, await entries(name, idxs.slice(i, i + 6400)));
    assert.equal(Object.keys(got).length, Object.keys(all).length);
    assert.ok(idxs.every((i) => JSON.stringify(got[i]) === JSON.stringify(all[i])), name);
  }
  assert.deepEqual(whole, ['parts.json']);
});

test('a server without range support still gives the right entries', async () => {
  ranges = false; whole = [];
  assert.deepEqual(await entries('neighbors', [3, 70]), { 3: JSON.parse(read('neighbors.json'))[3], 70: JSON.parse(read('neighbors.json'))[70] });
  assert.ok(whole.includes('neighbors.json'));
  ranges = true;
});

test('rows from a file of another size are never used, even through the whole file', async () => {
  const bar = { hidden: true };
  globalThis.document = { getElementById: (id) => (id === 'updated' ? bar : null) };
  total = 1; whole = [];
  await assert.rejects(entries('excerpts', [100]), /was updated/);
  await assert.rejects(new PasteSearch(nodes).ensureRows([5, 6]), /was updated/);
  assert.deepEqual([whole, bar.hidden], [[], false]);
  total = 0;
});

test('a data folder that is gone asks for a reload', async () => {
  const bar = { hidden: true };
  globalThis.document = { getElementById: () => bar };
  status = 404;
  await assert.rejects(entries('excerpts', [100]), /was updated/);
  assert.equal(bar.hidden, false);
  await assert.rejects(new PasteSearch(nodes).ensureEmbeddings(), /was updated/);
  status = 0; delete globalThis.document;
});

test('embedding rows are right when a range is cut short or not supported', async () => {
  const raw = new Int8Array(read('embeddings.bin'));
  for (const set of [() => { cut = 1; }, () => { cut = 0; ranges = false; }]) {
    set();
    const rows = await new PasteSearch(nodes).ensureRows([5, 6, 7]);
    assert.deepEqual(rows.slice(5 * 384, 8 * 384), raw.slice(5 * 384, 8 * 384));
  }
  ranges = true;
  await assert.rejects(new PasteSearch(nodes.slice(1)).ensureEmbeddings(), /length mismatch/);
});

test('offsets ignore brackets, commas and escaped quotes inside text', () => {
  const text = JSON.stringify({ 0: 'a,"[{', 1: '\\', 2: ']},é', 3: '' }), { at, open, close } = offsets(Buffer.from(text), 2);
  const parts = at.slice(1).map((end, k) => JSON.parse(open + Buffer.from(text).subarray(at[k], end).toString().replace(/,\s*$/, '') + close));
  assert.deepEqual(parts, [{ 0: 'a,"[{', 1: '\\' }, { 2: ']},é', 3: '' }]);
});

test('row runs cover every row, in order, within the limit', () => {
  const idxs = [...nodes.keys()].filter((i) => (i * 7919) % 1000 < 3), runs = rowRuns(idxs, 48);
  assert.ok(runs.length <= 48);
  assert.ok(idxs.every((i) => runs.some(([a, b]) => i >= a && i < b)));
  assert.deepEqual(rowRuns([]), []);
  assert.deepEqual(rowRuns([5, 6, 7, 500]), [[5, 8], [500, 501]]);
});

test('company timelines and cohort similarity from partial embeddings equal the full calculation', async () => {
  whole = [];
  const byCik = new Map();
  for (const n of nodes) byCik.set(n.cik, [...(byCik.get(n.cik) || []), n.i]);
  const part = new PasteSearch(nodes), events = new Map();
  for (const [cik, idxs] of byCik) events.set(cik, await companyChanges(nodes, idxs, part));
  const cohorts = [nodes.filter((n) => n.t === 1), nodes.filter((n) => n.ind === nodes[0].ind), nodes.filter((n) => n.e), nodes.filter((n) => n.fd === '2020'), nodes.filter((n) => n.t === 0 && n.dvi === 2), nodes.slice(9, 11)].map((c) => c.map((n) => n.i));
  const means = [];
  for (const c of cohorts) means.push(meanPairwise(c, await new PasteSearch(nodes).ensureRows(c)));
  assert.ok(!whole.includes('embeddings.bin'));

  const full = new PasteSearch(nodes);
  await ensureChanges(nodes, full);
  assert.deepEqual([...events.values()].flat().length, allChanges().length);
  const expected = new Map([...byCik.keys()].map((cik) => [cik, []]));
  for (const ev of allChanges()) expected.get(ev.cik).push(ev);
  assert.deepEqual(events, expected);
  assert.deepEqual(means, cohorts.map((c) => meanPairwise(c, full.rawEmb)));
  assert.equal((await readIndex()).meanSimilarity, meanPairwise([...nodes.keys()], full.rawEmb));
});
