// Paste-your-own-footnote: embed text IN THE BROWSER with the same bge-small model used to
// build the index (transformers.js, CLS pooling + L2 normalize to match fastembed), then cosine
// against the packed embeddings. $0, no API call, text never leaves the machine.

import { getData, readBytes } from "./parts.js";

const TRANSFORMERS_URL = "https://cdn.jsdelivr.net/npm/@huggingface/transformers@3.3.3";
const MODEL = "Xenova/bge-small-en-v1.5";
const DIM = 384;
const INV = 1 / 127;   // int8 dequantization scale for the shipped embeddings.bin

// mean pairwise cosine of the given nodes, computed in O(N·dim) from the int8 buffer:
//   Σ_{i≠j} u_i·u_j = ‖Σ u_i‖² − Σ‖u_i‖²  ;  mean = that / (n²−n)
export function meanPairwise(idxs, raw) {
  if (idxs.length < 2) return null;
  const S = new Float64Array(DIM); let diag = 0;
  for (const i of idxs) { const off = i * DIM; for (let k = 0; k < DIM; k++) { const v = raw[off + k] * INV; S[k] += v; diag += v * v; } }
  let ss = 0; for (let k = 0; k < DIM; k++) ss += S[k] * S[k];
  const n = idxs.length;
  return (ss - diag) / (n * n - n);
}

// ascending node indices -> at most `max` [from, to) runs, split at the widest gaps
export function rowRuns(idxs, max = 128) {
  const gaps = idxs.slice(1).map((v, k) => v - idxs[k]).sort((a, b) => b - a);
  const cut = Math.max(8, gaps[max - 1] || 0), runs = [];
  for (const i of idxs) {
    const last = runs[runs.length - 1];
    if (last && i - last[1] < cut) last[1] = i + 1; else runs.push([i, i + 1]);
  }
  return runs;
}

const countRows = (runs) => runs.reduce((s, [a, b]) => s + b - a, 0);

// Row order of embeddings.grouped.bin, a copy of embeddings.bin sorted by footnote type and filing year.
// Node order keeps a company together but spreads one type or one year over the whole file.
export const groupedOrder = (nodes) => [...nodes.keys()].sort((a, b) => nodes[a].t - nodes[b].t || nodes[a].fd - nodes[b].fd || a - b);

export class PasteSearch {
  constructor(nodes) {
    this.nodes = nodes;
    this.ciks = nodes.map((n) => n.cik);
    this._extractor = null; this._emb = null;
  }

  async _ensureModel(onStatus) {
    if (this._extractor) return this._extractor;
    onStatus && onStatus("loading embedding model (first time, ~30 MB)…");
    const mod = await import(/* @vite-ignore */ TRANSFORMERS_URL);
    const { pipeline, env } = mod;
    env.allowLocalModels = false; // fetch from HF hub
    this._extractor = await pipeline("feature-extraction", MODEL, {
      dtype: "q8",
      progress_callback: (p) => { if (p && p.status === "progress" && p.file && /onnx/.test(p.file)) onStatus && onStatus(`downloading model… ${Math.round(p.progress || 0)}%`); },
    });
    return this._extractor;
  }

  async _ensureEmbeddings(onStatus) {
    if (this._emb) return this._emb;
    onStatus && onStatus("loading vector index…");
    // embeddings.bin ships as int8 (L2-normalized vectors quantized x127) — ~36 MB instead of
    // 145 MB at 94k, well under the 100 MB/file host limit, with negligible cosine error.
    // Dequantize on use via INV (= 1/127); query vectors are float unit vectors.
    const res = await getData("embeddings.bin");
    if (!res.ok) throw new Error("embeddings.bin " + res.status);
    const buf = await res.arrayBuffer();
    const arr = new Int8Array(buf);
    if (arr.length !== this.nodes.length * DIM) {
      throw new Error("embeddings.bin length mismatch " + arr.length + " " + this.nodes.length * DIM);
    }
    this._emb = arr;
    return arr;
  }

