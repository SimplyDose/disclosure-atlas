import { createHash } from "node:crypto";
import { readFileSync, readdirSync, renameSync } from "node:fs";
import { defineConfig } from "vite";
import { derived } from "./scripts/derive.js";

const shipped = new URL("./public/data/", import.meta.url);
let made = {}, dataDir = "data";

const derivedData = {
  name: "derived-data",
  config(_, { command }) {
    if (command !== "build") return;
    // Name the data folder after its contents: a page left open across a release finds its folder gone
    // instead of reading rows that have moved.
    const hash = createHash("sha256");
    for (const f of readdirSync(shipped).sort()) hash.update(f).update(readFileSync(new URL(f, shipped)));
    for (const [name, make] of Object.entries(derived)) hash.update(name).update(made[name] = make());
    dataDir = "data-" + hash.digest("hex").slice(0, 12);
    return { define: { __DATA_DIR__: JSON.stringify(dataDir) } };
  },
  generateBundle() { for (const [name, source] of Object.entries(made)) this.emitFile({ type: "asset", fileName: "data/" + name, source }); },
  writeBundle({ dir }) { renameSync(dir + "/data", dir + "/" + dataDir); },
  configureServer(server) {
    for (const [name, make] of Object.entries(derived)) {
      server.middlewares.use("/data/" + name, (req, res) => { res.setHeader("Content-Type", "application/json"); res.end(make()); });
    }
  },
};

// Static build. Relative base so the dist/ folder can be served from any path/CDN.
export default defineConfig({
  base: "./",
  plugins: [derivedData],
  build: {
    target: "es2020",
    assetsInlineLimit: 0,
    chunkSizeWarningLimit: 1200,
  },
});
