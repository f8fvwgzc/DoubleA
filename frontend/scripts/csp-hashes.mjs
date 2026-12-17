// Prints CSP sources ('sha256-…') for every inline <script> in the built HTML. Used by the Dockerfile:
//   node scripts/csp-hashes.mjs dist/index.html  ->  'sha256-…'
// The hash is static per build, so index.html stays cacheable (a nonce would need per-request rewriting).
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";

const html = readFileSync(process.argv[2] ?? "dist/index.html", "utf8");
const hashes = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(
  (m) => `'sha256-${createHash("sha256").update(m[1]).digest("base64")}'`,
);
if (hashes.length === 0) {
  console.error("csp-hashes: no inline <script> found; the CSP gets no hash");
}
process.stdout.write(hashes.join(" "));