  // The int8 buffer with at least these rows (ascending) filled in. Every other row may still be zero.
  async ensureRows(idxs) {
    if (this._emb) return this._emb;
    const n = this.nodes.length, buf = this._rows || (this._rows = new Int8Array(n * DIM)), have = this._have || (this._have = new Uint8Array(n));
    const need = idxs.filter((i) => !have[i]);
    let file = "embeddings.bin", runs = rowRuns(need), order = null;
    if (countRows(runs) > 10000) {   // over 4 MB: see if the grouped copy needs less
      const grouped = groupedOrder(this.nodes), slot = new Uint32Array(n); grouped.forEach((i, s) => { slot[i] = s; });
      const r = rowRuns(need.map((i) => slot[i]).sort((a, b) => a - b));
      if (countRows(r) < countRows(runs)) { file = "embeddings.grouped.bin"; runs = r; order = grouped; }
    }
    if (countRows(runs) > n * 0.75) return this._ensureEmbeddings();   // nearly all of it: keep the whole file
    try {
      await Promise.all(runs.map(async ([a, b]) => {
        const rows = new Int8Array(await readBytes(file, a * DIM, b * DIM, n * DIM));
        for (let s = a; s < b; s++) { const i = order ? order[s] : s; buf.set(rows.subarray((s - a) * DIM, (s - a + 1) * DIM), i * DIM); have[i] = 1; }
      }));
    } catch (e) { if (e.updated) throw e; return this._ensureEmbeddings(); }
    return buf;
  }

  async embed(text, onStatus) {
    const ex = await this._ensureModel(onStatus);
    onStatus && onStatus("embedding your text…");
    const out = await ex(text, { pooling: "cls", normalize: true });
    return Float32Array.from(out.data); // 384-d, normalized
  }

  // ---- helpers shared with bulk CSV export ----
  async ensureEmbeddings(onStatus) { return this._ensureEmbeddings(onStatus); }
  // dequantized float unit vector for a stored node (so node-as-query matches the pasted-float path)
  vecAt(idx) { if (!this._emb) return null; const off = idx * DIM, out = new Float32Array(DIM); for (let k = 0; k < DIM; k++) out[k] = this._emb[off + k] * INV; return out; }
  cosine(qvec, idx) { const off = idx * DIM; let d = 0; for (let k = 0; k < DIM; k++) d += qvec[k] * this._emb[off + k]; return Math.max(-1, Math.min(1, d * INV)); }
  get lastQueryVec() { return this._lastQueryVec; }
  // raw int8 corpus buffer + dims + scale — for O(N) aggregate centroid math (cohort analysis)
  get rawEmb() { return this._emb; }
  get dim() { return DIM; }
  get inv() { return INV; }

  // returns top-K cross-company neighbors [[idx, cosine], ...]
  async search(text, k, onStatus) {
    const [q, emb] = await Promise.all([this.embed(text, onStatus), this._ensureEmbeddings(onStatus)]);
    this._lastQueryVec = q;
    onStatus && onStatus("scoring " + this.nodes.length.toLocaleString() + " disclosures…");
    const N = this.nodes.length;
    const scored = new Array(N);
    for (let i = 0; i < N; i++) {
      let dot = 0; const off = i * DIM;
      for (let d = 0; d < DIM; d++) dot += q[d] * emb[off + d];
      scored[i] = [i, dot * INV];   // dequantize int8 corpus vectors
    }
    scored.sort((a, b) => b[1] - a[1]);
    const seen = new Set(); const out = [];
    for (const [i, s] of scored) {
      const c = this.ciks[i]; if (seen.has(c)) continue; seen.add(c);
      out.push([i, Math.max(-1, Math.min(1, s))]);
      if (out.length >= k) break;
    }
    return out;
  }
}
