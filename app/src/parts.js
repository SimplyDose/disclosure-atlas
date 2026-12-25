// Reads a few entries of a large data file with range requests instead of downloading all of it.
// parts.json (made by scripts/derive.js at build time) says where every group of entries starts.
const once = (load) => { let p = null; return () => p || (p = load().catch((e) => { p = null; throw e; })); };   // the next caller retries
export async function loadJSON(file) { const r = await fetch("./data/" + file); if (!r.ok) throw new Error("fetch " + file + " " + r.status); return r.json(); }

export const readIndex = once(() => loadJSON("parts.json"));
export const whole = { excerpts: once(() => loadJSON("excerpts.json")), neighbors: once(() => loadJSON("neighbors.json")) };

// bytes [from, to) of a file that must be `size` bytes long, so an index never reads another version's data
export async function readBytes(file, from, to, size) {
  const stop = new AbortController();
  // no-store: through its cache, Chrome runs range requests for one file one at a time
  const r = await fetch("./data/" + file, { headers: { Range: `bytes=${from}-${to - 1}` }, cache: "no-store", signal: stop.signal });
  if (r.status !== 206 || !(r.headers.get("content-range") || "").endsWith("/" + size)) { stop.abort(); throw new Error("no range of " + file + " " + r.status); }
  return r.arrayBuffer();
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
  } catch (e) { const all = await whole[name](); return pick((i) => all[i]); }
}
