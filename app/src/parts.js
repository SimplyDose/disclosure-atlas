// Reads a few entries of a large data file with range requests instead of downloading all of it.
// parts.json (made by scripts/derive.js at build time) says where every group of entries starts.
/* global __DATA_DIR__ */
// The build names the data folder after its contents (see vite.config.js), so a page only ever reads the
// data it was built with. After a new release that folder is gone, and an open page must be reloaded.
export const DATA = "./" + (typeof __DATA_DIR__ === "undefined" ? "data" : __DATA_DIR__) + "/";
export function updated() {
  const bar = globalThis.document?.getElementById("updated"); if (bar) bar.hidden = false;
  return Object.assign(new Error("Disclosure Atlas was updated while this page was open. Reload the page to continue."), { updated: true });
}
export async function getData(file, init) { const r = await fetch(DATA + file, init); if (r.status === 404) throw updated(); return r; }

const once = (load) => { let p = null; return () => p || (p = load().catch((e) => { p = null; throw e; })); };   // the next caller retries
export async function loadJSON(file) { const r = await getData(file); if (!r.ok) throw new Error("fetch " + file + " " + r.status); return r.json(); }

export const readIndex = once(() => loadJSON("parts.json"));
export const whole = { excerpts: once(() => loadJSON("excerpts.json")), neighbors: once(() => loadJSON("neighbors.json")) };

// bytes [from, to) of a file that must be `size` bytes long; another size means other data than the page was built with
export async function readBytes(file, from, to, size) {
  const stop = new AbortController();
  // no-store: through its cache, Chrome runs range requests for one file one at a time
  const r = await getData(file, { headers: { Range: `bytes=${from}-${to - 1}` }, cache: "no-store", signal: stop.signal });
  if (r.status !== 206) { stop.abort(); throw new Error("no range of " + file + " " + r.status); }
  if (!(r.headers.get("content-range") || "").endsWith("/" + size)) { stop.abort(); throw updated(); }
  const bytes = await r.arrayBuffer();
  if (bytes.byteLength !== to - from) throw new Error("incomplete range of " + file);
  return bytes;
}

async function readGroup(name, g) {
  const { group, files } = await readIndex(), { at, size, open, close } = files[name];
  const text = new TextDecoder().decode(await readBytes(name + ".json", at[g], at[g + 1], size));
  const part = JSON.parse(open + text.replace(/,\s*$/, "") + close);
  return (i) => { const v = part[Array.isArray(part) ? i - g * group : i]; if (v === undefined) throw new Error(name + " has no entry " + i); return v; };
}

// { index: entry } for the given entries; downloads the whole file if the parts cannot be read
export async function entries(name, idxs) {
  const pick = (get) => Object.fromEntries(idxs.map((i) => [i, get(i)]));
  try {
    const { group } = await readIndex(), of = (i) => Math.floor(i / group);
    const groups = new Map(await Promise.all([...new Set(idxs.map(of))].map(async (g) => [g, await readGroup(name, g)])));
    return pick((i) => groups.get(of(i))(i));
  } catch (e) { if (e.updated) throw e; const all = await whole[name](); return pick((i) => all[i]); }
}
