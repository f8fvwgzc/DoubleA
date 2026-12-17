# Docs site (R67)

How DoubleA works, explained from the code, in English and Japanese. Lives in `docs-site/`, separate from the
SolidJS app. Authoring guide: [docs-site/README.md](../docs-site/README.md).

## Stack
- Fumadocs 17 (Next.js 16 App Router, React 19, Tailwind 4), **static export** to `docs-site/out/`.
- `fumadocs-openapi` renders work-svc's OpenAPI; KaTeX (remark-math + rehype-katex); Mermaid themed per section.
- Notebook layout (GitBook-like: top tabs, left sidebar, right "on this page"), static Orama search, dark/light.
- Type: IBM Plex Sans + IBM Plex Sans JP + IBM Plex Mono. Each section has its own hue (`lib/sections.ts`).
- shadcn/ui components in `docs-site/components/ui/` (CLI-managed), affectUI ports in `components/affect/` (MIT).
- pnpm, Node from `docs-site/.nvmrc` (24.x, via nvm; no global installs).

## Run
| Command | What |
|---|---|
| `make docs` | Dev server on **http://localhost:4000** |
| `make docs-build` | Static site → `docs-site/out/` (served by nginx on AKS later) |
| `make docs-check` | `docs:check` + typecheck + oxlint + prettier |

## Content
- `content/docs/<section>/<page>.mdx` with a Japanese twin `<page>.ja.mdx`; `meta.json` / `meta.ja.json` order the sidebar.
- Nine sections: overview, api, auth, data, config, agents, knowledge, reliability, math. URLs: `/en/docs/…`, `/ja/docs/…`.
- Every page lists its source files (`<Sources>` / `<Src>`) and labels features **Built / In progress / Planned**.
  Targets (99.9 %, "no bottleneck") are written as targets, never as facts.

## Generated data and drift check
`scripts/docs-data.mjs`:
- `sync` (runs before `build`): dumps work-svc's OpenAPI from its code (`uv run`), falls back to
  `frontend/openapi/work-svc.json` with a warning; extracts every `@rpc.method("…")` of work-svc, context-svc and
  oce-svc (params, docstring, file:line) into `data/generated.json`.
- `check`: fails when the OpenAPI copy or the RPC lists differ from the code, when an RPC method has no
  `### \`name\`` section in its `api/rpc-*.mdx` page (or a section names a method that is gone), or when a `<Src path>`
  points at a missing file.

## Deploy (later)
`out/` is plain files: one nginx container behind the AKS ingress. Not built yet.
