#!/usr/bin/env node
/**
 * `node scripts/api.mjs update` — dump work-svc's OpenAPI from its app (no server) to openapi/work-svc.json.
 * `node scripts/api.mjs check`  — fail if that spec or src/api/gen is stale. Compares files, not git.
 * Codegen itself is `npm run api:generate` (Hey API through pnpm dlx, settings in openapi-ts.config.ts).
 */
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, readdirSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, relative, resolve } from "node:path";

const FE = resolve(import.meta.dirname, "..");
const ROOT = resolve(FE, "..");
const SPEC = join(FE, "openapi/work-svc.json");
const GEN = join(FE, "src/api/gen");

/** Same as the old `make openapi`: import app.main and print app.openapi(). */
function dumpSpec() {
  const py = "import json,app.main as m; print(json.dumps(m.app.openapi(), indent=2))";
  const out = execFileSync("uv", ["run", "--env-file", "../../.env", "python", "-c", py], {
    cwd: join(ROOT, "services/work-svc"),
    env: { ...process.env, UV_PYTHON_INSTALL_DIR: join(ROOT, ".tools/python") },
    encoding: "utf8",
    stdio: ["ignore", "pipe", "inherit"],
  });
  JSON.parse(out); // never write a broken spec
  return out;
}

const files = (dir) =>
  readdirSync(dir, { recursive: true, withFileTypes: true })
    .filter((d) => d.isFile())
    .map((d) => relative(dir, join(d.parentPath, d.name)))
    .toSorted();

function update() {
  writeFileSync(`${SPEC}.tmp`, dumpSpec());
  renameSync(`${SPEC}.tmp`, SPEC);
  console.log(`wrote ${relative(FE, SPEC)}`);
}

function check() {
  const stale = [];
  if (dumpSpec() !== readFileSync(SPEC, "utf8")) stale.push(`${relative(FE, SPEC)} (work-svc changed)`);
  const tmp = mkdtempSync(join(tmpdir(), "doublea-api-"));
  try {
    const out = join(tmp, "gen");
    execFileSync("npm", ["run", "--silent", "api:generate", "--", "--silent", "-o", out], {
      cwd: FE,
      stdio: "inherit",
    });
    const want = files(out);
    const have = files(GEN);
    for (const f of new Set([...want, ...have])) {
      const same =
        want.includes(f) && have.includes(f) && readFileSync(join(out, f)).equals(readFileSync(join(GEN, f)));
      if (!same) stale.push(`src/api/gen/${f}`);
    }
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
  if (stale.length) {
    console.error(`API code is stale. Run \`npm run api:sync\`.\n  ${stale.join("\n  ")}`);
    process.exit(1);
  }
  console.log("api:check ok: spec and src/api/gen are up to date");
}

const cmd = process.argv[2];
if (cmd === "update") update();
else if (cmd === "check") check();
else {
  console.error("usage: node scripts/api.mjs update|check");
  process.exit(2);
}
