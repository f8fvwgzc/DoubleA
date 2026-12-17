/**
 * Hey API codegen (`npm run api:generate`). Reads work-svc's OpenAPI, writes src/api/gen.
 * src/api/gen is generated: never edit it by hand. The fetch client is bundled into it (no runtime dep).
 * Plain object on purpose: the generator runs through `pnpm dlx`, so the package is not importable here.
 */
import { readFileSync } from "node:fs";

/** Schemas reachable from the given part of any operation (`requestBody` or `responses`). */
function reachable(file: string, part: "requestBody" | "responses"): Set<string> {
  type Op = Partial<Record<typeof part, unknown>>;
  const spec = JSON.parse(readFileSync(file, "utf8")) as {
    paths?: Record<string, Record<string, Op>>;
    components?: { schemas?: Record<string, unknown> };
  };
  const all = spec.components?.schemas ?? {};
  const seen = new Set<string>();
  const walk = (o: unknown): void => {
    if (Array.isArray(o)) return o.forEach(walk);
    if (!o || typeof o !== "object") return;
    for (const [k, v] of Object.entries(o)) {
      if (k === "$ref" && typeof v === "string") {
        const n = v.split("/").pop()!;
        if (!seen.has(n)) {
          seen.add(n);
          walk(all[n]);
        }
      } else walk(v);
    }
  };
  for (const item of Object.values(spec.paths ?? {})) for (const op of Object.values(item)) walk(op?.[part]);
  return seen;
}
// Request-only schemas keep their defaults optional: the client may omit them (zod fills them in).
// Schemas also sent back in responses get the required patch below, like every response schema.
const RESPONSE = reachable("./openapi/work-svc.json", "responses");
const REQUEST_ONLY = new Set(
  [...reachable("./openapi/work-svc.json", "requestBody")].filter((n) => !RESPONSE.has(n)),
);

type Operation = { operationId?: string };
type Schema = { properties?: Record<string, { default?: unknown }>; required?: string[] };

const taken = new Set<string>();

export default {
  input: "./openapi/work-svc.json",
  output: { path: "src/api/gen", clean: true },
  parser: {
    patch: {
      // FastAPI ids look like `list_issues_api_v1_workspaces__ws_id__issues_get`: keep the route name
      // (`list_issues` → `listIssues`). On a clash the full id stays, so names never collide.
      operations: (_method: string, _path: string, op: Operation) => {
        const short = op.operationId?.replace(/_api_v1_.*$/, "");
        if (short && !taken.has(short)) {
          taken.add(short);
          op.operationId = short;
        }
      },
      // A field with a default is always in work-svc's responses (Pydantic sends defaults), so type it
      // as required, like openapi-typescript's `defaultNonNullable` did. None-defaults have no `default`.
      schemas: (name: string, schema: Schema) => {
        if (REQUEST_ONLY.has(name)) return;
        const props = schema.properties ?? {};
        const withDefault = Object.keys(props).filter((k) => props[k]?.default !== undefined);
        if (withDefault.length) schema.required = [...new Set([...(schema.required ?? []), ...withDefault])];
      },
    },
  },
  // No @tanstack/solid-query plugin: its queryFn reads params from its own query key, but our hooks
  // own the keys (src/api/keys.ts) that optimistic updates, realtime and the IndexedDB cache rely on.
  plugins: [
    { name: "@hey-api/client-fetch", throwOnError: true },
    "@hey-api/typescript",
    { name: "zod", requests: false, responses: false, dates: { offset: true } },
    "@hey-api/sdk",
  ],
};
