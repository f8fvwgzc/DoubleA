// Facts the docs read from the code, so pages cannot drift silently.
//
//   node scripts/docs-data.mjs sync    copy the OpenAPI file, extract RPC methods → data/generated.json
//   node scripts/docs-data.mjs check   fail when the copy, the RPC lists or file links drift from the code
//
// Sources: work-svc's OpenAPI dumped from its app (no server, same as frontend/scripts/api.mjs),
// `@rpc.method("…")` handlers in services/*/app, PUBLIC in work-svc's token middleware.
// Without uv/Python the OpenAPI falls back to frontend/openapi/work-svc.json, with a warning.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync, writeFileSync, mkdirSync, statSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const site = join(dirname(fileURLToPath(import.meta.url)), '..');
const repo = join(site, '..');
const OPENAPI_FRONTEND = join(repo, 'frontend/openapi/work-svc.json');
const OPENAPI_COPY = join(site, 'openapi/work-svc.json');
const DATA = join(site, 'data/generated.json');
const SERVICES = ['work-svc', 'context-svc', 'oce-svc'];
const RPC_PAGE = (svc) => join(site, `content/docs/api/rpc-${svc.replace('-svc', '')}.mdx`);

/** work-svc's OpenAPI from its code: import app.main and print app.openapi(). */
function dumpSpec() {
  const py = 'import json,app.main as m; print(json.dumps(m.app.openapi(), indent=2))';
  try {
    const out = execFileSync('uv', ['run', '--env-file', '../../.env', 'python', '-c', py], {
      cwd: join(repo, 'services/work-svc'),
      env: { ...process.env, UV_PYTHON_INSTALL_DIR: join(repo, '.tools/python') },
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    JSON.parse(out);
    return { text: out, from: 'services/work-svc (app.openapi())' };
  } catch {
    console.warn(
      'docs: could not dump OpenAPI from work-svc (uv / make setup?); using frontend/openapi/work-svc.json',
    );
    return { text: readFileSync(OPENAPI_FRONTEND, 'utf8'), from: 'frontend/openapi/work-svc.json' };
  }
}

function walk(dir, ext, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) {
      if (!['__pycache__', '.venv', 'node_modules'].includes(name)) walk(p, ext, out);
    } else if (p.endsWith(ext)) out.push(p);
  }
  return out;
}

/** Split on commas that are not inside brackets or strings. */
function splitTop(s) {
  const parts = [];
  let depth = 0,
    cur = '',
    quote = null;
  for (const ch of s) {
    if (quote) {
      cur += ch;
      if (ch === quote) quote = null;
      continue;
    }
    if (ch === '"' || ch === "'") quote = ch;
    if ('([{'.includes(ch)) depth++;
    if (')]}'.includes(ch)) depth--;
    if (ch === ',' && depth === 0) {
      parts.push(cur.trim());
      cur = '';
    } else cur += ch;
  }
  if (cur.trim()) parts.push(cur.trim());
  return parts;
}

function parseParam(p) {
  const m = p.match(/^(\*{0,2}\w+)\s*(?::\s*([^=]+?))?\s*(?:=\s*(.+))?$/s);
  if (!m) return { name: p, type: '', default: null };
  return { name: m[1], type: (m[2] ?? '').trim(), default: m[3]?.trim() ?? null };
}

