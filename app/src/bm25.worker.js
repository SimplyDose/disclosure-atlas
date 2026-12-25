// Builds the keyword index and ranks with it off the main thread, so the page keeps responding.
import { BM25 } from "./bm25.js";

let index = null;
async function build({ url, ciks }) {
  const r = await fetch(url); if (!r.ok) throw Object.assign(new Error("fetch excerpts.json " + r.status), { status: r.status });
  const bm25 = new BM25(); bm25.build(await r.json(), ciks.map((cik) => ({ cik }))); return bm25;
}
self.onmessage = async ({ data, ports: [reply] }) => {
  if (data.ciks) index = build(data);
  try { reply.postMessage({ kw: (await index).scoreQuery(data.text, 10, data.cik) }); }
  catch (e) { reply.postMessage({ error: String(e), status: e.status }); }
};
