// nodes.json repeats every filing's fields on each of its footnotes. The page downloads the same
// records as columns, with each filing stored once, and rebuilds them here.
const KEYS = ["i", "x", "y", "t", "e", "name", "cik", "url", "sic", "ind", "fd", "fdate", "acc", "tk", "fog", "asl", "wc", "cwp", "fim", "cmp", "dst", "dmd", "dvi", "pfy", "ms", "fs", "mflag"];
const FILING = new Set(["e", "name", "cik", "url", "sic", "ind", "fd", "fdate", "acc", "tk", "pfy", "ms", "fs", "mflag"]);

export function packNodes(nodes) {
  const seen = new Map(), first = [], filing = [];
  for (const n of nodes) {
    const id = JSON.stringify([...FILING].map((k) => n[k]));
    if (!seen.has(id)) { seen.set(id, first.length); first.push(n); }
    filing.push(seen.get(id));
  }
  const columns = {};
  for (const k of KEYS) if (k !== "i") columns[k] = (FILING.has(k) ? first : nodes).map((n) => n[k] ?? null);
  return { filing, columns };
}

export function unpackNodes({ filing, columns }) {
  const nodes = filing.map((_, i) => ({ i }));
  for (const k of KEYS) {
    if (k === "i") continue;
    const col = columns[k], shared = FILING.has(k);
    for (let i = 0; i < nodes.length; i++) { const v = col[shared ? filing[i] : i]; if (v !== null) nodes[i][k] = v; }   // null: the record has no such field
  }
  return nodes;
}
