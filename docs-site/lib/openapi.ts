import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { createOpenAPI } from 'fumadocs-openapi/server';
import generated from '@/data/generated.json';

type Spec = {
  paths: Record<string, Record<string, { security?: unknown[] } & object>>;
  components?: Record<string, unknown>;
  [k: string]: unknown;
};

/**
 * work-svc checks the bearer token in an ASGI middleware, not in FastAPI dependencies, so its
 * OpenAPI file declares no security. The docs add it here (docs only, the copy stays byte-equal):
 * every operation needs `Authorization: Bearer`, except the PUBLIC paths of
 * services/work-svc/app/middleware/token.py (extracted by `pnpm docs:sync`).
 */
async function workSvc(): Promise<Spec> {
  const spec = JSON.parse(await readFile(join(process.cwd(), 'openapi/work-svc.json'), 'utf8')) as Spec;
  const open = new Set(generated.publicPaths);
  spec.components = {
    ...spec.components,
    securitySchemes: {
      bearer: {
        type: 'http',
        scheme: 'bearer',
        bearerFormat: 'JWT',
        description: 'Access token from POST /api/v1/auth/login or /auth/select-role (HS256 JWT).',
      },
    },
  };
  for (const [path, item] of Object.entries(spec.paths)) {
    for (const op of Object.values(item)) {
      if (op && typeof op === 'object') op.security = open.has(path) ? [] : [{ bearer: [] }];
    }
  }
  spec.servers = [{ url: 'http://localhost:8100', description: 'work-svc (local dev)' }];
  return spec;
}

export const openapi = createOpenAPI({
  input: { 'work-svc': workSvc as never },
});
