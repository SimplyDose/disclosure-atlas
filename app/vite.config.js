import { defineConfig } from "vite";
import { derived } from "./scripts/derive.js";

const derivedData = {
  name: "derived-data",
  generateBundle() { for (const [name, make] of Object.entries(derived)) this.emitFile({ type: "asset", fileName: "data/" + name, source: make() }); },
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