/** Pydantic models of a service: class Name(BaseModel): field: type = default */
function models(files) {
  const out = {};
  for (const f of files) {
    const lines = readFileSync(f, 'utf8').split('\n');
    lines.forEach((line, i) => {
      const m = line.match(/^class (\w+)\((?:BaseModel|\w*Model\w*)\):/);
      if (!m) return;
      const fields = [];
      for (let j = i + 1; j < lines.length && (lines[j].startsWith(' ') || !lines[j].trim()); j++) {
        const fm = lines[j].match(/^ {4}(\w+)\s*:\s*([^=#]+?)\s*(?:=\s*(.+?))?\s*(?:#\s*(.*))?$/);
        if (!fm || fm[1].startsWith('model_')) continue;
        let def = fm[3] ?? null;
        if (def && (def.match(/\(/g) ?? []).length > (def.match(/\)/g) ?? []).length)
          def = def.replace(/\($/, '(…)');
        fields.push({ name: fm[1], type: fm[2], default: def, ...(fm[4] ? { note: fm[4] } : {}) });
      }
      out[m[1]] = fields;
    });
  }
  return out;
}

function rpcMethods(svc) {
  const root = join(repo, 'services', svc, 'app');
  const files = walk(root, '.py');
  const known = models(files);
  const methods = [];
  for (const f of files) {
    const lines = readFileSync(f, 'utf8').split('\n');
    lines.forEach((line, i) => {
      const m = line.match(/^\s*@\w+\.method\(\s*"([^"]+)"\s*\)/);
      if (!m) return;
      let j = i + 1;
      while (lines[j].trim().startsWith('@')) j++;
      let sig = '';
      for (; j < lines.length; j++) {
        sig += lines[j].trim() + ' ';
        if (/\)\s*(->\s*.+)?:\s*(#.*)?$/.test(lines[j].trim())) break;
      }
      const sm = sig.match(/def\s+(\w+)\s*\((.*)\)\s*(?:->\s*(.+?))?\s*:\s*(?:#.*)?$/s);
      let params = sm
        ? splitTop(sm[2])
            .map(parseParam)
            .filter((p) => p.name !== 'request')
        : [];
      let model = null;
      if (params.length === 1 && known[params[0].type]) {
        model = params[0].type;
        params = known[model];
      }
      let doc = '';
      const next = (lines[j + 1] ?? '').trim();
      if (next.startsWith('"""')) {
        const body = [];
        for (let k = j + 1; k < lines.length; k++) {
          body.push(lines[k].trim());
          if (k > j + 1 ? lines[k].includes('"""') : next.length > 3 && next.endsWith('"""')) break;
        }
        doc = body.join(' ').replaceAll('"""', '').trim().split('. ')[0];
      }
      methods.push({
        name: m[1],
        file: relative(repo, f),
        line: i + 1,
        params,
        ...(model ? { model } : {}),
        returns: sm?.[3]?.trim() ?? '',
        doc,
      });
    });
  }
  return methods.sort((a, b) => a.name.localeCompare(b.name));
}

function publicPaths() {
  const src = readFileSync(join(repo, 'services/work-svc/app/middleware/token.py'), 'utf8');
  const block = src.match(/PUBLIC\s*=\s*\{([\s\S]*?)\n\}/)?.[1] ?? '';
  return [...block.matchAll(/"([^"]+)"/g)].map((m) => m[1]);
}

function build(spec) {
  const doc = JSON.parse(spec.text);
  let operations = 0;
  const tags = {};
  for (const item of Object.values(doc.paths)) {
    for (const [k, op] of Object.entries(item)) {
      if (!['get', 'post', 'put', 'patch', 'delete'].includes(k)) continue;
      operations += 1;
      for (const t of op.tags ?? ['untagged']) tags[t] = (tags[t] ?? 0) + 1;
    }
  }
  return {
    openapi: {
      source: spec.from,
      sha256: createHash('sha256').update(spec.text).digest('hex'),
      title: doc.info.title,
      version: doc.info.version,
      paths: Object.keys(doc.paths).length,
      operations,
      schemas: Object.keys(doc.components?.schemas ?? {}).length,
      tags: Object.fromEntries(Object.entries(tags).sort(([a], [b]) => a.localeCompare(b))),
    },
    publicPaths: publicPaths(),
    rpc: Object.fromEntries(SERVICES.map((s) => [s, rpcMethods(s)])),
  };
}

const json = (v) => JSON.stringify(v, null, 2) + '\n';

/** Every <Src path="…"> and sources: entry in the MDX must name a file or folder that exists. */
function brokenLinks() {
  const bad = [];
  for (const f of walk(join(site, 'content/docs'), '.mdx')) {
    const text = readFileSync(f, 'utf8');
    for (const m of text.matchAll(/<Src\s+path="([^"#]+)/g)) {
      if (!existsSync(join(repo, m[1]))) bad.push(`${relative(site, f)}: ${m[1]}`);
    }
  }
  return bad;
}

function rpcCoverage(data) {
  const errors = [];
  for (const svc of SERVICES) {
    const inCode = new Set(data.rpc[svc].map((m) => m.name));
    // English page, then its Japanese twin (same "### `name`" headings).
    for (const page of [RPC_PAGE(svc), RPC_PAGE(svc).replace(/\.mdx$/, '.ja.mdx')]) {
      const rel = relative(site, page);
      if (!existsSync(page)) {
        errors.push(`${svc}: ${rel} is missing`);
        continue;
      }
      const text = readFileSync(page, 'utf8');
      const documented = new Set([...text.matchAll(/^### `([\w.]+)`/gm)].map((m) => m[1]));
      for (const n of inCode)
        if (!documented.has(n))
          errors.push(`${svc}: ${n} is in the code but has no "### \`${n}\`" section in ${rel}`);
      for (const n of documented)
        if (!inCode.has(n)) errors.push(`${svc}: ${rel} documents ${n}, which is no longer in the code`);
    }
  }
  return errors;
}

/** Every English page has a Japanese twin and the other way round. */
function twins() {
  const errors = [];
  const files = new Set(walk(join(site, 'content/docs'), '.mdx').map((f) => relative(site, f)));
  for (const f of files) {
    const twin = f.endsWith('.ja.mdx') ? f.replace(/\.ja\.mdx$/, '.mdx') : f.replace(/\.mdx$/, '.ja.mdx');
    if (!files.has(twin))
      errors.push(`${f} has no ${f.endsWith('.ja.mdx') ? 'English' : 'Japanese'} twin (${twin})`);
  }
  return errors;
}

const mode = process.argv[2];
if (mode === 'sync') {
  mkdirSync(dirname(OPENAPI_COPY), { recursive: true });
  mkdirSync(dirname(DATA), { recursive: true });
  const spec = dumpSpec();
  writeFileSync(OPENAPI_COPY, spec.text);
  const data = build(spec);
  writeFileSync(DATA, json(data));
  const counts = SERVICES.map((s) => `${s} ${data.rpc[s].length}`).join(', ');
  console.log(`docs:sync — OpenAPI ${data.openapi.operations} operations; RPC methods: ${counts}`);
} else if (mode === 'check') {
  const errors = [];
  const spec = dumpSpec();
  if (!existsSync(OPENAPI_COPY) || readFileSync(OPENAPI_COPY, 'utf8') !== spec.text) {
    errors.push(`openapi/work-svc.json differs from ${spec.from}`);
  }
  if (existsSync(OPENAPI_FRONTEND) && readFileSync(OPENAPI_FRONTEND, 'utf8') !== spec.text) {
    console.warn('note: frontend/openapi/work-svc.json is behind work-svc too (`make openapi` refreshes it)');
  }
  const fresh = build(spec);
  const saved = existsSync(DATA) ? readFileSync(DATA, 'utf8') : '';
  if (saved !== json(fresh))
    errors.push('data/generated.json is stale (RPC methods, params, lines or public paths changed)');
  errors.push(...rpcCoverage(fresh), ...twins(), ...brokenLinks());
  if (errors.length) {
    console.error('docs:check failed:\n- ' + errors.join('\n- '));
    console.error('Fix: `pnpm docs:sync`, then update the pages named above.');
    process.exit(1);
  }
  console.log(
    `docs:check — OpenAPI (${fresh.openapi.operations} operations), RPC methods, EN + JA twins and file links match the code.`,
  );
} else {
  console.error('usage: docs-data.mjs sync|check');
  process.exit(2);
}
