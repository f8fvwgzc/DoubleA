import { defineConfig, type Plugin } from "vite";
import solid from "vite-plugin-solid";
import tailwindcss from "@tailwindcss/vite";
import { execSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath, URL } from "node:url";
import { gzipSync } from "node:zlib";

// Dev: work-svc runs on the host (`make work`, :8100). /api/v1/ws is a WebSocket.
const api = process.env.API_URL ?? "http://127.0.0.1:8100";

const read = (p: string) => readFileSync(new URL(p, import.meta.url));
const here = fileURLToPath(new URL(".", import.meta.url));
const git = (args: string) =>
  execSync(`git ${args}`, { cwd: here, stdio: ["ignore", "pipe", "ignore"] })
    .toString()
    .trim();
const sha = (() => {
  if (process.env.GIT_SHA) return process.env.GIT_SHA.slice(0, 7); // Docker: --build-arg GIT_SHA=...
  try {
    return git("rev-parse --short HEAD");
  } catch {
    return "nogit"; // e.g. Docker without the arg
  }
})();
/**
 * Hash of what the bundle is built from. The commit alone can't tell two builds apart (uncommitted
 * changes, a GIT_SHA build arg that names the same commit); the same sources give the same id.
 */
const srcHash = (() => {
  const h = createHash("sha256");
  const tree = readdirSync(join(here, "src"), { recursive: true, encoding: "utf8" }).map((f) => `src/${f}`);
  // openapi/work-svc.json: its hash is baked into the bundle too (__API_HASH__).
  const top = [
    "index.html",
    "package.json",
    "package-lock.json",
    "tsconfig.json",
    "vite.config.ts",
    "openapi/work-svc.json",
  ];
  for (const f of [...tree.toSorted(), ...top]) {
    try {
      const buf = readFileSync(join(here, f));
      h.update(f).update(buf);
    } catch {
      /* a folder, or a file that isn't there */
    }
  }
  return h.digest("hex").slice(0, 8);
})();
/** One id per build: compared with /version.json by open tabs (src/lib/deploy.ts). */
const APP_VERSION = `${(JSON.parse(read("./package.json").toString()) as { version: string }).version}+${sha}.${srcHash}`;
/** Persisted query cache buster: changes only when the API shape changes, not on every deploy. */
const API_HASH = (() => {
  try {
    return createHash("sha256").update(read("./openapi/work-svc.json")).digest("hex").slice(0, 12);
  } catch {
    return "noapi";
  }
})();

/** work-svc serves POST /auth/refresh (cookie sessions, R64): otherwise the client never probes it (no 404 per load). */
const AUTH_REFRESH = (() => {
  try {
    return (
      "/api/v1/auth/refresh" in
      (JSON.parse(read("./openapi/work-svc.json").toString()) as { paths: object }).paths
    );
  } catch {
    return true; // unknown: probe at run time, as before
  }
})();

/** dist/version.json: an open tab polls it to learn that a newer build is live. */
const versionFile = (): Plugin => ({
  name: "doublea:version",
  apply: "build",
  generateBundle() {
    this.emitFile({
      type: "asset",
      fileName: "version.json",
      source: JSON.stringify({ version: APP_VERSION }),
    });
  },
});

/** foo.js -> foo.js.gz (level 9), so nginx `gzip_static on` serves it with no CPU per request. */
const precompress = (): Plugin => ({
  name: "doublea:precompress",
  apply: "build",
  writeBundle({ dir }) {
    if (!dir) return;
    for (const f of readdirSync(dir, { recursive: true, encoding: "utf8" })) {
      if (!/\.(js|css|html|svg|json|txt)$/.test(f)) continue;
      const buf = readFileSync(join(dir, f));
      if (buf.length >= 1024) writeFileSync(join(dir, `${f}.gz`), gzipSync(buf, { level: 9 }));
    }
  },
});

const nm = (pkgs: string) => new RegExp(`[\\\\/]node_modules[\\\\/](${pkgs})[\\\\/]`);
const src = fileURLToPath(new URL("./src/", import.meta.url));

export default defineConfig(({ mode }) => ({
  plugins: [solid(), tailwindcss(), versionFile(), precompress()],
  define: {
    __APP_VERSION__: JSON.stringify(APP_VERSION),
    __API_HASH__: JSON.stringify(API_HASH),
    __AUTH_REFRESH__: JSON.stringify(AUTH_REFRESH),
  },
  resolve: {
    alias: [
      { find: "~", replacement: fileURLToPath(new URL("./src", import.meta.url)) },
      // Solid libs ship JSX, so Vite can't pre-bundle lucide-solid: the barrel would load ~2,500
      // icon modules in dev. Bare "lucide-solid" -> src/lib/icons.ts (only the icons we use).
      { find: /^lucide-solid$/, replacement: fileURLToPath(new URL("./src/lib/icons.ts", import.meta.url)) },
    ],
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: { "/api": { target: api, changeOrigin: true, ws: true } },
  },
  build: {
    target: "baseline-widely-available", // Vite 8 default: Chrome/Edge 111+, Firefox 114+, Safari 16.4+
    sourcemap: "hidden", // .map files for an error tracker, no sourceMappingURL; the Dockerfile deletes them
    reportCompressedSize: mode !== "ci", // `vite build --mode ci` skips the gzip column (faster)
    chunkSizeWarningLimit: 200, // kB minified; vendor is ~150
    rolldownOptions: {
      output: {
        // Vite 8 / Rolldown: `codeSplitting` replaces manualChunks and advancedChunks (both deprecated).
        // Vendor chunks keep their hash across app-only deploys, so returning users re-download little.
        codeSplitting: {
          groups: [
            { name: "solid", test: nm("solid-js|@solidjs"), priority: 30 },
            { name: "query", test: nm("@tanstack|idb-keyval"), priority: 20 },
            // Libs the first screen needs. `$initial` keeps libs used only by lazy pages (zod,
            // Kobalte tabs, …) in those pages' chunks.
            { name: "vendor", test: nm(".+?"), tags: ["$initial"], priority: 10 },
            // Our code the first screen needs, as one chunk (else Rolldown splits every module shared with
            // a lazy page into its own tiny chunk: 16 requests instead of 5, and more bytes).
            { name: "app", test: (id: string) => id.startsWith(src), tags: ["$initial"], priority: 5 },
          ],
        },
      },
    },
  },
}));
