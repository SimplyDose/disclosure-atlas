// Two quick clicks whose downloads finish in the other order: the last click must win.
import test from 'node:test';
import assert from 'node:assert/strict';
import { offsets } from '../scripts/derive.js';
import { packNodes, unpackNodes } from '../src/columns.js';
import { $, files, settle, win } from './page.js';

const [first] = unpackNodes(files.columns), N = 6;
const buf = { excerpts: Buffer.from(JSON.stringify(Object.fromEntries([...Array(N).keys()].map((i) => [i, `Excerpt ${i}`])))),
  neighbors: Buffer.from(JSON.stringify(Array(N).fill([]))) };
files.columns = packNodes([...Array(N).keys()].map((i) => ({ ...first, i, name: `Company ${i}`, cik: String(i).padStart(10, '0') })));
files.neighbors = JSON.parse(buf.neighbors);
files.parts = { group: 1, files: { excerpts: offsets(buf.excerpts, 1), neighbors: offsets(buf.neighbors, 1) } };

let slow = null, release;   // slow: [file, entry] to hold back until release()
const plain = globalThis.fetch;
globalThis.fetch = async (url, init) => {
  const name = url.match(/([a-z]+)\.\w+$/)[1], m = init?.headers?.Range?.match(/(\d+)-(\d+)/);
  if (!m || !buf[name]) return plain(url);
  if (slow?.[0] === name && files.parts.files[name].at[slow[1]] === +m[1]) await new Promise((r) => { release = r; });
  const body = buf[name].subarray(+m[1], +m[2] + 1);
  return { ok: true, status: 206, headers: new Headers({ 'content-range': `bytes ${m[1]}-${m[2]}/${buf[name].length}` }), arrayBuffer: async () => new Uint8Array(body).buffer };
};
await import('../src/main.js');
await settle();
const { engine, panel, profile } = win.__atlas;
const race = async (file, entry, a, b) => { slow = [file, entry]; a(); await settle(); slow = null; b(); await settle(); release(); await settle(); };

test('the finding opened last stays in the panel', async () => {
  await race('excerpts', 0, () => engine.selectIndex(0), () => engine.selectIndex(1));
  assert.equal(panel._lastFinding.query.idx, 1);
  assert.match($('panelBody').innerHTML, /Excerpt 1/);
});

test('the company opened last stays in the profile', async () => {
  await race('neighbors', 0, () => profile.open('0000000000'), () => profile.open('0000000001'));
  assert.equal(profile.cik, '0000000001');
});

test('the comparison opened last stays in the compare view', async () => {
  await race('excerpts', 2, () => profile.openCompare(2, 3, 0.5341), () => profile.openCompare(4, 5, 0.7252));
  assert.deepEqual([$('cmpA').value, $('cmpB').value, $('cmpScore').textContent], ['Excerpt 4', 'Excerpt 5', '0.7252']);
});
