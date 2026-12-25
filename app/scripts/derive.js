// Files the page loads that are derived from the shipped bundle in public/data. vite.config.js makes
// them on every build and serves them in development, so they are never committed and cannot go stale.
import { readFileSync } from "node:fs";
import { packNodes, unpackNodes } from "../src/columns.js";
import { groupedOrder, meanPairwise } from "../src/paste.js";

const read = (f) => readFileSync(new URL("../public/data/" + f, import.meta.url));
const GROUP = 64;

function nodeColumns() {
  const nodes = JSON.parse(read("nodes.json")), packed = JSON.stringify(packNodes(nodes));
  if (JSON.stringify(unpackNodes(JSON.parse(packed))) !== JSON.stringify(nodes)) throw new Error("nodes.json has fields that src/columns.js does not carry");
  return packed;
}

// byte offset of every 64th entry of a JSON array or object, and of its closing bracket
export function offsets(buf, group = GROUP) {
  const [QUOTE, SLASH, COMMA] = Buffer.from('"\\,'), OPEN = new Set(Buffer.from("[{")), CLOSE = new Set(Buffer.from("]}"));
  const from = buf.findIndex((c) => OPEN.has(c)), at = [from + 1];
  let depth = 0, count = 0, end = 0;
  for (let i = from; i < buf.length; i++) {
    const c = buf[i];
    if (c === QUOTE) { while (buf[++i] !== QUOTE) if (buf[i] === SLASH) i++; }
    else if (OPEN.has(c)) depth++;
    else if (CLOSE.has(c)) { if (--depth === 0) { end = i; break; } }
    else if (c === COMMA && depth === 1 && ++count % group === 0) at.push(i + 1);
  }
  return { at: [...at, end], size: buf.length, open: String.fromCharCode(buf[from]), close: String.fromCharCode(buf[end]) };
}

function parts() {
  const raw = new Int8Array(read("embeddings.bin"));
  return JSON.stringify({
    group: GROUP, files: { excerpts: offsets(read("excerpts.json")), neighbors: offsets(read("neighbors.json")) },
    meanSimilarity: meanPairwise([...Array(raw.length / 384).keys()], raw),
  });
}

function groupedEmbeddings() {
  const raw = read("embeddings.bin"), order = groupedOrder(JSON.parse(read("nodes.json"))), dim = raw.length / order.length;
  return Buffer.concat(order.map((i) => raw.subarray(i * dim, (i + 1) * dim)));
}

export const derived = { "embeddings.grouped.bin": groupedEmbeddings, "nodes.columns.json": nodeColumns, "parts.json": parts };
